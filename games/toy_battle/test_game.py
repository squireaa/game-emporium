import multiprocessing
import random
import time
import unittest

from .game import LABELS, NODES, STARS_TO_WIN, COMPUTER, DRAW_OR_PLAY, DRAW_THEN_PLAY, HUMAN, MODES, UNITS, Game, Move, Piece, beats, random_move
from .ai import View, choose
from .hints import Adviser
from . import hints
from .api import describe, reply, snapshot


def setup(hand, **pieces):
    g = Game(random.Random(1), DRAW_THEN_PLAY)
    g.current = HUMAN
    g.hands[HUMAN] = list(hand)
    for node, (owner, unit) in pieces.items():
        g.stacks[node] = [Piece(owner, unit)]
    return g


def nodes(g, unit):
    return {m.node for m in g.legal_moves() if m.unit == unit}


class Rules(unittest.TestCase):
    def test_setup(self):
        g = Game(random.Random(2), DRAW_THEN_PLAY)
        self.assertEqual((len(g.hands[g.current]), len(g.hands[1 - g.current])), (4, 4))  # 3 plus the opening draw
        self.assertEqual([len(h) + len(d) for h, d in zip(g.hands, g.decks)], [20, 20])

    def test_strength_and_joker(self):
        self.assertTrue(beats("dinosaur", "unicorn"))
        self.assertFalse(beats("unicorn", "unicorn"))
        self.assertFalse(beats("skeleton", "dinosaur"))
        for unit in UNITS:
            self.assertTrue(beats("ducky", unit) and beats(unit, "ducky"))

    def test_connection_and_owl(self):
        g = setup(["dinosaur", "monkey"], h=(HUMAN, "skeleton"), a=(COMPUTER, "knight"), b=(COMPUTER, "unicorn"))
        self.assertEqual(nodes(g, "dinosaur"), {"n", "o"})  # h is cut off
        self.assertEqual(nodes(g, "monkey"), set("acdefghijklmno"))  # not b (6), not the nest

    def test_turn_opens_with_one_draw(self):
        for held, deck, after in ((3, 5, 4), (8, 5, 8), (3, 0, 3)):
            g = setup(["dinosaur"])
            g.hands[COMPUTER], g.decks[COMPUTER] = ["ducky"] * held, ["robot"] * deck
            g.apply(Move("play", "dinosaur", "n"))
            self.assertEqual((g.current, len(g.hands[COMPUTER])), (COMPUTER, after))
            self.assertTrue(all(m.kind == "play" for m in g.legal_moves()))

    def test_drawing_powers(self):
        for unit, count in (("skeleton", 2), ("unicorn", 1), ("dinosaur", 0), ("ducky", 0)):
            g = setup([unit])
            g.apply(Move("play", unit, "n"))
            self.assertEqual((len(g.hands[HUMAN]), g.current), (count, COMPUTER))

    def test_rabbit_chain_then_skip(self):
        g = setup(["soldier", "soldier", "dinosaur"])
        g.apply(Move("play", "soldier", "n"))
        g.apply(Move("play", "soldier", "l"))
        self.assertEqual(g.phase, "extra")
        g.apply(Move("skip"))
        self.assertEqual((g.phase, g.current), ("turn", COMPUTER))

    def test_frog_removes_any_adjacent_enemy(self):
        g = setup(["knight"], l=(COMPUTER, "dinosaur"), a=(COMPUTER, "skeleton"))
        g.apply(Move("play", "knight", "n"))
        self.assertEqual(g.legal_moves(), [Move("skip"), Move("swat", node="l")])
        g.apply(Move("swat", node="l"))
        self.assertIsNone(g.top("l"))
        self.assertEqual(g.current, COMPUTER)

    def test_raccoon(self):
        g = setup(["robot"])
        g.decks[COMPUTER] = []
        before = len(g.hands[COMPUTER])
        g.apply(Move("play", "robot", "n"))
        self.assertEqual(len(g.hands[COMPUTER]), before - 1)

    def test_star_and_nest_wins(self):
        g = setup(["dinosaur"], **{n: (HUMAN, "skeleton") for n in "nlmo"})
        g.stars[HUMAN] = STARS_TO_WIN - 3  # the move completes a plot worth 3
        g.apply(Move("play", "dinosaur", "h"))
        self.assertEqual((g.stars[HUMAN], g.winner), (STARS_TO_WIN, HUMAN))
        g = setup(["skeleton"], **{n: (HUMAN, "skeleton") for n in "nlhca"})
        g.apply(Move("play", "skeleton", "north"))
        self.assertEqual(g.winner, HUMAN)

    def test_out_of_pieces(self):
        for stars, winner in (([2, 1], HUMAN), ([1, 2], COMPUTER), ([1, 1], None)):
            g = setup(["dinosaur", "dinosaur"])
            g.hands[COMPUTER], g.decks, g.stars = [], [[], []], stars
            for spot in "no":  # the other side keeps playing alone
                g.apply(Move("play", "dinosaur", spot))
                self.assertEqual(g.legal_moves(), [Move("pass")])
                g.apply(Move("pass"))
                self.assertFalse(g.over)
            g.apply(Move("pass"))
            self.assertEqual((g.over, g.winner), (True, winner))

    def test_covering(self):
        for top, beaten in (("skeleton", True), ("robot", False), ("unicorn", False), ("ducky", True)):
            self.assertEqual("n" in nodes(setup(["robot"], n=(COMPUTER, top)), "robot"), beaten, top)
            self.assertIn("n", nodes(setup(["robot"], n=(HUMAN, top)), "robot"))  # your own: always
        self.assertIn("n", nodes(setup(["ducky"], n=(COMPUTER, "dinosaur")), "ducky"))

    def test_draw_or_play(self):
        g = Game(random.Random(1), DRAW_OR_PLAY)
        me = g.current
        self.assertEqual((len(g.hands[me]), len(g.hands[1 - me])), (3, 4))  # no free draw
        g.apply(Move("draw"))
        self.assertEqual((len(g.hands[me]), len(g.hands[1 - me]), g.current), (5, 4, 1 - me))
        g.hands[g.current] = ["skeleton"] * 7
        g.apply(Move("draw"))  # room for only one
        self.assertEqual(len(g.hands[1 - me]), 8)
        g.current = 1 - me
        self.assertNotIn(Move("draw"), g.legal_moves())

    def test_draw_or_play_stuck_player_loses_ties(self):
        for stars, winner in (([0, 0], HUMAN), ([1, 2], COMPUTER)):
            g = setup(["dinosaur"])
            g.mode = DRAW_OR_PLAY
            g.hands[COMPUTER], g.decks[COMPUTER], g.stars = [], [], stars
            g.apply(Move("play", "dinosaur", "n"))
            self.assertEqual((g.over, g.winner), (True, winner))

    def test_brown_spot_returns_another_piece(self):
        own = {n: (HUMAN, u) for n, u in (("n", "skeleton"), ("l", "unicorn"))}
        g = setup(["dinosaur"], a=(COMPUTER, "robot"), **own)
        g.apply(Move("play", "dinosaur", "j"))
        self.assertEqual(g.legal_moves(), [Move("skip"), Move("recall", node="l"), Move("recall", node="n")])
        g.apply(Move("recall", node="l"))
        self.assertEqual((g.hands[HUMAN], g.top("l"), g.current), (["unicorn"], None, COMPUTER))
        self.assertEqual(g.at_least[HUMAN]["unicorn"], 1)
        g = setup(["dinosaur"], **own)  # and it is optional
        g.apply(Move("play", "dinosaur", "j"))
        g.apply(Move("skip"))
        self.assertEqual((len(g.hands[HUMAN]), g.current), (0, COMPUTER))

    def test_brown_spot_waits_for_other_powers(self):
        g = setup(["soldier", "dinosaur"], n=(HUMAN, "skeleton"), l=(HUMAN, "unicorn"))
        g.apply(Move("play", "soldier", "j"))
        self.assertEqual(g.phase, "extra")
        g.apply(Move("play", "dinosaur", "g"))
        self.assertEqual((g.phase, g.source), ("recall", "j"))
        full = setup(["dinosaur"] + ["ducky"] * 8, n=(HUMAN, "skeleton"), l=(HUMAN, "unicorn"))
        full.apply(Move("play", "dinosaur", "j"))  # no room in hand
        self.assertEqual(full.current, COMPUTER)

    def test_passing_up_a_win_is_noticed(self):
        g = setup(["dinosaur"], **{n: (HUMAN, "skeleton") for n in "nlhca"})
        g.hands[HUMAN].append("robot")
        g.apply(Move("play", "dinosaur", "o"))
        self.assertEqual(g.at_most[HUMAN]["ducky"], 0)

    def test_ai_takes_a_win_and_blocks_one(self):
        g = setup(["skeleton"], n=(HUMAN, "robot"), l=(HUMAN, "robot"), h=(HUMAN, "robot"), c=(HUMAN, "skeleton"))
        g.mode, g.current, g.hands[COMPUTER] = DRAW_OR_PLAY, COMPUTER, ["knight", "unicorn"]
        g.stacks["a"] = [Piece(HUMAN, "soldier")]  # one step from the computer's nest
        move = choose(g, None, simulations=1500, seed=1)
        self.assertTrue(move.node in ("a", "b") and move.kind == "play", move)
        g.stacks["m"], g.stacks["o"] = [Piece(COMPUTER, "robot")], [Piece(COMPUTER, "robot")]
        g.stacks["i"], g.stacks["d"], g.stacks["b"] = ([Piece(COMPUTER, "robot")] for _ in range(3))
        self.assertEqual(choose(g, None, simulations=10, seed=1).node, "south")

    def test_ai_never_reads_hidden_tiles(self):
        g = Game(random.Random(4), DRAW_OR_PLAY)
        g.current = COMPUTER
        first = choose(g, None, simulations=300, seed=9)
        rest = g.hands[HUMAN] + g.decks[HUMAN]
        g.hands[HUMAN], g.decks[HUMAN] = rest[-len(g.hands[HUMAN]):], rest[:-len(g.hands[HUMAN])]
        g.decks[COMPUTER].reverse()
        self.assertEqual(first, choose(g, None, simulations=300, seed=9))

    def test_ai_deals_fit_what_is_known(self):
        g = Game(random.Random(4), DRAW_OR_PLAY)
        g.at_least[HUMAN]["robot"], g.at_most[HUMAN]["ducky"] = 1, 0
        view = View(g, COMPUTER)
        for seed in range(50):
            hand = view.deal(random.Random(seed)).hands[HUMAN]
            self.assertTrue(hand[5] >= 1 and hand[0] == 0 and sum(hand) == len(g.hands[HUMAN]))

    def test_hints(self):
        saved, (hints.SECONDS, hints.EVERY) = (hints.SECONDS, hints.EVERY), (0.6, 0.1)
        self.addCleanup(lambda: (setattr(hints, "SECONDS", saved[0]), setattr(hints, "EVERY", saved[1])))
        g, adviser = setup(["robot", "skeleton"], a=(COMPUTER, "knight")), Adviser()
        first, answers = adviser.ask(g), []
        while not answers or not answers[-1]["done"]:
            time.sleep(0.05)
            answers.append(adviser.ask(g))
            self.assertLess(len(answers), 100)
        self.assertFalse(first["done"])
        self.assertGreater(len({a["lines"] for a in answers}), 2)  # it kept updating
        best = answers[-1]["moves"][0]
        self.assertIn(Move(best["kind"], best["unit"], best["node"]), g.legal_moves())
        self.assertTrue(0 <= best["win"] <= 1)
        g = setup(["skeleton"], **{n: (HUMAN, "skeleton") for n in "nlhca"})
        self.assertEqual(adviser.ask(g)["moves"][0]["node"], "north")  # a win needs no thought
        g.current = COMPUTER
        self.assertEqual(adviser.ask(g), {"moves": [], "done": True})

    def test_labels(self):
        self.assertEqual([LABELS[n] for n in "nolmjkghiefcdab"],
                         "A1 A2 B1 B2 C1 C2 D1 D2 D3 E1 E2 F1 F2 G1 G2".split())
        self.assertEqual(len(LABELS), len(NODES) - 2)

    def test_undo(self):
        g = setup(["soldier", "robot"])
        g.decks[HUMAN] = ["ducky"]
        start = snapshot(g)
        g.remember()
        g.apply(Move("play", "soldier", "n"))
        self.assertEqual(g.phase, "extra")
        self.assertEqual(snapshot(g.before), start)  # mid-turn: the soldier is back in hand
        g.apply(Move("play", "robot", "o"))
        reply(g, 0.02)
        turn_two = snapshot(g)
        self.assertEqual(snapshot(g.before), start)  # after the reply: both turns are taken back
        g.remember()
        g.apply(g.legal_moves()[0])
        self.assertEqual({**snapshot(g.before), "undo": True}, {**turn_two, "undo": True})
        self.assertEqual(snapshot(g.before.before), start)  # and again

    def test_grades(self):
        for loss, name in ((0, "great"), (0.03, "good"), (0.07, "inaccuracy"), (0.15, "mistake"), (0.2, "blunder"), (1, "blunder")):
            self.assertEqual(hints.grade(loss), name)

    def test_review(self):
        # One step from the enemy castle: taking it is best, anything else gives up a sure win.
        g = setup(["skeleton"], **{n: (HUMAN, "skeleton") for n in "nlhca"})
        g.hands[COMPUTER] = ["dinosaur"] * 3
        win = next(m for m in g.legal_moves() if m.node == "north")
        view = View(g, HUMAN)
        good = hints.review(view, [win], simulations=200, seed=1)
        self.assertEqual((good["grade"], good["win"], good["best"]), ("best", 1.0, [win]))
        other = next(m for m in g.legal_moves() if m != win)
        poor = hints.review(view, [other], simulations=200, seed=1)
        self.assertEqual((poor["best"], poor["best_win"]), ([win], 1.0))
        self.assertLess(poor["win"], 1)
        self.assertNotEqual(poor["grade"], "best")

    def test_review_covers_the_whole_turn(self):
        # The soldier reaches the castle's doorstep, and its extra play can walk in.
        g = setup(["soldier", "skeleton"], **{n: (HUMAN, "skeleton") for n in "nlhc"})
        g.hands[COMPUTER] = ["dinosaur"] * 3
        view, first = View(g, HUMAN), Move("play", "soldier", "a")
        finish = hints.review(view, [first, Move("play", "skeleton", "north")], simulations=300, seed=1)
        self.assertEqual((finish["grade"], finish["win"]), ("best", 1.0))
        stop = hints.review(view, [first, Move("skip")], simulations=300, seed=1)
        self.assertEqual(stop["best"], [first, Move("play", "skeleton", "north")])
        self.assertEqual(stop["best_win"], 1.0)
        self.assertLess(stop["win"], 1)
        self.assertEqual(describe(g, stop["best"]), "Soldier to G1, then Skeleton to enemy castle")

    def test_reviews_have_the_workers_to_themselves(self):
        g, adviser = setup(["robot", "skeleton"]), Adviser()
        with adviser.pause():
            self.assertEqual(adviser.ask(g), {"moves": [], "done": False})
            self.assertIsNone(adviser.run)

    def test_adviser_keeps_a_shared_counter(self):
        counter = multiprocessing.get_context("spawn").Value("Q", 0, lock=False)
        self.assertIs(Adviser(signal=counter).signal, counter)

    def test_illegal_move_rejected(self):
        with self.assertRaises(ValueError):
            setup(["skeleton"]).apply(Move("play", "skeleton", "north"))

    def test_random_games_finish(self):
        for seed in range(500):
            g = Game(random.Random(seed), MODES[seed % 2])
            while not g.over:
                self.assertLess(g.version, 500)
                g.apply(random_move(g))
                self.assertLessEqual(max(map(len, g.hands)), 8)
            self.assertIn(g.winner, (HUMAN, COMPUTER, None))

    def test_frames_hide_computer_hand(self):
        g = Game(random.Random(3))
        for step in reply(g, 0.05):
            self.assertEqual(step["hand"], snapshot(g)["hand"])
            self.assertNotIn("hands", step)
        self.assertEqual(g.current, HUMAN)


if __name__ == "__main__":
    unittest.main()
