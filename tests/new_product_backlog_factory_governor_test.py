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

    def test_an_unreported_overage_status_is_kept_as_none(self):
        meter = {"windows": {}, "byModel": {}, "overage": None, "samples": {}}
        gov.record(meter, gov.normalise({"rateLimitType": "seven_day", "utilization": 0.1}),
                   "opus", utc(2026, 12, 17, 2, 0, 0))
        self.assertIsNone(meter["overage"]["status"])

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

    def test_a_stage_done_by_code_is_charged_nothing(self):
        # Its events carry no model and no cost (a None field is left out).
        events.append(self.path, "run-started", now=utc(2026, 12, 15, 1), stage="verify",
                      item="BL-001", model=None, capUsd=None)
        events.append(self.path, "run-finished", now=utc(2026, 12, 15, 2), stage="verify",
                      item="BL-001", model=None, outcome="ok", usage=None, costUsd=None,
                      capUsd=None)
        events.append(self.path, "run-abandoned", now=utc(2026, 12, 15, 3), stage="verify",
                      item="BL-001", killed=True, model=None, capUsd=None)
        # A cap with no model to charge it to is not charged either.
        events.append(self.path, "run-abandoned", now=utc(2026, 12, 15, 4), stage="verify",
                      model=None, capUsd=2.0)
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

    def test_a_month_that_is_compressed_already_still_counts(self):
        events.append(self.path, "run-finished", now=utc(2026, 11, 30, 12), model="opus",
                      usage=self.usage(opus=1.0))
        events.upkeep(self.path, 1, 12, now=utc(2027, 1, 1))
        self.assertEqual([p.suffix for p in events._packed_files(self.path)], [".gz"])
        got = gov.ledger(self.path, utc(2026, 11, 27), utc(2026, 12, 4))
        self.assertEqual(got["opus"]["costUsd"], 1.0)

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


def done(**kw):
    base = {"exitCode": 0, "timedOut": False, "result": None, "error": None,
            "meter": None, "firstMeter": None, "violation": None}
    base.update(kw)
    return base


def info(window="seven_day", status="rejected", resets=1797746400, **extra):
    return dict({"status": status, "rateLimitType": window, "utilization": 1.0,
                 "resetsAt": resets}, **extra)


