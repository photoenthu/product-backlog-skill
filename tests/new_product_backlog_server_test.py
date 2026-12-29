import http.client
import io
import json
import os
import socket
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
import server  # noqa: E402

import tempfile
from unittest import mock


def _req(method, url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(url, data=data, method=method,
                               headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        with e:                 # an HTTPError holds the response open until closed
            return e.code, json.loads(e.read().decode())


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "product-backlog.json"
        core.init(self.path)
        handler = server.make_handler(self.path)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.dir.cleanup()

    def test_get_backlog_and_schema(self):
        status, body = _req("GET", f"{self.base}/api/backlog")
        self.assertEqual(status, 200)
        self.assertEqual(body["items"], [])
        status, schema = _req("GET", f"{self.base}/api/schema")
        self.assertEqual(status, 200)
        self.assertIn("$defs", schema)

    def test_post_patch_delete_flow(self):
        status, body = _req("POST", f"{self.base}/api/items", {"name": "A", "priority": "high"})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["items"][0]["id"], "BL-001")

        status, body = _req("PATCH", f"{self.base}/api/items/BL-001", {"status": "shipped"})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["items"][0]["status"], "shipped")

        status, body = _req("DELETE", f"{self.base}/api/items/BL-001?mode=discard")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["items"][0]["status"], "discarded")

        status, body = _req("DELETE", f"{self.base}/api/items/BL-001?mode=hard")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["items"], [])

    def test_invalid_post_returns_400_and_no_write(self):
        status, body = _req("POST", f"{self.base}/api/items", {"name": "A", "dependencies": ["BL-999"]})
        self.assertEqual(status, 400)
        self.assertIn("error", body)
        # File unchanged:
        self.assertEqual(json.loads(self.path.read_text())["items"], [])

    def test_get_meta_returns_backlog_path(self):
        status, body = _req("GET", f"{self.base}/api/meta")
        self.assertEqual(status, 200, body)
        self.assertIn("path", body)
        self.assertTrue(body["path"])
        self.assertTrue(body["path"].endswith("product-backlog.json"), body["path"])

    def test_serves_editor_html_at_root(self):
        # Root returns HTML, not JSON, so fetch raw instead of using _req.
        with urllib.request.urlopen(f"{self.base}/") as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn(b"<html", resp.read()[:2000].lower())


def _raw_get(url):
    """GET returning (status, body_bytes) without assuming JSON."""
    try:
        with urllib.request.urlopen(url) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.read()


class FileServeTest(unittest.TestCase):
    """Relative artifact links are served from the project root via /file."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        # Conventional layout: <root>/docs/backlog/product-backlog.json
        backlog = self.root / "docs" / "backlog" / "product-backlog.json"
        core.init(backlog)
        # A plan artifact and a secret outside the plans dir.
        (self.root / "docs" / "plans").mkdir(parents=True)
        (self.root / "docs" / "plans" / "note.md").write_text("# Plan\nbody\n")
        (self.root / "docs" / "page.html").write_text("<script>alert(1)</script>")
        # A file sitting next to the backlog itself (docs/backlog/), to exercise
        # backlog-dir-relative artifact paths.
        (self.root / "docs" / "backlog" / "nearby.md").write_text("# Nearby\n")
        # A markdown artifact exercising the viewer: heading, bold, and an
        # embedded <script> that must be escaped, not executed.
        self.md_src = (
            "# Title\n\n"
            "Some **bold** text.\n\n"
            "<script>alert(1)</script>\n"
        )
        (self.root / "docs" / "plans" / "rich.md").write_text(self.md_src)
        # A plain-text artifact, to prove non-markdown serving is unchanged.
        (self.root / "docs" / "plans" / "raw.txt").write_text("# Not markdown\n**literal**\n")
        # A secret in a SIBLING dir (outside the project root) to prove escapes fail.
        self.outside = tempfile.TemporaryDirectory()
        self.outside_name = Path(self.outside.name).name
        (Path(self.outside.name) / "leak.txt").write_text("top secret")
        # Pass root explicitly so the test doesn't depend on git discovery.
        handler = server.make_handler(backlog, root=self.root)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.dir.cleanup()
        self.outside.cleanup()

    def test_serves_relative_file(self):
        # .md artifacts are rendered to HTML, so the heading arrives as <h1>.
        status, body = _raw_get(f"{self.base}/file?path=docs/plans/note.md")
        self.assertEqual(status, 200)
        self.assertIn(b"<h1>Plan</h1>", body)

    def test_missing_file_is_404(self):
        status, _ = _raw_get(f"{self.base}/file?path=docs/plans/nope.md")
        self.assertEqual(status, 404)

    def test_traversal_to_sibling_is_blocked(self):
        # ../<sibling>/leak.txt resolves OUTSIDE the project root; must be refused.
        status, body = _raw_get(f"{self.base}/file?path=../{self.outside_name}/leak.txt")
        self.assertNotEqual(status, 200, "served a file outside the project root")
        self.assertIn(status, (403, 404))
        self.assertNotIn(b"top secret", body)

    def test_serves_leading_slash_repo_relative(self):
        # "/docs/plans/note.md" (leading slash) is treated as repo-root-relative.
        status, body = _raw_get(f"{self.base}/file?path=/docs/plans/note.md")
        self.assertEqual(status, 200)
        self.assertIn(b"<h1>Plan</h1>", body)

    def test_serves_absolute_path_inside_root(self):
        from urllib.parse import quote
        abs_path = str(self.root / "docs" / "plans" / "note.md")
        status, body = _raw_get(f"{self.base}/file?path={quote(abs_path)}")
        self.assertEqual(status, 200)
        self.assertIn(b"<h1>Plan</h1>", body)

    def test_serves_backlog_dir_relative(self):
        # A file next to the backlog, referenced by its bare name, resolves via
        # the backlog-dir interpretation.
        status, body = _raw_get(f"{self.base}/file?path=nearby.md")
        self.assertEqual(status, 200)
        self.assertIn(b"<h1>Nearby</h1>", body)

    def test_serves_backlog_dir_relative_with_dotdot(self):
        # "../plans/note.md" from docs/backlog/ resolves to docs/plans/note.md —
        # the case that previously produced "path escapes project root".
        status, body = _raw_get(f"{self.base}/file?path=../plans/note.md")
        self.assertEqual(status, 200)
        self.assertIn(b"<h1>Plan</h1>", body)

    def test_absolute_path_outside_root_rejected(self):
        status, _ = _raw_get(f"{self.base}/file?path=/etc/passwd")
        self.assertIn(status, (403, 404))

    def test_markdown_rendered_as_html(self):
        # A .md artifact is rendered to a formatted HTML page, not raw text.
        with urllib.request.urlopen(f"{self.base}/file?path=docs/plans/rich.md") as resp:
            status = resp.status
            ctype = resp.headers.get("Content-Type", "")
            nosniff = resp.headers.get("X-Content-Type-Options", "")
            body = resp.read()
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertEqual(nosniff, "nosniff")
        self.assertIn(b"<!doctype html", body.lower())
        self.assertIn(b"<h1>Title</h1>", body)
        self.assertIn(b"<strong>bold</strong>", body)

    def test_markdown_escapes_embedded_script(self):
        # The <script> in the source must arrive escaped -- never as a live tag.
        _, body = _raw_get(f"{self.base}/file?path=docs/plans/rich.md")
        self.assertIn(b"&lt;script&gt;alert(1)&lt;/script&gt;", body)
        self.assertNotIn(b"<script>alert(1)</script>", body)
        self.assertNotIn(b"<script", body.lower())

    def test_markdown_render_does_not_modify_source(self):
        # The viewer is read-only: the .md file on disk is untouched.
        _raw_get(f"{self.base}/file?path=docs/plans/rich.md")
        self.assertEqual((self.root / "docs" / "plans" / "rich.md").read_text(), self.md_src)

    def test_txt_still_served_as_plain_text(self):
        # Non-markdown files keep their old behavior: inert text, not rendered.
        with urllib.request.urlopen(f"{self.base}/file?path=docs/plans/raw.txt") as resp:
            ctype = resp.headers.get("Content-Type", "")
            body = resp.read()
        self.assertIn("text/plain", ctype)
        self.assertIn(b"# Not markdown", body)      # raw markdown syntax preserved
        self.assertIn(b"**literal**", body)
        self.assertNotIn(b"<h1>", body)             # not rendered

    def test_html_served_as_inert_text(self):
        # An .html artifact must not be served as text/html (it could script the
        # editor's origin); it's downgraded to text/plain.
        try:
            with urllib.request.urlopen(f"{self.base}/file?path=docs/page.html") as resp:
                ctype = resp.headers.get("Content-Type", "")
                nosniff = resp.headers.get("X-Content-Type-Options", "")
        except urllib.error.HTTPError as e:
            e.close()
            self.fail(f"unexpected {e.code}")
        self.assertIn("text/plain", ctype)
        self.assertEqual(nosniff, "nosniff")


class BindServerTest(unittest.TestCase):
    """The editor must not crash when its preferred port is busy; bind_server
    scans upward to the first free port."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "product-backlog.json"
        core.init(self.path)
        self.handler = server.make_handler(self.path)

    def tearDown(self):
        self.dir.cleanup()

    @staticmethod
    def _free_port():
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        return port

    def test_binds_requested_port_when_free(self):
        port = self._free_port()
        httpd = server.bind_server(self.handler, port)
        try:
            self.assertEqual(httpd.server_address[1], port)
        finally:
            httpd.server_close()

    def test_falls_forward_when_port_busy(self):
        # Hold a port open (actively listening), then bind_server must pick a
        # different, higher port rather than raising.
        occupied = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        occupied.bind(("127.0.0.1", 0))
        occupied.listen(1)
        busy = occupied.getsockname()[1]
        try:
            httpd = server.bind_server(self.handler, busy, max_attempts=25)
            try:
                actual = httpd.server_address[1]
                self.assertNotEqual(actual, busy)
                self.assertTrue(busy < actual < busy + 25)
            finally:
                httpd.server_close()
        finally:
            occupied.close()

    def test_raises_when_whole_range_busy(self):
        # A one-wide range on a busy port has nowhere to fall forward to.
        occupied = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        occupied.bind(("127.0.0.1", 0))
        occupied.listen(1)
        busy = occupied.getsockname()[1]
        try:
            with self.assertRaises(OSError):
                server.bind_server(self.handler, busy, max_attempts=1)
        finally:
            occupied.close()


import subprocess  # noqa: E402

import factory  # noqa: E402
import factory_asks  # noqa: E402
import factory_deploy  # noqa: E402
import factory_events  # noqa: E402
import factory_settings  # noqa: E402
import factory_mock  # noqa: E402
import factory_stages  # noqa: E402
import factory_store  # noqa: E402
import gitsync  # noqa: E402
import prioritize  # noqa: E402


def _score(item_id, value):
    return {"id": item_id, "goalAlignment": value, "urgency": value, "leverage": value,
            "rationale": "because"}


class _Served(unittest.TestCase):
    """A backlog at <tmp>/docs/backlog/product-backlog.json behind a live server."""
    committer = None

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name).resolve()
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        # the factory status reads the machine's meter: never the real folder
        self._machine_before = os.environ.get("BACKLOG_FACTORY_MACHINE_DIR")
        os.environ["BACKLOG_FACTORY_MACHINE_DIR"] = str(self.root / "machine")
        self.prepare()
        handler = server.make_handler(self.path, root=self.root, committer=self.committer)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def prepare(self):
        pass

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        if self.committer is not None:
            self.committer.close()
        if self._machine_before is None:
            os.environ.pop("BACKLOG_FACTORY_MACHINE_DIR", None)
        else:
            os.environ["BACKLOG_FACTORY_MACHINE_DIR"] = self._machine_before
        self.dir.cleanup()

    def req(self, method, route, body=None):
        return _req(method, self.base + route, body)

    def add(self, **fields):
        status, body = self.req("POST", "/api/items", dict({"name": "Item"}, **fields))
        self.assertEqual(status, 200, body)
        return body["items"][-1]["id"]

    def priority(self, item_id):
        return core.get_item(core.load(self.path), item_id)["priority"]

    def propose(self, values):
        data = core.load(self.path)
        prioritize.save_proposal(self.path, prioritize.build_proposal(
            data, {"items": [_score(i, v) for i, v in values.items()]},
            {"criticalMaxPct": 100, "highMaxPct": 100, "lowMinPct": 0}))


