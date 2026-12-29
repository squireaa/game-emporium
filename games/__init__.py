"""The games. Each package has its rules, its computer player and an api.py for the website."""

HINT_SECONDS = 15  # how long the best move is searched for, in every game
HINT_EVERY = 0.75  # seconds between updates; the page asks this often (web/site.js)
HINT_IDLE = 3      # stop searching when the page hasn't asked for this many seconds