class ClassifyTest(unittest.TestCase):
    def test_operator_violation(self):
        found = gov.classify(done(violation={"kind": "api-billing", "detail": "key"}), False)
        self.assertEqual(found, {"kind": "api-billing", "detail": "key", "until": None})
        self.assertEqual(gov.classify(done(violation={"kind": "overage", "detail": "d"}),
                                      False)["kind"], "overage")
        self.assertEqual(gov.classify(done(violation={"kind": "connectors", "detail": "d"}),
                                      False)["kind"], "connectors")

    def test_unknown_violation_kind_is_not_an_operator_hold(self):
        self.assertIsNone(gov.classify(done(violation={"kind": "other", "detail": "d"}), False))

    def test_limit_from_rejected_window(self):
        found = gov.classify(done(meter=info()), False)
        self.assertEqual(found["kind"], "limit")
        self.assertEqual(found["until"], "2026-12-20T06:00:00Z")
        self.assertIn("seven_day", found["detail"])
        self.assertTrue(found["detail"].startswith("the plan's usage limit was reached"))

    def test_limit_from_first_meter_too(self):
        self.assertEqual(gov.classify(done(firstMeter=info()), False)["kind"], "limit")

    def test_limit_from_credits_required(self):
        found = gov.classify(done(meter={"status": "allowed", "errorCode": "credits_required",
                                         "rateLimitType": "seven_day", "utilization": 0.1,
                                         "resetsAt": 1797746400}), False)
        self.assertEqual(found["kind"], "limit")
        self.assertIsNone(found["until"])
        self.assertEqual(found["detail"], "the plan's usage limit was reached")

    def test_limit_from_result_text(self):
        result = {"is_error": True, "result": "  You've hit your limit"}
        self.assertEqual(gov.classify(done(result=result), False)["kind"], "limit")
        result = {"is_error": False, "result": "You've hit your limit"}
        self.assertIsNone(gov.classify(done(result=result), False))

    def test_until_is_latest_rejected_reset(self):
        meter = {"status": "rejected", "rateLimitType": "five_hour", "utilization": 1.0,
                 "resetsAt": 1797746400,
                 "unifiedWindows": {
                     "five_hour": {"utilization": 1.0, "resetsAt": 1797700000,
                                   "status": "rejected"},
                     "seven_day": {"utilization": 1.0, "resetsAt": 1797746400,
                                   "status": "rejected"},
                     "other": {"utilization": 0.1, "resetsAt": 1797999999,
                               "status": "allowed"}}}
        found = gov.classify(done(meter=meter), False)
        self.assertEqual(found["until"], "2026-12-20T06:00:00Z")
        self.assertIn("five_hour", found["detail"])

    def test_login(self):
        for status in (401, 403):
            found = gov.classify(done(result={"api_error_status": status, "is_error": True}),
                                 False)
            self.assertEqual(found, {"kind": "login", "until": None,
                                     "detail": "the login was refused (HTTP %d)" % status})

    def test_start(self):
        # Only a missing or unrunnable binary is the factory's fault.
        found = gov.classify(done(exitCode=None, error="no such file", startError="binary"),
                             False)
        self.assertEqual(found, {"kind": "start", "detail": "no such file", "until": None})
        self.assertIsNone(gov.classify(done(exitCode=None, timedOut=True, error="x"), False))
        self.assertIsNone(gov.classify(done(exitCode=None), False))

    def test_an_items_own_failure_to_start_is_not_a_hold(self):
        for why in ("cwd", "other"):
            with self.subTest(why=why):
                self.assertIsNone(gov.classify(done(exitCode=None, error="e", startError=why),
                                               False))
        # A run that did not say why (an older runner) is not blamed on the factory.
        self.assertIsNone(gov.classify(done(exitCode=None, error="no such file"), False))

    def test_a_probe_that_could_not_start_is_start_whatever_the_reason(self):
        for why in ("binary", "cwd", "other"):
            with self.subTest(why=why):
                found = gov.classify(done(exitCode=None, error="e", startError=why), True)
                self.assertEqual(found["kind"], "start")

    def test_a_run_that_succeeded_never_sets_a_limit_hold(self):
        clean = {"is_error": False, "subtype": "success", "result": "ok"}
        self.assertIsNone(gov.classify(done(result=clean, meter=info()), False))
        self.assertIsNone(gov.classify(done(result=clean, firstMeter=info()), True))
        failed = gov.classify(done(result=dict(clean, is_error=True), meter=info()), False)
        self.assertEqual(failed["kind"], "limit")
        self.assertEqual(gov.classify(done(error="run failed: exit 1", result=clean,
                                           meter=info()), False)["kind"], "limit")

    def test_a_run_that_succeeded_never_sets_a_probe_hold(self):
        # Only a violation can hold a run that succeeded.
        for status in (401, 403, 429, 503, 529):
            clean = {"is_error": False, "subtype": "success", "result": "ok",
                     "api_error_status": status}
            for is_probe in (False, True):
                with self.subTest(status=status, is_probe=is_probe):
                    self.assertIsNone(gov.classify(done(result=clean), is_probe))
        clean = {"is_error": False, "result": "ok", "api_error_status": 529}
        found = gov.classify(done(result=clean, violation={"kind": "connectors",
                                                           "detail": "d"}), False)
        self.assertEqual(found["kind"], "connectors")

    def test_service(self):
        for status in (429, 500, 503):
            found = gov.classify(done(result={"api_error_status": status, "is_error": True}),
                                 False)
            self.assertEqual(found["kind"], "service")
            self.assertEqual(found["detail"], "the service returned HTTP %d" % status)
        self.assertIsNone(gov.classify(done(result={"api_error_status": 404, "is_error": True}),
                                       False))

    def test_probe_failures_are_login(self):
        found = gov.classify(done(error="boom"), True)
        self.assertEqual(found["kind"], "login")
        self.assertEqual(found["detail"], "the probe failed: boom")
        found = gov.classify(done(timedOut=True), True)
        self.assertEqual(found["detail"], "the probe failed: it timed out")
        self.assertEqual(gov.classify(done(), True)["kind"], "login")   # no result object
        self.assertIsNone(gov.classify(done(result={"is_error": False}), True))

    def test_item_failures_and_clean_runs_are_none(self):
        self.assertIsNone(gov.classify(done(timedOut=True), False))
        self.assertIsNone(gov.classify(done(error="claude printed no result"), False))
        self.assertIsNone(gov.classify(done(result={"is_error": False, "result": "ok"}), False))

    def test_precedence(self):
        both = done(violation={"kind": "overage", "detail": "o"}, meter=info())
        self.assertEqual(gov.classify(both, False)["kind"], "overage")
        both = done(meter=info(), result={"api_error_status": 401, "is_error": True})
        self.assertEqual(gov.classify(both, False)["kind"], "limit")
        self.assertEqual(gov.classify(done(result={"api_error_status": 429, "is_error": True},
                                          meter=info(status="allowed")), False)["kind"],
                         "service")


