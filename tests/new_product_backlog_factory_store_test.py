"""factory_store: the files the factory keeps beside the backlog."""
import copy
import errno
import json
import math
import os
import sys
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

# A test process never reads the real machine folder's stop file: see
# factory_store.machine_stopped.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
import factory_runner  # noqa: E402
import factory_store as store  # noqa: E402

# A JSON text nested too deeply to decode: json.loads raises RecursionError.
DEEP = b"[" * 1_000_000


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
        self.assertEqual(store.owned_paths(self.path),
                         [f / "config.json", f / ".gitignore", f / "precedents.json"])
        self.assertEqual(store.precedents_path(self.path), f / "precedents.json")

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


class StagesConfigTest(_Project):
    STAGES = {
        "prioritize": {"mode": "off", "model": "opus", "maxTurns": 60,
                       "maxBudgetUsd": 3.0, "timeoutSeconds": 1800},
        "select": {"mode": "off", "perDay": 3, "limit": 5, "exclude": []},
        "groom": {"mode": "off", "model": "opus", "maxTurns": 60, "maxBudgetUsd": 2.0,
                  "timeoutSeconds": 1200, "regroomAfterDays": 3},
        "triage": {"mode": "off", "model": "opus", "maxTurns": 40, "maxBudgetUsd": 1.0,
                   "timeoutSeconds": 900},
        "questions": {"mode": "off", "model": "opus", "maxTurns": 60, "maxBudgetUsd": 2.0,
                      "timeoutSeconds": 1200},
        "screen": {"model": "opus", "maxTurns": 40, "maxBudgetUsd": 1.0,
                   "timeoutSeconds": 900},
    }

    def write(self, cfg):
        store.ensure_dir(self.path)
        store.config_path(self.path).write_text(json.dumps(cfg))

    def stages(self, **change):
        stages = copy.deepcopy(store.DEFAULT_CONFIG["stages"])
        for name, values in change.items():
            stages[name].update(values)
        return dict(store.DEFAULT_CONFIG, stages=stages)

    def test_the_defaults_are_exact_and_valid(self):
        self.assertEqual(store.DEFAULT_CONFIG["stages"], self.STAGES)
        self.assertEqual(store.DEFAULT_CONFIG["oneWayDoors"], [])
        self.assertEqual(store.MODES, ("off", "report", "on"))
        self.assertEqual(store.MODEL_ALIASES, ("fable", "opus", "sonnet", "haiku"))
        self.assertEqual(store.validate_config(store.DEFAULT_CONFIG), [])

    def test_a_config_written_by_0_14_0_loads_and_saves(self):
        old = {k: v for k, v in copy.deepcopy(store.DEFAULT_CONFIG).items()
               if k not in ("stages", "oneWayDoors")}
        old["tickMinutes"] = 15
        self.write(old)
        cfg = store.load_config(self.path)
        self.assertEqual(cfg["stages"], self.STAGES)
        self.assertEqual(cfg["oneWayDoors"], [])
        self.assertEqual(cfg["tickMinutes"], 15)
        store.save_config(self.path, cfg)
        self.assertEqual(store.load_config(self.path), cfg)

    def test_a_missing_key_inside_a_stage_is_filled(self):
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        del cfg["stages"]["groom"]["regroomAfterDays"]
        cfg["stages"]["groom"]["mode"] = "report"
        del cfg["stages"]["triage"]
        self.write(cfg)
        loaded = store.load_config(self.path)
        self.assertEqual(loaded["stages"]["groom"]["regroomAfterDays"], 3)
        self.assertEqual(loaded["stages"]["groom"]["mode"], "report")
        self.assertEqual(loaded["stages"]["triage"], self.STAGES["triage"])

    def test_a_stage_with_an_unknown_key_is_refused(self):
        cfg = self.stages(groom={"surprise": 1})
        self.assertTrue(any("config.stages.groom" in p for p in store.validate_config(cfg)))
        self.write(cfg)
        with self.assertRaises(core.BacklogError):
            store.load_config(self.path)

    def test_stage_names_are_exactly_the_defaults(self):
        for stages in ({}, dict(self.STAGES, extra=dict(self.STAGES["groom"])),
                       {k: v for k, v in self.STAGES.items() if k != "select"}, [], "x"):
            self.assertTrue(store.validate_config(dict(store.DEFAULT_CONFIG, stages=stages)),
                            repr(stages))

    def test_bad_values_are_refused_naming_the_key(self):
        bad = [
            ("prioritize", "mode", "maybe"), ("groom", "mode", True),
            ("groom", "model", "claude-opus-4-1"), ("triage", "model", "opus-4"),
            ("groom", "model", ""), ("groom", "model", None),
            ("groom", "maxTurns", 0), ("groom", "maxTurns", 501), ("groom", "maxTurns", True),
            ("groom", "maxTurns", 1.5),
            ("groom", "maxBudgetUsd", 0), ("groom", "maxBudgetUsd", 100.5),
            ("groom", "maxBudgetUsd", float("nan")), ("groom", "maxBudgetUsd", float("inf")),
            ("groom", "maxBudgetUsd", True), ("groom", "maxBudgetUsd", "2"),
            ("triage", "timeoutSeconds", 29), ("triage", "timeoutSeconds", 14401),
            ("select", "perDay", -1), ("select", "perDay", 51),
            ("select", "limit", 0), ("select", "limit", 201),
            ("select", "exclude", "BL-001"), ("select", "exclude", ["x"]),
            ("select", "exclude", ["BL-001", "BL-001"]), ("select", "exclude", [1]),
            ("select", "exclude", ["BL-001\n"]),
            ("groom", "regroomAfterDays", -1), ("groom", "regroomAfterDays", 366),
            ("questions", "mode", "maybe"), ("questions", "model", "opus-4"),
            ("questions", "maxTurns", 0), ("screen", "model", "claude-opus-4-1"),
            ("screen", "maxBudgetUsd", 0), ("screen", "timeoutSeconds", 29),
            ("screen", "maxTurns", 501),
        ]
        for stage, key, value in bad:
            with self.subTest(stage=stage, key=key, value=value):
                problems = store.validate_config(self.stages(**{stage: {key: value}}))
                self.assertTrue(any(f"config.stages.{stage}.{key}" in p for p in problems),
                                problems)
                with self.assertRaises(core.BacklogError):
                    store.save_config(self.path, self.stages(**{stage: {key: value}}))

    def test_limits_are_inclusive(self):
        ok = self.stages(
            groom={"maxTurns": 500, "maxBudgetUsd": 100, "timeoutSeconds": 14400,
                   "regroomAfterDays": 365, "model": "fable"},
            triage={"maxTurns": 1, "maxBudgetUsd": 0.01, "timeoutSeconds": 30,
                    "model": "haiku"},
            prioritize={"model": "sonnet", "mode": "on"},
            select={"perDay": 0, "limit": 200, "mode": "report",
                    "exclude": ["BL-001", "BL-1000"]})
        ok["stages"]["groom"]["regroomAfterDays"] = 0
        self.assertEqual(store.validate_config(ok), [])

    def test_one_way_doors(self):
        door = {"name": "schema", "words": ["migration"], "paths": ["db/"]}
        good = dict(store.DEFAULT_CONFIG, oneWayDoors=[door, dict(door, name="auth")])
        self.assertEqual(store.validate_config(good), [])
        bad = [
            "x", {}, [door] * 2, [dict(door, extra=1)], [{"name": "a", "words": []}],
            [dict(door, name="")], [dict(door, name=5)], [dict(door, words="x")],
            [dict(door, words=[1])], [dict(door, paths=["x" * 201])],
            [dict(door, words=["w"] * 101)],
            [dict(door, name=f"d{i}") for i in range(51)],
        ]
        for doors in bad:
            with self.subTest(doors=str(doors)[:60]):
                problems = store.validate_config(dict(store.DEFAULT_CONFIG, oneWayDoors=doors))
                self.assertTrue(any("config.oneWayDoors" in p for p in problems), problems)
        edge = [dict(door, name=f"d{i}", words=["w" * 200] * 100, paths=["p"] * 100)
                for i in range(50)]
        self.assertEqual(store.validate_config(dict(store.DEFAULT_CONFIG, oneWayDoors=edge)), [])


