"""What the website can ask of Santorini. All rules come from santorini.py."""
import pickle
import secrets
import threading
import time

from .. import HINT_IDLE, HINT_SECONDS
from .ai import DEFAULT_SECONDS, MAX_SECONDS, RATE_SECONDS, Review, Search, limit_seconds, rate, study
from .santorini import CPU, HUMAN, SIZE, Game

MAX_GAMES = 1000
games = {}                      # game id -> Game (kept in memory)
lock = threading.Lock()         # protects the games dictionary only


def state(game_id, game):
    return {
        "id": game_id,
        "heights": [[game.heights[(r, c)] for c in range(SIZE)] for r in range(SIZE)],
        "workers": game.workers,
        "turn": game.turn,
        "placing": game.placing,
        "winner": game.winner,
        "last": game.last,
        "log": game.log,
        "thought": game.thought,
        "mine": game.mine,
        "rating": game.rating,
        "undo": bool(game.past),
        "legal": game.legal_turns() if game.turn == HUMAN else [],
    }


def cell(value):
    return None if value is None else (int(value[0]), int(value[1]))


class Hint:
    """Live hints for one position, worked out in a background thread.
    Only used while holding the game's lock."""

    def __init__(self, game, start, end, table):
        self.asked = start, end
        self.game = game.snapshot()
        self.search = Search(0, table_limit=300_000)
        self.search.table = table           # what was learned before is reused
        self.ends = time.perf_counter() + HINT_SECONDS
        self.keep_going()
        threading.Thread(target=study, args=(self.game, self.search, start, end),
                         daemon=True).start()

    def keep_going(self):
        self.search.deadline = min(self.ends, time.perf_counter() + HINT_IDLE)

    def stop(self):
        self.search.deadline = 0


def stop_hint(game):
    if game.hint:
        game.hint.stop()
        game.hint = None


def handle_hint(data, game):
    """Report the hints so far, starting or continuing the work as needed."""
    start, end = cell(data.get("from")), cell(data.get("to"))
    nothing = {"depth": 0, "lines": [], "done": False}
    if not game.lock.acquire(blocking=False):
        search = game.search                # the computer is thinking
        return {"player": CPU, **(search.progress if search else nothing)}
    try:
        if game.winner or game.turn != HUMAN:
            return {"player": game.turn, **nothing}
        hint = game.hint
        if hint is None or hint.asked != (start, end) or (
                hint.search.progress["done"] and hint.search.deadline < hint.ends
                and hint.search.deadline < time.perf_counter()):
            table = hint.search.table if hint else {}
            if hint:
                hint.stop()
            hint = game.hint = Hint(game, start, end, table)
        elif not hint.search.progress["done"]:
            hint.keep_going()
        return {"player": HUMAN, **hint.search.progress}
    finally:
        game.lock.release()


def stop_review(game):
    if game.review:
        game.review.stop()
        game.review = None


def handle_rate(data, game):
    """Review mode: rate the human's last turn. A quick rating comes before the
    computer's reply. After it, "deep" checks again for longer, knowing whether
    the computer found a win. The lock is not held during the search, so the
    game can go on (or the turn be undone) meanwhile, which stops the search."""
    deep = data.get("deep") is True
    seconds = limit_seconds(data.get("seconds", DEFAULT_SECONDS))
    with game.lock:
        turn, rating = game.mine, game.rating
        if not turn or not game.past or rating and (rating["final"] or not deep):
            return {"rating": rating}
        before = game.past[-1]
        replied = game.last is not turn
        loses = bool(replied and game.thought and game.thought["forced"] == "win")
        stop_review(game)
        review = game.review = Review()
    found = rate(before, (turn["from"], turn["to"], turn["build"]),
                 min(20, max(5, 2 * seconds)) if deep else RATE_SECONDS, loses, review)
    with game.lock:
        if game.mine is turn and not review.stopped:
            game.rating = {**found, "final": deep}
        return {"rating": game.rating}


