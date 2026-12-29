"""The computer player: information-set Monte Carlo tree search.

The search never looks at hidden information. Each simulation deals the opponent a hand that
fits the public record (tiles already seen, tiles known to have been returned to hand, tiles
they must lack because they passed up a win), shuffles both decks, and plays one line down a
shared tree. Positions at the edge of the tree are scored by a small evaluation function whose
weights were fitted to self-play games. The simulations gather on the strongest replies for
both sides, so the main lines are read many turns ahead.
"""
from __future__ import annotations

import math
import random
import time

from .game import (COPIES, DRAW_OR_PLAY, EDGES, HAND_LIMIT, NESTS, NODES, OUTPOSTS, PLOTS,
                  STARS_TO_WIN, UNITS, Game, Move, beats)

# ----- compact board: spots are bits 0-14, "the enemy nest" is always bit 15 -----
UNIT_NAMES = list(UNITS)
DUCKY, SKELETON, SOLDIER, KNIGHT, MONKEY, ROBOT, UNICORN, DINOSAUR = range(8)
SPOTS = [n for n in NODES if n not in NESTS.values()]
INDEX = {n: i for i, n in enumerate(SPOTS)}
NEST = 15
NEST_BIT = 1 << NEST
ALL = NEST_BIT - 1
NEAR = [0] * 15  # neighbouring spots, nests left out
DOOR = [0, 0]  # spots beside each player's nest
for _a, _b in EDGES:
    for _p, _q in ((_a, _b), (_b, _a)):
        if _p in INDEX and _q in INDEX:
            NEAR[INDEX[_p]] |= 1 << INDEX[_q]
        elif _q in INDEX:
            DOOR[0 if _p == NESTS[0] else 1] |= 1 << INDEX[_q]
BROWN = sum(1 << INDEX[n] for n in OUTPOSTS)
PLOT_MASKS = [sum(1 << INDEX[n] for n in plot) for plot in PLOTS]
PLOT_VALUES = list(PLOTS.values())
BITS = [[i for i in range(16) if m >> i & 1] for m in range(1 << 16)]
BEATS = [[v for v in range(8) if beats(UNIT_NAMES[u], UNIT_NAMES[v])] for u in range(8)]
PLOT_STARS = [sum(v for i, v in enumerate(PLOT_VALUES) if m >> i & 1) for m in range(256)]

# Moves are small integers: unit * 16 + spot for a play, and these.
DRAW, SKIP, PASS, SWAT, RECALL = 128, 129, 130, 144, 160
TURN, EXTRA, SWATTING, RECALLING = range(4)
PHASES = {"turn": TURN, "extra": EXTRA, "swat": SWATTING, "recall": RECALLING}

_reach: dict = {}
_full: dict = {}


def reach(player, occupied):
    """Spots the player can play to: beside the nest or beside a chain leading back to it."""
    key = occupied << 1 | player
    found = _reach.get(key)
    if found is None:
        found = DOOR[player]
        todo = found & occupied
        seen = todo
        while todo:
            bit = todo & -todo
            todo ^= bit
            near = NEAR[bit.bit_length() - 1]
            found |= near
            new = near & occupied & ~seen
            seen |= new
            todo |= new
        if seen & DOOR[1 - player]:
            found |= NEST_BIT
        _reach[key] = found
    return found


def full_plots(occupied):
    found = _full.get(occupied)
    if found is None:
        found = _full[occupied] = sum(1 << i for i, m in enumerate(PLOT_MASKS) if occupied & m == m)
    return found


