"""Team possession per frame, calculated by the Java Core itself (TA-128).

The rule (control radius, minimum confirmation time, missing-ball tolerance) lives
only in ``java_core``. This module builds the core and runs
``java/PossessionTimeline.java`` against it.
"""

from __future__ import annotations

import contextlib
import csv
import os
import shutil
import signal
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
HELPER = Path(__file__).resolve().parents[1] / "java" / "PossessionTimeline.java"

# Seconds. Maven may have to download its plugins on a machine with no cache.
MAVEN_TIMEOUT = 300
JAVA_TIMEOUT = 180


@dataclass(frozen=True, slots=True)
class Possession:
    """Accumulated seconds up to one frame, and the team holding the ball on it."""

    team_1_seconds: float
    team_2_seconds: float
    holder_team: int | None


def _kill_tree(process: subprocess.Popen) -> None:
    """Kill the process and its descendants: ``mvn.cmd`` runs Java as a child."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    process.kill()


def _run(command: list[str], label: str, timeout: float) -> None:
    # The output goes to a file, not a pipe: a descendant that outlives the
    # command keeps a pipe open and blocks the reader.
    with tempfile.TemporaryFile("w+", errors="replace") as output:
        process = subprocess.Popen(
            command,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=os.name != "nt",
        )
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            code = None
            _kill_tree(process)
            process.wait(timeout=10)
        except BaseException:
            # The new session does not receive Ctrl+C from the terminal.
            _kill_tree(process)
            raise
        output.seek(0)
        tail = "\n".join(output.read().strip().splitlines()[-20:])
    if code is None:
        raise RuntimeError(
            f"{label} did not finish in {timeout} s and was killed.\n"
            f"Command: {subprocess.list2cmdline(command)}\n"
            f"End of output:\n{tail or '(no output)'}"
        )
    if code != 0:
        raise RuntimeError(f"{label} failed (exit {code}):\n{tail}")


def _tool(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise RuntimeError(f"'{name}' not found in PATH; it is needed to run the Java Core")
    return path


def build_core_classpath(core_dir: Path = REPO_ROOT / "java_core") -> str:
    """Compile the Java Core with Maven and return its runtime classpath."""
    with tempfile.TemporaryDirectory(prefix="ta128-cp-") as tmp:
        listing = Path(tmp) / "classpath.txt"
        _run(
            [
                _tool("mvn"),
                "-B",
                "-f",
                str(core_dir / "pom.xml"),
                "compile",
                "dependency:build-classpath",
                f"-Dmdep.outputFile={listing}",
            ],
            "Maven build of java_core",
            MAVEN_TIMEOUT,
        )
        dependencies = listing.read_text(encoding="utf-8").strip()
    return os.pathsep.join([str(core_dir / "target" / "classes"), dependencies])


def possession_timeline(
    tracking_path: str | Path, classpath: str | None = None
) -> dict[int, Possession]:
    """Return ``{frame_id: Possession}`` for a contract-v1 tracking JSON."""
    classpath = classpath or build_core_classpath()
    with tempfile.TemporaryDirectory(prefix="ta128-possession-") as tmp:
        output = Path(tmp) / "timeline.csv"
        _run(
            [
                _tool("java"),
                "-cp",
                classpath,
                str(HELPER),
                str(Path(tracking_path).resolve()),
                str(output),
            ],
            "Java possession calculation",
            JAVA_TIMEOUT,
        )
        with output.open(encoding="utf-8", newline="") as handle:
            return {
                int(row["frame_id"]): Possession(
                    float(row["team_1_seconds"]),
                    float(row["team_2_seconds"]),
                    int(row["holder_team"]) if row["holder_team"] else None,
                )
                for row in csv.DictReader(handle)
            }
