"""factory_runner against a fake `claude` executable. No real run is started."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import factory_runner as runner  # noqa: E402

# A stand-in for the claude CLI. The prompt chooses its behaviour, because the
# runner scrubs the environment and a test cannot steer it through that.
FAKE = """#!{python}
import json, os, sys, time
args = sys.argv[1:]
prompt = args[args.index("-p") + 1]
if prompt == "sleep":
    time.sleep(60)
if prompt == "garbage":
    print("this is not json")
    sys.exit(0)
out = {"type": "result", "subtype": "success", "is_error": False, "result": "OK",
       "total_cost_usd": 0.01, "num_turns": 1,
       "credential_expires_at": "2027-01-08T12:00:00Z",
       "modelUsage": {"claude-haiku-5-5": {"inputTokens": 10, "outputTokens": 2,
                                           "cacheReadInputTokens": 0,
                                           "cacheCreationInputTokens": 5, "costUSD": 0.01,
                                           "contextWindow": 1000000}},
       "argv": args, "env": sorted(os.environ), "cwd": os.getcwd(),
       "stdin_closed": sys.stdin.read() == ""}
if prompt == "fail":
    out.update(subtype="error_max_turns", is_error=True)
    print(json.dumps(out))
    sys.exit(1)
print(json.dumps(out))
"""


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.dir = Path(self._dir.name).resolve()
        self.fake = self.dir / "claude"
        self.fake.write_text(FAKE.replace("{python}", sys.executable))
        self.fake.chmod(0o755)

    def tearDown(self):
        self._dir.cleanup()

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
        self.assertEqual(argv[:2], ["-p", "hello"])
        for flag, value in (("--output-format", "json"), ("--model", "haiku"),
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

    def test_the_environment_is_scrubbed(self):
        env = dict(os.environ, ANTHROPIC_API_KEY="sk-x", MY_SECRET="s",
                   CLAUDE_CODE_OAUTH_TOKEN="t")
        seen = runner.run(self.spec(env=env))["result"]["env"]
        self.assertNotIn("ANTHROPIC_API_KEY", seen)
        self.assertNotIn("MY_SECRET", seen)
        self.assertIn("CLAUDE_CODE_OAUTH_TOKEN", seen)
        self.assertIn("PATH", seen)

    def test_scrubbed_env_keeps_only_the_named_keys(self):
        self.assertEqual(
            runner.scrubbed_env({"HOME": "/h", "PATH": "/p", "X": "1", "ANTHROPIC_API_KEY": "k"}),
            {"HOME": "/h", "PATH": "/p"})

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
        self.assertIn("not JSON", done["error"])

    def test_a_failed_run_keeps_its_result_for_the_usage(self):
        done = runner.run(self.spec("fail"))
        self.assertEqual(done["exitCode"], 1)
        self.assertEqual(done["error"], "run failed: error_max_turns")
        self.assertIn("claude-haiku-5-5", runner.usage(done["result"]))

    def test_a_missing_binary(self):
        done = runner.run(self.spec(binary=str(self.dir / "nope")))
        self.assertIsNone(done["exitCode"])
        self.assertTrue(done["error"].startswith("could not start claude"))

    def test_usage(self):
        result = runner.run(self.spec())["result"]
        self.assertEqual(runner.usage(result), {"claude-haiku-5-5": {
            "inputTokens": 10, "outputTokens": 2, "cacheReadInputTokens": 0,
            "cacheCreationInputTokens": 5, "costUSD": 0.01}})
        self.assertEqual(runner.usage(None), {})
        self.assertEqual(runner.usage({"modelUsage": None}), {})


if __name__ == "__main__":
    unittest.main()
