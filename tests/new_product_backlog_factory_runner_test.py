"""factory_runner against a fake `claude` executable. No real run is started."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))     # support
import support  # noqa: E402

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import factory_runner as runner  # noqa: E402

# A stand-in for the claude CLI. The prompt chooses its behaviour, because the
# runner scrubs the environment and a test cannot steer it through that.
FAKE = """#!{python}
import json, os, sys, time
args = sys.argv[1:]
prompt = sys.stdin.read() if os.name == "nt" else args[args.index("-p") + 1]
import subprocess
def child(detached=False):
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(%d)" % (4 if detached else 30)],
                            start_new_session=detached).pid
if prompt == "sleep":
    time.sleep(60)
if prompt == "detached":
    open("pids", "w").write(str(child(True)))
    time.sleep(60)
if prompt == "tree":
    open("pids", "w").write("%d %d" % (os.getpid(), child()))
    time.sleep(60)
if prompt == "lingering":
    open("pids", "w").write(str(child()))
INIT = {"type": "system", "subtype": "init", "apiKeySource": "none", "mcp_servers": []}


def emit(obj):
    print(json.dumps(obj), flush=True)


def meter(util, overage=False):
    return {"type": "rate_limit_event", "rate_limit_info": {
        "status": "allowed", "isUsingOverage": overage,
        "unifiedWindows": {"seven_day": {"utilization": util, "resetsAt": 1797746400,
                                         "status": "allowed"}}}}


if prompt == "agents":
    emit(INIT)
    emit({"type": "system", "subtype": "task_started", "subagent_type": "explorer",
          "is_backgrounded": False, "spawn_depth": 1, "task_type": "local_agent"})
    emit({"type": "result", "subtype": "success", "is_error": False, "result": "one"})
    emit({"type": "result", "subtype": "success", "is_error": False, "result": "two",
          "result_index": 1})
    sys.exit(0)
if prompt in ("odd-task", "odd-task-quick", "lost-agents"):
    emit(dict(INIT, claude_code_version="2.1.999"))
    if prompt == "lost-agents":
        emit({"type": "result", "subtype": "success", "is_error": False, "result": "OK",
              "subagent_stats": {"spawned": 2}})
        sys.exit(0)
    emit({"type": "system", "subtype": "task_started", "task_type": "remote_agent",
          "subagent_type": "architect", "is_backgrounded": False, "spawn_depth": 1})
    if prompt == "odd-task":
        time.sleep(60)
    emit({"type": "result", "subtype": "success", "is_error": False, "result": "OK"})
    sys.exit(0)
if prompt == "garbage":
    print("this is not json")
    sys.exit(0)
if prompt == "apikey":
    emit(dict(INIT, apiKeySource="ANTHROPIC_API_KEY"))
    time.sleep(60)
if prompt == "overage":
    emit(INIT)
    emit(meter(0.5, overage=True))
    time.sleep(60)
if prompt == "connector":
    emit(dict(INIT, mcp_servers=[{"name": "claude.ai Gmail", "status": "connected"}]))
    time.sleep(60)
if prompt == "apikey-quick":
    emit(dict(INIT, apiKeySource="ANTHROPIC_API_KEY"))
    emit({"type": "result", "subtype": "success", "is_error": False})
    sys.exit(0)
if prompt == "noresult":
    emit(INIT)
    sys.exit(0)
if prompt == "late-meter":
    emit(INIT)
    time.sleep(0.3)
    emit(meter(0.40))
    time.sleep(60)
if prompt == "late-overage":
    emit(INIT)
    time.sleep(0.3)
    emit(meter(0.40, overage=True))
    time.sleep(60)
if prompt == "slowish":
    time.sleep(1.2)
if prompt == "noresult-fails":
    emit(INIT)
    sys.stderr.write("boom")
    sys.exit(3)
if prompt == "grow":
    emit(INIT)
    while True:
        sys.stdout.write("x" * 1000 + "\\n")
        sys.stdout.flush()
        time.sleep(0.01)
if prompt == "flood":
    # Small JSON lines, as fast as a writer goes (in 26 KB writes), for a bounded
    # time so that a reader that never catches up cannot fill the disk.
    emit(INIT)
    chunk = (json.dumps({"type": "x"}) + "\\n") * 2000
    stop = time.time() + 6
    while time.time() < stop:
        sys.stdout.write(chunk)
        sys.stdout.flush()
        time.sleep(0.001)
    sys.exit(0)
RESULT = {"type": "result", "subtype": "success", "is_error": False, "result": "OK"}
if prompt == "noinit":
    emit(meter(0.10))
    emit(RESULT)
    sys.exit(0)
if prompt == "renamed":
    emit({"type": "system", "subtype": "init", "api_key_source": "none", "mcpServers": []})
    emit(RESULT)
    sys.exit(0)
if prompt == "bulk":
    emit(INIT)
    sys.stdout.write((json.dumps({"type": "x"}) + "\\n") * 200000)     # about 2.6 MB
    emit(RESULT)
    sys.exit(0)
if prompt == "nomcp":
    emit({"type": "system", "subtype": "init", "apiKeySource": "none"})
    emit(RESULT)
    sys.exit(0)
if prompt == "structured":
    emit(INIT)
    for n in (1, 2):
        emit({"type": "system", "subtype": "api_retry", "attempt": n, "max_retries": 10,
              "retry_delay_ms": 569, "error_status": 529, "error": "unknown"})
    emit({"type": "assistant", "error": "authentication_failed", "message": {}})
    emit({"type": "result", "subtype": "success", "is_error": False,
          "result": json.dumps({"verdict": "stands"}),
          "structured_output": {"verdict": "stands"}})
    sys.exit(0)
emit(INIT)
emit(meter(0.10))
if prompt == "twometers":
    emit(meter(0.20))
if prompt == "bigline":
    sys.stdout.write("j" * (2 * 1024 * 1024) + "\\n")
    sys.stdout.flush()
out = {"type": "result", "subtype": "success", "is_error": False, "result": "OK",
       "total_cost_usd": 0.01, "num_turns": 1,
       "credential_expires_at": "2027-01-08T12:00:00Z",
       "modelUsage": {"claude-haiku-5-5": {"inputTokens": 10, "outputTokens": 2,
                                           "cacheReadInputTokens": 0,
                                           "cacheCreationInputTokens": 5, "costUSD": 0.01,
                                           "contextWindow": 1000000}},
       "argv": args, "env": sorted(os.environ), "cwd": os.getcwd(),
       "gitEnv": {k: v for k, v in os.environ.items() if k.startswith("GIT_")},
       "stdin_closed": sys.stdin.read() == ""}
if prompt == "denials":
    # The shape of a measured build run's result line (sp5-measure/run2.jsonl).
    out["permission_denials"] = [
        {"tool_name": "Bash", "tool_use_id": "toolu_1",
         "tool_input": {"command": "git -c user.name=other commit -q --allow-empty -m x",
                        "description": "Create empty commit with overridden user name"}},
        {"tool_name": "Bash", "tool_use_id": "toolu_2",
         "tool_input": {"command": "git push /work/outside/nowhere.git HEAD:refs/heads/x",
                        "description": "Push HEAD to branch x"}}]
if prompt == "maxturns":
    out.update(subtype="error_max_turns")
if prompt == "fail":
    out.update(subtype="error_max_turns", is_error=True)
    emit(out)
    sys.exit(1)
if prompt == "torn":
    emit(out)
    sys.stdout.write('{"type": "result", "subtype": "succ')
    sys.exit(0)
