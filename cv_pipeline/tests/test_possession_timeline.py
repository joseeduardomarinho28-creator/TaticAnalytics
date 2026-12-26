"""Time limits of the external commands run by possession_timeline (TA-224).

A fake ``mvn`` wraps real Python processes, as ``mvn.cmd`` wraps Java.
"""

from __future__ import annotations

import os
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import possession_timeline as pt
import process_tree

MAVEN = "TATIC_MAVEN_TIMEOUT"

# The child of the fake mvn: appends to a file while it lives. It ends by itself
# so that a test against code that does not kill it fails instead of hanging.
HEARTBEAT = """
import sys, time
for _ in range(200):
    with open(sys.argv[1], "a") as beats:
        beats.write(".")
    time.sleep(0.1)
"""


class FakeMavenTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.beats = self.root / "beats.txt"

    def fake_mvn(self, body: str) -> None:
        """Make build_core_classpath run a wrapper around the Python code ``body``."""
        script = self.root / "mvn.py"
        script.write_text(body, encoding="utf-8")
        if os.name == "nt":
            wrapper = self.root / "mvn.cmd"
            wrapper.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
        else:
            wrapper = self.root / "mvn"
            wrapper.write_text(f'#!/bin/sh\n"{sys.executable}" "{script}" "$@"\n')
            wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
        patcher = mock.patch.object(pt, "_tool", return_value=str(wrapper))
        patcher.start()
        self.addCleanup(patcher.stop)

    def hanging_mvn(self) -> None:
        self.fake_mvn(
            "import subprocess, sys\n"
            "print('last line before hanging', flush=True)\n"
            f"subprocess.run([sys.executable, '-c', {HEARTBEAT!r}, {str(self.beats)!r}])\n"
        )

    def set_limit(self, value: str | None) -> None:
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop(MAVEN, None)
        if value is not None:
            os.environ[MAVEN] = value

    def broken_kill(self, error: OSError | None = None):
        """Make the kill do nothing, or raise, and reap the process after the test."""
        trees = []

        def terminate(tree):
            trees.append(tree)
            if error:
                raise error

        def reap():
            for tree in trees:
                if os.name != "nt":  # on Windows, closing the job already killed it
                    os.killpg(tree.process.pid, signal.SIGKILL)
                tree.process.wait(timeout=10)

        self.addCleanup(reap)
        return mock.patch.object(process_tree.ProcessTree, "_terminate", terminate)

    def assert_child_stopped(self) -> None:
        size = self.beats.stat().st_size
        self.assertGreater(size, 0, "the child never started")
        time.sleep(1)
        self.assertEqual(self.beats.stat().st_size, size, "the child is still running")

    def test_timeout_names_the_command_and_kills_its_children(self):
        self.hanging_mvn()
        self.set_limit("3")
        started = time.monotonic()
        with self.assertRaises(RuntimeError) as raised:
            pt.build_core_classpath()
        self.assertLess(time.monotonic() - started, 15)

        message = str(raised.exception)
        self.assertIn("Maven build of java_core did not finish in 3 s", message)
        self.assertIn(process_tree.ProcessTree.KILLED, message)
        self.assertIn("dependency:build-classpath", message)
        self.assertIn("last line before hanging", message)
        self.assert_child_stopped()

    def test_cleanup_failure_keeps_the_label_and_is_reported(self):
        self.hanging_mvn()
        self.set_limit("2")
        started = time.monotonic()
        with (
            self.broken_kill(OSError("access denied")),
            self.assertRaises(RuntimeError) as raised,
        ):
            pt.build_core_classpath()
        self.assertLess(time.monotonic() - started, 15)

        message = str(raised.exception)
        self.assertIn("Maven build of java_core did not finish in 2 s", message)
        self.assertIn("Cleanup FAILED", message)
        self.assertIn("access denied", message)
        self.assertNotIn("was killed", message)

    def test_a_tree_that_survives_the_kill_is_reported_within_the_bound(self):
        self.hanging_mvn()
        self.set_limit("2")
        started = time.monotonic()
        with (
            self.broken_kill(),
            mock.patch.object(process_tree, "CLEANUP_TIMEOUT", 1),
            self.assertRaises(RuntimeError) as raised,
        ):
            pt.build_core_classpath()
        self.assertLess(time.monotonic() - started, 15)
        self.assertIn("Cleanup FAILED", str(raised.exception))
        self.assertIn("still running after 1 s", str(raised.exception))

    def test_interruption_kills_the_children(self):
        self.hanging_mvn()
        self.set_limit(None)
        real_wait = subprocess.Popen.wait
        interrupted = []

        def interrupt_once(process, timeout=None):
            if interrupted:
                return real_wait(process, timeout)
            deadline = time.monotonic() + 15
            while not self.beats.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            interrupted.append(True)
            raise KeyboardInterrupt

        with (
            mock.patch.object(subprocess.Popen, "wait", interrupt_once),
            self.assertRaises(KeyboardInterrupt),
        ):
            pt.build_core_classpath()
        self.assert_child_stopped()

    def test_without_a_limit_a_slow_run_is_left_to_finish(self):
        self.fake_mvn(
            "import sys, time\n"
            "time.sleep(2)\n"
            "target = [a for a in sys.argv if a.startswith('-Dmdep.outputFile=')]\n"
            "open(target[0].split('=', 1)[1], 'w').write('dep.jar')\n"
        )
        self.set_limit(None)
        self.assertTrue(pt.build_core_classpath().endswith("dep.jar"))

    def test_the_largest_accepted_limit_can_be_waited_for(self):
        self.fake_mvn("import sys\nsys.exit(3)\n")
        self.set_limit(str(pt.MAX_TIMEOUT))
        with self.assertRaisesRegex(RuntimeError, r"failed \(exit 3\)"):
            pt.build_core_classpath()

    def test_failure_reports_the_exit_code_and_both_streams(self):
        self.fake_mvn("import sys\nprint('out')\nprint('err', file=sys.stderr)\nsys.exit(3)\n")
        self.set_limit("30")
        with self.assertRaises(RuntimeError) as raised:
            pt.build_core_classpath()
        message = str(raised.exception)
        self.assertIn("Maven build of java_core failed (exit 3)", message)
        self.assertIn("out", message)
        self.assertIn("err", message)

    def test_a_limit_that_is_not_a_positive_number_is_refused(self):
        for value in ("soon", "0", "-5", "nan", "inf", "1e300", "4294968"):
            with self.subTest(value=value):
                self.set_limit(value)
                with self.assertRaisesRegex(RuntimeError, MAVEN):
                    pt._limit(MAVEN)


if __name__ == "__main__":
    unittest.main()
