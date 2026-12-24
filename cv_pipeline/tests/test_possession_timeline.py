"""Timeout of the external commands run by possession_timeline (TA-224).

Real Python processes stand in for Maven and Java.
"""

from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import possession_timeline as pt

# Appends to the file named in argv[1] for as long as it lives.
HEARTBEAT = """
import sys, time
while True:
    with open(sys.argv[1], "a") as beats:
        beats.write(".")
    time.sleep(0.1)
"""

# Like mvn.cmd: a wrapper that waits for a child that inherits its output.
WRAPPER = """
import subprocess, sys
print("last line before hanging", flush=True)
subprocess.run([sys.executable, "-c", sys.argv[1], sys.argv[2]])
"""


class RunTest(unittest.TestCase):
    def test_timeout_names_the_command_and_kills_its_children(self):
        with tempfile.TemporaryDirectory() as tmp:
            beats = Path(tmp) / "beats.txt"
            command = [sys.executable, "-c", WRAPPER, HEARTBEAT, str(beats)]
            started = time.monotonic()
            with self.assertRaises(RuntimeError) as raised:
                pt._run(command, "Fake Maven", timeout=3)
            self.assertLess(time.monotonic() - started, 30)

            message = str(raised.exception)
            self.assertIn("Fake Maven did not finish in 3 s", message)
            self.assertIn(str(beats), message)
            self.assertIn("last line before hanging", message)

            size = beats.stat().st_size
            self.assertGreater(size, 0, "the child never started")
            time.sleep(1)
            self.assertEqual(beats.stat().st_size, size, "the child is still running")

    def test_interruption_kills_the_process_tree(self):
        with (
            mock.patch.object(pt.subprocess.Popen, "wait", side_effect=[KeyboardInterrupt, 0]),
            mock.patch.object(pt, "_kill_tree") as kill,
            self.assertRaises(KeyboardInterrupt),
        ):
            pt._run([sys.executable, "-c", "pass"], "Fake Java", timeout=30)
        kill.assert_called_once()
        kill.call_args.args[0].communicate()

    def test_failure_reports_the_exit_code_and_both_streams(self):
        script = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"
        with self.assertRaises(RuntimeError) as raised:
            pt._run([sys.executable, "-c", script], "Fake Java", timeout=30)
        message = str(raised.exception)
        self.assertIn("Fake Java failed (exit 3)", message)
        self.assertIn("out", message)
        self.assertIn("err", message)

    def test_success_returns(self):
        pt._run([sys.executable, "-c", "print('ok')"], "Fake Java", timeout=30)


if __name__ == "__main__":
    unittest.main()