# The three failures measured on 2026-12-17 (Claude Code 2.1.327), as the
# runner returns them: synthetic, built from the front-half spec's facts table.
def no_login(**kw):
    """A result object in 0.4 s; the assistant line before it named the error."""
    return done(exitCode=1, error="run failed: exit 1", assistantError="authentication_failed",
                apiRetries=0, apiRetryStatus=None,
                result=dict({"type": "result", "subtype": "success", "is_error": True,
                             "api_error_status": None, "terminal_reason": "api_error",
                             "result": "Not logged in · Please run /login"}, **kw))


def unknown_model(name="opus-9", **kw):
    """A result object in 1.4 s with HTTP 404 not_found_error."""
    return done(exitCode=1, error="run failed: exit 1", assistantError="model_not_found",
                apiRetries=0, apiRetryStatus=None,
                result=dict({"type": "result", "is_error": True, "api_error_status": 404,
                             "api_error_type": "not_found_error", "terminal_reason": "api_error",
                             "result": "There's an issue with the selected model (%s). It may "
                                       "not exist or you may not have access to it." % name},
                            **kw))


def no_network(retries=10, status=None):
    """No result object: api_retry lines until the runner's time limit ended it."""
    return done(exitCode=-9, timedOut=True, error="timed out after 150s", result=None,
                apiRetries=retries, apiRetryStatus=status, assistantError=None)


class RetriesAtTheEndTest(unittest.TestCase):
    """apiRetries means "still retrying when the run ended"."""

    def test_the_measured_no_network_stream_is_service(self):
        found = gov.classify(no_network(10), False)
        self.assertEqual(found["kind"], "service")
        self.assertIn("10 API retries", found["detail"])

    def test_retries_that_ended_with_an_answer_leave_a_timeout_the_items(self):
        self.assertIsNone(gov.classify(no_network(0, 529), False))

    def test_retries_after_the_answer_are_service(self):
        self.assertEqual(gov.classify(no_network(3, 529), False)["kind"], "service")