class DecisionsConfigTest(_Project):
    NOTIFY = {"telegram": "off", "detail": "full", "quiet": [],
              "digest": {"at": "08:00", "tz": "America/New_York"}}
    QUIET = {"days": ["mon", "sun"], "start": "22:00", "end": "07:00", "tz": "Europe/London"}

    write = StagesConfigTest.write

    def with_(self, **change):
        return dict(copy.deepcopy(store.DEFAULT_CONFIG), **change)

    def test_the_defaults(self):
        self.assertEqual(store.DEFAULT_CONFIG["decisions"], {"deadlineHours": 48})
        self.assertEqual(store.DEFAULT_CONFIG["notify"], self.NOTIFY)
        self.assertEqual(store.validate_config(store.DEFAULT_CONFIG), [])

    def test_a_config_written_by_0_15_0_loads_with_the_defaults(self):
        old = copy.deepcopy(store.DEFAULT_CONFIG)
        for key in ("decisions", "notify"):
            del old[key]
        for name in ("questions", "screen"):
            del old["stages"][name]
        old["stages"]["groom"]["mode"] = "on"
        self.write(old)
        cfg = store.load_config(self.path)
        self.assertEqual(cfg["decisions"], {"deadlineHours": 48})
        self.assertEqual(cfg["notify"], self.NOTIFY)
        self.assertEqual(cfg["stages"]["questions"], StagesConfigTest.STAGES["questions"])
        self.assertEqual(cfg["stages"]["screen"], StagesConfigTest.STAGES["screen"])
        self.assertEqual(cfg["stages"]["groom"]["mode"], "on")
        store.save_config(self.path, cfg)
        self.assertEqual(store.load_config(self.path), cfg)

    def test_a_partial_notify_and_decisions_are_filled(self):
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        cfg["notify"] = {"telegram": "on", "digest": {"tz": "Asia/Kolkata"}}
        cfg["decisions"] = {}
        self.write(cfg)
        loaded = store.load_config(self.path)
        self.assertEqual(loaded["notify"], {"telegram": "on", "detail": "full", "quiet": [],
                                            "digest": {"at": "08:00", "tz": "Asia/Kolkata"}})
        self.assertEqual(loaded["decisions"], {"deadlineHours": 48})

    def test_good_values_are_accepted(self):
        ok = self.with_(decisions={"deadlineHours": 720},
                        notify={"telegram": "on", "detail": "minimal", "quiet": [self.QUIET],
                                "digest": {"at": "23:59", "tz": "UTC"}})
        self.assertEqual(store.validate_config(ok), [])
        self.assertEqual(store.validate_config(self.with_(decisions={"deadlineHours": 1})), [])

    def test_bad_values_are_refused_naming_the_key(self):
        n = self.NOTIFY
        bad = [
            ("config.decisions", {"decisions": "x"}),
            ("config.decisions", {"decisions": {"deadlineHours": 48, "extra": 1}}),
            ("config.decisions.deadlineHours", {"decisions": {"deadlineHours": 0}}),
            ("config.decisions.deadlineHours", {"decisions": {"deadlineHours": 721}}),
            ("config.decisions.deadlineHours", {"decisions": {"deadlineHours": 1.5}}),
            ("config.decisions.deadlineHours", {"decisions": {"deadlineHours": True}}),
            ("config.notify", {"notify": "x"}),
            ("config.notify", {"notify": dict(n, extra=1)}),
            ("config.notify", {"notify": {k: v for k, v in n.items() if k != "quiet"}}),
            ("config.notify.telegram", {"notify": dict(n, telegram="yes")}),
            ("config.notify.telegram", {"notify": dict(n, telegram=True)}),
            ("config.notify.detail", {"notify": dict(n, detail="loud")}),
            ("config.notify.quiet", {"notify": dict(n, quiet="x")}),
            ("config.notify.quiet[0]", {"notify": dict(n, quiet=[{"days": ["mon"]}])}),
            ("config.notify.quiet[0].tz",
             {"notify": dict(n, quiet=[dict(self.QUIET, tz="Mars/Base")])}),
            ("config.notify.digest", {"notify": dict(n, digest="08:00")}),
            ("config.notify.digest", {"notify": dict(n, digest={"at": "08:00"})}),
            ("config.notify.digest", {"notify": dict(n, digest=dict(n["digest"], x=1))}),
            ("config.notify.digest.at", {"notify": dict(n, digest=dict(n["digest"], at="8:00"))}),
            ("config.notify.digest.at",
             {"notify": dict(n, digest=dict(n["digest"], at="24:00"))}),
            ("config.notify.digest.at", {"notify": dict(n, digest=dict(n["digest"], at=800))}),
            ("config.notify.digest.tz",
             {"notify": dict(n, digest=dict(n["digest"], tz="Nowhere/City"))}),
            ("config.notify.digest.tz", {"notify": dict(n, digest=dict(n["digest"], tz=5))}),
        ]
        for name, change in bad:
            with self.subTest(change=change):
                problems = store.validate_config(self.with_(**change))
                self.assertTrue(problems, change)
                self.assertTrue(all(p.startswith(name) for p in problems), problems)
                with self.assertRaises(core.BacklogError):
                    store.save_config(self.path, self.with_(**change))
        self.assertFalse(store.config_path(self.path).exists())

    def test_blackout_messages_are_unchanged(self):
        problems = store.validate_config(self.with_(blackout=[{"days": ["mon"]}]))
        self.assertEqual(problems, ["config.blackout[0]: must have exactly days, start, end and tz"])
        self.assertEqual(store.validate_config(self.with_(blackout="x")),
                         ["config.blackout: must be a list"])


