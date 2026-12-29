import random
import unittest
from collections import Counter

from .game import CENTER, FIRST, FLOOR, Game, Player, wall_column


def tile_counts(g):
    c = Counter(g.bag + g.lid + g.center)
    for f in g.factories:
        c.update(f)
    for p in g.players:
        c.update(t for t in p.floor if t != FIRST)
        for line in p.lines:
            c.update(line)
        for r in range(5):
            c.update(k for k in range(5) if p.wall[r][wall_column(r, k)])
    return c


class Tests(unittest.TestCase):
    def test_random_games_finish_and_conserve_tiles(self):
        for seed in range(200):
            g = Game(random.Random(seed))
            while not g.over:
                if g.round_done():
                    g.finish_round()
                else:
                    g.play(*g.rng.choice(g.legal_moves()))
                self.assertEqual(tile_counts(g), {c: 20 for c in range(5)})
            self.assertTrue(any(p.full_rows() for p in g.players))
            self.assertTrue(g.winners)

    def test_adjacency(self):
        p = Player()
        p.wall[2][2] = True
        self.assertEqual(p.tile_points(2, 2), 1)
        p.wall[2][1] = p.wall[2][0] = p.wall[1][2] = True
        self.assertEqual(p.tile_points(2, 2), 5)

    def test_bonuses(self):
        p = Player()
        p.wall = [[True] * 5 for _ in range(5)]
        self.assertEqual(p.bonuses(), {"rows": 10, "columns": 35, "colors": 50})

    def test_center_marker_and_overflow(self):
        g = Game(random.Random(1))
        g.turn, g.center = 0, [3, 3, 3, 4]
        g.play(CENTER, 3, 0)
        self.assertEqual(g.players[0].lines[0], [3])
        self.assertEqual(g.players[0].floor, [FIRST, 3, 3])
        self.assertEqual(g.center, [4])
        self.assertEqual(g.next_first, 0)
        self.assertFalse(g.marker_in_center)

    def test_factory_leftovers_and_illegal_moves(self):
        g = Game(random.Random(1))
        g.turn, g.factories[0] = 0, [0, 0, 1, 2]
        g.players[0].wall[1][wall_column(1, 0)] = True
        with self.assertRaises(ValueError):
            g.play(0, 0, 1)
        g.play(0, 0, FLOOR)
        self.assertEqual(g.center, [1, 2])

    def test_score_never_negative(self):
        g = Game(random.Random(1))
        g.players[0].floor = [0] * 7
        g.finish_round()
        self.assertEqual(g.players[0].score, 0)


if __name__ == "__main__":
    unittest.main()
