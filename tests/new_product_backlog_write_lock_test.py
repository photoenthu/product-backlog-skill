"""core.write_lock excludes a second process for the length of a write."""
import subprocess
import sys
import tempfile
import time
import unittest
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


if __name__ == "__main__":
    unittest.main()