class StageModeTest(unittest.TestCase):
    def test_a_stage_has_its_own_mode_and_screen_follows_questions(self):
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        cfg["stages"]["groom"]["mode"] = "report"
        self.assertEqual(store.stage_mode(cfg, "groom"), "report")
        self.assertEqual(store.stage_mode(cfg, "triage"), "off")
        self.assertEqual(store.stage_mode(cfg, "screen"), "off")
        for mode in ("report", "on"):
            cfg["stages"]["questions"]["mode"] = mode
            self.assertEqual(store.stage_mode(cfg, "questions"), mode)
            self.assertEqual(store.stage_mode(cfg, "screen"), mode)

    def test_a_name_with_no_entry_is_on(self):
        self.assertEqual(store.stage_mode(store.DEFAULT_CONFIG, "build"), "on")
        self.assertEqual(store.stage_mode({}, "groom"), "on")
        self.assertEqual(store.stage_mode({}, "screen"), "on")


class ProjectKeyTest(_Project):
    def test_eight_hex_characters_of_the_resolved_path(self):
        import hashlib
        key = store.project_key(self.path)
        self.assertRegex(key, r"^[0-9a-f]{8}$")
        self.assertEqual(key, hashlib.sha1(str(self.path.resolve()).encode()).hexdigest()[:8])
        self.assertEqual(store.project_key(str(self.path)), key)
        self.assertEqual(store.project_key(self.dir / ".." / "backlog" / self.path.name), key)
        self.assertNotEqual(store.project_key(self.dir / "other.json"), key)


