"""Single validated configuration for the pipeline.

Every default below is the documented starting value; ``configs/pipeline.default.json``
repeats them. A file only needs the keys it overrides.
"""

from __future__ import annotations

import json
from dataclasses import MISSING, dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any


class ConfigError(ValueError):
    """Raised when a configuration file or value is invalid."""


@dataclass(frozen=True, slots=True)
class DetectionConfig:
    person_confidence: float = 0.25  # minimum score to keep a person box
    ball_confidence: float = 0.15  # lower: the ball is small and often unsure
    nms_iou: float = 0.4  # overlap above which boxes of one class are merged


@dataclass(frozen=True, slots=True)
class TrackingConfig:
    max_lost_frames: int = 30  # frames without a match before a track is dropped
    min_confirmed_frames: int = 3  # matches before a track is exported


@dataclass(frozen=True, slots=True)
class PitchConfig:
    margin_metres: float = 2.0  # outside the pitch up to this is clamped, beyond is discarded
    max_rmse_metres: float = 1.0  # calibration is unreliable above this error
    min_inliers: int = 4  # calibration points that must agree


@dataclass(frozen=True, slots=True)
class WeightsConfig:
    person: str = "yolo26n.pt"
    ball: str | None = None  # optional dedicated ball model


@dataclass(frozen=True, slots=True)
class PipelineConfig:
    detection: DetectionConfig = field(default_factory=DetectionConfig)
    tracking: TrackingConfig = field(default_factory=TrackingConfig)
    pitch: PitchConfig = field(default_factory=PitchConfig)
    weights: WeightsConfig = field(default_factory=WeightsConfig)

    def __post_init__(self) -> None:
        _check_range("detection.person_confidence", self.detection.person_confidence, 0, 1)
        _check_range("detection.ball_confidence", self.detection.ball_confidence, 0, 1)
        _check_range("detection.nms_iou", self.detection.nms_iou, 0, 1)
        _check_range("tracking.max_lost_frames", self.tracking.max_lost_frames, 0, None)
        _check_range("tracking.min_confirmed_frames", self.tracking.min_confirmed_frames, 1, None)
        _check_range("pitch.margin_metres", self.pitch.margin_metres, 0, None)
        _check_range("pitch.max_rmse_metres", self.pitch.max_rmse_metres, 0, None)
        _check_range("pitch.min_inliers", self.pitch.min_inliers, 4, None)
        if not self.weights.person:
            raise ConfigError("weights.person must not be empty")

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> PipelineConfig:
        return _build(cls, data, "")


def load_config(path: str | Path) -> PipelineConfig:
    config_path = Path(path)
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ConfigError(f"Cannot read configuration {config_path}: {error}") from error
    except json.JSONDecodeError as error:
        raise ConfigError(f"Configuration {config_path} is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise ConfigError(f"Configuration {config_path} must be a JSON object")
    return PipelineConfig.from_mapping(data)


def _build(cls: type, data: dict[str, Any], prefix: str) -> Any:
    known = {item.name: item for item in fields(cls)}
    unknown = sorted(set(data) - set(known))
    if unknown:
        names = ", ".join(prefix + key for key in unknown)
        raise ConfigError(f"Unknown configuration key(s): {names}")
    values: dict[str, Any] = {}
    for name, value in data.items():
        item = known[name]
        default = item.default_factory() if item.default_factory is not MISSING else item.default
        if is_dataclass(default):
            if not isinstance(value, dict):
                raise ConfigError(f"{prefix}{name} must be an object")
            values[name] = _build(type(default), value, f"{prefix}{name}.")
        else:
            _check_type(f"{prefix}{name}", value, default)
            values[name] = value
    return cls(**values)


def _check_type(name: str, value: Any, default: Any) -> None:
    if isinstance(default, bool) or isinstance(value, bool):
        raise ConfigError(f"{name} has an unsupported type: {type(value).__name__}")
    if isinstance(default, int):
        valid = isinstance(value, int)
    elif isinstance(default, float):
        valid = isinstance(value, int | float)
    else:  # string weights, where None means "not configured"
        valid = isinstance(value, str) or (value is None and default is None)
    if not valid:
        raise ConfigError(f"{name} has an invalid type: {type(value).__name__} ({value!r})")


def _check_range(name: str, value: float, low: float, high: float | None) -> None:
    if value < low or (high is not None and value > high):
        bound = f"between {low} and {high}" if high is not None else f"at least {low}"
        raise ConfigError(f"{name} must be {bound}, got {value}")
