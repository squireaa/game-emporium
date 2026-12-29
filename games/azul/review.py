"""Rates a move the way chess sites do: by how much it lowers your chance to win.

The best move and the one played are searched to the same depth, so that their
values can be compared, and both values are turned into a chance to win.
"""
import math
import time
from collections import namedtuple

from .ai import WIN, OutOfTime, Search, position_from, source_index, tile_counts
from .game import CENTER

# Points of lead that move the chance to win from 50% to 73%. It fits the results of
# games the computer played against itself; the page's evaluation bar uses it too.
SCALE = 8
# Largest drop in the chance to win for each rating (chess.com's limits).
LIMITS = [(0.02, "great"), (0.05, "good"), (0.10, "inaccuracy"), (0.20, "mistake")]

# before/after: chance to win with the best move / with the move played.
# lost: points given up, or None when a certain win or loss makes them meaningless.
Review = namedtuple("Review", "rating before after lost best depth solved")


def chance(value):
    if abs(value) > WIN / 2:
        return float(value > 0)
    return 1 / (1 + math.exp(-value / 100 / SCALE))


def rate(best, played):
    """Rating for a move worth `played` when the best one is worth `best`."""
    if played >= best:
        return "best"
    drop = chance(best) - chance(played)
    return next((name for limit, name in LIMITS if drop <= limit), "blunder")


def review(game, move, seconds):
    """Rate `move`, played by the player whose turn it is in `game`."""
    deadline = time.monotonic() + seconds
    search, root = Search(), position_from(game)
    source, color, row = move
    tiles = None if source == CENTER else tile_counts(game.factories[source])
    after = next(p for _, m, p in search.children(root) if m == (tiles, color, row))
    depth, solved = 0, False
    while not solved and (depth < 2 or time.monotonic() < deadline):
        search.cut = False
        try:
            value = search.value(root, depth + 1, -10 * WIN, 10 * WIN)
            best_move = search.root_move
            reply = -search.value(after, depth, -10 * WIN, 10 * WIN)
        except OutOfTime:
            break
        best, played, depth, solved = value, reply, depth + 1, not search.cut
        choice = (source_index(game, best_move[0]), *best_move[1:])
        if depth == 2:
            search.deadline = deadline  # the first two depths always finish
    played = min(best, played)
    certain = max(abs(best), abs(played)) > WIN / 2
    return Review(rate(best, played), chance(best), chance(played),
                  None if certain else (best - played) / 100, choice, depth, solved)
