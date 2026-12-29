"""Computer player: searches the rest of the current round with alpha-beta.

It never looks at the bag, so it stops at the end of the round, where the next
tiles become random, and judges the position there with `leaf`.

Everything is a plain tuple so that positions are quick to copy and look up:
  board    = (lines, wall, floor, score)
             lines: 0 when empty, otherwise color * 8 + count; wall: 25-bit mask
  position = (factories, center, first, mover's board, other's board)
             factories/center: tile counts by color
             first: who took the first-player marker, 1 mover, -1 other, 0 nobody
Values are whole hundredths of a point, from the mover's point of view.
"""
import time
from collections import namedtuple

from .game import CENTER, COLORS, FIRST, FLOOR, PENALTIES, wall_column

WIN = 100_000       # outweighs any score, so a certain win always comes first
FIRST_VALUE = 100   # estimated worth of starting the next round
SOLVED = 99         # stored depth of a result that reached the end of the round
MAX_TABLE = 600_000
MAX_CACHE = 300_000
EMPTY = (0,) * COLORS
LOST = [sum(PENALTIES[:n]) for n in range(len(PENALTIES) + 1)]
BIT = [[1 << (r * 5 + wall_column(r, c)) for c in range(COLORS)] for r in range(5)]
ROWS = [sum(1 << (r * 5 + c) for c in range(5)) for r in range(5)]
COLUMNS = [sum(1 << (r * 5 + c) for r in range(5)) for c in range(5)]
SETS = [sum(BIT[r][k] for r in range(5)) for k in range(COLORS)]
# Estimated worth of having n of the 5 tiles that a bonus needs.
ROW_PLAN = [0, 10, 30, 60, 100, 200]
COLUMN_PLAN = [0, 20, 80, 200, 400, 700]
SET_PLAN = [0, 20, 100, 250, 550, 1000]

# line: the expected moves from here, as (0 mover / 1 other, color, count, row).
Result = namedtuple("Result", "move value depth positions solved line")
# settled/running: estimates with the round over / still going.
# final: score if the game ends now. rows: completed wall rows.
Worth = namedtuple("Worth", "settled running final rows")


class Cancelled(Exception):
    pass


class OutOfTime(Exception):
    pass


def tile_points(wall, row, col):
    def run(dr, dc):
        n, r, c = 0, row + dr, col + dc
        while 0 <= r < 5 and 0 <= c < 5 and wall >> (r * 5 + c) & 1:
            n, r, c = n + 1, r + dr, c + dc
        return n
    across, down = 1 + run(0, -1) + run(0, 1), 1 + run(-1, 0) + run(1, 0)
    return (across if across > 1 else 0) + (down if down > 1 else 0) or 1


def appraise(board):
    """Score a board as if the round ended now, and estimate its prospects."""
    lines, wall, floor, score = board
    partial = []
    for row, line in enumerate(lines):
        if line and line & 7 == row + 1:
            wall |= BIT[row][line >> 3]
            score += tile_points(wall, row, wall_column(row, line >> 3))
        elif line:
            partial.append((row, line >> 3, line & 7))
    score -= LOST[floor]
    rows = sum(wall & m == m for m in ROWS)
    bonus = (2 * rows + 7 * sum(wall & m == m for m in COLUMNS)
             + 10 * sum(wall & m == m for m in SETS))
    plan = (sum(ROW_PLAN[(wall & m).bit_count()] for m in ROWS)
            + sum(COLUMN_PLAN[(wall & m).bit_count()] for m in COLUMNS)
            + sum(SET_PLAN[(wall & m).bit_count()] for m in SETS))
    for row, color, count in partial:
        points = tile_points(wall, row, wall_column(row, color))
        plan += int(60 * (count / (row + 1)) ** 2 * (points + 1))
    kept = max(0, score)
    return Worth(kept * 100 + plan, score * 100 + plan, kept + bonus, rows)


def tile_counts(tiles):
    return tuple(tiles.count(c) for c in range(COLORS))


def source_index(game, tiles):
    """The real source a searched move takes from: `tiles` is None for the center."""
    if tiles is None:
        return CENTER
    return next(i for i, f in enumerate(game.factories) if tile_counts(f) == tiles)


def position_from(game):
    """Convert a real game, seen by the player whose turn it is."""
    def board(p):
        lines = tuple(x[0] * 8 + len(x) if x else 0 for x in p.lines)
        wall = sum(1 << (r * 5 + c) for r in range(5) for c in range(5) if p.wall[r][c])
        return lines, wall, len(p.floor), p.score

    first = 0
    if not game.marker_in_center:
        first = 1 if game.next_first == game.turn else -1
    return (tuple(sorted(tile_counts(f) for f in game.factories if f)), tile_counts(game.center),
            first, board(game.players[game.turn]), board(game.players[1 - game.turn]))