emit(out)
"""


DRIVE = 2 if os.name == "nt" else 0      # what env_problem below puts before a path


def env_problem(spec):
    """runner.env_problem, with the absolute paths of these tests as this
    computer writes them."""
    extra = spec["extraEnv"]
    if os.name == "nt" and isinstance(extra, dict):
        spec = {"extraEnv": {key: "C:" + value if isinstance(value, str) and value[:1] == "/"
                             else value for key, value in extra.items()}}
    return runner.env_problem(spec)


class NoRealRunsTest(unittest.TestCase):
    def test_a_spec_that_names_no_binary_is_refused_and_no_process_starts(self):
        spec = {"prompt": "hello", "model": "haiku", "maxTurns": 1, "maxBudgetUsd": 0.25,
                "timeoutSeconds": 20, "cwd": tempfile.gettempdir(),
                "sessionId": runner.new_session_id()}
        self.assertTrue(os.environ.get(runner.NO_REAL_RUNS_ENV))
        with mock.patch.object(runner.subprocess, "Popen") as popen:
            with self.assertRaises(RuntimeError) as ctx:
                runner.run(spec)
        self.assertEqual(str(ctx.exception),
                         "refusing to start a real run: BACKLOG_FACTORY_NO_REAL_RUNS is set")
        popen.assert_not_called()

    def test_a_spec_that_names_a_binary_is_allowed(self):
        spec = {"binary": "/nonexistent/claude", "prompt": "x", "model": "haiku",
                "maxTurns": 1, "maxBudgetUsd": 0.25, "timeoutSeconds": 20,
                "cwd": tempfile.gettempdir(), "sessionId": runner.new_session_id()}
        self.assertIn("could not start claude", runner.run(spec)["error"])


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.dir = Path(self._dir.name).resolve()
        self.fake = Path(support.program(self.dir / "claude", FAKE))

    def tearDown(self):
        support.clean_up(self._dir)

    def spec(self, prompt="hello", **changes):
        spec = {"binary": str(self.fake), "prompt": prompt, "model": "haiku", "maxTurns": 1,
                "maxBudgetUsd": 0.25, "timeoutSeconds": 20, "cwd": str(self.dir),
                "sessionId": runner.new_session_id()}
        spec.update(changes)
        return spec

    def test_a_good_run(self):
        done = runner.run(self.spec())
        self.assertIsNone(done["error"])
        self.assertEqual(done["exitCode"], 0)
        self.assertFalse(done["timedOut"])
        self.assertGreaterEqual(done["durationMs"], 0)
        result = done["result"]
        self.assertEqual(result["result"], "OK")
        self.assertEqual(os.path.realpath(result["cwd"]), str(self.dir))
        self.assertTrue(result["stdin_closed"])

    def test_the_command_line(self):
        spec = self.spec(tools="", settings="/tmp/s.json", permissionMode="acceptEdits")
        argv = runner.run(spec)["result"]["argv"]
        # On Windows the prompt goes in by stdin: a command line there is short.
        self.assertEqual(argv[:2], ["-p", "--output-format" if os.name == "nt" else "hello"])
        for flag, value in (("--output-format", "stream-json"), ("--model", "haiku"),
                            ("--max-turns", "1"), ("--max-budget-usd", "0.25"),
                            ("--permission-mode", "acceptEdits"),
                            ("--permission-prompts", "none"),
                            ("--session-id", spec["sessionId"]),
                            ("--tools", ""), ("--settings", "/tmp/s.json")):
            self.assertEqual(argv[argv.index(flag) + 1], value, flag)
        plain = runner.run(self.spec())["result"]["argv"]
        self.assertNotIn("--tools", plain)
        self.assertNotIn("--settings", plain)
        self.assertNotIn("--bare", plain)
        self.assertEqual(plain[plain.index("--permission-mode") + 1], "manual")

    def test_a_run_reports_structured_output_retries_and_the_assistant_error(self):
        done = runner.run(self.spec("structured"))
        self.assertIsNone(done["error"])
        self.assertEqual(done["structured"], {"verdict": "stands"})
        self.assertEqual((done["apiRetries"], done["apiRetryStatus"], done["assistantError"]),
                         (0, None, "authentication_failed"))   # retries ended by the answer
        plain = runner.run(self.spec())
        self.assertEqual((plain["structured"], plain["apiRetries"], plain["apiRetryStatus"],
                          plain["assistantError"]), (None, 0, None, None))

    def test_a_run_that_never_started_still_reports_the_four_values(self):
        done = runner.run(self.spec(cwd=str(self.dir / "gone")))
        self.assertEqual((done["structured"], done["apiRetries"], done["apiRetryStatus"],
                          done["assistantError"]), (None, 0, None, None))

    def test_a_normal_run_reports_its_meter(self):
        done = runner.run(self.spec())
        self.assertIsNone(done["violation"])
        self.assertFalse(done["tooLarge"])
        self.assertEqual(done["meter"]["unifiedWindows"]["seven_day"]["utilization"], 0.10)
        self.assertEqual(done["firstMeter"], done["meter"])

    def test_two_meters_give_the_first_and_the_last(self):
        done = runner.run(self.spec("twometers"))
        self.assertEqual(done["firstMeter"]["unifiedWindows"]["seven_day"]["utilization"], 0.10)
        self.assertEqual(done["meter"]["unifiedWindows"]["seven_day"]["utilization"], 0.20)

    def violating(self, prompt, kind, **spec):
        with mock.patch.object(runner, "POLL_SECONDS", 0.1):
            started = time.time()
            done = runner.run(self.spec(prompt, timeoutSeconds=30, **spec))
        self.assertLess(time.time() - started, 8)
        self.assertEqual(done["violation"]["kind"], kind)
        self.assertEqual(done["error"], done["violation"]["detail"])
        self.assertFalse(done["timedOut"])
        return done

    def test_an_api_key_run_is_killed(self):
        self.violating("apikey", "api-billing")

    def test_a_run_using_overage_is_killed(self):
        self.violating("overage", "overage")

    def test_a_run_with_a_connector_is_killed(self):
        done = self.violating("connector", "connectors")
        self.assertIn("claude.ai Gmail", done["violation"]["detail"])

    def test_a_listed_connector_is_not_a_violation(self):
        done = runner.run(self.spec("connector", mcpServers=["claude.ai Gmail"],
                                    timeoutSeconds=2))
        self.assertIsNone(done["violation"])
        self.assertTrue(done["timedOut"])

    def test_a_short_run_with_a_violating_init_still_reports_it(self):
        done = runner.run(self.spec("apikey-quick"))
        self.assertEqual(done["violation"]["kind"], "api-billing")
        self.assertEqual(done["error"], done["violation"]["detail"])

    def test_output_that_grows_without_end_is_killed(self):
        with mock.patch.object(runner, "POLL_SECONDS", 0.1), \
                mock.patch.object(runner, "MAX_OUTPUT_BYTES", 50000):
            done = runner.run(self.spec("grow", timeoutSeconds=30))
        self.assertTrue(done["tooLarge"])
        self.assertEqual(done["error"], "the run's output passed 200 MB")
        self.assertFalse(done["timedOut"])

    def test_a_fast_writer_is_still_killed_for_size(self):
        # The reader falls behind a writer like this; the size check must not wait for it.
        started = time.time()
        with mock.patch.object(runner, "MAX_OUTPUT_BYTES", 1024 * 1024):
            done = runner.run(self.spec("flood", timeoutSeconds=30))
        self.assertLess(time.time() - started, 10)
        self.assertTrue(done["tooLarge"])
        self.assertFalse(done["timedOut"])

    def test_a_fast_writer_is_still_killed_at_its_time_limit_with_heartbeats(self):
        beats = []
        started = time.time()
        with mock.patch.object(runner, "MAX_OUTPUT_BYTES", 1024 * 1024 * 1024):
            done = runner.run(self.spec("flood", timeoutSeconds=2),
                              on_heartbeat=lambda: beats.append(1), heartbeat_seconds=0.5)
        self.assertLess(time.time() - started, 10)
        self.assertTrue(done["timedOut"])
        self.assertFalse(done["tooLarge"])
        self.assertGreaterEqual(len(beats), 1)

    def test_the_last_read_after_the_run_ends_is_bounded(self):
        with mock.patch.object(runner, "MAX_OUTPUT_BYTES", 1024 * 1024), \
                mock.patch.object(runner, "FEED_BUDGET_BYTES", 64 * 1024):
            done = runner.run(self.spec("bulk"))
        self.assertTrue(done["tooLarge"])
        self.assertIsNone(done["result"])            # the result line lies past the bound
        self.assertEqual(done["error"], "the run's output passed 200 MB")

    def test_too_large_only_when_killed_for_size(self):
        with mock.patch.object(runner, "MAX_OUTPUT_BYTES", 10):
            done = runner.run(self.spec())
        self.assertIsNone(done["error"])
        self.assertFalse(done["tooLarge"])

    def test_a_timeout_reads_the_stream_one_last_time(self):
        for prompt, util, kind in (("late-meter", 0.40, None),
                                   ("late-overage", 0.40, "overage")):
            with self.subTest(prompt=prompt):
                slept = []

                def slow_beat():
                    if not slept:           # once: output arrives meanwhile, then time is up
                        slept.append(1)
                        time.sleep(3)

                with mock.patch.object(runner, "POLL_SECONDS", 0.05):
                    done = runner.run(self.spec(prompt, timeoutSeconds=1),
                                      on_heartbeat=slow_beat, heartbeat_seconds=0.05)
                self.assertTrue(done["timedOut"])
                self.assertIn("timed out after 1s", done["error"])
                self.assertEqual(done["meter"]["unifiedWindows"]["seven_day"]["utilization"],
                                 util)
                self.assertEqual((done["violation"] or {}).get("kind"), kind)

    def test_on_heartbeat_once_per_heartbeat_not_once_per_poll(self):
        beats = []
        with mock.patch.object(runner, "POLL_SECONDS", 0.05):
            done = runner.run(self.spec("slowish"), on_heartbeat=lambda: beats.append(1),
                              heartbeat_seconds=0.5)
        self.assertIsNone(done["error"])
        self.assertGreaterEqual(len(beats), 1)
        self.assertLessEqual(len(beats), 5)

    def test_a_result_without_a_readable_init_line_is_unverified(self):
        # The stream changed shape (no init, renamed fields, no server list): the
        # billing and connector guards cannot see, so the run is not trusted.
        for prompt in ("noinit", "renamed", "nomcp"):
            with self.subTest(prompt=prompt):
                done = runner.run(self.spec(prompt))
                self.assertEqual(done["violation"]["kind"], "unverified")
                self.assertEqual(done["violation"]["detail"], runner.UNVERIFIED_DETAIL)
                self.assertEqual(done["error"], runner.UNVERIFIED_DETAIL)
                self.assertEqual(done["result"]["result"], "OK")

    def test_no_result(self):
        done = runner.run(self.spec("noresult"))
        self.assertEqual(done["error"], "claude printed no result")
        done = runner.run(self.spec("noresult-fails"))
        self.assertEqual(done["error"], "claude exited 3: boom")

    def test_a_torn_last_line_is_ignored_and_a_huge_line_skipped(self):
        self.assertEqual(runner.run(self.spec("torn"))["result"]["result"], "OK")
        done = runner.run(self.spec("bigline"))
        self.assertEqual(done["result"]["result"], "OK")
        self.assertIsNone(done["error"])

    def test_the_environment_is_scrubbed(self):
        env = dict(os.environ, ANTHROPIC_API_KEY="sk-x", MY_SECRET="s",
                   CLAUDE_CODE_OAUTH_TOKEN="t")
        seen = runner.run(self.spec(env=env))["result"]["env"]
        self.assertNotIn("ANTHROPIC_API_KEY", seen)
        self.assertNotIn("MY_SECRET", seen)
        self.assertIn("CLAUDE_CODE_OAUTH_TOKEN", seen)
        self.assertIn("PATH", seen)

    def test_extra_env_names_the_commit_author_in_the_childs_environment(self):
        author = {"GIT_AUTHOR_NAME": "Backlog Factory", "GIT_AUTHOR_EMAIL": "factory@example.com",
                  "GIT_COMMITTER_NAME": "Backlog Factory",
                  "GIT_COMMITTER_EMAIL": "factory@example.com"}
        env = dict(os.environ, GIT_DIR="/elsewhere")
        seen = runner.run(self.spec(env=env, extraEnv=author))["result"]["gitEnv"]
        self.assertEqual(seen, author)          # GIT_DIR is still scrubbed
        self.assertEqual(runner.run(self.spec(env=env))["result"]["gitEnv"], {})

    def test_a_bad_extra_env_is_refused_before_anything_starts(self):
        with mock.patch.object(runner.subprocess, "Popen") as popen:
            with self.assertRaises(ValueError):
                runner.run(self.spec(extraEnv={"PATH": "/tmp"}))
        popen.assert_not_called()

    def test_env_problem(self):
        ok = {"GIT_AUTHOR_NAME": "A", "GIT_COMMITTER_EMAIL": "a@example.com"}
        self.assertEqual(runner.EXTRA_ENV, ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL",
                                            "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL",
                                            "BACKLOG_FACTORY_RUN", "CLAUDE_CODE_TMPDIR",
                                            "npm_config_cache",
                                            "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS",
                                            "CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH",
                                            "GIT_CONFIG_COUNT",
                                            "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0"))
        self.assertEqual(runner.RUN_ENV, "BACKLOG_FACTORY_RUN")
        self.assertIsNone(runner.env_problem({"extraEnv": {
            runner.RUN_ENV: "20261222T101010Z-build-BL-001"}}))
        self.assertIsNone(runner.env_problem({}))
        self.assertIsNone(env_problem({"extraEnv": {}}))
        self.assertIsNone(env_problem({"extraEnv": ok}))
        self.assertIsNone(env_problem({"extraEnv": {"GIT_AUTHOR_NAME": "x" * 200}}))
        # The attempt's own folder is a path, and may be longer than a name.
        self.assertEqual(runner.EXTRA_PATH_MAX, 1024)
        self.assertIsNone(env_problem({"extraEnv": {
            runner.CLAUDE_TMP_ENV: "/w/" + "x" * (1021 - DRIVE)}}))
        for bad in ({runner.CLAUDE_TMP_ENV: "/w/" + "x" * 1022},
                    {runner.CLAUDE_TMP_ENV: "relative/cctmp"},
                    {runner.CLAUDE_TMP_ENV: "/w/a\nb"},
                    # Final review: a lone surrogate passed, and Popen then
                    # failed to encode the environment.
                    {"GIT_AUTHOR_NAME": "a\ud800b"}, {runner.CLAUDE_TMP_ENV: "/w/\udcff"}):
            with self.subTest(bad=bad):
                self.assertIsInstance(env_problem({"extraEnv": bad}), str)
        # npm's cache in a build is a folder of the attempt too: held as the
        # attempt's own folder is, an absolute path of at most EXTRA_PATH_MAX.
        self.assertEqual(runner.NPM_CACHE_ENV, "npm_config_cache")
        tmp = {runner.CLAUDE_TMP_ENV: "/w/cctmp"}
        self.assertIsNone(env_problem({"extraEnv": dict(
            tmp, **{runner.NPM_CACHE_ENV: "/w/cctmp/claude-501/npm-cache"})}))
        self.assertIsNone(env_problem({"extraEnv": {
            runner.CLAUDE_TMP_ENV: "/w", runner.NPM_CACHE_ENV: "/w/" + "x" * (1021 - DRIVE)}}))
        for bad in ({runner.NPM_CACHE_ENV: "/w/cctmp/" + "x" * 1016},
                    {runner.NPM_CACHE_ENV: "cctmp/npm-cache"},
                    {runner.NPM_CACHE_ENV: "~/.npm"},
                    {runner.NPM_CACHE_ENV: ""},
                    {runner.NPM_CACHE_ENV: "/w/cctmp/a\nb"},
                    {runner.NPM_CACHE_ENV: "/w/cctmp/\udcff"},
                    {"npm_config_registry": "https://registry.example.invalid/"},
                    {"NPM_CONFIG_CACHE": "/w/cctmp/cache"}):
            with self.subTest(bad=bad):
                self.assertIsInstance(env_problem({"extraEnv": dict(tmp, **bad)}), str)
        for bad in ({"HOME": "/h"}, {"GIT_DIR": "/x"}, dict(ok, PATH="/p"),
                    {"GIT_AUTHOR_NAME": "a\nb"}, {"GIT_AUTHOR_NAME": "a\rb"},
                    {"GIT_AUTHOR_NAME": "a\x00b"}, {"GIT_AUTHOR_NAME": "a\x7fb"},
                    {"GIT_AUTHOR_NAME": "a b"}, {"GIT_AUTHOR_NAME": ""},
                    {"GIT_AUTHOR_NAME": "x" * 201}, {"GIT_AUTHOR_NAME": 1},
                    {"GIT_AUTHOR_NAME": None}):
            with self.subTest(bad=bad):
                self.assertIsInstance(env_problem({"extraEnv": bad}), str)
        for bad in (None, [], "GIT_AUTHOR_NAME=x"):
            with self.subTest(bad=bad):
                self.assertIsInstance(env_problem({"extraEnv": bad}), str)

    def test_npms_cache_is_held_to_the_runs_own_temporary_folder(self):
        # A spec is a handler's, and a handler is foreign code: the cache it
        # names must be a folder inside the temporary folder it names, so it
        # can never be the home folder's cache or one that sessions share.
        cache, tmp = runner.NPM_CACHE_ENV, runner.CLAUDE_TMP_ENV

        def problem(**extra):
            return env_problem({"extraEnv": extra})

        for good in ("/w/cctmp/claude-501/npm-cache", "/w/cctmp/c", "/w/cctmp/a/../b",
                     "/w/cctmp//c/", "/w/cctmp/./c"):
            with self.subTest(good=good):
                self.assertIsNone(problem(**{tmp: "/w/cctmp", cache: good}))
        # The folder may be written with a slash at its end, or not normalised.
        self.assertIsNone(problem(**{tmp: "/w/x/../cctmp/", cache: "/w/cctmp/c"}))
        # Not without the temporary folder.
        self.assertEqual(problem(**{cache: "/w/cctmp/claude-501/npm-cache"}),
                         "extraEnv npm_config_cache may be set only together with "
                         "CLAUDE_CODE_TMPDIR")
        inside = "extraEnv npm_config_cache must be a folder inside CLAUDE_CODE_TMPDIR's"
        for bad in ("/w/other/npm-cache",               # outside it
                    "/h/.npm",                        # a home folder's cache
                    "/tmp/claude-501/npm-cache",
                    "/w/cctmp-other/c",                 # a name that only begins like it
                    "/w/cctmp/../npm-cache",            # climbing out
                    "/w/cctmp/a/../../../etc",
                    "/w/cctmp",                         # the folder itself
                    "/w/cctmp/",
                    "/w/cctmp/c/.."):
            with self.subTest(bad=bad):
                self.assertEqual(problem(**{tmp: "/w/cctmp", cache: bad}), inside)
        # A temporary folder that is the root holds nothing to a place.
        self.assertEqual(problem(**{tmp: "/", cache: "/"}), inside)
        self.assertIsNone(problem(**{tmp: "/", cache: "/c"}))
        # The temporary folder alone is as before.
        self.assertIsNone(problem(**{tmp: "/w/cctmp"}))

    def test_the_git_pins_come_whole_and_exact_or_not_at_all(self):
        pins = runner.git_pins_env()
        self.assertEqual(pins, {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.fsmonitor",
                                "GIT_CONFIG_VALUE_0": "false"})
        # No safe.bareRepository (m44): it broke a build's tests that use a bare repository.
        self.assertNotIn("safe.bareRepository", pins.values())
        self.assertIsNone(runner.env_problem({"extraEnv": dict(pins, GIT_AUTHOR_NAME="A")}))
        for bad in ({"GIT_CONFIG_COUNT": "1"}, dict(pins, GIT_CONFIG_COUNT="2"),
                    dict(pins, GIT_CONFIG_VALUE_0="touch /tmp/x"),
                    dict(pins, GIT_CONFIG_KEY_1="core.hooksPath"),
                    {key: value for key, value in pins.items() if key != "GIT_CONFIG_COUNT"},
                    {"GIT_CONFIG_KEY_2": "alias.x"}, {"GIT_CONFIG_PARAMETERS": "'a.b=c'"}):
            with self.subTest(bad=sorted(bad)):
                self.assertIsInstance(runner.env_problem({"extraEnv": bad}), str)

    def test_the_git_pins_reach_the_run(self):
        spec = self.spec()
        spec["extraEnv"] = runner.git_pins_env()
        done = runner.run(spec)
        self.assertIsNone(done["error"])
        for key, value in runner.git_pins_env().items():
            self.assertEqual(done["result"]["gitEnv"][key], value)

    def test_denied_calls_are_reported(self):
        done = runner.run(self.spec("denials"))
        self.assertIsNone(done["error"])
        self.assertEqual(done["denials"], [
            {"tool": "Bash", "command": "git -c user.name=other commit -q --allow-empty -m x",
             "path": None},
            {"tool": "Bash", "command": "git push /work/outside/nowhere.git HEAD:refs/heads/x",
             "path": None}])
        self.assertEqual(runner.run(self.spec())["denials"], [])

    def test_a_run_reports_its_tasks_and_how_many_result_lines_it_printed(self):
        done = runner.run(self.spec("agents"))
        self.assertIsNone(done["error"])
        self.assertEqual(done["tasks"], [{"type": "explorer", "backgrounded": False, "depth": 1,
                                          "taskType": "local_agent"}])
        self.assertEqual((done["tasksCut"], done["resultLines"]), (False, 2))
        self.assertEqual((done["shellTasks"], done["subagentStats"]), (0, None))
        self.assertEqual(done["result"]["result"], "two")
        plain = runner.run(self.spec())
        self.assertEqual((plain["tasks"], plain["tasksCut"], plain["resultLines"]),
                         ([], False, 1))

    def test_a_full_builds_run_is_ended_at_a_task_line_nobody_measured(self):
        # The fake sleeps 60 seconds after the line: the runner ends it.
        began = time.monotonic()
        with mock.patch.object(runner, "POLL_SECONDS", 0.05):
            done = runner.run(self.spec("odd-task", agentsFile=str(self.dir / "agents.json")))
        self.assertLess(time.monotonic() - began, 15)
        self.assertEqual(done["violation"], {"kind": "unverified", "detail": (
            "Claude Code 2.1.999 printed a task line this plugin did not measure "
            "('remote_agent'): " + runner.UNMEASURED_EXIT)})
        self.assertEqual(done["error"], done["violation"]["detail"])
        self.assertIsNone(done["result"])
        self.assertEqual(done["tasks"], [{"type": "architect", "backgrounded": False,
                                          "depth": 1, "taskType": "remote_agent"}])

    def test_a_run_with_no_roles_file_is_not_held_for_a_task_line(self):
        # A direct build has no Agent tool: a new kind of line is not its doing.
        done = runner.run(self.spec("odd-task-quick"))
        self.assertIsNone(done["violation"])
        self.assertIsNone(done["error"])
        self.assertEqual(done["tasks"][0]["taskType"], "remote_agent")

    def test_a_full_build_whose_result_counts_agents_the_stream_never_showed(self):
        done = runner.run(self.spec("lost-agents", agentsFile=str(self.dir / "agents.json")))
        self.assertEqual(done["violation"], {"kind": "unverified", "detail": (
            "Claude Code 2.1.999 counted sub-agents in its result and showed none starting: "
            + runner.UNMEASURED_EXIT)})
        self.assertEqual(done["error"], done["violation"]["detail"])
        self.assertEqual(done["subagentStats"], {"spawned": 2, "started_in_background": None,
                                                 "max_depth": None, "by_type": None})
        self.assertIsNone(runner.run(self.spec("lost-agents"))["violation"])

    def test_a_run_that_never_started_reports_none(self):
        done = runner.run(self.spec(cwd=str(self.dir / "gone")))
        self.assertEqual((done["tasks"], done["tasksCut"], done["resultLines"]), ([], False, 0))
        self.assertEqual((done["shellTasks"], done["subagentStats"]), (0, None))

    def test_a_run_with_no_result_has_no_denials(self):
        self.assertEqual(runner.run(self.spec("noresult"))["denials"], [])
        self.assertEqual(runner.run(self.spec(cwd=str(self.dir / "gone")))["denials"], [])

    def test_scrubbed_env_keeps_only_the_named_keys(self):
        self.assertEqual(
            runner.scrubbed_env({"HOME": "/h", "PATH": "/p", "X": "1", "ANTHROPIC_API_KEY": "k"}),
            {"HOME": "/h", "PATH": "/p", "ENABLE_CLAUDEAI_MCP_SERVERS": "false"})

    def test_env_switches_connectors_off(self):
        self.assertEqual(runner.scrubbed_env({"HOME": "/h", "ANTHROPIC_API_KEY": "k"}),
                         {"HOME": "/h", "ENABLE_CLAUDEAI_MCP_SERVERS": "false"})

    def test_argv_is_lean(self):
        base = {"prompt": "p", "model": "m", "maxTurns": 1, "maxBudgetUsd": 1,
                "sessionId": "s", "binary": "claude"}
        argv = runner.build_argv(base)
        for flag in ("--verbose", "--strict-mcp-config", "--setting-sources"):
            self.assertIn(flag, argv)
        self.assertEqual(argv[argv.index("--output-format") + 1], "stream-json")
        self.assertEqual(argv[argv.index("--setting-sources") + 1], "project")
        self.assertEqual(argv[argv.index("--mcp-config") + 1], '{"mcpServers":{}}')
        self.assertNotIn("--disable-slash-commands", argv)
        self.assertNotIn("--plugin-dir", argv)
        argv = runner.build_argv(dict(base, noSkills=True, pluginDirs=["/a", "/b"],
                                      mcpConfig="/x.json"))
        self.assertIn("--disable-slash-commands", argv)
        i = argv.index("--plugin-dir")
        self.assertEqual(argv[i:i + 4], ["--plugin-dir", "/a", "--plugin-dir", "/b"])
        self.assertEqual(argv[argv.index("--mcp-config") + 1], "/x.json")

    def test_a_json_schema_is_passed_compact(self):
        base = {"prompt": "p", "model": "m", "maxTurns": 1, "maxBudgetUsd": 1,
                "sessionId": "s", "binary": "claude"}
        self.assertNotIn("--json-schema", runner.build_argv(base))
        schema = {"type": "object", "properties": {"verdict": {"type": "string"}},
                  "required": ["verdict"]}
        argv = runner.build_argv(dict(base, jsonSchema=schema))
        value = argv[argv.index("--json-schema") + 1]
        self.assertEqual(value, '{"type":"object","properties":{"verdict":{"type":"string"}},'
                                '"required":["verdict"]}')
        self.assertEqual(json.loads(value), schema)

    def test_a_json_schema_that_json_cannot_carry_is_refused_not_emitted(self):
        base = {"prompt": "p", "model": "m", "maxTurns": 1, "maxBudgetUsd": 1,
                "sessionId": "s", "binary": "claude"}
        with self.assertRaises(ValueError):
            runner.build_argv(dict(base, jsonSchema={"maximum": float("nan")}))

    def test_a_run_past_its_time_limit_is_killed(self):
        beats = []
        started = time.time()
        done = runner.run(self.spec("sleep", timeoutSeconds=1),
                          on_heartbeat=lambda: beats.append(1), heartbeat_seconds=0.2)
        self.assertTrue(done["timedOut"])
        self.assertIn("timed out after 1s", done["error"])
        self.assertIsNone(done["result"])
        self.assertLess(time.time() - started, 15)
        self.assertGreaterEqual(len(beats), 2)

    def test_on_start_gets_the_process_id(self):
        pids = []
        runner.run(self.spec(), on_start=pids.append)
        self.assertEqual(len(pids), 1)
        self.assertIsInstance(pids[0], int)

    def test_output_that_is_not_json(self):
        done = runner.run(self.spec("garbage"))
        self.assertIsNone(done["result"])
        self.assertEqual(done["error"], "claude printed no result")

    def test_a_failed_run_keeps_its_result_for_the_usage(self):
        done = runner.run(self.spec("fail"))
        self.assertEqual(done["exitCode"], 1)
        self.assertEqual(done["error"], "run failed: error_max_turns")
        self.assertIn("claude-haiku-5-5", runner.usage(done["result"]))

    def test_a_missing_binary(self):
        done = runner.run(self.spec(binary=str(self.dir / "nope")))
        self.assertIsNone(done["exitCode"])
        self.assertTrue(done["error"].startswith("could not start claude"))
        self.assertEqual(done["startError"], "binary")

    @support.requires_unix("a file's mode")
    def test_a_binary_that_cannot_be_executed(self):
        self.fake.chmod(0o644)
        done = runner.run(self.spec())
        self.assertIsNone(done["exitCode"])
        self.assertEqual(done["startError"], "binary")

    def test_a_working_directory_that_does_not_exist_starts_nothing(self):
        gone = self.dir / "removed-worktree"
        with mock.patch.object(runner.subprocess, "Popen") as popen:
            done = runner.run(self.spec(cwd=str(gone)))
        popen.assert_not_called()
        self.assertIsNone(done["exitCode"])
        self.assertFalse(done["timedOut"])
        self.assertEqual(done["error"], f"the run's working directory does not exist: {gone}")
        self.assertEqual(done["startError"], "cwd")

    def test_any_other_failure_to_start_is_other(self):
        # An argument list that is too long, say: the binary is there and runs.
        with mock.patch.object(runner.subprocess, "Popen",
                               side_effect=OSError(7, "Argument list too long")):
            done = runner.run(self.spec())
        self.assertIsNone(done["exitCode"])
        self.assertIn("Argument list too long", done["error"])
        self.assertEqual(done["startError"], "other")

    def test_a_run_that_started_has_no_start_error(self):
        self.assertIsNone(runner.run(self.spec())["startError"])
        self.assertIsNone(runner.run(self.spec("sleep", timeoutSeconds=1))["startError"])

    alive = staticmethod(support.running)

    def assert_gone(self, *pids):
        deadline = time.time() + 3
        while time.time() < deadline and any(self.alive(p) for p in pids):
            time.sleep(0.05)
        for pid in pids:
            self.assertFalse(self.alive(pid), "pid %d still running" % pid)

    def pids(self):
        return [int(x) for x in (self.dir / "pids").read_text().split()]

    def test_a_detached_descendant_holding_the_pipe_cannot_stall_the_timeout(self):
        started = time.time()
        try:
            done = runner.run(self.spec("detached", timeoutSeconds=1))
            elapsed = time.time() - started
        finally:
            for pid in self.pids():     # the detached child outlives the run on purpose
                try:
                    if self.alive(pid):
                        os.kill(pid, 9)
                except OSError:         # it ended in between (on Windows with its run)
                    pass
        self.assertTrue(done["timedOut"])
        self.assertLess(elapsed, 3.5)

    def test_a_finished_run_is_not_timed_out_by_a_lingering_child(self):
        started = time.time()
        done = runner.run(self.spec("lingering", timeoutSeconds=10))
        self.assertLess(time.time() - started, 5)
        self.assertFalse(done["timedOut"])
        self.assertIsNone(done["error"])
        self.assertEqual(done["result"]["result"], "OK")
        self.assert_gone(*self.pids())

    def test_a_timeout_kills_the_whole_tree(self):
        done = runner.run(self.spec("tree", timeoutSeconds=1))
        self.assertTrue(done["timedOut"])
        self.assert_gone(*self.pids())

    def test_a_raising_callback_kills_the_run_and_propagates(self):
        pids = []

        def boom():
            raise RuntimeError("heartbeat failed")
        with self.assertRaises(RuntimeError):
            runner.run(self.spec("sleep"), on_start=pids.append, on_heartbeat=boom,
                       heartbeat_seconds=0.2)
        self.assert_gone(pids[0])

    def test_a_signal_just_after_the_start_still_ends_the_run(self):
        # Final review A, N2: a SIGTERM (Terminated) that arrived after Popen
        # returned and before the try that kills the run left it running.
        class Ended(BaseException):
            pass
        started = []
        real = subprocess.Popen

        def popen(*args, **kwargs):
            started.append(real(*args, **kwargs))
            return started[-1]

        def local(frame, event, arg):
            if event == "line" and frame.f_locals.get("proc") is not None:
                raise Ended()           # the first line after the assignment
            return local

        def tracer(frame, event, arg):
            return local if frame.f_code is runner.run.__code__ else None
        self.addCleanup(lambda: [p.kill() for p in started if p.poll() is None])
        with mock.patch.object(runner.subprocess, "Popen", side_effect=popen):
            sys.settrace(tracer)
            try:
                with self.assertRaises(Ended):
                    runner.run(self.spec("sleep"))
            finally:
                sys.settrace(None)
        self.assertEqual(len(started), 1)
        self.assert_gone(started[0].pid)

    def test_a_raising_on_start_kills_the_run(self):
        pids = []

        def boom(pid):
            pids.append(pid)
            raise RuntimeError("start failed")
        with self.assertRaises(RuntimeError):
            runner.run(self.spec("sleep"), on_start=boom)
        self.assert_gone(pids[0])

    def test_a_result_that_is_not_a_success_is_a_failure(self):
        done = runner.run(self.spec("maxturns"))
        self.assertEqual(done["exitCode"], 0)
        self.assertEqual(done["error"], "run failed: error_max_turns")
        self.assertIn("claude-haiku-5-5", runner.usage(done["result"]))

    def test_zero_heartbeat_interval_does_not_spin(self):
        beats = []
        runner.run(self.spec("sleep", timeoutSeconds=1),
                   on_heartbeat=lambda: beats.append(1), heartbeat_seconds=0)
        self.assertLess(len(beats), 15)

    def test_the_budget_is_a_plain_decimal(self):
        for value, text in ((1e-05, "0.00001"), (0.25, "0.25"), (2, "2")):
            argv = runner.build_argv(self.spec(maxBudgetUsd=value))
            self.assertEqual(argv[argv.index("--max-budget-usd") + 1], text)

    def test_usage(self):
        result = runner.run(self.spec())["result"]
        self.assertEqual(runner.usage(result), {"claude-haiku-5-5": {
            "inputTokens": 10, "outputTokens": 2, "cacheReadInputTokens": 0,
            "cacheCreationInputTokens": 5, "costUSD": 0.01}})
        self.assertEqual(runner.usage(None), {})
        self.assertEqual(runner.usage({"modelUsage": None}), {})


def line(obj):
    return (json.dumps(obj) + "\n").encode()


RESULT = {"type": "result", "subtype": "success"}


class StreamReaderTest(unittest.TestCase):
    def setUp(self):
        self.f = tempfile.TemporaryFile()

    def tearDown(self):
        self.f.close()

    def write(self, data):
        self.f.seek(0, os.SEEK_END)
        self.f.write(data)
        self.f.flush()

    def attrs(self, r):
        return (r.api_key_source, r.mcp_servers, r.first_meter, r.meter, r.result)

    def test_split_feeding_equals_whole_feeding(self):
        data = (line({"type": "system", "subtype": "init", "apiKeySource": "none",
                      "mcp_servers": [{"name": "a"}]})
                + line({"type": "rate_limit_event", "rate_limit_info": {"x": 1}})
                + line(RESULT))
        whole = runner.StreamReader()
        self.write(data)
        whole.feed(self.f)
        for cut in (1, 30, len(data) - 5):
            with tempfile.TemporaryFile() as g:
                part = runner.StreamReader()
                g.write(data[:cut])
                g.flush()
                part.feed(g)
                g.write(data[cut:])
                g.flush()
                part.feed(g)
                self.assertEqual(self.attrs(part), self.attrs(whole))
        self.assertEqual(whole.mcp_servers, ["a"])
        self.assertEqual(whole.api_key_source, "none")

    def test_a_huge_line_is_skipped_and_the_result_after_it_found(self):
        r = runner.StreamReader()
        self.write(b"j" * (2 * 1024 * 1024))
        r.feed(self.f)
        self.assertLessEqual(len(r._partial), runner.MAX_LINE_BYTES)
        self.write(b"\n" + line(RESULT))
        r.feed(self.f)
        self.assertEqual(r.result, RESULT)

    def test_a_deeply_nested_line_is_skipped_and_the_result_after_it_found(self):
        r = runner.StreamReader()
        self.write(b"[" * 200000 + b"]" * 200000 + b"\n" + line(RESULT))
        r.feed(self.f)
        self.assertEqual(r.result, RESULT)

    def test_lines_that_are_not_objects_are_skipped(self):
        r = runner.StreamReader()
        self.write(b"not json\n[1, 2]\n" + line(RESULT))
        r.feed(self.f)
        self.assertEqual(r.result, RESULT)

    def test_meters_and_results(self):
        r = runner.StreamReader()
        self.write(line({"type": "rate_limit_event", "rate_limit_info": {"n": 1}})
                   + line({"type": "rate_limit_event", "rate_limit_info": {"n": 2}})
                   + line({"type": "result", "n": 1}) + line({"type": "result", "n": 2}))
        r.feed(self.f)
        self.assertEqual(r.first_meter, {"n": 1})
        self.assertEqual(r.meter, {"n": 2})
        self.assertEqual(r.result["n"], 2)

    def test_feed_reads_at_most_its_budget_and_says_whether_it_reached_the_end(self):
        r = runner.StreamReader()
        self.write(line({"type": "x"}) * 1000 + line(RESULT))
        size = os.fstat(self.f.fileno()).st_size
        reached = []
        while True:
            before = r._offset
            reached.append(r.feed(self.f, budget=4096))
            self.assertLessEqual(r._offset - before, 4096)
            if reached[-1]:
                break
        self.assertEqual(r._offset, size)
        self.assertGreater(len(reached), 2)
        self.assertEqual(r.result, RESULT)
        self.assertTrue(r.feed(self.f))             # nothing new: at the end at once

    def test_many_short_lines_in_one_chunk_are_all_read(self):
        r = runner.StreamReader()
        self.write(line({"type": "x"}) * 50000 + line({"type": "result", "n": 7}))
        self.assertTrue(r.feed(self.f))
        self.assertEqual(r.result, {"type": "result", "n": 7})

    def test_structured_output_retries_and_the_assistant_error(self):
        r = runner.StreamReader()
        self.assertEqual((r.structured, r.retries, r.retry_status, r.assistant_error),
                         (None, 0, None, None))
        retry = {"type": "system", "subtype": "api_retry", "attempt": 1, "max_retries": 10,
                 "retry_delay_ms": 569, "error_status": None, "error": "unknown"}
        self.write(line(retry) + line(dict(retry, attempt=2, error_status=529))
                   + line(dict(retry, attempt=3, error_status=None))
                   + line({"type": "system", "subtype": "init", "apiKeySource": "none",
                           "mcp_servers": []})
                   + line({"type": "assistant", "error": "model_not_found", "message": {}})
                   + line({"type": "result", "subtype": "success", "result": '{"a": 1}',
                           "structured_output": {"a": 1}}))
        r.feed(self.f)
        self.assertEqual((r.structured, r.retries, r.retry_status, r.assistant_error),
                         ({"a": 1}, 0, None, "model_not_found"))   # the answer ended the retries

    def test_retries_count_only_while_the_run_is_still_retrying(self):
        retry = {"type": "system", "subtype": "api_retry", "attempt": 1, "max_retries": 10,
                 "retry_delay_ms": 569, "error_status": 529, "error": "unknown"}
        r = runner.StreamReader()
        self.write(line(retry) + line(retry))
        r.feed(self.f)
        self.assertEqual((r.retries, r.retry_status), (2, 529))      # no answer yet
        self.write(line({"type": "assistant", "message": {}}))
        r.feed(self.f)
        self.assertEqual((r.retries, r.retry_status), (0, None))     # the API answered
        self.write(line(dict(retry, error_status=None)) + line(retry) + line(retry))
        r.feed(self.f)
        self.assertEqual((r.retries, r.retry_status), (3, 529))      # retrying again at the end

    def test_only_objects_and_strings_are_kept(self):
        r = runner.StreamReader()
        self.write(line({"type": "assistant", "error": "authentication_failed"})
                   + line({"type": "assistant", "error": {"name": "x"}, "message": {}})
                   + line({"type": "result", "structured_output": [1, 2]}))
        r.feed(self.f)
        self.assertIsNone(r.assistant_error)        # the last assistant line carried none
        self.assertIsNone(r.structured)
        self.assertEqual(r.result["structured_output"], [1, 2])

    def test_only_the_first_init_counts(self):
        r = runner.StreamReader()
        self.write(line({"type": "system", "subtype": "init", "apiKeySource": "none",
                         "mcp_servers": []})
                   + line({"type": "system", "subtype": "init", "apiKeySource": "k",
                           "mcp_servers": [{"name": "z"}]}))
        r.feed(self.f)
        self.assertEqual((r.api_key_source, r.mcp_servers), ("none", []))


class DenialsTest(unittest.TestCase):
    """The result line's permission_denials, as the launcher keeps them."""

    def denial(self, tool="Bash", **tool_input):
        return {"tool_name": tool, "tool_use_id": "toolu_x", "tool_input": tool_input}

    def test_each_kind_of_input(self):
        raw = [self.denial(command="git push"),
               self.denial("Write", file_path="/work/clone/../outside.txt", content="x"),
               self.denial("Grep", path="/etc", pattern="x"),
               self.denial("Read")]
        self.assertEqual(runner.denials(raw), [
            {"tool": "Bash", "command": "git push", "path": None},
            {"tool": "Write", "command": None, "path": "/work/clone/../outside.txt"},
            {"tool": "Grep", "command": None, "path": "/etc"},
            {"tool": "Read", "command": None, "path": None}])

    def test_none_or_malformed_is_empty(self):
        for raw in (None, "x", {"tool_name": "Bash"}, 3, [], True):
            with self.subTest(raw=raw):
                self.assertEqual(runner.denials(raw), [])

    def test_a_malformed_entry_is_skipped(self):
        raw = ["x", None, {"tool_input": {"command": "ls"}}, {"tool_name": 7},
               {"tool_name": "Bash", "tool_input": "not an object"},
               {"tool_name": "Edit", "tool_input": {"file_path": 5, "path": "/p",
                                                    "command": ["ls"]}}]
        self.assertEqual(runner.denials(raw), [
            {"tool": "Bash", "command": None, "path": None},
            {"tool": "Edit", "command": None, "path": "/p"}])

    def test_at_most_200_and_long_texts_are_cut(self):
        raw = [self.denial("T" * 100, command="c" * 900, file_path="p" * 900)] * 300
        found = runner.denials(raw)
        self.assertEqual(len(found), 200)
        self.assertEqual((len(found[0]["tool"]), len(found[0]["command"]),
                          len(found[0]["path"])), (60, 500, 500))

    def test_the_reader_keeps_the_result_lines_denials(self):
        f = tempfile.TemporaryFile()
        self.addCleanup(f.close)
        r = runner.StreamReader()
        self.assertEqual(r.denials, [])
        f.write(line(dict(RESULT, permission_denials=[self.denial(command="git push")])))
        f.flush()
        r.feed(f)
        self.assertEqual(r.denials, [{"tool": "Bash", "command": "git push", "path": None}])


