"""Saves games online, so that they outlive the server they are played on.

Google Cloud Run may replace a running copy of the site at any moment, and games live in its memory. So every
change to a game is saved before the player hears about it, and a game that isn't in memory is looked up. For a
short while the old and the new copy can both be running: a game that was changed by the other one is read again.

DATABASE is the Google Cloud project whose Firestore database is used. Without it, as on your own computer,
nothing is saved and games last until the server stops.
"""
import base64
import collections
import http.client
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import zlib
from datetime import datetime, timedelta, timezone

KEEP = timedelta(days=7)        # how long a game is kept after its last change (by the database's TTL policy)
READS, WRITES = 8000, 3000      # a day, for one copy; five copies stay within what is free
LARGEST = 1_000_000             # bytes; Firestore takes documents up to 1 MiB
KEY = re.compile(r"[A-Za-z0-9_-]{8,64}")


class Conflict(Exception):
    """The saved game isn't the one this copy last saw."""


class Firestore:
    def __init__(self, project):
        self.base = f"https://firestore.googleapis.com/v1/projects/{project}/databases/(default)/documents/games/"
        self.token, self.token_ends = None, 0
        self.day, self.used = None, collections.Counter()
        self.lock = threading.Lock()

    def allowed(self, kind, limit):
        with self.lock:
            today = datetime.now(timezone.utc).date()
            if today != self.day:
                self.day, self.used = today, collections.Counter()
            self.used[kind] += 1
            if self.used[kind] == limit + 1:
                print(f"Today's limit of {limit} {kind} is reached; games are only kept in memory.", file=sys.stderr, flush=True)
            return self.used[kind] <= limit

    def authorization(self):
        with self.lock:
            if time.monotonic() > self.token_ends:
                ask = urllib.request.Request("http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token",
                                             headers={"Metadata-Flavor": "Google"})
                try:
                    with urllib.request.urlopen(ask, timeout=5) as answer:
                        found = json.load(answer)
                except urllib.error.HTTPError as error:  # not to be mistaken for an answer from the database
                    raise OSError(f"No sign-in for the database: {error.code}") from None
                self.token, self.token_ends = found["access_token"], time.monotonic() + found["expires_in"] - 120
            return "Bearer " + self.token

    def request(self, method, address, body=None):
        """The answer, or None if there is no such document. Tries again when the network fails."""
        for attempt in range(3):
            try:
                ask = urllib.request.Request(self.base + address, method=method, data=json.dumps(body).encode() if body else None,
                                             headers={"Authorization": self.authorization(), "Content-Type": "application/json"})
                with urllib.request.urlopen(ask, timeout=5) as answer:
                    return json.load(answer)
            except urllib.error.HTTPError as error:
                if error.code == 404 and method == "GET":
                    return None
                text = " ".join(error.read().decode("utf-8", "replace").split())
                if error.code in (404, 409) or "FAILED_PRECONDITION" in text:
                    raise Conflict from None
                if attempt == 2 or error.code < 500 and error.code not in (403, 429):  # 403: a new permission takes a while
                    raise OSError(f"The database answered {error.code}: {text[:300]}") from None
            except (OSError, http.client.HTTPException) as error:
                if attempt == 2:
                    raise OSError(f"Can't reach the database: {error}") from None
            time.sleep(.2 * (attempt + 1))

    def version(self, name):
        """When a game was last saved, or None."""
        if not self.allowed("reads", READS):
            return None
        found = self.request("GET", name + "?mask.fieldPaths=expires")
        return found and found["updateTime"]

    def load(self, name):
        """(version, data), or None."""
        if not self.allowed("reads", READS):
            return None
        found = self.request("GET", name)
        return found and (found["updateTime"], base64.b64decode(found["fields"]["data"]["bytesValue"]))

    def save(self, name, data, version):
        """Returns the new version, or None if today's limit is reached. version: what is there now, None if unknown."""
        if not self.allowed("writes", WRITES):
            return None
        ends = (datetime.now(timezone.utc) + KEEP).strftime("%Y-%m-%dT%H:%M:%SZ")
        condition = f"&currentDocument.updateTime={version}" if version else ""
        return self.request("PATCH", f"{name}?mask.fieldPaths=expires{condition}", {"fields": {
            "data": {"bytesValue": base64.b64encode(data).decode()}, "expires": {"timestampValue": ends}}})["updateTime"]


class Keeper:
    """Keeps the games of one kind. api has pack(key), unpack(key, content), has(key), saved_key(data, cookies,
    answer, cookie) and CHANGES, the requests that change a game."""

    def __init__(self, name, api, store):
        self.name, self.api, self.store = name, api, store
        self.known = collections.OrderedDict()  # key -> version of the game in memory
        self.locks = [threading.Lock() for _ in range(256)]

    def lock(self, key):
        return self.locks[hash(key) % len(self.locks)]

    def remember(self, key, version):
        self.known[key] = version
        self.known.move_to_end(key)
        while len(self.known) > 2000:
            self.known.popitem(last=False)

    def before(self, action, data, cookies):
        """Have the latest version of the game in memory."""
        key = self.api.saved_key(data, cookies)
        if not self.store or not key or not KEY.fullmatch(key) or action == "new" and self.api.has(key):
            return
        if action == "hint" and self.api.has(key):  # asked all the time, and changes nothing
            return
        with self.lock(key):
            if self.api.has(key):
                try:
                    version = self.store.version(self.name + "-" + key)
                except OSError as error:
                    print(f"Can't check a game of {self.name}: {error}", file=sys.stderr, flush=True)
                    return  # what is in memory is most likely right
                if version is None or version == self.known.get(key):
                    return
            self.read(key)

    def read(self, key):
        found = self.store.load(self.name + "-" + key)
        if not found:
            return False
        try:
            self.api.unpack(key, zlib.decompress(found[1]))  # unpickles: only this site can write to its database
        except Exception as error:  # saved by an older version of the site
            print(f"Can't read a saved game of {self.name}: {error!r}", file=sys.stderr, flush=True)
            return False
        self.remember(key, found[0])
        return True

    def after(self, action, data, cookies, answer, cookie):
        """Save the game if it may have changed. If that fails, it goes on in memory."""
        if not self.store or action not in self.api.CHANGES:
            return
        key = self.api.saved_key(data, cookies, answer, cookie)
        if not key or not KEY.fullmatch(key):
            return
        with self.lock(key):
            try:
                content = self.pack(key)
                if content is None:
                    return
                name = self.name + "-" + key
                try:
                    version = self.store.save(name, content, None if action == "new" else self.known.get(key))
                except Conflict:  # the other copy was faster: its game counts
                    if self.read(key):
                        return
                    version = self.store.save(name, content, None)
                if version:
                    self.remember(key, version)
            except Exception as error:
                self.known.pop(key, None)  # it may or may not have been saved
                print(f"Can't save a game of {self.name}: {error!r}", file=sys.stderr, flush=True)

    def pack(self, key):
        for attempt in range(3):
            try:
                content = self.api.pack(key)
                break
            except RuntimeError:  # changed meanwhile, from another tab
                if attempt == 2:
                    raise
                time.sleep(.05)
        if content is None:
            return None
        content = zlib.compress(content)
        if len(content) > LARGEST:
            raise ValueError(f"too large: {len(content)} bytes")
        return content


def keepers(apis):
    project = os.environ.get("DATABASE")
    store = Firestore(project) if project else None
    return {name: Keeper(name, api, store) for name, api in apis.items()}