class GroomedFileTest(_Project):
    def test_path_and_round_trip(self):
        self.assertEqual(store.groomed_path(self.path), store.factory_dir(self.path) / "groomed.json")
        self.assertEqual(store.load_groomed(self.path), {})
        store.save_groomed(self.path, {"BL-001": {"item": "h"}})
        self.assertEqual(store.load_groomed(self.path), {"BL-001": {"item": "h"}})
        self.assertFalse(list(store.factory_dir(self.path).glob("*.tmp")))

    def test_it_is_git_ignored_and_not_owned(self):
        self.assertIn("groomed.json\n", store.GITIGNORE)
        self.assertNotIn(store.groomed_path(self.path), store.owned_paths(self.path))

    def test_unreadable_files_are_empty(self):
        store.ensure_dir(self.path)
        target = store.groomed_path(self.path)
        for raw in (b"", b"{torn", b"[1]", b'"x"', b"\xff\xfe", b"null"):
            target.write_bytes(raw)
            self.assertEqual(store.load_groomed(self.path), {}, raw)
        target.unlink()
        target.mkdir()
        self.assertEqual(store.load_groomed(self.path), {})

    def test_strict_tells_missing_from_unreadable(self):
        self.assertEqual(store.load_groomed(self.path, strict=True), {})
        store.ensure_dir(self.path)
        target = store.groomed_path(self.path)
        for raw in (b"", b"{torn", b"[1]", b'"x"', b"\xff\xfe", b"null"):
            target.write_bytes(raw)
            with self.assertRaises(core.BacklogError, msg=raw):
                store.load_groomed(self.path, strict=True)
        target.unlink()
        target.mkdir()
        with self.assertRaises(core.BacklogError):
            store.load_groomed(self.path, strict=True)
        target.rmdir()
        store.save_groomed(self.path, {"BL-001": {"item": "h"}})
        self.assertEqual(store.load_groomed(self.path, strict=True), {"BL-001": {"item": "h"}})