class MeasuredClassifyTest(unittest.TestCase):
    """classify reads the signals the CLI was measured to send."""
    MODEL = "the model opus-9 that the groom stage uses does not exist, or this account cannot use it"

    def test_not_logged_in_is_login_for_a_probe_an_item_and_a_job(self):
        for is_probe, stage in ((True, None), (False, "groom"), (False, "prioritize")):
            with self.subTest(is_probe=is_probe, stage=stage):
                found = gov.classify(no_login(), is_probe, model="haiku", stage=stage)
                self.assertEqual(found, {"kind": "login", "until": None,
                                         "detail": "claude is not logged in: run claude and "
                                                   "type /login"})

    def test_either_login_signal_is_enough(self):
        named = done(error="run failed: exit 1", assistantError="authentication_failed",
                     result={"is_error": True, "api_error_status": None})
        self.assertEqual(gov.classify(named, False)["kind"], "login")
        said = no_login()
        said["assistantError"] = None
        self.assertEqual(gov.classify(said, False)["kind"], "login")
        # The text counts only on an error result.
        clean = {"is_error": False, "subtype": "success", "result": "Not logged in · ok"}
        self.assertIsNone(gov.classify(done(result=clean), False))

    def test_the_login_text_counts_only_on_an_api_error_result(self):
        for terminal in ("completed", None):
            with self.subTest(terminal=terminal):
                said = no_login(terminal_reason=terminal)
                said["assistantError"] = None
                found = gov.classify(said, False)
                self.assertNotEqual((found or {}).get("kind"), "login")
        # The measured result has terminal_reason api_error and is still login.
        said = no_login()
        said["assistantError"] = None
        self.assertEqual(gov.classify(said, False)["kind"], "login")

    def test_a_missing_model_reads_sensibly(self):
        found = gov.classify(unknown_model(), False)
        self.assertEqual(found["kind"], "model")
        self.assertNotIn("None", found["detail"])
        self.assertIn("the model this run asked for", found["detail"])

    def test_a_missing_model_with_only_a_stage_reads_sensibly(self):
        found = gov.classify(unknown_model(), False, stage="groom")
        self.assertEqual(found["detail"], "the model the groom stage uses does not exist, or "
                                          "this account cannot use it")

    def test_a_model_that_does_not_exist_names_the_model_and_the_stage(self):
        found = gov.classify(unknown_model(), False, model="opus-9", stage="groom")
        self.assertEqual(found, {"kind": "model", "until": None, "detail": self.MODEL})
        job = gov.classify(unknown_model(), False, model="opus-9", stage="prioritize")
        self.assertEqual(job["detail"], "the model opus-9 that the prioritize stage uses does "
                                        "not exist, or this account cannot use it")

    def test_the_drawing_stage_is_called_what_the_reader_calls_it(self):
        found = gov.classify(unknown_model(), False, model="opus-9", stage="wireframe")
        self.assertEqual(found["detail"], "the model opus-9 that the drawing stage uses does not "
                                          "exist, or this account cannot use it")

    def test_a_probe_on_a_model_that_does_not_exist_names_the_probes_model(self):
        found = gov.classify(unknown_model("haiku-0"), True, model="haiku-0")
        self.assertEqual(found, {"kind": "model", "until": None,
                                 "detail": "the probe's model haiku-0 does not exist, or this "
                                           "account cannot use it"})

    def test_either_model_signal_is_enough(self):
        named = done(error="run failed: exit 1", assistantError="model_not_found",
                     result={"is_error": True})
        self.assertEqual(gov.classify(named, False, model="opus-9", stage="groom")["kind"],
                         "model")
        status = unknown_model()
        status["assistantError"] = None
        self.assertEqual(gov.classify(status, False, model="opus-9", stage="groom")["kind"],
                         "model")
        # A 404 of another type is not a missing model.
        other = done(result={"is_error": True, "api_error_status": 404,
                             "api_error_type": "other_error"})
        self.assertIsNone(gov.classify(other, False, model="opus", stage="groom"))

    def test_retries_with_no_result_are_service_for_a_probe_an_item_and_a_job(self):
        for is_probe, stage in ((True, None), (False, "groom"), (False, "prioritize")):
            with self.subTest(is_probe=is_probe, stage=stage):
                found = gov.classify(no_network(), is_probe, model="opus", stage=stage)
                self.assertEqual(found, {"kind": "service", "until": None,
                                         "detail": "no result after 10 API retries, the last "
                                                   "with no HTTP status (no network?)"})
        found = gov.classify(no_network(3, 529), False, model="opus", stage="groom")
        self.assertEqual(found["detail"], "no result after 3 API retries, the last with HTTP 529")
        found = gov.classify(no_network(1, 503), False)
        self.assertEqual(found["detail"], "no result after 1 API retry, the last with HTTP 503")

    def test_a_probe_that_timed_out_with_retries_is_no_longer_login(self):
        self.assertEqual(gov.classify(no_network(), True)["kind"], "service")
        self.assertEqual(gov.classify(no_network(retries=0), True)["kind"], "login")

    def test_retries_followed_by_a_result_are_read_from_the_result(self):
        # A result object came: the retries ended, and the result says what happened.
        clean = {"is_error": False, "subtype": "success", "result": "ok"}
        self.assertIsNone(gov.classify(done(result=clean, apiRetries=4), False))
        failed = done(error="run failed: exit 1", apiRetries=4,
                      result={"is_error": True, "api_error_status": None})
        self.assertIsNone(gov.classify(failed, False))      # still the item's
        overloaded = done(error="run failed: exit 1", apiRetries=4, apiRetryStatus=None,
                          result={"is_error": True, "api_error_status": 529})
        self.assertEqual(gov.classify(overloaded, False)["detail"], "the service returned HTTP 529")

    def test_a_run_that_succeeded_is_not_held_by_a_leftover_error_name(self):
        clean = {"is_error": False, "subtype": "success", "result": "ok"}
        for name in ("authentication_failed", "model_not_found"):
            for is_probe in (False, True):
                with self.subTest(name=name, is_probe=is_probe):
                    self.assertIsNone(gov.classify(done(result=clean, assistantError=name),
                                                   is_probe, model="opus", stage="groom"))

    def test_a_run_without_the_new_keys_reads_as_before(self):
        # An older runner's dict: no apiRetries, no assistantError.
        self.assertEqual(gov.classify(done(timedOut=True), True)["kind"], "login")
        self.assertIsNone(gov.classify(done(timedOut=True), False))
        odd = done(timedOut=True, apiRetries="ten")
        self.assertIsNone(gov.classify(odd, False))

    def test_model_is_an_operator_hold_with_no_probe(self):
        self.assertIn("model", gov.OPERATOR_HOLDS)
        self.assertNotIn("model", gov.PROBE_HOLDS)
        hold = gov.hold_after(None, {"kind": "model", "detail": "d", "until": None},
                              utc(2026, 12, 17, 12, 0, 0))
        self.assertIsNone(hold["nextProbeAt"])


