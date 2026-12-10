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
import tempfile
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
HELPER = Path(__file__).resolve().parents[1] / "java" / "PossessionTimeline.java"


@dataclass(frozen=True, slots=True)
class Possession:
    """Accumulated seconds up to one frame, and the team holding the ball on it."""

    team_1_seconds: float
    team_2_seconds: float
    holder_team: int | None


def _run(command: list[str], label: str) -> None:
    result = subprocess.run(command, capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        tail = "\n".join((result.stdout + result.stderr).strip().splitlines()[-20:])
        raise RuntimeError(f"{label} failed (exit {result.returncode}):\n{tail}")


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
                "-q",
                "-B",
                "-f",
                str(core_dir / "pom.xml"),
                "compile",
                "dependency:build-classpath",
                f"-Dmdep.outputFile={listing}",
            ],
            "Maven build of java_core",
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
