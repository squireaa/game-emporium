import json
import threading
import time
import unittest

from . import api


class Tests(unittest.TestCase):
    def setUp(self):
        self.id = api.handle_api("new", {"first": "human"})["id"]

    def ask(self, action, **data):
        """The answer as the page gets it: a copy, which later turns do not change."""
        return json.loads(json.dumps(api.handle_api(action, {"id": self.id, "seconds": 0.5, **data})))

    def place(self):
        self.ask("place", cell=[2, 1])
        self.ask("place", cell=[2, 2])
        return self.ask("cpu")

    def test_undo_restores_the_position(self):
        before = self.place()
        start, end, build = before["legal"][0]
        self.ask("turn", **{"from": start, "to": end, "build": build})
        after = self.ask("cpu")
        self.assertNotEqual(after["heights"], before["heights"])
        self.assertEqual([turn["player"] for turn in after["log"]], ["human", "cpu"])
        self.assertEqual(self.ask("undo"), before)

    def test_coming_back_while_the_computer_thinks(self):
        start, end, build = self.place()["legal"][0]
        self.ask("turn", **{"from": start, "to": end, "build": build})
        first = threading.Thread(target=self.ask, args=("cpu",), kwargs={"seconds": 2})
        first.start()
        time.sleep(0.2)
        self.assertEqual(self.ask("state")["turn"], "cpu")  # answered at once
        self.assertEqual(self.ask("cpu")["turn"], "human")  # waits for the turn already on its way
        first.join()

    def test_hints_improve_and_reviews_rate(self):
        start, end, build = self.place()["legal"][0]
        self.ask("hint")
        time.sleep(0.75)
        found = self.ask("hint")
        self.assertEqual(found["player"], "human")
        self.assertGreater(found["depth"], 1)
        self.ask("turn", **{"from": start, "to": end, "build": build})
        self.assertIn(self.ask("rate")["rating"]["label"],
                      ["best", "great", "good", "inaccuracy", "mistake", "blunder", "lost"])


if __name__ == "__main__":
    unittest.main()
