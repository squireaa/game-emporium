"""Toy Skirmish: rules engine and random computer player (no I/O)."""
from __future__ import annotations

import copy
import random
from collections import Counter
from dataclasses import dataclass, field
from typing import NamedTuple, Optional

HUMAN, COMPUTER = 0, 1
# Rule versions. DRAW_THEN_PLAY: each turn opens with a free draw, then you play a piece.
# DRAW_OR_PLAY: each turn you either draw 2 or play a piece.
DRAW_THEN_PLAY, DRAW_OR_PLAY = MODES = ("then", "or")
HAND_LIMIT = 8
START_HANDS = (3, 4)  # first player, second player
SET_ASIDE = 4  # pieces removed unseen from each deck
STARS_TO_WIN = 7
JOKER = 0


class Unit(NamedTuple):
    name: str
    icon: str
    strength: int  # JOKER takes any enemy spot, and any enemy can take its spot
    power: str


COPIES = 3
UNITS = {
    "ducky": Unit("Ducky", "🦆", JOKER, "Beats any piece, but any piece beats it."),
    "skeleton": Unit("Skeleton", "💀", 1, "Draw 2 pieces."),
    "soldier": Unit("Soldier", "🪖", 2, "You may play 1 more piece, power included."),
    "knight": Unit("Knight", "⚔️", 3, "You may remove 1 enemy next to it."),
    "monkey": Unit("Monkey", "🐵", 4, "Can land anywhere, even unconnected (except the enemy castle)."),
    "robot": Unit("Robot", "🤖", 5, "Discard a random piece from the enemy hand."),
    "unicorn": Unit("Unicorn", "🦄", 6, "Draw 1 piece."),
    "dinosaur": Unit("Dinosaur", "🦖", 7, "No power, just strength."),
}

# Spots as (x, y) percentages: seven even rows, from the computer's nest (top) to yours.
# Rows 1, 3, 5 and 7 reach the board's full width. Symmetric under a half turn.
NODES = {
    "a": (10, 8), "north": (50, 8), "b": (90, 8),
    "c": (34, 22), "d": (66, 22),
    "e": (10, 36), "f": (90, 36),
    "g": (22, 50), "h": (50, 50), "i": (78, 50),
    "j": (10, 64), "k": (90, 64),
    "l": (34, 78), "m": (66, 78),
    "n": (10, 92), "south": (50, 92), "o": (90, 92),
}
NESTS = {HUMAN: "south", COMPUTER: "north"}
# What players call the spots: rows A to G counted from your castle, numbered left to right.
LABELS = {}
for _row, _y in zip("ABCDEFG", sorted({y for _, y in NODES.values()}, reverse=True)):
    _spots = sorted((x, n) for n, (x, y) in NODES.items() if y == _y and n not in NESTS.values())
    LABELS.update({n: f"{_row}{i}" for i, (_, n) in enumerate(_spots, 1)})
OUTPOSTS = ("e", "f", "j", "k")  # brown: landing here may return another of your pieces to hand
EDGES = [
    ("north", "a"), ("north", "b"), ("a", "c"), ("b", "d"),
    ("c", "e"), ("c", "g"), ("c", "h"), ("d", "h"), ("d", "i"), ("d", "f"),
    ("e", "g"), ("f", "i"), ("g", "j"), ("i", "k"),
    ("j", "l"), ("g", "l"), ("h", "l"), ("h", "m"), ("i", "m"), ("k", "m"),
    ("l", "n"), ("m", "o"), ("n", "south"), ("o", "south"),
]
# Plots: hold every corner at once to collect the stars inside. Corners go round in order.
PLOTS = {
    ("a", "c", "h", "d", "b"): 3,
    ("c", "e", "g"): 1, ("d", "f", "i"): 1,
    ("c", "g", "l", "h"): 2, ("d", "h", "m", "i"): 2,
    ("g", "j", "l"): 1, ("i", "k", "m"): 1,
    ("l", "n", "o", "m", "h"): 3,
}
NEIGHBOURS = {n: set() for n in NODES}
for _p, _q in EDGES:
    NEIGHBOURS[_p].add(_q)
    NEIGHBOURS[_q].add(_p)


