"""Blackout windows. 2026-12-14 and 2026-07-06 are Mondays."""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import factory_windows as windows  # noqa: E402

MARKET = [{"days": ["mon", "tue", "wed", "thu", "fri"], "start": "09:30", "end": "16:00",
           "tz": "America/New_York"}]
LATE = [{"days": ["fri"], "start": "22:00", "end": "02:00", "tz": "UTC"}]


def utc(*parts):
    return datetime(*parts, tzinfo=timezone.utc)


class ValidateTest(unittest.TestCase):
    def test_messages_name_the_prefix(self):
        self.assertEqual(windows.validate("x"), ["blackout: must be a list"])
        self.assertEqual(windows.validate("x", prefix="notify.quiet"),
                         ["notify.quiet: must be a list"])
        bad = [dict(MARKET[0], tz="Mars/Olympus")]
        self.assertEqual(windows.validate(bad),
                         ["blackout[0].tz: must be a timezone name such as America/New_York"])
        self.assertEqual(windows.validate(bad, prefix="notify.quiet"),
                         ["notify.quiet[0].tz: must be a timezone name such as America/New_York"])

    def test_good_windows(self):
        self.assertEqual(windows.validate([]), [])
        self.assertEqual(windows.validate(MARKET + LATE), [])

    def test_problems(self):
        for bad in (
            "x",
            [{"days": ["mon"], "start": "09:30", "end": "16:00"}],
            [dict(MARKET[0], days=[])],
            [dict(MARKET[0], days=["monday"])],
            [dict(MARKET[0], start="9:30")],
            [dict(MARKET[0], end="24:00")],
            [dict(MARKET[0], start="10:00", end="10:00")],
            [dict(MARKET[0], tz="Mars/Olympus")],
            [dict(MARKET[0], tz=5)],
            [dict(MARKET[0], extra=1)],
        ):
            problems = windows.validate(bad)
            self.assertTrue(problems, repr(bad))
            self.assertTrue(all(p.startswith("blackout") for p in problems), problems)


class ActiveTest(unittest.TestCase):
    def test_inside_and_outside_in_winter(self):
        # 09:30 EST is 14:30 UTC.
        self.assertIsNone(windows.active(MARKET, utc(2026, 12, 14, 14, 29, 59)))
        window, end = windows.active(MARKET, utc(2026, 12, 14, 14, 30))
        self.assertIs(window, MARKET[0])
        self.assertEqual(end, utc(2026, 12, 14, 21, 0))
        self.assertIsNone(windows.active(MARKET, utc(2026, 12, 14, 21, 0)))

    def test_daylight_saving_follows_the_named_zone(self):
        # 09:30 EDT is 13:30 UTC.
        self.assertIsNotNone(windows.active(MARKET, utc(2026, 7, 6, 13, 30)))
        self.assertIsNone(windows.active(MARKET, utc(2026, 7, 6, 13, 29)))

    def test_weekend_is_outside(self):
        self.assertIsNone(windows.active(MARKET, utc(2026, 12, 19, 15, 0)))

    def test_a_window_past_midnight(self):
        self.assertIsNotNone(windows.active(LATE, utc(2026, 12, 18, 23, 0)))   # Friday
        self.assertIsNotNone(windows.active(LATE, utc(2026, 12, 19, 1, 0)))    # Saturday
        self.assertIsNone(windows.active(LATE, utc(2026, 12, 19, 2, 0)))
        self.assertIsNone(windows.active(LATE, utc(2026, 12, 20, 1, 0)))       # Sunday


class NextStartTest(unittest.TestCase):
    def test_next_start(self):
        self.assertEqual(windows.next_start(MARKET, utc(2026, 12, 14, 14, 0)),
                         utc(2026, 12, 14, 14, 30))
        self.assertEqual(windows.next_start(MARKET, utc(2026, 12, 14, 15, 0)),
                         utc(2026, 12, 15, 14, 30))
        self.assertEqual(windows.next_start(MARKET, utc(2026, 12, 19, 15, 0)),
                         utc(2026, 12, 21, 14, 30))
        self.assertIsNone(windows.next_start([], utc(2026, 12, 14, 14, 0)))


class BlocksTest(unittest.TestCase):
    def test_inside(self):
        block = windows.blocks(MARKET, utc(2026, 12, 14, 15, 0), 60)
        self.assertEqual(block, {"reason": "inside", "until": utc(2026, 12, 14, 21, 0)})

    def test_a_run_that_could_reach_the_window_is_refused(self):
        block = windows.blocks(MARKET, utc(2026, 12, 14, 14, 29), 120)
        self.assertEqual(block, {"reason": "too-close", "startsAt": utc(2026, 12, 14, 14, 30)})

    def test_a_run_that_ends_first_is_allowed(self):
        self.assertIsNone(windows.blocks(MARKET, utc(2026, 12, 14, 14, 0), 1800))
        self.assertIsNone(windows.blocks(MARKET, utc(2026, 12, 14, 21, 0), 1800))
        self.assertIsNone(windows.blocks([], utc(2026, 12, 14, 15, 0), 1800))


if __name__ == "__main__":
    unittest.main()
