"""factory_settings: the topics and words of the settings tab, what the tab is
sent, and saving only what changed. The page's own helpers (editor.html) run
through node beside the validator, so the two cannot come to disagree."""
import copy
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
import factory_asks as asks  # noqa: E402
import factory_doors as doors  # noqa: E402
import factory_settings as settings  # noqa: E402
import factory_store as store  # noqa: E402
import factory_telegram as telegram  # noqa: E402
from support import requires_node, run_tab  # noqa: E402

LEVELS = "stages.build.byComplexity"


def leaves(value, path=()):
    """Every path of the defaults that holds no further object."""
    if isinstance(value, dict) and value:
        return [leaf for key in value for leaf in leaves(value[key], path + (key,))]
    return [path]


def at(cfg, path):
    for key in path:
        cfg = cfg[key]
    return cfg


def put(cfg, path, value):
    at(cfg, path[:-1])[path[-1]] = value


def roomy():
    """The defaults, with what one setting's limit depends on out of the way."""
    cfg = copy.deepcopy(store.DEFAULT_CONFIG)
    cfg["log"] = {"compressAfterMonths": 1, "deleteAfterMonths": 240}
    return cfg


def numbers():
    """(name, limit, put into a config) for every number the tab can change."""
    found = []
    for _topic, setting in settings.every():
        path = tuple(setting["path"])
        if setting["control"] == "number":
            found.append((settings.key(setting), setting,
                          lambda cfg, v, path=path: put(cfg, path, v)))
        elif setting["control"] == "levels":
            for row, _name in setting["rows"]:
                for column in setting["columns"]:
                    if column["control"] == "number":
                        found.append((f"{row}.{column['key']}", column,
                                      lambda cfg, v, p=path + (row, column["key"]): put(cfg, p, v)))
        elif setting["control"] == "commands":
            found.append((settings.key(setting), setting["limit"], lambda cfg, v, path=path: put(
                cfg, path, [{"name": "a", "run": "true", "timeoutSeconds": v}])))
        elif setting["control"] == "pairs":
            found.append((settings.key(setting), setting["limit"], lambda cfg, v, s=setting: put(
                cfg, tuple(s["path"]), {s["options"][0][0]: v})))
    return found


