"""Validate a tracking JSON against the CV-to-Java v1 or v2 contract."""

from __future__ import annotations

import argparse
import json
import math
import mmap
import re
import stat
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from os import fstat
from pathlib import Path

FIELD_LENGTH_METRES = 105.0
FIELD_WIDTH_METRES = 68.0
MAX_SPEED_KMH = 40.0  # players and referees
MAX_BALL_SPEED_KMH = 100.0  # default; export.max_ball_speed_kmh overrides it (TA-129)
MAX_PLAYERS_PER_FRAME = 22
REFEREE_ID_BASE = 1000
TIMESTAMP_TOLERANCE_SECONDS = 0.002
MAX_FILE_BYTES = 640 * 1024 * 1024
MAX_DEPTH = 16
MAX_STRING_LENGTH = 4096
MAX_FRAMES = 1_000_000
MAX_ENTITIES = 256
MAX_JAVA_INT = 2_147_483_647
CALIBRATION_SOURCES = (
    "keyframe",
    "propagated_blended",
    "propagated_single",
    "precomputed",
    "unknown",
)
SEGMENT_REASONS = ("shot", "mapping", "occluded", "unknown")
SAFE_BASENAME = re.compile(r"[A-Za-z0-9_-]{1,64}\.json")
DEVICE_NAME = re.compile(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", re.IGNORECASE)
ENTITY_TYPES = frozenset({"player", "ball", "referee"})


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    code: str
    path: str
    message: str

    def format(self) -> str:
        return f"[{self.code}] {self.path}: {self.message}"


@dataclass(slots=True)
class ValidationReport:
    errors: list[ValidationIssue] = field(default_factory=list)
    warnings: list[ValidationIssue] = field(default_factory=list)
    metrics: dict[str, object] = field(default_factory=dict)
    bounded: bool = False
    omitted_issues: int = 0

    @property
    def is_valid(self) -> bool:
        return not self.errors

    def add_error(self, code: str, path: str, message: str) -> None:
        if self.bounded and len(self.errors) >= 50:
            self.omitted_issues += 1
            return
        self.errors.append(ValidationIssue(code, path, message))

    def add_warning(self, code: str, path: str, message: str) -> None:
        if self.bounded and len(self.warnings) >= 50:
            self.omitted_issues += 1
            return
        self.warnings.append(ValidationIssue(code, path, message))

    def format(self) -> str:
        status = "VALID" if self.is_valid else "INVALID"
        error_counts = Counter(issue.code for issue in self.errors)
        warning_counts = Counter(issue.code for issue in self.warnings)
        lines = [
            f"Tracking JSON validation: {status}",
            f"Errors: {len(self.errors)}",
            f"Warnings: {len(self.warnings)}",
        ]
        if error_counts:
            lines.append(
                "Error categories: "
                + ", ".join(f"{code}={count}" for code, count in sorted(error_counts.items()))
            )
        if warning_counts:
            lines.append(
                "Warning categories: "
                + ", ".join(f"{code}={count}" for code, count in sorted(warning_counts.items()))
            )
        details = [
            *(f"ERROR {issue.format()}" for issue in self.errors),
            *(f"WARNING {issue.format()}" for issue in self.warnings),
        ]
        maximum_details = 50
        lines.extend(details[:maximum_details])
        omitted = self.omitted_issues + max(0, len(details) - maximum_details)
        if omitted:
            lines.append(f"... {omitted} additional messages omitted")
        if self.metrics:
            lines.append("Metrics:")
            lines.extend(f"  {key}: {value}" for key, value in self.metrics.items())
        return "\n".join(lines)


def validate_file(
    path: str | Path, *, max_ball_speed_kmh: float = MAX_BALL_SPEED_KMH
) -> ValidationReport:
    source = Path(path)
    v2 = False
    try:
        with source.open("rb") as stream:
            info = fstat(stream.fileno())
            if stat.S_ISREG(info.st_mode) and info.st_size:
                with mmap.mmap(stream.fileno(), info.st_size, access=mmap.ACCESS_READ) as data:
                    v2, error = _inspect_json(data)
                    if error is not None:
                        return error
                    raw = data[:]
            else:
                raw = stream.read()
                v2, error = _inspect_json(raw)
                if error is not None:
                    return error
            decoded = raw.decode("utf-8")
            del raw
            if not v2:
                # Preserve the legacy text mode's syntax-error line and column numbers.
                decoded = decoded.replace("\r\n", "\n").replace("\r", "\n")
            payload = json.loads(decoded, object_pairs_hook=_unique_object if v2 else None)
    except _DuplicateKey:
        return _file_error("json.duplicate_key", "duplicate JSON object key")
    except UnicodeDecodeError:
        if not v2:
            raise
        return _file_error("json.syntax", "tracking file must be UTF-8")
    except RecursionError:
        if not v2:
            raise
        return _file_error("json.limit", "JSON nesting is too deep")
    except OSError as error:
        report = ValidationReport()
        report.add_error("file.read", str(source), str(error))
        return report
    except json.JSONDecodeError as error:
        report = ValidationReport()
        report.add_error(
            "json.syntax",
            str(source),
            f"Invalid JSON at line {error.lineno}, column {error.colno}: {error.msg}",
        )
        return report
    return validate_payload(payload, max_ball_speed_kmh=max_ball_speed_kmh)


# Scan without allocating tokens or containers proportional to the file size.
# json.loads still owns JSON syntax and decoding.
_JSON_TOKEN = re.compile(rb'\\[\s\S]|["{}\[\],:]|[^"{}\[\],:\\\s]+')
_VERSION_KEY = "schema_version"


class _DuplicateKey(ValueError):
    pass


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKey
        result[key] = value
    return result


def _file_error(code: str, message: str) -> ValidationReport:
    report = ValidationReport()
    report.add_error(code, "$", message)
    return report


def _inspect_json(data: mmap.mmap | bytes) -> tuple[bool, ValidationReport | None]:
    # An escaped spelling of the version key necessarily contains a backslash.
    if data.find(b"schema_version") < 0 and data.find(b"\\") < 0:
        return False, None
    return _preflight(data)


def _preflight(data: mmap.mmap | bytes) -> tuple[bool, ValidationReport | None]:
    depth = 0
    containers: list[tuple[int, int]] = []
    string_start: int | None = None
    root_key = None
    pending_key = None
    array_key = None
    array_start = 0
    array_counts: dict[str, int] = {}
    version_found = False
    invalid_version = False
    limit_error = None
    oversized_object = False
    for token in _JSON_TOKEN.finditer(data):
        start, end = token.span()
        first = data[start]
        if string_start is not None:
            if first != ord('"'):
                continue
            length = end - string_start
            if length > MAX_STRING_LENGTH + 2:
                if length > 12 * MAX_STRING_LENGTH + 2:
                    limit_error = "JSON string exceeds the character limit"
                else:
                    try:
                        value = json.loads(data[string_start:end].decode("utf-8"))
                    except (ValueError, UnicodeError):
                        pass  # The JSON decoder reports syntax and encoding errors.
                    else:
                        if len(value) > MAX_STRING_LENGTH:
                            limit_error = "JSON string exceeds the character limit"
            if depth == 1 and containers[0][0] == ord("{") and length <= 6 * len(_VERSION_KEY) + 2:
                try:
                    root_key = json.loads(data[string_start:end].decode("utf-8"))
                except ValueError:
                    root_key = None
            string_start = None
            continue

        if pending_key == _VERSION_KEY:
            version_found = True
            invalid_version |= end - start != 1 or first != ord("2")
        if pending_key in ("frames", "segments") and first == ord("["):
            array_key = pending_key
            array_start = end
        pending_key = root_key if first == ord(":") else None
        root_key = None
        if first == ord('"'):
            string_start = start
        elif first in (ord("{"), ord("[")):
            depth += 1
            if depth <= MAX_DEPTH:
                containers.append((first, 0))
            else:
                limit_error = "JSON nesting exceeds the depth limit"
        elif first in (ord("}"), ord("]")) and depth:
            if depth == 2 and array_key is not None:
                _, commas = containers[-1]
                nonempty = commas > 0 or _JSON_TOKEN.search(data, array_start, start) is not None
                array_counts[array_key] = commas + int(nonempty)
                array_key = None
            if depth <= MAX_DEPTH:
                containers.pop()
            depth -= 1
        elif first == ord(",") and 0 < depth <= MAX_DEPTH:
            kind, commas = containers[-1]
            commas += 1
            containers[-1] = kind, commas
            cap = MAX_FRAMES if depth == 2 else MAX_ENTITIES
            if kind == ord("{"):
                oversized_object |= commas >= 7  # Largest permitted object is an entity.
            elif commas >= cap:
                limit_error = "JSON container exceeds the item limit"
        elif end - start > 4096:
            limit_error = "JSON scalar exceeds the token limit"

        if version_found and invalid_version:
            return True, _file_error("schema.version", "schema_version must be the JSON integer 2")
        if version_found and len(data) > MAX_FILE_BYTES:
            return True, _file_error("json.limit", "tracking file exceeds the byte limit")
        if version_found and limit_error:
            return True, _file_error("json.limit", limit_error)
        if version_found and oversized_object:
            return True, _file_error("structure.extra_fields", "unexpected fields")

    if version_found and array_counts.get("segments", 0) > array_counts.get("frames", 0):
        return True, _file_error("segments.structure", "segments cannot outnumber frames")
    return version_found, None


def _validate_nullable_number(
    value: object, maximum: int, path: str, report: ValidationReport
) -> None:
    if value is None:
        return
    number = _number(value)
    if number is None or not 0 <= number <= maximum:
        report.add_error(
            "quality.number", path, f"must be null or a finite number in [0, {maximum}]"
        )


def _validate_calibration(
    value: object, entities: object, frame_path: str, report: ValidationReport
) -> None:
    path = f"{frame_path}.calibration"
    if value is None:
        if entities != []:
            report.add_error("frame.uncalibrated", path, "null calibration requires empty entities")
        return
    if not isinstance(value, Mapping):
        report.add_error("frame.calibration", path, "must be an object or null")
        return
    _check_exact_keys(value, {"source", "disagreement_metres"}, path, report)
    source = value.get("source")
    if source not in CALIBRATION_SOURCES:
        report.add_error("calibration.source", f"{path}.source", "unknown calibration source")
    disagreement = value.get("disagreement_metres")
    disagreement_path = f"{path}.disagreement_metres"
    _validate_nullable_number(disagreement, 1000, disagreement_path, report)
    if disagreement is not None and source != "propagated_blended":
        report.add_error(
            "calibration.disagreement",
            disagreement_path,
            "only propagated_blended can carry a numeric disagreement",
        )


def _validate_segments(segments: object, frames: list[object], report: ValidationReport) -> None:
    if not isinstance(segments, list) or len(segments) > len(frames):
        report.add_error(
            "segments.structure", "$.segments", "must be a list with at most one item per frame"
        )
        return
    previous_end = 0
    for index, segment in enumerate(segments):
        path = f"$.segments[{index}]"
        if not isinstance(segment, Mapping):
            report.add_error("segment.structure", path, "must be an object")
            continue
        _check_exact_keys(segment, {"start_frame", "end_frame", "usable", "reason"}, path, report)
        start, end = segment.get("start_frame"), segment.get("end_frame")
        usable, reason = segment.get("usable"), segment.get("reason")
        if not isinstance(usable, bool) or (
            reason is not None if usable else reason not in SEGMENT_REASONS
        ):
            report.add_error("segment.reason", path, "invalid usable flag or reason")
        if not (_integer(start) and _integer(end) and previous_end < start <= end <= len(frames)):
            report.add_error(
                "segment.bounds", path, "must be ordered, non-overlapping and in range"
            )
            continue
        previous_end = end
        if usable is True or reason == "mapping":
            for frame_index in range(start - 1, end):
                frame = frames[frame_index]
                if isinstance(frame, Mapping) and (frame.get("calibration") is None) == usable:
                    report.add_error(
                        "segment.calibration", path, "conflicts with frame calibration"
                    )
                    break


def validate_payload(
    payload: object, *, max_ball_speed_kmh: float = MAX_BALL_SPEED_KMH
) -> ValidationReport:
    if not (_number(max_ball_speed_kmh) is not None and max_ball_speed_kmh > 0):
        raise ValueError("max_ball_speed_kmh must be a positive finite number")
    report = ValidationReport()
    if not isinstance(payload, Mapping):
        report.add_error("structure.root", "$", "root must be an object")
        return report

    v2 = "schema_version" in payload
    if v2:
        version = payload["schema_version"]
        if not _integer(version) or version != 2:
            return _file_error("schema.version", "schema_version must be the JSON integer 2")
        report.bounded = True
        _check_exact_keys(
            payload, {"schema_version", "match_info", "frames"}, "$", report, {"segments"}
        )
    else:
        _check_exact_keys(payload, {"match_info", "frames"}, "$", report)
    frame_rate = _validate_match_info(payload.get("match_info"), report, v2=v2)
    frames = payload.get("frames")
    if not isinstance(frames, list):
        report.add_error("structure.frames", "$.frames", "must be a list")
        return report
    if not frames:
        report.add_error("structure.frames_empty", "$.frames", "must not be empty")
        return report

    if v2:
        if len(frames) > MAX_FRAMES:
            return _file_error("json.limit", "too many frames")
        if "segments" in payload:
            _validate_segments(payload["segments"], frames, report)

    unique_by_type = {entity_type: set() for entity_type in ENTITY_TYPES}
    entity_types: dict[int, str] = {}
    previous_positions: dict[int, tuple[int, str, float, float]] = {}
    previous_timestamp: float | None = None
    empty_frames = 0
    maximum_players = 0
    repeated_positions: Counter[int] = Counter()

    for frame_index, frame in enumerate(frames, start=1):
        frame_path = f"$.frames[{frame_index - 1}]"
        frame_result = _validate_frame_structure(
            frame,
            frame_index,
            frame_rate,
            previous_timestamp,
            frame_path,
            report,
            v2=v2,
        )
        if frame_result is None:
            continue
        timestamp, entities = frame_result
        previous_timestamp = timestamp

        if not entities:
            empty_frames += 1
        players_in_frame = 0
        balls_in_frame = 0
        ids_in_frame: set[int] = set()

        for entity_index, entity in enumerate(entities):
            entity_path = f"{frame_path}.entities[{entity_index}]"
            parsed = _validate_entity(entity, entity_path, report, v2=v2)
            if parsed is None:
                continue
            entity_id, entity_type, x_metres, y_metres = parsed

            if entity_id in ids_in_frame:
                report.add_error(
                    "entity.duplicate_id",
                    f"{entity_path}.id",
                    f"id {entity_id} is duplicated in frame {frame_index}",
                )
            ids_in_frame.add(entity_id)
            unique_by_type[entity_type].add(entity_id)

            if entity_type == "player":
                players_in_frame += 1
            elif entity_type == "ball":
                balls_in_frame += 1

            first_type = entity_types.setdefault(entity_id, entity_type)
            if first_type != entity_type:
                report.add_error(
                    "entity.type_changed",
                    entity_path,
                    f"id {entity_id} changed from {first_type} to {entity_type}",
                )

            previous = previous_positions.get(entity_id)
            if previous is not None and previous[0] == frame_index - 1:
                previous_type, previous_x, previous_y = previous[1:]
                if previous_type == entity_type:
                    distance = math.hypot(x_metres - previous_x, y_metres - previous_y)
                    speed_kmh = distance * frame_rate * 3.6 if frame_rate else 0.0
                    limit = max_ball_speed_kmh if entity_type == "ball" else MAX_SPEED_KMH
                    if speed_kmh > limit:
                        report.add_error(
                            "physical.speed",
                            entity_path,
                            f"id {entity_id} implies {speed_kmh:.2f} km/h (> {limit:g})",
                        )
                    if x_metres == previous_x and y_metres == previous_y:
                        repeated_positions[entity_id] += 1
            previous_positions[entity_id] = (
                frame_index,
                entity_type,
                x_metres,
                y_metres,
            )

        if balls_in_frame > 1:
            report.add_error(
                "entity.multiple_balls",
                f"{frame_path}.entities",
                f"contains {balls_in_frame} balls; maximum is one",
            )
        if players_in_frame > MAX_PLAYERS_PER_FRAME:
            report.add_error(
                "entity.too_many_players",
                f"{frame_path}.entities",
                f"contains {players_in_frame} players; maximum is {MAX_PLAYERS_PER_FRAME}",
            )
        maximum_players = max(maximum_players, players_in_frame)

    empty_percentage = empty_frames * 100.0 / len(frames)
    if empty_frames:
        report.add_warning(
            "quality.empty_frames",
            "$.frames",
            f"{empty_frames}/{len(frames)} frames are empty ({empty_percentage:.2f}%)",
        )
    for entity_id, count in sorted(repeated_positions.items()):
        report.add_warning(
            "quality.repeated_position",
            "$.frames",
            f"id {entity_id} repeats its previous position in {count} frame transitions",
        )

    report.metrics.update(
        {
            "total_frames": len(frames),
            "empty_frames": empty_frames,
            "empty_frames_percent": round(empty_percentage, 2),
            "maximum_players_per_frame": maximum_players,
            "unique_player_ids": len(unique_by_type["player"]),
            "unique_ball_ids": len(unique_by_type["ball"]),
            "unique_referee_ids": len(unique_by_type["referee"]),
        }
    )
    return report


def _validate_match_info(value: object, report: ValidationReport, *, v2: bool) -> float | None:
    path = "$.match_info"
    if not isinstance(value, Mapping):
        report.add_error("structure.match_info", path, "must be an object")
        return None
    _check_exact_keys(
        value,
        {"video_name", "frame_rate", "resolution"},
        path,
        report,
        {"calibration_file"} if v2 else (),
    )
    if v2 and "calibration_file" in value:
        basename = value["calibration_file"]
        if (
            not isinstance(basename, str)
            or not SAFE_BASENAME.fullmatch(basename)
            or DEVICE_NAME.fullmatch(basename[:-5])
        ):
            report.add_error(
                "match_info.calibration_file",
                f"{path}.calibration_file",
                "must be a safe ASCII JSON basename",
            )

    video_name = value.get("video_name")
    if (
        not isinstance(video_name, str)
        or not video_name.strip()
        or (v2 and len(video_name) > MAX_STRING_LENGTH)
    ):
        report.add_error("match_info.video_name", f"{path}.video_name", "must be non-empty text")

    frame_rate = value.get("frame_rate")
    valid_frame_rate = _number(frame_rate)
    if valid_frame_rate is None or valid_frame_rate <= 0:
        report.add_error(
            "match_info.frame_rate",
            f"{path}.frame_rate",
            "must be a positive finite number",
        )
        numeric_frame_rate = None
    else:
        numeric_frame_rate = valid_frame_rate

    resolution = value.get("resolution")
    if not isinstance(resolution, Mapping):
        report.add_error("match_info.resolution", f"{path}.resolution", "must be an object")
    else:
        _check_exact_keys(
            resolution,
            {"width", "height"},
            f"{path}.resolution",
            report,
        )
        for dimension in ("width", "height"):
            size = resolution.get(dimension)
            if not _integer(size) or size <= 0:
                report.add_error(
                    f"match_info.resolution_{dimension}",
                    f"{path}.resolution.{dimension}",
                    "must be a positive integer",
                )
    return numeric_frame_rate


def _validate_frame_structure(
    frame: object,
    expected_frame_id: int,
    frame_rate: float | None,
    previous_timestamp: float | None,
    path: str,
    report: ValidationReport,
    *,
    v2: bool,
) -> tuple[float, list[object]] | None:
    if not isinstance(frame, Mapping):
        report.add_error("structure.frame", path, "must be an object")
        return None
    required = {"frame_id", "timestamp", "entities"}
    if v2:
        required.add("calibration")
    _check_exact_keys(frame, required, path, report)
    if v2 and "calibration" in frame:
        _validate_calibration(frame["calibration"], frame.get("entities"), path, report)

    frame_id = frame.get("frame_id")
    if not _integer(frame_id):
        report.add_error("frame.id_type", f"{path}.frame_id", "must be an integer")
    elif v2 and not 1 <= frame_id <= MAX_JAVA_INT:
        report.add_error("frame.id_range", f"{path}.frame_id", "must be in 1..2147483647")
    elif frame_id != expected_frame_id:
        report.add_error(
            "frame.id_sequence",
            f"{path}.frame_id",
            f"expected {expected_frame_id}, got {frame_id}",
        )

    timestamp = _number(frame.get("timestamp"))
    if timestamp is None or (v2 and timestamp < 0):
        report.add_error("frame.timestamp_type", f"{path}.timestamp", "must be a finite number")
        numeric_timestamp = math.nan
    else:
        numeric_timestamp = timestamp
        if previous_timestamp is not None and timestamp <= previous_timestamp:
            report.add_error(
                "frame.timestamp_order",
                f"{path}.timestamp",
                "must be strictly greater than the previous timestamp",
            )
        if frame_rate is not None:
            expected_timestamp = round(expected_frame_id / frame_rate, 3)
            if abs(timestamp - expected_timestamp) > TIMESTAMP_TOLERANCE_SECONDS:
                report.add_error(
                    "frame.timestamp_value",
                    f"{path}.timestamp",
                    f"expected {expected_timestamp:.3f}, got {timestamp}",
                )

    entities = frame.get("entities")
    if not isinstance(entities, list):
        report.add_error("frame.entities_type", f"{path}.entities", "must be a list")
        return None
    if v2 and len(entities) > MAX_ENTITIES:
        report.add_error("json.limit", f"{path}.entities", "too many entities")
        return None
    return numeric_timestamp, entities


def _validate_entity(
    entity: object,
    path: str,
    report: ValidationReport,
    *,
    v2: bool,
) -> tuple[int, str, float, float] | None:
    if not isinstance(entity, Mapping):
        report.add_error("structure.entity", path, "must be an object")
        return None
    required = {"id", "type", "team_id", "x", "y"}
    if v2:
        required.update(("confidence", "clamped"))
    _check_exact_keys(entity, required, path, report)
    if not required.issubset(entity):
        return None

    if v2:
        _validate_nullable_number(entity["confidence"], 1, f"{path}.confidence", report)
        clamped = entity["clamped"]
        if clamped is not None and not isinstance(clamped, bool):
            report.add_error("entity.clamped", f"{path}.clamped", "must be boolean or null")

    entity_id = entity["id"]
    entity_type = entity["type"]
    team_id = entity["team_id"]
    x_metres = _number(entity["x"])
    y_metres = _number(entity["y"])
    valid = True

    if not _integer(entity_id) or entity_id < 0 or (v2 and entity_id > MAX_JAVA_INT):
        message = "must be an integer in 0..2147483647" if v2 else "must be a non-negative integer"
        report.add_error("entity.id", f"{path}.id", message)
        valid = False
    if not isinstance(entity_type, str) or entity_type not in ENTITY_TYPES:
        report.add_error(
            "entity.type",
            f"{path}.type",
            f"must be one of {sorted(ENTITY_TYPES)}",
        )
        valid = False
    if x_metres is None or not 0 <= x_metres <= FIELD_LENGTH_METRES:
        report.add_error(
            "entity.x_bounds",
            f"{path}.x",
            f"must be between 0 and {FIELD_LENGTH_METRES:g} metres",
        )
        valid = False
    if y_metres is None or not 0 <= y_metres <= FIELD_WIDTH_METRES:
        report.add_error(
            "entity.y_bounds",
            f"{path}.y",
            f"must be between 0 and {FIELD_WIDTH_METRES:g} metres",
        )
        valid = False

    if entity_type == "player":
        if team_id not in (1, 2) or isinstance(team_id, bool) or (v2 and not _integer(team_id)):
            report.add_error("entity.player_team", f"{path}.team_id", "must be 1 or 2")
        if _integer(entity_id) and entity_id < 1:
            report.add_error("entity.player_id", f"{path}.id", "must be 1 or greater")
    elif entity_type == "ball":
        if team_id is not None:
            report.add_error("entity.ball_team", f"{path}.team_id", "must be null")
        if entity_id != 0:
            report.add_error("entity.ball_id", f"{path}.id", "must be 0")
    elif entity_type == "referee":
        if team_id is not None:
            report.add_error("entity.referee_team", f"{path}.team_id", "must be null")
        if not _integer(entity_id) or entity_id < REFEREE_ID_BASE:
            report.add_error(
                "entity.referee_id", f"{path}.id", f"must be {REFEREE_ID_BASE} or greater"
            )

    for coordinate_name, coordinate in (("x", entity["x"]), ("y", entity["y"])):
        if _has_more_than_two_decimal_places(coordinate):
            report.add_warning(
                "quality.coordinate_precision",
                f"{path}.{coordinate_name}",
                "has more than two decimal places",
            )

    if not valid:
        return None
    return entity_id, entity_type, x_metres, y_metres


def _check_exact_keys(
    value: Mapping[str, object],
    expected: set[str],
    path: str,
    report: ValidationReport,
    optional: Iterable[str] = (),
) -> None:
    actual = set(value)
    missing = expected - actual
    extra = actual.difference(expected, optional)
    if missing:
        report.add_error(
            "structure.missing_fields",
            path,
            f"missing fields: {', '.join(sorted(missing))}",
        )
    if extra:
        report.add_error(
            "structure.extra_fields",
            path,
            (
                "unexpected fields"
                if report.bounded
                else f"unexpected fields: {', '.join(sorted(extra))}"
            ),
        )


def _number(value: object) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        numeric = float(value)
    except (OverflowError, ValueError):
        return None
    return numeric if math.isfinite(numeric) else None


def _integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _has_more_than_two_decimal_places(value: object) -> bool:
    if _number(value) is None:
        return False
    try:
        return Decimal(str(value)).as_tuple().exponent < -2
    except InvalidOperation:
        return False


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("json_path", help="Tracking JSON to validate")
    parser.add_argument(
        "--max-ball-speed-kmh",
        type=float,
        default=MAX_BALL_SPEED_KMH,
        help="Ball speed limit used to export the file (default: %(default)g)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        report = validate_file(args.json_path, max_ball_speed_kmh=args.max_ball_speed_kmh)
    except ValueError as error:
        print(f"ERROR: {error}")
        return 2
    print(report.format())
    return 0 if report.is_valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
