"""What the website can ask of Toy Skirmish. The browser's game is found by its cookie."""
from __future__ import annotations

import multiprocessing
import os
import pickle
import secrets
import threading
from concurrent.futures import ProcessPoolExecutor

from .ai import View, choose, connect
from .game import (COMPUTER, DRAW_OR_PLAY, EDGES, HAND_LIMIT, HUMAN, LABELS, MODES, NESTS, NODES,
                   OUTPOSTS, PLOTS, STARS_TO_WIN, UNITS, Game, Move)
from .hints import Adviser, review

COOKIE = "toyskirmish"
MAX_GAMES = 200
GAMES: dict[str, Game] = {}
TURNS: dict[str, dict] = {}  # session -> the human's latest turn, kept until it is graded
UNSTARTED = set()  # sessions whose game only fills the board until the player says who goes first
LOCK = threading.Lock()  # guards GAMES and the human's moves
THINKING = threading.Lock()  # one search at a time: each uses all the workers
MAX_SECONDS = 60
POOL, WORKERS = None, 1  # set by start()
ADVISER = Adviser()  # replaced in start() by one that uses the pool
ROUTES = ("state", "move", "new", "undo", "reply", "hint", "review")

# What the page needs to know to draw the board.
CONFIG = {
    "units": {k: u._asdict() for k, u in UNITS.items()},
    "nodes": NODES, "edges": EDGES, "outposts": OUTPOSTS, "nest": NESTS[HUMAN], "nests": list(NESTS.values()),
    "plots": [{"id": "".join(p), "nodes": p, "value": v} for p, v in PLOTS.items()],
    "goal": STARS_TO_WIN, "labels": LABELS,
}


def snapshot(game: Game) -> dict:
    """What the human may see. The computer's hand is only ever a count."""
    moves = game.legal_moves() if game.current == HUMAN else []
    return {
        "version": game.version, "mode": game.mode, "phase": game.phase, "last": game.last,
        "drawn": game.drawn if game.current == HUMAN else None, "log": game.log[-60:],
        "waiting": waiting(game), "over": game.over, "winner": game.winner, "reason": game.reason,
        "stars": list(game.stars),
        "claimed": {"".join(plot): player for plot, player in game.claimed.items()},
        "stacks": {n: [p._asdict() for p in stack] for n, stack in game.stacks.items()},
        "hand": sorted(game.hands[HUMAN], key=lambda u: UNITS[u].strength),
        "counts": [len(h) for h in game.hands], "decks": [len(d) for d in game.decks],
        "moves": [m._asdict() for m in moves], "undo": game.before is not None,
    }


def describe(start: Game, moves) -> str:
    """A whole turn in words, given the game as it was before the turn."""
    tops = {n: stack[-1].unit for n, stack in start.stacks.items() if stack}
    words = []
    for move in moves:
        spot = LABELS.get(move.node, "enemy castle")
        if move.kind == "play":
            tops[move.node] = move.unit
            words.append(f"{UNITS[move.unit].name} to {spot}")
        elif move.kind in ("swat", "recall"):
            verb = "remove" if move.kind == "swat" else "take back"
            words.append(f"{verb} {UNITS[tops[move.node]].name} at {spot}")
        elif move.kind == "draw":
            words.append("Draw 2")
    return ", then ".join(words) or "Pass"


def waiting(game: Game) -> bool:
    """The next step is the computer's move, or a pass the human has no say in."""
    return not game.over and (game.current == COMPUTER or game.legal_moves() == [Move("pass")])


def reply(game: Game, think: float) -> list:
    """Play on until the human has a choice to make; return a snapshot of every step."""
    steps, seconds = [snapshot(game)], think
    while waiting(game):
        if game.current == COMPUTER:
            game.apply(choose(game, seconds, pool=POOL, workers=WORKERS))
            seconds = think / 3  # follow-up choices in the same turn are smaller
        else:
            game.apply(Move("pass"))
        steps.append(snapshot(game))
    return steps


def session(cookies):
    """Return (session id, game), creating both when needed. Call with LOCK held."""
    sid = cookies.get(COOKIE)
    if sid not in GAMES:
        sid = secrets.token_urlsafe(16)
        while len(GAMES) >= MAX_GAMES:
            oldest = next(iter(GAMES))
            del GAMES[oldest]
            TURNS.pop(oldest, None)
            UNSTARTED.discard(oldest)
        GAMES[sid] = Game(first=HUMAN)
        UNSTARTED.add(sid)
    return sid, GAMES[sid]


def post(action, data, cookies):
    """Answer a request: (status, answer, cookie to set)."""
    with LOCK:
        sid, _ = session(cookies)
    return 200, HANDLERS[action](sid, data), (COOKIE, sid)


