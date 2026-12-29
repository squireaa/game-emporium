import copy
import random
import time
import unittest

from .ai import Cancelled, Search, WIN, appraise, choose_move, position_from
from .game import Game


def play_randomly(game, rng, stop):
    """Play random moves, scoring rounds, until stop(game) or the game ends."""
    while not game.over and not stop(game):
        if game.round_done():
            game.finish_round()
        else:
            game.play(*rng.choice(game.legal_moves()))


def brute_force(game):
    """Plain minimax on the real rules, with no pruning."""
    if game.round_done():
        return Search().leaf(position_from(game), True)
    best = -10 * WIN
    for move in game.legal_moves():
        child = copy.deepcopy(game)
        child.play(*move)
        best = max(best, -brute_force(child))
    return best


class Tests(unittest.TestCase):
    def test_search_matches_brute_force(self):
        checked = 0
        for seed in range(400):
            g = Game(random.Random(seed))
            rounds = seed % 5 + 1
            play_randomly(g, g.rng, lambda g: g.round >= rounds and not any(g.factories)
                          and 2 <= len(set(g.center)) <= 3)
            if g.over or len(g.legal_moves()) > 14:
                continue
            result = choose_move(g, 60)
            self.assertTrue(result.solved)
            self.assertEqual(result.value, brute_force(g))
            child = copy.deepcopy(g)
            child.play(*result.move)
            self.assertEqual(-brute_force(child), result.value)
            checked += 1
        self.assertGreater(checked, 50)

    def test_scores_match_the_real_rules(self):
        for seed in range(150):
            g = Game(random.Random(seed))
            while not g.over:
                play_randomly(g, g.rng, Game.round_done)
                order = [g.turn, 1 - g.turn]
                worths = [appraise(b) for b in position_from(g)[3:]]
                g.finish_round()
                self.assertEqual(g.over, any(w.rows for w in worths))
                for i, w in zip(order, worths):
                    bonus = 0 if g.over else sum(g.players[i].bonuses().values())
                    self.assertEqual(w.final, g.players[i].score + bonus)

    def test_ignores_the_bag(self):
        g = Game(random.Random(3))
        play_randomly(g, g.rng, lambda g: g.ply >= 6)
        other = copy.deepcopy(g)
        other.bag.reverse()
        self.assertEqual(position_from(g), position_from(other))

    def test_time_limit_and_cancel(self):
        g = Game(random.Random(4))
        start = time.monotonic()
        result = choose_move(g, 0.5)
        self.assertLess(time.monotonic() - start, 0.8)
        self.assertIn(result.move, g.legal_moves())
        with self.assertRaises(Cancelled):
            choose_move(g, 5, lambda: True)

    def test_reports_each_depth_with_a_playable_line(self):
        for seed in range(12):
            g = Game(random.Random(seed))
            play_randomly(g, g.rng, lambda g: g.ply >= seed % 9)
            if g.round_done():
                g.finish_round()
            seen = []
            final = choose_move(g, 0.3, report=seen.append, stop_if_forced=False)
            self.assertEqual([r.depth for r in seen], list(range(1, len(seen) + 1)))
            self.assertEqual(seen[-1].move, final.move)
            for r in seen:
                child = copy.deepcopy(g)
                self.assertEqual(r.line[0][1::2], r.move[1:])
                for who, color, count, row in r.line:
                    self.assertEqual(child.turn, who ^ g.turn)
                    options = [m for m in child.legal_moves() if m[1:] == (color, row)
                               and child.source(m[0]).count(color) == count]
                    self.assertTrue(options)
                    if len(options) > 1 and r.line[0] != (who, color, count, row):
                        break  # the line doesn't say which source, so stop checking
                    child.play(*(r.move if child.ply == g.ply else options[0]))

    def test_beats_random_player(self):
        for seed in range(4):
            g = Game(random.Random(seed))
            while not g.over:
                if g.round_done():
                    g.finish_round()
                elif g.turn == 1:
                    g.play(*choose_move(g, 0.03).move)
                else:
                    g.play(*g.rng.choice(g.legal_moves()))
            self.assertEqual(g.winners, [1])


if __name__ == "__main__":
    unittest.main()