class Search:
    def __init__(self, cancelled=lambda: False):
        self.cancelled = cancelled
        self.deadline = None
        self.positions = 0
        self.cut = False     # did the current subtree stop before the round ended?
        self.table = {}      # position -> (depth, value, bound, move, cut)
        self.worths = {}
        self.options = {}

    def worth(self, board):
        w = self.worths.get(board)
        if w is None:
            if len(self.worths) > MAX_CACHE:
                self.worths.clear()
            w = self.worths[board] = appraise(board)
        return w

    def placements(self, board, color, count):
        """Every (row, resulting board, estimate) for `count` tiles of `color`."""
        key = board, color, count
        out = self.options.get(key)
        if out is None:
            if len(self.options) > MAX_CACHE:
                self.options.clear()
            lines, wall, floor, score = board
            out = []
            for row, line in enumerate(lines):
                have = line & 7
                if (have > row or have and line >> 3 != color
                        or wall & BIT[row][color]):
                    continue
                total = min(row + 1, have + count)
                spilled = min(7, floor + have + count - total)
                new = (lines[:row] + (color * 8 + total,) + lines[row + 1:],
                       wall, spilled, score)
                out.append((row, new, self.worth(new).running))
            new = lines, wall, min(7, floor + count), score
            out.append((FLOOR, new, self.worth(new).running))
            self.options[key] = out
        return out

    def children(self, position):
        """List of (estimate, move, next position); a move is (tiles, color, row)
        with tiles None for the center."""
        factories, center, first, me, other = position
        out, seen = [], None
        for i, tiles in enumerate(factories):
            if tiles == seen:
                continue  # an identical factory gives identical moves
            seen = tiles
            rest = factories[:i] + factories[i + 1:]
            for color, count in enumerate(tiles):
                if count:
                    mid = [a + b for a, b in zip(center, tiles)]
                    mid[color] = center[color]
                    mid = tuple(mid)
                    for row, new, guess in self.placements(me, color, count):
                        out.append((guess, (tiles, color, row),
                                    (rest, mid, -first, other, new)))
        if center != EMPTY:
            bonus = 0
            if not first:
                me = me[0], me[1], min(7, me[2] + 1), me[3]
                first, bonus = 1, FIRST_VALUE
            for color, count in enumerate(center):
                if count:
                    mid = center[:color] + (0,) + center[color + 1:]
                    for row, new, guess in self.placements(me, color, count):
                        out.append((guess + bonus, (None, color, row),
                                    (factories, mid, -first, other, new)))
        out.sort(key=lambda child: -child[0])
        return out

    def leaf(self, position, done):
        _, _, first, me, other = position
        a, b = self.worth(me), self.worth(other)
        if a.rows or b.rows:  # the game ends with this round
            value = (a.final - b.final) * 100
            if done:
                mine, theirs = (a.final, a.rows), (b.final, b.rows)
                value += WIN * ((mine > theirs) - (mine < theirs))
            return value
        if done:
            return a.settled - b.settled + first * FIRST_VALUE
        return a.running - b.running + first * FIRST_VALUE

    def value(self, position, depth, alpha, beta):
        self.positions += 1
        if self.positions & 255 == 0:
            if self.cancelled():
                raise Cancelled
            if self.deadline and time.monotonic() > self.deadline:
                raise OutOfTime
        if not position[0] and position[1] == EMPTY:
            return self.leaf(position, True)
        if depth == 0:
            self.cut = True
            return self.leaf(position, False)

        favorite = None
        known = self.table.get(position)
        if known:
            stored, value, bound, favorite, cut = known
            if stored >= depth and (bound == 0 or bound > 0 and value >= beta
                                    or bound < 0 and value <= alpha):
                self.cut |= cut
                return value

        children = self.children(position)
        if favorite:
            children.sort(key=lambda child: child[1] != favorite)
        outer_cut, self.cut = self.cut, False
        best, best_move, low = -10 * WIN, None, alpha
        for i, (_, move, child) in enumerate(children):
            if i:  # expect the first move to be best: just check the rest aren't better
                value = -self.value(child, depth - 1, -low - 1, -low)
                if low < value < beta:
                    value = -self.value(child, depth - 1, -beta, -low)
            else:
                value = -self.value(child, depth - 1, -beta, -low)
            if value > best:
                best, best_move = value, move
                low = max(low, value)
                if low >= beta:
                    break
        if len(self.table) > MAX_TABLE:
            self.table.clear()
        bound = 1 if best >= beta else -1 if best <= alpha else 0
        self.table[position] = (depth if self.cut else SOLVED, best, bound,
                                best_move, self.cut)
        self.root_move = best_move  # the root finishes last, so its move is what remains
        self.cut |= outer_cut
        return best


    def line(self, position, limit=6):
        """Follow the best moves found so far, for as long as they are exact."""
        out = []
        while len(out) < limit:
            known = self.table.get(position)
            if not known or known[2] != 0:
                break
            move = known[3]
            tiles, color, row = move
            out.append((len(out) % 2, color, (tiles or position[1])[color], row))
            position = next(c for _, m, c in self.children(position) if m == move)
        return out


def choose_move(game, seconds, cancelled=lambda: False, report=None, stop_if_forced=True,
                search=None):
    """Search one turn deeper at a time; return the deepest finished answer.

    `report` is called with the Result of every finished depth.
    """
    deadline = time.monotonic() + seconds
    position = position_from(game)
    search = search or Search(cancelled)  # pass one in to keep what it learns
    only_move = len(game.legal_moves()) == 1
    result = None
    while True:
        depth = result.depth + 1 if result else 1
        search.cut = False
        try:
            value = search.value(position, depth, -10 * WIN, 10 * WIN)
        except OutOfTime:
            return result._replace(positions=search.positions)
        tiles, color, row = search.root_move
        result = Result((source_index(game, tiles), color, row), value, depth, search.positions,
                        not search.cut, search.line(position))
        if report:
            report(result)
        search.deadline = deadline  # the first depth always finishes
        if result.solved or only_move and stop_if_forced or time.monotonic() > deadline:
            return result