class PrioritizeRoutesTest(_Served):
    def test_get_with_nothing_present(self):
        status, body = self.req("GET", "/api/prioritize")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["goals"], {"text": "", "path": "docs/backlog/outcome-goals.md"})
        self.assertIsNone(body["proposal"])
        self.assertEqual(body["learnings"]["events"], [])
        self.assertEqual(body["learnings"]["principles"], [])

    def test_put_goals_writes_the_file(self):
        status, body = self.req("PUT", "/api/prioritize/goals", {"text": "Ship v1 by March."})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["goals"]["text"], "Ship v1 by March.\n")
        self.assertEqual(prioritize.goals_path(self.path).read_text(), "Ship v1 by March.\n")
        status, body = self.req("PUT", "/api/prioritize/goals", {"text": 5})
        self.assertEqual(status, 400)
        status, body = self.req("PUT", "/api/prioritize/goals", ["nope"])
        self.assertEqual(status, 400)

    def test_get_marks_stale_changes(self):
        a = self.add()
        self.propose({a: 9})
        self.req("PATCH", f"/api/items/{a}", {"priority": "low"})
        status, body = self.req("GET", "/api/prioritize")
        self.assertEqual(status, 200, body)
        self.assertTrue(body["proposal"]["changes"][0]["stale"])

    def test_decide_accepts_and_rejects_together(self):
        a, b, c = self.add(), self.add(), self.add()
        self.propose({a: 9, b: 7, c: 1})
        status, body = self.req("POST", "/api/prioritize/decide", {
            "accept": [a], "reject": [{"id": b, "reason": "customer is waiting"}]})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["applied"], [a])
        self.assertEqual(body["skipped"], [])
        self.assertEqual(self.priority(a), "critical")
        self.assertEqual(self.priority(b), "medium")
        # The response carries the new backlog and the new tab state.
        self.assertEqual([i["priority"] for i in body["backlog"]["items"]],
                         ["critical", "medium", "medium"])
        self.assertEqual([ch["id"] for ch in body["prioritize"]["proposal"]["changes"]], [c])
        events = body["prioritize"]["learnings"]["events"]
        self.assertEqual([(e["itemId"], e["reason"], e["proposed"]) for e in events],
                         [(b, "customer is waiting", "high")])
        self.assertEqual(prioritize.load_learnings(self.path)["events"], events)

    def test_decide_everything_removes_the_proposal(self):
        a = self.add()
        self.propose({a: 9})
        status, body = self.req("POST", "/api/prioritize/decide", {"accept": [a]})
        self.assertEqual(status, 200, body)
        self.assertIsNone(body["prioritize"]["proposal"])
        self.assertFalse(prioritize.proposal_path(self.path).exists())

    def test_decide_bad_request_changes_nothing(self):
        a = self.add()
        self.propose({a: 9})
        for payload in ({"accept": ["BL-999"]}, {"accept": a}, ["nope"],
                        {"accept": [a], "reject": [{"id": a}]}):
            status, body = self.req("POST", "/api/prioritize/decide", payload)
            self.assertEqual(status, 400, payload)
            self.assertIn("error", body)
        self.assertEqual(self.priority(a), "medium")
        self.assertTrue(prioritize.proposal_path(self.path).exists())
        self.assertFalse(prioritize.learnings_path(self.path).exists())

    def test_decide_without_a_proposal(self):
        status, body = self.req("POST", "/api/prioritize/decide", {"accept": []})
        self.assertEqual(status, 400)

    def test_manual_change_learning(self):
        a = self.add(priority="high")
        status, body = self.req("POST", "/api/prioritize/learnings", {
            "itemId": a, "from": "medium", "to": "high", "reason": "demo next week"})
        self.assertEqual(status, 200, body)
        event = body["learnings"]["events"][0]
        self.assertEqual((event["source"], event["itemId"], event["from"], event["to"],
                          event["proposed"], event["reason"]),
                         ("manual-change", a, "medium", "high", None, "demo next week"))
        # A skipped reason is still recorded.
        status, body = self.req("POST", "/api/prioritize/learnings", {
            "itemId": a, "from": "high", "to": "low", "reason": ""})
        self.assertEqual(status, 200, body)
        self.assertEqual(len(body["learnings"]["events"]), 2)

    def test_manual_change_bad_requests(self):
        a = self.add()
        for payload in ({"itemId": "BL-999", "from": "low", "to": "high"},
                        {"itemId": a, "from": "urgent", "to": "high"},
                        {"itemId": a, "from": "high", "to": "high"},
                        {"itemId": a}):
            status, body = self.req("POST", "/api/prioritize/learnings", payload)
            self.assertEqual(status, 400, payload)
        self.assertFalse(prioritize.learnings_path(self.path).exists())

    def test_delete_learning(self):
        a = self.add()
        self.req("POST", "/api/prioritize/learnings",
                 {"itemId": a, "from": "low", "to": "medium", "reason": "r"})
        prioritize.add_principle(self.path, "rule", [])
        status, body = self.req("DELETE", "/api/prioritize/learnings/L-001")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["learnings"]["events"], [])
        status, body = self.req("DELETE", "/api/prioritize/learnings/P-001")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["learnings"]["principles"], [])
        status, body = self.req("DELETE", "/api/prioritize/learnings/L-001")
        self.assertEqual(status, 400)

    def test_corrupt_learnings_file_is_a_400_and_is_kept(self):
        lp = prioritize.learnings_path(self.path)
        lp.parent.mkdir()
        lp.write_text("{nope")
        status, body = self.req("GET", "/api/prioritize")
        self.assertEqual(status, 400)
        self.assertIn("learnings.json", body["error"])
        self.assertEqual(lp.read_text(), "{nope")

    def test_git_routes_are_off_without_a_committer(self):
        status, body = self.req("GET", "/api/git")
        self.assertEqual((status, body["state"]), (200, "off"))
        status, body = self.req("POST", "/api/git/commit")
        self.assertEqual((status, body["state"]), (200, "off"))

    def test_unknown_routes(self):
        self.assertEqual(self.req("POST", "/api/nope", {})[0], 404)
        self.assertEqual(self.req("PUT", "/api/nope", {})[0], 404)
        self.assertEqual(self.req("PUT", "/api/items/BL-001", {})[0], 404)
        self.assertEqual(self.req("DELETE", "/api/nope")[0], 404)


class DescribeEditTest(unittest.TestCase):
    BASE = {"id": "BL-007", "name": "N", "description": "", "status": "new",
            "priority": "medium", "dependencies": [], "doNotBuildBefore": None,
            "artifacts": [], "notes": "", "createdAt": "a", "updatedAt": "a"}

    def edit(self, **changes):
        return server.describe_edit(self.BASE, dict(self.BASE, updatedAt="b", **changes))

    def test_lines(self):
        self.assertEqual(self.edit(priority="high"), "BL-007: priority medium -> high")
        self.assertEqual(self.edit(status="pending"), "BL-007: status new -> pending")
        self.assertEqual(self.edit(notes="x", description="y"), "BL-007: description, notes")
        self.assertEqual(self.edit(priority="low", status="shipped", name="Z"),
                         "BL-007: status new -> shipped, priority medium -> low, name")
        self.assertEqual(self.edit(), "BL-007: edited")


class ServerCommitTest(_Served):
    """Every editor write is recorded, and one flush commits them: only the
    backlog's own files, under a message built from what changed."""

    def git(self, *args):
        r = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def prepare(self):
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "editor@example.com")
        self.git("config", "user.name", "Editor Test")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.hooksPath", str(self.root / ".git" / "hooks"))
        (self.root / "app.py").write_text("one\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.committer = gitsync.Committer(self.path.parent, prioritize.owned_paths(self.path),
                                           delay=3600)

    def message(self):
        return self.git("log", "-1", "--format=%B").strip()

    def test_patch_then_commit_now(self):
        a = self.add()
        self.req("POST", "/api/git/commit")
        (self.root / "app.py").write_text("two\n")         # a coding session's work
        self.req("PATCH", f"/api/items/{a}", {"priority": "high"})
        status, body = self.req("GET", "/api/git")
        self.assertEqual((body["state"], body["pending"], body["branch"]), ("pending", 1, "main"))
        status, body = self.req("POST", "/api/git/commit")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["state"], "clean")
        self.assertEqual(body["commit"], self.git("rev-parse", "--short", "HEAD").strip())
        self.assertEqual(self.message(), f"chore(backlog): {a}: priority medium -> high")
        self.assertEqual(self.git("status", "--porcelain").splitlines(), [" M app.py"])

    def test_every_write_contributes_a_line(self):
        a = self.add()
        b = self.add()
        # Discard the newer one and hard-delete the older, so the next id is
        # fresh (hard-deleting the highest id would let `add` hand it out again).
        self.req("DELETE", f"/api/items/{b}?mode=discard")
        self.req("DELETE", f"/api/items/{a}?mode=hard")
        self.req("PUT", "/api/prioritize/goals", {"text": "Goal."})
        c = self.add()
        self.propose({c: 9})
        self.req("POST", "/api/prioritize/decide", {"accept": [c]})
        self.req("POST", "/api/prioritize/learnings",
                 {"itemId": c, "from": "critical", "to": "low", "reason": "r"})
        self.req("POST", "/api/prioritize/learnings",
                 {"itemId": c, "from": "low", "to": "high", "reason": ""})
        self.req("DELETE", "/api/prioritize/learnings/L-002")
        self.req("POST", "/api/git/commit")
        self.assertEqual(self.message().splitlines(), [
            "chore(backlog): 10 edits in the editor",
            "",
            f"{a}: added",
            f"{b}: added",
            f"{b}: discarded",
            f"{a}: deleted",
            "outcome goals updated",
            f"{c}: added",
            "auto-prioritize: accepted 1, rejected 0",
            f"{c}: priority reason recorded",
            f"{c}: priority change recorded",
            "learning L-002 deleted",
        ])
        self.assertEqual(self.git("status", "--porcelain").splitlines(), [])
        tracked = self.git("ls-files")
        self.assertIn("docs/backlog/outcome-goals.md", tracked)
        self.assertIn("docs/backlog/auto-prioritize/learnings.json", tracked)
        self.assertNotIn("proposal.json", tracked)

    def test_failed_write_records_nothing(self):
        self.req("POST", "/api/items", {"name": "A", "dependencies": ["BL-999"]})
        self.req("PATCH", "/api/items/BL-404", {"priority": "high"})
        self.assertEqual(self.req("GET", "/api/git")[1]["pending"], 0)


STATUS_KEYS = ["alerts", "blackout", "board", "budget", "config", "counts", "daily", "days", "decisions",
               "deploy",
               "drawings", "editorRegistered", "main", "mergeError", "notNow", "note", "noticed", "now", "precedents", "prs", "recent", "review",
               "state", "steps", "stopped", "stoppedEverywhere", "telegram"]
MARKET = [{"days": ["mon", "tue", "wed", "thu", "fri"], "start": "09:30", "end": "16:00",
           "tz": "America/New_York"}]


class StepRouteTest(_Served):
    """POST /api/step: the operator adds a step only they can do, or ticks one
    off, in a project with a factory and in one without."""

    def prepare(self):
        self.committer = _NotingCommitter()
        temporary_work_dir(self)            # whether a build started is asked there

    def setUp(self):
        super().setUp()
        self.id = self.add(name="Log errors")
        self.committer.lines.clear()

    def post(self, **body):
        return self.req("POST", "/api/step", dict({"id": self.id}, **body))

    def test_add_and_tick_off(self):
        status, body = self.post(do="add", when="before", text="Check the live site", why="It is live")
        self.assertEqual((status, body.get("summary")),
                         (200, f"Step 1 is added to {self.id}. The build of {self.id} waits for it."), body)
        self.assertEqual(body["backlog"], core.load(self.path))
        status, body = self.post(do="done", step=1, text="Check the live site", note="They arrive")
        self.assertEqual((status, body.get("summary")), (200, f"Step 1 of {self.id} is done."), body)
        [step] = core.get_item(core.load(self.path), self.id)["yourSteps"]
        self.assertEqual((step["by"], step["closed"]["how"], step["closed"]["note"]),
                         ("operator", "done", "They arrive"))
        self.assertEqual(self.committer.lines, [f"{self.id}: step added", f"{self.id}: step closed"])

    def test_a_step_that_changed_is_409_and_nothing_is_written(self):
        self.post(do="add", when="after", text="Publish it")
        before = self.path.read_bytes()
        for over in ({"text": "Publish"}, {"step": 9}):
            status, body = self.post(**dict({"do": "done", "step": 1, "text": "Publish it"}, **over))
            self.assertEqual(status, 409, body)
            self.assertIn("Look again", body["error"])
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_bad_body_is_refused(self):
        before = self.path.read_bytes()
        for body in ({}, {"do": "remove"}, {"do": ["add"]}, {"do": "add", "when": "before"},
                     {"do": "add", "when": "soon", "text": "x"}, {"do": "add", "text": "x"},
                     {"do": "add", "when": "before", "text": "x" * 201},
                     {"do": "add", "when": "before", "text": "x", "by": "groom"},
                     {"do": "add", "when": "before", "text": "x", "why": 5},
                     {"do": "done", "text": "x"}, {"do": "done", "step": True, "text": "x"},
                     {"do": "done", "step": 1}, {"do": "done", "step": 1, "text": "x", "when": "all"},
                     {"do": "add", "when": "before", "text": "x", "id": "BL-999"}):
            with self.subTest(body=body):
                status, got = self.post(**body)
                self.assertEqual(status, 400, got)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.committer.lines, [])

    def test_an_item_route_does_not_take_steps(self):
        self.post(do="add", when="after", text="Publish it")
        self.req("PATCH", f"/api/items/{self.id}", {"name": "n", "yourSteps": []})
        self.assertEqual(len(core.get_item(core.load(self.path), self.id)["yourSteps"]), 1)