class State:
    """A fully dealt position that copies and plays quickly. Mirrors the rules in game.py."""
    __slots__ = ("occ", "tops", "stacks", "hands", "size", "decks", "left", "stars", "claimed",
                 "cur", "phase", "source", "pending", "winner", "mode", "drew", "idle")

    def copy(self):
        s = State.__new__(State)
        s.occ, s.tops, s.stacks = self.occ[:], self.tops[:], self.stacks[:]
        s.hands = [self.hands[0][:], self.hands[1][:]]
        s.size, s.decks, s.left, s.stars = self.size[:], self.decks, self.left[:], self.stars[:]
        s.claimed, s.cur, s.phase, s.source = self.claimed, self.cur, self.phase, self.source
        s.pending, s.winner, s.mode = self.pending, self.winner, self.mode
        s.drew, s.idle = self.drew, self.idle
        return s

    def plays(self):
        p = self.cur
        hand, tops, mine = self.hands[p], self.tops, self.occ[p]
        free = ALL & ~self.occ[1 - p] | NEST_BIT  # empty, or already ours
        base = (1 - p) * 8
        r = reach(p, mine)
        moves = []
        for u in range(8):
            if hand[u]:
                ok = free
                for v in BEATS[u]:
                    ok |= tops[base + v]
                ok &= (r | ALL) if u == MONKEY else r
                u16 = u * 16
                moves += [u16 + n for n in BITS[ok]]
        return moves

    def moves(self):
        p, phase = self.cur, self.phase
        if phase == TURN:
            found = self.plays()
            if self.mode:
                if self.left[p] and self.size[p] < HAND_LIMIT:
                    found.append(DRAW)
                return found
            return found or [PASS]
        if phase == EXTRA:
            return self.plays() + [SKIP]
        if phase == SWATTING:
            return [SWAT + n for n in BITS[NEAR[self.source] & self.occ[1 - p]]] + [SKIP]
        return [RECALL + n for n in BITS[self.occ[p] & ~(1 << self.source)]] + [SKIP]

    def can_win_now(self):
        """The player to move can walk into the enemy nest."""
        p = self.cur
        return self.phase < SWATTING and self.size[p] and reach(p, self.occ[p]) & NEST_BIT

    def draw(self, p, count):
        count = min(count, self.left[p], HAND_LIMIT - self.size[p])
        for _ in range(count):
            self.left[p] -= 1
            self.hands[p][self.decks[p][self.left[p]]] += 1
        self.size[p] += count
        return count

    def lift(self, n):
        """Take the top piece off a spot and return its unit."""
        piece, below = self.stacks[n]
        bit = 1 << n
        self.stacks[n] = below
        self.occ[piece >> 3] &= ~bit
        self.tops[piece] &= ~bit
        if below:
            self.occ[below[0] >> 3] |= bit
            self.tops[below[0]] |= bit
        return piece & 7

    def claim(self, mover):
        for p in (mover, 1 - mover):
            new = full_plots(self.occ[p]) & ~self.claimed
            if new:
                self.claimed |= new
                self.stars[p] += PLOT_STARS[new]
            if self.stars[p] >= STARS_TO_WIN:
                self.winner = p
                return

    def play(self, m, rng):
        p, phase = self.cur, self.phase
        self.phase = TURN
        if m < DRAW:
            self.idle = 0
            u, n = m >> 4, m & 15
            self.hands[p][u] -= 1
            self.size[p] -= 1
            if n == NEST:
                self.winner = p
                return
            bit, stack = 1 << n, self.stacks[n]
            if stack:
                self.occ[stack[0] >> 3] &= ~bit
                self.tops[stack[0]] &= ~bit
            piece = p * 8 + u
            self.stacks[n] = (piece, stack)
            self.occ[p] |= bit
            self.tops[piece] |= bit
            self.claim(p)
            if self.winner is not None:
                return
            if u == SKELETON:
                self.draw(p, 2)
            elif u == UNICORN:
                self.draw(p, 1)
            elif u == ROBOT:
                e = 1 - p
                if self.size[e]:
                    k, hand = int(rng.random() * self.size[e]), self.hands[e]
                    for v in range(8):
                        k -= hand[v]
                        if k < 0:
                            break
                    hand[v] -= 1
                    self.size[e] -= 1
            elif u == SOLDIER:
                self.phase = EXTRA
            elif u == KNIGHT and NEAR[n] & self.occ[1 - p]:
                self.phase, self.source = SWATTING, n
            if bit & BROWN and n not in self.pending:
                self.pending += (n,)
        elif m == DRAW:
            self.draw(p, 2)
        elif m == PASS:
            self.idle = 0 if self.drew else self.idle + 1
        elif m >= RECALL:
            self.hands[p][self.lift(m - RECALL)] += 1
            self.size[p] += 1
            self.claim(p)
        elif m >= SWAT:
            self.lift(m - SWAT)
            self.claim(p)
        if self.winner is not None:
            return
        if self.phase == EXTRA and not self.plays():
            self.phase = TURN
        if self.phase == TURN:
            while self.pending:
                n, self.pending = self.pending[0], self.pending[1:]
                bit = 1 << n
                if self.occ[p] & bit and self.occ[p] & ~bit and self.size[p] < HAND_LIMIT:
                    self.phase, self.source = RECALLING, n
                    return
            if self.idle >= 2:
                a, b = self.stars
                self.winner = 0 if a > b else 1 if b > a else -1
                return
            self.cur = p = 1 - p
            if self.mode:
                if not (self.left[p] and self.size[p] < HAND_LIMIT) and not self.plays():
                    self.winner = p if self.stars[p] > self.stars[1 - p] else 1 - p
            else:
                self.drew = self.draw(p, 1)


