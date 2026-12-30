"""Items marked manual only (`manualOnly`): a person builds them and the
factory leaves them alone. The record, where it is set, what the selection and
the tick do with it, and Remove. No model, no network, no real folder."""
import contextlib
import copy
import io
import json
import os
import shlex
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

os.environ["BACKLOG_FACTORY_NO_REAL_RUNS"] = "1"        # before the factory is imported

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))     # support

import backlog  # noqa: E402
import core  # noqa: E402
import factory  # noqa: E402
import factory_events as events  # noqa: E402
import factory_intake as intake  # noqa: E402
import factory_merge  # noqa: E402
import factory_store as store  # noqa: E402
import server  # noqa: E402
from support import temporary_work_dir  # noqa: E402
import support  # noqa: E402

NOW = datetime(2026, 12, 29, 9, 0, tzinfo=timezone.utc)
AT = store.iso(NOW)
PR = {"number": 3, "url": "https://github.com/o/r/pull/3", "branch": "factory/BL-001-x",
      "head": "a" * 40, "base": "main", "state": "open", "who": "factory", "why": [],
      "since": AT}
GROOM = {"at": AT, "run": "r", "verdict": "stands", "summary": "s"}


class RecordTest(unittest.TestCase):
    def data(self, **kw):
        data = {"schemaVersion": 1, "items": []}
        core.add_item(data, name="x", **kw)
        return data

    def test_the_default_is_open_to_the_factory_and_moves_no_file(self):
        data = self.data()
        self.assertNotIn("manualOnly", data["items"][0])
        core.edit_item(data, "BL-001", manual_only=False)
        self.assertNotIn("manualOnly", data["items"][0])
        self.assertEqual(data["schemaVersion"], 1)

    def test_set_and_clear(self):
        for data in (self.data(manual_only=True), self.data()):
            core.edit_item(data, "BL-001", manual_only=True)
            self.assertIs(data["items"][0]["manualOnly"], True)
            self.assertEqual(data["schemaVersion"], core.MANUAL_SCHEMA_VERSION)
            core.edit_item(data, "BL-001", name="y")
            self.assertTrue(core.is_manual(data["items"][0]))       # another edit keeps it
            core.edit_item(data, "BL-001", manual_only=False)
            self.assertFalse(core.is_manual(data["items"][0]))
            self.assertEqual(data["schemaVersion"], core.MANUAL_SCHEMA_VERSION)
            self.assertEqual(core.validate(data), [])

    def test_adding_one_moves_the_file(self):
        self.assertEqual(self.data(manual_only=True)["schemaVersion"], 16)

    def test_an_older_file_cannot_hold_it(self):
        data = self.data(manual_only=True)
        for version in core.SCHEMA_VERSIONS[:-1]:
            self.assertIn("schemaVersion: must be 16 when an item has manualOnly",
                          core.validate(dict(data, schemaVersion=version)))

    def test_only_true_is_stored_and_a_refused_value_changes_nothing(self):
        for bad in (None, 0, 1, "yes", [], {}):
            with self.subTest(value=bad):
                data = self.data()
                before = copy.deepcopy(data)
                with self.assertRaisesRegex(core.BacklogError, "manualOnly: must be true"):
                    core.edit_item(data, "BL-001", manual_only=bad)
                with self.assertRaisesRegex(core.BacklogError, "manualOnly: must be true"):
                    core.add_item(data, name="z", manual_only=bad)
                self.assertEqual(data, before)

    def test_a_factory_record_never_lowers_the_version(self):
        data = self.data(manual_only=True)
        core.set_factory(data, "BL-001", {"stage": "groom", "stageSince": AT, "attempts": {}})
        self.assertEqual(data["schemaVersion"], 16)
        self.assertEqual(list(data["items"][0])[-2:], ["manualOnly", "factory"])