class FactoryRoutesTest(_Served):
    def config(self):
        status, body = self.req("GET", "/api/factory")
        self.assertEqual(status, 200, body)
        return body["config"]

    def test_status(self):
        status, body = self.req("GET", "/api/factory")
        self.assertEqual(status, 200, body)
        self.assertEqual(sorted(body), STATUS_KEYS)
        self.assertIsNone(body["editorRegistered"])     # not served by run_server
        self.assertIs(body["config"]["enabled"], False)
        self.assertEqual(body["board"], {})
        self.assertEqual(body["budget"]["windows"], [])
        self.assertIsNone(body["state"]["hold"])

    def test_a_hard_delete_of_an_item_with_an_open_pull_request_writes_pr_left(self):
        # As factory leave says it (final review C, m-5).
        item_id = self.add()
        data = core.load(self.path)
        core.set_factory(data, item_id, {
            "stage": "merge", "stageSince": "2026-12-22T10:00:00Z", "attempts": {},
            "pr": {"state": "open", "since": "2026-12-22T10:00:00Z", "number": 5,
                   "url": "https://github.com/o/r/pull/5", "branch": "factory/BL-001-x"}})
        core.save(self.path, data)
        status, body = self.req("DELETE", f"/api/items/{item_id}?mode=hard")
        self.assertEqual(status, 200, body)
        import factory_events
        event = factory_events.recent(self.path, 1)[0]
        self.assertEqual((event["type"], event["item"], event["number"]),
                         ("pr-left", item_id, 5))
        # Re-review D-2: the tab's Delete says what stays, as rm does.
        self.assertEqual(body["left"], "Its pull request #5 (https://github.com/o/r/pull/5) "
                                       "from factory/BL-001-x stays open on GitHub: merge or "
                                       "close it there")
        self.assertEqual(body["items"], core.load(self.path)["items"])
        self.assertNotIn("left", core.load(self.path))

    def test_a_hard_delete_that_leaves_nothing_on_github_says_nothing(self):
        item_id = self.add()
        status, body = self.req("DELETE", f"/api/items/{item_id}?mode=hard")
        self.assertEqual(status, 200, body)
        self.assertNotIn("left", body)

    def test_the_status_carries_a_hold_and_the_budget(self):
        hold = {"kind": "login", "since": "2026-12-14T15:00:00Z", "detail": "refused",
                "until": None, "nextProbeAt": "2026-12-14T15:10:00Z", "tries": 1}
        state = factory_store.load_state(self.path)
        state["hold"] = hold
        factory_store.ensure_dir(self.path)
        factory_store.save_state(self.path, state)
        status, body = self.req("GET", "/api/factory")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["state"]["hold"], hold)
        self.assertEqual(body["budget"]["shareMode"], "report")

    def test_the_board_shows_items_in_the_factory(self):
        a = self.add()
        factory.set_stage(self.path, a, "groom")
        status, body = self.req("GET", "/api/factory")
        self.assertEqual([entry["id"] for entry in body["board"]["groom"]], [a])

    def test_stop_and_resume(self):
        status, body = self.req("POST", "/api/factory/stop")
        self.assertEqual(status, 200, body)
        self.assertEqual(sorted(body), STATUS_KEYS)
        self.assertEqual(body["stopped"]["by"], "editor")
        status, body = self.req("POST", "/api/factory/resume")
        self.assertEqual(status, 200, body)
        self.assertIsNone(body["stopped"])
        self.assertEqual([e["type"] for e in body["recent"]], ["resumed", "stopped"])

    def test_the_machine_stop_is_reported_beside_the_projects_own(self):
        status, body = self.req("POST", "/api/factory/stop")
        self.assertEqual(status, 200, body)
        self.assertIsNone(body["stoppedEverywhere"])
        factory_store.set_machine_stop("telegram")
        status, body = self.req("GET", "/api/factory")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["stopped"]["by"], "editor")        # the project's own comes first
        self.assertNotIn("everywhere", body["stopped"])
        self.assertEqual(body["stoppedEverywhere"]["by"], "telegram")
        status, body = self.req("POST", "/api/factory/resume")
        self.assertEqual(status, 200, body)
        self.assertIs(body["resume"]["everywhere"], True)
        self.assertIsNone(body["stopped"])
        self.assertIsNone(body["stoppedEverywhere"])

    def test_resume_clears_an_operator_hold_and_says_so(self):
        state = factory_store.load_state(self.path)
        state["hold"] = {"kind": "connectors", "since": "2026-12-14T15:00:00Z",
                         "detail": "the run loaded gmail", "until": None,
                         "nextProbeAt": None, "tries": 1}
        factory_store.ensure_dir(self.path)
        factory_store.save_state(self.path, state)
        status, body = self.req("POST", "/api/factory/resume")
        self.assertEqual(status, 200, body)
        self.assertIsNone(body["state"]["hold"])
        self.assertIsNone(factory_store.load_state(self.path)["hold"])
        self.assertEqual((body["resume"]["holdCleared"], body["resume"]["busy"]), (True, False))
        self.assertEqual(body["resume"]["hold"]["kind"], "connectors")
        self.assertEqual(sorted(k for k in body if k != "resume"), STATUS_KEYS)

    def test_go_on_passes_over_a_failed_deploy(self):
        status, body = self.req("POST", "/api/factory/go-on", {})
        self.assertEqual((status, body), (400, {"error": factory_deploy.NOTHING}))
        cfg = factory_store.load_config(self.path)
        cfg["merge"]["upTo"] = "medium"
        cfg["stages"]["build"]["mode"] = cfg["stages"]["merge"]["mode"] = "on"
        factory_store.save_config(self.path, cfg)
        state = factory_store.load_state(self.path)
        state["deploy"] = {"state": "failed", "since": "2026-12-14T15:00:00Z", "runs": [7],
                           "workflow": "Deploy /Users/ann/x", "item": "BL-001", "repo": "o/r"}
        factory_store.save_state(self.path, state)
        shown = self.req("GET", "/api/factory")[1]["deploy"]
        self.assertEqual((shown["state"], shown["canGoOn"], shown["workflow"], shown["url"]),
                         ("failed", True, "Deploy …/x", "https://github.com/o/r/actions/runs/7"))
        status, body = self.req("POST", "/api/factory/go-on", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(sorted(body), STATUS_KEYS)
        self.assertIsNone(body["deploy"])
        self.assertEqual(body["recent"][0]["type"], "deploy-passed-over")

    def test_stop_does_not_wait_for_the_write_lock(self):
        with core.write_lock(self.path):
            r = urllib.request.Request(self.base + "/api/factory/stop", data=b"{}",
                                       method="POST",
                                       headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(r, timeout=3) as resp:
                self.assertEqual(resp.status, 200)

    def change(self, *changes):
        """POST changes given as (path, was, to), the path joined with dots."""
        return self.req("POST", "/api/factory/settings", {"changes": [
            {"path": path.split("."), "was": was, "to": to} for path, was, to in changes]})

    def test_the_settings_tab_is_sent_the_settings_and_its_words(self):
        status, body = self.req("GET", "/api/factory/settings")
        self.assertEqual(status, 200, body)
        self.assertEqual(body, json.loads(json.dumps(factory_settings.shown(self.path))))
        self.assertEqual(body["config"], self.config())

    def test_save_settings(self):
        status, body = self.change(("enabled", False, True), ("blackout", [], MARKET))
        self.assertEqual(status, 200, body)
        cfg = factory_store.load_config(self.path)
        self.assertEqual((cfg["enabled"], cfg["blackout"]), (True, MARKET))
        self.assertEqual(body["config"], cfg)
        self.assertEqual(self.req("GET", "/api/factory")[1]["recent"][0]["type"],
                         "config-changed")

    def test_the_answer_to_a_save_is_worked_out_after_the_lock(self):
        seen, real = [], factory_settings.shown

        def shown(path):
            seen.append(_flock_held(self.path.parent))
            return real(path)

        with mock.patch.object(server.factory_settings, "shown", shown):
            self.assertEqual(self.change(("enabled", False, True))[0], 200)
            self.assertEqual(self.change(("enabled", False, "x"))[0], 409)
        self.assertEqual(seen, [False, False])

    def test_a_save_holds_the_write_lock(self):
        seen, real = [], factory_settings.apply

        def apply(path, changes):
            seen.append(_flock_held(self.path.parent))
            return real(path, changes)

        with mock.patch.object(server.factory_settings, "apply", apply):
            self.change(("enabled", False, True))
        self.assertEqual(seen, [True])

    def test_a_changed_limit_reaches_the_budget(self):
        status, body = self.change(("governor.reserve.weekly", 80, 70),
                                   ("governor.share.mode", "report", "on"),
                                   ("governor.share.models", {}, {"opus": 30}))
        self.assertEqual(status, 200, body)
        self.assertEqual(self.req("GET", "/api/factory")[1]["budget"]["shareMode"], "on")

    def test_a_setting_changed_elsewhere_is_a_409_with_what_it_is_now(self):
        cfg = self.config()
        cfg["tickMinutes"] = 20
        factory_store.save_config(self.path, cfg)
        status, body = self.change(("tickMinutes", 10, 5), ("maxAttempts", 2, 3))
        self.assertEqual(status, 409, body)
        self.assertEqual(body["keys"], ["tickMinutes"])
        self.assertIn("Look for work every", body["error"])
        self.assertEqual(body["settings"]["config"], cfg)
        self.assertEqual(factory_store.load_config(self.path), cfg)

    def test_a_refused_value_is_a_400_that_names_its_setting(self):
        status, body = self.change(("governor.share.mode", "report", "sometimes"))
        self.assertEqual(status, 400)
        self.assertEqual(body["problems"], [{"key": "governor.share.mode",
                                             "text": "Must be off, report or on."}])
        self.assertIn("Limit for this project", body["error"])
        self.assertFalse(factory_store.config_path(self.path).exists())

    def test_a_body_that_is_no_change_is_a_400_and_writes_nothing(self):
        for body in ({}, {"changes": []}, {"config": self.config()},
                     {"changes": [{"path": ["version"], "was": 1, "to": 2}]},
                     {"changes": [{"path": ["tickMinutes"], "was": 10, "to": 5}], "more": 1}):
            status, answer = self.req("POST", "/api/factory/settings", body)
            self.assertEqual(status, 400, body)
            self.assertTrue(answer["error"])
        self.assertFalse(factory_store.config_path(self.path).exists())

    def test_a_refusal_carries_the_settings_as_they_are_now(self):
        self.change(("log.deleteAfterMonths", 12, 5))
        status, answer = self.change(("log.compressAfterMonths", 3, 10))
        self.assertEqual(status, 400)
        self.assertEqual(answer["settings"]["config"]["log"]["deleteAfterMonths"], 5)

    def test_a_value_nothing_can_hold_is_a_400(self):
        status, answer = self.change(("probe.maxBudgetUsd", 0.25, 10 ** 400))
        self.assertEqual((status, answer["error"]), (400, "a value is too large to be used"))
        self.assertFalse(factory_store.config_path(self.path).exists())

    def test_a_page_from_before_is_told_to_reload(self):
        status, body = self.req("PUT", "/api/factory/config", {"config": self.config()})
        self.assertEqual(status, 410)
        self.assertIn("reload", body["error"])
        self.assertFalse(factory_store.config_path(self.path).exists())

    def test_a_corrupt_config_still_opens_the_settings_tab(self):
        factory_store.ensure_dir(self.path)
        factory_store.config_path(self.path).write_text("{not json")
        status, body = self.req("GET", "/api/factory/settings")
        self.assertEqual(status, 200)
        self.assertIn("not valid JSON", body["problem"]["text"])
        status, body = self.change(("tickMinutes", 10, 5))
        self.assertEqual(status, 400)

    def test_a_corrupt_config_is_a_400_on_read(self):
        factory_store.ensure_dir(self.path)
        factory_store.config_path(self.path).write_text("{not json")
        status, body = self.req("GET", "/api/factory")
        self.assertEqual(status, 400)
        self.assertIn("not valid JSON", body["error"])


class _NotingCommitter:
    """Stands in for gitsync.Committer: records what the handler notes."""
    def __init__(self):
        self.lock = threading.Lock()
        self.lines = []

    def note(self, line):
        self.lines.append(line)

    def status(self):
        return {"state": "clean"}

    def flush(self):
        return self.status()

    def close(self):
        pass


class FactoryBodyAndNoteTest(_Served):
    def prepare(self):
        self.committer = _NotingCommitter()

    def raw(self, method, route, body=b"", headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=5)
        try:
            conn.request(method, route, body=body,
                         headers=dict({"Content-Type": "application/json"}, **(headers or {})))
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode() or "null")
        finally:
            conn.close()

    def test_a_malformed_body_on_stop_is_a_400_not_a_dropped_connection(self):
        for route in ("/api/factory/stop", "/api/factory/resume"):
            status, body = self.raw("POST", route, b"this is not json")
            self.assertEqual(status, 400, route)
            self.assertIn("not valid JSON", body["error"])
        self.assertIsNone(factory_store.stopped(self.path))

    SWITCH_ON = json.dumps({"changes": [{"path": ["enabled"], "was": False, "to": True}]}).encode()

    def test_a_save_whose_event_append_fails_is_still_saved_and_noted(self):
        with mock.patch.object(factory_events, "append", side_effect=OSError("disk full")):
            status, _body = self.raw("POST", "/api/factory/settings", self.SWITCH_ON)
        self.assertEqual(status, 200)
        self.assertTrue(factory_store.load_config(self.path)["enabled"])
        self.assertEqual(self.committer.lines, ["factory settings updated"])

    def test_settings_that_cannot_be_written_are_a_400(self):
        with mock.patch.object(factory_store, "write_json", side_effect=OSError("read-only")):
            status, body = self.raw("POST", "/api/factory/settings", self.SWITCH_ON)
        self.assertEqual(status, 400)
        self.assertIn("read-only", body["error"])
        self.assertEqual(self.committer.lines, [])

    def test_a_save_that_changes_nothing_is_not_noted(self):
        self.raw("POST", "/api/factory/settings", self.SWITCH_ON)
        status, _body = self.raw("POST", "/api/factory/settings", self.SWITCH_ON)
        self.assertEqual(status, 200)               # already what was asked for
        self.assertEqual(self.committer.lines, ["factory settings updated"])

    def test_a_failure_nobody_expected_is_answered(self):
        with mock.patch.object(server.factory_settings, "apply", side_effect=KeyError("x")):
            status, body = self.raw("POST", "/api/factory/settings", self.SWITCH_ON)
        self.assertEqual(status, 500)
        self.assertTrue(body["error"])


class RequestOriginTest(_Served):
    """Only requests addressed to localhost, and no cross-site write."""

    def raw(self, method, route, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=5)
        try:
            data = json.dumps(body).encode() if body is not None else None
            conn.request(method, route, body=data,
                         headers=dict({"Content-Type": "text/plain"}, **(headers or {})))
            resp = conn.getresponse()
            payload = resp.read()
            return resp.status, payload
        finally:
            conn.close()

    @property
    def authority(self):
        return f"127.0.0.1:{self.httpd.server_address[1]}"

    def test_a_foreign_origin_cannot_clear_the_stop_switch(self):
        factory.stop(self.path, by="operator")
        status, payload = self.raw("POST", "/api/factory/resume", {},
                                   {"Origin": "https://evil.example"})
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(payload), {"error": "cross-site request refused"})
        self.assertIsNotNone(factory_store.stopped(self.path))

    def test_a_foreign_origin_cannot_add_an_item(self):
        status, _ = self.raw("POST", "/api/items", {"name": "planted"},
                             {"Origin": "https://evil.example"})
        self.assertEqual(status, 403)
        self.assertEqual(core.load(self.path)["items"], [])

    def test_every_write_method_is_checked(self):
        item = self.add()
        evil = {"Origin": "http://evil.example"}
        for method, route, body in (
                ("PATCH", f"/api/items/{item}", {"priority": "high"}),
                ("DELETE", f"/api/items/{item}", None),
                ("PUT", "/api/prioritize/goals", {"text": "x"}),
                ("PUT", "/api/factory/config", {"config": {}}),
                ("POST", "/api/factory/settings", {"changes": [
                    {"path": ["enabled"], "was": False, "to": True}]}),
                ("POST", "/api/factory/decide", {"id": item, "since": "x", "continue": True}),
                ("POST", "/api/factory/precedents/retire", {"id": "D-001"}),
                ("POST", "/api/factory/pr", {"id": item, "since": "x", "action": "send-back",
                                             "note": "x"}),
                ("POST", "/api/factory/clear-door", {"id": item, "since": "x"}),
                ("POST", "/api/factory/note", {"action": "write"}),
                ("POST", "/api/factory/stop", {})):
            status, _ = self.raw(method, route, body, evil)
            self.assertEqual(status, 403, (method, route))
        self.assertEqual(core.get_item(core.load(self.path), item)["status"], "new")
        self.assertIsNone(factory_store.stopped(self.path))
        self.assertFalse(factory_store.config_path(self.path).exists())

    def test_a_foreign_host_is_refused_for_reads(self):
        for route in ("/api/factory", "/"):
            status, payload = self.raw("GET", route, None, {"Host": "evil.example"})
            self.assertEqual(status, 403, route)
            self.assertEqual(json.loads(payload),
                             {"error": "this editor only answers requests addressed to localhost"})

    def test_a_missing_or_odd_host_is_refused(self):
        for host in ("", "evil.example:80", "127.0.0.1.evil.example", "localhost.evil.example:1",
                     "[::2]:80"):
            status, _ = self.raw("GET", "/api/factory", None, {"Host": host})
            self.assertEqual(status, 403, host)

    def test_the_pages_own_shape_is_served(self):
        own = {"Origin": "http://" + self.authority, "Host": self.authority}
        self.assertEqual(self.raw("GET", "/api/factory", None, own)[0], 200)
        self.assertEqual(self.raw("GET", "/", None, own)[0], 200)
        self.assertEqual(self.raw("POST", "/api/items", {"name": "mine"}, own)[0], 200)

    def test_localhost_and_a_bracketed_loopback_host_are_served(self):
        port = self.httpd.server_address[1]
        for host in (f"localhost:{port}", f"LocalHost:{port}", "localhost", f"[::1]:{port}",
                     "[::1]"):
            self.assertEqual(self.raw("GET", "/api/factory", None, {"Host": host})[0], 200, host)
        self.assertEqual(self.raw("POST", "/api/items", {"name": "x"},
                                  {"Host": f"localhost:{port}",
                                   "Origin": f"http://localhost:{port}"})[0], 200)

    def test_an_origin_for_a_different_port_or_scheme_is_refused(self):
        port = self.httpd.server_address[1]
        for origin in (f"http://127.0.0.1:{port + 1}", f"https://127.0.0.1:{port}",
                       f"http://localhost:{port}", "null"):
            status, _ = self.raw("POST", "/api/items", {"name": "x"}, {"Origin": origin})
            self.assertEqual(status, 403, origin)
        self.assertEqual(core.load(self.path)["items"], [])

    def test_no_origin_is_allowed(self):
        self.assertEqual(self.raw("POST", "/api/items", {"name": "cli"})[0], 200)

    def test_a_refused_request_takes_no_lock_and_reads_no_body(self):
        with core.write_lock(self.path):
            status, _ = self.raw("POST", "/api/items", {"name": "x"},
                                 {"Origin": "http://evil.example"})
        self.assertEqual(status, 403)


class WriteLockTakenTest(_Served):
    def test_a_patch_waits_while_another_process_holds_the_backlog_lock(self):
        item = self.add()
        result = {}

        def patch():
            result["r"] = self.req("PATCH", f"/api/items/{item}", {"priority": "high"})

        with core.write_lock(self.path):
            worker = threading.Thread(target=patch, daemon=True)
            worker.start()
            worker.join(0.5)
            self.assertTrue(worker.is_alive(), "the PATCH did not wait for the write lock")
            self.assertEqual(self.priority(item), "medium")
        worker.join(10)
        self.assertFalse(worker.is_alive(), "the PATCH never finished after the lock was released")
        self.assertEqual(result["r"][0], 200)
        self.assertEqual(self.priority(item), "high")


