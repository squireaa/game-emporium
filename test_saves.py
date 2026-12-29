"""Games must survive a server that loses its memory, at any point."""
import json
import random
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import saves
from games.azul import api as azul
from games.santorini import api as santorini
from games.toy_battle import api as toy_battle
from saves import Conflict, Firestore, Keeper


class Store:
    """Firestore, as far as a Keeper can tell."""

    def __init__(self):
        self.games, self.clock, self.largest = {}, 0, 0

    def version(self, name):
        return self.games[name][0] if name in self.games else None

    def load(self, name):
        return self.games.get(name)

    def save(self, name, data, version):
        if version and self.version(name) != version:
            raise Conflict
        self.clock += 1
        self.largest = max(self.largest, len(data))
        self.games[name] = f"v{self.clock}", data
        return f"v{self.clock}"


def forget():
    """What a new copy of the site knows: nothing."""
    for memory in (azul.sessions, santorini.games, toy_battle.GAMES, toy_battle.TURNS, toy_battle.UNSTARTED):
        memory.clear()


class Player:
    def __init__(self, name, api, store, forgetful=True):
        self.name, self.api, self.store, self.forgetful = name, api, store, forgetful
        self.cookies, self.keeper = {}, Keeper(name, api, store)

    def replace(self):
        forget()
        self.keeper = Keeper(self.name, self.api, self.store)

    def ask(self, action, **data):
        if self.forgetful:
            self.replace()
        self.keeper.before(action, data, self.cookies)
        _, answer, cookie = self.api.post(action, data, self.cookies)
        self.keeper.after(action, data, self.cookies, answer, cookie)
        if cookie:
            self.cookies[cookie[0]] = cookie[1]
        return json.loads(json.dumps(answer))


class SavesTest(unittest.TestCase):
    def setUp(self):
        forget()
        self.store = Store()
        self.dice = random.Random(5)

    def azul_turn(self, player, gid, state):
        if state["turn"] == 0:
            move = self.dice.choice(state["moves"])
            move = move if isinstance(move, dict) else dict(zip(("source", "color", "row"), move))
            return player.ask("move", id=gid, **move)["frames"][-1]
        return player.ask("computer", id=gid, ply=state["ply"], seconds=.5)["frames"][-1]

    def test_azul(self):
        player = Player("azul", azul, self.store)
        new = player.ask("new", first="human")
        gid, state, turns = new["id"], new["frames"][-1], 0
        with mock.patch.object(azul, "MIN_SECONDS", 0):
            while not state["over"]:
                before = state
                state = self.azul_turn(player, gid, state)
                turns += before["turn"] == 0
                self.assertEqual(player.ask("state", id=gid), {"frames": [state], "undos": turns})
        undone = player.ask("undo", id=gid)
        self.assertEqual(undone["undos"], turns - 1)
        self.assertEqual(undone["frames"][0]["turn"], 0)
        self.assertLess(self.store.largest, 300_000)

    def test_santorini(self):
        player = Player("santorini", santorini, self.store)
        state = player.ask("new", first="human")
        gid, undos = state["id"], 0
        for spot in ([2, 1], [2, 2]):
            state = player.ask("place", id=gid, cell=spot)
        state = player.ask("cpu", id=gid, seconds=.5)
        for _ in range(6):
            if state["winner"]:
                break
            before = state
            start, end, build = self.dice.choice(state["legal"])
            state = player.ask("turn", id=gid, **{"from": start, "to": end, "build": build})
            if not state["winner"]:
                state = player.ask("cpu", id=gid, seconds=.5)
            self.assertEqual(player.ask("state", id=gid), state)
        self.assertEqual(player.ask("undo", id=gid), before)
        self.assertLess(self.store.largest, 300_000)

    def test_toy_battle(self):
        player = Player("toy_battle", toy_battle, self.store)
        player.ask("state")
        state = player.ask("new", first="human")[-1]
        sid = player.cookies[toy_battle.COOKIE]
        while not state["over"]:
            if state["waiting"]:
                state = player.ask("reply", seconds=.05)[-1]
            else:
                move = self.dice.randrange(len(state["moves"]))
                before, state = state, player.ask("move", version=state["version"], move=move, review=True)[-1]
                state.pop("review")
            now = player.ask("state")[-1]
            self.assertFalse(now.pop("unstarted"))
            self.assertEqual(now, state)
            self.assertEqual(player.cookies[toy_battle.COOKIE], sid)
        self.assertGreater(before["version"], 5)
        self.assertLess(player.ask("undo")[-1]["version"], state["version"])
        self.assertLess(self.store.largest, 300_000)

    def test_toy_battle_review_after_a_loss_of_memory(self):
        player = Player("toy_battle", toy_battle, self.store)
        state = player.ask("new", first="human")[-1]
        player.ask("move", version=state["version"], move=0, review=True)
        self.assertIn("grade", player.ask("review"))

    def test_very_long_games(self):
        """Every turn keeps the game before it, so saving must cope with long chains."""
        player = Player("toy_battle", toy_battle, self.store)
        player.ask("new", first="human")
        game = next(iter(toy_battle.GAMES.values()))
        for _ in range(100):  # a real game has about 40 turns at most
            game.remember()
        key = player.cookies[toy_battle.COOKIE]
        toy_battle.unpack(key, toy_battle.pack(key))
        count, game = 0, toy_battle.GAMES[key]
        while game.before:
            count, game = count + 1, game.before
        self.assertEqual(count, 100)

    def test_the_other_copy_played_on(self):
        """The old copy finishes the computer's turn after the new one has already looked the game up."""
        player = Player("azul", azul, self.store, forgetful=False)
        gid = (new := player.ask("new", first="human"))["id"]
        waiting = self.azul_turn(player, gid, new["frames"][-1])
        early = dict(self.store.games)  # what the new copy finds
        done = self.azul_turn(player, gid, waiting)
        late = dict(self.store.games)
        self.store.games.update(early)
        player.replace()
        player.ask("hint", id=gid, ply=waiting["ply"])
        self.assertEqual(azul.sessions[gid].game.ply, waiting["ply"])
        self.store.games.update(late)
        self.assertEqual(self.azul_turn(player, gid, done)["ply"], done["ply"] + 1)

    def test_a_late_save_does_not_undo_newer_moves(self):
        player = Player("azul", azul, self.store, forgetful=False)
        gid = (new := player.ask("new", first="human"))["id"]
        state = self.azul_turn(player, gid, new["frames"][-1])
        name, saved = f"azul-{gid}", self.store.games[f"azul-{gid}"]
        self.store.games[name] = "newer", saved[1]
        azul.sessions[gid].game.ply += 7
        player.keeper.after("move", {"id": gid}, {}, {}, None)
        self.assertEqual((self.store.games[name][0], azul.sessions[gid].game.ply), ("newer", state["ply"]))

    def test_the_game_goes_on_without_the_database(self):
        player = Player("azul", azul, self.store, forgetful=False)
        gid = (new := player.ask("new", first="human"))["id"]
        self.store.save = self.store.version = mock.Mock(side_effect=OSError("down"))
        with mock.patch.object(saves.sys, "stderr"):
            state = self.azul_turn(player, gid, new["frames"][-1])
            self.assertEqual(self.azul_turn(player, gid, state)["ply"], state["ply"] + 1)

    def test_nothing_happens_without_a_store(self):
        keeper = Keeper("azul", azul, None)
        keeper.before("move", {"id": "x" * 32}, {})
        keeper.after("move", {"id": "x" * 32}, {}, {}, None)

    def test_strange_keys_never_reach_the_database(self):
        keeper = Keeper("azul", azul, mock.Mock(**{"load.return_value": None}))
        for key in ("", "../../x", "a/b", "short", "x" * 65, "x" * 20 + "?a=b", ["a"], None, 5):
            keeper.before("state", {"id": key}, {})
        keeper.store.load.assert_not_called()


