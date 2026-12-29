"""Santorini (no god powers): rules engine and terminal game.

Run the terminal game:  python3 -m games.santorini.santorini
"""
import random

from . import ai

SIZE = 5
DOME = 4                                  # height 4 means level 3 plus a dome
SUPPLY = {1: 22, 2: 18, 3: 14, 4: 18}     # pieces in the box, per level
HUMAN, CPU = "human", "cpu"
CELLS = [(r, c) for r in range(SIZE) for c in range(SIZE)]


def neighbors(cell):
    r, c = cell
    return [(r + dr, c + dc)
            for dr in (-1, 0, 1) for dc in (-1, 0, 1)
            if (dr or dc) and 0 <= r + dr < SIZE and 0 <= c + dc < SIZE]


def other(player):
    return CPU if player == HUMAN else HUMAN


class Game:
    def __init__(self, first=HUMAN, rng=None):
        self.rng = rng or random.Random()
        self.heights = {cell: 0 for cell in CELLS}
        self.workers = {HUMAN: [], CPU: []}
        self.first = first
        self.turn = first
        self.winner = None
        self.last = None                  # most recent turn, for display
        self.thought = None               # what the computer's search found
        self.search = None                # the search running now, if any
        self.mine = None                  # the human's most recent turn
        self.rating = None                # how good that turn was, if asked
        self.log = []                     # every turn so far, oldest first
        self.past = []                    # the game before each human action

    def snapshot(self):
        """A copy that is safe to study while this game goes on."""
        copy = Game(self.first)
        copy.heights = dict(self.heights)
        copy.workers = {player: list(w) for player, w in self.workers.items()}
        for part in ("turn", "winner", "last", "thought", "mine", "rating", "log"):
            setattr(copy, part, getattr(self, part))
        return copy

    def undo(self):
        """Take back the human's last action, and the computer's reply to it."""
        if not self.past:
            raise ValueError("There is nothing to undo.")
        before = self.past.pop()
        for part in ("heights", "workers", "turn", "winner", "last", "thought",
                     "mine", "rating", "log"):
            setattr(self, part, getattr(before, part))

    @property
    def placing(self):
        return any(len(w) < 2 for w in self.workers.values())

    def occupied(self, cell):
        return any(cell in w for w in self.workers.values())

    def place(self, cell):
        """Place one worker. The first player places both, then the second."""
        if not self.placing:
            raise ValueError("All workers are already placed.")
        if cell not in self.heights or self.occupied(cell):
            raise ValueError("That square is not available.")
        self.workers[self.turn].append(cell)
        if len(self.workers[self.turn]) == 2:
            self.turn = other(self.turn)  # after both, back to the first player
            if not self.placing:
                self._check_stuck()

    def _can_build(self, cell):
        level = self.heights[cell] + 1
        if level > DOME:
            return False
        used = sum(h >= level for h in self.heights.values())
        return used < SUPPLY[level]

    def legal_turns(self):
        """Every legal (from, to, build). build is None for a winning move."""
        if self.winner or self.placing:
            return []
        turns = []
        for start in self.workers[self.turn]:
            for end in neighbors(start):
                h = self.heights[end]
                if (self.occupied(end) or h == DOME
                        or h > self.heights[start] + 1):
                    continue
                if h == 3 and self.heights[start] < 3:   # moved UP to level 3
                    turns.append((start, end, None))
                    continue
                for build in neighbors(end):
                    free = build == start or not self.occupied(build)
                    if free and self._can_build(build):
                        turns.append((start, end, build))
        return turns

    def play(self, start, end, build=None):
        if (start, end, build) not in self.legal_turns():
            raise ValueError("Illegal turn.")
        mine = self.workers[self.turn]
        mine[mine.index(start)] = end
        self.last = {"player": self.turn, "from": start, "to": end, "build": build}
        self.log = self.log + [self.last]     # a new list: earlier copies keep theirs
        if build is None:
            self.winner = self.turn
            return
        self.heights[build] += 1
        self.turn = other(self.turn)
        self._check_stuck()

    def _check_stuck(self):
        # A player who cannot move and then build loses.
        if not self.legal_turns():
            self.winner = other(self.turn)

    # ---- computer player: the thinking happens in ai.py ----
    def _searching(self, search):
        self.search = search

    def cpu_act(self, seconds=ai.DEFAULT_SECONDS):
        """Do everything the computer needs to do until it is the human's go."""
        try:
            while not self.winner and self.turn == CPU:
                if self.placing:
                    for cell in ai.choose_places(self, seconds, self._searching):
                        self.place(cell)
                else:
                    turn, self.thought = ai.choose_turn(
                        self, seconds, self._searching)
                    self.play(*turn)
        finally:
            self.search = None


# ---------------------------- terminal game --------------------------------
def name(cell):
    return "ABCDE"[cell[1]] + str(cell[0] + 1)


def parse(text):
    text = text.strip().upper()
    if len(text) == 2 and text[0] in "ABCDE" and text[1] in "12345":
        return (int(text[1]) - 1, "ABCDE".index(text[0]))
    return None


def show(game):
    print("\n     A    B    C    D    E")
    for r in range(SIZE):
        row = []
        for c in range(SIZE):
            h = game.heights[(r, c)]
            who = ("Y" if (r, c) in game.workers[HUMAN]
                   else "X" if (r, c) in game.workers[CPU] else " ")
            row.append(" ^ " if h == DOME else f"{h}{who} ")
        print(f"{r + 1}  | " + "| ".join(row) + "|")
    print("Y = you, X = computer, number = level, ^ = dome\n")


def ask(prompt, options):
    """Ask for one of the given squares until the answer is valid."""
    listed = " ".join(sorted(map(name, options)))
    while True:
        cell = parse(input(f"{prompt} [{listed}]: "))
        if cell in options:
            return cell
        print("Not a legal choice, try again.")


def ask_seconds():
    """Ask how long the computer may think."""
    while True:
        text = input(f"Computer's thinking time in seconds, {ai.MIN_SECONDS:g} to "
                     f"{ai.MAX_SECONDS:g} [{ai.DEFAULT_SECONDS:g}]: ").strip()
        try:
            return ai.limit_seconds(text or ai.DEFAULT_SECONDS)
        except ValueError as error:
            print(error)


def main():
    answer = input("Who goes first? (m)e or (c)omputer: ").strip().lower()
    game = Game(first=CPU if answer.startswith("c") else HUMAN)
    seconds = ask_seconds()

    while not game.winner:
        if game.turn == CPU:
            print("Computer is thinking...")
            game.cpu_act(seconds)
            last = game.last
            if last and last["player"] == CPU:
                built = f", built on {name(last['build'])}" if last["build"] else ""
                print(f"Computer moved {name(last['from'])} to {name(last['to'])}{built}.")
                found = {"win": " It has found a forced win.",
                         "loss": " It sees that you can force a win."}
                print(f"Looked {game.thought['depth']} moves ahead."
                      + found.get(game.thought["forced"], ""))
            continue
        show(game)
        if game.placing:
            game.place(ask("Place a worker",
                           {c for c in CELLS if not game.occupied(c)}))
            continue
        turns = game.legal_turns()
        start = ask("Worker to move", {t[0] for t in turns})
        end = ask("Move to", {t[1] for t in turns if t[0] == start})
        builds = {t[2] for t in turns if t[:2] == (start, end)}
        build = None if None in builds else ask("Build on", builds)
        game.play(start, end, build)

    show(game)
    print("You win!" if game.winner == HUMAN else "The computer wins.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nGoodbye.")