class Move(NamedTuple):
    kind: str  # "draw", "play", "swat", "recall", "skip" or "pass"
    unit: Optional[str] = None
    node: Optional[str] = None


class Piece(NamedTuple):
    owner: int
    unit: str


def beats(attacker: str, defender: str) -> bool:
    a, d = UNITS[attacker].strength, UNITS[defender].strength
    return a == JOKER or d == JOKER or a > d


@dataclass
class Game:
    rng: random.Random = field(default_factory=random.Random)
    mode: str = DRAW_OR_PLAY
    first: Optional[int] = None  # who starts; None leaves it to chance

    def __post_init__(self):
        self.current = self.rng.choice((HUMAN, COMPUTER)) if self.first is None else self.first
        # Public bounds on how many of each unit are in a hand: recalled pieces are known to
        # be there, and passing up a win shows a player lacked the pieces that would have won.
        self.at_least = [dict.fromkeys(UNITS, 0) for _ in range(2)]
        self.at_most = [dict.fromkeys(UNITS, COPIES) for _ in range(2)]
        self.hands = [[], []]
        self.decks = []
        for player in (HUMAN, COMPUTER):
            deck = [unit for unit in UNITS for _ in range(COPIES)]
            self.rng.shuffle(deck)
            self.decks.append(deck[SET_ASIDE:])
            self._draw(player, START_HANDS[player != self.current])
        self.stacks = {n: [] for n in NODES if n not in NESTS.values()}
        self.stars = [0, 0]
        self.claimed = {}  # plot -> player who collected it
        # "turn": play a piece (or draw, in DRAW_OR_PLAY). "extra": soldier's bonus play. "swat": knight's target.
        # "recall": a brown spot's returning piece.
        self.phase = "turn"
        self.source = None  # spot whose knight is swatting, or whose brown square is recalling
        self.pending = []  # brown spots landed on this turn, used once other powers are done
        self.discards = [[], []]  # by owner; public
        self.over = False
        self.winner = None  # stays None on a draw
        self.reason = ""
        self.before = None  # copy of the game at the start of the human's latest turn, for undo
        self.version = 0  # number of moves made
        self.last = None  # {"player", "text", "node"} for the latest move
        self.log = []  # every "last", oldest first
        self.drawn = None  # piece drawn at the start of this turn
        self.idle = 0  # passes in a row made without drawing
        self._begin_turn(self.current)

    # ----- queries -----
    def top(self, node) -> Optional[Piece]:
        stack = self.stacks.get(node)
        return stack[-1] if stack else None

    def owns(self, player, node) -> bool:
        piece = self.top(node)
        return piece is not None and piece.owner == player

    def reachable(self, player) -> set:
        """Slots touching the player's nest or a friendly chain back to it."""
        frontier, seen, reach = [NESTS[player]], {NESTS[player]}, set()
        while frontier:
            for n in NEIGHBOURS[frontier.pop()]:
                reach.add(n)
                if n not in seen and self.owns(player, n):
                    seen.add(n)
                    frontier.append(n)
        return reach - {NESTS[player]}

    def swat_targets(self, player, node) -> list:
        return [n for n in sorted(NEIGHBOURS[node]) if self.owns(1 - player, n)]

    def recall_targets(self, player, node) -> list:
        if not self.owns(player, node) or len(self.hands[player]) >= HAND_LIMIT:
            return []
        return [n for n in self.stacks if n != node and self.owns(player, n)]

    def _plays(self) -> list:
        me, moves = self.current, []
        reach = self.reachable(me)
        for unit in sorted(set(self.hands[me])):
            for node in sorted(reach | set(self.stacks) if unit == "monkey" else reach):
                piece = self.top(node)
                if piece is None or piece.owner == me or beats(unit, piece.unit):
                    moves.append(Move("play", unit, node))
        return moves

    def legal_moves(self) -> list:
        """All legal moves for the current player, in a stable order."""
        if self.over:
            return []
        me = self.current
        if self.phase == "swat":
            return [Move("skip")] + [Move("swat", node=n) for n in self.swat_targets(me, self.source)]
        if self.phase == "recall":
            return [Move("skip")] + [Move("recall", node=n) for n in self.recall_targets(me, self.source)]
        if self.phase == "extra":
            return [Move("skip")] + self._plays()
        if self.mode == DRAW_OR_PLAY:  # a player with neither option ends the game instead
            can_draw = self.decks[me] and len(self.hands[me]) < HAND_LIMIT
            return ([Move("draw")] if can_draw else []) + self._plays()
        return self._plays() or [Move("pass")]

    def remember(self) -> None:
        """Keep a copy to come back to. Copies link back in turn, so undo can be repeated."""
        earlier, self.before = self.before, None
        saved = copy.deepcopy(self)
        saved.before = earlier
        self.before = saved

    # ----- actions -----
    def apply(self, move: Move) -> None:
        if move not in self.legal_moves():
            raise ValueError("illegal move")
        me = self.current
        self._learn_from(move)
        self.version += 1
        phase, self.phase = self.phase, "turn"
        if move.kind == "pass":
            self.idle = 0 if self.drawn else self.idle + 1
            self._note("could not play" if self.hands[me] else "had no pieces left")
        elif move.kind == "draw":
            self._note(f"drew {self._draw(me, 2)}")
        elif move.kind == "skip":
            self._note({"extra": "skipped the extra play", "swat": "left the neighbours alone",
                        "recall": "left every piece in place"}[phase])
        elif move.kind == "swat":
            gone = self.stacks[move.node].pop()
            self.discards[gone.owner].append(gone.unit)
            self._note(f"removed {UNITS[gone.unit].name} with Knight", move.node)
            self._claim_plots(me)
        elif move.kind == "recall":
            unit = self.stacks[move.node].pop().unit
            self.hands[me].append(unit)
            self.at_least[me][unit] += 1
            self.at_most[me][unit] = min(COPIES, self.at_most[me][unit] + 1)
            self._note(f"returned {UNITS[unit].name} to hand", move.node)
            self._claim_plots(me)  # may uncover a piece underneath
        else:
            self._play(me, move.unit, move.node)
        self.log.append(self.last)
        if self.phase == "extra" and not self._plays():
            self.phase = "turn"
        while self.phase == "turn" and self.pending and not self.over:
            node = self.pending.pop(0)
            if self.recall_targets(me, node):
                self.phase, self.source = "recall", node
        if self.idle >= 2:
            self._finish_on_stars()  # nobody drew or played, so nothing can change
        if not self.over and self.phase == "turn":
            self._begin_turn(1 - me)

    def _learn_from(self, move) -> None:
        """Anyone can see when a player passes up an immediate win, so note what they lack."""
        me = self.current
        if self.phase not in ("turn", "extra"):
            return
        if move.kind == "play" and move.node == NESTS[1 - me]:
            return
        for unit in UNITS:
            if self.at_most[me][unit] and unit != move.unit and self._wins_now(me, unit):
                self.at_most[me][unit] = self.at_least[me][unit]

    def _wins_now(self, player, unit) -> bool:
        """Would playing this unit somewhere win on the spot, by nest or by stars?"""
        reach = self.reachable(player)
        if NESTS[1 - player] in reach:
            return True
        for plot, value in PLOTS.items():
            if plot in self.claimed or self.stars[player] + value < STARS_TO_WIN:
                continue
            missing = [n for n in plot if not self.owns(player, n)]
            if len(missing) == 1 and (missing[0] in reach or unit == "monkey"):
                piece = self.top(missing[0])
                if piece is None or beats(unit, piece.unit):
                    return True
        return False

    def _begin_turn(self, player) -> None:
        self.current, self.drawn = player, None
        if self.mode == DRAW_THEN_PLAY:
            if self._draw(player, 1):
                self.drawn = self.hands[player][-1]
        elif not self.legal_moves():
            self._finish_stuck(player)

    def _note(self, text, node=None) -> None:
        self.last = {"player": self.current, "text": text, "node": node}

    def _draw(self, player, count) -> int:
        count = min(count, len(self.decks[player]), HAND_LIMIT - len(self.hands[player]))
        for _ in range(count):
            self.hands[player].append(self.decks[player].pop())
        for unit in UNITS:  # any of the new pieces could be anything
            self.at_most[player][unit] = min(COPIES, self.at_most[player][unit] + count)
        return count

    def _lose(self, player, unit) -> None:
        """Take a unit out of a hand, in view of both players."""
        self.hands[player].remove(unit)
        self.at_least[player][unit] = max(0, self.at_least[player][unit] - 1)
        self.at_most[player][unit] = max(0, self.at_most[player][unit] - 1)

    def _play(self, me, unit, node) -> None:
        self.idle = 0
        self._lose(me, unit)
        name = UNITS[unit].name
        if node == NESTS[1 - me]:
            self._note(f"stormed the castle with {name}", node)
            self._finish(me, "Castle captured")
            return
        beaten = self.top(node)
        self.stacks[node].append(Piece(me, unit))
        text = f"played {name}"
        if beaten and beaten.owner != me:
            text += f" over {UNITS[beaten.unit].name}"
        self._note(text, node)
        self._claim_plots(me)
        if self.over:
            return
        if unit in ("skeleton", "unicorn"):
            text += f" and drew {self._draw(me, 2 if unit == 'skeleton' else 1)}"
        elif unit == "robot" and self.hands[1 - me]:
            victim = self.hands[1 - me]
            gone = victim[self.rng.randrange(len(victim))]
            self._lose(1 - me, gone)
            self.discards[1 - me].append(gone)
            text += f" and discarded {UNITS[gone].name}"
        elif unit == "soldier":
            self.phase = "extra"
        elif unit == "knight" and self.swat_targets(me, node):
            self.phase, self.source = "swat", node
        if node in OUTPOSTS and node not in self.pending:
            self.pending.append(node)
        self._note(text, node)

    def _claim_plots(self, mover) -> None:
        # A swat can uncover a piece of either side, so check both players.
        for player in (mover, 1 - mover):
            for plot, value in PLOTS.items():
                if plot not in self.claimed and all(self.owns(player, n) for n in plot):
                    self.claimed[plot] = player
                    self.stars[player] += value
            if self.stars[player] >= STARS_TO_WIN:
                self._finish(player, f"{self.stars[player]} stars collected")
                return

    def _finish(self, winner, reason) -> None:
        self.over, self.winner, self.reason = True, winner, reason

    def _finish_stuck(self, player) -> None:
        """DRAW_OR_PLAY: whoever cannot act ends the game, and loses if the stars are level."""
        ahead = self.stars[player] > self.stars[1 - player]
        who = "You" if player == HUMAN else "The computer"
        self._finish(player if ahead else 1 - player,
                     f"{who} ran out of moves, {self.stars[HUMAN]}\u2013{self.stars[COMPUTER]} on stars")

    def _finish_on_stars(self) -> None:
        mine, theirs = self.stars
        winner = None if mine == theirs else HUMAN if mine > theirs else COMPUTER
        self._finish(winner, f"Nobody can play, {mine}\u2013{theirs} on stars")


def random_move(game: Game) -> Move:
    """Any legal move, uniformly at random. Used by the tests."""
    return game.rng.choice(game.legal_moves())
