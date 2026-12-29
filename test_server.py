"""The website as a whole: every page, every address, and the settings all games share."""
import json
import re
import threading
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import games
import server


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.web = server.Server(("127.0.0.1", 0), server.Handler)
        cls.url = f"http://127.0.0.1:{cls.web.server_port}"
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.web.shutdown()
        cls.web.server_close()

    def fetch(self, path, data=None, cookie=""):
        body = None if data is None else json.dumps(data).encode()
        request = urllib.request.Request(self.url + path, body, {"Cookie": cookie})
        try:
            with urllib.request.urlopen(request) as answer:
                return answer.status, answer.read().decode(), answer
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.read().decode(), error

    def test_one_page_holds_every_game(self):
        status, page, _ = self.fetch("/")
        self.assertEqual(status, 200)
        self.assertNotIn("{{", page)
        for link in re.findall(r'(?:src|href)="(/[^"]+)"', page):
            self.assertEqual(self.fetch(link)[0], 200, link)
        for name in server.GAMES:
            self.assertIn(f'<template id="game-{name}">', page)
            self.assertEqual(self.fetch("/" + name)[1], page)  # an old address leads to the page

    def test_the_controls_are_the_same_in_every_game(self):
        def controls(name):
            side = server.game_html(name).split('<div id="options">')
            return side[0].replace(self.themes(name), ""), side[1].split('<section id="status">')[1].split("</aside>")[0]
        first, *others = map(controls, server.GAMES)
        for other in others:
            self.assertEqual(other, first)

    def themes(self, name):
        return re.search(r'<select id="theme">(.*?)</select>', server.game_html(name), re.S)[1]

    def test_every_theme_is_offered(self):
        for name, looks in {"azul": "light dark bold classic viridis magma rainbow",
                            "santorini": "light dark viridis cividis plasma magma gray island",
                            "toy_battle": "field dark light"}.items():
            for look in looks.split():
                self.assertIn(f'<option value="{look}">', server.game_html(name))

    def test_all_games_start_side_by_side(self):
        self.assertEqual(json.loads(self.fetch("/api/azul/new", {})[1])["undos"], 0)
        self.assertTrue(json.loads(self.fetch("/api/santorini/new", {})[1])["placing"])
        self.assertFalse(json.loads(self.fetch("/api/toy_battle/state", {})[1])[0]["over"])

    def test_you_can_say_who_goes_first(self):
        def starts(name, who):
            answer = json.loads(self.fetch(f"/api/{name}/new", {"first": who})[1])
            if name == "azul":
                return ["human", "cpu"][answer["frames"][0]["turn"]]
            if name == "santorini":
                return answer["turn"]
            return "cpu" if answer[0]["waiting"] else "human"
        for name in server.GAMES:
            for who in ("human", "cpu") * 4:
                self.assertEqual(starts(name, who), who, name)
        for name in ("azul", "toy_battle"):
            self.assertEqual(self.fetch(f"/api/{name}/new", {"first": "?"})[0], 400)

    def test_many_requests_at_once(self):
        with ThreadPoolExecutor(60) as crowd:
            self.assertEqual({answer[0] for answer in crowd.map(self.fetch, ["/site.js"] * 300)}, {200})

    def test_bad_requests(self):
        self.assertEqual(self.fetch("/nothing")[0], 404)
        self.assertEqual(self.fetch("/../server.py")[0], 404)
        self.assertEqual(self.fetch("/api/azul/tutor", {})[0], 404)
        self.assertEqual(self.fetch("/api/azul/state", {"id": "gone"})[0], 404)
        self.assertEqual(self.fetch("/api/santorini/state", {"id": "gone"})[0], 400)
        self.assertEqual(self.fetch("/api/toy_battle/new", {"mode": "?"})[0], 400)

    def test_page_and_server_agree_on_hint_timing(self):
        script = (server.ROOT / "web/site.js").read_text()
        self.assertIn(f"HINT_EVERY = {games.HINT_EVERY * 1000:.0f}, HINT_FOR = {games.HINT_SECONDS * 1000}", script)


if __name__ == "__main__":
    unittest.main()