class FactoryCommitTest(_Served):
    """Saved settings are committed like any other editor write: only the
    factory's two committed files, never its state or its log."""

    def git(self, *args):
        r = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def prepare(self):
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "editor@example.com")
        self.git("config", "user.name", "Editor Test")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.hooksPath", str(self.root / ".git" / "hooks"))
        (self.root / "app.py").write_text("one\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.committer = gitsync.Committer(self.path.parent, prioritize.owned_paths(self.path),
                                           delay=3600)

    def test_saved_settings_are_committed_with_the_gitignore(self):
        status, body = self.req("POST", "/api/factory/settings", {
            "changes": [{"path": ["enabled"], "was": False, "to": True}]})
        self.assertEqual(status, 200, body)
        self.req("POST", "/api/factory/stop")              # writes only ignored files
        status, body = self.req("POST", "/api/git/commit")
        self.assertEqual(body["state"], "clean", body)
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(),
                         "chore(backlog): factory settings updated")
        self.assertEqual(sorted(self.git("show", "--name-only", "--format=", "HEAD").split()),
                         ["docs/backlog/factory/.gitignore", "docs/backlog/factory/config.json"])
        self.assertEqual(self.git("status", "--porcelain").strip(), "")


SEEN = "2026-12-10T11:00:00Z"     # the stageSince of an item FactoryReviewRouteTest.waiting makes


def _flock_held(directory) -> bool:
    """Whether anyone holds the backlog's write lock on `directory`."""
    import fcntl
    fd = os.open(directory, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


class FactoryReviewRouteTest(_Served):
    """POST /api/factory/review: the operator's answer to a waiting item."""

    def prepare(self):
        self.committer = _NotingCommitter()

    def waiting(self):
        item_id = self.add(name="Export the report")
        data = core.load(self.path)
        core.set_factory(data, item_id, {
            "stage": "decide", "stageSince": "2026-12-10T11:00:00Z", "attempts": {},
            "groom": {"at": "2026-12-10T10:00:00Z", "run": "r-g", "verdict": "stands",
                      "summary": "Still needed.", "applied": False,
                      "pending": {"notes": "Groomed by the factory on 2026-12-10: Still needed."}},
            "triage": {"at": "2026-12-10T11:00:00Z", "run": "r-t", "route": "operator-merges",
                       "confirmedBy": None},
            "review": {"since": "2026-12-10T11:00:00Z", "reasons": ["groom-report"]}})
        core.save(self.path, data)
        self.committer.lines.clear()            # only what the review notes is checked
        return item_id

    def raw(self, body, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=5)
        try:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            conn.request("POST", "/api/factory/review", body=data,
                         headers=dict({"Content-Type": "application/json"}, **(headers or {})))
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode() or "null")
        finally:
            conn.close()

    def row(self, item_id):
        return core.get_item(core.load(self.path), item_id)

    def test_accept_returns_the_status_and_notes_the_commit(self):
        a = self.waiting()
        status, body = self.raw({"id": a, "action": "accept", "since": SEEN})
        self.assertEqual(status, 200, body)
        self.assertEqual(sorted(k for k in body if k != "settled"), STATUS_KEYS)
        self.assertEqual(body["settled"], {"item": a, "action": "accept", "stage": "build",
                                           "route": "operator-merges", "status": "new"})
        self.assertEqual(body["board"]["build"][0]["id"], a)
        self.assertEqual(body["review"]["route"], {"agreed": 1, "total": 1})
        obj = self.row(a)["factory"]
        self.assertEqual((obj["stage"], obj["triage"]["confirmedBy"]), ("build", "editor"))
        self.assertEqual(self.committer.lines,
                         [f"factory: {a} accepted, route operator-merges, now at build"])

    def one_click_card(self, verdict, pending):
        """An item at decide with a split or merge groom record."""
        item_id = self.add(name="Export and email the report")
        data = core.load(self.path)
        mine, near = factory_stages.basis_hashes(core.get_item(data, item_id), data)
        core.set_factory(data, item_id, {
            "stage": "decide", "stageSince": SEEN, "attempts": {},
            "groom": {"at": "2026-12-10T10:00:00Z", "run": "r-g", "verdict": verdict,
                      "summary": "Two things in one.", "applied": False,
                      "pending": dict({"notes": "Groomed by the factory."}, **pending),
                      "basis": {"item": mine, "neighbours": near, "head": None, "paths": []}},
            "review": {"since": SEEN, "reasons": [f"groom-{verdict}"]}})
        core.save(self.path, data)
        self.committer.lines.clear()
        return item_id

    def test_accept_carries_out_a_split_and_returns_the_new_ids(self):
        a = self.one_click_card("split", {"parts": [
            {"name": "Export the report", "description": "The export."},
            {"name": "Email the report", "description": "The email."}]})
        n = int(a[3:])
        p1, p2 = f"BL-{n + 1:03d}", f"BL-{n + 2:03d}"
        status, body = self.raw({"id": a, "action": "accept", "since": SEEN})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["settled"], {"item": a, "action": "accept", "stage": None,
                                           "route": None, "status": "discarded",
                                           "split": [p1, p2]})
        self.assertEqual(self.committer.lines, [f"factory: {a} split into {p1} and {p2}"])
        self.assertEqual(self.row(a)["status"], "discarded")
        self.assertNotIn("factory", self.row(a))
        self.assertEqual([self.row(p)["name"] for p in (p1, p2)],
                         ["Export the report", "Email the report"])
        self.assertEqual(body["review"]["groom"], {"agreed": 1, "total": 1})

    def test_accept_carries_out_a_merge_and_returns_the_target(self):
        target = self.add(name="Export every report")
        a = self.one_click_card("merge", {"duplicateOf": target})
        status, body = self.raw({"id": a, "action": "accept", "since": SEEN})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["settled"], {"item": a, "action": "accept", "stage": None,
                                           "route": None, "status": "discarded",
                                           "mergedInto": target})
        self.assertEqual(self.committer.lines, [f"factory: {a} merged into {target}"])
        self.assertIn(f"Also covers {a} (Export and email the report), merged into it on ",
                      self.row(target)["notes"])

    def test_an_accept_that_leaves_passes_what_stays_on_github(self):
        a = self.one_click_card("split", {"parts": [{"name": "A", "description": "a"},
                                                    {"name": "B", "description": "b"}]})
        data = core.load(self.path)
        obj = dict(core.get_item(data, a)["factory"], pr={"state": "open", "since": "2026-12-13T00:00:00Z", "number": 5,
                   "url": "https://github.com/o/r/pull/5", "branch": "factory/BL-001-x"})
        core.set_factory(data, a, obj)
        core.save(self.path, data)
        status, body = self.raw({"id": a, "action": "accept", "since": SEEN})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["settled"]["left"], "Its pull request #5 (https://github.com/o/r/pull/5) from factory/BL-001-x stays open on GitHub: merge or close it there")
        self.assertEqual(self.committer.lines[0].split(" and ")[0],
                         f"factory: {a} split into BL-{int(a[3:]) + 1:03d}")

    def test_a_split_card_shows_the_door_it_would_carry(self):
        a = self.one_click_card("split", {"parts": [{"name": "A", "description": "a"},
                                                    {"name": "B", "description": "b"}]})
        data = core.load(self.path)
        core.edit_item(data, a, notes="Needs a database change.")
        core.save(self.path, data)
        status, body = self.req("GET", "/api/factory")
        self.assertEqual(status, 200, body)
        [entry] = body["board"]["decide"]
        self.assertEqual(entry["oneClickDoor"]["name"], "schema")

    def test_a_split_or_merge_with_a_stale_since_is_a_409_that_writes_nothing(self):
        target = self.add(name="Export every report")
        for verdict, pending in (("split", {"parts": [{"name": "A", "description": "a"},
                                                      {"name": "B", "description": "b"}]}),
                                 ("merge", {"duplicateOf": target})):
            with self.subTest(verdict=verdict):
                a = self.one_click_card(verdict, pending)
                before = self.path.read_bytes()
                status, body = self.raw({"id": a, "action": "accept",
                                         "since": "2026-12-09T08:00:00Z"})
                self.assertEqual(status, 409, body)
                self.assertEqual(self.path.read_bytes(), before)
                self.assertEqual(self.committer.lines, [])

    def test_a_refused_split_is_a_400_with_the_message(self):
        a = self.one_click_card("split", {"parts": [{"name": "A", "description": "a"},
                                                    {"name": "B", "description": "b"}]})
        data = core.load(self.path)
        core.edit_item(data, a, name="Export the report only")
        core.save(self.path, data)
        before = self.path.read_bytes()
        status, body = self.raw({"id": a, "action": "accept", "since": SEEN})
        self.assertEqual(status, 400)
        self.assertEqual(body["error"], f"{a}: it changed since it was groomed; send it back "
                                        "to be groomed again")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.committer.lines, [])

    def test_every_action_and_option(self):
        a, b, c = self.waiting(), self.waiting(), self.waiting()
        self.assertEqual(self.raw({"id": a, "action": "accept", "route": "needs-decisions",
                                   "groom": False, "since": SEEN})[0], 200)
        self.assertEqual(self.row(a)["factory"]["stage"], "questions")
        self.assertEqual(self.row(a)["notes"], "")
        self.assertEqual(self.raw({"id": b, "action": "send-back", "note": "Check it.",
                                   "since": SEEN})[0], 200)
        self.assertEqual(self.row(b)["factory"]["concern"], "Check it.")
        self.assertEqual(self.raw({"id": c, "action": "remove", "since": SEEN})[0], 200)
        self.assertNotIn("factory", self.row(c))
        self.assertEqual(factory_store.load_config(self.path)["stages"]["select"]["exclude"],
                         [c])
        self.assertEqual(len(self.committer.lines), 3)

    def test_a_bad_body_is_a_400_that_takes_no_lock(self):
        a = self.waiting()
        before = self.path.read_bytes()
        cases = [
            (b"not json", "not valid JSON"),
            ({"action": "accept"}, "id must be"),
            ({"id": 7, "action": "accept"}, "id must be"),
            ({"id": a, "action": "approve"}, "action must be accept, send-back or remove"),
            ({"id": a}, "action must be accept, send-back or remove"),
            ({"id": a, "action": "accept", "route": "fast", "since": SEEN}, "route must be one of"),
            ({"id": a, "action": "accept", "groom": "no", "since": SEEN},
             "groom must be true or false"),
            ({"id": a, "action": "send-back", "note": 5, "since": SEEN}, "note must be a string"),
            ({"id": a, "action": "send-back", "note": "x" * 501, "since": SEEN},
             "the note must be at most 500 characters"),
            ({"id": a, "action": "accept"}, "since must be a string"),
            ({"id": a, "action": "remove", "since": None}, "since must be a string"),
            ({"id": a, "action": "accept", "since": 5}, "since must be a string"),
            ({"id": a, "action": "send-back", "since": SEEN}, "a send-back needs a note"),
            ({"id": a, "action": "remove", "groom": False, "since": SEEN},
             "a route and groom=false go only with accept"),
        ]
        with core.write_lock(self.path):            # a bad body never waits for it
            for body, message in cases:
                with self.subTest(body=body):
                    status, answer = self.raw(body)
                    self.assertEqual(status, 400)
                    self.assertIn(message, answer["error"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.committer.lines, [])

    def test_a_refusal_from_the_review_is_a_400(self):
        a = self.waiting()
        status, body = self.raw({"id": a, "action": "send-back", "since": SEEN})
        self.assertEqual(status, 400)
        self.assertIn("a send-back needs a note", body["error"])
        status, body = self.raw({"id": "BL-999", "action": "remove", "since": SEEN})
        self.assertEqual(status, 400)
        self.assertEqual(self.committer.lines, [])

    def test_a_rewrite_over_text_changed_since_the_groom_is_a_400_with_the_message(self):
        a = self.waiting()
        data = core.load(self.path)
        obj = core.get_item(data, a)["factory"]
        obj["groom"].update(verdict="revise", pending={"changes": {"name": "Export as CSV"}},
                            basis={"item": "0" * 64, "neighbours": "0" * 64, "head": None,
                                   "paths": []})
        core.set_factory(data, a, obj)
        core.save(self.path, data)
        before = self.path.read_bytes()
        status, body = self.raw({"id": a, "action": "accept", "since": SEEN})
        self.assertEqual(status, 400)
        self.assertIn("the item's text changed since the groom read it", body["error"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.committer.lines, [])

    def test_a_cross_site_origin_is_refused(self):
        a = self.waiting()
        before = self.path.read_bytes()
        status, body = self.raw({"id": a, "action": "remove", "since": SEEN},
                                {"Origin": "http://evil.example"})
        self.assertEqual(status, 403)
        self.assertEqual(body, {"error": "cross-site request refused"})
        self.assertEqual(self.path.read_bytes(), before)

    def test_the_write_lock_is_taken_once(self):
        a = self.waiting()
        taken, real = [], core.write_lock

        def counting(path):
            taken.append(path)
            return real(path)

        with mock.patch.object(core, "write_lock", counting):
            status, body = self.raw({"id": a, "action": "accept", "since": SEEN})
        self.assertEqual(status, 200, body)
        self.assertEqual(len(taken), 1)

    def test_the_route_waits_for_another_process_holding_the_lock(self):
        a = self.waiting()
        result = {}

        def post():
            result["r"] = self.raw({"id": a, "action": "accept", "since": SEEN})

        with core.write_lock(self.path):
            worker = threading.Thread(target=post, daemon=True)
            worker.start()
            worker.join(0.5)
            self.assertTrue(worker.is_alive(), "the review did not wait for the write lock")
            self.assertEqual(self.row(a)["factory"]["stage"], "decide")
        worker.join(10)
        self.assertEqual(result["r"][0], 200)

    def test_a_config_that_cannot_be_saved_is_a_400_and_the_row_is_still_noted(self):
        a = self.waiting()
        with mock.patch.object(factory_store, "write_json", side_effect=OSError("read-only")):
            status, body = self.raw({"id": a, "action": "remove", "since": SEEN})
        self.assertEqual(status, 400)
        self.assertIn("could not be added to stages.select.exclude", body["error"])
        self.assertNotIn("factory", self.row(a))
        self.assertEqual(self.committer.lines, [f"factory: {a} removed"])

    def test_a_since_that_is_not_the_items_is_a_409_that_writes_nothing(self):
        a = self.waiting()
        before = self.path.read_bytes()
        for body in ({"id": a, "action": "accept", "since": "2026-12-09T08:00:00Z"},
                     {"id": a, "action": "send-back", "note": "x", "since": ""},
                     {"id": a, "action": "remove", "since": "2026-12-10T11:00:01Z"}):
            with self.subTest(body=body):
                status, answer = self.raw(body)
                self.assertEqual(status, 409, answer)
                self.assertEqual(answer["error"],
                                 f"{a} changed since you looked (it is now at decide since "
                                 f"{SEEN}); look at it again before you decide")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.committer.lines, [])

    def test_the_note_is_measured_after_stripping(self):
        a = self.waiting()
        status, body = self.raw({"id": a, "action": "send-back", "note": " " + "x" * 500 + "  ",
                                 "since": SEEN})
        self.assertEqual(status, 200, body)
        self.assertEqual(self.row(a)["factory"]["concern"], "x" * 500)

    def test_a_damaged_groom_record_is_answered(self):
        a = self.waiting()
        data = core.load(self.path)
        obj = core.get_item(data, a)["factory"]
        obj["groom"]["pending"] = {"changes": {"description": ["a list"]}}
        core.set_factory(data, a, obj)
        core.save(self.path, data)
        status, body = self.raw({"id": a, "action": "accept", "since": SEEN})
        self.assertEqual(status, 400)
        self.assertIn(f"{a}: the groom record is damaged", body["error"])
        self.assertEqual(self.committer.lines, [])

    def test_any_exception_from_the_review_is_answered(self):
        a = self.waiting()
        with mock.patch.object(server.factory_intake, "review", side_effect=KeyError("commit")):
            status, body = self.raw({"id": a, "action": "accept", "since": SEEN})
        self.assertEqual(status, 500)
        self.assertIn("KeyError", body["error"])
        self.assertEqual(self.committer.lines, [])
        status, body = self.raw({"id": a, "action": "accept", "since": SEEN})   # still serving
        self.assertEqual(status, 200, body)

    def test_the_status_is_worked_out_after_the_write_lock_is_released(self):
        a = self.waiting()
        seen, real = [], factory.status

        def status(*args, **kw):
            seen.append((self.committer.lock.locked(), _flock_held(self.path.parent)))
            return real(*args, **kw)

        with mock.patch.object(server.factory, "status", status):
            code, body = self.raw({"id": a, "action": "accept", "since": SEEN})
        self.assertEqual(code, 200, body)
        self.assertEqual(seen, [(False, False)])
        self.assertEqual(body["settled"]["stage"], "build")

    def test_a_send_back_because_the_card_is_out_of_date(self):
        a = self.waiting()
        status, body = self.raw({"id": a, "action": "send-back", "note": "Look again.",
                                 "since": SEEN, "stale": True})
        self.assertEqual(status, 200, body)
        event = factory_events.recent(self.path, 1)[0]
        self.assertEqual((event["type"], event["outOfDate"]), ("review-settled", True))

    def test_stale_must_be_true_or_false(self):
        a = self.waiting()
        before = self.path.read_bytes()
        status, body = self.raw({"id": a, "action": "send-back", "note": "x", "since": SEEN,
                                 "stale": "yes"})
        self.assertEqual(status, 400)
        self.assertIn("stale must be true or false", body["error"])
        self.assertEqual(self.path.read_bytes(), before)


DECIDE_SINCE = "2026-12-18T10:00:00Z"
FORMATS = [{"key": "a", "label": "CSV", "leadsTo": "Spreadsheets open it."},
           {"key": "b", "label": "JSON", "leadsTo": "Scripts read it."}]
ASSUMED = {"question": "Where does the export live?", "answer": "Beside the report module.",
           "source": None}


def a_decision(n, reversible=True):
    return {"id": f"Q{n}", "question": f"Which format does export {n} use?",
            "context": "The format decides what the downstream tool can read.",
            "options": [dict(o) for o in FORMATS], "recommended": "a",
            "reversible": reversible, "door": None if reversible else "money",
            "raisedAt": DECIDE_SINCE, "raisedBy": "factory",
            "deadline": "2026-12-20T10:00:00Z" if reversible else None}


class _Waiting(_Served):
    """Items at decide with decision records, as the screen leaves them."""

    def prepare(self):
        self.committer = _NotingCommitter()

    def waiting(self, decided=(1, 2), assumed=(ASSUMED,)):
        data = core.load(self.path)
        item = core.add_item(data, name="Export the report")
        core.set_factory(data, item["id"], {
            "stage": "decide", "stageSince": DECIDE_SINCE, "attempts": {},
            "questions": {"at": DECIDE_SINCE, "run": "r-q", "asked": len(decided),
                          "assumed": len(assumed), "answered": 0, "dropped": 0,
                          "screenedAt": DECIDE_SINCE, "screenRun": "r-s"},
            "decisions": [a_decision(n) for n in decided],
            "assumptions": [dict(a) for a in assumed]})
        core.save(self.path, data)
        return item["id"]

    def raw(self, route, body, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=5)
        try:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            conn.request("POST", route, body=data,
                         headers=dict({"Content-Type": "application/json"}, **(headers or {})))
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode() or "null")
        finally:
            conn.close()

    def decide(self, body, headers=None):
        return self.raw("/api/factory/decide", body, headers)

    def obj(self, item_id):
        return core.get_item(core.load(self.path), item_id)["factory"]

    def precedents(self):
        import factory_precedents
        return factory_precedents.load(self.path)["precedents"]


