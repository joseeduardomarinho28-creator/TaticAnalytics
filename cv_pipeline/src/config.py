"""Single validated configuration for the pipeline.

Every default below is the documented starting value; ``configs/pipeline.default.json``
repeats them. A file only needs the keys it overrides.
"""

from __future__ import annotations

import json
from dataclasses import MISSING, dataclass, field, fields, is_dataclass
from math import isfinite
from pathlib import Path
from typing import Any


class ConfigError(ValueError):
    """Raised when a configuration file or value is invalid."""


@dataclass(frozen=True, slots=True)
class DetectionConfig:
    person_confidence: float = 0.25  # minimum score to keep a person box
    ball_confidence: float = 0.15  # lower: the ball is small and often unsure
    nms_iou: float = 0.4  # overlap above which boxes of one class are merged

    def __post_init__(self) -> None:
        _check_range("detection.person_confidence", self.person_confidence, 0, 1)
        _check_range("detection.ball_confidence", self.ball_confidence, 0, 1)
        _check_range("detection.nms_iou", self.nms_iou, 0, 1)


@dataclass(frozen=True, slots=True)
class TrackingConfig:
    max_lost_frames: int = 30  # frames without a match before a track is dropped
    min_confirmed_frames: int = 3  # matches before a track is exported

    def __post_init__(self) -> None:
        _check_count("tracking.max_lost_frames", self.max_lost_frames, 0)
        _check_count("tracking.min_confirmed_frames", self.min_confirmed_frames, 1)


@dataclass(frozen=True, slots=True)
class PitchConfig:
    margin_metres: float = 2.0  # outside the pitch up to this is clamped, beyond is discarded
    max_rmse_metres: float = 1.0  # calibration is unreliable above this error
    min_inliers: int = 4  # calibration points that must agree

    def __post_init__(self) -> None:
        _check_range("pitch.margin_metres", self.margin_metres, 0, None)
        _check_range("pitch.max_rmse_metres", self.max_rmse_metres, 0, None)
        _check_count("pitch.min_inliers", self.min_inliers, 4)


@dataclass(frozen=True, slots=True)
class ExportConfig:
    min_player_trail_frames: int = 15  # shorter player tracks get no id (0.5 s at 30 fps)

    def __post_init__(self) -> None:
        _check_count("export.min_player_trail_frames", self.min_player_trail_frames, 1)


@dataclass(frozen=True, slots=True)
class WeightsConfig:
    person: str = "yolo26n.pt"
    ball: str | None = None  # optional dedicated ball model

    def __post_init__(self) -> None:
        _check_weight("weights.person", self.person)
        if self.ball is not None:
            _check_weight("weights.ball", self.ball)


@dataclass(frozen=True, slots=True)
class PipelineConfig:
    detection: DetectionConfig = field(default_factory=DetectionConfig)
    tracking: TrackingConfig = field(default_factory=TrackingConfig)
    pitch: PitchConfig = field(default_factory=PitchConfig)
    weights: WeightsConfig = field(default_factory=WeightsConfig)
    export: ExportConfig = field(default_factory=ExportConfig)

    def __post_init__(self) -> None:
        for item in fields(self):
            expected = item.default_factory
            if not isinstance(getattr(self, item.name), expected):
                raise ConfigError(f"{item.name} must be a {expected.__name__} instance")

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> PipelineConfig:
        return _build(cls, data, "")


def load_config(path: str | Path) -> PipelineConfig:
    config_path = Path(path)
    try:
        content = config_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise ConfigError(f"Cannot read configuration {config_path}: {error}") from error
    try:
        data = json.loads(content, object_pairs_hook=_unique_keys)
        if not isinstance(data, dict):
            raise ConfigError("Configuration must be a JSON object")
        return PipelineConfig.from_mapping(data)
    except json.JSONDecodeError as error:
        raise ConfigError(f"Configuration {config_path} is not valid JSON: {error}") from error
    except (ValueError, RecursionError) as error:
        raise ConfigError(f"Invalid configuration {config_path}: {error}") from error


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for key, value in pairs:
        if key in data:
            raise ConfigError(f"Duplicate configuration key: {key}")
        data[key] = value
    return data


def _build(cls: type, data: dict[str, Any], prefix: str) -> Any:
    if not isinstance(data, dict):
        raise ConfigError(f"{prefix.rstrip('.') or 'Configuration'} must be an object")
    known = {item.name: item for item in fields(cls)}
    if any(not isinstance(key, str) for key in data):
        raise ConfigError(f"{prefix.rstrip('.') or 'Configuration'} keys must be strings")
    unknown = sorted(set(data) - set(known))
    if unknown:
        names = ", ".join(prefix + key for key in unknown)
        raise ConfigError(f"Unknown configuration key(s): {names}")
    values: dict[str, Any] = {}
    for name, value in data.items():
        item = known[name]
        if item.default_factory is not MISSING and is_dataclass(item.default_factory):
            values[name] = _build(item.default_factory, value, f"{prefix}{name}.")
        else:
            values[name] = value
    return cls(**values)


def _check_count(name: str, value: int, low: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{name} has an invalid type: {type(value).__name__} ({value!r})")
    if value < low:
        raise ConfigError(f"{name} must be at least {low}, got {value}")


def _check_weight(name: str, value: str) -> None:
    if not isinstance(value, str):
        raise ConfigError(f"{name} must be a string")
    if not value.strip():
        raise ConfigError(f"{name} must not be empty")


def _check_range(name: str, value: float, low: float, high: float | None) -> None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ConfigError(f"{name} has an invalid type: {type(value).__name__} ({value!r})")
    try:
        finite = isfinite(value)
    except OverflowError:
        finite = False
    if not finite:
        raise ConfigError(f"{name} must be a finite number")
    if value < low or (high is not None and value > high):
        bound = f"between {low} and {high}" if high is not None else f"at least {low}"
        raise ConfigError(f"{name} must be {bound}, got {value}")
