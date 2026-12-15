"""factory_store: the files the factory keeps beside the backlog."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402
import factory_store as store  # noqa: E402


class _Project(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.dir = Path(self._dir.name).resolve() / "docs" / "backlog"
        self.path = self.dir / "product-backlog.json"
        core.init(self.path)

    def tearDown(self):
        self._dir.cleanup()


class PathsTest(_Project):
    def test_everything_lives_in_the_factory_directory(self):
        f = self.dir / "factory"
        self.assertEqual(store.factory_dir(self.path), f)
        self.assertEqual(store.config_path(self.path), f / "config.json")
        self.assertEqual(store.state_path(self.path), f / "state.json")
        self.assertEqual(store.stop_path(self.path), f / "stop")
        self.assertEqual(store.lock_path(self.path), f / "tick.lock")
        self.assertEqual(store.runs_dir(self.path), f / "runs")
        self.assertEqual(store.launchd_log_path(self.path), f / "launchd.log")
        self.assertEqual(store.owned_paths(self.path), [f / "config.json", f / ".gitignore"])

    def test_ensure_dir_writes_the_gitignore_once(self):
        f = store.ensure_dir(self.path)
        text = (f / ".gitignore").read_text()
        for name in ("state.json", "summary.json", "events-*.jsonl", "events-*.jsonl.gz",
                     "tick.lock", "stop", "runs/", "launchd.log", "local.json"):
            self.assertIn(name + "\n", text)
        self.assertNotIn("config.json", text)
        (f / ".gitignore").write_text("mine\n")
        store.ensure_dir(self.path)
        self.assertEqual((f / ".gitignore").read_text(), store.GITIGNORE)


class TimeTest(unittest.TestCase):
    def test_iso_round_trip(self):
        when = datetime(2026, 12, 14, 15, 4, 5, tzinfo=timezone.utc)
        self.assertEqual(store.iso(when), "2026-12-14T15:04:05Z")
        self.assertEqual(store.parse_iso("2026-12-14T15:04:05Z"), when)
        with self.assertRaises(ValueError):
            store.parse_iso("yesterday")


class ConfigTest(_Project):
    def test_defaults_when_there_is_no_file(self):
        cfg = store.load_config(self.path)
        self.assertEqual(cfg, store.DEFAULT_CONFIG)
        self.assertIsNot(cfg, store.DEFAULT_CONFIG)
        self.assertIs(cfg["enabled"], False)
        self.assertEqual(store.validate_config(cfg), [])
        self.assertFalse(store.config_path(self.path).exists())

    def test_save_then_load(self):
        cfg = store.load_config(self.path)
        cfg["enabled"] = True
        cfg["blackout"] = [{"days": ["mon"], "start": "09:30", "end": "16:00",
                            "tz": "America/New_York"}]
        store.save_config(self.path, cfg)
        self.assertEqual(store.load_config(self.path), cfg)
        self.assertTrue(store.gitignore_path(self.path).exists())

    def test_a_missing_key_is_filled_from_the_defaults(self):
        store.ensure_dir(self.path)
        cfg = dict(store.DEFAULT_CONFIG)
        del cfg["probe"]
        store.config_path(self.path).write_text(json.dumps(cfg))
        self.assertEqual(store.load_config(self.path)["probe"], store.DEFAULT_CONFIG["probe"])

    def test_invalid_configs_are_refused(self):
        good = store.load_config(self.path)
        for change in (
            {"enabled": "yes"},
            {"version": 2},
            {"tickMinutes": 0},
            {"tickMinutes": 2.5},
            {"maxAttempts": 0},
            {"blackout": [{"days": ["mon"]}]},
            {"log": {"compressAfterMonths": 3}},
            {"log": {"compressAfterMonths": 3, "deleteAfterMonths": 3}},
            {"log": {"compressAfterMonths": 0, "deleteAfterMonths": 12}},
            {"probe": dict(good["probe"], model="")},
            {"probe": dict(good["probe"], timeoutSeconds=5)},
            {"probe": dict(good["probe"], maxBudgetUsd=0)},
            {"probe": dict(good["probe"], extra=1)},
            {"surprise": 1},
        ):
            cfg = dict(good, **change)
            self.assertTrue(store.validate_config(cfg), repr(change))
            with self.assertRaises(core.BacklogError):
                store.save_config(self.path, cfg)
        self.assertTrue(store.validate_config("x"))
        self.assertFalse(store.config_path(self.path).exists())

    def test_a_corrupt_file_is_an_error_not_a_reset(self):
        store.ensure_dir(self.path)
        store.config_path(self.path).write_text("{not json")
        with self.assertRaises(core.BacklogError):
            store.load_config(self.path)


class StateTest(_Project):
    def test_fresh_state(self):
        state = store.load_state(self.path)
        self.assertEqual(state, store.EMPTY_STATE)
        self.assertIsNot(state, store.EMPTY_STATE)

    def test_save_then_load(self):
        state = store.load_state(self.path)
        state["lastTick"] = "2026-12-14T15:00:00Z"
        store.save_state(self.path, state)
        self.assertEqual(store.load_state(self.path)["lastTick"], "2026-12-14T15:00:00Z")

    def test_a_corrupt_state_file_starts_fresh(self):
        store.ensure_dir(self.path)
        store.state_path(self.path).write_text("{not json")
        self.assertEqual(store.load_state(self.path), store.EMPTY_STATE)


class StopTest(_Project):
    def test_set_and_clear(self):
        self.assertIsNone(store.stopped(self.path))
        when = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
        self.assertEqual(store.set_stop(self.path, "editor", when),
                         {"at": "2026-12-14T15:00:00Z", "by": "editor"})
        self.assertEqual(store.stopped(self.path), {"at": "2026-12-14T15:00:00Z", "by": "editor"})
        self.assertTrue(store.clear_stop(self.path))
        self.assertFalse(store.clear_stop(self.path))
        self.assertIsNone(store.stopped(self.path))

    def test_a_hand_made_stop_file_counts(self):
        store.ensure_dir(self.path)
        store.stop_path(self.path).write_text("")
        self.assertEqual(store.stopped(self.path), {"at": None, "by": "file"})


class TickLockTest(_Project):
    def test_only_one_holder(self):
        with store.tick_lock(self.path) as first:
            self.assertTrue(first)
            with store.tick_lock(self.path) as second:
                self.assertFalse(second)
        with store.tick_lock(self.path) as again:
            self.assertTrue(again)


if __name__ == "__main__":
    unittest.main()