class TopicsTest(unittest.TestCase):
    def test_every_setting_of_the_file_is_in_the_tab_once(self):
        paths = [tuple(s["path"]) for _topic, s in settings.every()]
        self.assertEqual(len(paths), len(set(paths)))
        for leaf in leaves(store.DEFAULT_CONFIG):
            over = [p for p in paths if leaf[:len(p)] == p]
            self.assertEqual(len(over), 0 if leaf == ("version",) else 1, leaf)

    def test_no_setting_is_made_up(self):
        for _topic, setting in settings.every():
            at(store.DEFAULT_CONFIG, setting["path"])       # raises when it is not there

    def test_the_table_of_sizes_has_every_part_of_every_size(self):
        table = [s for _t, s in settings.every() if settings.key(s) == LEVELS][0]
        self.assertEqual([r[0] for r in table["rows"]], list(core.COMPLEXITIES))
        for level in core.COMPLEXITIES:
            self.assertEqual({c["key"] for c in table["columns"]},
                             set(at(store.DEFAULT_CONFIG, table["path"])[level]))

    def test_topic_ids_are_unique_and_what_they_follow_is_there(self):
        topics = settings.topics()
        ids = [t["id"] for t in topics]
        self.assertEqual(len(ids), len(set(ids)))
        for topic in topics:
            if "follows" in topic:
                self.assertIn(topic["follows"], ids)
                self.assertNotIn("mode", topic)
        for name, stage in store.FOLLOWS.items():
            if name in ids:
                self.assertEqual([t for t in topics if t["id"] == name][0]["follows"], stage)

    def test_every_limit_is_the_validators(self):
        for name, limit, change in numbers():
            step = 1 if limit["whole"] else 0.01
            with self.subTest(setting=name):
                for value, fine in ((limit["min"], True), (limit["max"], True),
                                    (limit["min"] - step, False),
                                    (None if limit["max"] is None else limit["max"] + step, False)):
                    if value is None:
                        continue
                    cfg = roomy()
                    change(cfg, value)
                    self.assertEqual(store.validate_config(cfg) == [], fine, value)

    def test_every_choice_passes_the_validator_and_none_is_missing(self):
        for _topic, setting in settings.every():
            parts = [(tuple(setting["path"]), setting)] if setting["control"] in (
                "switch", "choice") else []
            if setting["control"] == "levels":
                parts = [(tuple(setting["path"]) + (row, c["key"]), c) for row, _n in setting["rows"]
                         for c in setting["columns"] if c["control"] == "choice"]
            for path, part in parts:
                values = [o[0] for o in part["options"]]
                self.assertIn(at(store.DEFAULT_CONFIG, path), values)
                for value in values:
                    cfg = roomy()
                    put(cfg, path, value)
                    self.assertEqual(store.validate_config(cfg), [], (path, value))
        by_key = {settings.key(s): s for _t, s in settings.every()}
        for key, known in (("stages.groom.model", store.MODEL_ALIASES),
                           ("merge.upTo", ("kinds",) + tuple(core.RISK_LEVELS)),
                           ("decisions.settledBy", store.SETTLERS),
                           ("merge.method", store.MERGE_METHODS), ("git.sync", store.SYNC_MODES),
                           ("stages.groom.mode", store.MODES),
                           ("stages.wireframe.mode", store.DRAWING_MODES),
                           ("stages.build.instructions", store.INSTRUCTION_MODES),
                           ("notify.detail", store.DETAIL_LEVELS)):
            self.assertEqual({o[0] for o in by_key[key]["options"]}, set(known), key)


class WordsTest(unittest.TestCase):
    def texts(self):
        """(where, text, whether it is a sentence) of every word the tab is sent."""
        for group in settings.GROUPS:
            yield "group", group["name"], False
        for topic in settings.topics():
            yield topic["id"], topic["name"], False
            yield topic["id"], topic["sum"], True
        for topic, setting in settings.every():
            where = settings.key(setting)
            yield where, setting["label"], False
            if setting is not settings.MASTER and not where.endswith(".mode") or "help" in setting:
                yield where, setting["help"], True
            for option in setting.get("options", []):
                yield where, option[1], False
                if len(option) > 2:
                    yield where, option[2], True
            for part in ("add", "empty", "sub", "unit"):
                if setting.get(part):
                    yield where, setting[part], False
        for name, title in settings.SUBJECTS.items():
            yield name, title, False
        for key, text in settings.PLAIN.items():
            yield key, text, True
        for part in ("label", "help", "said", "done"):
            yield "hands-free", settings.HANDS_FREE[part], part != "label"

    def test_none_uses_a_word_of_the_factorys_own(self):
        for where, text, _sentence in self.texts():
            for word in asks.FACTORY_WORDS:
                self.assertIsNone(re.search(r"\b" + re.escape(word.strip()) + r"(e?s)?\b",
                                            text.lower()), (where, text, word))
            self.assertNotIn("\u2014", text)

    def test_every_help_is_a_sentence(self):
        for where, text, sentence in self.texts():
            self.assertTrue(text.strip(), where)
            if sentence:
                self.assertTrue(text.endswith("."), (where, text))

    def test_two_settings_of_one_topic_can_be_told_apart(self):
        for topic in settings.topics():
            names = [(s["label"], s.get("sub")) for s in topic["settings"]]
            self.assertEqual(len(names), len(set(names)), topic["id"])

    def test_every_built_in_subject_has_a_title(self):
        self.assertEqual(set(settings.SUBJECTS), {d["name"] for d in doors.DEFAULT_DOORS})


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        root = Path(self.dir.name).resolve()
        self.path = root / "a project" / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        patch = mock.patch.dict(os.environ, {"BACKLOG_FACTORY_MACHINE_DIR": str(root / "machine")})
        patch.start()
        self.addCleanup(patch.stop)

    def cfg(self):
        return store.load_config(self.path)

    def save(self, **parts):
        cfg = self.cfg()
        for key, value in parts.items():
            cfg[key] = value
        store.save_config(self.path, cfg)

    def apply(self, *changes):
        return settings.apply(self.path, [{"path": path.split("."), "was": was, "to": to}
                                          for path, was, to in changes])


