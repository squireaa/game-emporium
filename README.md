# Game Emporium

Three games against the computer, on one website: Viridis Tiles, Santorini and Toy Skirmish.
Needs Python 3.10 or newer and nothing else.

    python3 server.py              # then open http://localhost:8080
    python3 server.py --port 9000

Pick a game from the menu at the top left. All games are on the same page, and each keeps going
while you play another one, until the server stops. Controls are on the left, hints and review on
the right.

- **Show hints** marks the best move, updated every 0.75 seconds for up to 15 seconds.
- **Review mode** grades each of your moves, from best to blunder.
- **Undo** takes back your last move and the computer's reply, as often as you like.

Settings are remembered for each game. Santorini can also be played in the terminal:
`python3 -m games.santorini.santorini`

## Files

- `server.py`: the web server, for all games
- `saves.py`: saves games in a database, when the site is online
- `copies.py`: which copy of the site a visitor plays on, when there are several online
- `web/`: what the games share: the page (`index.html`), the layout of a game (`game.html`), style and script
- `games/<name>/`: one game: rules, computer player (`ai.py`), requests (`api.py`), and in `web/`
  its board, its colors, and the options and rules text it adds to the page
- `games/__init__.py`: how long and how often hints are updated (`web/site.js` has the same numbers)

## Tests

    python3 -m unittest

## Putting it online

`./deploy.sh PROJECT` puts the site on Google Cloud Run (`Dockerfile`), as five copies with an address each.
Everyone uses the first one's link. Once three people are playing there, newcomers are sent on to the next
copy, and a cookie brings them back to it (`copies.py`). Copies that nobody uses go to sleep. Games are saved
in a Firestore database after every move and kept for 7 days, because Google may replace a copy at any time
(`saves.py`).

Elsewhere, set `HOST=0.0.0.0` (`PORT` is read too). This is a small hobby server: no accounts and no rate
limits, and one visitor's computer turn can use every processor core for up to 60 seconds.

## Colors

"Unified colors" (on by default, shared by all games) gives every game the same grays, orange and blue:
orange is you, blue is the computer. Turned off, each game has its original colors. The page says which
through `data-look`: `new` or `original`. The palette is at the end of `web/site.css`, and what each board
does with it at the end of each `game.css`. The tiles of Viridis Tiles, the review
grades and the pictures in Toy Skirmish have other colors, and so does its board unless "Field board" is turned off.