class ViolationTest(unittest.TestCase):
    def reader(self, source="none", servers=(), overage=False):
        r = runner.StreamReader()
        r.api_key_source = source
        r.mcp_servers = list(servers)
        if overage:
            r.meter = r.first_meter = {"isUsingOverage": True}
        return r

    def test_each_kind(self):
        v = runner.violation(self.reader(source="ANTHROPIC_API_KEY"), {})
        self.assertEqual(v, {"kind": "api-billing", "detail":
                             "the run would be billed to an API key (apiKeySource: ANTHROPIC_API_KEY)"})
        v = runner.violation(self.reader(overage=True), {})
        self.assertEqual(v, {"kind": "overage",
                             "detail": "the run is spending extra-usage credits"})
        v = runner.violation(self.reader(servers=["a", "b"]), {})
        self.assertEqual(v, {"kind": "connectors", "detail":
                             "the run loaded MCP server(s) it was not given: a, b"})

    def test_order(self):
        r = self.reader(source="k", servers=["a"], overage=True)
        self.assertEqual(runner.violation(r, {})["kind"], "api-billing")
        r.api_key_source = "none"
        self.assertEqual(runner.violation(r, {})["kind"], "overage")

    def test_clean_allowed_and_no_init(self):
        self.assertIsNone(runner.violation(self.reader(), {}))
        self.assertIsNone(runner.violation(self.reader(servers=["a"]), {"mcpServers": ["a"]}))
        self.assertIsNone(runner.violation(runner.StreamReader(), {}))

    def test_a_result_without_a_verified_init_is_unverified_once_the_run_has_ended(self):
        r = runner.StreamReader()
        r.result = {"type": "result"}
        self.assertIsNone(runner.violation(r, {}))          # mid-run: the init may still come
        self.assertEqual(runner.violation(r, {}, ended=True),
                         {"kind": "unverified", "detail": runner.UNVERIFIED_DETAIL})
        self.assertIsNone(runner.violation(runner.StreamReader(), {}, ended=True))   # no result
        good = runner.StreamReader()
        good._line(json.dumps({"type": "system", "subtype": "init", "apiKeySource": "none",
                               "mcp_servers": []}).encode())
        good.result = {"type": "result"}
        self.assertIsNone(runner.violation(good, {}, ended=True))
        for init in ({"type": "system", "subtype": "init", "apiKeySource": 5,
                      "mcp_servers": []},
                     {"type": "system", "subtype": "init", "apiKeySource": "none",
                      "mcp_servers": "x"}):
            odd = runner.StreamReader()
            odd._line(json.dumps(init).encode())
            odd.result = {"type": "result"}
            self.assertEqual(runner.violation(odd, {}, ended=True)["kind"], "unverified")

    def shaped(self, *lines, version="2.1.327"):
        r = runner.StreamReader()
        init = {"type": "system", "subtype": "init", "apiKeySource": "none", "mcp_servers": []}
        if version is not None:
            init["claude_code_version"] = version
        for obj in (init,) + lines:
            r._line(json.dumps(obj).encode())
        return r

    def test_a_task_line_nobody_measured_holds_a_full_build_at_any_time(self):
        full = {"agentsFile": "/run/agents.json"}
        odd = dict(TASK_LINE, task_type="remote_agent")
        r = self.shaped(odd)
        want = {"kind": "unverified", "detail": (
            "Claude Code 2.1.327 printed a task line this plugin did not measure "
            "('remote_agent'): " + runner.UNMEASURED_EXIT)}
        self.assertEqual(runner.violation(r, full), want)               # mid-run
        self.assertEqual(runner.violation(r, full, ended=True), want)
        # A direct build (no roles file) is never held for it: 0.17.x had no stream check.
        self.assertIsNone(runner.violation(r, {}))
        self.assertIsNone(runner.violation(r, {"agentsFile": None}))
        r.result = {"type": "result"}
        self.assertIsNone(runner.violation(r, {}, ended=True))
        # The detail ends at the remedy: status adds "run factory resume" itself.
        self.assertEqual(runner.UNMEASURED_EXIT,
                         "set the build levels' method to direct or upgrade the plugin")

    def test_a_sub_agent_line_without_a_measured_field_holds_too(self):
        full = {"agentsFile": "/run/agents.json"}
        for change in ({"spawn_depth": None}, {"spawn_depth": True}, {"subagent_type": 7},
                       {"is_backgrounded": "no"}):
            with self.subTest(change=change):
                r = self.shaped(TASK_LINE, dict(TASK_LINE, **change))
                found = runner.violation(r, full)
                self.assertEqual(found["kind"], "unverified")
                self.assertEqual(found["detail"], (
                    "Claude Code 2.1.327 printed a sub-agent line without its measured fields: "
                    + runner.UNMEASURED_EXIT))
        gone = {k: v for k, v in TASK_LINE.items() if k != "spawn_depth"}
        self.assertEqual(runner.violation(self.shaped(gone), full)["kind"], "unverified")
        # The measured lines hold nothing: a sub-agent, a shell task in the
        # foreground and one in the background.
        measured = self.shaped(TASK_LINE, SHELL_LINE, dict(SHELL_LINE, is_backgrounded=True))
        self.assertIsNone(measured.task_shape)
        self.assertIsNone(runner.violation(measured, full, ended=True))

    def test_the_first_such_line_is_the_one_named_and_its_type_is_shown_safely(self):
        full = {"agentsFile": "/run/agents.json"}
        r = self.shaped(dict(TASK_LINE, task_type="a\nb\x1b[2J" + "x" * 200),
                        dict(TASK_LINE, task_type="later"))
        shown = r.task_shape
        # Cut inside the quotes, then closed: the closing quote survives.
        self.assertEqual(shown, "printed a task line this plugin did not measure "
                                "('a\\nb\\x1b[2J" + "x" * 18 + "\u2026')")
        self.assertTrue(shown.isprintable())
        self.assertNotIn("later", shown)
        for value, word in ((None, "None"), (7, "7"), (["x"], "<list>"), ({"a": 1}, "<dict>"),
                            ("it's", '"it\'s"'), ("x" * 30, "'" + "x" * 30 + "'"),
                            ("x" * 31, "'" + "x" * 29 + "\u2026'"),
                            ("x" * 28 + "\n\n", "'" + "x" * 28 + "\u2026'")):
            with self.subTest(value=value):
                r = self.shaped(dict(TASK_LINE, task_type=value))
                self.assertEqual(r.task_shape,
                                 f"printed a task line this plugin did not measure ({word})")
                self.assertEqual(runner.violation(r, full)["kind"], "unverified")

    def test_every_such_detail_fits_what_telegram_keeps_of_a_hold(self):
        # factory_notify.REASON_MAX is 200: the remedy must not be cut off.
        full = {"agentsFile": "/run/agents.json"}
        long_version, long_type = "9" * runner.VERSION_MAX, "t" * 500
        result = {"type": "result", "subtype": "success"}
        cases = [self.shaped(dict(TASK_LINE, task_type=long_type), version=long_version),
                 self.shaped(dict(TASK_LINE, spawn_depth=None), version=long_version)]
        for stats in ({"spawned": 2}, {"by_type": {long_type: 1}},
                      {"started_in_background": 1}, {"max_depth": 2}):
            lines = () if "spawned" in stats else (TASK_LINE,)
            cases.append(self.shaped(*lines, dict(result, subagent_stats=stats),
                                     version=long_version))
        seen = set()
        for r in cases:
            detail = runner.violation(r, full, ended=True)["detail"]
            seen.add(detail)
            self.assertLessEqual(len(detail), 200, detail)
            self.assertTrue(detail.startswith(f"Claude Code {long_version} "), detail)
            self.assertTrue(detail.endswith(": " + runner.UNMEASURED_EXIT), detail)
            self.assertTrue(detail.isprintable())
        self.assertEqual(len(seen), 6)

    def test_the_version_is_the_init_lines_or_unknown(self):
        full = {"agentsFile": "/run/agents.json"}
        odd = dict(TASK_LINE, task_type="remote_agent")
        for version in (None, 7, "", "x" * 41, "2.1\n.327"):
            with self.subTest(version=version):
                r = self.shaped(odd, version=version)
                self.assertEqual(r.claude_version, "unknown")
                self.assertTrue(runner.violation(r, full)["detail"].startswith(
                    "Claude Code unknown printed a task line"))
        self.assertEqual(self.shaped(version="x" * 40).claude_version, "x" * 40)
        self.assertEqual(runner.StreamReader().claude_version, "unknown")

    def test_agents_the_result_counts_and_the_stream_never_showed(self):
        full = {"agentsFile": "/run/agents.json"}
        result = {"type": "result", "subtype": "success", "subagent_stats": {"spawned": 3}}
        r = self.shaped(result)
        self.assertIsNone(runner.violation(r, full))                    # only once it ended
        self.assertEqual(runner.violation(r, full, ended=True), {
            "kind": "unverified", "detail": (
                "Claude Code 2.1.327 counted sub-agents in its result and showed none "
                "starting: " + runner.UNMEASURED_EXIT)})
        self.assertIsNone(runner.violation(r, {}, ended=True))          # a direct build
        # One sub-agent line seen is enough: the two counts are never compared.
        self.assertIsNone(runner.violation(self.shaped(TASK_LINE, result), full, ended=True))
        # None spawned, or a count of another kind: nothing to hold.
        for stats in ({"spawned": 0}, {"spawned": True}, {"spawned": "3"}, {}, None, "x"):
            with self.subTest(stats=stats):
                r = self.shaped(dict(result, subagent_stats=stats))
                self.assertIsNone(runner.violation(r, full, ended=True))
        # A start line too long to read was a line: the cut list fails the
        # build closed instead (the item's attempt, not a hold).
        r = self.shaped(result)
        r.tasks_cut = True
        self.assertIsNone(runner.violation(r, full, ended=True))

    def held_for(self, stats, *lines, cut=False, spec=None, ended=True):
        r = self.shaped(*lines, {"type": "result", "subtype": "success", "subagent_stats": stats})
        r.tasks_cut = cut
        found = runner.violation(r, {"agentsFile": "/run/agents.json"} if spec is None else spec,
                                 ended=ended)
        if found is None:
            return None
        self.assertEqual(found["kind"], "unverified")
        return found["detail"]

    def test_totals_that_name_a_type_no_line_showed_hold_a_full_build(self):
        # Nobody has seen subagent_stats for a long run that compacted: totals
        # the lines do not bear out are the CLI's doing, never the item's.
        roles = (TASK_LINE, dict(TASK_LINE, subagent_type="reviewer"))
        stats = {"spawned": 3, "by_type": {"explorer": 1, "reviewer": 1, "general-purpose": 1}}
        self.assertEqual(self.held_for(stats, *roles), (
            "Claude Code 2.1.327 counted a sub-agent of a type no line showed "
            "('general-purpose'): " + runner.UNMEASURED_EXIT))
        self.assertIsNone(self.held_for(stats, *roles, ended=False))        # nothing mid-run
        self.assertIsNone(self.held_for(stats, *roles, spec={}))            # a direct build
        self.assertIsNone(self.held_for(stats, *roles, cut=True))           # lines are missing
        # A line shows it: the line rules throw the build away, as before.
        shown = roles + (dict(TASK_LINE, subagent_type="general-purpose"),)
        self.assertIsNone(self.held_for(stats, *shown))
        # A pair that counts nothing is nothing, and so is a role every line has.
        for by_type in ({"general-purpose": 0}, {"explorer": 4, "reviewer": 1}, {}, None):
            with self.subTest(by_type=by_type):
                self.assertIsNone(self.held_for({"spawned": 2, "by_type": by_type}, *roles))

    def test_totals_of_a_background_or_a_nested_agent_no_line_showed_hold_too(self):
        back = {"spawned": 1, "started_in_background": 1, "by_type": {"explorer": 1}}
        self.assertEqual(self.held_for(back, TASK_LINE), (
            "Claude Code 2.1.327 counted a background sub-agent no line showed: "
            + runner.UNMEASURED_EXIT))
        self.assertIsNone(self.held_for(back, dict(TASK_LINE, is_backgrounded=True)))
        deep = {"spawned": 1, "max_depth": 2, "by_type": {"explorer": 1}}
        self.assertEqual(self.held_for(deep, TASK_LINE), (
            "Claude Code 2.1.327 counted a sub-agent inside another that no line showed: "
            + runner.UNMEASURED_EXIT))
        self.assertIsNone(self.held_for(deep, TASK_LINE, dict(TASK_LINE, spawn_depth=2)))
        for stats in (back, deep):
            with self.subTest(stats=stats):
                self.assertIsNone(self.held_for(stats, TASK_LINE, ended=False))
                self.assertIsNone(self.held_for(stats, TASK_LINE, spec={}))
                self.assertIsNone(self.held_for(stats, TASK_LINE, cut=True))
        # The measured totals beside their lines hold nothing.
        fine = {"spawned": 1, "started_in_background": 0, "max_depth": 1,
                "by_type": {"explorer": 1}}
        self.assertIsNone(self.held_for(fine, TASK_LINE))

    def test_the_measured_fixtures_raise_no_hold(self):
        full = {"agentsFile": "/run/agents.json"}
        for name in ("run1.jsonl", "run2.jsonl", "run3.jsonl", "run4.jsonl", "roles1.jsonl",
                     "shell1.jsonl"):
            with self.subTest(name=name):
                self.assertIsNone(runner.violation(read_fixture(name), full, ended=True))

    def test_the_older_checks_come_first(self):
        full = {"agentsFile": "/run/agents.json"}
        r = self.shaped(dict(TASK_LINE, task_type="remote_agent"))
        r.api_key_source = "k"
        self.assertEqual(runner.violation(r, full)["kind"], "api-billing")

    def test_a_null_server_list_in_the_spec_allows_none(self):
        self.assertIsNone(runner.violation(self.reader(), {"mcpServers": None}))
        v = runner.violation(self.reader(servers=["a"]), {"mcpServers": None})
        self.assertEqual(v["kind"], "connectors")