class GovernorConfigTest(_Project):
    def test_default_validates_and_older_file_loads(self):
        self.assertEqual(store.validate_config(store.DEFAULT_CONFIG), [])
        store.ensure_dir(self.path)
        cfg = dict(store.DEFAULT_CONFIG)
        del cfg["governor"]
        store.config_path(self.path).write_text(json.dumps(cfg))
        self.assertEqual(store.load_config(self.path)["governor"],
                         store.DEFAULT_CONFIG["governor"])

    def test_wrong_shapes_are_refused(self):
        import copy
        good = copy.deepcopy(store.DEFAULT_CONFIG["governor"])

        def with_(*path, value):
            gov = copy.deepcopy(good)
            node = gov
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = value
            return gov

        bad = [
            "x", dict(good, extra=1), {k: v for k, v in good.items() if k != "share"},
            with_("reserve", value={"weekly": 80}),
            with_("reserve", "weekly", value=0),
            with_("reserve", "weekly", value=101),
            with_("reserve", "fiveHour", value=90.5),
            with_("reserve", "fiveHour", value=True),
            with_("share", value={"mode": "report", "default": 20}),
            with_("share", "mode", value="loud"),
            with_("share", "default", value=101),
            with_("share", "default", value=-1),
            with_("share", "models", value=[]),
            with_("share", "models", value={"haiku": 101}),
            with_("ratePerPoint", value=[]),
            with_("ratePerPoint", value={"seven_day": 0}),
            with_("ratePerPoint", value={"seven_day": float("inf")}),
            with_("ratePerPoint", value={"seven_day": "1"}),
            with_("meterMaxAgeMinutes", value=0),
            with_("meterMaxAgeMinutes", value=1441),
        ]
        for gov in bad:
            problems = store.validate_config(dict(store.DEFAULT_CONFIG, governor=gov))
            self.assertTrue(problems, repr(gov))
            self.assertTrue(all(p.startswith("config.governor") for p in problems), problems)
        ok = with_("share", "models", value={"haiku": 0, "opus": 100})
        ok["ratePerPoint"] = {"seven_day": 1.5}
        self.assertEqual(store.validate_config(dict(store.DEFAULT_CONFIG, governor=ok)), [])

    def test_state_holds_reset_when_bad(self):
        self.assertIsNone(store.EMPTY_STATE["hold"])
        self.assertIsNone(store.EMPTY_STATE["shareReported"])
        store.ensure_dir(self.path)
        store.state_path(self.path).write_text(json.dumps({"hold": "x", "shareReported": 5}))
        state = store.load_state(self.path)
        self.assertIsNone(state["hold"])
        self.assertIsNone(state["shareReported"])
        hold = {"kind": "login"}
        store.state_path(self.path).write_text(
            json.dumps({"hold": hold, "shareReported": "2026-12-17"}))
        state = store.load_state(self.path)
        self.assertEqual(state["hold"], hold)
        self.assertEqual(state["shareReported"], "2026-12-17")

    def test_a_hold_without_a_kind_is_reset_and_an_unknown_kind_kept(self):
        store.ensure_dir(self.path)
        for hold in ({}, {"detail": "x"}, {"kind": None}, {"kind": 5}, {"kind": ["login"]}):
            store.state_path(self.path).write_text(json.dumps({"hold": hold}))
            self.assertIsNone(store.load_state(self.path)["hold"], hold)
        hold = {"kind": "nonsense", "detail": "by hand"}
        store.state_path(self.path).write_text(json.dumps({"hold": hold}))
        self.assertEqual(store.load_state(self.path)["hold"], hold)

    def test_a_strict_load_fails_on_a_file_it_cannot_read(self):
        store.ensure_dir(self.path)
        store.state_path(self.path).mkdir()
        self.assertEqual(store.load_state(self.path), store.EMPTY_STATE)    # readers: lenient
        with self.assertRaises(core.BacklogError) as ctx:
            store.load_state(self.path, strict=True)
        self.assertIn("could not read the factory state", str(ctx.exception))

    def test_a_strict_load_sets_a_damaged_file_aside(self):
        store.ensure_dir(self.path)
        for n, text in enumerate(("{torn", "[1, 2]", "\udcff")):
            with self.subTest(text=text):
                store.state_path(self.path).write_bytes(
                    text.encode("utf-8", "surrogateescape"))
                state = store.load_state(self.path, strict=True)
                name = state.pop(store.RESET_NOTE)
                self.assertEqual(state, store.EMPTY_STATE)
                self.assertFalse(store.state_path(self.path).exists())
                self.assertTrue((store.factory_dir(self.path) / name).is_file())
                self.assertRegex(name, r"^state\.json\.\d{8}T\d{6}Z(-\d+)?\.bad$")
        self.assertEqual(len(list(store.factory_dir(self.path).glob("*.bad"))), 3)
        self.assertEqual(store.load_state(self.path, strict=True), store.EMPTY_STATE)  # missing

    def test_a_lenient_load_of_bytes_that_are_not_utf8_is_a_fresh_state(self):
        store.ensure_dir(self.path)
        store.state_path(self.path).write_bytes(b"\xff\xfe")
        self.assertEqual(store.load_state(self.path), store.EMPTY_STATE)

    def test_daily_and_prioritize_hash_are_sanitised(self):
        self.assertIsNone(store.EMPTY_STATE["daily"])
        self.assertIsNone(store.EMPTY_STATE["prioritizeHash"])
        store.ensure_dir(self.path)
        for bad in ("x", [], {}, {"day": 5}, {"day": None}, 5):
            store.state_path(self.path).write_text(json.dumps({"daily": bad}))
            self.assertIsNone(store.load_state(self.path)["daily"], bad)
        daily = {"day": "2026-12-17", "prioritize": {"outcome": "ok"}, "selected": 2}
        store.state_path(self.path).write_text(
            json.dumps({"daily": daily, "prioritizeHash": "abc"}))
        state = store.load_state(self.path)
        self.assertEqual(state["daily"], daily)
        self.assertEqual(state["prioritizeHash"], "abc")
        for bad in (5, ["a"], {"a": 1}):
            store.state_path(self.path).write_text(json.dumps({"prioritizeHash": bad}))
            self.assertIsNone(store.load_state(self.path)["prioritizeHash"], bad)

    def test_a_pending_meter_reading_must_have_its_shape(self):
        self.assertIsNone(store.EMPTY_STATE["pendingMeter"])
        store.ensure_dir(self.path)
        good = {"reading": {"windows": {}, "overage": {"status": None, "using": False},
                            "errorCode": None}, "model": "haiku", "at": "2026-12-14T15:00:00Z"}
        for bad in ("x", {}, dict(good, model=5), dict(good, at=None),
                    dict(good, reading={"windows": []}), dict(good, reading="x")):
            store.state_path(self.path).write_text(json.dumps({"pendingMeter": bad}))
            self.assertIsNone(store.load_state(self.path)["pendingMeter"], bad)
        store.state_path(self.path).write_text(json.dumps({"pendingMeter": good}))
        self.assertEqual(store.load_state(self.path)["pendingMeter"], good)

    def test_held_items_keep_only_well_formed_entries(self):
        self.assertEqual(store.EMPTY_STATE["heldItems"], {})
        store.ensure_dir(self.path)
        for bad in ("x", [], 5, None):
            store.state_path(self.path).write_text(json.dumps({"heldItems": bad}))
            self.assertEqual(store.load_state(self.path)["heldItems"], {}, bad)
        good = {"BL-001": {"kind": "login", "count": 2}}
        mixed = dict(good, **{"BL-002": {"kind": 5, "count": 1}, "BL-003": "x",
                              "BL-004": {"kind": "login", "count": True},
                              "BL-005": {"kind": "login", "count": 0}})
        store.state_path(self.path).write_text(json.dumps({"heldItems": mixed}))
        self.assertEqual(store.load_state(self.path)["heldItems"], good)

    def test_a_suspect_needs_a_string_item_and_stage(self):
        self.assertIsNone(store.EMPTY_STATE["suspect"])
        store.ensure_dir(self.path)
        for bad in ("x", {}, {"item": "BL-001"}, {"item": 5, "stage": "groom"},
                    {"item": "BL-001", "stage": None}):
            store.state_path(self.path).write_text(json.dumps({"suspect": bad}))
            self.assertIsNone(store.load_state(self.path)["suspect"], bad)
        suspect = {"item": "BL-001", "stage": "groom", "error": "e", "run": "r",
                   "at": "2026-12-14T15:00:00Z"}
        store.state_path(self.path).write_text(json.dumps({"suspect": suspect}))
        self.assertEqual(store.load_state(self.path)["suspect"], suspect)