# ----- evaluation -----
# Spots by how they look to player 0; player 1 sees the board turned half round.
_ZONES = {"n": 0, "o": 0, "l": 1, "m": 1, "j": 2, "k": 2, "g": 3, "i": 3, "h": 4,
          "e": 5, "f": 5, "c": 6, "d": 6, "a": 7, "b": 7}
_TURNED = {n: next(m for m in SPOTS if NODES[m] == (100 - NODES[n][0], 100 - NODES[n][1])) for n in SPOTS}
ZONE = [[_ZONES[n] for n in SPOTS], [_ZONES[_TURNED[n]] for n in SPOTS]]
FEATURES = ([f"distance {d}" for d in range(1, 6)] + ["linked", "stranded"] + [f"zone {z}" for z in range(8)]
            + ["plot part", "plot nearly"] + ["stars", "stars 4+", "stars 5+", "stars 6+", "stars 7"]
            + [f"hand {u}" for u in UNIT_NAMES] + ["hand empty", "hand 1-2", "deck", "deck empty"]
            + [f"board {u}" for u in UNIT_NAMES] + ["to move"])
N_BOARD, N_PLAIN = 17, len(FEATURES)
# Fitted to the results of about 2,700 self-play games, in the order of FEATURES.
WEIGHTS = [
    0.198, -0.193, 0.039, 0.096, 0.096, 0.111, -0.048, 0.260, 0.176, -0.476,
    0.179, 0.070, -0.210, 0.195, 0.128, 0.329, -0.032, 0.226, 0.178, 0.584,
    0.260, 0.766, 0.334, 0.453, 0.641, 0.560, 0.202, 0.556, 0.540, 0.460,
    -0.150, -0.093, 0.117, -0.150, -0.144, 0.014, -0.031, 0.037, 0.144, 0.038,
    -0.021, 0.182, 0.376,
]

def distance(p, mine, theirs):
    """Plays needed to enter the enemy nest, counting enemy-held spots as one and a half."""
    reached, cost = reach(p, mine), 1
    held = mine
    while not reached & NEST_BIT:
        new = reached & ALL & ~held
        if not new or cost > 8:
            return 6
        step = new & ~theirs
        held |= step or new
        cost += 1
        reached = reach(p, held)
    return cost


def board_features(p, mine, theirs, claimed):
    """The features that depend only on who holds what."""
    f = [0.0] * N_BOARD
    d = distance(p, mine, theirs)
    if d <= 5:
        f[d - 1] = 1.0
    near = reach(p, mine)
    linked = (near & mine)
    f[5], f[6] = linked.bit_count(), (mine & ~linked).bit_count()
    for n in BITS[linked]:
        f[7 + ZONE[p][n]] += 1
    for i, mask in enumerate(PLOT_MASKS):
        if not claimed >> i & 1:
            have, need = (mine & mask).bit_count(), mask.bit_count()
            f[15] += PLOT_VALUES[i] * (have / need) ** 2
            if have == need - 1 and near & mask & ~mine:
                f[16] += PLOT_VALUES[i]
    return f


def features(s: State):
    """Feature vector for player 0 minus player 1. Used for fitting; evaluate() is the fast twin."""
    total = [0.0] * N_PLAIN
    for p, sign in ((0, 1), (1, -1)):
        f = board_features(p, s.occ[p], s.occ[1 - p], s.claimed)
        stars, size, left = s.stars[p], s.size[p], s.left[p]
        f += [stars, stars >= 4, stars >= 5, stars >= 6, stars >= 7] + s.hands[p]
        f += [size == 0, 1 <= size <= 2, left, left == 0]
        f += [s.tops[p * 8 + u].bit_count() for u in range(8)] + [s.cur == p]
        for i, x in enumerate(f):
            total[i] += sign * x
    return total


