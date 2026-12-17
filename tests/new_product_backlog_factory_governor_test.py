"""factory_governor, part one: readings, the meter file, the ledger, the rate.
No test starts a run; the machine folder is always a temporary directory."""
import os

os.environ["BACKLOG_FACTORY_NO_REAL_RUNS"] = "1"

import copy
import statistics
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402
import factory_events as events  # noqa: E402
import factory_governor as gov  # noqa: E402
import factory_machine as machine  # noqa: E402
import factory_store as store  # noqa: E402


def utc(*parts):
    return datetime(*parts, tzinfo=timezone.utc)


# The rate_limit_info the design measured (docs/superpowers/specs/2026-12-15-...).
SPEC_INFO = {
    "status": "allowed", "rateLimitType": "seven_day", "resetsAt": 1797746400,
    "overageStatus": "rejected", "overageDisabledReason": "org_level_disabled",
    "isUsingOverage": False,
    "unifiedWindows": {
        "seven_day": {"utilization": 0.12, "resetsAt": 1797746400, "status": "allowed"},
        "seven_day_overage_included": {"utilization": 0.19, "resetsAt": 1797746400,
                                       "status": "allowed"}}}
RESET = "2026-12-20T06:00:00Z"


def reading(**windows):
    """A reading with windows given as name=utilization, all resetting at RESET."""
    return {"windows": {n: {"utilization": u, "resetsAt": RESET, "status": "allowed"}
                        for n, u in windows.items()},
            "overage": {"status": None, "using": False}, "errorCode": None}