class ShownTest(Case):
    def test_without_a_file_it_is_the_defaults(self):
        seen = settings.shown(self.path)
        self.assertEqual(seen["config"], store.DEFAULT_CONFIG)
        self.assertEqual(seen["defaults"], store.DEFAULT_CONFIG)
        self.assertIsNone(seen["problem"])
        self.assertEqual(seen["file"], str(store.config_path(self.path)))
        self.assertIn("America/New_York", seen["zones"])
        self.assertEqual(seen["zones"], sorted(seen["zones"]))
        json.dumps(seen)

    def test_it_writes_nothing(self):
        settings.shown(self.path)
        self.assertFalse(store.config_path(self.path).exists())

    def test_the_command_that_installs_the_job_can_be_pasted(self):
        command = settings.shown(self.path)["install"]
        self.assertTrue(command.endswith(f"factory launchd '{self.path}' install"), command)
        self.assertTrue(command.startswith("python3 "), command)

    def test_a_file_that_cannot_be_read_says_how_to_repair_it(self):
        store.ensure_dir(self.path)
        for text in ("{not json", '{"version": 2}', "[]"):
            store.config_path(self.path).write_text(text)
            seen = settings.shown(self.path)
            self.assertEqual(set(seen), {"file", "problem"})
            self.assertTrue(seen["problem"]["text"])
            self.assertIn(f"factory config '{self.path}' --set ", seen["problem"]["command"])
        store.config_path(self.path).write_bytes(b"\xff\xfe")
        self.assertIn("UTF-8", settings.shown(self.path)["problem"]["text"])

    def test_the_built_in_subjects_are_the_ones_in_force(self):
        def agent(seen):
            return [s for s in seen["subjects"] if s["name"] == "agent-settings"][0]
        self.assertIn("claude.md", agent(settings.shown(self.path))["words"])
        cfg = self.cfg()
        cfg["stages"]["build"]["instructions"] = "edit"
        cfg["oneWayDoors"] = [{"name": "agent-settings", "words": ["x"], "paths": []}]
        store.save_config(self.path, cfg)
        seen = agent(settings.shown(self.path))
        self.assertNotIn("claude.md", seen["words"])
        self.assertIn("hook", seen["words"])            # the built-in one, not the project's
        self.assertEqual(seen["title"], settings.SUBJECTS["agent-settings"])

    def note(self, topic):
        return [t for g in settings.shown(self.path)["groups"] for t in g["topics"]
                if t["id"] == topic][0].get("note")

    def test_the_telegram_topic_says_whether_a_bot_is_set_up(self):
        self.assertIn("No bot is set up", self.note("telegram"))
        topic = next(t for g in settings.shown(self.path)["groups"] for t in g["topics"]
                     if t["id"] == "telegram")
        self.assertTrue(topic["command"].endswith(f"factory telegram '{self.path}' setup"))
        secret = {"token": "123:very-secret", "senderId": 42, "chatId": 43,
                  "botUsername": "a_bot"}
        with mock.patch.object(telegram, "load_secret", return_value=secret):
            self.assertIn("@a_bot", self.note("telegram"))
            sent = json.dumps(settings.shown(self.path))
        self.assertNotIn("very-secret", sent)

    def test_the_words_sent_are_a_copy(self):
        settings.shown(self.path)["groups"][0]["topics"][0]["name"] = "changed"
        self.assertNotEqual(settings.shown(self.path)["groups"][0]["topics"][0]["name"], "changed")


