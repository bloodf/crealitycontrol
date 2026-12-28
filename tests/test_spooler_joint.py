import os
import subprocess
import sys
import unittest
from pathlib import Path

DRIVER = Path(__file__).with_name("joint_spooler.py")


class SpoolerJointTests(unittest.TestCase):
    def test_with_the_real_spooler_plugin(self):
        # Never skipped: CI checks Spooler v0.48.4 out to its own folder and names it here.
        source = os.environ.get("SPOOLER_SRC", "").strip()
        self.assertTrue(
            source and (Path(source) / "plugin" / "spooler" / "__init__.py").is_file(),
            "Set SPOOLER_SRC to a Spooler v0.48.4 checkout or git archive.",
        )
        run = subprocess.run(
            [sys.executable, str(DRIVER), "-v"],
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
            env={**os.environ, "SPOOLER_SRC": source},
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("OK", run.stderr)


if __name__ == "__main__":
    unittest.main()
