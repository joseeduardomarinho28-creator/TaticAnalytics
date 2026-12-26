"""Team possession per frame, calculated by the Java Core itself (TA-128).

The rule (control radius, minimum confirmation time, missing-ball tolerance) lives
only in ``java_core``. This module builds the core and runs
``java/PossessionTimeline.java`` against it.
"""

from __future__ import annotations

import csv
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from process_tree import ProcessTree

REPO_ROOT = Path(__file__).resolve().parents[2]
HELPER = Path(__file__).resolve().parents[1] / "java" / "PossessionTimeline.java"

# Optional limits in seconds. Unset means no limit: a first download or a large
# tracking file has no known ceiling. CI sets both.
MAVEN_TIMEOUT_VARIABLE = "TATIC_MAVEN_TIMEOUT"
JAVA_TIMEOUT_VARIABLE = "TATIC_JAVA_TIMEOUT"
# Windows waits in 32-bit milliseconds (about 49 days).
MAX_TIMEOUT = 4_294_967


@dataclass(frozen=True, slots=True)
class Possession:
    """Accumulated seconds up to one frame, and the team holding the ball on it."""

    team_1_seconds: float
    team_2_seconds: float
    holder_team: int | None


def _limit(variable: str) -> float | None:
    value = os.environ.get(variable)
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        seconds = 0.0
    if not 0 < seconds <= MAX_TIMEOUT:
        raise RuntimeError(
            f"{variable} must be a number of seconds above 0 and up to {MAX_TIMEOUT}, not {value!r}"
        )
    return seconds


def _run(command: list[str], label: str, limit_variable: str) -> None:
    timeout = _limit(limit_variable)
    failure = None
    # The output goes to a file, not a pipe: a descendant that outlives the
    # command keeps a pipe open and blocks the reader.
    with tempfile.TemporaryFile("w+", errors="replace") as output:
        with ProcessTree(command, output) as tree:
            try:
                code = tree.process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                code = None
                failure = tree.kill()
            except BaseException:
                # On POSIX the new session does not receive Ctrl+C from the terminal.
                if problem := tree.kill():
                    print(f"{label}: cleanup failed: {problem}", file=sys.stderr)
                raise
        output.seek(0)
        tail = "\n".join(output.read().strip().splitlines()[-20:])
    if code is None:
        outcome = (
            f"Cleanup FAILED, processes may still be running: {failure}."
            if failure
            else tree.KILLED
        )
        raise RuntimeError(
            f"{label} did not finish in {timeout:g} s ({limit_variable}). {outcome}\n"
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
            MAVEN_TIMEOUT_VARIABLE,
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
            JAVA_TIMEOUT_VARIABLE,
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