DRAWING = {
    "headline": "Password reset: one new screen",
    "changes": "Somebody who forgot a password can ask for a new one.",
    "why": "One field is all it needs.",
    "considered": "A box on top of the sign-in page: it hides the error text.",
    "screens": [{
        "name": "Reset password", "state": "new", "reach": "The link under the sign-in form.",
        "file": "src/app.py",
        "areas": [{"place": "main", "parts": [
            {"kind": "heading", "label": "Reset your password", "new": True},
            {"kind": "field", "label": "Email", "new": True},
            {"kind": "button", "label": "Send link", "new": True, "beside": True,
             "does": "Sends the email and says so."}]}],
        "states": [{"when": "No account", "shows": "The same message, so nobody learns more."}]}]}
WIREFRAME = dict(DRAWING, at="2026-12-25T10:00:00Z", run="r-wireframe", round=1)


class _Drawn(_Waiting):
    """An item at decide with a drawing nobody approved."""

    def drawn(self, **over):
        a = self.waiting(decided=(), assumed=())
        data = core.load(self.path)
        obj = dict(core.get_item(data, a)["factory"], wireframe=WIREFRAME, **over)
        core.set_factory(data, a, obj)
        core.save(self.path, data)
        return a


class FactoryDrawingRouteTest(_Drawn):
    """POST /api/factory/drawing: the operator approves a drawing, asks for
    changes or asks for a mock page of it."""

    def post(self, body):
        return self.raw("/api/factory/drawing", body)

    def test_approve(self):
        a = self.drawn()
        status, body = self.post({"id": a, "since": DECIDE_SINCE, "action": "approve"})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["settled"], {
            "item": a, "action": "approve", "stage": "build",
            "summary": "the drawing is approved, now at build"})
        self.assertEqual(self.obj(a)["wireframe"]["approved"]["via"], "tab")
        self.assertEqual(self.committer.lines,
                         [f"factory: {a} the drawing is approved, now at build"])
        kinds = [e["type"] for e in factory_events.recent(self.path, 5)]
        self.assertEqual(kinds, ["stage-advanced", "wireframe-approved"])       # newest first

    def test_change(self):
        a = self.drawn()
        status, body = self.post({"id": a, "since": DECIDE_SINCE, "action": "change",
                                  "note": "Bigger button."})
        self.assertEqual((status, body["settled"]["action"]), (200, "change"), body)
        self.assertEqual(self.obj(a)["stage"], "wireframe")

    def switched(self, mode):
        cfg = factory_store.load_config(self.path)
        cfg["stages"]["wireframe"]["mode"] = mode
        factory_store.save_config(self.path, cfg)

    def test_a_mock_page_is_asked_for(self):
        a = self.drawn()
        self.switched("on")
        status, body = self.post({"id": a, "since": DECIDE_SINCE, "action": "mock"})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["settled"], {
            "item": a, "action": "mock", "stage": "wireframe",
            "summary": "a mock page is asked for, the drawing comes back to you with it"})
        self.assertEqual(self.obj(a)["wireframe"]["mock"]["state"], "asked")
        self.assertEqual(self.committer.lines, [
            f"factory: {a} a mock page is asked for, the drawing comes back to you with it"])
        [entry] = body["board"]["wireframe"]
        self.assertEqual(entry["drawingAsk"]["state"], "mock")

    def test_with_drawings_off_no_mock_page_is_asked_for_and_nothing_moves(self):
        a = self.drawn()
        self.switched("off")
        before = self.path.read_bytes()
        status, body = self.post({"id": a, "since": DECIDE_SINCE, "action": "mock"})
        self.assertEqual((status, body), (400, {"error": factory_asks.MOCK_REFUSED["off"]}))
        self.assertEqual((self.path.read_bytes(), self.committer.lines), (before, []))

    def test_a_save_that_fails_is_a_400_and_no_commit_line(self):
        a = self.drawn()
        before = self.path.read_bytes()
        for error in (core.BacklogError("the row is full"), OSError("read-only")):
            for body in ({"action": "approve"}, {"action": "change", "note": "Bigger."}):
                with self.subTest(error=str(error), body=body), \
                        mock.patch.object(core, "save", side_effect=error):
                    status, answer = self.post(dict(body, id=a, since=DECIDE_SINCE))
                self.assertEqual((status, answer), (400, {"error": str(error)}))
        self.assertEqual((self.path.read_bytes(), self.committer.lines), (before, []))

    def test_a_damaged_row_is_a_400(self):
        for words, change in (("no name", lambda row: row.pop("name")),
                              ("decisions", lambda row: row["factory"].update(decisions=5)),
                              ("factory", lambda row: row.update(factory=[1]))):
            with self.subTest(words=words):
                self.path.unlink()
                core.init(self.path)
                a = self.drawn()
                data = json.loads(self.path.read_text())
                change(data["items"][0])
                self.path.write_text(json.dumps(data))
                status, body = self.post({"id": a, "since": DECIDE_SINCE, "action": "approve"})
                self.assertEqual(status, 400, body)
                self.assertNotIn("\n", body["error"])
        self.assertEqual(self.committer.lines, [])

    def test_a_stale_card_gets_409_and_changes_nothing(self):
        a = self.drawn()
        before = self.path.read_bytes()
        status, body = self.post({"id": a, "since": "2020-01-01T00:00:00Z", "action": "approve"})
        self.assertEqual(status, 409, body)
        self.assertEqual((self.path.read_bytes(), self.committer.lines), (before, []))

    def test_bad_bodies(self):
        a = self.drawn()
        good = {"id": a, "since": DECIDE_SINCE, "action": "approve"}
        for change, words in (
                ({"action": "draw"}, "action must be approve, change or mock"),
                ({"action": None}, "action must be approve, change or mock"),
                ({"action": "mock", "note": "x"}, "note goes only with change"),
                ({"note": "x"}, "note goes only with change"),
                ({"action": "change"}, "asking for changes needs a note"),
                ({"action": "change", "note": 5}, "note must be a string"),
                ({"action": "change", "note": "x" * 501}, "at most 500 characters"),
                ({"since": None}, "since must be a string"),
                ({"id": ""}, "id must be a non-empty string"),
                ({"mock": True}, "unknown field: mock")):
            with self.subTest(change=change):
                status, body = self.post(dict(good, **change))
                self.assertEqual(status, 400)
                self.assertIn(words, body["error"])
        self.assertEqual(self.obj(a)["stage"], "decide")


class FactoryNoteRouteTest(_Served):
    """POST /api/factory/note: what the operator does with the weekly note."""
    AT = "2026-12-28T08:00:00Z"

    def prepare(self):
        self.committer = _NotingCommitter()
        cfg = factory_store.load_config(self.path)
        cfg["stages"]["note"]["mode"] = "on"
        factory_store.save_config(self.path, cfg)
        one = {"kind": "failed", "count": 2, "items": ["BL-009"], "costUsd": None,
               "keeps": "It keeps failing.", "do": "Mend it."}
        factory_store.write_json(factory_store.note_path(self.path), {
            "version": 1, "week": "2026-12-28", "note": {
                "at": self.AT, "from": "2026-12-21T08:00:00Z", "to": self.AT, "signs": 2,
                "suggestions": [dict(one, key="failed-1", about="project", name="Mend it",
                                     description="In the build file."),
                                dict(one, key="failed-2", about="factory")]}})

    def post(self, **body):
        return self.raw("/api/factory/note", body)

    def raw(self, route, body):
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=10)
        try:
            conn.request("POST", route, body=json.dumps(body).encode(),
                         headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode() or "null")
        finally:
            conn.close()

    def items(self):
        return core.load(self.path)["items"]

    def test_a_suggestion_is_added_once(self):
        for _ in range(2):
            status, body = self.post(action="add", note=self.AT, sign="failed-1")
            self.assertEqual(status, 200, body)
            self.assertEqual(body["settled"], {"action": "add", "item": "BL-001", "summary":
                                               "This is BL-001 in the backlog now."})
        self.assertEqual([i["name"] for i in self.items()], ["Mend it"])
        self.assertEqual(self.committer.lines, ["BL-001: added from the weekly note"])
        [first] = body["note"]["note"]["groups"][0]["suggestions"]
        self.assertEqual((first["item"], first["canAdd"]), ("BL-001", False))
        kinds = [(e["type"], e["by"]) for e in factory_events.recent(self.path, 5)]
        self.assertEqual(kinds, [("note-added", "editor")])

    def test_turned_down_and_asked_for(self):
        status, body = self.post(action="dismiss", note=self.AT, sign="failed-2")
        self.assertEqual((status, body["settled"]["item"]), (200, None), body)
        self.assertIn("at least 4 times", body["settled"]["summary"])
        status, body = self.post(action="write")
        self.assertEqual((status, body["note"]["canAsk"]), (200, False), body)
        self.assertEqual(self.committer.lines, [])      # no committed file was written

    def test_another_note_since_is_a_conflict(self):
        for action in ("add", "dismiss"):
            status, body = self.post(action=action, note="2026-12-21T08:00:00Z", sign="failed-1")
            self.assertEqual(status, 409, body)
            self.assertIn("another note", body["error"])
        self.assertEqual(self.items(), [])

    def test_a_bad_body_is_refused(self):
        for body in ({}, {"action": "x"}, {"action": ["add"]}, {"action": "add"},
                     {"action": "add", "note": self.AT, "sign": 5},
                     {"action": "add", "note": self.AT, "sign": ""},
                     {"action": "write", "note": self.AT},
                     {"action": "add", "note": self.AT, "sign": "failed-1", "item": "BL-002"},
                     {"action": "add", "note": self.AT, "sign": "failed-2"},
                     {"action": "add", "note": self.AT, "sign": "failed-3"}):
            status, answer = self.raw("/api/factory/note", body)
            self.assertEqual(status, 400, (body, answer))
        self.assertEqual((self.items(), self.committer.lines), ([], []))

    def test_switched_off_nothing_can_be_done(self):
        cfg = factory_store.load_config(self.path)
        cfg["stages"]["note"]["mode"] = "off"
        factory_store.save_config(self.path, cfg)
        for body in ({"action": "write"}, {"action": "add", "note": self.AT, "sign": "failed-1"}):
            status, answer = self.raw("/api/factory/note", body)
            self.assertEqual(status, 400)
            self.assertIn("switched off", answer["error"])