class HandsFreeTest(Case):
    def wanted(self):
        return {tuple(c["path"]): c["to"] for c in settings.shown(self.path)["handsFree"]["changes"]}

    def test_it_fills_in_every_step_and_leaves_the_factorys_switch_alone(self):
        wanted = self.wanted()
        self.assertNotIn(("enabled",), wanted)
        self.assertEqual(wanted.pop(("merge", "upTo")), "high")
        self.assertEqual(wanted.pop(("decisions", "settledBy")), "factory")
        self.assertEqual(wanted.pop(("stages", "wireframe", "mode")), "off")
        modes = {name for name, stage in store.DEFAULT_CONFIG["stages"].items() if "mode" in stage}
        self.assertEqual(wanted, {("stages", name, "mode"): "on"
                                  for name in modes - {"wireframe", "note"}})

    def test_what_it_fills_in_is_a_project_that_asks_nothing(self):
        cfg = self.cfg()
        cfg["stages"]["verify"]["commands"] = [{"name": "a", "run": "true", "timeoutSeconds": 60}]
        for path, to in self.wanted().items():
            put(cfg, path, to)
        self.assertEqual(store.validate_config(cfg), [])
        self.assertTrue(store.factory_settles(cfg, "groom") and store.factory_settles(cfg, "questions"))
        self.assertEqual(store.merge_level(cfg), "high")

    def test_every_change_is_a_setting_with_that_choice(self):
        by_path = {tuple(s["path"]): s for _t, s in settings.every()}
        for path, to in self.wanted().items():
            self.assertIn(to, [o[0] for o in by_path[path]["options"]], path)