def get_state(sid, data):
    with LOCK:
        return [{**snapshot(GAMES[sid]), "unstarted": sid in UNSTARTED}]


def get_reply(sid, data):
    seconds = float(data.get("seconds", 2))
    if not 0 < seconds <= MAX_SECONDS:
        raise ValueError("Unknown thinking time.")
    with LOCK:
        game = GAMES[sid]
    ADVISER.cancel()
    with THINKING:  # the human cannot move while it is the computer's turn
        return reply(game, seconds)


def get_review(sid, data):
    with LOCK:
        turn = TURNS.pop(sid, None) if "end" in TURNS.get(sid, ()) else None
    if not turn:
        return None
    with ADVISER.pause(), THINKING:
        result = review(turn["view"], turn["moves"], turn["found"], pool=POOL, workers=WORKERS)
    result["move"], result["best"] = (describe(turn["start"], m) for m in (turn["moves"], result["best"]))
    turn["end"]["review"] = result  # kept with the turn's last move in the log
    return result


def get_hint(sid, data):
    with LOCK:
        return ADVISER.ask(GAMES[sid])


def new_game(sid, data):
    mode = data.get("mode", DRAW_OR_PLAY)
    if mode not in MODES:
        raise ValueError("Unknown version.")
    first = {None: None, "human": HUMAN, "cpu": COMPUTER}[data.get("first")]
    with LOCK:
        ADVISER.cancel(GAMES[sid])
        game = GAMES[sid] = Game(mode=mode, first=first)
        UNSTARTED.discard(sid)
        TURNS.pop(sid, None)
        return [{**snapshot(game), "review": False}]


def undo(sid, data):
    with LOCK:
        game = GAMES[sid]
        ADVISER.cancel(game)
        game = GAMES[sid] = game.before or game
        TURNS.pop(sid, None)
        return [{**snapshot(game), "review": False}]


def play(sid, data):
    version, index = int(data["version"]), int(data["move"])
    graded, pending = data.get("review") is True, False
    with LOCK:
        game = GAMES[sid]
        found = ADVISER.turns(game)
        ADVISER.cancel(game)
        if version == game.version:  # a stale tab just gets the current state
            moves = game.legal_moves()
            if not 0 <= index < len(moves):
                raise ValueError("That move isn't legal.")
            if game.current == HUMAN and game.phase == "turn":  # the first choice of a turn
                game.remember()
                TURNS[sid] = {"start": game.before, "view": View(game, HUMAN), "found": found, "moves": [], "choice": False}
            turn = TURNS.get(sid) if game.current == HUMAN else None
            game.apply(moves[index])
            if turn:
                turn["moves"].append(moves[index])
                turn["choice"] = turn["choice"] or len(moves) > 1
                if (game.over or game.current != HUMAN) and turn["choice"] and graded:  # one grade for the whole turn
                    turn["end"], pending = game.log[-1], True
        return [{**snapshot(game), "review": pending}]


HANDLERS = {"state": get_state, "move": play, "new": new_game, "undo": undo,
            "reply": get_reply, "hint": get_hint, "review": get_review}


CHANGES = ("new", "move", "undo", "reply")  # requests after which a game is saved (saves.py)


def saved_key(data, cookies, answer=None, cookie=None):
    return cookie[1] if cookie else cookies.get(COOKIE, "")


def has(key):
    with LOCK:
        return key in GAMES


def pack(key):
    with LOCK:
        if key not in GAMES:
            return None
        return pickle.dumps((GAMES[key], TURNS.get(key), key in UNSTARTED))  # together: they share parts


def unpack(key, content):
    game, turn, unstarted = pickle.loads(content)
    with LOCK:
        old = GAMES.pop(key, None)
        while len(GAMES) >= MAX_GAMES:
            oldest = next(iter(GAMES))
            del GAMES[oldest]
            TURNS.pop(oldest, None)
            UNSTARTED.discard(oldest)
        GAMES[key] = game
        TURNS.pop(key, None)
        UNSTARTED.discard(key)
        if turn:
            TURNS[key] = turn
        if unstarted:
            UNSTARTED.add(key)
    if old:
        ADVISER.cancel(old)


def start(workers=None):
    """Searches run in worker processes, one per processor core but one."""
    global POOL, WORKERS, ADVISER
    WORKERS = max(1, workers or (os.cpu_count() or 2) - 1)
    context = multiprocessing.get_context("spawn")
    job, reports = context.Value("Q", 0, lock=False), context.SimpleQueue()
    POOL = ProcessPoolExecutor(WORKERS, context, connect, (job, reports))
    ADVISER = Adviser(POOL, WORKERS, job, reports)


def stop():
    ADVISER.cancel()
    POOL.shutdown(wait=False, cancel_futures=True)
