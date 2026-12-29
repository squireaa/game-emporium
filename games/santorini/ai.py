"""Computer player for Santorini: a timed alpha-beta search in plain Python.

    choose_turn(game, seconds)   -> (from, to, build), info
    choose_places(game, seconds) -> [cell, cell]
    study(game, search)          -> live hints, in search.progress
    rate(game, turn)             -> how good a turn was

How the board is stored (this is what makes it fast):
  * Squares are numbered 0-24. All heights sit in one integer, 3 bits per
    square, so building on square b is just  board + (1 << 3*b).
  * Everything about a worker (its moves, its builds, how good its spot is)
    depends only on its own square and the squares around it. Those answers
    are remembered in dictionaries, so they are rarely worked out twice.
  * The search always sees "my workers, their workers", with "me" being
    whoever is about to play.
"""
import math
import random
import time

SIZE = 5
N = SIZE * SIZE
SUPPLY = {1: 22, 2: 18, 3: 14, 4: 18}
MIN_SECONDS, MAX_SECONDS, DEFAULT_SECONDS = 0.5, 60.0, 2.0

WIN = 1_000_000                 # score of a win right now
SURE = WIN - 1000               # anything beyond this is a proven win
MAX_DEPTH = 60

BIT = [1 << i for i in range(N)]
INC = [1 << (3 * i) for i in range(N)]
NEAR = [[r * SIZE + c
         for r in range(max(0, i // SIZE - 1), min(SIZE, i // SIZE + 2))
         for c in range(max(0, i % SIZE - 1), min(SIZE, i % SIZE + 2))
         if r * SIZE + c != i] for i in range(N)]
AREA = [sum(7 << (3 * j) for j in NEAR[i] + [i]) for i in range(N)]
CENTRE = [2 - max(abs(i // SIZE - 2), abs(i % SIZE - 2)) for i in range(N)]

# ------------------------------ position score ------------------------------
WEIGHTS = {
    "height": (0, 40, 100, 90),     # standing on level 0, 1, 2, 3
    "centre": 8,                    # per ring towards the middle
    "climb": (8, 14, 40),           # each square one level up, by own level
    "level": 4,                     # each square at the same level
    "down": 2,                      # each square lower down
    "wall": -3,                     # each square too high to climb
    "stuck": -80,                   # nowhere to go
    "fork": 400,                    # two or more winning squares at once
    "hold": 15,                     # one winning square: they must respond
}


def spot_value(square, board, just_moved, w):
    """How good it is to have a worker here. just_moved: its owner has just
    played, so a winning square next to it is a threat they must answer."""
    h = board >> (3 * square) & 7
    value = w["height"][h] + w["centre"] * CENTRE[square]
    ways = wins = 0
    for j in NEAR[square]:
        k = board >> (3 * j) & 7
        if k == 4 or k > h + 1:
            value += w["wall"]
            continue
        ways += 1
        if k == h + 1:
            value += w["climb"][h]
            wins += k == 3
        elif k == h:
            value += w["level"]
        else:
            value += w["down"]
    if not ways:
        value += w["stuck"]
    if just_moved and wins:
        value += w["fork"] if wins > 1 else w["hold"]
    return value


class Memo(dict):
    """A dictionary that works out missing answers, with a size limit."""
    __slots__ = ("make", "limit")

    def __init__(self, make, limit):
        super().__init__()
        self.make, self.limit = make, limit

    def __missing__(self, key):
        if len(self) >= self.limit:
            self.clear()
        value = self[key] = self.make(key)
        return value


def spot_facts(square, board):
    """(level, moves, builds, level-2 squares, level-3 squares) around a worker.
    Winning moves are left out: the search deals with those separately."""
    h = board >> (3 * square) & 7
    moves, builds, twos, threes = [], [], 0, 0
    for j in NEAR[square]:
        k = board >> (3 * j) & 7
        if k == 4:
            continue
        builds.append((j, BIT[j], INC[j]))
        if k == 3:
            threes |= BIT[j]
        elif k == 2:
            twos |= BIT[j]
        if k <= h + 1 and not (k == 3 and h == 2):
            moves.append((j, BIT[j]))
    return h, tuple(moves), tuple(builds), twos, threes


FACTS = [Memo(lambda b, i=i: spot_facts(i, b), 12_000) for i in range(N)]


def value_tables(w):
    return tuple([Memo(lambda b, i=i, m=m: spot_value(i, b, m, w), 40_000)
                  for i in range(N)] for m in (True, False))


VALUES = value_tables(WEIGHTS)


def used_up(board):
    """Squares that cannot be built on because the needed piece has run out."""
    heights = [board >> (3 * i) & 7 for i in range(N)]
    mask = 0
    for level, supply in SUPPLY.items():
        if sum(h >= level for h in heights) >= supply:
            for i, h in enumerate(heights):
                if h == level - 1:
                    mask |= BIT[i]
    return mask


# --------------------------------- mirrors ----------------------------------
def _turned(i, s):
    r, c = divmod(i, SIZE)
    if s & 1:
        r = SIZE - 1 - r
    if s & 2:
        c = SIZE - 1 - c
    if s & 4:
        r, c = c, r
    return r * SIZE + c


TURN = [[_turned(i, s) for i in range(N)] for s in range(8)]
UNTURN = [[t.index(i) for i in range(N)] for t in TURN]


def mirrored(board, m1, m2, o1, o2):
    """The same position in a standard orientation, and which mirror it was."""
    cells = [(i, board >> (3 * i) & 7) for i in range(N) if board >> (3 * i) & 7]
    best = None
    for s in range(8):
        t = TURN[s]
        a, b, c, d = t[m1], t[m2], t[o1], t[o2]
        if a > b:
            a, b = b, a
        if c > d:
            c, d = d, c
        key = (sum(h << (3 * t[i]) for i, h in cells) << 20
               | a << 15 | b << 10 | c << 5 | d)
        if best is None or key < best[0]:
            best = key, s
    return best


def turn_code(code, table):
    return (table[code >> 10] << 10 | table[code >> 5 & 31] << 5
            | table[code & 31])


# ---------------------------------- search ----------------------------------
class OutOfTime(Exception):
    pass


# How many of the most promising turns are tried when little depth is left.
WIDTH = [0, 0, 9, 14, 22, 34, 60]
# How much less deeply later turns are searched: SHORTER[depth][turn number].
SHORTER = [[0 if d < 3 or i < 2 else
            min(d - 2, int(0.6 + (d ** 0.5) * ((i + 1) ** 0.5) / 3.2))
            for i in range(130)] for d in range(MAX_DEPTH + 40)]


class Search:
    def __init__(self, deadline, values=None, width=WIDTH, shorter=SHORTER,
                 use_pass=True, table_limit=700_000, max_nodes=None):
        self.deadline = deadline
        self.moved_value, self.waiting_value = values or VALUES
        self.width, self.shorter, self.use_pass = width, shorter, use_pass
        self.table = {}                 # position -> (depth, kind, score, turn)
        self.table_limit = table_limit
        self.liked = {}                 # turns that worked well elsewhere
        self.nodes = self.scored = 0
        self.max_nodes = max_nodes
        self.progress = {"depth": 0, "lines": [], "done": False}

    def turns(self, board, m1, m2, o1, o2, built):
        """All turns that do not let the opponent win at once.

        Each is one integer, score << 15 | from << 10 | to << 5 | build, so
        sorting them sorts by score. Returns (turns, must_block)."""
        area, facts, bits = AREA, FACTS, BIT
        moved, waiting = self.moved_value, self.waiting_value
        f1, f2 = facts[o1][board & area[o1]], facts[o2][board & area[o2]]
        theirs = bits[o1] | bits[o2]
        lose = grow = 0         # squares they win on / could win on if raised
        if f1[0] == 2:
            lose, grow = f1[4], f1[3]
        if f2[0] == 2:
            lose |= f2[4]
            grow |= f2[3]
        lose &= ~theirs
        gone = used_up(board) if built >= 22 else 0
        w1, w2 = waiting[o1], waiting[o2]
        a1, a2 = area[o1], area[o2]
        found = []
        add = found.append
        for start, partner in ((m1, m2), (m2, m1)):
            here = facts[start][board & area[start]]
            pbit = bits[partner]
            taken = theirs | pbit
            closed = taken | gone
            open_wins = lose & ~pbit
            vp, ap = moved[partner], area[partner]
            rest = {}           # everything in the score except the mover
            for end, ebit in here[1]:
                if ebit & taken:
                    continue
                danger = open_wins & ~ebit
                spot = area[end]
                value = moved[end]
                head = start << 10 | end << 5
                if danger:
                    if danger & (danger - 1):
                        continue            # cannot stop two at once
                    no = ~danger            # must build exactly there
                else:
                    no = grow
                no |= closed
                for b, bbit, inc in facts[end][board & spot][2]:
                    if bbit & no:
                        continue
                    after = board + inc
                    if b in rest:
                        other = rest[b]
                    else:
                        other = rest[b] = (vp[after & ap] - w1[after & a1]
                                           - w2[after & a2])
                    add((value[after & spot] + other) << 15 | head | b)
        self.scored += len(found)
        return found, lose & ~(bits[m1] | bits[m2])

    def look(self, board, m1, m2, o1, o2, built, depth, alpha, beta, ply,
             static, passed=False):
        """Best score for the player to move (negamax, principal variation).
        The player to move never has an immediate win here: the turn before
        would have been left out."""
        self.nodes += 1
        if not self.nodes & 31 and time.perf_counter() > self.deadline:
            raise OutOfTime
        if self.max_nodes and self.nodes > self.max_nodes:
            raise OutOfTime
        if WIN - ply <= alpha:              # already have a quicker win
            return WIN - ply

        first = side = 0
        key = None
        if depth > 1:
            if ply <= 2 and built < 12:
                key, side = mirrored(board, m1, m2, o1, o2)
            else:
                key = board << 20 | m1 << 15 | m2 << 10 | o1 << 5 | o2
            seen = self.table.get(key)
            if seen:
                old_depth, kind, score, first = seen
                sure = score > SURE or score < -SURE
                if sure:
                    score += -ply if score > 0 else ply
                if old_depth >= depth or sure:
                    if (kind == 0 or (kind > 0 and score >= beta)
                            or (kind < 0 and score <= alpha)):
                        return score
                if side and first:
                    first = turn_code(first, UNTURN[side])

        found, must_block = self.turns(board, m1, m2, o1, o2, built)
        if not found:
            if must_block or has_turn(board, m1, m2, o1, o2, built):
                return ply + 2 - WIN        # they win next turn
            return ply - WIN                # cannot move and build: lost
        if must_block:
            depth += 1                      # forced replies are cheap: go on
        if depth <= 1:
            return max(found) >> 15

        # If even passing would keep us above beta, a real turn surely will.
        if (self.use_pass and not passed and not must_block and depth >= 3
                and static >= beta and beta - alpha == 1 and beta < SURE):
            score = -self.look(board, o1, o2, m1, m2, built,
                               depth - 2 - depth // 4, -beta, 1 - beta,
                               ply + 1, -static, True)
            if score >= beta:
                return beta if score > SURE else score

        liked = self.liked
        if depth >= 3 and liked:
            get = liked.get
            order = sorted(found, key=lambda x: (x >> 15) + get(x & 32767, 0),
                           reverse=True)
        else:
            order = sorted(found, reverse=True)
        if first:
            for i, x in enumerate(order):
                if x & 32767 == first:
                    if i:
                        del order[i]
                        order.insert(0, x)
                    break

        width = self.width[depth] if depth < len(self.width) else 999
        shorter = self.shorter[depth]
        best, best_turn, start_alpha = -WIN, 0, alpha
        for i, x in enumerate(order):
            # Never give up on a position as lost without trying everything.
            if i >= width and best > -SURE:
                break
            code = x & 32767
            score0 = x >> 15
            start, end, b = code >> 10, code >> 5 & 31, code & 31
            partner = m2 if start == m1 else m1
            n1, n2 = (end, partner) if end < partner else (partner, end)
            after, left = board + INC[b], depth - 1
            if i == 0:
                score = -self.look(after, o1, o2, n1, n2, built + 1, left,
                                   -beta, -alpha, ply + 1, -score0)
            else:
                cut = 0 if must_block else shorter[i]
                score = -self.look(after, o1, o2, n1, n2, built + 1, left - cut,
                                   -alpha - 1, -alpha, ply + 1, -score0)
                if cut and score > alpha:
                    score = -self.look(after, o1, o2, n1, n2, built + 1, left,
                                       -alpha - 1, -alpha, ply + 1, -score0)
                if alpha < score < beta:
                    score = -self.look(after, o1, o2, n1, n2, built + 1, left,
                                       -beta, -alpha, ply + 1, -score0)
            if score > best:
                best, best_turn = score, code
                if score > alpha:
                    alpha = score
                    if score >= beta:
                        if i:
                            liked[code] = min(60, liked.get(code, 0) + depth)
                        break

        if key is None:                     # only got here to answer a threat
            return best
        kind = 1 if best >= beta else 0 if best > start_alpha else -1
        score = best
        if best > SURE:
            score += ply
        elif best < -SURE:
            score -= ply
        table = self.table
        if len(table) >= self.table_limit:
            table.clear()
        if side:
            best_turn = turn_code(best_turn, TURN[side])
        table[key] = depth, kind, score, best_turn
        return best

    def report(self, depth, lines, done=False):
        """Publish the findings so far, for hints. Other threads read this."""
        self.progress = {"depth": depth, "lines": lines, "done": done}

    def best(self, board, m1, m2, o1, o2, max_depth=MAX_DEPTH, lines=1, only=None):
        """Search deeper and deeper until time is up.
        Returns (turn code or None, score, depth completed).

        lines: how many of the best turns to score exactly.
        only: if given, a test that says which turn codes to consider."""
        built = sum(board >> (3 * i) & 7 for i in range(N))
        found, _ = self.turns(board, m1, m2, o1, o2, built)
        if only:
            found = [x for x in found if only(x & 32767)]
        if not found:
            return None, 2 - WIN, 1
        order = sorted(found, reverse=True)
        choice, result, done = order[0] & 32767, order[0] >> 15, 1
        self.report(1, [turn_line(x & 32767, x >> 15) for x in order[:lines]])
        if len(order) == 1 and lines == 1:
            return choice, result, done
        try:
            for depth in range(2, max_depth + 1):
                top = []                    # best (score, turn) pairs so far
                for i, x in enumerate(order):
                    code = x & 32767
                    start, end, b = code >> 10, code >> 5 & 31, code & 31
                    partner = m2 if start == m1 else m1
                    n1, n2 = sorted((end, partner))
                    args = (board + INC[b], o1, o2, n1, n2, built + 1)
                    guess = -(x >> 15)
                    if len(top) < lines:
                        alpha = -WIN
                        score = -self.look(*args, depth - 1, -WIN, WIN, 1, guess)
                    else:
                        alpha = top[-1][0]
                        cut = self.shorter[depth][i] if alpha > -SURE else 0
                        score = -self.look(*args, depth - 1 - cut,
                                           -alpha - 1, -alpha, 1, guess)
                        if cut and score > alpha:
                            score = -self.look(*args, depth - 1,
                                               -alpha - 1, -alpha, 1, guess)
                        if score > alpha:
                            score = -self.look(*args, depth - 1,
                                               -WIN, -alpha, 1, guess)
                    if score > alpha:
                        top.append((score, x))
                        top.sort(key=lambda pair: -pair[0])
                        del top[lines:]
                        result, choice = top[0][0], top[0][1] & 32767
                first = [x for _, x in top]
                order = first + [x for x in order if x not in first]
                done = depth
                self.report(depth, [turn_line(x & 32767, score) for score, x in top])
                if abs(result) > SURE:      # proven, nothing left to find
                    break
        except OutOfTime:
            pass
        return choice, result, done


def has_turn(board, m1, m2, o1, o2, built):
    """Is there any legal turn at all, good or bad (apart from winning)?"""
    gone = used_up(board) if built >= 22 else 0
    for start, partner in ((m1, m2), (m2, m1)):
        taken = BIT[partner] | BIT[o1] | BIT[o2]
        for end, ebit in FACTS[start][board & AREA[start]][1]:
            if not ebit & taken:
                for _, bbit, _ in FACTS[end][board & AREA[end]][2]:
                    if not bbit & (taken | gone):
                        return True
    return False


# --------------------------- what the game calls ----------------------------
def limit_seconds(value):
    """Turn user input into a safe thinking time."""
    if isinstance(value, bool):
        raise ValueError("Thinking time must be a number of seconds.")
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Thinking time must be a number of seconds.") from None
    if value != value:
        raise ValueError("Thinking time must be a number of seconds.")
    return min(MAX_SECONDS, max(MIN_SECONDS, value))


def _index(cell):
    return cell[0] * SIZE + cell[1]


def _cell(i):
    return divmod(i, SIZE)


def _read(game):
    board = sum(h << (3 * _index(cell)) for cell, h in game.heights.items())
    mine = sorted(map(_index, game.workers[game.turn]))
    theirs = sorted(_index(c) for p, w in game.workers.items()
                    if p != game.turn for c in w)
    return board, mine, theirs


def choose_turn(game, seconds=DEFAULT_SECONDS, started=None, **options):
    """Pick a turn for whoever is to play. Returns (turn, info).

    started, if given, is called with the Search, so that another thread can
    stop it early by setting its deadline to 0."""
    began = time.perf_counter()
    legal = game.legal_turns()
    info = {"depth": 1, "positions": len(legal), "forced": None}
    for turn in legal:
        if turn[2] is None:
            info.update(forced="win", seconds=0.0)
            return turn, info
    board, mine, theirs = _read(game)
    # Stop slightly early so the whole reply fits in the allowed time.
    search = Search(began + seconds * 0.98 - 0.01, **options)
    if started:
        started(search)
    code, score, depth = search.best(board, *mine, *theirs)
    if code is None:                        # every turn loses: play on anyway
        turn = random.choice(legal)
    else:
        turn = _cell(code >> 10), _cell(code >> 5 & 31), _cell(code & 31)
    info.update(depth=depth, positions=search.scored + len(legal),
                forced="win" if score > SURE else "loss" if score < -SURE else None,
                seconds=round(time.perf_counter() - began, 2))
    return turn, info


def _pairs(free):
    return [(a, b) for a in free for b in free if a < b]


def _start_value(m, o):
    """Score of an empty board just after 'm' has been placed."""
    moved, waiting = VALUES
    return moved[m[0]][0] + moved[m[1]][0] - waiting[o[0]][0] - waiting[o[1]][0]


def _touching(m, o):
    """Prefer workers near, but not on top of, the others."""
    far = lambda a, b: max(abs(a // SIZE - b // SIZE), abs(a % SIZE - b % SIZE))
    return -sum(far(a, b) for a in m for b in o)


def choose_places(game, seconds=DEFAULT_SECONDS, started=None):
    """Pick squares for both of the computer's workers."""
    search = Search(time.perf_counter() + min(seconds, 10.0) * 0.98 - 0.01)
    if started:
        started(search)
    pair = study_places(game, search)
    if not any(game.workers.values()):      # same idea, but not always the same
        t = random.choice(TURN)
        pair = t[pair[0]], t[pair[1]]
    return [_cell(i) for i in pair]


def study_places(game, search):
    """Best pair of squares for whoever is placing, keeping any worker they
    have already placed. Works until the search's time is up."""
    _, mine, theirs = _read(game)
    free = [i for i in range(N) if i not in theirs]
    pairs = [m for m in _pairs(free) if all(i in m for i in mine)]
    rank = lambda m, o: (_start_value(m, o), _touching(m, o))
    if theirs:                              # placing second; they play first
        tries = sorted(pairs, key=lambda m: rank(m, theirs), reverse=True)[:12]
        cases = [(m, [theirs]) for m in tries]
        sign = -1
    else:                                   # placing first; we play first
        unique = {}
        for m in pairs:
            unique.setdefault(min(tuple(sorted((t[m[0]], t[m[1]]))) for t in TURN), m)
        tries = sorted(unique.values(), reverse=True, key=moved_sum)[:8]
        cases = []
        for m in tries:
            left = [i for i in free if i not in m]
            cases.append((m, sorted(_pairs(left), key=lambda o: rank(o, m),
                                    reverse=True)[:4]))
        sign = 1
    choice = tries[0]

    def line(pair, score):
        return {"place": [_cell(i) for i in pair if i not in mine],
                **describe(score)}

    search.report(1, [line(choice, 0)])
    try:
        for depth in range(2, 12):
            best = -WIN * 2
            pick = choice
            for m, replies in cases:
                worst = WIN * 2
                for o in replies:
                    a, b = (m, o) if sign > 0 else (o, m)
                    score = sign * search.look(0, *a, *b, 0, depth, -WIN, WIN, 0, 0)
                    worst = min(worst, score)
                    if worst <= best:
                        break
                if worst > best:
                    best, pick = worst, m
            choice = pick
            search.report(depth, [line(choice, best)])
    except OutOfTime:
        pass
    return choice


def study(game, search, start=None, end=None, lines=3):
    """Work out hints for whoever is to play, until the search's time is up.
    start and end narrow it to turns with that worker and that move.
    The findings appear in search.progress as they improve."""
    if game.placing:
        study_places(game, search)
    else:
        fits = lambda t: (start in (None, t[0])) and (end in (None, t[1]))
        legal = [t for t in game.legal_turns() if fits(t)]
        wins = [t for t in legal if t[2] is None]
        if wins:
            search.report(1, [{"from": f, "to": t, "build": None, **describe(WIN)}
                              for f, t, _ in wins[:lines]])
        else:
            board, mine, theirs = _read(game)
            only = lambda code: fits((_cell(code >> 10), _cell(code >> 5 & 31)))
            code, _, _ = search.best(board, *mine, *theirs, lines=lines, only=only)
            if code is None:                # every one of these turns loses
                search.report(1, [{"from": f, "to": t, "build": b,
                                   **describe(2 - WIN)} for f, t, b in legal[:1]])
    search.progress = {**search.progress, "done": True}


# Ratings, by how much of your chance to win a turn gives away (at most).
RATINGS = ((0.0, "best"), (0.02, "great"), (0.05, "good"),
           (0.10, "inaccuracy"), (0.20, "mistake"), (1.0, "blunder"))
RATE_SECONDS = 2.0


def chance(line):
    """Rough chance to win, 0 to 1. The page's balance bar uses the same curve."""
    if line["forced"]:
        return 1.0 if line["forced"] == "win" else 0.0
    return 1 / (1 + math.exp(-line["score"] / 3))


class Review:
    """Lets another thread stop a rating early."""
    search, stopped = None, False

    def stop(self):
        self.stopped = True
        if self.search:
            self.search.deadline = 0


def rate(game, turn, seconds=RATE_SECONDS, loses=False, review=None):
    """Compare a turn with the best one. game is the position before it.
    loses: the turn is already known to lose by force (the computer found a win).
    Returns {"label", "score", "forced"}; the score is for the turn played."""
    result = lambda label, line: {"label": label, "score": line["score"],
                                  "forced": line["forced"]}
    if turn[2] is None:
        return result("best", describe(WIN))
    review = review or Review()
    board, mine, theirs = _read(game)
    began, table = time.perf_counter(), {}
    lost = describe(2 - WIN)

    def look(until, max_depth=MAX_DEPTH, only=None):
        """Best line found at each depth. None at all: every turn loses."""
        found = {}
        # With lines=1, best() does not look ahead when there is a single turn
        # to consider: it only needs to pick it. Here its true score matters,
        # so then ask for two lines, which always searches.
        for lines in (2,) if only else (1, 2):
            search = review.search = Search(began + until, table_limit=300_000)
            if review.stopped:
                search.deadline = 0
            search.table = table
            search.report = lambda depth, lines, done=False: found.update(
                {depth: lines[0]})
            search.best(board, *mine, *theirs, max_depth=max_depth, only=only,
                        lines=lines)
            if not found or max(found) > 1:
                break
        return found or {1: lost}

    code = _index(turn[0]) << 10 | _index(turn[1]) << 5 | _index(turn[2])
    can_win = any(build is None for _, _, build in game.legal_turns())
    if can_win:
        best = {1: describe(WIN)}
    elif loses:                             # would any other turn have held?
        best = look(seconds, only=lambda c: c != code)
    else:
        best = look(seconds * 0.55)
    depth = max(best)
    top = best[depth]
    if top["forced"] == "loss":
        return result("lost", lost)         # nothing could have saved the game
    if loses:
        return result("blunder", lost)
    same = (top.get("from"), top.get("to"), top.get("build")) == turn
    if same:
        line = top
    else:
        # Compare at equal depth, unless the best turn is already proven.
        played = look(seconds, MAX_DEPTH if top["forced"] else depth,
                      lambda c: c == code)
        line = played[max(played)]
        if not top["forced"]:
            top = best.get(max(played), top)
    if line["forced"] == "loss":
        return result("blunder", line)      # from a game you could still play
    if same:
        return result("best", line)
    given = chance(top) - chance(line)
    label = next(name for limit, name in RATINGS if given <= limit)
    if top["forced"] == "win" and line["forced"] != "win":      # a missed win
        if can_win and label != "blunder":
            label = "mistake"
        elif label in ("best", "great", "good"):
            label = "inaccuracy"
    return result(label, line)


def describe(score):
    """A score for people: 1.0 is worth about one level of height."""
    return {"score": round(max(-99, min(99, score / 40)), 1),
            "forced": "win" if score > SURE else "loss" if score < -SURE else None}


def turn_line(code, score):
    return {"from": _cell(code >> 10), "to": _cell(code >> 5 & 31),
            "build": _cell(code & 31), **describe(score)}


def moved_sum(m):
    return VALUES[0][m[0]][0] + VALUES[0][m[1]][0]
