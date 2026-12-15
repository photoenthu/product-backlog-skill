"""The machine-wide run slot. Every test points the machine folder at a
temporary directory: a test must never queue behind, or block, a real factory
running on the computer it runs on."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import factory_machine as machine  # noqa: E402

NOW = datetime(2026, 12, 14, 15, 0, 0, tzinfo=timezone.utc)
# A separate process that takes the slot and sits on it until it is killed.
HOLDER = """
import sys, time
from datetime import datetime, timezone
sys.path.insert(0, sys.argv[1])
import factory_machine
with factory_machine.turn(sys.argv[2], "holder", datetime.now(timezone.utc), 10) as turn:
    print("held" if turn["held"] else "refused", flush=True)
    time.sleep(60)
"""


def later(minutes):
    return NOW + timedelta(minutes=minutes)


class Machine(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        base = Path(self._dir.name).resolve()
        self.dir = base / "machine"
        self._before = os.environ.get(machine.ENV)
        os.environ[machine.ENV] = str(self.dir)
        self.a = base / "alpha" / "product-backlog.json"
        self.b = base / "beta" / "product-backlog.json"
        self.c = base / "gamma" / "product-backlog.json"

    def tearDown(self):
        if self._before is None:
            os.environ.pop(machine.ENV, None)
        else:
            os.environ[machine.ENV] = self._before
        self._dir.cleanup()

    def ask(self, path, name, now=NOW, tick=10):
        """Ask for a turn and give it straight back. Returns what turn() said."""
        with machine.turn(path, name, now, tick) as turn:
            return dict(turn)

    def queue(self):
        return json.loads((self.dir / "queue.json").read_text())


class FolderTest(Machine):
    def test_the_folder(self):
        self.assertEqual(machine.machine_dir(), self.dir)
        del os.environ[machine.ENV]
        self.assertEqual(machine.machine_dir(),
                         Path.home() / ".claude" / "product-backlog-factory")

    def test_the_limit(self):
        self.assertEqual(machine.max_runs(), 1)                 # no file
        self.dir.mkdir(parents=True)
        for text, expected in (('{"maxConcurrentRuns": 2}', 2), ('{"maxConcurrentRuns": 8}', 8),
                               ('{"maxConcurrentRuns": 0}', 1), ('{"maxConcurrentRuns": 9}', 1),
                               ('{"maxConcurrentRuns": "2"}', 1),
                               ('{"maxConcurrentRuns": true}', 1),
                               ("{}", 1), ("[2]", 1), ("{not json", 1)):
            (self.dir / "config.json").write_text(text)
            self.assertEqual(machine.max_runs(), expected, text)


class TurnTest(Machine):
    def test_a_free_machine_grants_the_turn(self):
        with machine.turn(self.a, "alpha", NOW, 10) as turn:
            self.assertEqual(turn, {"held": True, "detail": None})
            self.assertEqual(self.queue()["running"], {"1": {
                "name": "alpha", "path": str(self.a), "since": "2026-12-14T15:00:00Z"}})
        self.assertEqual(self.queue(), {"waiting": {}, "running": {}})

    def test_a_second_factory_is_refused_while_one_runs(self):
        with machine.turn(self.a, "alpha", NOW, 10):
            self.assertEqual(self.ask(self.b, "beta"), {
                "held": False,
                "detail": "another factory is running on this machine (alpha)"})
            self.assertEqual(self.queue()["waiting"], {str(self.b): {
                "name": "beta", "since": "2026-12-14T15:00:00Z",
                "expires": "2026-12-14T15:21:00Z"}})
        self.assertTrue(self.ask(self.b, "beta", later(1))["held"])
        self.assertEqual(self.queue()["waiting"], {})

    def test_the_longest_waiting_factory_goes_first(self):
        with machine.turn(self.a, "alpha", NOW, 10):
            self.ask(self.b, "beta", later(1))
            self.ask(self.c, "gamma", later(2))
        self.assertEqual(self.ask(self.c, "gamma", later(3)), {
            "held": False, "detail": "waiting for its turn on this machine, behind beta"})
        self.assertTrue(self.ask(self.b, "beta", later(4))["held"])
        self.assertTrue(self.ask(self.c, "gamma", later(5))["held"])

    def test_the_factory_that_just_ran_gives_way_to_one_that_waited(self):
        with machine.turn(self.a, "alpha", NOW, 10):
            self.ask(self.b, "beta", later(5))
        again = self.ask(self.a, "alpha", later(10))
        self.assertFalse(again["held"])
        self.assertIn("behind beta", again["detail"])
        self.assertTrue(self.ask(self.b, "beta", later(15))["held"])
        self.assertTrue(self.ask(self.a, "alpha", later(20))["held"])

    def test_a_waiting_entry_lapses_when_its_factory_stops_asking(self):
        with machine.turn(self.a, "alpha", NOW, 10):
            self.ask(self.b, "beta")                      # kept until 15:21
        self.assertFalse(self.ask(self.a, "alpha", later(20))["held"])
        self.assertTrue(self.ask(self.a, "alpha", later(21))["held"])

    def test_the_wait_is_kept_for_two_of_the_factorys_own_ticks(self):
        with machine.turn(self.a, "alpha", NOW, 10):
            self.ask(self.b, "beta", tick=30)
            self.assertEqual(self.queue()["waiting"][str(self.b)]["expires"],
                             "2026-12-14T16:01:00Z")

    def test_withdraw(self):
        with machine.turn(self.a, "alpha", NOW, 10):
            self.ask(self.b, "beta")
        machine.withdraw(self.b)
        self.assertTrue(self.ask(self.a, "alpha", later(1))["held"])
        machine.withdraw(self.c)                          # was not waiting: nothing happens

    def test_two_slots(self):
        self.dir.mkdir(parents=True)
        (self.dir / "config.json").write_text('{"maxConcurrentRuns": 2}')
        with machine.turn(self.a, "alpha", NOW, 10) as one:
            with machine.turn(self.b, "beta", NOW, 10) as two:
                self.assertTrue(one["held"] and two["held"])
                self.assertEqual(self.ask(self.c, "gamma")["detail"],
                                 "another factory is running on this machine (alpha, beta)")
            self.assertTrue(self.ask(self.c, "gamma", later(1))["held"])

    def test_an_error_inside_the_turn_still_frees_the_slot(self):
        with self.assertRaises(RuntimeError):
            with machine.turn(self.a, "alpha", NOW, 10):
                raise RuntimeError("the run blew up")
        self.assertTrue(self.ask(self.b, "beta")["held"])
        self.assertEqual(self.queue()["running"], {})

    def test_a_damaged_queue_file_is_started_again(self):
        self.dir.mkdir(parents=True)
        (self.dir / "queue.json").write_text("{not json")
        self.assertTrue(self.ask(self.a, "alpha")["held"])
        (self.dir / "queue.json").write_text(
            '{"waiting": {"x": 5, "y": {"since": 1}}, "running": []}')
        self.assertTrue(self.ask(self.a, "alpha")["held"])
        self.assertEqual(self.queue(), {"waiting": {}, "running": {}})

    def test_the_slot_is_freed_when_its_holder_is_killed(self):
        holder = subprocess.Popen([sys.executable, "-c", HOLDER, str(SCRIPTS), str(self.a)],
                                  stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            self.assertFalse(self.ask(self.b, "beta")["held"])
            holder.kill()
            holder.wait(timeout=10)
            # Nothing tidied up after the holder; the kernel freed its lock.
            self.assertTrue(self.ask(self.b, "beta", later(1))["held"])
        finally:
            if holder.poll() is None:
                holder.kill()
                holder.wait(timeout=10)
            holder.stdout.close()


if __name__ == "__main__":
    unittest.main()