class HoldScheduleTest(unittest.TestCase):
    NOW = utc(2026, 12, 17, 12, 0, 0)

    def test_probe_wait(self):
        got = [gov.probe_wait_minutes(n) for n in range(1, 9)]
        self.assertEqual(got, [10, 20, 40, 80, 160, 320, 360, 360])
        self.assertEqual(gov.probe_wait_minutes(0), 10)
        self.assertEqual(gov.probe_wait_minutes(-3), 10)

    def test_first_hold(self):
        found = {"kind": "login", "detail": "d", "until": None}
        hold = gov.hold_after(None, found, self.NOW)
        self.assertEqual(hold, {"kind": "login", "since": "2026-12-17T12:00:00Z",
                                "detail": "d", "until": None,
                                "nextProbeAt": "2026-12-17T12:10:00Z", "tries": 1})

    def test_repeat_keeps_since(self):
        found = {"kind": "login", "detail": "d2", "until": None}
        prev = {"kind": "login", "since": "2026-12-17T11:00:00Z", "detail": "d",
                "until": None, "nextProbeAt": "x", "tries": 1}
        hold = gov.hold_after(prev, found, self.NOW)
        self.assertEqual(hold["since"], "2026-12-17T11:00:00Z")
        self.assertEqual(hold["tries"], 2)
        self.assertEqual(hold["detail"], "d2")
        self.assertEqual(hold["nextProbeAt"], "2026-12-17T12:20:00Z")

    def test_a_change_between_login_start_and_service_keeps_the_schedule(self):
        # An outage whose probes alternate between 529 (service) and a time-out
        # (login) must back off, not be probed every 10 minutes.
        for before, after in (("service", "login"), ("login", "start"), ("start", "service")):
            with self.subTest(before=before, after=after):
                prev = {"kind": before, "since": "2026-12-17T11:00:00Z", "detail": "d",
                        "until": None, "nextProbeAt": "x", "tries": 4}
                hold = gov.hold_after(prev, {"kind": after, "detail": "d2", "until": None},
                                      self.NOW)
                self.assertEqual((hold["kind"], hold["detail"]), (after, "d2"))
                self.assertEqual((hold["since"], hold["tries"]), ("2026-12-17T11:00:00Z", 5))
                self.assertEqual(hold["nextProbeAt"], "2026-12-17T14:40:00Z")   # 160 minutes

    def test_a_change_to_or_from_limit_or_an_operator_hold_resets(self):
        for before, after in (("service", "limit"), ("limit", "login"),
                              ("login", "overage"), ("connectors", "service")):
            with self.subTest(before=before, after=after):
                prev = {"kind": before, "since": "2026-12-17T11:00:00Z", "detail": "d",
                        "until": None, "nextProbeAt": "x", "tries": 4}
                hold = gov.hold_after(prev, {"kind": after, "detail": "d", "until": None},
                                      self.NOW)
                self.assertEqual((hold["since"], hold["tries"]), ("2026-12-17T12:00:00Z", 1))

    def test_operator_hold_has_no_probe(self):
        hold = gov.hold_after(None, {"kind": "overage", "detail": "d", "until": None}, self.NOW)
        self.assertIsNone(hold["nextProbeAt"])
        self.assertEqual(hold["tries"], 1)

    def test_limit_with_until(self):
        until = "2026-12-17T15:00:00Z"
        hold = gov.hold_after(None, {"kind": "limit", "detail": "d", "until": until}, self.NOW)
        self.assertEqual(hold["nextProbeAt"], until)
        self.assertEqual(hold["until"], until)

    def test_limit_without_until(self):
        hold = gov.hold_after(None, {"kind": "limit", "detail": "d", "until": None}, self.NOW)
        self.assertEqual(hold["nextProbeAt"], "2026-12-17T13:00:00Z")

    def test_limit_with_past_until_uses_the_wait(self):
        found = {"kind": "limit", "detail": "d", "until": "2026-12-17T10:00:00Z"}
        hold = gov.hold_after(None, found, self.NOW)
        self.assertEqual(hold["nextProbeAt"], "2026-12-17T12:10:00Z")

    def test_tries_is_always_a_whole_number(self):
        found = {"kind": "login", "detail": "d", "until": None}
        for stored, tries in ((2.0, 3), (2.7, 3), ("3", 1), (True, 1), (None, 1),
                              (float("nan"), 1), (float("inf"), 1)):
            with self.subTest(stored=stored):
                prev = {"kind": "login", "since": "2026-12-17T11:00:00Z", "tries": stored}
                hold = gov.hold_after(prev, found, self.NOW)
                self.assertEqual(hold["tries"], tries)
                self.assertIs(type(hold["tries"]), int)

    def test_later_of_until_and_wait_for_other_kinds(self):
        found = {"kind": "service", "detail": "d", "until": "2026-12-17T14:00:00Z"}
        self.assertEqual(gov.hold_after(None, found, self.NOW)["nextProbeAt"],
                         "2026-12-17T14:00:00Z")