_board_score: dict = {}


def evaluate(s: State, w=None) -> float:
    """Estimated chance that player 0 wins."""
    w = w or WEIGHTS
    total = w[-1] if s.cur == 0 else -w[-1]
    for p in (0, 1):
        mine, theirs = s.occ[p], s.occ[1 - p]
        key = (p, mine, theirs, s.claimed)
        x = _board_score.get(key)
        if x is None:
            x = sum(a * b for a, b in zip(w, board_features(p, mine, theirs, s.claimed)))
            _board_score[key] = x
        stars, size, left, h, t, b = s.stars[p], s.size[p], s.left[p], s.hands[p], s.tops, p * 8
        x += w[17] * stars
        if stars >= 4:
            x += w[18]
            if stars >= 5:
                x += w[19]
                if stars >= 6:
                    x += w[20]
                    if stars >= 7:
                        x += w[21]
        x += (w[22] * h[0] + w[23] * h[1] + w[24] * h[2] + w[25] * h[3] + w[26] * h[4]
              + w[27] * h[5] + w[28] * h[6] + w[29] * h[7])
        if size == 0:
            x += w[30]
        elif size <= 2:
            x += w[31]
        x += w[32] * left if left else w[33]
        for u in range(8):
            m = t[b + u]
            if m:
                x += w[34 + u] * m.bit_count()
        total += x if p == 0 else -x
    return 1 / (1 + math.exp(-total)) if total > -30 else 0.0


# ----- what the player can legitimately know -----
class View:
    """Everything `player` can see, plus how to deal the rest at random."""

    def __init__(self, game: Game, player: int):
        self.me, foe = player, 1 - player
        s = self.base = State()
        s.mode = game.mode == DRAW_OR_PLAY
        s.occ, s.tops, s.stacks = [0, 0], [0] * 16, [None] * 15
        unseen = [[COPIES] * 8, [COPIES] * 8]
        for name, stack in game.stacks.items():
            n = INDEX[name]
            for piece in stack:
                u = UNIT_NAMES.index(piece.unit)
                s.stacks[n] = (piece.owner * 8 + u, s.stacks[n])
                unseen[piece.owner][u] -= 1
            if stack:
                s.occ[piece.owner] |= 1 << n
                s.tops[piece.owner * 8 + u] |= 1 << n
        for p in (0, 1):
            for unit in game.discards[p]:
                unseen[p][UNIT_NAMES.index(unit)] -= 1
        s.size, s.left = [len(h) for h in game.hands], [len(d) for d in game.decks]
        s.stars, s.winner = list(game.stars), None
        s.claimed = sum(1 << i for i, plot in enumerate(PLOTS) if plot in game.claimed)
        s.cur, s.phase = game.current, PHASES[game.phase]
        s.source = INDEX[game.source] if game.source else 0
        s.pending = tuple(INDEX[n] for n in game.pending)
        s.drew, s.idle = bool(game.drawn), game.idle
        own = [game.hands[player].count(u) for u in UNIT_NAMES]
        s.hands = [None, None]
        s.hands[player] = own
        self.unseen = [None, None]
        self.unseen[player] = [a - b for a, b in zip(unseen[player], own)]
        self.unseen[foe] = unseen[foe]
        size = s.size[foe]
        self.low = [min(game.at_least[foe][u], unseen[foe][i]) for i, u in enumerate(UNIT_NAMES)]
        self.high = [min(game.at_most[foe][u], unseen[foe][i]) for i, u in enumerate(UNIT_NAMES)]
        if sum(self.low) > size or sum(self.high) < size:  # the inferences clash: drop them
            self.low, self.high = [0] * 8, unseen[foe][:]

    def deal(self, rng) -> State:
        """One full position consistent with the view, each hidden tile equally likely."""
        s = _copy_open(self.base)
        me, foe = self.me, 1 - self.me
        s.hands[me] = self.base.hands[me][:]
        need = s.size[foe] - sum(self.low)
        spare = [u for u in range(8) for _ in range(self.unseen[foe][u] - self.low[u])]
        rng.shuffle(spare)
        hand, taken, rest = self.low[:], 0, []
        for u in spare:
            if taken < need and hand[u] < self.high[u]:
                hand[u] += 1
                taken += 1
            else:
                rest.append(u)
        s.hands[foe] = hand
        rng.shuffle(rest)
        own = [u for u in range(8) for _ in range(self.unseen[me][u])]
        rng.shuffle(own)
        s.decks = [None, None]
        s.decks[me], s.decks[foe] = own, rest
        return s