class FactoryMockRouteTest(_Drawn):
    """GET /api/factory/mock: the page, checked again and locked in."""

    RUN = "20261226T101500Z-wireframe-BL-001"
    PAGE = "<!doctype html>\n<style>p{color:#123}</style><h1>Reset</h1><button type=\"button\">Send</button>"

    def made(self, run=RUN):
        a = self.drawn()
        self.assertEqual(a, "BL-001")
        data = core.load(self.path)
        obj = core.get_item(data, a)["factory"]
        obj["wireframe"] = dict(obj["wireframe"], mock={
            "state": "made", "at": "2026-12-26T10:20:00Z", "run": run})
        core.set_factory(data, a, obj)
        core.save(self.path, data)
        return a

    def page(self, query="?id=BL-001", host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=5)
        try:
            conn.request("GET", "/api/factory/mock" + query, headers={"Host": host} if host else {})
            resp = conn.getresponse()
            return resp.status, dict(resp.getheaders()), resp.read().decode()
        finally:
            conn.close()

    def folder(self):
        folder = factory_store.runs_dir(self.path) / self.RUN
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def test_the_page_is_served_under_its_policy(self):
        self.made()
        (self.folder() / factory_mock.PAGE_FILE).write_text(self.PAGE)
        before = self.path.read_bytes()
        status, headers, text = self.page()
        self.assertEqual((status, text), (200, factory_mock.checked(self.PAGE)[0]))
        self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
        self.assertEqual(headers["Content-Security-Policy"],
                         "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
                         "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual((self.path.read_bytes(), self.committer.lines), (before, []))

    def test_what_is_not_there_or_not_allowed_is_one_plain_sentence(self):
        self.made()
        page = self.folder() / factory_mock.PAGE_FILE
        page.write_text("<h1>Hi</h1><script>alert(1)</script>")      # changed since it was made
        for query in ("?id=BL-001", "", "?id=", "?id=BL-999", "?id=../../etc/passwd", "?id=BL-001%00"):
            with self.subTest(query=query):
                status, headers, text = self.page(query)
                self.assertEqual((status, text), (404, factory_asks.MOCK_NOT_SERVED))
                self.assertEqual(headers["Content-Type"], "text/plain; charset=utf-8")
                self.assertIn("sandbox", headers["Content-Security-Policy"])
        page.unlink()
        self.assertEqual(self.page()[0], 404)

    def test_a_run_name_of_a_wrong_shape_opens_nothing(self):
        self.made(run="../../../../somewhere")
        with mock.patch.object(factory_mock.os, "open", side_effect=AssertionError("opened")):
            self.assertEqual(self.page()[0], 404)

    def test_a_damaged_backlog_is_a_404(self):
        self.made()
        self.path.write_text("{")
        self.assertEqual(self.page()[0::2], (404, factory_asks.MOCK_NOT_SERVED))

    def test_a_foreign_host_is_refused(self):
        self.made()
        (self.folder() / factory_mock.PAGE_FILE).write_text(self.PAGE)
        self.assertEqual(self.page(host="evil.example")[0], 403)


class FactoryDecideRouteTest(_Waiting):
    """POST /api/factory/decide: the operator answers, disputes or continues."""

    def test_an_option_answers_and_the_line_is_noted(self):
        a = self.waiting()
        status, body = self.decide({"id": a, "since": DECIDE_SINCE, "decision": "Q1",
                                    "option": "b"})
        self.assertEqual(status, 200, body)
        self.assertEqual(sorted(k for k in body if k != "settled"), STATUS_KEYS)
        self.assertEqual(body["settled"], {"item": a, "decision": "Q1", "stage": "decide",
                                           "summary": "Q1 answered, now at decide"})
        answer = self.obj(a)["decisions"][0]["answer"]
        self.assertEqual((answer["option"], answer["by"], answer["via"], answer["precedent"]),
                         ("b", "operator", "tab", "D-001"))
        self.assertEqual(body["precedents"][0]["id"], "D-001")
        self.assertEqual(self.committer.lines, [f"factory: {a} Q1 answered, now at decide"])

    def test_a_written_answer_with_a_note_and_no_precedent(self):
        a = self.waiting()
        status, body = self.decide({"id": a, "since": DECIDE_SINCE, "decision": "Q2",
                                    "text": "Plain text.", "note": "Simplest.",
                                    "precedent": False})
        self.assertEqual(status, 200, body)
        answer = self.obj(a)["decisions"][1]["answer"]
        self.assertEqual((answer["text"], answer["note"]), ("Plain text.", "Simplest."))
        self.assertNotIn("precedent", answer)
        self.assertEqual(self.precedents(), [])

    def test_an_assumption_is_disputed_by_its_number(self):
        a = self.waiting(decided=(1,))
        status, body = self.decide({"id": a, "since": DECIDE_SINCE, "assumption": 1,
                                    "text": "In the API module."})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["settled"]["decision"], "Q2")
        # The tab's notice is built from the summary: it names the assumption it was.
        self.assertEqual(body["settled"]["summary"], "assumption 1 is now Q2, answered, now at decide")
        obj = self.obj(a)
        self.assertEqual(obj["assumptions"], [])
        self.assertEqual(obj["decisions"][1]["answer"]["text"], "In the API module.")
        self.assertEqual(self.committer.lines,
                         [f"factory: {a} assumption 1 is now Q2, answered, now at decide"])

    def test_continue_confirms(self):
        a = self.waiting(decided=())
        status, body = self.decide({"id": a, "since": DECIDE_SINCE, "continue": True})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["settled"], {"item": a, "decision": None, "stage": "build",
                                           "summary": "confirmed, now at build"})
        self.assertEqual(body["board"]["build"][0]["id"], a)
        self.assertEqual(self.committer.lines, [f"factory: {a} confirmed, now at build"])

    def test_a_bad_body_is_a_400_that_takes_no_lock(self):
        a = self.waiting()
        s = DECIDE_SINCE
        cases = [
            (b"not json", "not valid JSON"),
            ({"since": s, "continue": True}, "id must be"),
            ({"id": 7, "since": s, "continue": True}, "id must be"),
            ({"id": a, "continue": True}, "since must be a string"),
            ({"id": a, "since": None, "continue": True}, "since must be a string"),
            ({"id": a, "since": s}, "give one of"),
            ({"id": a, "since": s, "decision": "Q1"}, "give one of"),
            ({"id": a, "since": s, "decision": "Q1", "option": "a", "text": "x"}, "give one of"),
            ({"id": a, "since": s, "option": "a"}, "give one of"),
            ({"id": a, "since": s, "continue": True, "decision": "Q1", "option": "a"},
             "give one of"),
            ({"id": a, "since": s, "assumption": 1}, "give one of"),
            ({"id": a, "since": s, "assumption": 1, "text": "x", "decision": "Q1"},
             "give one of"),
            ({"id": a, "since": s, "assumption": 1, "text": "x", "option": "a"}, "give one of"),
            ({"id": a, "since": s, "continue": True, "note": "x"},
             "note and precedent go only with"),
            ({"id": a, "since": s, "continue": True, "precedent": True},
             "note and precedent go only with"),
            ({"id": a, "since": s, "continue": "yes"}, "continue must be true or false"),
            ({"id": a, "since": s, "decision": 1, "option": "a"}, "decision must be a string"),
            ({"id": a, "since": s, "decision": "Q1", "option": 1}, "option must be a string"),
            ({"id": a, "since": s, "decision": "Q1", "text": 1}, "text must be a string"),
            ({"id": a, "since": s, "assumption": True, "text": "x"},
             "assumption must be a whole number"),
            ({"id": a, "since": s, "assumption": "1", "text": "x"},
             "assumption must be a whole number"),
            ({"id": a, "since": s, "decision": "Q1", "option": "a", "note": 5},
             "note must be a string"),
            ({"id": a, "since": s, "decision": "Q1", "option": "a", "precedent": "no"},
             "precedent must be true or false"),
            ({"id": a, "since": s, "decision": "Q1", "option": "a", "via": "cli"},
             "unknown field: via"),
            # change goes only with an answer to a decision, and only as true;
            # question only with a disputed assumption, and only as a string.
            ({"id": a, "since": s, "continue": True, "change": True}, "unknown field: change"),
            ({"id": a, "since": s, "assumption": 1, "text": "x", "change": True},
             "unknown field: change"),
            ({"id": a, "since": s, "decision": "Q1", "option": "a", "change": False},
             "change must be true"),
            ({"id": a, "since": s, "decision": "Q1", "option": "a", "change": "yes"},
             "change must be true"),
            ({"id": a, "since": s, "decision": "Q1", "option": "a", "question": "Q?"},
             "unknown field: question"),
            ({"id": a, "since": s, "continue": True, "question": "Q?"},
             "unknown field: question"),
            ({"id": a, "since": s, "assumption": 1, "text": "x", "question": 5},
             "question must be a string"),
        ]
        before = self.path.read_bytes()
        with core.write_lock(self.path):            # a bad body never waits for it
            for body, message in cases:
                with self.subTest(body=body):
                    status, answer = self.decide(body)
                    self.assertEqual(status, 400, answer)
                    self.assertIn(message, answer["error"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.committer.lines, [])

    def test_a_refusal_from_the_decision_is_a_400(self):
        a = self.waiting()
        before = self.path.read_bytes()
        for body, message in (
                ({"decision": "Q1", "option": "z"}, f"{a} Q1 has no option 'z'"),
                ({"decision": "Q9", "option": "a"}, f"{a} has no decision Q9"),
                ({"continue": True}, f"{a} has 2 open decisions: answer them first"),
                ({"assumption": 2, "text": "x"}, f"{a} has no assumption 2 (it has 1)")):
            with self.subTest(body=body):
                status, answer = self.decide(dict(body, id=a, since=DECIDE_SINCE))
                self.assertEqual(status, 400, answer)
                self.assertIn(message, answer["error"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.committer.lines, [])

    def test_a_since_the_item_moved_from_is_a_409_that_writes_nothing(self):
        a = self.waiting()
        before = self.path.read_bytes()
        for body in ({"decision": "Q1", "option": "a"}, {"assumption": 1, "text": "x"},
                     {"continue": True}):
            with self.subTest(body=body):
                status, answer = self.decide(dict(body, id=a, since="2026-12-17T00:00:00Z"))
                self.assertEqual(status, 409, answer)
                self.assertEqual(answer["error"],
                                 f"{a} changed since you looked (it is now at decide since "
                                 f"{DECIDE_SINCE}); look at it again before you answer")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.precedents(), [])
        self.assertEqual(self.committer.lines, [])

    def test_an_answer_given_since_is_a_409_and_only_change_replaces_it(self):
        a = self.waiting()
        status, body = self.decide({"id": a, "since": DECIDE_SINCE, "decision": "Q1",
                                    "option": "a"})
        self.assertEqual(status, 200, body)
        first = self.obj(a)["decisions"][0]["answer"]
        before = self.path.read_bytes()
        for again in ({"option": "b"}, {"text": "Plain text."}):
            with self.subTest(again=again):
                status, answer = self.decide(dict(again, id=a, since=DECIDE_SINCE,
                                                  decision="Q1"))
                self.assertEqual(status, 409, answer)
                self.assertEqual(answer["error"],
                                 f"{a} Q1 was already answered by you via tab at "
                                 f"{first['at']}; nothing was changed. Look at it again: "
                                 "Change replaces an answer")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual([p["id"] for p in self.precedents()], ["D-001"])
        status, body = self.decide({"id": a, "since": DECIDE_SINCE, "decision": "Q1",
                                    "option": "b", "change": True})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["settled"]["summary"], "Q1 answer changed, now at decide")
        self.assertEqual(self.obj(a)["decisions"][0]["answer"]["option"], "b")
        self.assertEqual(self.committer.lines, [f"factory: {a} Q1 answered, now at decide",
                                                f"factory: {a} Q1 answer changed, now at decide"])

    def test_change_on_an_open_decision_answers_it(self):
        a = self.waiting()
        status, body = self.decide({"id": a, "since": DECIDE_SINCE, "decision": "Q1",
                                    "option": "b", "change": True})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["settled"]["summary"], "Q1 answered, now at decide")

    def test_a_dispute_names_the_question_it_was_looking_at(self):
        a = self.waiting(decided=(1,), assumed=(ASSUMED, dict(ASSUMED, question="Who sees it?")))
        before = self.path.read_bytes()
        status, answer = self.decide({"id": a, "since": DECIDE_SINCE, "assumption": 1,
                                      "text": "x", "question": "Who sees it?"})
        self.assertEqual(status, 409, answer)
        self.assertIn(f"{a}: the assumptions changed since you looked", answer["error"])
        self.assertEqual(self.path.read_bytes(), before)
        status, body = self.decide({"id": a, "since": DECIDE_SINCE, "assumption": 2,
                                    "text": "Admins.", "question": "Who sees it?"})
        self.assertEqual(status, 200, body)
        self.assertEqual(self.obj(a)["assumptions"], [ASSUMED])
        self.assertEqual(self.obj(a)["decisions"][1]["question"], "Who sees it?")

    def test_a_cross_site_origin_is_refused(self):
        a = self.waiting()
        before = self.path.read_bytes()
        status, body = self.decide({"id": a, "since": DECIDE_SINCE, "decision": "Q1",
                                    "option": "a"}, {"Origin": "http://evil.example"})
        self.assertEqual(status, 403)
        self.assertEqual(body, {"error": "cross-site request refused"})
        self.assertEqual(self.path.read_bytes(), before)

    def test_the_write_lock_is_taken_once(self):
        a = self.waiting()
        taken, real = [], core.write_lock

        def counting(path):
            taken.append(path)
            return real(path)

        with mock.patch.object(core, "write_lock", counting):
            status, body = self.decide({"id": a, "since": DECIDE_SINCE, "decision": "Q1",
                                        "option": "a"})
        self.assertEqual(status, 200, body)
        self.assertEqual(len(taken), 1)

    def test_a_precedent_that_cannot_be_kept_is_a_400_and_the_answer_is_noted(self):
        import factory_precedents
        a = self.waiting()
        with mock.patch.object(factory_precedents, "add",
                               side_effect=core.BacklogError("disk full")):
            status, body = self.decide({"id": a, "since": DECIDE_SINCE, "decision": "Q1",
                                        "option": "a"})
        self.assertEqual(status, 400)
        self.assertIn("the answer is saved, but no precedent was kept: disk full",
                      body["error"])
        self.assertEqual(self.obj(a)["decisions"][0]["answer"]["option"], "a")
        self.assertEqual(self.committer.lines, [f"factory: {a} Q1 answered, now at decide"])

    def test_any_exception_from_the_decision_is_answered(self):
        a = self.waiting()
        with mock.patch.object(server.factory_decisions, "answer",
                               side_effect=KeyError("options")):
            status, body = self.decide({"id": a, "since": DECIDE_SINCE, "decision": "Q1",
                                        "option": "a"})
        self.assertEqual(status, 500)
        self.assertIn("KeyError", body["error"])
        self.assertEqual(self.committer.lines, [])

    def test_the_status_is_worked_out_after_the_write_lock_is_released(self):
        a = self.waiting()
        seen, real = [], factory.status

        def status(*args, **kw):
            seen.append((self.committer.lock.locked(), _flock_held(self.path.parent)))
            return real(*args, **kw)

        with mock.patch.object(server.factory, "status", status):
            code, body = self.decide({"id": a, "since": DECIDE_SINCE, "decision": "Q1",
                                      "option": "a"})
        self.assertEqual(code, 200, body)
        self.assertEqual(seen, [(False, False)])


