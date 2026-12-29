"""Rules engine for a two-player tile-drafting game (no web code in here)."""
import random

COLORS = 5
TILES_PER_COLOR = 20
FACTORIES = 5
FACTORY_SIZE = 4
CENTER = -1  # "source" value meaning the middle of the table
FLOOR = -1   # "row" value meaning the floor line
FIRST = -1   # the first-player marker, when it sits in a floor line
PENALTIES = [1, 1, 2, 2, 2, 3, 3]
HUMAN = 0  # the computer is player 1
NAMES = ["You", "Computer"]


def wall_column(row, color):
    """Each wall row is the previous one shifted right by a cell."""
    return (row + color) % COLORS


class Player:
    def __init__(self):
        self.score = 0
        self.lines = [[] for _ in range(5)]
        self.wall = [[False] * 5 for _ in range(5)]
        self.floor = []

    def can_place(self, color, row):
        if row == FLOOR:
            return True
        line = self.lines[row]
        return (len(line) <= row
                and (not line or line[0] == color)
                and not self.wall[row][wall_column(row, color)])

    def full_rows(self):
        return sum(all(r) for r in self.wall)

    def tile_points(self, row, col):
        """Points for the tile just placed at (row, col)."""
        def run(dr, dc):
            n, r, c = 0, row + dr, col + dc
            while 0 <= r < 5 and 0 <= c < 5 and self.wall[r][c]:
                n, r, c = n + 1, r + dr, c + dc
            return n
        across = 1 + run(0, -1) + run(0, 1)
        down = 1 + run(-1, 0) + run(1, 0)
        return (across if across > 1 else 0) + (down if down > 1 else 0) or 1

    def bonuses(self):
        cols = sum(all(self.wall[r][c] for r in range(5)) for c in range(5))
        sets = sum(all(self.wall[r][wall_column(r, k)] for r in range(5))
                   for k in range(COLORS))
        return {"rows": self.full_rows() * 2, "columns": cols * 7, "colors": sets * 10}


class Game:
    def __init__(self, rng=None, first=None):
        """first: who starts, 0 (you) or 1 (the computer); None leaves it to chance."""
        self.rng = rng or random.Random()
        self.players = [Player(), Player()]
        self.bag = [c for c in range(COLORS) for _ in range(TILES_PER_COLOR)]
        self.rng.shuffle(self.bag)
        self.lid = []
        self.round = 0
        self.next_first = self.rng.randrange(2) if first is None else first
        self.over = False
        self.winners = []
        self.bonus = None
        self.log = []
        self.last_move = None
        self.ply = 0  # identifies the turn: grows with every move, and with every undo
        self.start_round()

    # ---- drafting ----
    def start_round(self):
        self.round += 1
        self.turn = self.next_first
        self.center = []
        self.marker_in_center = True
        self.factories = [self.draw(FACTORY_SIZE) for _ in range(FACTORIES)]
        self.last_move = None
        verb = "go" if self.turn == HUMAN else "goes"
        self.log.append(f"Round {self.round}: {NAMES[self.turn]} {verb} first.")

    def draw(self, n):
        out = []
        while len(out) < n:
            if not self.bag:
                if not self.lid:
                    break
                self.bag, self.lid = self.lid, []
                self.rng.shuffle(self.bag)
            out.append(self.bag.pop())
        return sorted(out)

    def source(self, i):
        return self.center if i == CENTER else self.factories[i]

    def round_done(self):
        return not self.center and not any(self.factories)

    def legal_moves(self):
        if self.over:
            return []
        player = self.players[self.turn]
        return [(s, color, row)
                for s in range(CENTER, FACTORIES)
                for color in sorted(set(self.source(s)))
                for row in range(FLOOR, 5)
                if player.can_place(color, row)]

    def play(self, source, color, row):
        """Take every `color` tile from `source` and put them in `row`."""
        if (source, color, row) not in self.legal_moves():
            raise ValueError("That move isn't legal.")
        player = self.players[self.turn]
        tiles = self.source(source)
        count = tiles.count(color)
        floor_before = len(player.floor)
        rest = [t for t in tiles if t != color]
        if source == CENTER:
            self.center = rest
            if self.marker_in_center:
                self.marker_in_center = False
                self.next_first = self.turn
                if len(player.floor) < len(PENALTIES):
                    player.floor.append(FIRST)
        else:
            self.factories[source] = []
            self.center = sorted(self.center + rest)

        placed = 0
        if row != FLOOR:
            placed = min(count, row + 1 - len(player.lines[row]))
            player.lines[row] += [color] * placed
        for _ in range(count - placed):
            if len(player.floor) < len(PENALTIES):
                player.floor.append(color)
            else:
                self.lid.append(color)
        self.last_move = {"player": self.turn, "source": source, "color": color,
                          "row": row, "count": count, "placed": placed,
                          "floored": len(player.floor) - floor_before}
        self.ply += 1
        self.turn = 1 - self.turn

    # ---- end of round ----
    def finish_round(self):
        for i, p in enumerate(self.players):
            gained = 0
            for row, line in enumerate(p.lines):
                if len(line) == row + 1:
                    col = wall_column(row, line[0])
                    p.wall[row][col] = True
                    gained += p.tile_points(row, col)
                    self.lid += line[1:]
                    p.lines[row] = []
            lost = sum(PENALTIES[:len(p.floor)])
            self.lid += [t for t in p.floor if t != FIRST]
            p.floor = []
            p.score = max(0, p.score + gained - lost)
            self.log.append(f"Round {self.round}: {NAMES[i]} +{gained} tiles, "
                            f"-{lost} floor. Total {p.score}.")
        if any(p.full_rows() for p in self.players):
            self.finish_game()
        else:
            self.start_round()

    def finish_game(self):
        self.over = True
        self.last_move = None
        self.bonus = [p.bonuses() for p in self.players]
        for p, b in zip(self.players, self.bonus):
            p.score += sum(b.values())
        # Ties are broken by the number of completed rows.
        rank = [(p.score, p.full_rows()) for p in self.players]
        self.winners = [i for i in range(2) if rank[i] == max(rank)]

    # ---- for the web page ----
    def settle(self):
        """Snapshots to show after a move: the move, then scoring if it's due."""
        frames = [self.snapshot()]
        if self.round_done():
            self.finish_round()
            frames.append(self.snapshot())
        return frames

    def snapshot(self):
        return {
            "round": self.round, "ply": self.ply, "turn": self.turn, "over": self.over,
            "winners": self.winners, "bonus": self.bonus,
            "factories": [list(f) for f in self.factories],
            "center": list(self.center), "marker": self.marker_in_center,
            "bag": len(self.bag), "lid": len(self.lid),
            "players": [{"score": p.score, "lines": [list(x) for x in p.lines],
                         "wall": [list(x) for x in p.wall], "floor": list(p.floor)}
                        for p in self.players],
            "moves": self.legal_moves() if self.turn == HUMAN and not self.round_done() else [],
            "last": self.last_move, "log": self.log[-12:],
        }
