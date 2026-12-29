"""Game Emporium: three games on one website. Run `python3 server.py`, then open the printed URL.

Standard library only, Python 3.10 or newer. All games are on one page: web/index.html, with a copy
of web/game.html for each. What differs between them is in its own folder, games/<name>.
"""
import argparse
import html
import json
import os
import re
import signal
import sys
import traceback
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from copies import COOKIE, REMEMBER, Copies
from games.azul import api as azul
from games.santorini import api as santorini
from games.toy_battle import api as toy_battle
from saves import keepers

ROOT = Path(__file__).parent
GAMES = {  # name -> (title in the menu, its API), in the menu's order
    "azul": ("Viridis Tiles", azul),
    "santorini": ("Santorini", santorini),
    "toy_battle": ("Toy Skirmish", toy_battle),
}
FILES = {"/site.css": ROOT / "web/site.css", "/site.js": ROOT / "web/site.js"}
for _name in GAMES:
    for _kind in ("css", "js"):
        FILES[f"/{_name}/game.{_kind}"] = ROOT / f"games/{_name}/web/game.{_kind}"
KINDS = {".css": "text/css", ".js": "text/javascript"}
MAX_REQUEST = 10_000  # bytes
COPIES = Copies.from_environment()
KEEPERS = keepers({name: api for name, (_, api) in GAMES.items()})


def fill(template, parts):
    return re.sub(r"\{\{(\w+)\}\}", lambda m: parts.get(m[1], ""), template)


def game_html(name):
    """The layout all games share, filled in with the parts in this game's page.html."""
    source = (ROOT / f"games/{name}/web/page.html").read_text("utf-8")
    pieces = re.split(r"<!-- part: (\w+) -->\n", source)
    parts = dict(zip(pieces[1::2], pieces[2::2]))
    parts["games"] = "".join(f'<option value="{key}">{html.escape(title)}</option>' for key, (title, _) in GAMES.items())
    parts["config"] = json.dumps(GAMES[name][1].CONFIG).replace("<", "\\u003c")
    return fill((ROOT / "web/game.html").read_text("utf-8"), parts)


def page():
    """The whole website: one page with every game in it."""
    return fill((ROOT / "web/index.html").read_text("utf-8"), {
        "styles": "\n".join(f'<link rel="stylesheet" href="/{name}/game.css" data-game="{name}" media="not all">' for name in GAMES),
        "templates": "\n".join(f'<template id="game-{name}">{game_html(name)}</template>' for name in GAMES),
        "scripts": "\n".join(f'<script src="/{name}/game.js"></script>' for name in GAMES)})


class Server(ThreadingHTTPServer):
    daemon_threads = True  # Ctrl+C also ends a running search
    request_queue_size = 128  # the page asks for many files at once; the usual 5 can turn some away


class Handler(BaseHTTPRequestHandler):
    def send(self, status, body, kind, headers=()):
        try:
            self.send_response(status)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for key, value in headers:
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            self.close_connection = True  # the player has already switched to another game

    def send_json(self, status, answer, headers=()):
        self.send(status, json.dumps(answer).encode(), "application/json", headers)

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path == "/":
            elsewhere, value = COPIES.place(self.cookies(), query == "stay")
            secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
            headers = [("Set-Cookie", f"{COOKIE}={value}; Path=/; Max-Age={REMEMBER}; HttpOnly; SameSite=Lax{secure}")] if value else []
            if elsewhere:
                self.send(302, b"", "text/plain", headers + [("Location", elsewhere)])
            else:
                self.send(200, page().encode(), "text/html", headers)
        elif path.strip("/") in GAMES:  # each game had its own address once
            self.send(302, b"", "text/plain", [("Location", "/")])
        elif path in FILES:
            self.send(200, FILES[path].read_bytes(), KINDS[FILES[path].suffix])
        else:
            self.send_json(404, {"error": "Not found"})

    def do_POST(self):
        _, _, name, action = (self.path.split("/") + [""] * 3)[:4]
        if not self.path.startswith("/api/") or name not in GAMES or action not in GAMES[name][1].ROUTES:
            return self.send_json(404, {"error": "Not found"})
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 <= size <= MAX_REQUEST:
                raise ValueError("Bad request size.")
            data = json.loads(self.rfile.read(size) or b"{}")
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object.")
            cookies = self.cookies()
            COPIES.playing(cookies)
            KEEPERS[name].before(action, data, cookies)
            status, answer, cookie = GAMES[name][1].post(action, data, cookies)
            KEEPERS[name].after(action, data, cookies, answer, cookie)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
            return self.send_json(400, {"error": str(error)})
        except LookupError as error:
            return self.send_json(404, {"error": str(error)})
        except Exception:
            traceback.print_exc()
            return self.send_json(500, {"error": "Something went wrong on the server."})
        headers = [("Set-Cookie", f"{cookie[0]}={cookie[1]}; Path=/; HttpOnly; SameSite=Strict")] if cookie else []
        self.send_json(status, answer, headers)

    def cookies(self):
        try:
            return {key: morsel.value for key, morsel in SimpleCookie(self.headers.get("Cookie", "")).items()}
        except CookieError:
            return {}

    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description="Play Viridis Tiles, Santorini and Toy Skirmish in your browser.")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8080)))
    parser.add_argument("--workers", type=int, help="processes for Toy Skirmish's searches (default: all cores but one)")
    args = parser.parse_args()
    try:
        server = Server((args.host, args.port), Handler)
    except OSError as error:
        sys.exit(f"Can't use port {args.port}: {error.strerror}. Try another one, such as --port {args.port + 1}.")
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # shut the workers down when stopped
    azul.start()
    santorini.start()
    toy_battle.start(args.workers)
    shown = "localhost" if args.host in ("127.0.0.1", "0.0.0.0") else args.host
    print(f"Game Emporium: http://{shown}:{args.port}  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        for _, api in GAMES.values():
            api.stop()


if __name__ == "__main__":
    main()