class NotifiedStateTest(_Project):
    def put(self, **stored):
        store.ensure_dir(self.path)
        store.state_path(self.path).write_text(json.dumps(stored))
        return store.load_state(self.path)

    def test_the_empty_state(self):
        self.assertIsNone(store.EMPTY_STATE["notified"])
        self.assertEqual(store.EMPTY_STATE["dueNoted"], [])

    def test_a_good_notified_and_due_noted_are_kept(self):
        notified = {"decisions": {"BL-001/Q1": {"message": 7}}, "alerts": {"hold": "x"},
                    "digest": "2026-12-19"}
        state = self.put(notified=notified, dueNoted=["BL-001/Q1", "BL-002/Q3"])
        self.assertEqual(state["notified"], notified)
        self.assertEqual(state["dueNoted"], ["BL-001/Q1", "BL-002/Q3"])
        self.assertEqual(self.put(notified={"decisions": {}, "alerts": {}})["notified"],
                         {"decisions": {}, "alerts": {}})

    def test_a_malformed_notified_is_dropped(self):
        for bad in ("x", [], 5, {}, {"decisions": {}}, {"alerts": {}},
                    {"decisions": [], "alerts": {}}, {"decisions": {}, "alerts": "x"}):
            with self.subTest(bad=bad):
                self.assertIsNone(self.put(notified=bad)["notified"])

    def test_a_malformed_due_noted_is_emptied(self):
        for bad in ("x", None, 5, {"a": 1}, ["BL-001/Q1", 5], [None]):
            with self.subTest(bad=bad):
                self.assertEqual(self.put(dueNoted=bad)["dueNoted"], [])

    def test_they_survive_a_save_and_a_load(self):
        state = store.load_state(self.path)
        state["notified"] = {"decisions": {"a": 1}, "alerts": {}}
        state["dueNoted"] = ["BL-001/Q1"]
        store.save_state(self.path, state)
        again = store.load_state(self.path, strict=True)
        self.assertEqual((again["notified"], again["dueNoted"]),
                         (state["notified"], state["dueNoted"]))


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


class StopFailsClosedTest(_Project):
    def test_a_stop_that_is_a_directory_means_stopped(self):
        store.ensure_dir(self.path)
        store.stop_path(self.path).mkdir()
        self.assertEqual(store.stopped(self.path), {"at": None, "by": "file"})

    def test_a_stop_that_is_not_utf8_means_stopped(self):
        store.ensure_dir(self.path)
        store.stop_path(self.path).write_bytes(b"\xff\xfe\x00\x80garbage")
        self.assertEqual(store.stopped(self.path), {"at": None, "by": "file"})

    def test_a_stop_nested_too_deeply_to_decode_means_stopped(self):
        store.ensure_dir(self.path)
        store.stop_path(self.path).write_bytes(DEEP)
        self.assertEqual(store.stopped(self.path), {"at": None, "by": "file"})

    def test_clearing_a_stop_that_is_a_directory_is_one_clear_error(self):
        store.ensure_dir(self.path)
        store.stop_path(self.path).mkdir()
        with self.assertRaises(core.BacklogError) as ctx:
            store.clear_stop(self.path)
        self.assertIn(str(store.stop_path(self.path)), str(ctx.exception))
        self.assertIn("remove it by hand", str(ctx.exception))


class _Machine(_Project):
    """A project and a machine folder of its own, never the real one."""

    def setUp(self):
        super().setUp()
        self.machine = Path(self._dir.name).resolve() / "machine"
        self._machine_before = os.environ.get(store.MACHINE_ENV)
        os.environ[store.MACHINE_ENV] = str(self.machine)

    def tearDown(self):
        if self._machine_before is None:
            os.environ.pop(store.MACHINE_ENV, None)
        else:
            os.environ[store.MACHINE_ENV] = self._machine_before
        super().tearDown()