CFG = store.DEFAULT_CONFIG["governor"]
NOW = utc(2026, 12, 17, 12, 0, 0)


def meter_of(**windows):
    """windows as name=(utilization, resetsAt, status)."""
    meter = {"windows": {}, "byModel": {}, "overage": None, "samples": {}}
    for name, (util, resets, status) in windows.items():
        meter["windows"][name] = {"utilization": util, "resetsAt": resets,
                                  "status": status, "at": "2026-12-17T11:55:00Z"}
    return meter


class ThresholdFreshTest(unittest.TestCase):
    def test_threshold(self):
        self.assertEqual(gov.threshold(CFG, "five_hour"), 90)
        self.assertEqual(gov.threshold(CFG, "five_hour_x"), 90)
        self.assertEqual(gov.threshold(CFG, "seven_day"), 80)

    def test_fresh(self):
        meter = meter_of(seven_day=(0.1, RESET, "allowed"))
        self.assertTrue(gov.fresh(meter, ["seven_day"], NOW, 30))
        self.assertFalse(gov.fresh(meter, ["seven_day"], NOW, 4))
        self.assertFalse(gov.fresh(meter, [], NOW, 30))
        self.assertFalse(gov.fresh(meter, ["seven_day", "gone"], NOW, 30))

    def test_a_window_without_a_usable_time_is_stale(self):
        for at in (None, "yesterday", 5):
            meter = meter_of(seven_day=(0.1, RESET, "allowed"))
            meter["windows"]["seven_day"]["at"] = at
            self.assertFalse(gov.fresh(meter, ["seven_day"], NOW, 30), at)
        for meter in ({}, {"windows": None}, {"windows": {"seven_day": 5}},
                      {"windows": {"seven_day": {"utilization": 0.1}}}):
            self.assertFalse(gov.fresh(meter, ["seven_day"], NOW, 30), meter)


