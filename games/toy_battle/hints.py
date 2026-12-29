"""Hints and reviews: the best move for the human so far, and how good the turn they played was."""
from __future__ import annotations

import queue
import random
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace

from .. import HINT_EVERY, HINT_IDLE, HINT_SECONDS
from .ai import View, analyse, compare, merge, search, to_code, to_move
from .game import HUMAN, NESTS, Game

SECONDS = HINT_SECONDS  # how long one position is analysed
EVERY = HINT_EVERY  # seconds between updates
ABANDONED = HINT_IDLE  # stop when nobody has asked for this long

# A turn's grade: the most winning chance it may give up, compared with the best turn.
GRADES = ((0.02, "great"), (0.05, "good"), (0.10, "inaccuracy"), (0.20, "mistake"), (1.0, "blunder"))
FIRST_LOOK, FACE_OFF = 0.8, 1.2  # seconds: finding the best moves, then comparing them with yours
ENOUGH = 5000  # simulations of live analysis that make the first look unnecessary
RIVALS = 3  # opening moves whose best turns yours is compared with
TIE = 0.005  # differences below this are noise


def grade(loss: float) -> str:
    """Name a turn that was not the best one by the winning chance it gave up."""
    return next((name for limit, name in GRADES if loss < limit), "blunder")


def review(view: View, played, turns=None, pool=None, workers=1, simulations=None, seed=None) -> dict:
    """Grade a whole turn from the position it started in, using only what the player could see.

    played is every choice of the turn in order. turns is what live analysis had already
    found in that position, if any.
    """
    seed = random.randrange(1 << 30) if seed is None else seed

    def run(task, *args, seconds):
        limits = (None, simulations) if simulations else (seconds, None)
        if not pool:
            return [task(*args, *limits, seed)]
        jobs = [pool.submit(task, *args, *limits, seed + i) for i in range(workers)]
        return [j.result() for j in jobs]

    if not turns or sum(n for n, _ in turns.values()) < ENOUGH:
        turns = merge(r[3] for r in run(search, view, seconds=FIRST_LOOK))
    mine = tuple(map(to_code, played))
    openings: dict = {}  # opening move -> [visits, its most visited turn]
    for line in sorted(turns, key=turns.get, reverse=True):
        openings.setdefault(line[0], [0, line])[0] += turns[line][0]
    rivals = [line for _, line in sorted(openings.values(), reverse=True)[:RIVALS]]
    if mine[0] in openings:
        rivals.append(openings[mine[0]][1])  # the same start, finished differently
    field = list(dict.fromkeys([mine] + rivals))
    scores = {line: total / n for line, (n, total) in merge(run(compare, view, field, seconds=FACE_OFF)).items()}
    best = max(field, key=scores.get)
    if scores[best] - scores[mine] < TIE:
        best, name = mine, "best"
    else:
        name = grade(scores[best] - scores[mine])
    return {"grade": name, "win": scores[mine], "best": [to_move(m, view.me) for m in best], "best_win": scores[best]}


class Adviser:
    """Runs one analysis at a time, on the worker pool if there is one, else on a thread."""

    def __init__(self, pool=None, workers=1, signal=None, reports=None):
        self.pool, self.workers = pool, workers if pool else 1
        # The number of the job that may run. (A shared counter at 0 is falsy, hence "is None".)
        self.signal = SimpleNamespace(value=0) if signal is None else signal
        self.reports = queue.Queue() if reports is None else reports
        self.lock = threading.Lock()
        self.run = None
        self.paused = 0  # reviews in progress, which need the workers
        threading.Thread(target=self._listen, daemon=True).start()

    def ask(self, game: Game) -> dict:
        """The best move found so far for the human, starting an analysis if needed."""
        if game.over or game.current != HUMAN:
            return {"moves": [], "done": True}
        legal, now = game.legal_moves(), time.monotonic()
        sure = legal if len(legal) == 1 else [m for m in legal if m.node == NESTS[1 - HUMAN]][:1]
        if sure:  # nothing to think about: one legal move, or a win on the spot
            win = 1.0 if sure[0].node == NESTS[1 - HUMAN] else None
            return {"moves": [{**sure[0]._asdict(), "win": win}], "lines": 0, "depth": 1, "seconds": 0, "done": True}
        with self.lock:
            if self.paused:
                return {"moves": [], "done": False}
            run = self.run
            if run and run.game is not game and now - run.asked < ABANDONED and not run.done:
                return {"moves": [], "done": False}  # another player's hints are using the workers
            if not run or run.game is not game or run.version != game.version:
                run = self._start(game, now)
            run.asked = now
            run.done = run.done or now - run.started > SECONDS + 3  # even if a worker failed
            return self._summary(run, now)

    def turns(self, game: Game) -> dict:
        """The whole turns that the analysis of this exact position has tried so far."""
        with self.lock:
            run = self.run
            if not run or run.game is not game or run.version != game.version:
                return {}
            return merge(r[4] for r in run.latest.values())

    def cancel(self, game=None) -> None:
        """Free the workers: the position has changed, or the computer needs to think."""
        with self.lock:
            if self.run and (game is None or self.run.game is game):
                self.signal.value += 1
                self.run = None

    @contextmanager
    def pause(self):
        """Keep the workers free for a review."""
        with self.lock:
            self.paused += 1
        self.cancel()
        try:
            yield
        finally:
            with self.lock:
                self.paused -= 1

    def _start(self, game, now):
        self.signal.value += 1
        job, view = self.signal.value, View(game, HUMAN)
        self.run = SimpleNamespace(game=game, version=game.version, job=job, started=now, asked=now, latest={}, done=False)
        for slot in range(self.workers):
            if self.pool:
                self.pool.submit(analyse, view, job, slot, SECONDS, EVERY)
            else:
                threading.Thread(target=analyse, args=(view, job, slot, SECONDS, EVERY, self.signal, self.reports),
                                 daemon=True).start()
        return self.run

    def _listen(self):
        while True:
            job, slot, stats, count, deepest, finished, turns = self.reports.get()
            with self.lock:
                run = self.run
                if not run or run.job != job:
                    continue
                run.latest[slot] = stats, count, deepest, finished, turns
                run.done = len(run.latest) == self.workers and all(r[3] for r in run.latest.values())
                if not run.done and time.monotonic() - run.asked > ABANDONED:
                    self.signal.value += 1
                    self.run = None

    def _summary(self, run, now) -> dict:
        latest = list(run.latest.values())
        votes = merge(r[0] for r in latest)
        best = sorted(votes, key=lambda m: votes[m], reverse=True)[:3]
        return {
            "moves": [{**to_move(m, HUMAN)._asdict(), "win": votes[m][1] / votes[m][0]} for m in best if votes[m][0]],
            "lines": sum(r[1] for r in latest), "depth": max((r[2] for r in latest), default=0),
            "seconds": SECONDS if run.done else min(SECONDS, int(now - run.started)), "done": run.done,
        }
