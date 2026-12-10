"""Observation-only identity segmentation and resumable absence diagnostics (TA-60)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any


@dataclass
class TrackLifecycle:
    """Keep short gaps, retire long ones, never resurrect an expired identity.

    Call once per source frame, including frames without detections. ``people``
    contains current valid detector observations, never predicted positions.
    """

    max_lost_frames: int
    next_id: int = 1
    identity_floor: int = field(init=False)
    active: dict[int, tuple[int, int]] = field(default_factory=dict)
    known_raw_ids: set[int] = field(default_factory=set)
    allocated: set[int] = field(default_factory=set)
    last_frame: int = 0
    event: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.identity_floor = self.next_id

    def update(self, frame_index: int, people: list[tuple[int, str]]) -> dict[int, int]:
        if frame_index <= self.last_frame:
            raise ValueError("Lifecycle frames must be strictly increasing")
        present = {raw for raw, _ in people}
        expired = []
        for raw, (identity, last) in list(self.active.items()):
            missing = frame_index - last - int(raw in present)
            if missing > self.max_lost_frames:
                expired.append(identity)
                del self.active[raw]
        observed, reopened = [], []
        mapping = {}
        for raw, class_name in people:
            if raw in self.active:
                identity = self.active[raw][0]
            else:
                identity = (
                    raw
                    if raw not in self.allocated and raw >= self.identity_floor
                    else max(self.next_id, max(present) + 1)
                )
                self.allocated.add(identity)
                self.next_id = max(self.next_id, identity + 1)
                if raw in self.known_raw_ids:
                    reopened.append(identity)
                self.known_raw_ids.add(raw)
            self.active[raw] = identity, frame_index
            mapping[raw] = identity
            observed.append([identity, class_name])
        self.last_frame = frame_index
        self.event = {"observed": observed, "expired": expired, "reopened": reopened}
        return mapping


def summarize_lifecycle(
    records: list[dict[str, Any]],
    *,
    fps: float,
    limit: int,
    configured_seconds: float | None,
    configured_frames: int | None,
    exported: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Replay compact persisted per-frame events, including all resumed batches."""
    tracks: dict[int, dict[str, Any]] = {}
    expired, reopened = 0, 0
    restart_frames = []
    restart_identities = 0
    for record in records:
        frame = record["frame_index"]
        event = record["lifecycle"]
        expired += len(event["expired"])
        reopened += len(event["reopened"])
        if event.get("restart"):
            restart_frames.append(frame)
            restart_identities += event.get("restart_open_tracks", 0)
        for identity, class_name in event["observed"]:
            item = tracks.setdefault(
                identity,
                {
                    "identity": identity,
                    "first_frame": frame,
                    "last_frame": frame,
                    "frames_seen": 0,
                    "classes": Counter(),
                },
            )
            item["last_frame"] = frame
            item["frames_seen"] += 1
            item["classes"][class_name] += 1
        for identity in event["expired"]:
            if identity in tracks:
                tracks[identity]["expired_at_frame"] = frame
    by_category: Counter[str] = Counter()
    details = []
    for identity in sorted(tracks):
        item = tracks[identity].copy()
        class_name = item.pop("classes").most_common(1)[0][0]
        category = "referee" if class_name == "referee" else "player"
        by_category[category] += 1
        item.update(
            category=category,
            class_name=class_name,
            observed_seconds=item["frames_seen"] / fps,
            span_seconds=(item["last_frame"] - item["first_frame"] + 1) / fps,
        )
        details.append(item)
    warnings = []
    if by_category["player"] > 22 or by_category["referee"] > 1:
        warnings.append(
            "Accumulated identities exceed the 22-player + 1-referee reference; "
            "review fragmentation, exits/reentries and resume boundaries. "
            "This does not prove too many people were on the pitch simultaneously."
        )
    return {
        "configured_seconds": configured_seconds,
        "configured_frames": configured_frames,
        "effective_max_lost_frames": limit,
        "effective_max_lost_seconds": limit / fps,
        "observed_unique_ids": {"player": by_category["player"], "referee": by_category["referee"]},
        "exported_unique_ids": exported,
        "expired_by_absence": expired,
        "reopened_raw_ids": reopened,
        "restart_frames": restart_frames,
        "restart_open_tracks": restart_identities,
        "tracks": details,
        "warnings": warnings,
    }


def format_lifecycle(report: dict[str, Any]) -> str:
    lines = [
        f"Absence limit: {report['effective_max_lost_frames']} frames "
        f"({report['effective_max_lost_seconds']:.3f}s)",
        f"Observed identities: {report['observed_unique_ids']} | "
        f"exported: {report['exported_unique_ids']}",
        f"Expired by absence: {report['expired_by_absence']} | "
        f"reopened raw IDs: {report['reopened_raw_ids']} | "
        f"resume breaks: {len(report['restart_frames'])} "
        f"({report['restart_open_tracks']} previously open tracks)",
    ]
    lines.extend(f"WARNING: {warning}" for warning in report["warnings"])
    return "\n".join(lines)