class ApplyTest(Case):
    def test_one_change(self):
        self.assertTrue(self.apply(("stages.select.perDay", 3, 4)))
        want = copy.deepcopy(store.DEFAULT_CONFIG)
        want["stages"]["select"]["perDay"] = 4
        self.assertEqual(self.cfg(), want)

    def test_several_are_written_once(self):
        with mock.patch.object(store, "write_json", side_effect=store.write_json) as write:
            self.apply(("enabled", False, True), ("git.branch", "main", "trunk"),
                       ("stages.groom.maxBudgetUsd", 2, 2.5))
        self.assertEqual([c.args[0].name for c in write.call_args_list], ["config.json"])
        self.assertTrue(self.cfg()["enabled"])
        self.assertEqual(self.cfg()["git"]["branch"], "trunk")
        self.assertEqual(self.cfg()["stages"]["groom"]["maxBudgetUsd"], 2.5)

    def test_no_change_writes_nothing(self):
        self.assertFalse(self.apply(("tickMinutes", 10, 10)))
        self.assertFalse(store.config_path(self.path).exists())

    def test_a_value_changed_elsewhere_is_refused_and_nothing_is_written(self):
        self.save(tickMinutes=20)
        before = store.config_path(self.path).read_bytes()
        with self.assertRaises(settings.Moved) as caught:
            self.apply(("maxAttempts", 2, 3), ("tickMinutes", 10, 5))
        self.assertEqual(caught.exception.keys, ["tickMinutes"])
        self.assertEqual(store.config_path(self.path).read_bytes(), before)

    def test_changed_elsewhere_to_the_same_value_is_no_obstacle(self):
        self.save(tickMinutes=5)
        self.assertTrue(self.apply(("tickMinutes", 10, 5), ("maxAttempts", 2, 3)))
        self.assertEqual((self.cfg()["tickMinutes"], self.cfg()["maxAttempts"]), (5, 3))

    def test_another_setting_changed_elsewhere_is_kept(self):
        self.save(tickMinutes=20)
        self.apply(("maxAttempts", 2, 3))
        self.assertEqual(self.cfg()["tickMinutes"], 20)

    def test_a_whole_float_is_the_number_the_page_was_sent(self):
        self.assertTrue(self.apply(("stages.groom.maxBudgetUsd", 2, 3)))     # the default is 2.0

    def test_true_is_not_one(self):
        self.save(enabled=True)
        with self.assertRaises(settings.Moved):
            self.apply(("enabled", 1, False))

    def test_what_is_no_setting_is_refused(self):
        for path in ("version", "stages", "stages.build", "stages.build.byComplexity.simple",
                     "stages.nothing.mode", "governor.share", "x"):
            with self.assertRaisesRegex(core.BacklogError, "is not a setting"):
                self.apply((path, 1, 2))
        self.assertFalse(store.config_path(self.path).exists())

    def test_a_request_of_the_wrong_shape_is_refused(self):
        good = {"path": ["tickMinutes"], "was": 10, "to": 5}
        for changes in (None, {}, [], "x", [1], [{}], [dict(good, more=1)],
                        [{"path": ["tickMinutes"], "to": 5}], [dict(good, path="tickMinutes")],
                        [dict(good, path=[1])], [dict(good, path=[["a"]])], [good, good]):
            with self.assertRaises(core.BacklogError, msg=repr(changes)):
                settings.apply(self.path, changes)
        self.assertFalse(store.config_path(self.path).exists())

    def refused(self, *changes):
        before = self.cfg()
        with self.assertRaises(settings.Refused) as caught:
            self.apply(*changes)
        self.assertEqual(self.cfg(), before)
        self.assertTrue(str(caught.exception))
        return caught.exception.problems

    def test_a_refused_value_names_its_setting(self):
        self.assertEqual(self.refused(("maxAttempts", 2, 3), ("stages.select.perDay", 3, 99)),
                         [{"key": "stages.select.perDay",
                           "text": "Must be a whole number from 0 to 50."}])

    def test_a_refused_part_of_a_list_names_its_line(self):
        run = {"name": "Bad Name", "run": "true", "timeoutSeconds": 60}
        problem, = self.refused(("stages.verify.commands", [], [dict(run, name="ok"), run]))
        self.assertEqual(problem["key"], "stages.verify.commands")
        self.assertIn("Line 2, name", problem["text"])
        problem, = self.refused(("blackout", [], [
            {"days": [], "start": "09:00", "end": "17:00", "tz": "UTC"}]))
        self.assertEqual(problem["key"], "blackout")
        self.assertIn("Line 1, days", problem["text"])

    def test_a_refused_kind_of_digits_is_named_as_it_is(self):
        old = store.DEFAULT_CONFIG["merge"]["classes"]
        problem, = self.refused(("merge.classes", old, {**old, "2024": ["x" * 5000]}))
        self.assertTrue(problem["text"].startswith("2024: "), problem["text"])

    def test_a_refused_size_names_the_size(self):
        levels = copy.deepcopy(at(store.DEFAULT_CONFIG, LEVELS.split(".")))
        now = copy.deepcopy(levels)
        now["moderate"]["maxTurns"] = 0
        problem, = self.refused((LEVELS, levels, now))
        self.assertEqual(problem["key"], LEVELS)
        self.assertIn("Medium", problem["text"])

    def test_two_settings_that_do_not_fit_are_both_named(self):
        problems = self.refused(("log.compressAfterMonths", 3, 24))
        self.assertEqual([p["key"] for p in problems], ["log.compressAfterMonths"])
        self.assertEqual(problems[0]["text"], settings.PLAIN["log"])

    def test_no_refusal_speaks_the_factorys_own_words(self):
        for change in (("merge.classes", {"docs": ["docs/**", "README.md", "CHANGELOG.md"]},
                        {"Bad Name": []}),
                       ("merge.auto", ["docs", "tests"], ["none"]),
                       ("oneWayDoors", [], [{"name": "", "words": [], "paths": []}]),
                       ("oneWayDoors", [], [{"name": "a", "words": ["x" * 201], "paths": []}]),
                       ("oneWayDoors", [], [{"name": "a", "words": [], "paths": []}] * 51),
                       ("workspace.read", [], ["/etc"]),
                       ("stages.select.exclude", [], ["nope"])):
            for problem in self.refused(change):
                self.assertIsNotNone(problem["key"], problem)
                for word in asks.FACTORY_WORDS:
                    self.assertIsNone(re.search(r"\b" + re.escape(word.strip()) + r"(e?s)?\b",
                                                problem["text"].lower()), problem)

    def test_a_kind_of_change_renamed_with_its_place_among_the_merged_ones(self):
        old = store.DEFAULT_CONFIG["merge"]
        classes = ("merge.classes", old["classes"], {"papers": old["classes"]["docs"]})
        self.assertEqual({p["key"] for p in self.refused(classes)}, {"merge.auto"})
        self.apply(classes, ("merge.auto", old["auto"], ["papers", "tests"]))
        self.assertEqual(self.cfg()["merge"]["auto"], ["papers", "tests"])

    def test_a_built_in_subject_copied_and_given_back(self):
        built_in = settings.shown(self.path)["subjects"][3]
        mine = {"name": built_in["name"], "words": ["coins"], "paths": built_in["paths"]}
        self.apply(("oneWayDoors", [], [mine]))
        self.assertEqual([d for d in doors.active(self.cfg()) if d["name"] == mine["name"]], [mine])
        self.apply(("oneWayDoors", [mine], []))
        self.assertEqual(doors.active(self.cfg()), doors.active(store.DEFAULT_CONFIG))

    def test_an_unreadable_file_is_not_written_over(self):
        store.ensure_dir(self.path)
        store.config_path(self.path).write_text("{not json")
        with self.assertRaisesRegex(core.BacklogError, "not valid JSON"):
            self.apply(("tickMinutes", 10, 5))
        self.assertEqual(store.config_path(self.path).read_text(), "{not json")

    def test_it_takes_no_lock(self):
        with core.write_lock(self.path):
            self.apply(("tickMinutes", 10, 5))