class _Machine(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.base = Path(self._dir.name).resolve()
        self._before = os.environ.get(machine.ENV)
        os.environ[machine.ENV] = str(self.base / "machine")

    def tearDown(self):
        if self._before is None:
            os.environ.pop(machine.ENV, None)
        else:
            os.environ[machine.ENV] = self._before
        self._dir.cleanup()


class FamilyTest(_Machine):
    def test_names(self):
        self.assertEqual(gov.family("claude-haiku-5-5"), "haiku")
        self.assertEqual(gov.family("haiku"), "haiku")
        self.assertEqual(gov.family("Claude-Fable-5-2"), "fable")
        self.assertEqual(gov.family("gpt-9"), "gpt-9")


class NormaliseTest(_Machine):
    def test_the_measured_event(self):
        got = gov.normalise(SPEC_INFO)
        self.assertEqual(set(got["windows"]), {"seven_day", "seven_day_overage_included"})
        self.assertEqual(got["windows"]["seven_day"],
                         {"utilization": 0.12, "resetsAt": RESET, "status": "allowed"})
        self.assertEqual(got["windows"]["seven_day_overage_included"]["resetsAt"], RESET)
        self.assertEqual(got["overage"], {"status": "rejected", "using": False})
        self.assertIsNone(got["errorCode"])

    def test_top_level_utilization_without_unified_windows(self):
        got = gov.normalise({"rateLimitType": "five_hour", "utilization": 0.4,
                             "resetsAt": 1797746400, "status": "allowed_warning"})
        self.assertEqual(got["windows"], {"five_hour": {
            "utilization": 0.4, "resetsAt": RESET, "status": "allowed_warning"}})

    def test_top_level_without_a_type_is_unknown(self):
        self.assertEqual(list(gov.normalise({"utilization": 0.4})["windows"]), ["unknown"])

    def test_rejected_names_a_window_with_no_entry(self):
        got = gov.normalise({"status": "rejected", "rateLimitType": "five_hour",
                             "resetsAt": 1797746400,
                             "unifiedWindows": {"seven_day": {"utilization": 0.1}}})
        self.assertEqual(got["windows"]["five_hour"],
                         {"utilization": 1.0, "resetsAt": RESET, "status": "rejected"})
        self.assertEqual(got["windows"]["seven_day"]["status"], "allowed")

    def test_not_a_dict(self):
        for bad in (None, [], "x", 3):
            self.assertIsNone(gov.normalise(bad))

    def test_a_boolean_or_out_of_range_utilization_is_ignored(self):
        got = gov.normalise({"unifiedWindows": {
            "a": {"utilization": True}, "b": {"utilization": 11}, "c": {"utilization": -1},
            "d": {"utilization": 1.3}, "e": "nope"}})
        self.assertEqual(list(got["windows"]), ["d"])      # over 1 is real

    def test_using_overage_and_error_code(self):
        got = gov.normalise({"isUsingOverage": True, "errorCode": "x"})
        self.assertEqual(got["windows"], {})
        self.assertTrue(got["overage"]["using"])
        self.assertEqual(got["errorCode"], "x")

    def test_a_bad_reset_is_none(self):
        got = gov.normalise({"unifiedWindows": {"a": {"utilization": 0.1, "resetsAt": "soon"}}})
        self.assertIsNone(got["windows"]["a"]["resetsAt"])


class RecordGoverningTest(_Machine):
    def test_by_model(self):
        meter = copy.deepcopy(machine.EMPTY_METER)
        self.assertEqual(gov.governing(meter, "sonnet"), [])
        gov.record(meter, reading(seven_day=0.1), "claude-haiku-5-5", utc(2026, 12, 17, 1))
        gov.record(meter, reading(seven_day=0.12, seven_day_overage_included=0.19),
                   "claude-fable-5-2", utc(2026, 12, 17, 2))
        self.assertEqual(gov.governing(meter, "claude-fable-5-2"),
                         ["seven_day", "seven_day_overage_included"])
        self.assertEqual(gov.governing(meter, "sonnet"), ["seven_day"])
        self.assertEqual(meter["windows"]["seven_day"]["at"], "2026-12-17T02:00:00Z")
        self.assertEqual(meter["overage"]["at"], "2026-12-17T02:00:00Z")

    def test_a_reading_with_no_windows_keeps_by_model(self):
        meter = copy.deepcopy(machine.EMPTY_METER)
        gov.record(meter, reading(seven_day=0.1), "haiku", utc(2026, 12, 17, 1))
        gov.record(meter, gov.normalise({"isUsingOverage": True}), "haiku", utc(2026, 12, 17, 2))
        self.assertEqual(meter["byModel"]["haiku"]["at"], "2026-12-17T01:00:00Z")
        self.assertTrue(meter["overage"]["using"])

    def test_fallbacks_and_dropped_names(self):
        meter = copy.deepcopy(machine.EMPTY_METER)
        meter["windows"] = {"five_hour": {}, "weekly": {}}
        self.assertEqual(gov.governing(meter, "opus"), ["five_hour", "weekly"])
        meter["windows"]["seven_day"] = {}
        self.assertEqual(gov.governing(meter, "opus"), ["seven_day"])
        meter["byModel"]["opus"] = {"at": "x", "windows": ["gone", "weekly"]}
        self.assertEqual(gov.governing(meter, "opus"), ["weekly"])
        meter["byModel"]["opus"] = {"at": "x", "windows": ["gone"]}
        self.assertEqual(gov.governing(meter, "opus"), ["seven_day"])


class WeekTest(_Machine):
    def meter(self, **resets):
        meter = copy.deepcopy(machine.EMPTY_METER)
        meter["windows"] = {n: {"utilization": 0.1, "resetsAt": r, "status": "allowed"}
                            for n, r in resets.items()}
        return meter

    def test_ends_at_the_reset(self):
        meter = self.meter(seven_day=RESET)
        self.assertEqual(gov.week(meter, ["seven_day"], utc(2026, 12, 17, 5)),
                         (utc(2026, 12, 13, 6), utc(2026, 12, 20, 6)))

    def test_five_hour_is_ignored(self):
        meter = self.meter(five_hour="2026-12-17T09:00:00Z", seven_day=RESET)
        self.assertEqual(gov.week(meter, ["five_hour", "seven_day"], utc(2026, 12, 17, 5))[1],
                         utc(2026, 12, 20, 6))

    def test_earliest_of_several(self):
        meter = self.meter(seven_day=RESET, seven_day_opus="2026-12-19T06:00:00Z")
        self.assertEqual(gov.week(meter, ["seven_day", "seven_day_opus"],
                                  utc(2026, 12, 17, 5))[1], utc(2026, 12, 19, 6))

    def test_a_past_reset_is_ignored_and_the_iso_week_is_used(self):
        meter = self.meter(seven_day="2026-12-16T06:00:00Z")
        self.assertEqual(gov.week(meter, ["seven_day"], utc(2026, 12, 17, 5)),
                         (utc(2026, 12, 14), utc(2026, 12, 21)))

    def test_no_windows_or_a_bad_reset(self):
        self.assertEqual(gov.week(self.meter(seven_day="junk"), ["seven_day", "nope"],
                                  utc(2026, 12, 17, 5)), (utc(2026, 12, 14), utc(2026, 12, 21)))


class LedgerTest(_Machine):
    def setUp(self):
        super().setUp()
        self.path = self.base / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)

    def usage(self, **costs):
        return {m: {"costUSD": c} for m, c in costs.items()}

    def test_usage_across_two_models_is_two_families_and_one_run(self):
        events.append(self.path, "run-finished", now=utc(2026, 12, 15, 1), model="claude-fable-5-2",
                      usage=self.usage(**{"claude-fable-5-2": 1.5, "claude-haiku-5-5": 0.25}))
        got = gov.ledger(self.path, utc(2026, 12, 14), utc(2026, 12, 21))
        self.assertEqual(got["fable"], {"costUsd": 1.5, "estimatedUsd": 0.0, "runs": 1})
        self.assertEqual(got["haiku"], {"costUsd": 0.25, "estimatedUsd": 0.0, "runs": 0})

    def test_a_run_with_no_usage_is_charged_its_cap_as_an_estimate(self):
        events.append(self.path, "run-finished", now=utc(2026, 12, 15, 1), model="opus",
                      outcome="stopped", capUsd=2.0)
        got = gov.ledger(self.path, utc(2026, 12, 14), utc(2026, 12, 21))
        self.assertEqual(got["opus"], {"costUsd": 2.0, "estimatedUsd": 2.0, "runs": 1})

    def test_an_abandoned_run_with_a_cap(self):
        events.append(self.path, "run-abandoned", now=utc(2026, 12, 15, 1), model="sonnet",
                      capUsd=1.0)
        got = gov.ledger(self.path, utc(2026, 12, 14), utc(2026, 12, 21))
        self.assertEqual(got["sonnet"], {"costUsd": 1.0, "estimatedUsd": 1.0, "runs": 1})

    def test_an_old_event_without_a_cap_adds_nothing(self):
        events.append(self.path, "run-abandoned", now=utc(2026, 12, 15, 1), model="sonnet")
        events.append(self.path, "run-finished", now=utc(2026, 12, 15, 2), model="sonnet")
        events.append(self.path, "item-parked", now=utc(2026, 12, 15, 3), capUsd=5, model="opus")
        self.assertEqual(gov.ledger(self.path, utc(2026, 12, 14), utc(2026, 12, 21)), {})

    def test_outside_the_span_is_ignored(self):
        events.append(self.path, "run-finished", now=utc(2026, 12, 13, 23), model="opus",
                      usage=self.usage(opus=9.0))
        events.append(self.path, "run-finished", now=utc(2026, 12, 21, 0), model="opus",
                      usage=self.usage(opus=9.0))
        events.append(self.path, "run-finished", now=utc(2026, 12, 14, 0), model="opus",
                      usage=self.usage(opus=1.0))
        got = gov.ledger(self.path, utc(2026, 12, 14), utc(2026, 12, 21))
        self.assertEqual(got["opus"]["costUsd"], 1.0)

    def test_a_span_across_a_month_boundary(self):
        events.append(self.path, "run-finished", now=utc(2026, 11, 30, 12), model="opus",
                      usage=self.usage(opus=1.0))
        events.append(self.path, "run-finished", now=utc(2026, 12, 2, 12), model="opus",
                      usage=self.usage(opus=2.0))
        got = gov.ledger(self.path, utc(2026, 11, 27), utc(2026, 12, 4))
        self.assertEqual(got["opus"], {"costUsd": 3.0, "estimatedUsd": 0.0, "runs": 2})

    def test_junk_usage_does_not_raise(self):
        events.append(self.path, "run-finished", now=utc(2026, 12, 15, 1), model="opus",
                      usage={"opus": "x", "haiku": {"costUSD": True}})
        got = gov.ledger(self.path, utc(2026, 12, 14), utc(2026, 12, 21))
        self.assertEqual(got["opus"]["costUsd"], 0.0)


