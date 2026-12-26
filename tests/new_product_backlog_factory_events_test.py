"""factory_events: the append-only log and its archival."""
import gzip
import json
import os
import sys
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402
import factory_events as events  # noqa: E402
import factory_store as store  # noqa: E402


def utc(*parts):
    return datetime(*parts, tzinfo=timezone.utc)


def finished(path, when, outcome="ok", stage="probe", cost=0.01):
    return events.append(
        path, "run-finished", now=when, run="r", stage=stage, outcome=outcome,
        usage={"claude-haiku-5-5": {"inputTokens": 10, "outputTokens": 2,
                                    "cacheReadInputTokens": 1, "cacheCreationInputTokens": 5,
                                    "costUSD": cost}})


class _Project(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = Path(self._dir.name).resolve() / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        self.dir = store.factory_dir(self.path)

    def tearDown(self):
        self._dir.cleanup()


class AppendTest(_Project):
    def test_one_json_line_per_event_in_a_monthly_file(self):
        event = events.append(self.path, "run-started", now=utc(2026, 12, 14, 15, 0),
                              run="r1", stage="probe", item=None)
        self.assertEqual(event, {"ts": "2026-12-14T15:00:00Z", "type": "run-started",
                                 "run": "r1", "stage": "probe"})
        events.append(self.path, "stopped", now=utc(2027, 1, 2, 3, 4), by="editor")
        self.assertEqual((self.dir / "events-2026-12.jsonl").read_text().count("\n"), 1)
        self.assertEqual(json.loads((self.dir / "events-2027-01.jsonl").read_text()),
                         {"ts": "2027-01-02T03:04:00Z", "type": "stopped", "by": "editor"})

    def test_recent_is_newest_first_across_files_and_skips_a_torn_line(self):
        for day in (1, 2, 3):
            events.append(self.path, "a", now=utc(2026, 11, day), n=day)
        events.append(self.path, "a", now=utc(2026, 12, 1), n=4)
        with open(self.dir / "events-2026-12.jsonl", "a") as f:
            f.write('{"ts": "2026-12-02T00:00')          # a write cut short
        self.assertEqual([e["n"] for e in events.recent(self.path)], [4, 3, 2, 1])
        self.assertEqual([e["n"] for e in events.recent(self.path, 2)], [4, 3])

    def test_append_after_a_torn_line_keeps_the_new_event(self):
        events.append(self.path, "a", now=utc(2026, 12, 1), n=1)
        with open(self.dir / "events-2026-12.jsonl", "a") as f:
            f.write('{"ts": "2026-12-02T00:00')
        events.append(self.path, "a", now=utc(2026, 12, 3), n=2)
        self.assertEqual([e["n"] for e in events.recent(self.path)], [2, 1])

    def test_a_lone_surrogate_is_written_as_a_replacement_character(self):
        # Re-review 3, Minor 11: a handler's exception text held one, and the
        # run-finished event failed the tick.
        events.append(self.path, "run-finished", now=utc(2026, 12, 1), error="bad \ud800 value")
        self.assertEqual(events.recent(self.path)[0]["error"], "bad � value")

    def test_recent_on_a_project_with_no_log(self):
        self.assertEqual(events.recent(self.path), [])


class DaysTest(_Project):
    def test_run_finished_events_fold_into_day_totals(self):
        finished(self.path, utc(2026, 12, 14, 1))
        finished(self.path, utc(2026, 12, 14, 2), outcome="failed", stage="groom", cost=0.5)
        finished(self.path, utc(2026, 12, 13, 2))
        events.append(self.path, "run-started", now=utc(2026, 12, 14, 3))
        days = events.days(self.path, 14, now=utc(2026, 12, 14, 12))
        self.assertEqual(sorted(days), ["2026-12-13", "2026-12-14"])
        day = days["2026-12-14"]
        self.assertEqual(day["runs"], 2)
        self.assertEqual(day["outcomes"], {"ok": 1, "failed": 1})
        self.assertEqual(day["stages"], {"probe": 1, "groom": 1})
        model = day["models"]["claude-haiku-5-5"]
        self.assertEqual(model["inputTokens"], 20)
        self.assertEqual(model["cacheCreationInputTokens"], 10)
        self.assertAlmostEqual(model["costUSD"], 0.51)

    def test_a_run_without_a_model_counts_its_outcome_and_stage_and_no_model(self):
        events.append(self.path, "run-finished", now=utc(2026, 12, 14, 1), run="r",
                      stage="verify", item="BL-001", model=None, outcome="failed",
                      usage=None, costUsd=None, capUsd=None)
        finished(self.path, utc(2026, 12, 14, 2))
        day = events.days(self.path, 14, now=utc(2026, 12, 14, 12))["2026-12-14"]
        self.assertEqual(day["runs"], 2)
        self.assertEqual(day["outcomes"], {"failed": 1, "ok": 1})
        self.assertEqual(day["stages"], {"verify": 1, "probe": 1})
        self.assertEqual(list(day["models"]), ["claude-haiku-5-5"])

    def test_only_the_last_n_days(self):
        finished(self.path, utc(2026, 12, 1, 1))
        finished(self.path, utc(2026, 12, 14, 1))
        self.assertEqual(sorted(events.days(self.path, 14, now=utc(2026, 12, 14, 12))),
                         ["2026-12-01", "2026-12-14"])
        self.assertEqual(sorted(events.days(self.path, 13, now=utc(2026, 12, 14, 12))),
                         ["2026-12-14"])


class UpkeepTest(_Project):
    def test_old_months_are_rolled_up_then_compressed(self):
        finished(self.path, utc(2026, 8, 20, 1))
        finished(self.path, utc(2026, 9, 14, 1))      # exactly 3 months old in December
        finished(self.path, utc(2026, 10, 1, 1))      # 2 months old: left alone
        done = events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertEqual(done, [("compressed", "events-2026-08.jsonl"),
                                ("compressed", "events-2026-09.jsonl")])
        self.assertFalse((self.dir / "events-2026-08.jsonl").exists())
        self.assertTrue((self.dir / "events-2026-10.jsonl").exists())
        with gzip.open(self.dir / "events-2026-08.jsonl.gz", "rt") as f:
            self.assertEqual(json.loads(f.readline())["type"], "run-finished")
        summary = events.load_summary(self.path)
        self.assertEqual(summary["rolled"], ["2026-08", "2026-09"])
        self.assertEqual(summary["days"]["2026-08-20"]["runs"], 1)

    def test_the_summary_keeps_history_after_compression(self):
        finished(self.path, utc(2026, 8, 20, 1))
        events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        days = events.days(self.path, 365, now=utc(2026, 12, 14))
        self.assertEqual(days["2026-08-20"]["runs"], 1)

    def test_a_month_is_never_counted_twice(self):
        finished(self.path, utc(2026, 8, 20, 1))
        live = self.dir / "events-2026-08.jsonl"
        leftover = live.read_bytes()
        events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        # A crash after the roll-up but before the unlink leaves the file behind.
        live.write_bytes(leftover)
        events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertFalse(live.exists())
        self.assertEqual(events.load_summary(self.path)["days"]["2026-08-20"]["runs"], 1)
        with gzip.open(self.dir / "events-2026-08.jsonl.gz", "rt") as f:
            self.assertEqual(len(f.read().splitlines()), 1)

    def test_a_late_event_in_a_rolled_month_is_counted_and_archived(self):
        finished(self.path, utc(2026, 8, 20, 1))
        events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        finished(self.path, utc(2026, 8, 20, 5))      # a clock that went backwards
        done = events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertEqual(done, [("compressed", "events-2026-08.jsonl")])
        self.assertEqual(events.load_summary(self.path)["days"]["2026-08-20"]["runs"], 2)
        with gzip.open(self.dir / "events-2026-08.jsonl.gz", "rt") as f:
            stamps = [json.loads(line)["ts"] for line in f]
        self.assertEqual(stamps, ["2026-08-20T01:00:00Z", "2026-08-20T05:00:00Z"])

    def test_an_archive_not_in_rolled_is_folded_on_the_next_pass(self):
        finished(self.path, utc(2026, 8, 20, 1))
        events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        (self.dir / "summary.json").unlink()
        events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        summary = events.load_summary(self.path)
        self.assertEqual(summary["rolled"], ["2026-08"])
        self.assertEqual(summary["days"]["2026-08-20"]["runs"], 1)

    def test_an_old_archive_is_folded_before_it_is_deleted(self):
        finished(self.path, utc(2025, 12, 1, 1))
        events.upkeep(self.path, 3, 12, now=utc(2026, 6, 1))
        (self.dir / "summary.json").unlink()
        done = events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertEqual(done, [("deleted", "events-2025-12.jsonl.gz")])
        self.assertEqual(events.load_summary(self.path)["days"]["2025-12-01"]["runs"], 1)

    def test_a_corrupt_summary_is_set_aside_and_rebuilt(self):
        finished(self.path, utc(2026, 8, 20, 1))
        events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        (self.dir / "summary.json").write_text("{not json")
        done = events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertEqual(done, [("summary-reset", "summary.json.20261214T000000Z.bad")])
        self.assertEqual((self.dir / "summary.json.20261214T000000Z.bad").read_text(),
                         "{not json")
        self.assertEqual(events.load_summary(self.path)["days"]["2026-08-20"]["runs"], 1)

    def test_an_unreadable_archive_is_reported_and_left_alone(self):
        store.ensure_dir(self.path)
        bad = self.dir / "events-2025-01.jsonl.gz"
        bad.write_bytes(b"this is not gzip")
        done = events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertEqual(done, [("unreadable", "events-2025-01.jsonl.gz")])
        self.assertTrue(bad.exists())
        self.assertEqual(events.load_summary(self.path)["rolled"], [])

    def test_an_unreadable_live_month_is_not_recorded_as_empty(self):
        store.ensure_dir(self.path)
        live = self.dir / "events-2026-01.jsonl"
        live.mkdir()                                   # reading it raises OSError
        done = events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertEqual(done, [("unreadable", "events-2026-01.jsonl")])
        self.assertTrue(live.is_dir())
        self.assertEqual(events.load_summary(self.path)["rolled"], [])

    def test_a_malformed_run_finished_does_not_stop_upkeep(self):
        events.append(self.path, "run-finished", now=utc(2026, 8, 20, 1), usage="oops")
        events.append(self.path, "run-finished", now=utc(2026, 8, 20, 2),
                      usage={"m": "x", "n": {"inputTokens": True, "outputTokens": 3}})
        with open(self.dir / "events-2026-08.jsonl", "a") as f:
            f.write('{"type": "run-finished"}\n')
        done = events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertEqual(done, [("compressed", "events-2026-08.jsonl")])
        day = events.load_summary(self.path)["days"]["2026-08-20"]
        self.assertEqual(day["runs"], 2)
        self.assertEqual(day["models"]["n"]["inputTokens"], 0)
        self.assertEqual(day["models"]["n"]["outputTokens"], 3)

    def test_a_line_torn_inside_a_multibyte_character_costs_only_itself(self):
        events.append(self.path, "run-finished", now=utc(2026, 8, 20, 1), outcome="ok")
        events.append(self.path, "run-finished", now=utc(2026, 8, 20, 2), outcome="ok")
        live = self.dir / "events-2026-08.jsonl"
        with open(live, "ab") as f:
            f.write('{"type": "x", "note": "caf'.encode() + "\u00e9".encode()[:1])
        events.append(self.path, "run-finished", now=utc(2026, 8, 20, 3), outcome="ok")
        self.assertEqual(len(events.recent(self.path)), 3)
        done = events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertEqual(done, [("compressed", "events-2026-08.jsonl")])
        self.assertEqual(events.load_summary(self.path)["days"]["2026-08-20"]["runs"], 3)
        self.assertEqual(events.days(self.path, 365, now=utc(2026, 12, 14))
                         ["2026-08-20"]["runs"], 3)

    def test_an_unreadable_summary_is_not_set_aside(self):
        finished(self.path, utc(2026, 8, 20, 1))
        (self.dir / "summary.json").mkdir()
        with self.assertRaises(OSError):
            events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertTrue((self.dir / "summary.json").is_dir())
        self.assertTrue((self.dir / "events-2026-08.jsonl").exists())
        self.assertEqual([p.name for p in self.dir.glob("*.bad")], [])

    def test_a_summary_of_the_wrong_shape_is_corrupt(self):
        bad_shapes = [
            {"version": 1, "rolled": "2026-08", "days": {}},
            {"version": 1, "rolled": [1], "days": {}},
            {"version": 1, "rolled": [], "days": []},
            {"version": 1, "rolled": [], "days": {"2026-08-20": 5}},
            {"version": 1, "rolled": [], "days": {"2026-08-20": {"runs": 1, "outcomes": {},
                                                                   "stages": []}}},
        ]
        full = {k: 0 for k in store.USAGE_KEYS}
        ok = {"runs": 1, "outcomes": {}, "stages": {}, "models": {}}
        for field, value in (("runs", None), ("runs", "1"), ("runs", True),
                             ("outcomes", {"a": "1"}), ("outcomes", {"a": True}),
                             ("stages", {"a": "1"}), ("models", {"m": []}),
                             ("models", {"m": dict(full, inputTokens="5")}),
                             ("models", {"m": dict(full, inputTokens=True)})):
            day = dict(ok)
            if value is None:
                del day[field]
            else:
                day[field] = value
            bad_shapes.append({"version": 1, "rolled": [], "days": {"2026-08-20": day}})
        for shape in bad_shapes:
            with self.subTest(shape=shape):
                for p in self.dir.glob("*") if self.dir.exists() else []:
                    p.unlink()
                finished(self.path, utc(2026, 8, 20, 1))
                (self.dir / "summary.json").write_text(json.dumps(shape))
                done = events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
                self.assertEqual(done[0][0], "summary-reset")
                self.assertEqual(events.load_summary(self.path)["days"]["2026-08-20"]["runs"], 1)

    def test_an_undecodable_summary_is_set_aside_and_rebuilt(self):
        finished(self.path, utc(2026, 8, 20, 1))
        (self.dir / "summary.json").write_bytes(b"\xff\xfe")
        self.assertEqual(events.days(self.path, 365, now=utc(2026, 12, 14))
                         ["2026-08-20"]["runs"], 1)
        done = events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertEqual(done[0][0], "summary-reset")
        self.assertEqual(len(list(self.dir.glob("summary.json.*.bad"))), 1)
        self.assertEqual(events.load_summary(self.path)["days"]["2026-08-20"]["runs"], 1)

    def test_set_aside_summaries_never_overwrite_each_other(self):
        store.ensure_dir(self.path)
        for text in ("{one", "{two"):
            (self.dir / "summary.json").write_text(text)
            events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        bad = sorted(p.read_text() for p in self.dir.glob("summary.json.*.bad"))
        self.assertEqual(bad, ["{one", "{two"])

    def test_a_non_string_outcome_or_stage_counts_as_unknown(self):
        events.append(self.path, "run-finished", now=utc(2026, 8, 20, 1),
                      outcome=["x"], stage={"a": 1})
        events.append(self.path, "run-finished", now=utc(2026, 8, 20, 2), outcome=7)
        done = events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertEqual(done, [("compressed", "events-2026-08.jsonl")])
        day = events.load_summary(self.path)["days"]["2026-08-20"]
        self.assertEqual(day["outcomes"], {"unknown": 2})
        self.assertEqual(day["stages"], {"unknown": 2})

    def test_a_failed_archive_move_leaves_no_archive_and_the_next_pass_finishes(self):
        finished(self.path, utc(2026, 8, 20, 1))
        real = os.replace

        def failing(src, dst, *a, **k):
            if str(dst).endswith(".gz"):
                raise OSError("disk")
            return real(src, dst, *a, **k)

        with mock.patch.object(events.os, "replace", failing):
            done = events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertEqual(done, [("failed", "events-2026-08.jsonl")])
        self.assertEqual(list(self.dir.glob("events-*.jsonl.gz")), [])
        self.assertTrue((self.dir / "events-2026-08.jsonl").exists())
        events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertFalse((self.dir / "events-2026-08.jsonl").exists())
        self.assertEqual(events.load_summary(self.path)["days"]["2026-08-20"]["runs"], 1)
        with gzip.open(self.dir / "events-2026-08.jsonl.gz", "rt") as f:
            self.assertEqual(len(f.read().splitlines()), 1)

    def test_rolled_month_with_no_archive_and_a_live_file_is_compressed_once(self):
        finished(self.path, utc(2026, 8, 20, 1))
        live = self.dir / "events-2026-08.jsonl"
        leftover = live.read_bytes()
        events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        (self.dir / "events-2026-08.jsonl.gz").unlink()    # crash before the archive
        live.write_bytes(leftover)
        events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertFalse(live.exists())
        self.assertEqual(events.load_summary(self.path)["days"]["2026-08-20"]["runs"], 1)
        with gzip.open(self.dir / "events-2026-08.jsonl.gz", "rt") as f:
            self.assertEqual(len(f.read().splitlines()), 1)

    def test_summary_lost_with_both_live_file_and_archive_present(self):
        finished(self.path, utc(2026, 8, 20, 1))
        live = self.dir / "events-2026-08.jsonl"
        leftover = live.read_bytes()
        events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        live.write_bytes(leftover)
        (self.dir / "summary.json").unlink()
        events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertFalse(live.exists())
        self.assertEqual(events.load_summary(self.path)["days"]["2026-08-20"]["runs"], 1)
        with gzip.open(self.dir / "events-2026-08.jsonl.gz", "rt") as f:
            self.assertEqual(len(f.read().splitlines()), 1)

    def test_compressed_months_are_deleted_after_the_limit(self):
        finished(self.path, utc(2025, 12, 1, 1))      # 12 months old: deleted
        finished(self.path, utc(2026, 1, 1, 1))       # 11 months old: kept
        events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        done = events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertEqual(done, [("deleted", "events-2025-12.jsonl.gz")])
        self.assertFalse((self.dir / "events-2025-12.jsonl.gz").exists())
        self.assertTrue((self.dir / "events-2026-01.jsonl.gz").exists())
        self.assertEqual(events.load_summary(self.path)["days"]["2025-12-01"]["runs"], 1)

    def test_other_files_are_never_touched(self):
        store.ensure_dir(self.path)
        (self.dir / "events-notes.jsonl").write_text("mine\n")
        (self.dir / "config.json").write_text("{}\n")
        self.assertEqual(events.upkeep(self.path, 3, 12, now=utc(2030, 1, 1)), [])
        self.assertTrue((self.dir / "events-notes.jsonl").exists())

    def test_no_factory_directory(self):
        other = Path(self._dir.name) / "elsewhere" / "product-backlog.json"
        self.assertEqual(events.upkeep(other, 3, 12), [])


class SpanTest(_Project):
    def test_a_file_whose_name_is_not_a_monthly_log_is_skipped(self):
        finished(self.path, utc(2026, 12, 2))
        real = events._live_files(self.path)
        odd = self.dir / "notes.txt"
        odd.write_text("{}\n")
        with mock.patch.object(events, "_live_files", return_value=[odd] + real):
            got = events.span(self.path, utc(2026, 12, 1), utc(2026, 12, 3))
        self.assertEqual([e["ts"] for e in got], ["2026-12-02T00:00:00Z"])

    def test_one_month(self):
        for day in (1, 5, 9):
            finished(self.path, utc(2026, 12, day, 6))
        got = events.span(self.path, utc(2026, 12, 5, 6), utc(2026, 12, 9, 6))
        self.assertEqual([e["ts"] for e in got], ["2026-12-05T06:00:00Z"])   # end is exclusive

    def test_two_months_in_order(self):
        finished(self.path, utc(2026, 11, 29, 6))
        finished(self.path, utc(2026, 12, 2, 6))
        finished(self.path, utc(2026, 12, 20, 6))
        finished(self.path, utc(2026, 10, 2, 6))
        got = events.span(self.path, utc(2026, 11, 28), utc(2026, 12, 3))
        self.assertEqual([e["ts"] for e in got],
                         ["2026-11-29T06:00:00Z", "2026-12-02T06:00:00Z"])

    def test_a_torn_line_is_skipped(self):
        finished(self.path, utc(2026, 12, 2, 6))
        with open(events.log_path(self.path, utc(2026, 12, 2)), "a", encoding="utf-8") as f:
            f.write('{"ts": "2026-12-02T07:00:0')
        finished(self.path, utc(2026, 12, 2, 8))
        got = events.span(self.path, utc(2026, 12, 1), utc(2026, 12, 3))
        self.assertEqual(len(got), 2)

    def test_the_compressed_months_too_when_asked_for(self):
        for month in (9, 10, 11, 12):
            finished(self.path, utc(2026, month, 5))
        events.upkeep(self.path, 2, 12, now=utc(2026, 12, 6))
        start, end = utc(2026, 9, 20), utc(2026, 12, 31)
        self.assertEqual([e["ts"][:7] for e in events.span(self.path, start, end)],
                         ["2026-11", "2026-12"])
        # October is there twice: what an interrupted upkeep left, and one late event.
        finished(self.path, utc(2026, 10, 5))
        finished(self.path, utc(2026, 10, 7))
        got = events.span(self.path, start, end, packed=True)
        self.assertEqual(sorted(e["ts"][:10] for e in got),
                         ["2026-10-05", "2026-10-07", "2026-11-05", "2026-12-05"])

    def test_a_compressed_month_that_cannot_be_read_costs_only_itself(self):
        finished(self.path, utc(2026, 12, 5))
        (self.dir / "events-2026-11.jsonl.gz").write_bytes(b"no gzip")
        got = events.span(self.path, utc(2026, 11, 1), utc(2026, 12, 31), packed=True)
        self.assertEqual(len(got), 1)

    def test_no_log_gives_nothing(self):
        self.assertEqual(events.span(self.path, utc(2026, 12, 1), utc(2026, 12, 3)), [])


if __name__ == "__main__":
    unittest.main()