@requires_node
class PageTest(unittest.TestCase):
    def test_the_page_takes_the_numbers_the_validator_takes(self):
        cases, want = [], []
        for name, limit, change in numbers():
            step = 1 if limit["whole"] else 0.01
            values = [limit["min"], limit["min"] - step, limit["min"] + step]
            if limit["max"] is not None:
                values += [limit["max"], limit["max"] + step]
            for value in values:
                cfg = roomy()
                change(cfg, value)
                # As typed: the page shows minutes where the file has seconds.
                typed = value / limit["scale"]
                cases.append({"limit": limit, "text": f"{typed:.6f}"})
                want.append((name, value, store.validate_config(cfg) == []))
        got = run_tab(["fsNumber"], "fsNumber(c.limit, c.text)", cases)
        for (name, value, fine), answer in zip(want, got):
            with self.subTest(setting=name, value=value):
                self.assertEqual("value" in answer, fine, answer)
                if fine:
                    self.assertAlmostEqual(answer["value"], value)

    def test_what_a_field_shows_comes_back_as_the_same_number(self):
        cases = [{"limit": limit, "value": value} for _n, limit, _c in numbers()
                 for value in (limit["min"], limit["max"] or 7,
                               min(limit["min"] * 7, limit["max"] or 7))]
        got = run_tab(["fsNumber", "fsNumberText"],
                      "fsNumber(c.limit, fsNumberText(c.limit, c.value))", cases)
        for case, answer in zip(cases, got):
            self.assertAlmostEqual(answer.get("value", -1), case["value"], msg=str(case))


if __name__ == "__main__":
    unittest.main()