class FactoryRetireRouteTest(_Waiting):
    """POST /api/factory/precedents/retire."""

    def seed(self):
        import factory_precedents
        doc = factory_precedents.load(self.path)
        factory_precedents.add(self.path, doc, "BL-009", "Which format?", "CSV.", None,
                               factory_store.parse_iso("2026-12-11T09:00:00Z"))

    def retire(self, body, headers=None):
        return self.raw("/api/factory/precedents/retire", body, headers)

    def test_retire(self):
        self.seed()
        status, body = self.retire({"id": "D-001"})
        self.assertEqual(status, 200, body)
        self.assertEqual(sorted(k for k in body if k != "retired"), STATUS_KEYS)
        self.assertEqual(body["retired"], "D-001")
        self.assertIsNotNone(body["precedents"][0]["retiredAt"])
        self.assertIsNotNone(self.precedents()[0]["retiredAt"])
        self.assertEqual(self.committer.lines, ["factory: precedent D-001 retired"])

    def test_a_bad_body_or_an_unknown_precedent_is_a_400(self):
        self.seed()
        before = factory_store.precedents_path(self.path).read_bytes()
        for body, message in (({}, "id must be"), ({"id": 1}, "id must be"),
                              ({"id": "D-009"}, "no precedent D-009")):
            with self.subTest(body=body):
                status, answer = self.retire(body)
                self.assertEqual(status, 400, answer)
                self.assertIn(message, answer["error"])
        self.assertEqual(factory_store.precedents_path(self.path).read_bytes(), before)
        self.assertEqual(self.committer.lines, [])

    def test_an_unknown_field_is_a_400(self):
        self.seed()
        before = factory_store.precedents_path(self.path).read_bytes()
        for body in ({"id": "D-001", "reason": "old"}, {"id": "D-001", "ids": ["D-001"]}):
            with self.subTest(body=body):
                status, answer = self.retire(body)
                self.assertEqual(status, 400, answer)
                self.assertEqual(answer["error"], f"unknown field: {sorted(set(body) - {'id'})[0]}")
        self.assertEqual(factory_store.precedents_path(self.path).read_bytes(), before)
        self.assertEqual(self.committer.lines, [])

    def test_a_cross_site_origin_is_refused(self):
        self.seed()
        status, body = self.retire({"id": "D-001"}, {"Origin": "http://evil.example"})
        self.assertEqual(status, 403)
        self.assertIsNone(self.precedents()[0]["retiredAt"])

    def test_the_write_lock_is_taken_once(self):
        self.seed()
        taken, real = [], core.write_lock

        def counting(path):
            taken.append(path)
            return real(path)

        with mock.patch.object(core, "write_lock", counting):
            status, body = self.retire({"id": "D-001"})
        self.assertEqual(status, 200, body)
        self.assertEqual(len(taken), 1)


class DecisionCommitTest(_Waiting):
    """An answer given in the tab is committed with its precedent."""

    def git(self, *args):
        r = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def prepare(self):
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "editor@example.com")
        self.git("config", "user.name", "Editor Test")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.hooksPath", str(self.root / ".git" / "hooks"))
        (self.root / "app.py").write_text("one\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.committer = gitsync.Committer(self.path.parent, prioritize.owned_paths(self.path),
                                           delay=3600)

    def test_the_precedents_file_is_in_the_commit(self):
        a = self.waiting()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "waiting")
        status, body = self.decide({"id": a, "since": DECIDE_SINCE, "decision": "Q1",
                                    "option": "a"})
        self.assertEqual(status, 200, body)
        status, body = self.req("POST", "/api/git/commit")
        self.assertEqual(body["state"], "clean", body)
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(),
                         f"chore(backlog): factory: {a} Q1 answered, now at decide")
        self.assertEqual(sorted(self.git("show", "--name-only", "--format=", "HEAD").split()),
                         ["docs/backlog/factory/.gitignore",
                          "docs/backlog/factory/precedents.json",
                          "docs/backlog/product-backlog.json"])
        self.assertEqual(self.git("status", "--porcelain").strip(), "")


# ------------------------------------------------------ pull requests ----
#
# POST /api/factory/pr and POST /api/factory/clear-door. No test runs the
# real gh or reaches GitHub: gh is a fake (support.planned_gh, named by
# BACKLOG_FACTORY_GH_BINARY), the remote is a local bare repository
# (support.git_project), and its GitHub name comes from patching
# factory_git.remote_slug in this process, where the server runs.

sys.path.insert(0, str(Path(__file__).resolve().parent))     # support
import factory_git  # noqa: E402
import factory_intake  # noqa: E402
import factory_merge  # noqa: E402
from support import (fixture_git, gh_calls, git_project, planned_gh,  # noqa: E402
                     plumbed_commit, temporary_work_dir)

C1, C2, C3 = "1" * 40, "2" * 40, "3" * 40
PR_BRANCH = "factory/BL-001-add-the-guide"
PR_URL = "https://github.com/o/r/pull/5"
AT_MERGE = "2026-12-22T09:40:00Z"
DOOR_SINCE = "2026-12-21T10:00:00Z"


def _build_record(base, head, **over):
    return dict({"at": "2026-12-22T08:00:00Z", "run": "r-build", "outcome": "built",
                 "model": "sonnet", "complexity": "simple", "branch": PR_BRANCH, "base": base,
                 "head": head, "files": 1, "lines": 1, "binary": 0, "classes": ["docs"],
                 "summary": "Added the guide.", "choices": [], "followUps": [], "door": None,
                 "testsChanged": [], "triedToPush": False, "denials": 0}, **over)


def _merge_object(head=C2, base=C1, pr=None):
    return {"stage": "merge", "stageSince": AT_MERGE, "attempts": {},
            "triage": {"at": "2026-12-21T10:00:00Z", "run": "r-triage", "route": "hands-off",
                       "door": None},
            "build": _build_record(base, head),
            "verify": {"at": "2026-12-22T09:00:00Z", "run": "r-verify", "head": head,
                       "passed": True, "sandbox": "off",
                       "commands": [{"name": "tests", "exit": 0, "seconds": 0.1}]},
            "reviewed": {"at": "2026-12-22T09:30:00Z", "run": "r-review", "head": head,
                         "model": "opus", "verdict": "pass", "reason": "It does what it asks."},
            "pr": pr or {"state": "local", "since": AT_MERGE, "branch": PR_BRANCH}}


def _door_object(stage="build", **records):
    obj = {"stage": stage, "stageSince": DOOR_SINCE, "attempts": {},
           "triage": {"at": DOOR_SINCE, "run": "r-triage",
                      "door": {"name": "money", "matched": 'word "invoice" in the name'},
                      "route": "operator-merges", "confirmedBy": None, "evaluated": True,
                      "questions": [], "scores": {"selfContained": 2, "narrow": 2,
                                                  "unambiguous": 2, "checkable": 2}}}
    obj.update(records)
    return obj


class _PullRequestRoutes(_Served):
    def prepare(self):
        self.committer = _NotingCommitter()

    def raw(self, route, body, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=30)
        try:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            conn.request("POST", route, body=data,
                         headers=dict({"Content-Type": "application/json"}, **(headers or {})))
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode() or "null")
        finally:
            conn.close()

    def put(self, name, obj):
        data = core.load(self.path)
        item = core.add_item(data, name=name, description="A change.")
        core.set_factory(data, item["id"], obj)
        core.save(self.path, data)
        return item["id"]

    def row(self, item_id):
        return core.get_item(core.load(self.path), item_id)

    def lock_seen_by_status(self):
        """Patch the server's factory.status to record whether either write
        lock was held when it ran; returns the list it fills."""
        seen, real = [], factory.status

        def status(*args, **kw):
            seen.append((self.committer.lock.locked(), _flock_held(self.path.parent)))
            return real(*args, **kw)

        patcher = mock.patch.object(server.factory, "status", status)
        patcher.start()
        self.addCleanup(patcher.stop)
        return seen


class FactoryPrRouteTest(_PullRequestRoutes):
    """POST /api/factory/pr {id, since, action: open | send-back, note?}."""

    def setUp(self):
        super().setUp()
        self.a = self.put("Add the guide", _merge_object())

    def test_send_back_returns_the_status_and_notes_the_line(self):
        seen = self.lock_seen_by_status()
        status, body = self.raw("/api/factory/pr", {"id": self.a, "since": AT_MERGE,
                                                    "action": "send-back",
                                                    "note": "Use the README's tone."})
        self.assertEqual(status, 200, body)
        self.assertEqual(sorted(k for k in body if k != "settled"), STATUS_KEYS)
        self.assertEqual(body["settled"], {"item": self.a, "action": "send-back",
                                           "line": f"factory: {self.a} sent back to build"})
        self.assertEqual(body["board"]["build"][0]["id"], self.a)
        obj = self.row(self.a)["factory"]
        self.assertEqual((obj["stage"], obj["rework"]["evidence"]),
                         ("build", "Use the README's tone."))
        self.assertEqual(self.committer.lines, [f"factory: {self.a} sent back to build"])
        self.assertEqual(seen, [(False, False)])
        event = factory_events.recent(self.path, 1)[0]
        self.assertEqual((event["type"], event["item"], event["by"]),
                         ("pr-sent-back", self.a, "editor"))

    def test_a_bad_body_is_a_400_that_takes_no_lock(self):
        before = self.path.read_bytes()
        a = self.a
        cases = [
            (b"not json", "not valid JSON"),
            ({"since": AT_MERGE, "action": "open"}, "id must be a non-empty string"),
            ({"id": 7, "since": AT_MERGE, "action": "open"}, "id must be a non-empty string"),
            ({"id": a, "action": "open"}, "since must be a string"),
            ({"id": a, "since": None, "action": "open"}, "since must be a string"),
            ({"id": a, "since": 5, "action": "open"}, "since must be a string"),
            ({"id": a, "since": AT_MERGE}, "action must be open or send-back"),
            ({"id": a, "since": AT_MERGE, "action": "merge"}, "action must be open or send-back"),
            ({"id": a, "since": AT_MERGE, "action": "send-back"}, "a send-back needs a note"),
            ({"id": a, "since": AT_MERGE, "action": "send-back", "note": 5},
             "note must be a string"),
            ({"id": a, "since": AT_MERGE, "action": "send-back", "note": "x" * 1001},
             "note: must be at most 1000 characters, not 1001"),
            ({"id": a, "since": AT_MERGE, "action": "send-back", "note": " "},
             "note: must not be empty"),
            ({"id": a, "since": AT_MERGE, "action": "open", "note": "x"},
             "note goes only with send-back"),
            ({"id": a, "since": AT_MERGE, "action": "open", "force": True},
             "unknown field: force"),
        ]
        with core.write_lock(self.path):            # a bad body never waits for it
            for body, message in cases:
                with self.subTest(body=body):
                    status, answer = self.raw("/api/factory/pr", body)
                    self.assertEqual(status, 400, answer)
                    self.assertIn(message, answer["error"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.committer.lines, [])

    def test_a_since_that_is_not_the_items_is_a_409_that_writes_nothing(self):
        before = self.path.read_bytes()
        for body in ({"id": self.a, "since": "2026-12-01T00:00:00Z", "action": "send-back",
                      "note": "x"},
                     {"id": self.a, "since": "", "action": "open"}):
            with self.subTest(body=body):
                status, answer = self.raw("/api/factory/pr", body)
                self.assertEqual(status, 409, answer)
                self.assertTrue(answer["error"].startswith(
                    f"{self.a} changed since you looked (it is now at merge since {AT_MERGE})"),
                    answer)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.committer.lines, [])

    def test_a_refusal_is_a_400_with_its_text(self):
        b = self.put("Not at merge", _door_object())
        for body, message in (
                ({"id": b, "since": DOOR_SINCE, "action": "send-back", "note": "x"},
                 f"{b} is at build: only an item at merge is sent back to build"),
                ({"id": b, "since": DOOR_SINCE, "action": "open"},
                 f"{b} is at build, not at merge: nothing is pushed"),
                ({"id": "BL-999", "since": AT_MERGE, "action": "open"}, "BL-999")):
            with self.subTest(body=body):
                status, answer = self.raw("/api/factory/pr", body)
                self.assertEqual(status, 400, answer)
                self.assertIn(message, answer["error"])
        self.assertEqual(self.committer.lines, [])

    def test_a_cross_site_origin_is_refused(self):
        before = self.path.read_bytes()
        status, body = self.raw("/api/factory/pr", {"id": self.a, "since": AT_MERGE,
                                                    "action": "send-back", "note": "x"},
                                {"Origin": "http://evil.example"})
        self.assertEqual((status, body), (403, {"error": "cross-site request refused"}))
        self.assertEqual(self.path.read_bytes(), before)

    def test_the_write_lock_is_taken_once(self):
        taken, real = [], core.write_lock

        def counting(path):
            taken.append(path)
            return real(path)

        with mock.patch.object(core, "write_lock", counting):
            status, body = self.raw("/api/factory/pr", {"id": self.a, "since": AT_MERGE,
                                                        "action": "send-back", "note": "x"})
        self.assertEqual(status, 200, body)
        self.assertEqual(len(taken), 1)

    def test_an_event_log_that_cannot_be_written_is_one_line_on_stderr(self):
        err = io.StringIO()
        with mock.patch.object(factory_events, "append", side_effect=OSError(28, "No space")), \
                mock.patch.object(sys, "stderr", err):
            status, body = self.raw("/api/factory/pr", {"id": self.a, "since": AT_MERGE,
                                                        "action": "send-back", "note": "x"})
        self.assertEqual(status, 200, body)
        self.assertEqual(err.getvalue(), "factory: the event log could not be written "
                                         "(No space)\n")
        self.assertEqual(self.row(self.a)["factory"]["stage"], "build")
        self.assertEqual(self.committer.lines, [f"factory: {self.a} sent back to build"])

    def test_any_other_failure_is_answered(self):
        with mock.patch.object(server.factory_merge, "send_back", side_effect=KeyError("pr")):
            status, body = self.raw("/api/factory/pr", {"id": self.a, "since": AT_MERGE,
                                                        "action": "send-back", "note": "x"})
        self.assertEqual(status, 500)
        self.assertIn("KeyError", body["error"])
        self.assertEqual(self.committer.lines, [])


