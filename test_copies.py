import unittest
from unittest import mock

import copies
from copies import Copies

SITES = [f"https://site-{n}.example" for n in range(1, 6)]


def visit(sites, jar, start=1, stay=False):
    """Follow a browser to the copy it ends up on. jar: its cookies, by copy."""
    number = start
    for _ in range(len(sites) + 1):
        address, value = sites[number - 1].place({"copy": jar[number]} if number in jar else {}, stay)
        if value:
            jar[number] = value
        if address is None:
            return number
        base, _, query = address.partition("/?")
        number, stay = SITES.index(base.rstrip("/")) + 1, query == "stay"
    raise AssertionError("sent around in circles")


def play(sites, jar, number):
    sites[number - 1].playing({"copy": jar[number]})


class CopiesTest(unittest.TestCase):
    def setUp(self):
        self.sites = [Copies(SITES, n, room=3) for n in range(1, 6)]

    def arrive(self):
        jar = {}
        number = visit(self.sites, jar)
        play(self.sites, jar, number)
        return jar, number

    def test_one_copy_needs_nothing(self):
        self.assertEqual(Copies().place({}, False), (None, None))
        Copies().playing({"copy": "1-a"})

    def test_copies_fill_up_in_order(self):
        self.assertEqual([self.arrive()[1] for _ in range(15)], [n for n in range(1, 6) for _ in range(3)])

    def test_everyone_stays_where_they_started(self):
        people = [self.arrive() for _ in range(60)]  # far more than there is room for
        for jar, number in people * 2:
            self.assertEqual(visit(self.sites, jar), number)
            self.assertEqual(visit(self.sites, jar, start=number), number)

    def test_looking_at_the_page_takes_no_room(self):
        for _ in range(50):
            self.assertEqual(visit(self.sites, {}), 1)

    def test_room_is_free_again_after_a_while(self):
        for _ in range(3):
            self.arrive()
        self.assertEqual(visit(self.sites, {}), 2)
        with mock.patch.object(copies.time, "monotonic", return_value=copies.time.monotonic() + copies.PLAYING + 1):
            self.assertEqual(visit(self.sites, {}), 1)

    def test_never_in_circles(self):
        """Without cookies, with every copy full, from every copy, and with cookies that make no sense."""
        for _ in range(15):
            self.arrive()
        for site in self.sites:
            site.playing = lambda cookies: None
        for start in range(1, 6):
            for _ in range(20):
                number, stay = start, False
                for _ in range(7):
                    address, _ = self.sites[number - 1].place({}, stay)
                    if address is None:
                        break
                    number, stay = SITES.index(address.split("/?")[0].rstrip("/")) + 1, address.endswith("?stay")
                else:
                    self.fail("sent around in circles")
            for a in range(1, 6):
                for b in range(1, 6):
                    visit(self.sites, {n: f"{a if n % 2 else b}-x" for n in range(1, 6)}, start)
        for nonsense in ("", "-", "9-x", "0-x", "x-y", "2", "-1-x", "²-x"):
            self.sites[4].place({"copy": nonsense}, False)


if __name__ == "__main__":
    unittest.main()