def handle_undo(data, game):
    """Take back the human's last turn, even while the computer is thinking."""
    stop_review(game)
    for _ in range(50):
        search = game.search
        if search:
            search.deadline = 0             # its reply is about to be undone
        if game.lock.acquire(timeout=0.1):
            break
    else:
        raise ValueError("The computer is still thinking. Try again.")
    try:
        game.undo()
        stop_hint(game)
        return state(data["id"], game)
    finally:
        game.lock.release()


def handle_api(path, data):
    if path == "new":
        game = Game(first=CPU if data.get("first") == CPU else HUMAN)
        game.lock = threading.Lock()        # held while this game is changing
        game.hint = game.review = None
        game_id = secrets.token_hex(8)
        with lock:
            old = games.pop(data.get("old"), None)
            while len(games) >= MAX_GAMES:
                games.pop(next(iter(games)))
            games[game_id] = game
        if old:
            stop_hint(old)
            stop_review(old)
        search = old and old.search
        if search:
            search.deadline = 0             # stop thinking about the old game
        return state(game_id, game)

    with lock:
        game = games.get(data.get("id"))
    if game is None:
        raise ValueError("Game not found. Start a new game.")
    if path == "hint":
        return handle_hint(data, game)
    if path == "rate":
        return handle_rate(data, game)
    if path == "undo":
        return handle_undo(data, game)
    if path == "state":
        return state(data["id"], game)      # also while the computer is thinking
    seconds = limit_seconds(data.get("seconds", DEFAULT_SECONDS))
    # Hints only hold the lock for a moment. A page that comes back while the computer is
    # thinking asks for its turn again, and waits here for the one already on its way.
    if not game.lock.acquire(timeout=MAX_SECONDS + 5 if path == "cpu" else 1):
        raise ValueError("The computer is still thinking.")
    try:
        return act(path, data, game, seconds)
    finally:
        game.lock.release()


def act(path, data, game, seconds):
    if path == "cpu":
        game.cpu_act(seconds)
        return state(data["id"], game)
    if game.winner or game.turn != HUMAN:
        raise ValueError("It is not your turn.")
    before = game.snapshot()
    if path == "place":
        game.place(cell(data["cell"]))
        game.past.append(before)
    elif path == "turn":
        game.play(cell(data["from"]), cell(data["to"]), cell(data.get("build")))
        game.past.append(before)
        game.mine, game.rating = game.last, None
    else:
        raise ValueError("Unknown request.")
    stop_hint(game)
    stop_review(game)
    # The computer replies separately (/api/cpu) so you can see your own move.
    return state(data["id"], game)


CHANGES = ("new", "place", "turn", "cpu", "undo")  # requests after which a game is saved (saves.py)
WORK = {"lock": None, "hint": None, "review": None, "search": None}  # what is under way isn't saved


def saved_key(data, cookies, answer=None, cookie=None):
    return str((answer or {}).get("id") or data.get("id") or "")


def has(key):
    with lock:
        return key in games


def pack(key):
    with lock:
        game = games.get(key)
    if game is None:
        return None
    with game.lock:
        return pickle.dumps({**vars(game), **WORK})


def unpack(key, content):
    game = Game()
    vars(game).update(pickle.loads(content), lock=threading.Lock())
    with lock:
        old = games.pop(key, None)
        while len(games) >= MAX_GAMES:
            games.pop(next(iter(games)))
        games[key] = game
    if old:
        stop_hint(old)
        stop_review(old)
        search = old.search
        if search:
            search.deadline = 0


CONFIG = {}  # nothing the page needs to know beforehand
ROUTES = ("new", "state", "place", "turn", "cpu", "hint", "rate", "undo")


def start():
    pass


def stop():
    pass


def post(action, data, cookies):
    """Answer a request: (status, answer, cookie to set)."""
    return 200, handle_api(action, data), None