def _copy_open(b):
    """Copy the public part of a position, leaving hands and decks to be dealt."""
    s = State.__new__(State)
    s.occ, s.tops, s.stacks, s.hands = b.occ[:], b.tops[:], b.stacks[:], [None, None]
    s.size, s.left, s.stars = b.size[:], b.left[:], b.stars[:]
    s.claimed, s.cur, s.phase, s.source = b.claimed, b.cur, b.phase, b.source
    s.pending, s.winner, s.mode, s.drew, s.idle = b.pending, b.winner, b.mode, b.drew, b.idle
    return s


# ----- search -----
EXPLORE = 1.3  # weight on trying moves the evaluation likes but the search has not tested
SHARPNESS = 0.08  # how strongly one-move-ahead evaluations steer the search
TRUST = 2.0  # how many visits a move's one-move-ahead evaluation is worth
DEPTH_LIMIT = 60


class Node:
    __slots__ = ("moves", "visits")

    def __init__(self):
        self.moves = None  # move -> [visits, total value for the mover, prior value, child, weight]
        self.visits = 0


def _judge(s: State, m, p, rng) -> float:
    """Value for player p of making move m, looking one move ahead."""
    t = s.copy()
    t.play(m, rng)
    if t.winner is not None:
        v = 0.5 if t.winner < 0 else 1.0 if t.winner == p else 0.0
    elif t.can_win_now():
        v = 1.0 if t.cur == p else 0.0
    else:
        v = evaluate(t)
        if p:
            v = 1 - v
    return v


def simulate(root: Node, s: State, rng, script=()) -> tuple:
    """Play one dealt position down the tree and record the result.

    script forces the opening moves, to measure one particular turn. Returns the depth reached,
    the value for player 0, and the opening player's whole turn (None if cut short).
    """
    path, node, me, line, ended = [], root, s.cur, [], False
    while True:
        if s.winner is not None:
            value = 0.5 if s.winner < 0 else 1.0 - s.winner
            break
        p = s.cur
        if p != me:
            ended = True
        free = len(path) >= len(script)
        if path and free and s.can_win_now():
            if not ended:  # the turn goes on to take the castle
                line.append(next(u for u in range(8) if s.hands[p][u]) << 4 | NEST)
            value, ended = 1.0 - p, True
            break
        node.visits += 1
        if (node.visits == 1 and path and free) or len(path) >= DEPTH_LIMIT:
            value = evaluate(s)
            break
        known = node.moves
        if known is None:
            known = node.moves = {}
        best, best_score, legal = None, -1.0, s.moves() if free else (script[len(path)],)
        pull = EXPLORE * math.sqrt(node.visits)
        entries, total = [], 0.0
        for m in legal:
            e = known.get(m)
            if e is None:
                v = _judge(s, m, p, rng)
                e = known[m] = [0, 0.0, v, None, math.exp(v / SHARPNESS)]
            entries.append((m, e))
            total += e[4]
        for m, e in entries:
            score = (e[1] + TRUST * e[2]) / (e[0] + TRUST) + pull * e[4] / total / (1 + e[0])
            if score > best_score:
                best, best_score, chosen = m, score, e
        path.append((chosen, p))
        if not ended:
            line.append(best)
        s.play(best, rng)
        node = chosen[3]
        if node is None:
            node = chosen[3] = Node()
    for e, p in path:
        e[0] += 1
        e[1] += 1 - value if p else value
    return len(path), value, tuple(line) if ended or s.winner is not None else None


def tally(turns: dict, line, value) -> None:
    n, total = turns.get(line, (0, 0.0))
    turns[line] = n + 1, total + value