class ReserveTest(unittest.TestCase):
    def test_below_and_at_the_reserve(self):
        self.assertIsNone(gov.reserve_problem(
            meter_of(seven_day=(0.79, RESET, "allowed")), CFG, "haiku", NOW))
        problem = gov.reserve_problem(
            meter_of(seven_day=(0.80, RESET, "allowed")), CFG, "haiku", NOW)
        self.assertEqual(problem, "seven_day is at 80% of the account's allowance "
                                  "(the reserve starts at 80%)")

    def test_five_hour_uses_its_own_threshold(self):
        meter = meter_of(five_hour_x=(0.85, RESET, "allowed"))
        self.assertIsNone(gov.reserve_problem(meter, CFG, "haiku", NOW))
        meter = meter_of(five_hour_x=(0.90, RESET, "allowed"))
        self.assertIn("reserve starts at 90%", gov.reserve_problem(meter, CFG, "haiku", NOW))

    def test_rejected_refuses_whatever_the_number(self):
        meter = meter_of(seven_day=(0.1, RESET, "rejected"))
        self.assertEqual(gov.reserve_problem(meter, CFG, "haiku", NOW),
                         "seven_day is at its limit until " + RESET)

    def test_a_reset_window_is_ignored(self):
        meter = meter_of(seven_day=(0.99, "2026-12-17T11:00:00Z", "rejected"))
        self.assertIsNone(gov.reserve_problem(meter, CFG, "haiku", NOW))
        meter = meter_of(seven_day=(0.99, None, "allowed"))
        self.assertIsNotNone(gov.reserve_problem(meter, CFG, "haiku", NOW))

    def test_spent_since_pushes_over(self):
        meter = meter_of(seven_day=(0.78, RESET, "allowed"))
        cfg = dict(CFG, ratePerPoint={"seven_day": 2.0})
        calls = []

        def spent(name, at):
            calls.append((name, at))
            return 6.0          # 3 points

        problem = gov.reserve_problem(meter, cfg, "haiku", NOW, spent)
        self.assertIn("is at 81% ", problem)
        self.assertEqual(calls, [("seven_day", "2026-12-17T11:55:00Z")])

    def test_spent_since_without_a_rate_adds_nothing(self):
        meter = meter_of(seven_day=(0.78, RESET, "allowed"))
        self.assertIsNone(gov.reserve_problem(meter, CFG, "haiku", NOW, lambda n, a: 99.0))

    def test_empty_meter_passes(self):
        self.assertIsNone(gov.reserve_problem(meter_of(), CFG, "haiku", NOW))

    def test_a_reading_without_a_usable_time_is_used_but_adds_no_spend(self):
        cfg = dict(CFG, ratePerPoint={"seven_day": 2.0})

        def spent(name, at):
            raise AssertionError("the ledger was asked from an unknown time")

        for at in (None, "yesterday", 5):
            with self.subTest(at=at):
                meter = meter_of(seven_day=(0.78, RESET, "allowed"))
                meter["windows"]["seven_day"]["at"] = at
                self.assertIsNone(gov.reserve_problem(meter, cfg, "haiku", NOW, spent))
                meter["windows"]["seven_day"]["utilization"] = 0.85     # still read
                self.assertIn("is at 85% ", gov.reserve_problem(meter, cfg, "haiku", NOW, spent))
        meter = meter_of(seven_day=(0.85, RESET, "allowed"))
        del meter["windows"]["seven_day"]["at"]
        self.assertIn("is at 85% ", gov.reserve_problem(meter, cfg, "haiku", NOW, spent))

    def test_missing_keys_never_raise(self):
        for meter in ({}, {"windows": None, "byModel": None},
                      {"windows": {"seven_day": 5}},
                      {"windows": {"seven_day": {}}},
                      {"windows": {"seven_day": {"utilization": "x"}}},
                      {"windows": {"seven_day": {"utilization": 0.1}}, "byModel": {"haiku": 3}},
                      {"windows": {"seven_day": {"utilization": 0.1}},
                       "byModel": {"haiku": {"windows": "seven_day"}}},
                      {"windows": {"seven_day": {"utilization": 0.1,
                                                 "at": "2026-12-17T11:55:00Z"}},
                       "samples": None}):
            with self.subTest(meter=meter):
                self.assertIsNone(gov.reserve_problem(meter, CFG, "haiku", NOW,
                                                      lambda n, a: 0.0))


class ShareTest(unittest.TestCase):
    def meter(self):
        return meter_of(seven_day=(0.1, RESET, "allowed"))

    def cfg(self, **share):
        return dict(CFG, ratePerPoint={"seven_day": 2.0},
                    share=dict(CFG["share"], **share))

    def test_no_rate(self):
        out = gov.share_state(self.meter(), CFG, {}, "haiku", 10.0)
        self.assertIsNone(out["allowedUsd"])
        self.assertIs(out["over"], False)
        self.assertEqual((out["family"], out["mode"], out["sharePercent"], out["window"]),
                         ("haiku", "report", 20, "seven_day"))
        self.assertIsNone(out["rate"]["usdPerPoint"])
        self.assertEqual(out["usedUsd"], 0.0)

    def test_allowed_and_over(self):
        cfg = self.cfg()
        out = gov.share_state(self.meter(), cfg, {}, "haiku", 10.0)
        self.assertEqual(out["allowedUsd"], 40.0)
        self.assertEqual(out["rate"]["usdPerPoint"], 2.0)
        self.assertIs(out["over"], False)
        used = {"haiku": {"costUsd": 35.0}}
        self.assertIs(gov.share_state(self.meter(), cfg, used, "haiku", 10.0)["over"], True)
        used = {"haiku": {"costUsd": 25.0}}
        out = gov.share_state(self.meter(), cfg, used, "claude-haiku-5", 10.0)
        self.assertIs(out["over"], False)
        self.assertEqual(out["usedUsd"], 25.0)

    def test_family_override_and_mode(self):
        cfg = self.cfg(models={"opus": 50}, mode="on")
        out = gov.share_state(self.meter(), cfg, {}, "opus", 1.0)
        self.assertEqual((out["sharePercent"], out["allowedUsd"], out["mode"]),
                         (50, 100.0, "on"))

    def test_five_hour_only_has_no_window(self):
        meter = meter_of(five_hour=(0.1, RESET, "allowed"))
        out = gov.share_state(meter, CFG, {}, "haiku", 1.0)
        self.assertIsNone(out["window"])
        self.assertIsNone(out["rate"])
        self.assertIs(out["over"], False)