class Rows(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name).resolve() / "docs" / "backlog" / "product-backlog.json"
        patcher = mock.patch.dict(os.environ,
                                  {"BACKLOG_FACTORY_MACHINE_DIR": folder.name + "/machine"})
        patcher.start()
        self.addCleanup(patcher.stop)
        temporary_work_dir(self)
        core.init(self.path)
        store.ensure_dir(self.path)

    def add(self, stage=None, manual=False, status="new", name="x", **obj):
        """An item; with both a stage and the flag as a git pull can bring it."""
        data = core.load(self.path)
        new = core.add_item(data, name=name, status=status, manual_only=manual)["id"]
        if stage is not None:
            core.set_factory(data, new, dict({"stage": stage, "stageSince": AT,
                                              "attempts": {}}, **obj))
        core.save(self.path, data)
        return new

    def item(self, item_id="BL-001"):
        return core.get_item(core.load(self.path), item_id)

    def events(self, *types):
        return [e for e in events.recent(self.path, 50) if e["type"] in types]

    def run_(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = backlog.main([str(a) for a in args])
        self.assertEqual(got, code, err.getvalue())
        return out.getvalue(), err.getvalue()


class FactoryTest(Rows):
    def test_it_is_never_selected_until_the_flag_is_cleared(self):
        self.add(manual=True)
        self.add()
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)

        def taken():
            return [i["id"] for i in intake.candidates(core.load(self.path), cfg, NOW.date())]
        self.assertEqual(taken(), ["BL-002"])
        self.run_("edit", self.path, "BL-001", "--no-manual")
        self.assertEqual(taken(), ["BL-001", "BL-002"])

    def test_set_stage_refuses_it_and_names_the_way_out(self):
        self.add(manual=True)
        before = self.path.read_bytes()
        _, err = self.run_("factory", "set-stage", self.path, "BL-001", "groom", code=1)
        self.assertIn("BL-001 is marked manual only", err)
        self.assertIn(f"backlog.py edit {shlex.quote(str(self.path))} BL-001 --no-manual", err)
        self.assertEqual(self.path.read_bytes(), before)

    def test_marking_an_item_takes_it_out_at_any_stage(self):
        for n, stage in enumerate(("groom", "decide", "build", "parked"), 1):
            with self.subTest(stage=stage):
                more = {"parkedFrom": "build", "parkedReason": "x"} if stage == "parked" else {}
                item_id = self.add(stage, groom=GROOM, **more)
                out, _ = self.run_("edit", self.path, item_id, "--manual")
                self.assertEqual(out, f"edited {item_id}\n{item_id} left the factory: "
                                      "you build it now\n")
                row = self.item(item_id)
                self.assertNotIn("factory", row)
                self.assertIs(row["manualOnly"], True)
                self.assertEqual(store.load_groomed(self.path)[item_id]["groom"], GROOM)
                self.assertEqual(len(self.events("left")), n)
        self.assertEqual(self.events("left")[0]["why"], "manual-only")

    def test_an_open_pull_request_stays_and_is_named(self):
        self.add("merge", pr=PR)
        out, _ = self.run_("edit", self.path, "BL-001", "--manual")
        self.assertIn("Its pull request #3 (https://github.com/o/r/pull/3)", out)
        self.assertIn("stays open on GitHub", out)
        self.assertEqual(self.events("pr-left")[0]["number"], 3)

    def test_json_output_is_the_item_alone(self):
        self.add("groom")
        out, err = self.run_("edit", self.path, "BL-001", "--manual", "--json")
        self.assertEqual(json.loads(out), self.item())
        self.assertIn("left the factory", err)

    def test_a_shipped_item_keeps_its_record(self):
        self.add("done", status="shipped")
        self.run_("edit", self.path, "BL-001", "--manual")
        self.assertEqual(self.item()["factory"]["stage"], "done")
        self.assertEqual(intake.settle_manual(self.path, NOW), [])
        # Opened again, it is a person's: it does not go back into the factory.
        self.run_("edit", self.path, "BL-001", "--status", "new")
        self.assertNotIn("factory", self.item())

    def tick(self, prepare=lambda *a: None):
        cfg = store.load_config(self.path)
        cfg.update(enabled=True, probe=dict(cfg["probe"], enabled=False))
        cfg["stages"]["build"]["mode"] = "report"
        store.save_config(self.path, cfg)
        ran = []

        def runner(spec, on_start=None, on_heartbeat=None):
            ran.append(spec)
            return {"exitCode": 0, "timedOut": False, "durationMs": 1,
                    "result": {"structured_output": {}, "is_error": False}}
        handler = {"prepare": prepare, "result": "structured", "input": lambda *a: {},
                   "validate": lambda *a: [], "next": lambda *a: "verify",
                   "spec": lambda *a: {"prompt": "x", "model": "opus", "maxTurns": 1,
                                       "maxBudgetUsd": 1.0, "timeoutSeconds": 60, "tools": "Read",
                                       "jsonSchema": {"type": "object"},
                                       "cwd": str(self.path.parent)}}
        with mock.patch.object(factory, "_commit") as commit:
            factory.tick(self.path, runner=runner, now=NOW, stages={"build": handler}, jobs={})
        return len(ran), [line for call in commit.call_args_list for line in call[0][1]]

    def test_the_tick_takes_out_what_came_with_a_pull_before_it_merges(self):
        self.add("merge", manual=True, pr=PR)
        self.add("build", manual=True)
        seen = []

        def step(path, *a, **kw):
            seen.append([i["id"] for i in core.load(path)["items"] if i.get("factory")])
            return {"events": [], "lines": []}
        with mock.patch.object(factory_merge, "tick_step", step):
            runs, lines = self.tick()
        self.assertEqual((seen, runs), ([[]], 0))
        self.assertEqual(lines, ["factory: BL-001 is manual only, out of the factory",
                                 "factory: BL-002 is manual only, out of the factory"])
        self.assertEqual(self.events("pr-left")[0]["item"], "BL-001")

    def test_the_tick_takes_it_out_before_anything_else_looks_at_it(self):
        self.add("decide", manual=True)
        seen = {}

        def look(name, real):
            def step(path, *a, **kw):
                seen[name] = "factory" in self.item()
                return real(path, *a, **kw)
            return step
        with contextlib.ExitStack() as stack:
            for module, name in ((intake, "close_finished"), (factory.decisions, "tick_step"),
                                 (factory.factory_settle, "settle")):
                stack.enter_context(mock.patch.object(
                    module, name, look(name, getattr(module, name))))
            self.tick()
        self.assertEqual(seen, {"close_finished": False, "tick_step": False, "settle": False})

    def test_a_card_that_came_with_a_pull_can_only_be_removed(self):
        part = {"description": "d"}
        self.add("decide", manual=True, groom=dict(GROOM, verdict="split", pending={
            "parts": [dict(part, name="One"), dict(part, name="Two")]}),
            review={"since": AT, "reasons": ["groom-split"]})
        before = self.path.read_bytes()
        for action, more in (("accept", {}), ("send-back", {"note": "x"})):
            with self.subTest(action=action), self.assertRaisesRegex(
                    core.BacklogError, "marked manual only.*remove takes it out"):
                intake.review(self.path, "BL-001", action, NOW, "s", **more)
        self.assertEqual(self.path.read_bytes(), before)
        intake.review(self.path, "BL-001", "remove", NOW, "s")
        self.assertNotIn("factory", self.item())

    @support.builds_here
    def test_a_build_being_prepared_does_not_start(self):
        self.add("build")
        runs, _ = self.tick(lambda *a: self.run_("edit", self.path, "BL-001", "--manual"))
        self.assertEqual(runs, 0)
        self.assertNotIn("factory", self.item())

    def test_the_result_of_a_run_that_is_going_on_is_thrown_away(self):
        self.add("build")
        work = {"stage": "build", "item": "BL-001", "runId": "r",
                "handler": {"next": lambda *a: self.fail("it was asked")}}
        self.run_("edit", self.path, "BL-001", "--manual")
        self.assertEqual(factory._settle(self.path, store.load_config(self.path), work, "ok",
                                         None, {}, NOW), ("ok", None, None))
        self.assertNotIn("factory", self.item())