class MachineFolderTest(_Machine):
    def test_the_folder_and_its_stop_file(self):
        self.assertEqual(store.MACHINE_ENV, "BACKLOG_FACTORY_MACHINE_DIR")
        self.assertEqual(store.machine_dir(), self.machine)
        self.assertEqual(store.machine_stop_path(), self.machine / "stop")
        with mock.patch.dict(os.environ, {"HOME": str(self.machine.parent / "home")}):
            del os.environ[store.MACHINE_ENV]
            self.assertEqual(store.machine_dir(),
                             self.machine.parent / "home" / ".claude" / "product-backlog-factory")

    def test_the_guard_is_the_runners(self):
        self.assertEqual(store.NO_REAL_RUNS_ENV, factory_runner.NO_REAL_RUNS_ENV)


class MachineStopTest(_Machine):
    def test_set_and_clear(self):
        self.assertIsNone(store.machine_stopped())
        when = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
        self.assertEqual(store.set_machine_stop("telegram", when),
                         {"at": "2026-12-14T15:00:00Z", "by": "telegram"})
        self.assertEqual(json.loads((self.machine / "stop").read_text()),
                         {"at": "2026-12-14T15:00:00Z", "by": "telegram"})
        self.assertEqual(store.machine_stopped(),
                         {"at": "2026-12-14T15:00:00Z", "by": "telegram"})
        self.assertTrue(store.clear_machine_stop())
        self.assertFalse(store.clear_machine_stop())
        self.assertIsNone(store.machine_stopped())
        self.assertEqual(sorted(p.name for p in self.machine.iterdir()), [])

    def test_a_missing_folder_is_not_stopped_and_is_not_created(self):
        self.assertIsNone(store.machine_stopped())
        self.assertFalse(store.clear_machine_stop())
        self.assertFalse(self.machine.exists())

    def test_anything_that_is_not_a_missing_file_means_stopped(self):
        self.machine.mkdir()
        stop = self.machine / "stop"
        for content in (b"", b"{not json", b"[]", b"3", b'"x"', b"null",
                        b"\xff\xfe\x00\x80garbage", DEEP):
            with self.subTest(content=content[:20]):
                stop.write_bytes(content)
                self.assertEqual(store.machine_stopped(), {"at": None, "by": "file"})
        stop.write_text('{"at": "2026-12-14T15:00:00Z"}')
        self.assertEqual(store.machine_stopped(), {"at": "2026-12-14T15:00:00Z", "by": "file"})
        stop.unlink()
        stop.mkdir()
        self.assertEqual(store.machine_stopped(), {"at": None, "by": "file"})

    def test_an_unreadable_stop_file_means_stopped(self):
        self.machine.mkdir()
        (self.machine / "stop").write_text('{"by": "telegram"}')
        with mock.patch.object(Path, "read_text", side_effect=PermissionError("denied")):
            self.assertEqual(store.machine_stopped(), {"at": None, "by": "file"})

    def test_clearing_a_stop_that_is_a_directory_is_one_clear_error(self):
        (self.machine / "stop").mkdir(parents=True)
        with self.assertRaises(core.BacklogError) as ctx:
            store.clear_machine_stop()
        self.assertIn(str(self.machine / "stop"), str(ctx.exception))
        self.assertIn("remove it by hand", str(ctx.exception))

    def test_the_projects_stop_check_reads_the_machines(self):
        when = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
        store.set_machine_stop("telegram", when)
        self.assertEqual(store.stopped(self.path),
                         {"at": "2026-12-14T15:00:00Z", "by": "telegram", "everywhere": True})
        # The project's own stop wins, and says nothing of the machine's.
        store.set_stop(self.path, "editor", when)
        self.assertEqual(store.stopped(self.path), {"at": "2026-12-14T15:00:00Z", "by": "editor"})
        store.clear_stop(self.path)
        store.clear_machine_stop()
        self.assertIsNone(store.stopped(self.path))

    def test_a_damaged_machine_stop_stops_every_project(self):
        (self.machine / "stop").mkdir(parents=True)
        self.assertEqual(store.stopped(self.path), {"at": None, "by": "file", "everywhere": True})

    def test_a_stop_that_cannot_be_written_whole_leaves_an_empty_stop_file(self):
        full = OSError(errno.ENOSPC, "No space left on device")
        self.machine.mkdir()
        (self.machine / "stop.tmp").write_text("{")             # what a failed write leaves
        with mock.patch.object(store, "write_json", side_effect=full):
            store.set_machine_stop("telegram")
        self.assertEqual((self.machine / "stop").read_bytes(), b"")
        self.assertFalse((self.machine / "stop.tmp").exists())
        self.assertEqual(store.machine_stopped(), {"at": None, "by": "file"})

    def test_an_old_stop_file_is_emptied_when_the_new_one_cannot_be_written(self):
        self.machine.mkdir()
        (self.machine / "stop").write_text("{not json at all, but a stop")
        with mock.patch.object(store, "write_json",
                               side_effect=OSError(errno.ENOSPC, "full")):
            store.set_machine_stop("telegram")
        self.assertEqual((self.machine / "stop").read_bytes(), b"")
        self.assertIsNotNone(store.machine_stopped())

    def test_it_raises_only_when_the_empty_file_cannot_be_made_either(self):
        self.machine.mkdir()
        with mock.patch.object(store, "write_json",
                               side_effect=OSError(errno.ENOSPC, "full")), \
                mock.patch("builtins.open", side_effect=OSError(errno.EROFS, "read-only")):
            with self.assertRaises(OSError):
                store.set_machine_stop("telegram")

    def test_set_creates_the_folder(self):
        store.set_machine_stop("telegram")
        self.assertIsNotNone(store.machine_stopped())
        self.assertEqual(store.machine_stopped()["by"], "telegram")


