import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

from . import api as server


class Tests(unittest.TestCase):
    def setUp(self):
        server.reviewers = ThreadPoolExecutor(1)
        self.addCleanup(server.reviewers.shutdown)
        self.id = server.new_game({})["id"]
        self.session = server.sessions[self.id]
        self.ask = {"id": self.id}

    def state(self):
        return server.get_state(self.ask)["frames"][-1]

    def computer(self):
        return server.computer({**self.ask, "seconds": 1, "ply": self.state()["ply"]})

    def my_turn(self):
        while self.state()["turn"]:
            self.computer()
        return self.state()

    def move(self, which=0):
        source, color, row = self.state()["moves"][which]
        return server.move({**self.ask, "source": source, "color": color, "row": row})

    def same(self, a, b):
        self.assertEqual({**a, "ply": 0}, {**b, "ply": 0})

    def test_undo_restores_everything_and_repeats(self):
        first = self.my_turn()
        self.assertEqual(self.move()["undos"], 1)
        second = self.my_turn()
        self.move(-1)
        back = server.undo(self.ask)
        self.same(back["frames"][0], second)
        self.assertEqual(back["undos"], 1)
        self.same(server.undo(self.ask)["frames"][0], first)
        with self.assertRaises(ValueError):
            server.undo(self.ask)
        self.move()  # and play goes on

    def test_undo_across_a_round_replays_the_same_tiles(self):
        self.my_turn()
        game = self.session.game
        while sum(map(bool, game.factories)) or len(set(game.center)) > 1 or game.turn:
            game.play(*game.legal_moves()[0])
            if game.round_done():
                game.finish_round()
        before = self.state()
        after = self.move()["frames"]
        self.assertEqual(len(after), 2)
        self.same(server.undo(self.ask)["frames"][0], before)
        again = self.move()["frames"]
        self.same(again[1], after[1])

    def test_undo_stops_the_computers_turn(self):
        before = self.my_turn()
        self.move()
        ply, errors = self.state()["ply"], []

        def think():
            try:
                server.computer({**self.ask, "seconds": 60, "ply": ply})
            except LookupError as e:
                errors.append(e)
        thread = threading.Thread(target=think)
        thread.start()
        time.sleep(0.3)
        server.undo(self.ask)
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(errors), 1)
        self.same(self.state(), before)

    def test_review_rates_the_latest_move(self):
        server.REVIEW_SECONDS = 0.3
        self.my_turn()
        self.assertIsNone(server.rate_move(self.ask)["review"])
        self.move()
        found = server.rate_move(self.ask)["review"]
        self.assertIn(found["rating"], ["best", "great", "good", "inaccuracy", "mistake", "blunder"])
        self.assertEqual(server.rate_move(self.ask)["review"], found)
        server.undo(self.ask)
        self.assertIsNone(server.rate_move(self.ask)["review"])


if __name__ == "__main__":
    unittest.main()
