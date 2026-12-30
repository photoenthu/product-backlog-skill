"""factory_store: the files the factory keeps beside the backlog."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))     # support

import copy
import errno
import json
import math
import os
import subprocess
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

import compat  # noqa: E402
import core  # noqa: E402
from support import home_env, requires_unix  # noqa: E402
import support  # noqa: E402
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


class DrawingsSwitchTest(unittest.TestCase):
    def problems(self, **over):
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        cfg["stages"]["wireframe"].update(over)
        return store.validate_config(cfg)

    def test_the_block_ships_switched_off(self):
        self.assertEqual(store.DEFAULT_CONFIG["stages"]["wireframe"], {
            "mode": "off", "model": "opus", "maxTurns": 60, "maxBudgetUsd": 2.0,
            "timeoutSeconds": 1200})
        names = list(store.DEFAULT_CONFIG["stages"])
        self.assertEqual(names.index("wireframe"), names.index("screen") + 1)

    def test_off_and_on_are_the_two_modes(self):
        for mode in ("off", "on"):
            self.assertEqual(self.problems(mode=mode), [])
        self.assertEqual(self.problems(mode="report"), [
            "config.stages.wireframe.mode: must be off or on (a drawing nobody waits for would "
            "be paid for and never looked at)"])

    def test_the_other_settings_are_held_as_every_stages_are(self):
        for key, bad in (("model", "claude-opus-5-5"), ("maxTurns", 0), ("maxBudgetUsd", 0),
                         ("timeoutSeconds", 5)):
            with self.subTest(key=key):
                self.assertEqual(len(self.problems(**{key: bad})), 1)

    def test_a_config_saved_by_an_older_plugin_reads_as_off(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "product-backlog.json"
            cfg = copy.deepcopy(store.DEFAULT_CONFIG)
            del cfg["stages"]["wireframe"]
            store.factory_dir(path).mkdir()
            (store.factory_dir(path) / "config.json").write_text(json.dumps(cfg))
            self.assertEqual(store.load_config(path)["stages"]["wireframe"]["mode"], "off")

    def test_anything_unclear_is_off(self):
        on = copy.deepcopy(store.DEFAULT_CONFIG)
        on["stages"]["wireframe"]["mode"] = "on"
        self.assertIs(store.drawings_on(on), True)
        for cfg in (None, [], {}, {"stages": None}, {"stages": {}}, {"stages": {"wireframe": 1}},
                    {"stages": {"wireframe": {}}}, {"stages": {"wireframe": {"mode": "report"}}},
                    store.DEFAULT_CONFIG):
            self.assertIs(store.drawings_on(cfg), False)


class NoteConfigTest(_Project):
    """stages.note: the weekly note, off unless the config says on."""

    def problems(self, **change):
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        cfg["stages"]["note"].update(change)
        return store.validate_config(cfg)

    def test_off_and_on_are_the_two_modes(self):
        for mode in ("off", "on"):
            self.assertEqual(self.problems(mode=mode), [])
        self.assertEqual(self.problems(mode="report"), [
            "config.stages.note.mode: must be off or on (the note only tells, so there is "
            "nothing to report first)"])

    def test_the_other_settings_are_held_as_every_stages_are(self):
        for key, bad in (("model", "claude-opus-5-5"), ("maxTurns", 0), ("maxBudgetUsd", 0),
                         ("timeoutSeconds", 5)):
            with self.subTest(key=key):
                self.assertEqual(len(self.problems(**{key: bad})), 1)

    def test_a_config_saved_by_an_older_plugin_reads_as_off(self):
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        del cfg["stages"]["note"]
        store.ensure_dir(self.path)
        store.config_path(self.path).write_text(json.dumps(cfg))
        self.assertEqual(store.load_config(self.path)["stages"]["note"]["mode"], "off")

    def test_anything_unclear_is_off(self):
        on = copy.deepcopy(store.DEFAULT_CONFIG)
        on["stages"]["note"]["mode"] = "on"
        self.assertIs(store.note_on(on), True)
        for cfg in (None, [], {}, {"stages": None}, {"stages": {}}, {"stages": {"note": 1}},
                    {"stages": {"note": {}}}, {"stages": {"note": {"mode": "report"}}},
                    store.DEFAULT_CONFIG):
            self.assertIs(store.note_on(cfg), False)

    def test_the_note_is_git_ignored_and_not_owned(self):
        self.assertIn("note.json\n", store.GITIGNORE)
        self.assertEqual(store.note_path(self.path), store.factory_dir(self.path) / "note.json")
        self.assertNotIn(store.note_path(self.path), store.owned_paths(self.path))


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
        "wireframe": {"mode": "off", "model": "opus", "maxTurns": 60, "maxBudgetUsd": 2.0,
                      "timeoutSeconds": 1200},
        "build": {"mode": "off", "maxRework": 1, "network": [], "instructions": "notes",
                  "maxInstructionLines": 40, "unsandboxed": False,
                  "noticed": {"mode": "on", "perItem": 3, "openMax": 15}, "byComplexity": {
            "simple": {"method": "direct", "model": "sonnet", "maxTurns": 150,
                       "maxBudgetUsd": 6.0, "timeoutSeconds": 2700},
            "moderate": {"method": "full", "model": "opus", "maxTurns": 250,
                         "maxBudgetUsd": 30.0, "timeoutSeconds": 7200},
            "complex": {"method": "full", "model": "fable", "maxTurns": 400,
                        "maxBudgetUsd": 80.0, "timeoutSeconds": 10800}}},
        "verify": {"commands": [], "testPaths": ["tests/**", "**/*_test.*", "**/*.test.*"],
                   "sandbox": "on", "hide": [], "timeoutSeconds": 1800},
        "review": {"model": "opus", "modelAfterOpus": "fable", "maxTurns": 60,
                   "maxBudgetUsd": 3.0, "timeoutSeconds": 1200},
        "merge": {"mode": "off"},
        "note": {"mode": "off", "model": "opus", "maxTurns": 40, "maxBudgetUsd": 2.0,
                 "timeoutSeconds": 900},
    }
    STAGES["select"] = dict(STAGES["select"], inFlight=3)
    STAGES["groom"] = dict(STAGES["groom"], yourSteps="on")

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


class BuildMethodConfigTest(_Project):
    def test_a_config_written_before_takes_the_default_method_and_keeps_its_limits(self):
        store.ensure_dir(self.path)
        old = {"stages": {"build": {"byComplexity": {
            "moderate": {"model": "opus", "maxTurns": 250, "maxBudgetUsd": 15.0,
                         "timeoutSeconds": 5400},
            "simple": {"model": "haiku"}}}}}
        store.config_path(self.path).write_text(json.dumps(old))
        levels = store.load_config(self.path)["stages"]["build"]["byComplexity"]
        self.assertEqual(levels["moderate"], {"method": "full", "model": "opus", "maxTurns": 250,
                                              "maxBudgetUsd": 15.0, "timeoutSeconds": 5400})
        self.assertEqual((levels["simple"]["method"], levels["simple"]["model"]),
                         ("direct", "haiku"))
        self.assertEqual(levels["complex"],
                         store.DEFAULT_CONFIG["stages"]["build"]["byComplexity"]["complex"])

    def test_a_level_may_choose_either_method(self):
        for level in core.COMPLEXITIES:
            for method in core.BUILD_METHODS:
                cfg = copy.deepcopy(store.DEFAULT_CONFIG)
                cfg["stages"]["build"]["byComplexity"][level]["method"] = method
                self.assertEqual(store.validate_config(cfg), [], (level, method))

    def test_any_other_method_is_refused(self):
        for bad in ("fast", "", None, True, ["full"]):
            with self.subTest(bad=bad):
                cfg = copy.deepcopy(store.DEFAULT_CONFIG)
                cfg["stages"]["build"]["byComplexity"]["simple"]["method"] = bad
                self.assertIn("config.stages.build.byComplexity.simple.method: must be one of "
                              "direct, full", store.validate_config(cfg))

    def test_the_new_ceilings_are_inside_the_rules(self):
        levels = store.DEFAULT_CONFIG["stages"]["build"]["byComplexity"]
        self.assertEqual([(levels[k]["maxBudgetUsd"], levels[k]["timeoutSeconds"])
                          for k in core.COMPLEXITIES],
                         [(6.0, 2700), (30.0, 7200), (80.0, 10800)])
        self.assertEqual(store.validate_config(copy.deepcopy(store.DEFAULT_CONFIG)), [])


class InstructionsConfigTest(_Project):
    """stages.build.instructions and stages.build.maxInstructionLines: the
    switch for a build that may edit the project's instruction files, and the
    bound on such an edit."""
    MODE = "config.stages.build.instructions: must be one of notes, edit"
    LINES = "config.stages.build.maxInstructionLines: must be a whole number from 1 to 200"

    write = StagesConfigTest.write

    def build(self, **change):
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        cfg["stages"]["build"].update(change)
        return cfg

    def test_the_vocabulary_and_the_defaults(self):
        self.assertEqual(store.INSTRUCTION_MODES, ("notes", "edit"))
        self.assertEqual((store.INSTRUCTION_LINES_MIN, store.INSTRUCTION_LINES_MAX), (1, 200))
        build = store.DEFAULT_CONFIG["stages"]["build"]
        self.assertEqual((build["instructions"], build["maxInstructionLines"]), ("notes", 40))
        self.assertEqual(list(build), ["mode", "maxRework", "network", "instructions",
                                       "maxInstructionLines", "unsandboxed", "noticed",
                                       "byComplexity"])
        self.assertEqual(store.validate_config(copy.deepcopy(store.DEFAULT_CONFIG)), [])

    def test_a_config_written_before_takes_both_defaults_and_keeps_what_it_holds(self):
        old = copy.deepcopy(store.DEFAULT_CONFIG)
        del old["stages"]["build"]["instructions"]
        del old["stages"]["build"]["maxInstructionLines"]
        old["stages"]["build"].update(mode="report", maxRework=2, network=["registry.npmjs.org"])
        # As 0.18.1 wrote it: without the keys it is not valid to save, and loads.
        self.assertEqual(store.validate_config(old),
                         ["config.stages.build: must have exactly mode, maxRework, network, "
                          "instructions, maxInstructionLines, unsandboxed, noticed, "
                          "byComplexity"])
        self.write(old)
        loaded = store.load_config(self.path)
        self.assertEqual(loaded["stages"]["build"],
                         dict(old["stages"]["build"], instructions="notes",
                              maxInstructionLines=40))
        self.assertEqual(store.instruction_mode(loaded), "notes")
        store.save_config(self.path, loaded)
        self.assertEqual(store.load_config(self.path), loaded)

    def test_a_config_with_one_of_the_two_keys_takes_the_other_default(self):
        for given, wanted in (({"instructions": "edit"}, ("edit", 40)),
                              ({"maxInstructionLines": 12}, ("notes", 12))):
            with self.subTest(given=given):
                cfg = copy.deepcopy(store.DEFAULT_CONFIG)
                cfg["stages"]["build"] = dict({"mode": "off"}, **given)
                self.write(cfg)
                build = store.load_config(self.path)["stages"]["build"]
                self.assertEqual((build["instructions"], build["maxInstructionLines"]), wanted)

    def test_both_modes_are_accepted_and_saved(self):
        for mode in store.INSTRUCTION_MODES:
            with self.subTest(mode=mode):
                cfg = self.build(instructions=mode)
                self.assertEqual(store.validate_config(cfg), [])
                store.save_config(self.path, cfg)
                self.assertEqual(store.load_config(self.path)["stages"]["build"]["instructions"],
                                 mode)

    def test_any_other_mode_is_refused(self):
        for bad in ("Edit", "EDIT", "edit ", "on", "off", "", None, True, False, 1, ["edit"],
                    {"edit": True}):
            with self.subTest(bad=bad):
                self.assertEqual(store.validate_config(self.build(instructions=bad)), [self.MODE])
                with self.assertRaises(core.BacklogError) as caught:
                    store.save_config(self.path, self.build(instructions=bad))
                self.assertIn(self.MODE, str(caught.exception))
        self.assertFalse(store.config_path(self.path).exists())

    def test_the_bound_is_a_whole_number_from_1_to_200(self):
        for good in (1, 2, 40, 199, 200):
            with self.subTest(good=good):
                self.assertEqual(store.validate_config(self.build(maxInstructionLines=good)), [])
        for bad in (0, 201, -1, 1000, True, False, 1.0, 40.5, "40", None, [40]):
            with self.subTest(bad=bad):
                self.assertEqual(store.validate_config(self.build(maxInstructionLines=bad)),
                                 [self.LINES])

    def test_a_bad_value_in_the_file_fails_the_load_naming_the_key(self):
        for change, sentence in (({"instructions": "both"}, self.MODE),
                                 ({"maxInstructionLines": 0}, self.LINES)):
            with self.subTest(change=change):
                self.write(self.build(**change))
                with self.assertRaises(core.BacklogError) as caught:
                    store.load_config(self.path)
                self.assertIn(sentence, str(caught.exception))

    def test_the_mode_is_edit_only_when_the_config_says_so(self):
        self.assertEqual(store.instruction_mode(copy.deepcopy(store.DEFAULT_CONFIG)), "notes")
        self.assertEqual(store.instruction_mode(self.build(instructions="edit")), "edit")
        self.assertEqual(store.instruction_mode(self.build(instructions="notes")), "notes")
        # The build's own mode has no say: the switch is read when build is off too.
        self.assertEqual(store.instruction_mode(self.build(instructions="edit", mode="off")),
                         "edit")

    def test_a_config_it_cannot_read_is_notes_and_never_raises(self):
        for cfg in (None, {}, [], "edit", 5, {"stages": None}, {"stages": []},
                    {"stages": {}}, {"stages": {"build": None}}, {"stages": {"build": "edit"}},
                    {"stages": {"build": ["instructions"]}}, {"stages": {"build": {}}},
                    {"stages": {"build": {"instructions": None}}},
                    {"stages": {"build": {"instructions": "EDIT"}}},
                    {"stages": {"build": {"instructions": ["edit"]}}},
                    {"stages": {"build": {"instructions": True}}},
                    {"instructions": "edit"}, {"stages": {"instructions": "edit"}}):
            with self.subTest(cfg=cfg):
                self.assertEqual(store.instruction_mode(cfg), "notes")


class DecisionsConfigTest(_Project):
    NOTIFY = {"telegram": "off", "detail": "full", "quiet": [],
              "digest": {"at": "08:00", "tz": "America/New_York"}}
    QUIET = {"days": ["mon", "sun"], "start": "22:00", "end": "07:00", "tz": "Europe/London"}

    write = StagesConfigTest.write

    DECISIONS = {"deadlineHours": 48, "settledBy": "operator"}

    def with_(self, **change):
        return dict(copy.deepcopy(store.DEFAULT_CONFIG), **change)

    def test_the_defaults(self):
        self.assertEqual(store.DEFAULT_CONFIG["decisions"], self.DECISIONS)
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
        self.assertEqual(cfg["decisions"], self.DECISIONS)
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
        self.assertEqual(loaded["decisions"], self.DECISIONS)

    def test_good_values_are_accepted(self):
        ok = self.with_(decisions={"deadlineHours": 720, "settledBy": "factory"},
                        notify={"telegram": "on", "detail": "minimal", "quiet": [self.QUIET],
                                "digest": {"at": "23:59", "tz": "UTC"}})
        self.assertEqual(store.validate_config(ok), [])
        self.assertEqual(store.validate_config(self.with_(
            decisions=dict(self.DECISIONS, deadlineHours=1))), [])

    def test_bad_values_are_refused_naming_the_key(self):
        n = self.NOTIFY
        bad = [
            ("config.decisions", {"decisions": "x"}),
            ("config.decisions", {"decisions": {"deadlineHours": 48, "extra": 1}}),
            ("config.decisions.deadlineHours", {"decisions": dict(self.DECISIONS, deadlineHours=0)}),
            ("config.decisions.deadlineHours", {"decisions": dict(self.DECISIONS, deadlineHours=721)}),
            ("config.decisions.deadlineHours", {"decisions": dict(self.DECISIONS, deadlineHours=1.5)}),
            ("config.decisions.deadlineHours", {"decisions": dict(self.DECISIONS, deadlineHours=True)}),
            ("config.decisions", {"decisions": {"deadlineHours": 48}}),
            ("config.decisions.settledBy", {"decisions": dict(self.DECISIONS, settledBy="me")}),
            ("config.decisions.settledBy", {"decisions": dict(self.DECISIONS, settledBy=True)}),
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


@support.builds_here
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
        self.assertEqual(store.stage_mode(store.DEFAULT_CONFIG, "docs"), "on")
        self.assertEqual(store.stage_mode({}, "groom"), "on")
        self.assertEqual(store.stage_mode({}, "screen"), "on")
        for name in ("build", "verify", "review", "merge"):
            self.assertEqual(store.stage_mode({}, name), "on")

    def test_verify_and_review_follow_build_and_merge_has_its_own(self):
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        for name in ("build", "verify", "review", "merge"):
            self.assertEqual(store.stage_mode(cfg, name), "off")
        for mode in ("report", "on"):
            cfg["stages"]["build"]["mode"] = mode
            for name in ("build", "verify", "review"):
                self.assertEqual(store.stage_mode(cfg, name), mode)
            self.assertEqual(store.stage_mode(cfg, "merge"), "off")
        cfg["stages"]["build"]["mode"] = "off"
        cfg["stages"]["merge"]["mode"] = "on"
        self.assertEqual(store.stage_mode(cfg, "merge"), "on")
        self.assertEqual(store.stage_mode(cfg, "verify"), "off")

    def test_a_computer_that_may_not_build_has_the_build_and_the_merge_off(self):
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        for name in ("build", "merge", "groom"):
            cfg["stages"][name]["mode"] = "on"
        self.assertEqual(store.builds_note(cfg), None if store.builds_here(cfg)
                         else store.NO_BUILDS_HERE)
        with mock.patch.object(store, "builds_here", return_value=False):
            for name in ("build", "verify", "review", "merge"):
                self.assertEqual(store.stage_mode(cfg, name), "off")
            self.assertEqual(store.stage_mode(cfg, "groom"), "on")
            self.assertEqual(store.builds_note(cfg), store.NO_BUILDS_HERE)
            cfg["stages"]["build"]["mode"] = "off"
            self.assertIsNone(store.builds_note(cfg))


class ExecutionConfigTest(_Project):
    GIT = {"remote": "origin", "branch": "main", "sync": "merge"}
    MERGE = {"method": "squash", "auto": ["docs", "tests"],
             "classes": {"docs": ["docs/**", "README.md", "CHANGELOG.md"]},
             "maxLines": 300, "maxFiles": 10, "checksWaitMinutes": 60,
             "upTo": "kinds", "deployWaitMinutes": 60}
    COMMAND = {"name": "test", "run": "make test", "timeoutSeconds": 600}

    write = StagesConfigTest.write

    def with_(self, *path, value):
        """The default config with the value at `path` replaced."""
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        node = cfg
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value
        return cfg

    def test_the_defaults(self):
        self.assertEqual(store.DEFAULT_CONFIG["git"], self.GIT)
        self.assertEqual(store.DEFAULT_CONFIG["workspace"], {"setup": [], "read": []})
        self.assertEqual(store.DEFAULT_CONFIG["protected"], [])
        self.assertEqual(store.DEFAULT_CONFIG["merge"], self.MERGE)
        for name in ("build", "verify", "review", "merge", "select"):
            self.assertEqual(store.DEFAULT_CONFIG["stages"][name],
                             StagesConfigTest.STAGES[name])
        self.assertEqual(store.validate_config(store.DEFAULT_CONFIG), [])

    def test_a_config_written_by_0_16_0_loads_with_the_defaults(self):
        old = copy.deepcopy(store.DEFAULT_CONFIG)
        for key in ("git", "workspace", "protected", "merge"):
            del old[key]
        for name in ("build", "verify", "review", "merge"):
            del old["stages"][name]
        del old["stages"]["select"]["inFlight"]
        old["stages"]["questions"]["mode"] = "on"
        self.write(old)
        cfg = store.load_config(self.path)
        self.assertEqual(cfg, dict(copy.deepcopy(store.DEFAULT_CONFIG), stages=dict(
            store.DEFAULT_CONFIG["stages"],
            questions=dict(store.DEFAULT_CONFIG["stages"]["questions"], mode="on"))))
        store.save_config(self.path, cfg)
        self.assertEqual(store.load_config(self.path), cfg)

    def test_partial_blocks_are_filled(self):
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        cfg["git"] = {"branch": "trunk"}
        cfg["workspace"] = {}
        cfg["merge"] = {"maxLines": 50, "classes": {"api": ["api/**"]}, "auto": ["api"]}
        cfg["stages"]["build"] = {"mode": "report",
                                  "byComplexity": {"simple": {"model": "haiku"}}}
        cfg["stages"]["verify"] = {"sandbox": "off"}
        self.write(cfg)
        loaded = store.load_config(self.path)
        self.assertEqual(loaded["git"], dict(self.GIT, branch="trunk"))
        self.assertEqual(loaded["workspace"], {"setup": [], "read": []})
        self.assertEqual(loaded["merge"], dict(self.MERGE, maxLines=50,
                                               classes={"api": ["api/**"]}, auto=["api"]))
        build = StagesConfigTest.STAGES["build"]
        self.assertEqual(loaded["stages"]["build"], dict(build, mode="report", byComplexity=dict(
            build["byComplexity"], simple=dict(build["byComplexity"]["simple"], model="haiku"))))
        self.assertEqual(loaded["stages"]["verify"],
                         dict(StagesConfigTest.STAGES["verify"], sandbox="off"))
        store.save_config(self.path, loaded)
        self.assertEqual(store.load_config(self.path), loaded)

    def test_a_merge_block_with_its_own_classes_and_no_auto_loads(self):
        # Final review: auto was filled with ["docs", "tests"], and a config
        # whose classes had no docs class could then not be loaded at all.
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        cfg["merge"] = {"classes": {"api": ["api/**"]}}
        self.write(cfg)
        self.assertEqual(store.load_config(self.path)["merge"],
                         dict(self.MERGE, classes={"api": ["api/**"]}, auto=["tests"]))
        cfg["merge"] = {"classes": {"api": ["api/**"], "docs": ["*.md"]}}
        self.write(cfg)
        self.assertEqual(store.load_config(self.path)["merge"]["auto"], ["docs", "tests"])
        cfg["merge"] = {"classes": {"api": ["api/**"]}, "auto": ["docs"]}   # given: checked
        self.write(cfg)
        with self.assertRaises(core.BacklogError):
            store.load_config(self.path)

    def test_a_by_complexity_with_only_one_level_is_filled(self):
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        cfg["stages"]["build"]["byComplexity"] = {
            "simple": {"model": "opus", "maxTurns": 10, "maxBudgetUsd": 1.0,
                       "timeoutSeconds": 60}}
        self.write(cfg)
        levels = store.load_config(self.path)["stages"]["build"]["byComplexity"]
        self.assertEqual(levels["simple"]["model"], "opus")
        self.assertEqual(levels["moderate"],
                         StagesConfigTest.STAGES["build"]["byComplexity"]["moderate"])
        self.assertEqual(levels["complex"],
                         StagesConfigTest.STAGES["build"]["byComplexity"]["complex"])

    def test_save_still_wants_exact_key_sets(self):
        for path, value in (
                (("stages", "build", "byComplexity"), {"simple": {"model": "opus"}}),
                (("stages", "build", "byComplexity", "simple"), {"model": "opus"}),
                (("git",), {"branch": "main"}),
                (("merge",), {"method": "squash"}),
                (("workspace",), {})):
            with self.subTest(path=path):
                with self.assertRaises(core.BacklogError):
                    store.save_config(self.path, self.with_(*path, value=value))
        self.assertFalse(store.config_path(self.path).exists())

    def test_good_values_are_accepted(self):
        command = self.COMMAND
        cases = [
            (("git",), {"remote": "up_stream.1", "branch": "release/2.x", "sync": "ff"}),
            (("git",), {"remote": "o" * 60, "branch": "b" * 100, "sync": "off"}),
            (("workspace", "setup"), [dict(command, name=f"s{n}") for n in range(10)]),
            (("workspace", "read"), ["~/tools/sdk", "~/.local/bin", "~/.cargo/bin",
                                     "~/Library/Application Support/Vendor",
                                     "~/.local/share/uv/tools", "~/.local/share/uv/python",
                                     "~/.local/state/nix",
                                     "~/Library/Application Support/pypoetry/venv"]),
            (("protected",), ["p" * 200] * 100),
            (("merge",), {"method": "rebase", "auto": ["tests"], "classes": {},
                          "maxLines": 100000, "maxFiles": 1000, "checksWaitMinutes": 0,
                          "upTo": "low", "deployWaitMinutes": 5}),
            (("merge",), {"method": "merge", "auto": [], "maxLines": 1, "maxFiles": 1,
                          "classes": {f"c-{n}": ["x"] * 50 for n in range(20)},
                          "checksWaitMinutes": 1440, "upTo": "high",
                          "deployWaitMinutes": 1440}),
            (("merge", "classes"), {"a" * 40: ["docs/**"], "docs": []}),
            (("stages", "build", "maxRework"), 0),
            (("stages", "build", "maxRework"), 5),
            (("stages", "build", "network"), ["registry.npmjs.org", "*.pypi.org"] * 10),
            (("stages", "build", "network"), ["a" * 200]),
            (("stages", "build", "byComplexity", "complex"),
             {"method": "full", "model": "haiku", "maxTurns": 500, "maxBudgetUsd": 100,
              "timeoutSeconds": 14400}),
            (("stages", "build", "byComplexity", "simple"),
             {"method": "direct", "model": "opus", "maxTurns": 1, "maxBudgetUsd": 0.01,
              "timeoutSeconds": 30}),
            (("stages", "verify", "commands"),
             [dict(command, name=f"c{n}", timeoutSeconds=5 + n) for n in range(19)]
             + [dict(command, name="c-last", run="x" * 2000, timeoutSeconds=7200)]),
            (("stages", "verify", "commands"), [dict(command, run="pytest -q\t-x")]),
            (("stages", "verify", "testPaths"), []),
            (("stages", "verify", "hide"), ["~/" + "h" * 298] * 50),
            (("stages", "verify", "hide"), ["~", "~/.aws", "/opt/secrets", "~/a b"]),
            (("stages", "verify", "sandbox"), "off"),
            (("stages", "verify", "timeoutSeconds"), 30),
            (("stages", "verify", "timeoutSeconds"), 14400),
            (("stages", "review", "model"), "sonnet"),
            (("stages", "review", "modelAfterOpus"), "opus"),
            (("stages", "merge", "mode"), "on"),
            (("stages", "build", "mode"), "report"),
            (("stages", "select", "inFlight"), 1),
            (("stages", "select", "inFlight"), 50),
        ]
        for path, value in cases:
            with self.subTest(path=path, value=str(value)[:60]):
                self.assertEqual(store.validate_config(self.with_(*path, value=value)), [])

    def test_bad_values_are_refused_naming_the_key(self):
        c = self.COMMAND
        m = self.MERGE
        level = {"model": "opus", "maxTurns": 10, "maxBudgetUsd": 1.0, "timeoutSeconds": 60}
        bad = [
            ("config.git", ("git",), "x"),
            ("config.git", ("git",), dict(self.GIT, extra=1)),
            ("config.git", ("git",), {"remote": "origin", "branch": "main"}),
            ("config.git.remote", ("git", "remote"), "-origin"),
            ("config.git.remote", ("git", "remote"), "o" * 61),
            ("config.git.remote", ("git", "remote"), ""),
            ("config.git.remote", ("git", "remote"), "my remote"),
            ("config.git.remote", ("git", "remote"), "a/b"),
            ("config.git.remote", ("git", "remote"), "origin\n"),
            ("config.git.remote", ("git", "remote"), 5),
            # Final review: git reads these as paths, not as remote names.
            ("config.git.remote", ("git", "remote"), "."),
            ("config.git.remote", ("git", "remote"), ".."),
            ("config.git.remote", ("git", "remote"), "..."),
            ("config.git.branch", ("git", "branch"), "-main"),
            ("config.git.branch", ("git", "branch"), "/main"),
            ("config.git.branch", ("git", "branch"), "a..b"),
            ("config.git.branch", ("git", "branch"), "b" * 101),
            ("config.git.branch", ("git", "branch"), ""),
            ("config.git.branch", ("git", "branch"), "main\n"),
            ("config.git.branch", ("git", "branch"), "ma in"),
            ("config.git.branch", ("git", "branch"), None),
            ("config.git.sync", ("git", "sync"), "rebase"),
            ("config.workspace", ("workspace",), []),
            ("config.workspace", ("workspace",), {"setup": [], "x": 1}),
            ("config.workspace", ("workspace",), {"setup": []}),
            ("config.workspace.read", ("workspace", "read"), "~/tools"),
            ("config.workspace.read", ("workspace", "read"), [5]),
            ("config.workspace.read", ("workspace", "read"), ["~/t"] * 51),
            ("config.workspace.read[0]", ("workspace", "read"), ["tools"]),
            ("config.workspace.read[0]", ("workspace", "read"), ["~"]),
            ("config.workspace.read[0]", ("workspace", "read"), ["~/"]),
            ("config.workspace.read[0]", ("workspace", "read"), ["~/.ssh"]),
            ("config.workspace.read[0]", ("workspace", "read"), ["~/.ssh/keys"]),
            ("config.workspace.read[0]", ("workspace", "read"), ["/opt/tools"]),
            ("config.workspace.read[0]", ("workspace", "read"), ["/h/me/tools"]),
            ("config.workspace.read[0]", ("workspace", "read"), ["~/.local"]),
            # I-1: too wide, each of them (the tool's own folder inside is good).
            *[("config.workspace.read[0]", ("workspace", "read"), [wide])
              for wide in ("~/Library", "~/Library/Application Support", "~/Library/Caches",
                           "~/Library/Containers", "~/Library/Group Containers",
                           "~/Library/Preferences", "~/.local/share", "~/.config",
                           "~/.cache", "~/.local/share/uv", "~/.local/state")],
            # m-3: a hidden path in another spelling is still refused.
            *[("config.workspace.read[0]", ("workspace", "read"), [spelt])
              for spelt in ("~/.SSH", "~/library/keychains", "~/.local/share/UV",
                            "~/.local/share/uv/Credentials")],
            ("config.workspace.read[1]", ("workspace", "read"), ["~/a", "~/a/../b"]),
            ("config.workspace.read[0]", ("workspace", "read"), ['~/a"b']),
            ("config.workspace.read[0]", ("workspace", "read"), ["~/a\nb"]),
            ("config.workspace.setup", ("workspace", "setup"), "make"),
            ("config.workspace.setup", ("workspace", "setup"),
             [dict(c, name=f"s{n}") for n in range(11)]),
            ("config.workspace.setup[0]", ("workspace", "setup"), [{"name": "a", "run": "b"}]),
            ("config.workspace.setup[1].name", ("workspace", "setup"), [c, c]),
            ("config.protected", ("protected",), "x"),
            ("config.protected", ("protected",), ["p"] * 101),
            ("config.protected", ("protected",), ["p" * 201]),
            ("config.protected", ("protected",), [5]),
            ("config.merge", ("merge",), "x"),
            ("config.merge", ("merge",), dict(m, extra=1)),
            ("config.merge.method", ("merge", "method"), "fast-forward"),
            ("config.merge.classes", ("merge", "classes"), []),
            ("config.merge.classes", ("merge", "classes"),
             {f"c{n}": [] for n in range(21)}),
            ("config.merge.classes", ("merge", "classes"), {"Docs": []}),
            ("config.merge.classes", ("merge", "classes"), {"a" * 41: []}),
            ("config.merge.classes", ("merge", "classes"), {"": []}),
            ("config.merge.classes", ("merge", "classes"), {"tests": ["t/**"]}),
            ("config.merge.classes.docs", ("merge", "classes"), {"docs": "docs/**"}),
            ("config.merge.classes.docs", ("merge", "classes"), {"docs": ["x"] * 51}),
            ("config.merge.classes.docs", ("merge", "classes"), {"docs": [5]}),
            ("config.merge.classes.docs", ("merge", "classes"), {"docs": ["d" * 201]}),
            ("config.merge.auto", ("merge", "auto"), "docs"),
            ("config.merge.auto", ("merge", "auto"), ["docs", "chores"]),
            ("config.merge.auto", ("merge", "auto"), [5]),
            ("config.merge.maxLines", ("merge", "maxLines"), 0),
            ("config.merge.maxLines", ("merge", "maxLines"), 100001),
            ("config.merge.maxFiles", ("merge", "maxFiles"), 0),
            ("config.merge.maxFiles", ("merge", "maxFiles"), 1001),
            ("config.merge.maxFiles", ("merge", "maxFiles"), True),
            ("config.merge.checksWaitMinutes", ("merge", "checksWaitMinutes"), -1),
            ("config.merge.checksWaitMinutes", ("merge", "checksWaitMinutes"), 1441),
            ("config.merge.upTo", ("merge", "upTo"), "everything"),
            ("config.merge.upTo", ("merge", "upTo"), None),
            ("config.merge.deployWaitMinutes", ("merge", "deployWaitMinutes"), 4),
            ("config.merge.deployWaitMinutes", ("merge", "deployWaitMinutes"), 1441),
            ("config.stages.build", ("stages", "build"), {"mode": "off"}),
            ("config.stages.build.mode", ("stages", "build", "mode"), "maybe"),
            ("config.stages.build.maxRework", ("stages", "build", "maxRework"), -1),
            ("config.stages.build.maxRework", ("stages", "build", "maxRework"), 6),
            ("config.stages.build.maxRework", ("stages", "build", "maxRework"), 1.5),
            ("config.stages.build.network", ("stages", "build", "network"), "x"),
            ("config.stages.build.network", ("stages", "build", "network"), ["a"] * 21),
            ("config.stages.build.network", ("stages", "build", "network"), ["a" * 201]),
            ("config.stages.build.network", ("stages", "build", "network"), ["a b"]),
            ("config.stages.build.network", ("stages", "build", "network"), ["a/b"]),
            ("config.stages.build.network", ("stages", "build", "network"), [""]),
            ("config.stages.build.network", ("stages", "build", "network"), ["a.org\n"]),
            ("config.stages.build.byComplexity", ("stages", "build", "byComplexity"), "x"),
            ("config.stages.build.byComplexity", ("stages", "build", "byComplexity"),
             {"simple": level, "moderate": level}),
            ("config.stages.build.byComplexity", ("stages", "build", "byComplexity"),
             {"simple": level, "moderate": level, "complex": level, "huge": level}),
            ("config.stages.build.byComplexity.simple",
             ("stages", "build", "byComplexity", "simple"), {"model": "opus"}),
            ("config.stages.build.byComplexity.simple",
             ("stages", "build", "byComplexity", "simple"), dict(level, mode="on")),
            ("config.stages.build.byComplexity.simple.model",
             ("stages", "build", "byComplexity", "simple", "model"), "claude-opus-4-1"),
            ("config.stages.build.byComplexity.moderate.maxTurns",
             ("stages", "build", "byComplexity", "moderate", "maxTurns"), 501),
            ("config.stages.build.byComplexity.complex.maxBudgetUsd",
             ("stages", "build", "byComplexity", "complex", "maxBudgetUsd"), 0),
            ("config.stages.build.byComplexity.complex.timeoutSeconds",
             ("stages", "build", "byComplexity", "complex", "timeoutSeconds"), 29),
            ("config.stages.verify", ("stages", "verify"), dict(
                StagesConfigTest.STAGES["verify"], mode="on")),
            ("config.stages.verify.commands", ("stages", "verify", "commands"), "x"),
            ("config.stages.verify.commands", ("stages", "verify", "commands"),
             [dict(c, name=f"c{n}") for n in range(21)]),
            ("config.stages.verify.commands[0]", ("stages", "verify", "commands"), ["make"]),
            ("config.stages.verify.commands[0]", ("stages", "verify", "commands"),
             [dict(c, extra=1)]),
            ("config.stages.verify.commands[0].name", ("stages", "verify", "commands"),
             [dict(c, name="Test")]),
            ("config.stages.verify.commands[0].name", ("stages", "verify", "commands"),
             [dict(c, name="t" * 41)]),
            ("config.stages.verify.commands[0].name", ("stages", "verify", "commands"),
             [dict(c, name="")]),
            ("config.stages.verify.commands[0].name", ("stages", "verify", "commands"),
             [dict(c, name="a b")]),
            ("config.stages.verify.commands[0].name", ("stages", "verify", "commands"),
             [dict(c, name="test\n")]),
            ("config.stages.verify.commands[1].name", ("stages", "verify", "commands"),
             [c, dict(c, run="other")]),
            ("config.stages.verify.commands[0].run", ("stages", "verify", "commands"),
             [dict(c, run="")]),
            # Final review: a format character (a right-to-left override, a
            # zero-width space) makes the line read differently from what runs.
            ("config.stages.verify.commands[0].run", ("stages", "verify", "commands"),
             [dict(c, run="make test \u202e# x")]),
            ("config.stages.verify.commands[0].run", ("stages", "verify", "commands"),
             [dict(c, run="make\u200btest")]),
            ("config.stages.verify.commands[0].run", ("stages", "verify", "commands"),
             [dict(c, run="   ")]),
            ("config.stages.verify.commands[0].run", ("stages", "verify", "commands"),
             [dict(c, run="make\nrm -rf x")]),
            ("config.stages.verify.commands[0].run", ("stages", "verify", "commands"),
             [dict(c, run="make test\n")]),
            ("config.stages.verify.commands[0].run", ("stages", "verify", "commands"),
             [dict(c, run="make\rtest")]),
            ("config.stages.verify.commands[0].run", ("stages", "verify", "commands"),
             [dict(c, run="make test")]),
            ("config.stages.verify.commands[0].run", ("stages", "verify", "commands"),
             [dict(c, run="make\x00")]),
            ("config.stages.verify.commands[0].run", ("stages", "verify", "commands"),
             [dict(c, run="x" * 2001)]),
            ("config.stages.verify.commands[0].run", ("stages", "verify", "commands"),
             [dict(c, run=5)]),
            ("config.stages.verify.commands[0].timeoutSeconds",
             ("stages", "verify", "commands"), [dict(c, timeoutSeconds=4)]),
            ("config.stages.verify.commands[0].timeoutSeconds",
             ("stages", "verify", "commands"), [dict(c, timeoutSeconds=7201)]),
            ("config.stages.verify.commands[0].timeoutSeconds",
             ("stages", "verify", "commands"), [dict(c, timeoutSeconds=True)]),
            ("config.stages.verify.testPaths", ("stages", "verify", "testPaths"), "tests/**"),
            ("config.stages.verify.testPaths", ("stages", "verify", "testPaths"), ["t"] * 101),
            ("config.stages.verify.testPaths", ("stages", "verify", "testPaths"), ["t" * 201]),
            ("config.stages.verify.sandbox", ("stages", "verify", "sandbox"), "report"),
            ("config.stages.verify.sandbox", ("stages", "verify", "sandbox"), True),
            ("config.stages.verify.hide", ("stages", "verify", "hide"), ["h"] * 51),
            ("config.stages.verify.hide", ("stages", "verify", "hide"), ["h" * 301]),
            ("config.stages.verify.hide", ("stages", "verify", "hide"), [None]),
            # Final reviews A (N1) and B: accepted, then every verify pass raised.
            ("config.stages.verify.hide", ("stages", "verify", "hide"), ["secrets/prod.env"]),
            ("config.stages.verify.hide", ("stages", "verify", "hide"), ["~x/y"]),
            ("config.stages.verify.hide", ("stages", "verify", "hide"), ['~/a"b']),
            ("config.stages.verify.hide", ("stages", "verify", "hide"),
             ['~/a"b) (allow file-read*) ("x']),
            ("config.stages.verify.hide", ("stages", "verify", "hide"), ["/a\\b"]),
            ("config.stages.verify.hide", ("stages", "verify", "hide"), ["/a\x07b"]),
            ("config.stages.verify.timeoutSeconds", ("stages", "verify", "timeoutSeconds"), 29),
            ("config.stages.verify.timeoutSeconds",
             ("stages", "verify", "timeoutSeconds"), 14401),
            ("config.stages.review.model", ("stages", "review", "model"), "opus-4"),
            ("config.stages.review.modelAfterOpus", ("stages", "review", "modelAfterOpus"),
             "claude-fable"),
            ("config.stages.review.modelAfterOpus", ("stages", "review", "modelAfterOpus"),
             None),
            ("config.stages.review.maxTurns", ("stages", "review", "maxTurns"), 0),
            ("config.stages.merge", ("stages", "merge"), {}),
            ("config.stages.merge.mode", ("stages", "merge", "mode"), "auto"),
            ("config.stages.select.inFlight", ("stages", "select", "inFlight"), 0),
            ("config.stages.select.inFlight", ("stages", "select", "inFlight"), 51),
            ("config.stages.select.inFlight", ("stages", "select", "inFlight"), "3"),
        ]
        for name, path, value in bad:
            with self.subTest(path=path, value=str(value)[:60]):
                cfg = self.with_(*path, value=value)
                problems = store.validate_config(cfg)
                self.assertTrue(problems, value)
                self.assertTrue(all(p.startswith(name) for p in problems), problems)
                with self.assertRaises(core.BacklogError):
                    store.save_config(self.path, cfg)
        self.assertFalse(store.config_path(self.path).exists())


class ExecutionStateTest(_Project):
    def put(self, **stored):
        store.ensure_dir(self.path)
        store.state_path(self.path).write_text(json.dumps(stored))
        return store.load_state(self.path)

    def test_the_empty_state(self):
        self.assertIsNone(store.EMPTY_STATE["mainBehind"])
        self.assertIsNone(store.EMPTY_STATE["mergeError"])

    def test_good_records_are_kept(self):
        behind = {"by": 3, "since": "2026-12-21T10:00:00Z", "reason": "local changes"}
        error = {"reason": "network", "since": "2026-12-21T10:05:00Z"}
        state = self.put(mainBehind=behind, mergeError=error)
        self.assertEqual(state["mainBehind"], behind)
        self.assertEqual(state["mergeError"], error)
        store.save_state(self.path, state)
        again = store.load_state(self.path, strict=True)
        self.assertEqual((again["mainBehind"], again["mergeError"]), (behind, error))
        # By how much may be unknown (factory_git.sync_main's by of None).
        unknown = dict(behind, by=None)
        self.assertEqual(self.put(mainBehind=unknown)["mainBehind"], unknown)

    def test_the_sweep_problems_said(self):
        self.assertEqual(store.EMPTY_STATE["sweepNoted"], [])
        self.assertEqual(self.put(sweepNoted=["BL-001: x"])["sweepNoted"], ["BL-001: x"])
        for bad in ("x", [1], None, {}):
            with self.subTest(bad=bad):
                self.assertEqual(self.put(sweepNoted=bad)["sweepNoted"], [])

    def test_the_merge_failures_not_yet_understood(self):
        self.assertEqual(store.EMPTY_STATE["mergeUnclear"], {})
        kept = {"BL-001": "gh said something new"}
        self.assertEqual(self.put(mergeUnclear=kept)["mergeUnclear"], kept)
        for bad in ("x", [1], None, {"BL-001": 5}, {"x": "y"}, {"BL-001": ""}):
            with self.subTest(bad=bad):
                self.assertEqual(self.put(mergeUnclear=bad)["mergeUnclear"], {})

    def test_the_merge_failures_counted(self):
        self.assertEqual(store.EMPTY_STATE["mergeRetries"], {})
        kept = {"BL-001": 3, "BL-002": 1}
        self.assertEqual(self.put(mergeRetries=kept)["mergeRetries"], kept)
        for bad in ("x", [1], None, {"BL-001": "3"}, {"BL-001": 0}, {"BL-001": True},
                    {"BL-001": -1}, {"x": 1}, {"BL-001": 1000}):
            with self.subTest(bad=bad):
                self.assertEqual(self.put(mergeRetries=bad)["mergeRetries"], {})

    def test_malformed_records_are_dropped(self):
        behind = {"by": 3, "since": "2026-12-21T10:00:00Z", "reason": "local changes"}
        for bad in ("x", [], 5, {}, dict(behind, by=-1), dict(behind, by=True),
                    dict(behind, by="3"), dict(behind, since=None), dict(behind, reason=5),
                    {"by": 3, "since": "t"}):
            with self.subTest(bad=bad):
                self.assertIsNone(self.put(mainBehind=bad)["mainBehind"])
        for bad in ("x", [], 5, {}, {"reason": "network"}, {"since": "t"},
                    {"reason": 5, "since": "t"}, {"reason": "network", "since": None}):
            with self.subTest(bad=bad):
                self.assertIsNone(self.put(mergeError=bad)["mergeError"])

    def test_the_stages_set_aside(self):
        self.assertEqual(store.EMPTY_STATE["notNow"], {})
        good = {"check": "fetch", "detail": "no remote", "since": "2026-12-21T10:00:00Z",
                "item": "BL-001"}
        self.assertEqual(self.put(notNow={"build": good})["notNow"], {"build": good})
        for bad in ("x", [], 5, None):
            with self.subTest(bad=bad):
                self.assertEqual(self.put(notNow=bad)["notNow"], {})
        kept = self.put(notNow={"build": good, "verify": "x", "merge": {"check": "x"},
                                "docs": {"check": 1, "detail": "d"}})["notNow"]
        self.assertEqual(kept, {"build": good})


class WorkFolderTest(_Project):
    def environ(self, **values):
        env = {k: v for k, v in os.environ.items()
               if k not in (store.WORK_ENV, store.NO_REAL_RUNS_ENV)}
        env.update({k: v for k, v in values.items() if v is not None})
        return mock.patch.dict(os.environ, env, clear=True)

    def test_the_variable(self):
        self.assertEqual(store.WORK_ENV, "BACKLOG_FACTORY_WORK_DIR")

    def test_work_dir_follows_the_variable(self):
        work = Path(self._dir.name).resolve() / "work"
        home = Path(self._dir.name).resolve() / "home"
        with self.environ(BACKLOG_FACTORY_WORK_DIR=str(work), **home_env(home)):
            self.assertEqual(store.work_dir(), work)
        with self.environ(**home_env(home)):
            self.assertEqual(store.work_dir(), home / ".product-backlog-factory" / "work")

    def test_work_escaped_in_each_combination(self):
        work = str(Path(self._dir.name).resolve() / "work")
        for guard, folder, escaped in ((None, None, False), (None, work, False),
                                       ("1", None, True), ("1", work, False)):
            with self.subTest(guard=guard, folder=folder):
                with self.environ(BACKLOG_FACTORY_NO_REAL_RUNS=guard,
                                  BACKLOG_FACTORY_WORK_DIR=folder):
                    self.assertIs(store.work_escaped(), escaped)

    def test_item_work_dir(self):
        work = Path(self._dir.name).resolve() / "work"
        with self.environ(BACKLOG_FACTORY_WORK_DIR=str(work)):
            self.assertEqual(store.item_work_dir(self.path, "BL-007"),
                             work / store.project_key(self.path) / "BL-007")
            for bad in ("../x", "BL-007/..", "BL-7", "bl-007", "", "BL-007\n", None, 7,
                        "/BL-007"):
                with self.subTest(bad=bad):
                    with self.assertRaises(ValueError):
                        store.item_work_dir(self.path, bad)


class TmpFolderTest(_Project):
    def environ(self, **values):
        env = {k: v for k, v in os.environ.items()
               if k not in (store.TMP_ENV, store.NO_REAL_RUNS_ENV)}
        env.update({k: v for k, v in values.items() if v is not None})
        return mock.patch.dict(os.environ, env, clear=True)

    def test_the_variable(self):
        self.assertEqual(store.TMP_ENV, "BACKLOG_FACTORY_TMP_DIR")

    @requires_unix("the account's number")
    def test_tmp_root_follows_the_variable(self):
        tmp = Path(self._dir.name).resolve() / "t"
        with self.environ(BACKLOG_FACTORY_TMP_DIR=str(tmp)):
            self.assertEqual(store.tmp_root(), tmp)
        with self.environ():
            self.assertEqual(store.tmp_root(), Path(f"/private/tmp/pbf-{os.getuid()}"))

    def test_tmp_escaped_in_each_combination(self):
        tmp = str(Path(self._dir.name).resolve() / "t")
        for guard, folder, escaped in ((None, None, False), (None, tmp, False),
                                       ("1", None, True), ("1", tmp, False)):
            with self.subTest(guard=guard, folder=folder):
                with self.environ(BACKLOG_FACTORY_NO_REAL_RUNS=guard,
                                  BACKLOG_FACTORY_TMP_DIR=folder):
                    self.assertIs(store.tmp_escaped(), escaped)

    def test_item_tmp_dir(self):
        tmp = Path(self._dir.name).resolve() / "t"
        with self.environ(BACKLOG_FACTORY_TMP_DIR=str(tmp)):
            got = store.item_tmp_dir(self.path, "BL-007")
            self.assertEqual(got.parent, tmp)
            self.assertRegex(got.name, r"^[0-9a-f]{12}$")
            self.assertEqual(store.item_tmp_dir(self.path, "BL-007"), got)
            self.assertNotEqual(store.item_tmp_dir(self.path, "BL-008"), got)
            self.assertNotEqual(store.item_tmp_dir(self.dir / "other.json", "BL-007"), got)
            for bad in ("../x", "BL-7", "", None):
                with self.subTest(bad=bad):
                    with self.assertRaises(ValueError):
                        store.item_tmp_dir(self.path, bad)

    @support.requires_unix("a unix socket's path")
    def test_the_production_path_is_short(self):
        with self.environ(), mock.patch.object(store, "project_key", return_value="f" * 64):
            self.assertLessEqual(len(str(store.item_tmp_dir(self.path, "BL-9999"))), 40)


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
        with mock.patch.dict(os.environ, {**home_env(self.machine.parent / "home")}):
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
        with mock.patch.object(Path, "read_bytes", side_effect=PermissionError("denied")):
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


class EditorRegistryTest(_Machine):
    """The ports editors note in <machine dir>/editors, which the command
    sandbox closes (factory_exec.profile)."""

    def test_the_default_alone_with_no_folder(self):
        self.assertEqual(store.EDITOR_PORT, 8765)
        self.assertFalse((self.machine / "editors").exists())
        self.assertEqual(store.editor_ports(), [8765])

    @requires_unix("no sandbox reads the editors' notes on Windows")
    def test_register_and_unregister(self):
        self.assertTrue(store.register_editor(9100))
        self.assertEqual((self.machine / "editors" / "9100").read_text(), f"{os.getpid()}\n")
        self.assertTrue(store.register_editor(80))
        self.assertTrue(store.register_editor(8765))
        self.assertEqual(store.editor_ports(), [80, 8765, 9100])
        self.assertEqual(sorted(os.listdir(self.machine / "editors")), ["80", "8765", "9100"])
        self.assertTrue(store.unregister_editor(9100))
        self.assertFalse(store.unregister_editor(9100))     # gone already
        self.assertEqual(store.editor_ports(), [80, 8765])

    def test_a_port_that_is_not_one_is_refused(self):
        for port in (0, 65536, -1, "9100", 9100.0, True, None):
            with self.subTest(port=port):
                self.assertFalse(store.register_editor(port))
                self.assertFalse(store.unregister_editor(port))
        self.assertFalse((self.machine / "editors").exists())

    def test_a_name_that_is_not_a_port_is_ignored(self):
        folder = self.machine / "editors"
        folder.mkdir(parents=True)
        for name in ("9100", "abc", "0", "65536", "99999", "-5", "+80", "080", "80.5",
                     ".9200.1.tmp", "\u0663", "1e3", " 81"):
            (folder / name).write_text("1")
        (folder / "9300").mkdir()                   # a folder by a port's name still counts
        self.assertEqual(store.editor_ports(), [8765, 9100, 9300])

    def test_more_than_1024_entries_means_the_ports_are_unknown(self):
        folder = self.machine / "editors"
        folder.mkdir(parents=True)
        self.assertEqual(store.EDITORS_MAX, 1024)
        for port in range(20000, 21024):
            (folder / str(port)).write_text("1")
        self.assertEqual(store.editor_ports(), [8765] + list(range(20000, 21024)))
        (folder / "junk").write_text("1")          # any entry counts toward the cap
        self.assertIsNone(store.editor_ports())

    def test_a_folder_that_cannot_be_listed_means_the_ports_are_unknown(self):
        self.machine.mkdir(parents=True)
        (self.machine / "editors").write_text("not a folder")
        self.assertIsNone(store.editor_ports())
        self.assertFalse(store.register_editor(9100))   # the write fails: False, no raise
        self.assertFalse(store.unregister_editor(9100))
        (self.machine / "editors").unlink()
        (self.machine / "editors").mkdir()
        with mock.patch.object(os, "listdir", side_effect=PermissionError("no")):
            self.assertIsNone(store.editor_ports())

    def test_a_missing_folder_is_no_editor_noted(self):
        self.assertFalse(self.machine.exists())
        self.assertEqual(store.editor_ports(), [8765])
        self.machine.mkdir()
        self.assertEqual(store.editor_ports(), [8765])

    def test_a_machine_folder_that_cannot_be_named_raises_nothing(self):
        for error in (RuntimeError("no home"), KeyError("HOME"), ValueError("null byte")):
            with self.subTest(error=error), \
                    mock.patch.object(store, "machine_dir", side_effect=error):
                self.assertFalse(store.register_editor(9100))
                self.assertFalse(store.unregister_editor(9100))
                self.assertIsNone(store.editor_ports())
        with mock.patch.object(Path, "mkdir", side_effect=ValueError("bad path")):
            self.assertFalse(store.register_editor(9100))

    def dead_pid(self):
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait()                                # reaped: the pid is certainly free
        return child.pid

    @requires_unix("no sandbox reads the editors' notes on Windows")
    def test_register_prunes_the_notes_of_editors_that_are_gone(self):
        folder = self.machine / "editors"
        folder.mkdir(parents=True)
        dead = self.dead_pid()
        (folder / "9001").write_text(f"{dead}\n")            # gone: pruned
        (folder / "9002").write_text(f"{os.getpid()}\n")     # alive: kept
        (folder / "9003").write_text("not a pid\n")          # unreadable as a pid: kept
        (folder / "9004").write_text("0\n")                  # never os.kill(0, 0): kept
        (folder / "9005").write_text("1\n")                  # launchd, refused: kept
        (folder / "9006").mkdir()                            # cannot be read: kept
        (folder / "notes").write_text(f"{dead}\n")           # not a port's name: kept
        self.assertEqual(store.editor_ports(), [8765, 9001, 9002, 9003, 9004, 9005, 9006])
        self.assertTrue(store.register_editor(9100))
        self.assertEqual(sorted(os.listdir(folder)),
                         ["9002", "9003", "9004", "9005", "9006", "9100", "notes"])

    def test_neither_editor_ports_nor_unregister_prunes(self):
        folder = self.machine / "editors"
        folder.mkdir(parents=True)
        (folder / "9001").write_text(f"{self.dead_pid()}\n")
        self.assertEqual(store.editor_ports(), [8765, 9001])
        self.assertFalse(store.unregister_editor(9100))
        self.assertTrue((folder / "9001").exists())

    def hold_folder_lock(self):
        import fcntl
        folder = self.machine / "editors"
        folder.mkdir(parents=True, exist_ok=True)
        fd = os.open(folder, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        return fd

    @requires_unix("flock")
    def test_prune_and_write_wait_for_another_editors_registration(self):
        # Final review: one editor's prune read a dead pid, a second editor
        # then wrote its own note on that port, and the first removed it.
        # The folder's flock is held across the prune and the write.
        import fcntl
        import threading
        folder = self.machine / "editors"
        folder.mkdir(parents=True)
        (folder / "9001").write_text(f"{self.dead_pid()}\n")
        fd = self.hold_folder_lock()
        done = []
        worker = threading.Thread(target=lambda: done.append(store.register_editor(9100)))
        worker.start()
        worker.join(0.4)
        self.assertEqual(done, [])                      # waiting on the lock
        self.assertEqual(sorted(os.listdir(folder)), ["9001"])
        fcntl.flock(fd, fcntl.LOCK_UN)
        worker.join(10)
        self.assertEqual(done, [True])
        self.assertEqual(sorted(os.listdir(folder)), ["9100"])

    @requires_unix("flock")
    def test_a_lock_held_too_long_still_notes_the_port_without_pruning(self):
        folder = self.machine / "editors"
        folder.mkdir(parents=True)
        (folder / "9001").write_text(f"{self.dead_pid()}\n")
        self.hold_folder_lock()
        with mock.patch.object(store, "EDITORS_LOCK_SECONDS", 0.2):
            self.assertTrue(store.register_editor(9100))
        self.assertEqual(sorted(os.listdir(folder)), ["9001", "9100"])

    @requires_unix("no sandbox reads the editors' notes on Windows")
    def test_a_prune_that_fails_does_not_stop_the_note(self):
        with mock.patch.object(store, "_prune_editors", side_effect=RuntimeError("odd")):
            self.assertTrue(store.register_editor(9100))
        self.assertTrue((self.machine / "editors" / "9100").exists())


class EditorRegistryEscapeTest(_Project):
    """A test process that names no machine folder neither writes nor reads
    the real editors folder."""

    def setUp(self):
        super().setUp()
        self.home = Path(self._dir.name).resolve() / "home"
        self.folder = self.home / ".claude" / "product-backlog-factory" / "editors"
        self.folder.mkdir(parents=True)
        (self.folder / "9400").write_text("1")

    def test_under_the_guard_nothing_is_written_or_read(self):
        env = {k: v for k, v in os.environ.items() if k != store.MACHINE_ENV}
        env.update(home_env(self.home))
        env[store.NO_REAL_RUNS_ENV] = "1"
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertTrue(store.machine_escaped())
            self.assertFalse(store.register_editor(9100))
            self.assertFalse(store.unregister_editor(9400))
            self.assertEqual(store.editor_ports(), [8765])
        self.assertEqual(sorted(os.listdir(self.folder)), ["9400"])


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
        env.update(home_env(self.home))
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
        with mock.patch.object(compat, "try_lock",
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


class AutonomySwitchesTest(unittest.TestCase):
    """merge_level and factory_settles: anything unclear is the side on which
    nothing changes."""

    def test_what_they_read(self):
        self.assertEqual(store.merge_level(store.DEFAULT_CONFIG), "kinds")
        self.assertIs(store.factory_settles(store.DEFAULT_CONFIG), False)
        for level in core.RISK_LEVELS:
            self.assertEqual(store.merge_level({"merge": {"upTo": level}}), level)
        self.assertIs(store.factory_settles({"decisions": {"settledBy": "factory"}}), True)

    def test_anything_unclear_changes_nothing(self):
        for cfg in (None, [], {}, {"merge": 5, "decisions": 5}, {"merge": {}, "decisions": {}},
                    {"merge": {"upTo": ["high"]}, "decisions": {"settledBy": True}},
                    {"merge": {"upTo": "all"}, "decisions": {"settledBy": "me"}}):
            with self.subTest(cfg=cfg):
                self.assertEqual(store.merge_level(cfg), "kinds")
                self.assertIs(store.factory_settles(cfg), False)


if __name__ == "__main__":
    unittest.main()