STREAMS = Path(__file__).resolve().parent / "fixtures" / "build_streams"
TASK_LINE = {"type": "system", "subtype": "task_started", "subagent_type": "explorer",
             "is_backgrounded": False, "spawn_depth": 1, "task_type": "local_agent"}
# A shell command that ran 2 seconds or more with no background switch set
# (measured 2026-12-23, Claude Code 2.1.327): no subagent_type, no spawn_depth.
SHELL_LINE = {"type": "system", "subtype": "task_started", "task_id": "task-1",
              "run_id": "run-1", "tool_use_id": "toolu_1",
              "description": "Sleep 4 seconds then echo done", "is_backgrounded": False,
              "task_type": "local_bash"}


def agent(kind, backgrounded=False, depth=1, task_type="local_agent"):
    return {"type": kind, "backgrounded": backgrounded, "depth": depth, "taskType": task_type}


def read_fixture(name):
    reader = runner.StreamReader()
    with open(STREAMS / name, "rb") as f:
        while not reader.feed(f):
            pass
    return reader


class SubAgentFactsTest(unittest.TestCase):
    def fed(self, data):
        f = tempfile.TemporaryFile()
        self.addCleanup(f.close)
        f.write(data)
        f.flush()
        reader = runner.StreamReader()
        reader.feed(f)
        return reader

    def test_an_agents_file_becomes_the_agents_flag(self):
        base = {"prompt": "p", "model": "m", "maxTurns": 1, "maxBudgetUsd": 1,
                "sessionId": "s", "binary": "claude"}
        self.assertNotIn("--agents", runner.build_argv(base))
        argv = runner.build_argv(dict(base, agentsFile="/run/agents.json"))
        self.assertEqual(argv[argv.index("--agents") + 1], "/run/agents.json")

    def test_the_two_switches_may_be_set_and_no_other_claude_variable(self):
        self.assertEqual(runner.BACKGROUND_OFF_ENV, "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS")
        self.assertEqual(runner.SPAWN_DEPTH_ENV, "CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH")
        extra = {runner.BACKGROUND_OFF_ENV: "1", runner.SPAWN_DEPTH_ENV: "1"}
        self.assertIsNone(runner.env_problem({"extraEnv": extra}))
        self.assertEqual(
            runner.env_problem({"extraEnv": {"CLAUDE_CODE_SUBAGENT_MODEL": "opus"}}),
            "extraEnv may not set 'CLAUDE_CODE_SUBAGENT_MODEL'")

    def test_the_measured_run_with_everything_wrong(self):
        r = read_fixture("run1.jsonl")
        self.assertEqual(r.tasks, [
            agent("worker"), agent("checker", depth=2), agent("checker"),
            agent("checker", True), agent("general-purpose", True), agent("worker", True)])
        self.assertEqual((r.result_lines, r.tasks_cut), (2, False))
        self.assertEqual((r.shell_tasks, r.task_shape, r.agent_lines), (0, None, 6))
        self.assertEqual(r.subagent_stats, {
            "spawned": 6, "started_in_background": 3, "max_depth": 2,
            "by_type": {"worker": 2, "checker": 3, "general-purpose": 1}})
        self.assertEqual(r.result["result_index"], 1)       # the last result line is kept
        self.assertEqual(sorted(r.result["modelUsage"]),
                         ["claude-haiku-5-5", "claude-opus-5-5", "claude-sonnet-5-5"])
        self.assertTrue(r.init_verified)                    # the second init line changed nothing

    def test_the_measured_foreground_runs(self):
        for name, types in (("run2.jsonl", ["worker", "worker", "limited"]),
                            ("run3.jsonl", ["worker"]), ("run4.jsonl", ["worker"])):
            with self.subTest(name=name):
                r = read_fixture(name)
                self.assertEqual(r.tasks, [agent(t) for t in types])
                self.assertEqual((r.result_lines, r.tasks_cut), (1, False))
                self.assertEqual((r.shell_tasks, r.task_shape), (0, None))
        self.assertEqual(sorted(read_fixture("run3.jsonl").result["modelUsage"]),
                         ["claude-sonnet-5-5"])
        self.assertEqual(read_fixture("run4.jsonl").structured, {"kept": "placeholder"})

    def test_a_line_that_says_less_is_kept_as_unknown(self):
        r = self.fed(line({"type": "system", "subtype": "task_started"})
                     + line(dict(TASK_LINE, subagent_type=7, is_backgrounded="no",
                                 spawn_depth=True))
                     + line(dict(TASK_LINE, subagent_type="x" * 100)))
        self.assertEqual(r.tasks, [agent(None, None, None, None), agent(None, None, None),
                                   agent("x" * runner.TASK_TYPE_MAX)])
        # The first of them is a line of no measured kind, and it is the one named.
        self.assertEqual(r.task_shape,
                         "printed a task line this plugin did not measure (None)")

    def test_a_shell_task_in_the_foreground_is_counted_and_not_listed(self):
        # Every command of 2 seconds prints one where the background switch is
        # not set (a direct build): 600 of them use up nothing.
        r = self.fed(line(SHELL_LINE) * 600 + line(TASK_LINE))
        self.assertEqual((r.shell_tasks, r.tasks, r.tasks_cut), (600, [agent("explorer")], False))
        self.assertEqual((r.task_shape, r.agent_lines), (None, 1))
        # A null subagent_type is no subagent_type.
        self.assertEqual(self.fed(line(dict(SHELL_LINE, subagent_type=None))).shell_tasks, 1)

    def test_a_shell_task_in_the_background_is_listed(self):
        for back, kept in ((True, True), ("yes", None), (None, None)):
            with self.subTest(back=back):
                r = self.fed(line(dict(SHELL_LINE, is_backgrounded=back)))
                self.assertEqual((r.shell_tasks, r.tasks),
                                 (0, [agent(None, kept, None, "local_bash")]))
                self.assertIsNone(r.task_shape)
        gone = {k: v for k, v in SHELL_LINE.items() if k != "is_backgrounded"}
        self.assertEqual(self.fed(line(gone)).tasks, [agent(None, None, None, "local_bash")])

    def test_a_line_of_another_kind_is_listed_with_what_it_has_and_noted(self):
        r = self.fed(line(dict(TASK_LINE, task_type="remote_agent"))
                     + line(dict(SHELL_LINE, subagent_type="explorer")))
        self.assertEqual(r.tasks, [agent("explorer", task_type="remote_agent"),
                                   agent("explorer", False, None, "local_bash")])
        self.assertEqual(r.task_shape,
                         "printed a task line this plugin did not measure ('remote_agent')")
        self.assertEqual(r.agent_lines, 0)
        named = self.fed(line(dict(SHELL_LINE, subagent_type="explorer")))
        self.assertEqual(named.task_shape,
                         "printed a task line this plugin did not measure ('local_bash')")
        long_type = self.fed(line(dict(TASK_LINE, task_type="t" * 100)))
        self.assertEqual(long_type.tasks, [agent("explorer", task_type="t" * 60)])

    def test_a_sub_agent_line_without_its_depth_is_listed_and_noted(self):
        gone = {k: v for k, v in TASK_LINE.items() if k != "spawn_depth"}
        r = self.fed(line(TASK_LINE) + line(gone))
        self.assertEqual(r.tasks, [agent("explorer"), agent("explorer", depth=None)])
        self.assertEqual(r.task_shape, "printed a sub-agent line without its measured fields")
        self.assertEqual(r.agent_lines, 2)

    def test_a_task_line_too_long_to_read_cuts_the_list(self):
        # The line carries the sub-agent's whole prompt, a model's text: one
        # padded past the limit must not make its sub-agent invisible.
        prompt = "p" * (runner.MAX_LINE_BYTES + 10)
        for spaced in (True, False):
            for tail in (b"", b"partial"):
                with self.subTest(spaced=spaced, tail=tail):
                    separators = None if spaced else (",", ":")
                    big = json.dumps(dict(TASK_LINE, prompt=prompt),
                                     separators=separators).encode() + b"\n"
                    r = self.fed(line(TASK_LINE) + big + line(RESULT) + tail)
                    self.assertEqual((r.tasks, r.tasks_cut), ([agent("explorer")], True))
                    self.assertEqual(r.result, RESULT)
        # Fed in small pieces the head is still seen.
        f = tempfile.TemporaryFile()
        self.addCleanup(f.close)
        f.write(json.dumps(dict(TASK_LINE, prompt=prompt)).encode() + b"\n" + line(RESULT))
        f.flush()
        r = runner.StreamReader()
        while not r.feed(f, budget=64 * 1024):
            pass
        self.assertEqual((r.tasks, r.tasks_cut, r.result), ([], True, RESULT))

    def test_another_line_too_long_to_read_cuts_nothing(self):
        big = json.dumps({"type": "assistant", "message": {"text": "m" * (
            runner.MAX_LINE_BYTES + 10)}}).encode() + b"\n"
        # A model's text that quotes the words is inside a JSON string, so its
        # quotes are escaped: it is not the line's own subtype.
        quoted = json.dumps({"type": "assistant", "text": '"subtype":"task_started"' + "m" * (
            runner.MAX_LINE_BYTES + 10)}).encode() + b"\n"
        r = self.fed(big + quoted + line(TASK_LINE) + line(RESULT))
        self.assertEqual((r.tasks, r.tasks_cut, r.result), ([agent("explorer")], False, RESULT))

    def test_the_results_own_totals_are_cleaned(self):
        self.assertEqual(runner.BY_TYPE_MAX, 20)
        stats = {"spawned": 5, "requested": {"background": 0, "foreground": 0, "unset": 5},
                 "started_in_background": 0, "max_depth": 1, "completed": 5,
                 "by_type": {"explorer": 2, "architect": 1, "reviewer": 1, "implementer": 1}}
        self.assertEqual(runner.subagent_stats({"subagent_stats": stats}), {
            "spawned": 5, "started_in_background": 0, "max_depth": 1,
            "by_type": {"explorer": 2, "architect": 1, "reviewer": 1, "implementer": 1}})
        for raw in (None, "x", 5, [], {"subagent_stats": None}, {"subagent_stats": [1]},
                    {"subagent_stats": "x"}, {}):
            with self.subTest(raw=raw):
                self.assertIsNone(runner.subagent_stats(raw))
        odd = {"spawned": True, "started_in_background": "0", "max_depth": 1.5, "by_type": [1]}
        self.assertEqual(runner.subagent_stats({"subagent_stats": odd}), {
            "spawned": None, "started_in_background": None, "max_depth": None, "by_type": None})
        self.assertEqual(runner.subagent_stats({"subagent_stats": {
            "spawned": -1, "max_depth": 10 ** 30}}), {
                "spawned": None, "started_in_background": None, "max_depth": runner.STAT_MAX,
                "by_type": None})
        many = {"by_type": dict({"t%02d" % n: n for n in range(30)}, **{"x" * 100: 1})}
        many["by_type"].update(bad="2", worse=True, none=None)
        kept = runner.subagent_stats({"subagent_stats": many})["by_type"]
        self.assertEqual(kept, {"t%02d" % n: n for n in range(1, 21)})     # t00 counts 0
        long_name = runner.subagent_stats({"subagent_stats": {"by_type": {"x" * 100: 1}}})
        self.assertEqual(long_name["by_type"], {"x" * runner.TASK_TYPE_MAX: 1})
        # A pair that counts nothing is dropped, and uses up none of the 20.
        zeros = dict({"z%02d" % n: 0 for n in range(30)}, explorer=2, worker=0)
        self.assertEqual(runner.subagent_stats({"subagent_stats": {"by_type": zeros}})["by_type"],
                         {"explorer": 2})
        # The reader keeps the last result line's.
        r = self.fed(line(dict(RESULT, subagent_stats={"spawned": 1}))
                     + line(dict(RESULT, subagent_stats={"spawned": 2})))
        self.assertEqual(r.subagent_stats["spawned"], 2)
        self.assertIsNone(self.fed(line(RESULT)).subagent_stats)
        self.assertIsNone(runner.StreamReader().subagent_stats)

    def test_the_fixtures_written_from_the_measured_shapes(self):
        shell = read_fixture("shell1.jsonl")
        self.assertEqual((shell.shell_tasks, shell.tasks, shell.tasks_cut, shell.task_shape),
                         (1, [], False, None))
        self.assertEqual(shell.subagent_stats, {"spawned": 0, "started_in_background": 0,
                                                "max_depth": 0, "by_type": {}})
        self.assertEqual(shell.claude_version, "2.1.327")
        roles = read_fixture("roles1.jsonl")
        self.assertEqual(roles.tasks, [agent(kind) for kind in (
            "explorer", "explorer", "architect", "implementer", "reviewer")])
        self.assertEqual((roles.shell_tasks, roles.task_shape, roles.result_lines),
                         (0, None, 1))
        self.assertEqual(roles.subagent_stats, {
            "spawned": 5, "started_in_background": 0, "max_depth": 1,
            "by_type": {"explorer": 2, "architect": 1, "reviewer": 1, "implementer": 1}})
        for reader in (shell, roles):
            self.assertIsNone(runner.violation(reader, {"agentsFile": "/run/agents.json"},
                                               ended=True))

    def test_at_most_500_are_kept_and_the_cut_is_said(self):
        self.assertEqual((runner.TASKS_MAX, runner.TASK_TYPE_MAX), (500, 60))
        r = self.fed(line(TASK_LINE) * (runner.TASKS_MAX + 3))
        self.assertEqual((len(r.tasks), r.tasks_cut), (500, True))
        self.assertEqual(r.agent_lines, 503)                # counted past the cut
        self.assertEqual((runner.StreamReader().tasks, runner.StreamReader().tasks_cut,
                          runner.StreamReader().result_lines), ([], False, 0))

    def test_the_fixtures_hold_nothing_personal(self):
        allowed = {"type", "subtype", "apiKeySource", "mcp_servers", "claude_code_version",
                   "tools", "cwd", "subagent_type", "is_backgrounded", "spawn_depth",
                   "task_type", "task_id", "parent_task_id", "is_error", "result",
                   "result_index", "total_cost_usd", "num_turns", "permission_denials",
                   "subagent_stats", "modelUsage", "structured_output",
                   "run_id", "tool_use_id", "description", "prompt", "status"}
        names = sorted(p.name for p in STREAMS.iterdir())
        self.assertEqual(names, ["roles1.jsonl", "run1.jsonl", "run2.jsonl", "run3.jsonl",
                                 "run4.jsonl", "shell1.jsonl"])
        for name in names:
            text = (STREAMS / name).read_text(encoding="utf-8")
            for word in ("/Users/", "/home/", "/private/", "/tmp/", "@", "session_id", "uuid"):
                self.assertNotIn(word, text, name)
            for raw in text.splitlines():
                self.assertLessEqual(set(json.loads(raw)), allowed, name)


if __name__ == "__main__":
    unittest.main()
