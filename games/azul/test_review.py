import copy
import random
import unittest

from .ai import WIN
from .game import Game
from .review import chance, rate, review
from .test_ai import brute_force, play_randomly


class Tests(unittest.TestCase):
    def test_ratings_follow_the_drop_in_winning_chances(self):
        self.assertEqual(rate(0, 0), "best")
        found = [rate(0, -100 * points) for points in (0.5, 1, 2, 5, 10)]
        self.assertEqual(found, ["great", "good", "inaccuracy", "mistake", "blunder"])
        self.assertEqual(rate(WIN + 500, -WIN), "blunder")      # threw away a certain win
        self.assertEqual(rate(WIN + 500, WIN + 100), "great")   # still certain to win
        self.assertEqual(rate(3000, 2700), "great")             # far ahead either way
        self.assertEqual(chance(0), 0.5)

    def test_values_match_brute_force(self):
        checked = 0
        for seed in range(150):
            g = Game(random.Random(seed))
            rounds = seed % 5 + 1
            play_randomly(g, g.rng, lambda g: g.round >= rounds and not any(g.factories)
                          and 2 <= len(set(g.center)) <= 3)
            if g.over or len(g.legal_moves()) > 11:
                continue
            values = {}
            for move in g.legal_moves():
                after = copy.deepcopy(g)
                after.play(*move)
                values[move] = -brute_force(after)
            top = max(values.values())
            for move in random.Random(seed).sample(sorted(values), 2):
                found = review(g, move, 60)
                self.assertTrue(found.solved)
                self.assertEqual(found.rating, rate(top, values[move]))
                self.assertEqual(values[found.best], top)
                self.assertEqual(found.after, chance(values[move]))
                if found.lost is not None:
                    self.assertAlmostEqual(found.lost * 100, top - values[move])
                checked += 1
        self.assertGreater(checked, 40)


if __name__ == "__main__":
    unittest.main()