class FactoryClearDoorRouteTest(_PullRequestRoutes):
    """POST /api/factory/clear-door {id, since}."""

    def test_it_clears_and_returns_the_status(self):
        a = self.put("Export the weekly report", _door_object())
        seen = self.lock_seen_by_status()
        status, body = self.raw("/api/factory/clear-door", {"id": a, "since": DOOR_SINCE})
        self.assertEqual(status, 200, body)
        self.assertEqual(sorted(k for k in body if k != "settled"), STATUS_KEYS)
        self.assertEqual(body["settled"], {"item": a, "action": "clear-door",
                                           "line": f"factory: {a} door cleared"})
        self.assertIsNone(self.row(a)["factory"]["triage"]["door"])
        self.assertEqual(self.committer.lines, [f"factory: {a} door cleared"])
        self.assertEqual(seen, [(False, False)])
        event = factory_events.recent(self.path, 1)[0]
        self.assertEqual((event["type"], event["door"], event["by"]),
                         ("door-cleared", "money", "editor"))

    def test_a_missing_or_stale_since(self):
        a = self.put("Export the weekly report", _door_object())
        before = self.path.read_bytes()
        with core.write_lock(self.path):            # a bad body never waits for it
            for body, message in ((b"[]", "request body must be a JSON object"),
                                  ({"id": a}, "since must be a string"),
                                  ({"id": a, "since": None}, "since must be a string"),
                                  ({"since": DOOR_SINCE}, "id must be a non-empty string"),
                                  ({"id": a, "since": DOOR_SINCE, "door": "money"},
                                   "unknown field: door")):
                with self.subTest(body=body):
                    status, answer = self.raw("/api/factory/clear-door", body)
                    self.assertEqual(status, 400, answer)
                    self.assertIn(message, answer["error"])
        status, answer = self.raw("/api/factory/clear-door",
                                  {"id": a, "since": "2026-12-01T00:00:00Z"})
        self.assertEqual(status, 409, answer)
        self.assertIn(f"{a} changed since you looked", answer["error"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.committer.lines, [])

    def test_refused_while_the_check_still_finds_a_door(self):
        a = self.put("Export the invoice report", _door_object())
        status, body = self.raw("/api/factory/clear-door", {"id": a, "since": DOOR_SINCE})
        self.assertEqual(status, 400)
        self.assertEqual(body["error"], f"{a}: the door check still finds money on this item: "
                                        "change the item or the project's oneWayDoors first")
        self.assertEqual(self.committer.lines, [])

    def test_a_cross_site_origin_is_refused(self):
        a = self.put("Export the weekly report", _door_object())
        before = self.path.read_bytes()
        status, body = self.raw("/api/factory/clear-door", {"id": a, "since": DOOR_SINCE},
                                {"Origin": "http://evil.example"})
        self.assertEqual(status, 403)
        self.assertEqual(self.path.read_bytes(), before)

    def test_the_write_lock_is_taken_once(self):
        a = self.put("Export the weekly report", _door_object())
        taken, real = [], core.write_lock

        def counting(path):
            taken.append(path)
            return real(path)

        with mock.patch.object(core, "write_lock", counting):
            status, body = self.raw("/api/factory/clear-door", {"id": a, "since": DOOR_SINCE})
        self.assertEqual(status, 200, body)
        self.assertEqual(len(taken), 1)

    def test_what_the_build_changed_is_read_before_the_lock(self):
        a = self.put("Export the weekly report", _door_object(
            stage="merge", build=_build_record(C1, C3, door={"name": "schema",
                                                            "matched": "path db/1.sql"}),
            pr={"state": "local", "since": DOOR_SINCE, "branch": PR_BRANCH}))
        seen = []

        def changed(root, base, head):
            seen.append((self.committer.lock.locked(), _flock_held(self.path.parent)))
            return [{"path": "docs/guide.md", "status": "A", "old": None}]

        with mock.patch.object(factory_git, "changed", changed):
            status, body = self.raw("/api/factory/clear-door", {"id": a, "since": DOOR_SINCE})
        self.assertEqual(status, 200, body)
        self.assertEqual(seen, [(False, False)])
        self.assertIsNone(self.row(a)["factory"]["build"]["door"])

    def test_a_stale_since_is_a_409_before_any_git_whatever_the_change(self):
        a = self.put("Export the weekly report", _door_object(
            stage="merge", build=_build_record(C1, C3, door={"name": "schema",
                                                            "matched": "path db/1.sql"}),
            pr={"state": "local", "since": DOOR_SINCE, "branch": PR_BRANCH}))
        with mock.patch.object(factory_git, "changed",
                               side_effect=factory_git.GitError("other", "bad object")) as changed:
            status, body = self.raw("/api/factory/clear-door",
                                    {"id": a, "since": "2026-12-01T00:00:00Z"})
        self.assertEqual(status, 409, body)
        self.assertIn(f"{a} changed since you looked", body["error"])
        changed.assert_not_called()

    def test_a_build_that_moved_between_the_read_and_the_lock_is_a_409(self):
        a = self.put("Export the weekly report", _door_object(
            stage="merge", build=_build_record(C1, C3, door={"name": "schema",
                                                            "matched": "path db/1.sql"}),
            pr={"state": "local", "since": DOOR_SINCE, "branch": PR_BRANCH}))
        real = factory_intake.door_facts

        def read_then_rebuild(*args, **kw):
            facts = real(*args, **kw)
            data = core.load(self.path)             # a rebuild lands in between
            obj = core.get_item(data, a)["factory"]
            core.set_factory(data, a, dict(obj, build=dict(obj["build"], head=C2)))
            core.save(self.path, data)
            return facts

        with mock.patch.object(factory_git, "changed",
                               return_value=[{"path": "docs/guide.md", "status": "A",
                                              "old": None}]) as changed, \
                mock.patch.object(server.factory_intake, "door_facts", read_then_rebuild):
            status, body = self.raw("/api/factory/clear-door", {"id": a, "since": DOOR_SINCE})
        self.assertEqual(status, 409, body)
        self.assertEqual(body["error"], f"{a} was built again since its change was read; look "
                                        "at it again before you clear its door")
        self.assertEqual(changed.call_count, 1)     # door_facts' read only: none in the lock
        self.assertIsNotNone(self.row(a)["factory"]["build"]["door"])
        self.assertEqual(self.committer.lines, [])


class FactoryPrOpenRouteTest(_PullRequestRoutes):
    """POST /api/factory/pr with action open, in a git project whose remote is
    a local bare repository: the push and gh run before writing(); only the
    record is written inside it."""

    def setUp(self):
        temporary_work_dir(self)
        p = git_project(self)
        self.project = p
        super().setUp()
        slug = mock.patch.object(factory_git, "remote_slug", return_value="o/r")
        slug.start()
        self.addCleanup(slug.stop)
        root = p["root"]
        base = fixture_git(root, "rev-parse", "main").strip()
        self.head = plumbed_commit(root, base, {"docs/guide.md": "# Guide\n"},
                                   message="BL-001: Add the guide")
        fixture_git(root, "branch", PR_BRANCH, self.head)
        self.a = self.put("Add the guide", _merge_object(head=self.head, base=base))
        self.opening = {"pr list": [{"out": "[]"}, {"out": json.dumps(
            [{"number": 5, "url": PR_URL, "isCrossRepository": False}])}],
            "pr create": {"out": PR_URL + "\n"}}

    def prepare(self):
        # The served backlog is the git project's, not _Served's own.
        super().prepare()
        self.path = self.project["backlog"]
        self.root = self.project["root"]

    def test_it_pushes_opens_and_records_the_pull_request(self):
        log = planned_gh(self, self.opening, self.path.parent)
        seen = self.lock_seen_by_status()
        status, body = self.raw("/api/factory/pr", {"id": self.a, "since": AT_MERGE,
                                                    "action": "open"})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["settled"], {"item": self.a, "action": "open",
                                           "line": f"factory: {self.a} pull request #5 opened"})
        calls = gh_calls(log)
        self.assertEqual([c["key"] for c in calls], ["pr list", "pr create", "pr list"])
        self.assertTrue(all(c["lockFree"] for c in calls), calls)
        pr = self.row(self.a)["factory"]["pr"]
        self.assertEqual((pr["state"], pr["number"], pr["head"]), ("open", 5, self.head))
        self.assertEqual(body["prs"][0]["number"], 5)
        self.assertEqual(self.committer.lines, [f"factory: {self.a} pull request #5 opened"])
        self.assertEqual(seen, [(False, False)])
        event = factory_events.recent(self.path, 1)[0]
        self.assertEqual((event["type"], event["by"]), ("pr-opened", "editor"))

    def test_the_write_lock_is_not_held_while_gh_runs(self):
        planned_gh(self, self.opening, self.path.parent)
        held = []
        real = factory_merge.push_and_open

        def watched(*args, **kw):
            held.append((self.committer.lock.locked(), _flock_held(self.path.parent)))
            return real(*args, **kw)

        taken, real_lock = [], core.write_lock

        def counting(path):
            taken.append(path)
            return real_lock(path)

        with mock.patch.object(factory_merge, "push_and_open", watched), \
                mock.patch.object(core, "write_lock", counting):
            status, body = self.raw("/api/factory/pr", {"id": self.a, "since": AT_MERGE,
                                                        "action": "open"})
        self.assertEqual(status, 200, body)
        self.assertEqual(held, [(False, False)])
        self.assertEqual(len(taken), 1)

    def test_a_gh_that_fails_is_a_400_and_writes_nothing(self):
        planned_gh(self, {"pr list": {"err": "HTTP 502: Bad Gateway\n", "code": 1}},
                   self.path.parent)
        before = self.path.read_bytes()
        status, body = self.raw("/api/factory/pr", {"id": self.a, "since": AT_MERGE,
                                                    "action": "open"})
        self.assertEqual((status, body), (400, {"error": "BL-001: HTTP 502: Bad Gateway"}))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.committer.lines, [])

    def moving(self, change):
        real = factory_merge.open_pr

        def open_then_move(*args, **kw):
            facts = real(*args, **kw)
            data = core.load(self.path)
            change(data)
            core.save(self.path, data)
            return facts
        return mock.patch.object(factory_merge, "open_pr", open_then_move)

    def test_an_item_that_moves_during_the_push_is_a_409_with_its_pull_request_recorded(self):
        planned_gh(self, self.opening, self.path.parent)

        def move(data):
            obj = core.get_item(data, self.a)["factory"]
            core.set_factory(data, self.a, dict(obj, stageSince="2026-12-22T09:59:00Z"))

        with self.moving(move):
            status, body = self.raw("/api/factory/pr", {"id": self.a, "since": AT_MERGE,
                                                        "action": "open"})
        self.assertEqual(status, 409, body)
        self.assertEqual(body["error"], f"{self.a}: pull request #5 ({PR_URL}) is open on "
                                        f"GitHub, but {self.a} has moved since (it is now at "
                                        "merge since 2026-12-22T09:59:00Z): the pull request is "
                                        "recorded on it there and the item was not moved; look "
                                        "at it again")
        obj = self.row(self.a)["factory"]
        self.assertEqual((obj["stage"], obj["stageSince"]), ("merge", "2026-12-22T09:59:00Z"))
        self.assertEqual((obj["pr"]["state"], obj["pr"]["number"], obj["pr"]["head"]),
                         ("open", 5, self.head))
        self.assertEqual(self.committer.lines,
                         [f"factory: {self.a} pull request #5 recorded at merge"])
        event = factory_events.recent(self.path, 1)[0]
        self.assertEqual((event["type"], event["stage"], event["by"]),
                         ("pr-opened", "merge", "editor"))

    def test_an_item_that_left_during_the_push_is_a_409_that_writes_nothing(self):
        planned_gh(self, self.opening, self.path.parent)
        with self.moving(lambda data: core.set_factory(data, self.a, None)):
            status, body = self.raw("/api/factory/pr", {"id": self.a, "since": AT_MERGE,
                                                        "action": "open"})
        self.assertEqual(status, 409, body)
        self.assertEqual(body["error"], f"{self.a}: pull request #5 ({PR_URL}) is open on "
                                        f"GitHub, but {self.a} is no longer in the factory, so "
                                        "nothing was written: close the pull request on GitHub "
                                        "if it is not wanted")
        self.assertNotIn("factory", self.row(self.a))
        self.assertEqual(self.committer.lines, [])

    def test_a_hostile_address_from_gh_is_a_400_that_stores_nothing(self):
        planned_gh(self, {"pr list": [{"out": "[]"}, {"out": json.dumps(
            [{"number": 5, "url": PR_URL + "\u202e\x7fgnp.exe", "isCrossRepository": False}])}],
            "pr create": {"out": PR_URL + "\n"}}, self.path.parent)
        before = self.path.read_bytes()
        status, body = self.raw("/api/factory/pr", {"id": self.a, "since": AT_MERGE,
                                                    "action": "open"})
        self.assertEqual((status, body), (400, {"error": "BL-001: gh pr list gave an answer "
                                                         "that is not a list of pull requests"}))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.committer.lines, [])


class RunServerRegistryTest(unittest.TestCase):
    """run_server notes its port in the machine folder while it serves, so the
    factory's command sandbox refuses it, and removes the note when it stops.
    Never on port 8770, 8780 or 8765: an ephemeral port, and a machine folder
    of the test's own."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name).resolve()
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        self.machine = self.root / "machine"
        env = mock.patch.dict(os.environ, {factory_store.MACHINE_ENV: str(self.machine)})
        env.start()
        self.addCleanup(env.stop)

    def serve(self, register=None):
        """Run run_server in a thread on an ephemeral port; (its httpd, the
        thread, what it printed to stderr)."""
        bound, errors = [], []
        real_bind = server.bind_server

        def bind(handler, port, host=server.HOST):
            httpd = real_bind(handler, 0, host)         # the system's choice of port
            bound.append(httpd)
            return httpd

        def say(*args, file=None, **kw):
            if file is sys.stderr:
                errors.append(" ".join(str(a) for a in args))

        patches = [mock.patch.object(server, "bind_server", bind),
                   mock.patch.object(server, "print", say, create=True)]
        if register is not None:
            patches.append(mock.patch.object(factory_store, "register_editor", register))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        thread = threading.Thread(target=server.run_server, args=(self.path,),
                                  kwargs={"port": 0, "commit": False}, daemon=True)
        thread.start()
        deadline = time.time() + 10
        while not bound and time.time() < deadline:
            time.sleep(0.02)
        self.assertTrue(bound, "the server never bound")
        return bound[0], thread, errors

    def wait_for(self, condition):
        deadline = time.time() + 10
        while not condition() and time.time() < deadline:
            time.sleep(0.02)
        return condition()

    def test_the_port_is_noted_while_it_serves_and_removed_after(self):
        httpd, thread, errors = self.serve()
        port = httpd.server_address[1]
        self.assertNotIn(port, (8765, 8770, 8780))
        note = self.machine / "editors" / str(port)
        self.assertTrue(self.wait_for(note.exists))
        self.assertEqual(note.read_text(), f"{os.getpid()}\n")
        self.assertIn(port, factory_store.editor_ports())
        httpd.shutdown()
        thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertFalse(note.exists())
        self.assertEqual(factory_store.editor_ports(), [8765])
        self.assertEqual(errors, [])
        httpd.server_close()

    def test_a_note_that_cannot_be_written_is_reported_and_it_serves_anyway(self):
        httpd, thread, errors = self.serve(register=lambda port: False)
        port = httpd.server_address[1]
        self.assertTrue(self.wait_for(lambda: errors))
        self.assertEqual(len(errors), 1)
        self.assertIn(str(port), errors[0])
        status, body = _req("GET", f"http://127.0.0.1:{port}/api/backlog")
        self.assertEqual(status, 200)
        # Review D I2: the page is told, not only stderr.
        status, body = _req("GET", f"http://127.0.0.1:{port}/api/factory")
        self.assertEqual(status, 200)
        self.assertIs(body["editorRegistered"], False)
        httpd.shutdown()
        thread.join(10)
        httpd.server_close()

    def test_a_registered_editor_says_so_on_every_status(self):
        httpd, thread, errors = self.serve()
        port = httpd.server_address[1]
        self.assertTrue(self.wait_for(lambda: getattr(httpd, "editor_registered", None)))
        status, body = _req("GET", f"http://127.0.0.1:{port}/api/factory")
        self.assertIs(body["editorRegistered"], True)
        status, body = _req("POST", f"http://127.0.0.1:{port}/api/factory/stop")
        self.assertEqual(status, 200, body)
        self.assertIs(body["editorRegistered"], True)
        httpd.shutdown()
        thread.join(10)
        httpd.server_close()


if __name__ == "__main__":
    unittest.main()