class CliTest(Rows):
    def test_add_and_edit(self):
        self.run_("add", self.path, "--name", "a", "--manual")
        self.run_("add", self.path, "--name", "b")
        self.assertEqual([core.is_manual(self.item(i)) for i in ("BL-001", "BL-002")],
                         [True, False])
        self.run_("edit", self.path, "BL-001", "--priority", "high")
        self.assertTrue(core.is_manual(self.item()))
        self.assertEqual(self.run_("edit", self.path, "BL-001", "--no-manual")[0],
                         "edited BL-001\n")
        self.assertFalse(core.is_manual(self.item()))

    def test_a_project_without_a_factory_gets_no_factory_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "docs" / "backlog" / "product-backlog.json"
            self.run_("add", path, "--name", "a")
            self.run_("edit", path, "BL-001", "--manual")
            self.assertFalse(store.factory_dir(path).exists())


class Lines:
    """A committer that keeps the lines it is given."""

    def __init__(self):
        self.lock, self.lines = threading.Lock(), []

    def note(self, line):
        self.lines.append(line)


class ServerTest(Rows):
    def setUp(self):
        super().setUp()
        self.committer = Lines()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(
            self.path, committer=self.committer))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def send(self, method, route, body):
        request = urllib.request.Request(self.base + route, json.dumps(body).encode(),
                                         {"Content-Type": "application/json"}, method=method)
        try:
            with urllib.request.urlopen(request) as reply:
                return reply.status, json.loads(reply.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_add_set_and_clear(self):
        self.assertEqual(self.send("POST", "/api/items", {"name": "a", "manualOnly": True})[0], 200)
        self.assertTrue(core.is_manual(self.item()))
        self.send("PATCH", "/api/items/BL-001", {"notes": "n"})
        self.assertTrue(core.is_manual(self.item()))            # not named: not changed
        self.send("PATCH", "/api/items/BL-001", {"manualOnly": False})
        self.assertFalse(core.is_manual(self.item()))
        status, body = self.send("PATCH", "/api/items/BL-001", {"manualOnly": True})
        self.assertEqual((status, "left" in body), (200, False))
        self.assertEqual(self.committer.lines, ["BL-001: added", "BL-001: notes",
                                                "BL-001: no longer manual only",
                                                "BL-001: manual only"])

    def test_a_value_that_is_no_boolean_is_refused(self):
        self.add()
        before = self.path.read_bytes()
        for bad in (None, 1, "true"):
            status, body = self.send("PATCH", "/api/items/BL-001", {"manualOnly": bad})
            self.assertEqual(status, 400)
            self.assertIn("manualOnly: must be true", body["error"])
        self.assertEqual(self.path.read_bytes(), before)

    def test_an_item_in_the_factory_leaves_it_and_the_reply_says_so(self):
        self.add("merge", pr=PR)
        status, body = self.send("PATCH", "/api/items/BL-001", {"manualOnly": True})
        self.assertEqual(status, 200)
        self.assertTrue(body["left"].startswith("BL-001 left the factory: you build it now. Its "
                                                "pull request #3"))
        self.assertNotIn("factory", body["items"][0])
        self.assertNotIn("left", core.load(self.path))


if __name__ == "__main__":
    unittest.main()
