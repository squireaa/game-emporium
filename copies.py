"""Several copies of the website, each at an address of its own, so that more people can play at once.

A copy keeps its games in memory, so a player has to stay on the copy where they started. Everyone comes in
through the first copy. When enough people are playing there, newcomers are sent on to the next one, and a
cookie remembers where. While few people play, the other copies can sleep.

Set by deploy.sh: COPIES, the addresses of all copies with spaces between them, and COPY, the number of this
one, from 1. Without them there is one copy, and nothing here does anything.
"""
import os
import random
import secrets
import threading
import time

COOKIE = "copy"
REMEMBER = 30 * 24 * 3600  # seconds a browser keeps its copy, and with it the settings saved there
PLAYING = 300              # seconds after their last request that someone still counts as playing


class Copies:
    def __init__(self, addresses=(), number=1, room=3):
        self.addresses, self.number, self.room = list(addresses), number, room
        if self.addresses and not 1 <= number <= len(self.addresses):
            raise ValueError("COPY must be the number of one of the COPIES.")
        self.seen = {}  # visitor -> time of their last request
        self.lock = threading.Lock()

    @classmethod
    def from_environment(cls):
        return cls(os.environ.get("COPIES", "").split(), int(os.environ.get("COPY", 1)),
                   int(os.environ.get("PLAYERS_PER_COPY", 3)))

    def read(self, cookies):
        """(number of the copy this browser belongs to, visitor), or (None, None)."""
        number, _, visitor = cookies.get(COOKIE, "").partition("-")
        if number.isdecimal() and 1 <= int(number) <= len(self.addresses) and visitor:
            return int(number), visitor
        return None, None

    def playing(self, cookies):
        """Someone who has the page is using it. Only this counts, not loading the page, as robots do."""
        number, visitor = self.read(cookies)
        if number == self.number:
            with self.lock:
                self.seen[visitor] = time.monotonic()

    def full(self):
        with self.lock:
            since = time.monotonic() - PLAYING
            self.seen = {visitor: at for visitor, at in self.seen.items() if at > since}
            return len(self.seen) >= self.room

    def place(self, cookies, stay):
        """Where a browser that asks for the page belongs: (address to send it to or None, cookie value or None).

        This can't go in circles: a browser is only ever sent to a later copy, or told to stay where it arrives.
        """
        if not self.addresses:
            return None, None
        number, visitor = self.read(cookies)
        visitor = visitor or secrets.token_hex(8)
        if stay or number == self.number or number is None and not self.full():
            number = self.number
        elif number is None:  # no room: on to the next copy, or to any of them if this is the last
            number = self.number + 1 if self.number < len(self.addresses) else random.randint(1, len(self.addresses))
        value = f"{number}-{visitor}"
        if number == self.number:
            return None, value
        return self.addresses[number - 1] + ("/" if number > self.number else "/?stay"), value
