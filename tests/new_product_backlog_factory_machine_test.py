"""The machine-wide run slot. Every test points the machine folder at a
temporary directory: a test must never queue behind, or block, a real factory
running on the computer it runs on."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))     # support
from support import not_on_windows  # noqa: E402
not_on_windows("release 2: one run at a time on a computer")

import errno
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import factory_machine as machine  # noqa: E402
import factory_store as store  # noqa: E402

NOW = datetime(2026, 12, 14, 15, 0, 0, tzinfo=timezone.utc)
# A JSON text nested too deeply to decode: json.loads raises RecursionError.
DEEP = "[" * 1_000_000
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


class MeterTest(Machine):
    def test_read_meter_on_an_empty_folder(self):
        self.assertEqual(machine.read_meter(), machine.EMPTY_METER)
        self.assertFalse(self.dir.exists())

    def test_read_meter_gives_a_copy(self):
        machine.read_meter()["windows"]["x"] = 1
        self.assertEqual(machine.EMPTY_METER["windows"], {})

    def test_a_damaged_or_wrongly_shaped_file_is_empty(self):
        self.dir.mkdir(parents=True)
        for text in ("{not json", "[]", '{"windows": [], "byModel": {}, "samples": {}}',
                     '{"windows": {}, "byModel": {}, "samples": {}, "overage": 3}'):
            (self.dir / "meter.json").write_text(text)
            self.assertEqual(machine.read_meter(), machine.EMPTY_METER, text)

    def test_a_meter_nested_too_deeply_to_decode_is_empty(self):
        self.dir.mkdir(parents=True)
        (self.dir / "meter.json").write_text(DEEP)
        self.assertEqual(machine.read_meter(), machine.EMPTY_METER)

    def test_update_meter_writes_returns_and_accumulates(self):
        window = {"utilization": 0.1, "resetsAt": "2026-12-20T06:00:00Z",
                  "status": "allowed", "at": "2026-12-14T15:00:00Z"}

        def first(meter):
            meter["windows"]["seven_day"] = dict(window)

        got = machine.update_meter(first)
        self.assertEqual(got["windows"], {"seven_day": window})
        self.assertEqual(json.loads((self.dir / "meter.json").read_text()), got)
        seen = []
        machine.update_meter(lambda meter: seen.append(dict(meter["windows"])))
        self.assertEqual(seen, [{"seven_day": window}])

    def put(self, **parts):
        meter = {"version": 1, "windows": {}, "byModel": {}, "overage": None, "samples": {}}
        meter.update(parts)
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "meter.json").write_text(json.dumps(meter))

    def test_malformed_windows_are_dropped_or_mended(self):
        self.put(windows={
            "a": 5, "b": {"utilization": "x"}, "c": {"utilization": True}, "d": {},
            "e": {"utilization": 0.5, "resetsAt": 3, "status": None, "at": ["x"]},
            "f": {"utilization": 1, "resetsAt": "R", "status": "rejected", "at": "T"}})
        self.assertEqual(machine.read_meter()["windows"], {
            "e": {"utilization": 0.5, "resetsAt": None, "status": "allowed", "at": None},
            "f": {"utilization": 1, "resetsAt": "R", "status": "rejected", "at": "T"}})

    def test_malformed_by_model_entries_are_dropped(self):
        self.put(byModel={"a": 3, "b": {"windows": "seven_day"}, "c": {"windows": [1]},
                          "d": {}, "e": {"at": "T", "windows": ["seven_day"]}})
        self.assertEqual(machine.read_meter()["byModel"],
                         {"e": {"at": "T", "windows": ["seven_day"]}})

    def test_only_usable_samples_are_kept(self):
        good = {"at": "T", "usdPerPoint": 0.5, "model": "opus"}
        self.put(samples={"a": "junk", "b": ["junk", {"usdPerPoint": "x"}, {"usdPerPoint": 0},
                                             {"usdPerPoint": -1}, {"usdPerPoint": True},
                                             {}, good, {"usdPerPoint": 2}]})
        self.assertEqual(machine.read_meter()["samples"],
                         {"b": [good, {"usdPerPoint": 2}]})
        (self.dir / "meter.json").write_text(
            '{"samples": {"b": [{"usdPerPoint": NaN}, {"usdPerPoint": Infinity}]}}')
        self.assertEqual(machine.read_meter()["samples"], {"b": []})

    def test_an_overage_that_is_not_an_object_is_none(self):
        for overage in (3, "x", [1], None):
            self.put(overage=overage, windows={"a": {"utilization": 0.1}})
            meter = machine.read_meter()
            self.assertIsNone(meter["overage"], overage)
            self.assertIn("a", meter["windows"])     # the rest is kept

    def test_update_meter_hands_the_change_a_clean_meter(self):
        self.put(windows={"a": 5}, samples={"b": ["junk"]})
        seen = []
        machine.update_meter(lambda meter: seen.append((dict(meter["windows"]),
                                                        dict(meter["samples"]))))
        self.assertEqual(seen, [({}, {"b": []})])
        self.assertEqual(json.loads((self.dir / "meter.json").read_text())["samples"], {"b": []})

    def test_update_meter_raises_queue_busy_while_the_lock_is_held(self):
        self.dir.mkdir(parents=True)
        fd = os.open(str(self.dir / "queue.lock"), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with mock.patch.object(machine, "QUEUE_LOCK_TRIES", 2), \
                    mock.patch.object(machine, "QUEUE_LOCK_PAUSE", 0):
                with self.assertRaises(machine.QueueBusy):
                    machine.update_meter(lambda meter: None)
        finally:
            os.close(fd)
        self.assertFalse((self.dir / "meter.json").exists())


class FolderTest(Machine):
    def test_the_folder(self):
        self.assertEqual(machine.machine_dir(), self.dir)
        del os.environ[machine.ENV]
        self.assertEqual(machine.machine_dir(),
                         Path.home() / ".claude" / "product-backlog-factory")

    def test_the_folder_is_the_stores(self):
        # One definition: a test that sets or reads either name sees the other.
        self.assertIs(machine.ENV, store.MACHINE_ENV)
        self.assertIs(machine.machine_dir, store.machine_dir)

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

    def test_a_config_nested_too_deeply_to_decode_is_one(self):
        self.dir.mkdir(parents=True)
        (self.dir / "config.json").write_text(DEEP)
        self.assertEqual(machine.max_runs(), 1)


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

    def test_a_queue_nested_too_deeply_to_decode_is_started_again(self):
        self.dir.mkdir(parents=True)
        (self.dir / "queue.json").write_text(DEEP)
        self.assertTrue(self.ask(self.a, "alpha")["held"])
        self.assertEqual(self.queue()["waiting"], {})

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


class OrphanTest(Machine):
    """A slot stays taken while its run is alive, whoever holds the lock."""

    def hold(self, name):
        fd = os.open(str(self.dir / name), os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.addCleanup(os.close, fd)
        return fd

    def write_queue(self, running):
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "queue.json").write_text(json.dumps({"waiting": {}, "running": running}))

    def note(self, **extra):
        entry = {"name": "alpha", "path": str(self.a), "since": "2026-12-14T14:00:00Z"}
        entry.update(extra)
        return entry

    def test_an_orphaned_run_keeps_the_slot(self):
        self.write_queue({"1": self.note(pid=4242, sessionId="sid-1")})
        calls = []

        def alive(pid, session_id):
            calls.append((pid, session_id))
            return True

        with machine.turn(self.b, "beta", NOW, 10, alive=alive) as turn:
            self.assertEqual(turn, {
                "held": False,
                "detail": "another factory is running on this machine (alpha)"})
        self.assertEqual(calls, [(4242, "sid-1")])
        self.assertIn(str(self.b), self.queue()["waiting"])
        self.assertIn("1", self.queue()["running"])

    def test_a_dead_orphan_frees_the_slot_and_its_note_goes(self):
        self.write_queue({"1": self.note(pid=4242, sessionId="sid-1")})
        calls = []
        with machine.turn(self.b, "beta", NOW, 10,
                          alive=lambda p, s: calls.append((p, s)) or False) as turn:
            self.assertTrue(turn["held"])
            self.assertEqual(self.queue()["running"]["1"]["name"], "beta")
        self.assertEqual(calls, [(4242, "sid-1")])
        self.assertEqual(self.queue()["running"], {})

    def test_without_an_alive_check_no_note_is_an_orphan(self):
        self.write_queue({"1": self.note(pid=4242, sessionId="sid-1")})
        self.assertTrue(self.ask(self.b, "beta")["held"])

    def test_note_run_records_the_run_on_the_callers_own_entry(self):
        machine.note_run(self.a, 1, "nothing")             # holds nothing: no effect
        self.assertFalse((self.dir / "queue.json").exists() and self.queue()["running"])
        with machine.turn(self.a, "alpha", NOW, 10):
            machine.note_run(self.b, 7, "not-mine")        # not the holder: no effect
            machine.note_run(self.a, 99, "sid-9")
            self.assertEqual(self.queue()["running"], {"1": {
                "name": "alpha", "path": str(self.a), "since": "2026-12-14T15:00:00Z",
                "pid": 99, "sessionId": "sid-9"}})

    def test_a_lowered_limit_holds_while_a_higher_slot_is_still_running(self):
        self.dir.mkdir(parents=True)
        (self.dir / "config.json").write_text('{"maxConcurrentRuns": 1}')
        self.hold("slot-2.lock")
        self.write_queue({"2": self.note()})
        turn = self.ask(self.b, "beta")
        self.assertFalse(turn["held"])
        self.assertIn("alpha", turn["detail"])

    def test_a_stale_note_is_dropped_and_not_named(self):
        self.write_queue({"1": self.note(), "x": self.note(), "2": "junk"})
        self.assertTrue(self.ask(self.b, "beta")["held"])          # no lock, no pid
        self.assertEqual(self.queue()["running"], {})
        self.hold("slot-1.lock")
        refused = self.ask(self.c, "gamma", later(1))
        self.assertFalse(refused["held"])
        self.assertEqual(refused["detail"], "another factory is running on this machine")

    def test_a_held_lock_with_no_note_is_still_respected(self):
        self.dir.mkdir(parents=True)
        self.hold("slot-1.lock")
        self.assertFalse((self.dir / "queue.json").exists())
        self.assertFalse(self.ask(self.b, "beta")["held"])

    def _flock_fails_on_slot_one(self):
        """Patch flock so the slot-1 file (recognised by inode) fails with
        ENOTSUP; every other file gets the real flock."""
        self.dir.mkdir(parents=True, exist_ok=True)
        slot = self.dir / "slot-1.lock"
        slot.touch()
        inode = os.stat(slot).st_ino
        real = fcntl.flock

        def flock(fd, op):
            if os.fstat(fd).st_ino == inode:
                raise OSError(errno.ENOTSUP, "not supported")
            return real(fd, op)

        return mock.patch.object(machine.fcntl, "flock", flock)

    def _assert_enotsup(self):
        with self.assertRaises(OSError) as caught:
            with machine.turn(self.a, "alpha", NOW, 10):
                pass
        self.assertNotIsInstance(caught.exception, (BlockingIOError, machine.QueueBusy))
        self.assertEqual(caught.exception.errno, errno.ENOTSUP)

    def test_a_flock_failure_that_is_not_would_block_propagates(self):
        # Case A: no note, so _try_slot meets the failure.
        with self._flock_fails_on_slot_one():
            self._assert_enotsup()

    def test_a_flock_failure_while_checking_a_note_propagates(self):
        # Case B: a note for slot 1, so _lock_held meets the failure.
        self.dir.mkdir(parents=True)
        (self.dir / "queue.json").write_text(json.dumps(
            {"waiting": {}, "running": {"1": {"name": "x", "path": "/x", "since": "2026-12-14T14:00:00Z"}}}))
        with self._flock_fails_on_slot_one():
            self._assert_enotsup()

    def test_a_malformed_running_key_is_dropped_not_fatal(self):
        self.dir.mkdir(parents=True)
        entry = {"name": "x", "path": "/x", "since": "2026-12-14T14:00:00Z"}
        (self.dir / "queue.json").write_text(json.dumps(
            {"waiting": {}, "running": {"\u00b2": entry, "x": entry, "": entry}}))
        with machine.turn(self.a, "alpha", NOW, 10) as turn:
            self.assertTrue(turn["held"])
            running = json.loads((self.dir / "queue.json").read_text())["running"]
            self.assertEqual(set(running), {"1"})
        self.assertEqual(json.loads((self.dir / "queue.json").read_text())["running"], {})

    def test_a_busy_queue_lock_never_blocks_for_long(self):
        self.dir.mkdir(parents=True)
        self.hold("queue.lock")
        with mock.patch.object(machine, "QUEUE_LOCK_TRIES", 3), \
                mock.patch.object(machine, "QUEUE_LOCK_PAUSE", 0.01):
            started = time.monotonic()
            self.assertEqual(self.ask(self.a, "alpha"),
                             {"held": False, "detail": "the machine's queue is busy"})
            machine.withdraw(self.a)
            machine.note_run(self.a, 1, "x")
            self.assertLess(time.monotonic() - started, 2)
        self.assertFalse((self.dir / "queue.json").exists())


if __name__ == "__main__":
    unittest.main()
