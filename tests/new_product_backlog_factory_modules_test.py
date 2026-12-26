"""Each factory module loads alone, in a fresh interpreter.

The factory's modules import one another (factory_stages loads the stage
modules in order, and they import it back). A module that reads another's
attribute at load, while that one is still half-loaded, works when the
import starts elsewhere and fails when it starts at itself. Each module is
imported by itself here so no order hides that.
"""
import ast
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"

# The children run with the same guards as every factory test (no real run,
# no real machine folder); nothing here imports a factory module itself.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

NAMED = ("factory", "factory_asks", "factory_build", "factory_verify", "factory_review",
         "factory_merge", "factory_stages", "factory_wireframe", "factory_workspace",
         "factory_exec", "factory_git")
LOAD = "import importlib, sys; sys.path.insert(0, sys.argv[1]); importlib.import_module(sys.argv[2])"


def factory_modules() -> list:
    return sorted(path.stem for path in SCRIPTS.glob("factory*.py"))


class AloneTest(unittest.TestCase):
    def test_the_folder_holds_the_modules_named(self):
        self.assertTrue(set(NAMED) <= set(factory_modules()), factory_modules())

    def test_each_factory_module_loads_alone(self):
        with tempfile.TemporaryDirectory() as machine:
            env = {**os.environ, "BACKLOG_FACTORY_NO_REAL_RUNS": "1",
                   "BACKLOG_FACTORY_MACHINE_DIR": machine}
            for name in factory_modules():
                with self.subTest(module=name):
                    done = subprocess.run([sys.executable, "-c", LOAD, str(SCRIPTS), name],
                                          cwd=machine, env=env, capture_output=True, text=True,
                                          timeout=60)
                    lines = done.stderr.strip().splitlines()
                    self.assertEqual(done.returncode, 0, lines[-1] if lines else "")

    def test_the_drawing_stage_loads_no_module_that_would_close_a_cycle(self):
        tree = ast.parse((SCRIPTS / "factory_wireframe.py").read_text(encoding="utf-8"))
        loaded = {alias.name for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))
                  for alias in node.names}
        self.assertFalse(loaded & {"factory", "factory_intake"}, loaded)


if __name__ == "__main__":
    unittest.main()