def search(view: View, seconds=None, simulations=None, seed=None):
    """Search from a view; returns {move: (visits, total value)}, simulations, deepest line and
    the same tally for whole turns, {(move, ...): (visits, total value)}."""
    rng = random.Random(seed)
    root, count, deepest, turns = Node(), 0, 0, {}
    end = time.perf_counter() + seconds if seconds else math.inf
    while count < (simulations or 10**9) and time.perf_counter() < end:
        depth, value, line = simulate(root, view.deal(rng), rng)
        deepest = max(deepest, depth)
        if line:
            tally(turns, line, 1 - value if view.me else value)
        count += 1
        if len(_board_score) > 400_000:
            _board_score.clear()
    return {m: (e[0], e[1]) for m, e in root.moves.items()}, count, deepest, turns


def compare(view: View, lines, seconds=None, simulations=None, seed=None) -> dict:
    """Give each whole turn equal thinking on the same deals; returns {line: (visits, total value)}."""
    rng = random.Random(seed)
    root, count, turns = Node(), 0, {}
    end = time.perf_counter() + seconds if seconds else math.inf
    while count < (simulations or 10**9) and time.perf_counter() < end:
        deal = view.deal(rng)
        for line in lines:
            value = simulate(root, deal.copy(), rng, line)[1]
            tally(turns, line, 1 - value if view.me else value)
        count += 1
        if len(_board_score) > 400_000:
            _board_score.clear()
    return turns


_signal = _reports = None  # set in each worker process by connect()


def connect(signal, reports) -> None:
    global _signal, _reports
    _signal, _reports = signal, reports


def analyse(view: View, job, slot, seconds, every, signal=None, reports=None) -> None:
    """Search one position, reporting progress as it goes, until time is up or signal changes.

    Each report is (job, slot, {move: (visits, total value)}, simulations, deepest line, finished,
    {whole turn: (visits, total value)}).
    """
    if signal is None:
        signal, reports = _signal, _reports
    rng, root, count, deepest, turns = random.Random(), Node(), 0, 0, {}
    now = time.perf_counter()
    end, due = now + seconds, now + every
    while signal.value == job:
        depth, value, line = simulate(root, view.deal(rng), rng)
        deepest = max(deepest, depth)
        if line:
            tally(turns, line, 1 - value if view.me else value)
        count += 1
        if len(_board_score) > 400_000:
            _board_score.clear()
        now = time.perf_counter()
        if now >= due or now >= end:
            stats = {m: (e[0], e[1]) for m, e in root.moves.items()}
            reports.put((job, slot, stats, count, deepest, now >= end, dict(turns)))
            if now >= end:
                return
            due = now + every


def merge(results) -> dict:
    """Add up {move: (visits, total value)} from several searches of the same position."""
    votes: dict = {}
    for stats in results:
        for m, (n, total) in stats.items():
            a, b = votes.get(m, (0, 0.0))
            votes[m] = a + n, b + total
    return votes


def to_move(m, player) -> Move:
    if m < DRAW:
        n = m & 15
        return Move("play", UNIT_NAMES[m >> 4], NESTS[1 - player] if n == NEST else SPOTS[n])
    if m >= RECALL:
        return Move("recall", node=SPOTS[m - RECALL])
    if m >= SWAT:
        return Move("swat", node=SPOTS[m - SWAT])
    return Move({DRAW: "draw", SKIP: "skip", PASS: "pass"}[m])


def to_code(move: Move) -> int:
    """The reverse of to_move."""
    if move.kind == "play":
        return UNIT_NAMES.index(move.unit) << 4 | INDEX.get(move.node, NEST)
    if move.node:
        return (SWAT if move.kind == "swat" else RECALL) + INDEX[move.node]
    return {"draw": DRAW, "skip": SKIP, "pass": PASS}[move.kind]


def choose(game: Game, seconds=3.0, simulations=None, pool=None, workers=1, seed=None) -> Move:
    """The strongest move found for the player to move, using only what that player can see."""
    legal = game.legal_moves()
    if len(legal) == 1:
        return legal[0]
    me = game.current
    for move in legal:
        if move.node == NESTS[1 - me]:
            return move
    view = View(game, me)
    seed = random.randrange(1 << 30) if seed is None else seed
    if pool:
        jobs = [pool.submit(search, view, seconds, simulations, seed + i) for i in range(workers)]
        results = [j.result() for j in jobs]
    else:
        results = [search(view, seconds, simulations, seed)]
    votes = merge(r[0] for r in results)
    best = max(votes, key=lambda m: votes[m])
    move = to_move(best, me)
    assert move in legal
    return move
