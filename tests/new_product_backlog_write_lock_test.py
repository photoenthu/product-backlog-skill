"""core.write_lock excludes a second process for the length of a write."""
import errno
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402

HOLDER = (
    "import sys, time\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "import core\n"
    "from pathlib import Path\n"
    "with core.write_lock(sys.argv[2]):\n"
    "    Path(sys.argv[3]).write_text('held')\n"
    "    time.sleep(0.6)\n"
)


class WriteLockTest(unittest.TestCase):
    def test_a_second_process_waits_for_the_first(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "product-backlog.json"
            core.init(path)
            marker = Path(d) / "held"
            holder = subprocess.Popen(
                [sys.executable, "-c", HOLDER, str(SCRIPTS), str(path), str(marker)])
            try:
                deadline = time.time() + 5
                while not marker.exists() and time.time() < deadline:
                    time.sleep(0.01)
                self.assertTrue(marker.exists(), "the holder never took the lock")
                started = time.time()
                with core.write_lock(path):
                    waited = time.time() - started
                self.assertGreater(waited, 0.3)
            finally:
                holder.wait()

    def test_it_creates_no_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "product-backlog.json"
            core.init(path)
            with core.write_lock(path):
                pass
            self.assertEqual([p.name for p in Path(d).iterdir()], ["product-backlog.json"])

    def test_it_can_be_taken_again_after_release(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "product-backlog.json"
            core.init(path)
            for _ in range(2):
                with core.write_lock(path):
                    pass


@unittest.skipIf(core.fcntl is None, "flock is a Mac's; compat.folder_lock has tests of its own")
class FallbackTest(unittest.TestCase):
    def test_a_filesystem_that_cannot_lock_still_runs_the_block_once(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "product-backlog.json"
            core.init(path)
            ran = []
            with mock.patch.object(core.fcntl, "flock",
                                   side_effect=OSError(errno.ENOTSUP, "no locks")):
                with core.write_lock(path):
                    ran.append(1)
            self.assertEqual(ran, [1])

    def test_a_directory_that_does_not_exist_is_not_created(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "nope" / "docs" / "backlog" / "product-backlog.json"
            ran = []
            with core.write_lock(path):
                ran.append(1)
            self.assertEqual(ran, [1])
            self.assertEqual(list(Path(d).iterdir()), [])

    def test_an_exception_in_the_block_propagates_and_the_block_runs_once(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "product-backlog.json"
            core.init(path)
            for patched in (False, True):
                ran = []
                ctx = (mock.patch.object(core.fcntl, "flock",
                                         side_effect=OSError(errno.ENOTSUP, "x"))
                       if patched else mock.patch.object(core, "ID_RE", core.ID_RE))
                with ctx:
                    with self.assertRaises(OSError) as raised:
                        with core.write_lock(path):
                            ran.append(1)
                            raise OSError(errno.EIO, "from the caller")
                self.assertEqual(ran, [1])
                self.assertEqual(raised.exception.errno, errno.EIO)

    def test_add_on_a_fresh_project_still_works_and_takes_the_lock(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "docs" / "backlog" / "product-backlog.json"
            r = subprocess.run([sys.executable, str(SCRIPTS / "backlog.py"), "add", str(path),
                                "--name", "X"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(len(core.load(path)["items"]), 1)
            seen = []
            real = core.fcntl.flock
            with mock.patch.object(core.fcntl, "flock",
                                   side_effect=lambda fd, op: (seen.append(op), real(fd, op))[1]):
                with core.write_lock(path):
                    pass
            self.assertIn(core.fcntl.LOCK_EX, seen)


CLI = SCRIPTS / "backlog.py"


class CliTakesTheLockTest(unittest.TestCase):
    def test_edit_waits_for_the_write_lock(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "product-backlog.json"
            core.init(path)
            data = core.load(path)
            item_id = core.add_item(data, name="A")["id"]
            core.save(path, data)
            proc = None
            try:
                with core.write_lock(path):
                    proc = subprocess.Popen(
                        [sys.executable, str(CLI), "edit", str(path), item_id,
                         "--priority", "high"],
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                    time.sleep(0.5)
                    self.assertIsNone(proc.poll(), "backlog.py edit did not wait for the lock")
                try:
                    out, err = proc.communicate(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
                    self.fail("backlog.py edit never finished after the lock was released")
                self.assertEqual(proc.returncode, 0, err)
                self.assertEqual(core.load(path)["items"][0]["priority"], "high")
            finally:
                if proc is not None and proc.poll() is None:
                    proc.kill()
                    proc.communicate()


if __name__ == "__main__":
    unittest.main()