class MachineStopEscapeTest(_Project):
    """A test process that names no machine folder never reads the real one.
    HOME points at a temporary folder holding a stop file, so a read would show."""

    def setUp(self):
        super().setUp()
        self.home = Path(self._dir.name).resolve() / "home"
        self.stop = self.home / ".claude" / "product-backlog-factory" / "stop"
        self.stop.parent.mkdir(parents=True)
        self.stop.write_text('{"at": "2026-12-14T15:00:00Z", "by": "telegram"}')

    def environ(self, guard):
        env = {k: v for k, v in os.environ.items()
               if k not in (store.MACHINE_ENV, store.NO_REAL_RUNS_ENV)}
        env["HOME"] = str(self.home)
        if guard:
            env[store.NO_REAL_RUNS_ENV] = "1"
        return mock.patch.dict(os.environ, env, clear=True)

    def test_under_the_guard_the_machine_stop_is_never_read_or_written(self):
        real_read = Path.read_text
        home = self.home

        def read_text(path, *args, **kw):
            if home in path.parents:
                raise AssertionError(f"read {path}")
            return real_read(path, *args, **kw)

        with self.environ(guard=True):
            self.assertEqual(store.machine_dir(), self.stop.parent)
            with mock.patch.object(Path, "read_text", read_text):
                self.assertIsNone(store.machine_stopped())
                self.assertIsNone(store.stopped(self.path))
            self.assertFalse(store.clear_machine_stop())
            with self.assertRaises(RuntimeError):
                store.set_machine_stop("telegram")
        self.assertEqual(json.loads(self.stop.read_text())["by"], "telegram")

    def test_without_the_guard_the_default_folder_is_read(self):
        with self.environ(guard=False):
            self.assertEqual(store.machine_stopped(),
                             {"at": "2026-12-14T15:00:00Z", "by": "telegram"})


class StateShapeTest(_Project):
    def test_a_stored_refused_that_is_not_an_object_is_dropped(self):
        store.ensure_dir(self.path)
        for key in ("refused", "run", "probe"):
            for bad in ("oops", ["x"], 5, True):
                store.state_path(self.path).write_text(json.dumps({key: bad, "lastTick": "t"}))
                state = store.load_state(self.path)
                self.assertIsNone(state[key], (key, bad))
                self.assertEqual(state["lastTick"], "t")

    def test_an_object_or_null_is_kept(self):
        store.ensure_dir(self.path)
        store.state_path(self.path).write_text(
            json.dumps({"refused": {"check": "machine"}, "run": None}))
        state = store.load_state(self.path)
        self.assertEqual(state["refused"], {"check": "machine"})
        self.assertIsNone(state["run"])


class BudgetIsFiniteTest(_Project):
    def test_nan_and_infinity_are_refused(self):
        for bad in (float("nan"), float("inf")):
            cfg = store.load_config(self.path)
            cfg["probe"]["maxBudgetUsd"] = bad
            problems = store.validate_config(cfg)
            self.assertTrue(any("maxBudgetUsd" in p for p in problems), bad)
        cfg = store.load_config(self.path)
        cfg["probe"]["maxBudgetUsd"] = 0.5
        self.assertEqual(store.validate_config(cfg), [])


class TickLockTest(_Project):
    def test_an_unexpected_flock_error_is_not_read_as_another_tick(self):
        with mock.patch.object(store.fcntl, "flock",
                               side_effect=OSError(errno.ENOTSUP, "no locks here")):
            with self.assertRaises(OSError):
                with store.tick_lock(self.path):
                    self.fail("must not run the body")

    def test_only_one_holder(self):
        with store.tick_lock(self.path) as first:
            self.assertTrue(first)
            with store.tick_lock(self.path) as second:
                self.assertFalse(second)
        with store.tick_lock(self.path) as again:
            self.assertTrue(again)


if __name__ == "__main__":
    unittest.main()