class RateTest(_Machine):
    def meter_with(self, values, window="seven_day"):
        meter = copy.deepcopy(machine.EMPTY_METER)
        gov.add_samples(meter, [(window, v) for v in values], "haiku", utc(2026, 12, 17))
        return meter

    def test_too_few_samples(self):
        self.assertEqual(gov.rate(self.meter_with([1, 2, 3, 4]), {}, "seven_day"),
                         {"usdPerPoint": None, "source": None, "samples": 4})

    def test_median_of_five(self):
        got = gov.rate(self.meter_with([5, 1, 3, 2, 4]), {}, "seven_day")
        self.assertEqual(got, {"usdPerPoint": 3, "source": "learned", "samples": 5})

    def test_only_the_last_twenty_are_used(self):
        values = [100.0] * 10 + [float(i) for i in range(1, 21)]
        got = gov.rate(self.meter_with(values), {}, "seven_day")
        self.assertEqual(got["usdPerPoint"], statistics.median(range(1, 21)))
        self.assertEqual(got["samples"], 30)

    def test_the_hand_value_wins(self):
        meter = self.meter_with([1, 1, 1, 1, 1])
        got = gov.rate(meter, {"ratePerPoint": {"seven_day": 0.5}}, "seven_day")
        self.assertEqual(got, {"usdPerPoint": 0.5, "source": "hand", "samples": 5})
        for bad in (0, -1, True, "1", None):
            self.assertEqual(gov.rate(meter, {"ratePerPoint": {"seven_day": bad}},
                                      "seven_day")["source"], "learned")

    def test_an_unknown_window(self):
        self.assertEqual(gov.rate(self.meter_with([1] * 5), {}, "other")["samples"], 0)

    def test_samples_from_run(self):
        first, last = reading(seven_day=0.10), reading(seven_day=0.15)
        got = gov.samples_from_run(first, last, 1.0)
        self.assertEqual([n for n, _ in got], ["seven_day"])
        self.assertAlmostEqual(got[0][1], 0.2)
        self.assertEqual(gov.samples_from_run(first, reading(seven_day=0.12), 1.0), [])
        moved = reading(seven_day=0.15)
        moved["windows"]["seven_day"]["resetsAt"] = "2026-12-27T06:00:00Z"
        self.assertEqual(gov.samples_from_run(first, moved, 1.0), [])
        self.assertEqual(gov.samples_from_run(first, last, 0), [])
        self.assertEqual(gov.samples_from_run(first, last, None), [])
        self.assertEqual(gov.samples_from_run(None, last, 1.0), [])
        # a window only in one of them gives nothing
        self.assertEqual(gov.samples_from_run(reading(other=0.1), last, 1.0), [])

    def test_add_samples_keeps_fifty(self):
        meter = self.meter_with([float(i) for i in range(60)])
        kept = meter["samples"]["seven_day"]
        self.assertEqual(len(kept), 50)
        self.assertEqual(kept[0]["usdPerPoint"], 10.0)
        self.assertEqual(kept[-1], {"at": "2026-12-17T00:00:00Z", "usdPerPoint": 59.0,
                                    "model": "haiku"})


if __name__ == "__main__":
    unittest.main()