class BudgetTest(_Machine):
    def setUp(self):
        super().setUp()
        self.path = self.base / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)

    def meter(self):
        meter = meter_of(seven_day=(0.5, "2026-12-20T06:00:00Z", "allowed"),
                         five_hour=(0.25, "2026-12-17T15:00:00Z", "allowed"))
        meter["windows"]["seven_day"]["at"] = "2026-12-17T11:40:00Z"
        meter["byModel"]["haiku"] = {"at": "2026-12-17T11:40:00Z", "windows": ["seven_day"]}
        meter["overage"] = {"status": "rejected", "using": False, "at": "2026-12-17T11:40:00Z"}
        return meter

    def test_empty_project_and_meter(self):
        empty = {"windows": {}, "byModel": {}, "overage": None, "samples": {}}
        out = gov.budget(self.path, CFG, empty, NOW)
        self.assertEqual(out, {
            "windows": [], "models": [], "overage": None, "shareMode": "report",
            "week": {"start": "2026-12-14T00:00:00Z", "end": "2026-12-21T00:00:00Z"},
            "meterMaxAgeMinutes": 30})

    def test_windows_and_week(self):
        out = gov.budget(self.path, CFG, self.meter(), NOW)
        self.assertEqual([w["name"] for w in out["windows"]], ["five_hour", "seven_day"])
        self.assertEqual(out["windows"][1], {
            "name": "seven_day", "percent": 50, "resetsAt": "2026-12-20T06:00:00Z",
            "at": "2026-12-17T11:40:00Z", "ageMinutes": 20, "threshold": 80,
            "status": "allowed"})
        self.assertEqual(out["windows"][0]["threshold"], 90)
        self.assertEqual(out["week"], {"start": "2026-12-13T06:00:00Z",
                                       "end": "2026-12-20T06:00:00Z"})
        self.assertEqual(out["overage"]["status"], "rejected")

    def test_models_with_a_rate_and_without(self):
        events.append(self.path, "run-finished", now=utc(2026, 12, 15, 1),
                      model="claude-haiku-5-5",
                      usage={"claude-haiku-5-5": {"costUSD": 3.0}})
        events.append(self.path, "run-abandoned", now=utc(2026, 12, 15, 2), model="opus",
                      capUsd=4.0)
        cfg = dict(CFG, ratePerPoint={"seven_day": 2.0})
        out = gov.budget(self.path, cfg, self.meter(), NOW)
        self.assertEqual([m["family"] for m in out["models"]], ["haiku", "opus"])
        haiku, opus = out["models"]
        self.assertEqual((haiku["costUsd"], haiku["runs"], haiku["sharePercent"],
                          haiku["window"], haiku["usedPercent"]),
                         (3.0, 1, 20, "seven_day", 1.5))
        self.assertEqual(haiku["rate"], {"usdPerPoint": 2.0, "source": "hand", "samples": 0})
        self.assertEqual((opus["estimatedUsd"], opus["costUsd"]), (4.0, 4.0))
        self.assertEqual(opus["window"], "seven_day")      # no reading for opus: seven_day
        out = gov.budget(self.path, CFG, self.meter(), NOW)
        self.assertIsNone(out["models"][0]["usedPercent"])
        self.assertIsNone(out["models"][0]["rate"]["usdPerPoint"])

    def test_five_hour_only_has_no_window_or_rate(self):
        events.append(self.path, "run-abandoned", now=utc(2026, 12, 15, 2), model="opus",
                      capUsd=4.0)
        meter = meter_of(five_hour=(0.1, RESET, "allowed"))
        row = gov.budget(self.path, CFG, meter, NOW)["models"][0]
        self.assertIsNone(row["window"])
        self.assertIsNone(row["rate"])
        self.assertIsNone(row["usedPercent"])


if __name__ == "__main__":
    unittest.main()
