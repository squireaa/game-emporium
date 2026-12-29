"""What the website can ask of Viridis Tiles: one function per request, listed in ROUTES."""
import copy
import pickle
import signal
import threading
import time
import uuid
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from .. import HINT_IDLE, HINT_SECONDS
from .ai import WIN, Cancelled, choose_move
from .game import HUMAN, Game
from .review import review

MAX_GAMES = 100
MIN_SECONDS, MAX_SECONDS = 0.5, 60  # thinking time
REVIEW_SECONDS = 3  # longest search for rating one move


class Session:
    def __init__(self, first=None):
        self.game = Game(first=first)
        self.thinking = threading.Lock()  # held for a whole computer turn
        self.closed = False               # set to stop a search nobody is waiting for
        self.analysis = None              # latest evaluation, for the hints panel
        self.hint_ply = None              # turn a hint search is running for
        self.hint_done = None             # turn whose hint search is complete
        self.hint_asked = 0
        self.moves = []                   # your moves: (game before it, move)
        self.reviews = {}                 # turn -> future rating of your move

    def report(self, ply, result):
        """Publish an evaluation of turn `ply`, unless a deeper one is known."""
        with lock:
            known = self.analysis
            if self.game.ply == ply and not (
                    known and known["ply"] == ply and known["depth"] > result.depth):
                self.analysis = self.analysis_of(ply, result)

    def analysis_of(self, ply, result):
        """An engine result as the page shows it, from the human's side."""
        sign = 1 if self.game.turn == HUMAN else -1
        value = result.value * sign
        won = (value > WIN / 2) - (value < -WIN / 2)
        return {"ply": ply, "points": (value - won * WIN) / 100, "won": won,
                "depth": result.depth, "positions": result.positions,
                "solved": result.solved,
                # The computer's plans stay private while it is thinking.
                "move": result.move if sign == 1 else None,
                "line": result.line if sign == 1 else []}


sessions = {}  # id -> Session, oldest first; lives in memory only
lock = threading.Lock()  # guards sessions and every game; never held while searching


def find(data):
    session = sessions.get(str(data.get("id")))
    if session is None:
        raise LookupError("That game no longer exists.")
    return session


def close(gid):
    session = sessions.pop(gid, None)
    if session:
        session.closed = True


def ignore_interrupt():
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C is the server's to handle


def new_game(data):
    first = {None: None, "human": HUMAN, "cpu": 1 - HUMAN}[data.get("first")]
    with lock:
        close(str(data.get("replaces")))
        while len(sessions) >= MAX_GAMES:
            close(next(iter(sessions)))
        gid = uuid.uuid4().hex
        session = sessions[gid] = Session(first)
        return {"id": gid, "frames": [session.game.snapshot()], "undos": 0}


def get_state(data):
    with lock:
        session = find(data)
        return {"frames": [session.game.snapshot()], "undos": len(session.moves)}


def move(data):
    args = [data.get(k) for k in ("source", "color", "row")]
    with lock:
        session = find(data)
        game = session.game
        if any(type(a) is not int for a in args) or game.turn != HUMAN:
            raise ValueError("That move isn't legal.")
        before = copy.deepcopy(game)
        game.play(*args)
        session.moves.append((before, tuple(args)))
        return {"frames": game.settle(), "undos": len(session.moves)}


def undo(data):
    """Go back to just before your last move, undoing the computer's reply as well."""
    with lock:
        session = find(data)
        if not session.moves:
            raise ValueError("There is no move to undo.")
        game, _ = session.moves.pop()
        # A new number for the turn, so that work on the undone turns is never
        # mistaken for work on the turns that replace them.
        game.ply = session.game.ply + 1
        session.game = game  # also stops a computer turn in progress
        return {"frames": [game.snapshot()], "undos": len(session.moves)}


def rate_move(data):
    """Rate your latest move."""
    with lock:
        session = find(data)
        if not session.moves:
            return {"review": None}
        before, played = session.moves[-1]
        rating = session.reviews.get(before.ply)
        if rating is None:
            rating = session.reviews[before.ply] = reviewers.submit(
                review, before, played, REVIEW_SECONDS)
    return {"review": rating.result()._asdict()}


def computer(data):
    """Play the computer's turn number `ply`, unless that already happened."""
    seconds, ply = data.get("seconds"), data.get("ply")
    if type(seconds) not in (int, float) or not MIN_SECONDS <= seconds <= MAX_SECONDS:
        raise ValueError("Unknown think time.")
    with lock:
        session = find(data)
    with session.thinking:  # after a reload, a second request waits here
        with lock:
            game = session.game
            if game.over or game.turn == HUMAN or game.ply != ply:
                return {"frames": [game.snapshot()]}
        # Only an undo can interfere now, and that replaces session.game.
        try:
            best = choose_move(game, seconds,
                               lambda: session.closed or session.game is not game,
                               lambda result: session.report(ply, result))
        except Cancelled:
            raise LookupError("That turn was called off.") from None
        with lock:
            if session.game is not game:
                raise LookupError("That turn was called off.")
            game.play(*best.move)
            return {"frames": game.settle(),
                    "search": {"depth": best.depth, "positions": best.positions,
                               "solved": best.solved}}


def search_hint(session, game, ply):
    def stale():
        return (session.closed or session.game.ply != ply
                or time.monotonic() - session.hint_asked > HINT_IDLE)
    try:
        choose_move(game, HINT_SECONDS, stale, lambda result: session.report(ply, result),
                    stop_if_forced=False)
        session.hint_done = ply
    except Cancelled:
        pass
    finally:
        with lock:
            if session.hint_ply == ply:
                session.hint_ply = None


def hint(data):
    """Latest evaluation of turn `ply`. Asking keeps a search running on your turn."""
    with lock:
        session = find(data)
        game, ply = session.game, data.get("ply")
        if game.over or game.ply != ply:
            return {"analysis": None}
        session.hint_asked = time.monotonic()
        if game.turn == HUMAN and ply not in (session.hint_ply, session.hint_done):
            session.hint_ply = ply
            threading.Thread(target=search_hint, daemon=True,
                             args=(session, copy.deepcopy(game), ply)).start()
        known = session.analysis
        return {"analysis": known if known and known["ply"] == ply else None}


ROUTES = {"new": new_game, "state": get_state, "move": move, "computer": computer,
          "hint": hint, "undo": undo, "review": rate_move}
CHANGES = ("new", "move", "computer", "undo")  # requests after which a game is saved (saves.py)


def saved_key(data, cookies, answer=None, cookie=None):
    return str((answer or {}).get("id") or data.get("id") or "")


def has(key):
    with lock:
        return key in sessions


def pack(key):
    with lock:
        session = sessions.get(key)
        return pickle.dumps((session.game, session.moves)) if session else None


def unpack(key, content):
    session = Session()
    session.game, session.moves = pickle.loads(content)
    with lock:
        close(key)
        while len(sessions) >= MAX_GAMES:
            close(next(iter(sessions)))
        sessions[key] = session


CONFIG = {}  # nothing the page needs to know beforehand
reviewers = None  # set by start()


def start():
    """Ratings run in their own processes so they don't slow the computer players down."""
    global reviewers
    reviewers = ProcessPoolExecutor(2, get_context("spawn"), initializer=ignore_interrupt)


def stop():
    reviewers.shutdown(wait=False, cancel_futures=True)


def post(action, data, cookies):
    """Answer a request: (status, answer, cookie to set)."""
    return 200, ROUTES[action](data), None