class FirestoreTest(unittest.TestCase):
    """The database client, against a small imitation of the database."""

    def setUp(self):
        test, self.documents, self.failures, self.clock = self, {}, [], 0

        class Handler(BaseHTTPRequestHandler):
            def answer(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if test.failures:
                    return self.answer(test.failures.pop(), {})
                path, _, query = self.path.partition("?")
                found = test.documents.get(path)
                if not found:
                    return self.answer(404, {})
                self.answer(200, {k: v for k, v in found.items() if k != "fields" or "mask" not in query})

            def do_PATCH(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if test.failures:
                    return self.answer(test.failures.pop(), {})
                path, _, query = self.path.partition("?")
                if "updateTime=" in query and test.documents.get(path, {}).get("updateTime") != query.split("updateTime=")[1]:
                    return self.answer(400, {"error": {"status": "FAILED_PRECONDITION"}})
                test.clock += 1
                test.documents[path] = {"updateTime": f"t{test.clock}", **body}
                self.answer(200, {"updateTime": f"t{test.clock}"})

            def log_message(self, *args):
                pass

        self.web = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.addCleanup(self.web.server_close)
        self.addCleanup(self.web.shutdown)
        self.store = Firestore("project")
        self.store.base = f"http://127.0.0.1:{self.web.server_port}/games/"
        self.store.token, self.store.token_ends = "token", float("inf")

    def test_saves_and_loads(self):
        self.assertIsNone(self.store.load("a"))
        self.assertIsNone(self.store.version("a"))
        first = self.store.save("a", b"\0one", None)
        self.assertEqual(self.store.load("a"), (first, b"\0one"))
        second = self.store.save("a", b"two", first)
        self.assertEqual(self.store.version("a"), second)
        with self.assertRaises(Conflict):
            self.store.save("a", b"three", first)
        self.assertEqual(self.store.load("a"), (second, b"two"))

    def test_tries_again(self):
        version = self.store.save("a", b"one", None)
        self.failures = [503, 503]
        self.assertEqual(self.store.load("a"), (version, b"one"))
        self.failures = [503] * 3
        with self.assertRaises(OSError):
            self.store.load("a")
        self.failures = [403, 403, 403]
        with self.assertRaises(OSError):  # not "there is no such game"
            self.store.load("a")

    def test_daily_limits(self):
        with mock.patch.object(saves, "WRITES", 2), mock.patch.object(saves.sys, "stderr"):
            self.assertTrue(self.store.save("a", b"1", None) and self.store.save("a", b"2", None))
            self.assertIsNone(self.store.save("a", b"3", None))
            self.assertEqual(self.store.load("a")[1], b"2")


if __name__ == "__main__":
    unittest.main()
