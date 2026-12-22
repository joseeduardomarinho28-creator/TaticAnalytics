"""Single validated configuration for the pipeline.

The full pipeline uses the football-specific weights in ``configs/pipeline.default.json``.
Standalone commands use the defaults of ``PipelineConfig``. A file only needs the keys
it overrides.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, fields, is_dataclass, replace
from math import ceil, isfinite
from pathlib import Path
from typing import Any

from validate_output import MAX_BALL_SPEED_KMH


class ConfigError(ValueError):
    """Raised when a configuration file or value is invalid."""


@dataclass(frozen=True, slots=True)
class DetectionConfig:
    person_confidence: float = 0.25  # minimum score to keep a person box
    ball_confidence: float = 0.15  # lower: the ball is small and often unsure
    nms_iou: float = 0.4  # overlap above which boxes of one class are merged
    dedicated_ball_confidence: float = 0.4  # threshold of weights.ball, when it is set
    ball_imgsz: int = 640  # inference size of weights.ball, per tile
    ball_tile_size: int = 640  # ball search tiles in pixels; 0 uses the whole frame
    ball_tile_overlap: int = 64  # minimum overlap in pixels between adjacent tiles
    ball_max_box_ratio: float = 0.009  # longest ball box side over the frame width
    agnostic_nms: bool = True  # tracking: suppress overlapping boxes across classes

    def __post_init__(self) -> None:
        _check_range("detection.person_confidence", self.person_confidence, 0, 1)
        _check_range("detection.ball_confidence", self.ball_confidence, 0, 1)
        _check_range("detection.nms_iou", self.nms_iou, 0, 1)
        _check_range("detection.dedicated_ball_confidence", self.dedicated_ball_confidence, 0, 1)
        _check_count("detection.ball_imgsz", self.ball_imgsz, 32)
        _check_count("detection.ball_tile_size", self.ball_tile_size, 0)
        _check_count("detection.ball_tile_overlap", self.ball_tile_overlap, 0)
        if self.ball_tile_size > 0 and self.ball_tile_overlap >= self.ball_tile_size:
            raise ConfigError(
                "detection.ball_tile_overlap must be less than detection.ball_tile_size, "
                f"got {self.ball_tile_overlap} >= {self.ball_tile_size}"
            )
        _check_range("detection.ball_max_box_ratio", self.ball_max_box_ratio, 0, 1)
        if not isinstance(self.agnostic_nms, bool):
            raise ConfigError(
                "detection.agnostic_nms has an invalid type: "
                f"{type(self.agnostic_nms).__name__} ({self.agnostic_nms!r})"
            )


@dataclass(frozen=True, slots=True)
class TrackingConfig:
    max_lost_frames: int | None = None  # legacy explicit frame limit
    min_confirmed_frames: int = 3
    max_lost_seconds: float | None = None  # omitted: 2 seconds unless frames is set

    def __post_init__(self) -> None:
        if self.max_lost_frames is not None and self.max_lost_seconds is not None:
            raise ConfigError("Set only one of tracking.max_lost_frames and max_lost_seconds")
        if self.max_lost_frames is not None:
            _check_count("tracking.max_lost_frames", self.max_lost_frames, 0)
        if self.max_lost_seconds is not None:
            _check_range("tracking.max_lost_seconds", self.max_lost_seconds, 0, None)
        _check_count("tracking.min_confirmed_frames", self.min_confirmed_frames, 1)

    def lost_frames(self, fps: float) -> int:
        _check_range("video.fps", fps, 0, None)
        if fps == 0:
            raise ConfigError("video.fps must be positive")
        if self.max_lost_frames is not None:
            return self.max_lost_frames
        seconds = 2.0 if self.max_lost_seconds is None else self.max_lost_seconds
        if not isfinite(seconds * fps):
            raise ConfigError("tracking absence duration overflows the frame limit")
        return ceil(seconds * fps)


@dataclass(frozen=True, slots=True)
class PitchConfig:
    margin_metres: float = 1.0  # pitch-filter default; exporter keeps 2.0 m standalone default
    max_rmse_metres: float = 1.0  # calibration is unreliable above this error
    min_inliers: int = 4  # calibration points that must agree

    def __post_init__(self) -> None:
        _check_range("pitch.margin_metres", self.margin_metres, 0, None)
        _check_range("pitch.max_rmse_metres", self.max_rmse_metres, 0, None)
        _check_count("pitch.min_inliers", self.min_inliers, 4)


@dataclass(frozen=True, slots=True)
class ExportConfig:
    min_player_trail_frames: int = 15  # shorter player tracks get no id (0.5 s at 30 fps)
    max_ball_speed_kmh: float = MAX_BALL_SPEED_KMH  # players and referees are fixed at 40
    stationary_ball_min_seconds: int = 0  # 0 disables the producer-side filter

    def __post_init__(self) -> None:
        _check_count("export.min_player_trail_frames", self.min_player_trail_frames, 1)
        validate_stationary_ball_min_seconds(self.stationary_ball_min_seconds)
        _check_range("export.max_ball_speed_kmh", self.max_ball_speed_kmh, 0, None)
        if self.max_ball_speed_kmh == 0:
            raise ConfigError("export.max_ball_speed_kmh must be positive")


def validate_stationary_ball_min_seconds(value: int) -> None:
    _check_count("export.stationary_ball_min_seconds", value, 0)
    if value == 1:
        raise ConfigError("export.stationary_ball_min_seconds must be 0 or at least 2")


@dataclass(frozen=True, slots=True)
class WeightsConfig:
    person: str = "yolo26n.pt"
    ball: str | None = None  # optional dedicated ball model

    def __post_init__(self) -> None:
        _check_weight("weights.person", self.person)
        if self.ball is not None:
            _check_weight("weights.ball", self.ball)


@dataclass(frozen=True, slots=True)
class TeamConfig:
    crop_top_ratio: float = 0.2  # top of torso crop as fraction of box height
    crop_bottom_ratio: float = 0.5  # bottom of torso crop as fraction of box height
    crop_horizontal_margin: float = 0.2  # fraction discarded from each vertical side
    fit_frames: int = 30  # initial frames used to fit and lock the two team clusters
    min_samples_to_fit: int = 10  # minimum player color samples before locking clusters
    value_weight: float = 0.6  # weight of HSV value relative to circular chroma
    min_cluster_fraction: float = 0.2  # minimum inlier share required for each team cluster
    min_centroid_distance: float = 0.15  # minimum circular-HSV separation between team centroids

    def __post_init__(self) -> None:
        _check_range("team.crop_top_ratio", self.crop_top_ratio, 0, 1)
        _check_range("team.crop_bottom_ratio", self.crop_bottom_ratio, 0, 1)
        if self.crop_bottom_ratio <= self.crop_top_ratio:
            raise ConfigError(
                "team.crop_bottom_ratio must be greater than team.crop_top_ratio, "
                f"got {self.crop_top_ratio}..{self.crop_bottom_ratio}"
            )
        _check_range("team.crop_horizontal_margin", self.crop_horizontal_margin, 0, 0.5)
        if self.crop_horizontal_margin >= 0.5:
            raise ConfigError(
                "team.crop_horizontal_margin must be less than 0.5, "
                f"got {self.crop_horizontal_margin}"
            )
        _check_count("team.fit_frames", self.fit_frames, 1)
        _check_count("team.min_samples_to_fit", self.min_samples_to_fit, 2)
        _check_range("team.value_weight", self.value_weight, 0, None)
        _check_range("team.min_cluster_fraction", self.min_cluster_fraction, 0, 0.5)
        if self.min_cluster_fraction >= 0.5:
            raise ConfigError(
                f"team.min_cluster_fraction must be less than 0.5, got {self.min_cluster_fraction}"
            )
        _check_range("team.min_centroid_distance", self.min_centroid_distance, 0, None)


@dataclass(frozen=True, slots=True)
class CameraMotionConfig:
    lens_k1: float | None = None  # radial distortion; null estimates it from the keyframes
    features: int = 8000  # ORB keypoints per frame
    ratio: float = 0.75  # Lowe ratio test between the two best matches
    ransac_threshold_px: float = 2.0  # reprojection tolerance of the frame homography
    min_inliers: int = 30  # fewer agreeing matches: the keyframe cannot be trusted
    min_inlier_ratio: float = 0.25  # reject matches dominated by moving/repeated content
    min_inlier_area_ratio: float = 0.05  # inliers must cover this share of the frame
    max_disagreement_metres: float = 2.0  # median distance between the two keyframes
    max_corner_disagreement_metres: float = 4.0  # largest distance, usually at the edges
    max_single_source_frames: int = 150  # one keyframe alone: farthest it is trusted
    min_single_source_inliers: int = 100  # one keyframe alone: agreeing matches needed
    single_source_fade_frames: int = 25  # fade of the blend correction into a single source
    max_continuity_metres: float = 0.2  # apparent static-ground step between adjacent frames
    propagation_method: str = "orb_keyframe"

    def __post_init__(self) -> None:
        if self.propagation_method not in ("orb_keyframe", "ground_flow", "fixed_camera"):
            raise ConfigError(
                "camera_motion.propagation_method must be orb_keyframe, ground_flow or fixed_camera"
            )
        if self.propagation_method == "fixed_camera" and self.lens_k1 is not None:
            raise ConfigError(
                "camera_motion.lens_k1 must be null with fixed_camera, which estimates the lens"
            )
        if self.lens_k1 is not None:
            _check_range("camera_motion.lens_k1", self.lens_k1, -0.15, 0.15)
        _check_count("camera_motion.features", self.features, 100)
        _check_range("camera_motion.ratio", self.ratio, 0, 1)
        _check_range("camera_motion.ransac_threshold_px", self.ransac_threshold_px, 0.1, None)
        _check_count("camera_motion.min_inliers", self.min_inliers, 4)
        _check_range("camera_motion.min_inlier_ratio", self.min_inlier_ratio, 0, 1)
        _check_range("camera_motion.min_inlier_area_ratio", self.min_inlier_area_ratio, 0, 1)
        _check_range("camera_motion.max_disagreement_metres", self.max_disagreement_metres, 0, None)
        _check_range(
            "camera_motion.max_corner_disagreement_metres",
            self.max_corner_disagreement_metres,
            0,
            None,
        )
        _check_count("camera_motion.max_single_source_frames", self.max_single_source_frames, 0)
        _check_count("camera_motion.min_single_source_inliers", self.min_single_source_inliers, 4)
        _check_count("camera_motion.single_source_fade_frames", self.single_source_fade_frames, 0)
        _check_range("camera_motion.max_continuity_metres", self.max_continuity_metres, 0, None)


@dataclass(frozen=True, slots=True)
class PipelineConfig:
    detection: DetectionConfig = field(default_factory=DetectionConfig)
    tracking: TrackingConfig = field(default_factory=TrackingConfig)
    pitch: PitchConfig = field(default_factory=PitchConfig)
    weights: WeightsConfig = field(default_factory=WeightsConfig)
    export: ExportConfig = field(default_factory=ExportConfig)
    team: TeamConfig = field(default_factory=TeamConfig)
    camera_motion: CameraMotionConfig = field(default_factory=CameraMotionConfig)

    def __post_init__(self) -> None:
        for item in fields(self):
            expected = item.default_factory
            if not isinstance(getattr(self, item.name), expected):
                raise ConfigError(f"{item.name} must be a {expected.__name__} instance")

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> PipelineConfig:
        return _build(cls(), data, "")


def load_config(path: str | Path, *, defaults: PipelineConfig | None = None) -> PipelineConfig:
    config_path = Path(path)
    try:
        content = config_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise ConfigError(f"Cannot read configuration {config_path}: {error}") from error
    try:
        data = json.loads(content, object_pairs_hook=_unique_keys)
        if not isinstance(data, dict):
            raise ConfigError("Configuration must be a JSON object")
        return _build(defaults or PipelineConfig(), data, "")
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


def _build(defaults: Any, data: dict[str, Any], prefix: str) -> Any:
    if not isinstance(data, dict):
        raise ConfigError(f"{prefix.rstrip('.') or 'Configuration'} must be an object")
    if isinstance(defaults, TrackingConfig):
        keys = {"max_lost_frames", "max_lost_seconds"} & data.keys()
        if len(keys) > 1:
            raise ConfigError("Set only one of tracking.max_lost_frames and max_lost_seconds")
        for key in keys:
            if data[key] is None:
                raise ConfigError(f"tracking.{key} must not be null")
        if keys:
            defaults = replace(defaults, max_lost_frames=None, max_lost_seconds=None)
    known = {item.name for item in fields(defaults)}
    if any(not isinstance(key, str) for key in data):
        raise ConfigError(f"{prefix.rstrip('.') or 'Configuration'} keys must be strings")
    unknown = sorted(set(data) - set(known))
    if unknown:
        names = ", ".join(prefix + key for key in unknown)
        raise ConfigError(f"Unknown configuration key(s): {names}")
    values: dict[str, Any] = {}
    for name, value in data.items():
        default = getattr(defaults, name)
        if is_dataclass(default):
            values[name] = _build(default, value, f"{prefix}{name}.")
        else:
            values[name] = value
    return replace(defaults, **values)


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


FULL_PIPELINE_CONFIG = PipelineConfig(
    tracking=TrackingConfig(max_lost_seconds=2.0),
    weights=WeightsConfig(
        person="football-player-detection-v9.pt",
        ball="football-ball-detection-v2.pt",
    ),
)
