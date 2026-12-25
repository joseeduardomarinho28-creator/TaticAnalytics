"""End-to-end CV pipeline from video + calibration to validated tracking JSON (TA-63).

Connects all stages in one reproducible, resumable command:
1. Video inspection and frame mask (TA-51 / TA-115)
2. Per-frame camera calibration from keyframes or precomputed JSON (TA-109), or
   optionally from the white lines alone (``fixed_camera``, TA-222)
3. Person tracking (BoT-SORT) + dedicated ball detection + pitch filter (TA-55 / TA-56 / TA-108)
4. Jersey-color team classification locked per tracker id (TA-57)
5. Producer export rules: type voting, trail/speed/22-player limits, dense IDs (TA-122 / TA-125)
6. Atomic contract-v1 JSON export and independent validation (TA-61 / TA-62)
"""

from __future__ import annotations

import math
import sys
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from ball_detector import ball_class_ids, detect_ball_candidates, select_ball
from calibration import DEFAULT_RANSAC_THRESHOLD_METRES, CalibrationResult
from camera_motion import CameraCalibration
from config import FULL_PIPELINE_CONFIG, PipelineConfig, PitchConfig
from export_rules import MISSING_TEAM, ExportRulesReport, apply_export_rules
from exporter import (
    CalibrationProvenance,
    EntityObservation,
    ExportContractError,
    ExportSummary,
    export_tracking_json,
)
from inbox_publish import (
    _atomic_write_json,
    mark_fixed_camera_content,
    write_run_record,
)
from keyframes import sha256_file
from main import inspect_video
from models import FrameResult, TrackState
from pipeline_checkpoint import (
    DEFAULT_BATCH_SIZE,
    DEFAULT_DEVICE,
    build_checkpoint_meta,
    calibration_fingerprint,
    check_calibration_input,
    check_resumed_calibration,
    prepare_work_dir,
    resolve_calibration,
    resolve_device,
    save_batch,
    validate_work_dir,
    write_progress,
)
from pitch_filter import (
    BALL_POLICY_GROUND_MARGIN,
    PitchFilter,
    evaluate_box,
)
from repeated_frames import (
    MAX_TIME_ERROR_SECONDS,
    FrameMap,
    detect_repeated_frames,
    frame_map_path,
    frame_map_payload,
)
from team_classifier import (
    TeamCentroids,
    TeamClassifier,
    is_fit_candidate,
    is_team_entity,
    resolve_entity_type,
)
from track_lifecycle import TrackLifecycle, format_lifecycle, summarize_lifecycle
from track_video import (
    BALL_TRACK_ID,
    DEFAULT_TRACKER,
    TrackTrackerState,
    _detector_class_names,
    _effective_conf,
    _find_tracker_source,
    _is_ball,
    _is_usable_anchor,
    _prepare_tracker_config,
    _PreTrackerPitchHook,
    _register,
    _reset_detector_tracker,
    _validate_io_paths,
    _write_json_atomic,
    extract_tracks,
    load_ultralytics_detector,
    resolve_tracked_classes,
)
from validate_output import ValidationReport, validate_file
from video_io import FrameMask, open_frames

DEFAULT_IMGSZ = 1280


@dataclass(frozen=True, slots=True)
class PipelineSummary:
    """End-to-end execution report across all CV pipeline stages."""

    video_path: str
    output_path: str
    calibration_source: str
    calibration_kind: str
    device: str
    tracker: str
    person_model: str
    ball_model: str | None
    total_frames: int
    resumed_frames: int
    calibrated_frames: int
    uncalibrated_frames: int
    ball_frames: int
    team_fitted: bool
    team_fit_warning: str | None
    team_omitted_tracks: int
    team_centroids: TeamCentroids | None
    export_rules: ExportRulesReport
    export_summary: ExportSummary
    validation_valid: bool
    validation_errors: int
    validation_warnings: int
    validation_metrics: Mapping[str, object]
    elapsed_seconds: float
    calibration_seconds: float
    tracking_seconds: float
    export_seconds: float
    lifecycle: dict[str, Any]
    repeated_frames: dict[str, Any] | None = None  # None: detection was not requested

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "video_path": self.video_path,
            "output_path": self.output_path,
            "calibration_source": self.calibration_source,
            "calibration_kind": self.calibration_kind,
            "device": self.device,
            "tracker": self.tracker,
            "person_model": self.person_model,
            "ball_model": self.ball_model,
            "total_frames": self.total_frames,
            "resumed_frames": self.resumed_frames,
            "calibrated_frames": self.calibrated_frames,
            "uncalibrated_frames": self.uncalibrated_frames,
            "ball_frames": self.ball_frames,
            "ball_detection_rate": (
                round(self.ball_frames / self.total_frames, 4) if self.total_frames else 0.0
            ),
            "team_classification": {
                "fitted": self.team_fitted,
                "fit_warning": self.team_fit_warning,
                "omitted_tracks": self.team_omitted_tracks,
                "centroids": (
                    None if self.team_centroids is None else self.team_centroids.to_dict()
                ),
            },
            "export_rules": {
                "omitted": {k: dict(v) for k, v in self.export_rules.omitted.items()},
                "total_omitted": self.export_rules.total_omitted,
                "retyped": self.export_rules.retyped,
                "max_ball_speed_kmh": self.export_rules.max_ball_speed_kmh,
                "stationary_ball_min_seconds": self.export_rules.stationary_ball_min_seconds,
                "exported_player_ids": len(self.export_rules.player_ids),
                "exported_referee_ids": len(self.export_rules.referee_ids),
            },
            "lifecycle": self.lifecycle,
            "export": asdict(self.export_summary),
            "validation": {
                "valid": self.validation_valid,
                "errors": self.validation_errors,
                "warnings": self.validation_warnings,
                "metrics": dict(self.validation_metrics),
            },
            "timings": {
                "elapsed_seconds": round(self.elapsed_seconds, 3),
                "calibration_seconds": round(self.calibration_seconds, 3),
                "tracking_seconds": round(self.tracking_seconds, 3),
                "export_seconds": round(self.export_seconds, 3),
            },
        }
        if self.repeated_frames is not None:
            payload["repeated_frames"] = self.repeated_frames
        return payload

    def format(self) -> str:
        ball_rate = (self.ball_frames / self.total_frames) if self.total_frames else 0.0
        validation_status = "VALID" if self.validation_valid else "INVALID"
        lines = [
            "TaticAnalytics — end-to-end CV pipeline",
            f"Video: {self.video_path} ({self.total_frames} frames, resumed={self.resumed_frames})",
            f"Device: {self.device} | Tracker: {self.tracker}",
            f"Models: person={self.person_model} | ball={self.ball_model or 'person_model'}",
            f"Calibration ({self.calibration_kind}): "
            f"{self.calibrated_frames}/{self.total_frames} calibrated "
            f"({self.uncalibrated_frames} uncalibrated)",
            f"Ball exported in {self.ball_frames}/{self.total_frames} frames ({ball_rate:.1%})",
            f"Teams: fitted (omitted_tracks={self.team_omitted_tracks})",
            f"Export rules: players={len(self.export_rules.player_ids)}, "
            f"referees={len(self.export_rules.referee_ids)}, "
            f"omitted={self.export_rules.total_omitted}, retyped={self.export_rules.retyped}",
            f"Output: {self.export_summary.output_path} "
            f"({self.export_summary.file_size_bytes} bytes, "
            f"empty_frames={self.export_summary.empty_frames}, "
            f"unique_ids={self.export_summary.unique_entity_ids})",
            f"Validation: {validation_status} "
            f"(errors={self.validation_errors}, warnings={self.validation_warnings})",
            f"Elapsed: {self.elapsed_seconds:.2f} s "
            f"(calib={self.calibration_seconds:.2f}s, "
            f"track={self.tracking_seconds:.2f}s, export={self.export_seconds:.2f}s)",
        ]
        lines.append(format_lifecycle(self.lifecycle))
        if self.repeated_frames is not None:
            lines.append(_format_repeated_frames(self.repeated_frames))
        if self.team_fit_warning:
            lines.append(f"WARNING: {self.team_fit_warning}")
        return "\n".join(lines)


def _format_repeated_frames(report: Mapping[str, Any]) -> str:
    text = f"Repeated frames: found={report['found']}, skipped={report['skipped']}"
    if not report["skipped"]:
        return text
    text += (
        f"; frame_id counts the kept frames at {report['content_fps']:.3f} fps, "
        f"original frames in {report['frame_map']}"
    )
    if report["max_time_error_seconds"] > MAX_TIME_ERROR_SECONDS:
        text += (
            "\nWARNING: the repeated frames are not spread evenly, so speeds use an approximate "
            f"rate (times differ by up to {report['max_time_error_seconds']:.2f} s)"
        )
    return text


def _run_frames(
    frames: Iterable[tuple[int, np.ndarray]], frame_map: FrameMap | None
) -> Iterator[tuple[int, np.ndarray]]:
    """Number the frames as the run does, leaving out the repeated ones."""
    if frame_map is None:
        yield from frames
        return
    numbers = {old: new for new, old in enumerate(frame_map.kept, start=1)}
    for original, frame in frames:
        if original > frame_map.frame_count:
            return
        if original in numbers:
            yield numbers[original], frame


def _calibrated_result(matrix: np.ndarray, pitch_config: PitchConfig) -> CalibrationResult:
    """Wrap a validated TA-109 frame homography into a reliable ``CalibrationResult``."""
    return CalibrationResult(
        matrix=matrix,
        points=(),
        errors_metres=(0.0,),
        inliers=(True,) * pitch_config.min_inliers,
        ransac_threshold_metres=DEFAULT_RANSAC_THRESHOLD_METRES,
    )


def _run_tracking_batches(
    *,
    video_path: Path,
    width: int,
    height: int,
    target_frames: int,
    fps: float,
    frame_records: list[dict[str, Any]],
    calibration: CameraCalibration,
    active_pitch_filter: PitchFilter,
    config: PipelineConfig,
    mask: FrameMask,
    person_det: Any,
    ball_det: Any | None,
    tracker: str,
    tracker_source: Path | None,
    tracker_yaml_text: str | None,
    imgsz: int,
    effective_conf: float,
    resolved_device: str,
    effective_margin: float,
    ball_policy: str,
    work_dir: Path | None,
    batch_size: int,
    progress_every: int,
    frame_map: FrameMap | None = None,
) -> None:
    resumed_frames = len(frame_records)
    id_offset = max(
        (
            int(identity)
            for record in frame_records
            for identity, _ in record["lifecycle"]["observed"]
        ),
        default=0,
    )
    # A resumed detector has no previous tracker state. Never reuse its namespace.
    open_ids: set[int] = set()
    for record in frame_records:
        event = record["lifecycle"]
        if event.get("restart"):
            open_ids.clear()
        open_ids.update(identity for identity, _ in event["observed"])
        open_ids.difference_update(event["expired"])
    tracked_classes = resolve_tracked_classes(person_det)
    model_names = _detector_class_names(person_det)
    if ball_det is not None:
        tracked_classes = tuple(i for i in tracked_classes if not _is_ball(model_names[i]))
    _reset_detector_tracker(person_det)

    feature_extractor = TeamClassifier(config.team)
    state = TrackTrackerState(
        lifecycle=TrackLifecycle(
            config.tracking.lost_frames(fps),
            next_id=id_offset + 1,
        )
    )
    apply_mask = mask.roi is not None or bool(mask.ignored)
    dedicated_ball_filter = active_pitch_filter.make_ball_candidate_filter()
    calibration_sha256 = calibration_fingerprint(calibration)
    current_batch: list[dict[str, Any]] = []
    batch_start_idx = resumed_frames + 1
    track_start = time.perf_counter()

    with (
        tempfile.TemporaryDirectory(prefix="ta63-tracker-") as tmp_dir,
        _PreTrackerPitchHook(
            person_det,
            active_pitch_filter,
            frame_width=width,
            frame_height=height,
            frame_mask=mask,
            ball_confidence=config.detection.ball_confidence,
            class_names=model_names,
            preserve_visual_uncalibrated=True,
        ) as pre_hook,
    ):
        if tracker_source is not None and tracker_yaml_text is not None:
            custom = Path(tmp_dir) / f"ta63-{tracker_source.name}"
            custom.write_text(tracker_yaml_text, encoding="utf-8")
            tracker_arg = str(custom)
        else:
            tracker_arg = tracker

        with open_frames(video_path) as frames:
            for frame_index, frame in _run_frames(frames, frame_map):
                if frame_index > target_frames:
                    break
                if frame_index <= resumed_frames:
                    continue

                calibrated = active_pitch_filter.record_frame(frame_index)
                pre_hook.prepare_frame(frame_index)
                masked_frame = mask.apply(frame) if apply_mask else frame
                results = person_det.track(
                    masked_frame,
                    persist=True,
                    tracker=tracker_arg,
                    imgsz=imgsz,
                    conf=effective_conf,
                    classes=list(tracked_classes),
                    agnostic_nms=config.detection.agnostic_nms,
                    device=resolved_device,
                    verbose=False,
                )
                tracks, _had_none_id = extract_tracks(
                    results[0] if results else None,
                    frame_index=frame_index,
                    frame_width=width,
                    frame_height=height,
                    frame_mask=mask,
                    state=state,
                    min_confirmed_frames=config.tracking.min_confirmed_frames,
                    person_confidence=config.detection.person_confidence,
                    ball_confidence=config.detection.ball_confidence,
                    class_names=model_names,
                    pitch_filter=None if pre_hook.ran_on_frame else active_pitch_filter,
                )

                if ball_det is not None and calibrated:
                    candidates = detect_ball_candidates(
                        ball_det, masked_frame, config.detection, device=resolved_device
                    )
                    ball = select_ball(
                        candidates,
                        candidate_filter=lambda det, fi=frame_index: (
                            _is_usable_anchor(det.xyxy_px, det.class_name, width, height, mask)
                            and dedicated_ball_filter(fi, det)
                        ),
                    )
                    if ball is not None:
                        tracks.append(_register(state, BALL_TRACK_ID, ball, frame_index, 1))

                serialized_tracks: list[dict[str, Any]] = []
                if calibrated:
                    for track in tracks:
                        decision = evaluate_box(
                            calibration,
                            frame_index,
                            track.detection.xyxy_px,
                            track.detection.class_name,
                            margin_metres=effective_margin,
                            ball_policy=ball_policy,
                        )
                        if not decision.accepted or decision.position is None:
                            continue
                        cname = track.detection.class_name
                        shifted_id = BALL_TRACK_ID if _is_ball(cname) else track.track_id
                        color_feat: list[float] | None = None
                        if is_team_entity(cname):
                            extracted = feature_extractor.extract_feature(
                                frame, track.detection.xyxy_px
                            )
                            if extracted is not None:
                                color_feat = [float(v) for v in extracted]
                        serialized_tracks.append(
                            {
                                "track_id": shifted_id,
                                "class_name": cname,
                                "confidence": float(track.detection.confidence),
                                "clamped": decision.position.clamped,
                                "confirmed": track.state is TrackState.CONFIRMED,
                                "x_metres": float(decision.position.x_metres),
                                "y_metres": float(decision.position.y_metres),
                                "color_feature": color_feat,
                            }
                        )

                event = dict(state.lifecycle.event)
                if resumed_frames and frame_index == resumed_frames + 1:
                    event.update(restart=True, restart_open_tracks=len(open_ids))
                record = {
                    "lifecycle": event,
                    "frame_index": frame_index,
                    "calibrated": calibrated,
                    "tracks": serialized_tracks,
                }
                if calibrated:
                    record["calibration_provenance"] = asdict(
                        calibration.provenance.get(frame_index, CalibrationProvenance())
                    )
                frame_records.append(record)
                current_batch.append(record)

                if len(current_batch) >= batch_size or frame_index == target_frames:
                    if work_dir is not None:
                        save_batch(
                            work_dir,
                            batch_start_idx,
                            frame_index,
                            current_batch,
                            calibration_sha256,
                        )
                        write_progress(
                            work_dir,
                            stage="tracking",
                            completed_frames=frame_index,
                            total_frames=target_frames,
                            started_at=track_start,
                            resumed_frames=resumed_frames,
                        )
                    current_batch = []
                    batch_start_idx = frame_index + 1

                if progress_every and (
                    frame_index % progress_every == 0 or frame_index == target_frames
                ):
                    elapsed = time.perf_counter() - track_start
                    print(
                        f"[pipeline {frame_index}/{target_frames}] {elapsed:.1f}s "
                        f"tracks={len(serialized_tracks)} calibrated={calibrated}",
                        file=sys.stderr,
                        flush=True,
                    )


def _classify_and_build_frames(
    frame_records: list[dict[str, Any]],
    calibration: CameraCalibration,
    config: PipelineConfig,
) -> tuple[
    TeamClassifier,
    list[FrameResult],
    dict[tuple[int, int], float],
    int,
]:
    classifier = TeamClassifier(config.team)
    for record in frame_records:
        if not record["calibrated"]:
            continue
        if not classifier.is_fitted:
            fit_features = [
                item["color_feature"]
                for item in record["tracks"]
                if item["confirmed"]
                and is_fit_candidate(item["class_name"])
                and item["color_feature"] is not None
            ]
            classifier.collect_fit_features(fit_features)
        for item in record["tracks"]:
            classifier.observe_track_feature(
                item["track_id"], item["class_name"], item["color_feature"]
            )
    if classifier.finalize_fit() is None:
        raise ValueError(f"Could not fit two team color clusters: {classifier.fit_warning}")
    locked_teams = classifier.resolve_track_teams(allow_fallback=False)

    frame_results: list[FrameResult] = []
    player_confidence: dict[tuple[int, int], float] = {}
    calibrated_count = 0
    for record in frame_records:
        frame_index = int(record["frame_index"])
        matrix = calibration.matrices[frame_index]
        if not record["calibrated"] or matrix is None:
            frame_results.append(FrameResult(frame_index, None, (), pitch_config=config.pitch))
            continue
        calibrated_count += 1
        entities: list[EntityObservation] = []
        for item in record["tracks"]:
            if not item["confirmed"]:
                continue
            entity_type = resolve_entity_type(item["class_name"])
            tid = int(item["track_id"])
            team_id = locked_teams.get(tid) if entity_type == "player" else None
            confidence = item.get("confidence")
            if confidence is not None:
                confidence = float(confidence)
            if entity_type != "ball":
                # Keep the export score nullable while ranking unrated tracks last.
                player_confidence[(frame_index, tid)] = (
                    confidence if confidence is not None else 0.0
                )
            entities.append(
                EntityObservation(
                    tracker_id=tid,
                    entity_type=entity_type,
                    team_id=team_id,
                    x_metres=float(item["x_metres"]),
                    y_metres=float(item["y_metres"]),
                    confidence=confidence,
                    clamped=item.get("clamped"),
                )
            )
        saved_provenance = record.get("calibration_provenance")
        provenance = (
            CalibrationProvenance(**saved_provenance)
            if saved_provenance is not None
            else calibration.provenance.get(frame_index, CalibrationProvenance())
        )
        frame_results.append(
            FrameResult(
                frame_index,
                _calibrated_result(matrix, config.pitch),
                tuple(entities),
                pitch_config=config.pitch,
                provenance=provenance,
            )
        )
    return classifier, frame_results, player_confidence, calibrated_count


def _local_weights(weights: str, label: str, flag: str) -> str:
    """Require a local file for the Ultralytics loader to avoid implicit downloads."""
    path = Path(weights).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(
            f"{label} model weights not found: {path}. Pass a local file with {flag}."
        )
    return str(path)


def run_pipeline(
    video_path: str | Path,
    calibration_path: str | Path | None,
    output_path: str | Path,
    *,
    detector: Any | None = None,
    ball_detector: Any | None = None,
    detector_factory: Callable[[str], Any] = load_ultralytics_detector,
    config: PipelineConfig | None = None,
    config_path: str | Path | None = None,
    model_path: str | None = None,
    ball_model_path: str | None = None,
    tracker: str = DEFAULT_TRACKER,
    imgsz: int = DEFAULT_IMGSZ,
    conf: float | None = None,
    device: str = DEFAULT_DEVICE,
    frame_mask: FrameMask | None = None,
    pitch_margin_metres: float | None = None,
    ball_policy: str = BALL_POLICY_GROUND_MARGIN,
    min_player_trail_frames: int | None = None,
    max_frames: int | None = None,
    work_dir: str | Path | None = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
    resume: bool = False,
    summary_json: str | Path | None = None,
    write_calibration_video: bool = False,
    contract_version: int = 1,
    progress_every: int = 25,
    skip_repeated_frames: bool = False,
) -> PipelineSummary:
    """Execute the full CV pipeline and emit validated tracking JSON.

    ``calibration_path`` may be ``None`` only with the ``fixed_camera`` propagation method.
    With ``skip_repeated_frames`` (TA-246), a clip with frames repeated by rate conversion is
    processed without them: ``frame_id`` counts the kept frames at the content rate and a frame
    map beside the output gives the original ones. Any other clip gives the same result as without.
    """
    if max_frames is not None and (isinstance(max_frames, bool) or max_frames < 1):
        raise ValueError(f"max_frames must be a positive integer, got {max_frames!r}")
    if isinstance(batch_size, bool) or batch_size < 1:
        raise ValueError(f"batch_size must be a positive integer, got {batch_size!r}")
    if imgsz <= 0 or progress_every < 0:
        raise ValueError("imgsz must be positive and progress_every non-negative")
    if min_player_trail_frames is not None and (
        isinstance(min_player_trail_frames, bool) or min_player_trail_frames < 1
    ):
        raise ValueError("min_player_trail_frames must be a positive integer")

    cfg = config or FULL_PIPELINE_CONFIG
    mask = frame_mask or FrameMask()
    metadata = inspect_video(video_path)
    mask.validate(metadata.width, metadata.height)
    resolved_device = resolve_device(device)
    effective_conf = _effective_conf(cfg, conf)
    effective_margin = (
        cfg.pitch.margin_metres if pitch_margin_metres is None else float(pitch_margin_metres)
    )
    if not math.isfinite(effective_margin) or effective_margin < 0.0:
        raise ValueError(f"pitch_margin_metres must be finite and non-negative: {effective_margin}")
    effective_min_trail = (
        cfg.export.min_player_trail_frames
        if min_player_trail_frames is None
        else int(min_player_trail_frames)
    )

    person_weights = model_path or cfg.weights.person
    ball_weights = ball_model_path if ball_model_path is not None else cfg.weights.ball
    person_load_path, ball_load_path = person_weights, ball_weights
    if detector_factory is load_ultralytics_detector:
        if detector is None:
            person_load_path = _local_weights(person_weights, "Person", "--model")
        if ball_detector is None and ball_weights:
            ball_load_path = _local_weights(ball_weights, "Ball", "--ball-model")
    calib_source = (
        None if calibration_path is None else Path(calibration_path).expanduser().resolve()
    )
    if cfg.camera_motion.propagation_method == "fixed_camera" or calib_source is None:
        check_calibration_input(calib_source, cfg)
    resolved_tracker = _find_tracker_source(tracker)
    out_path, summary_path = _validate_io_paths(
        video_path=video_path,
        output_path=output_path,
        summary_json=summary_json,
        resolved_video_path=metadata.path,
        config_path=config_path,
        calibration_path=calib_source,
        model_path=model_path,
        ball_model_path=ball_model_path,
        config=cfg,
        tracker=tracker,
        resolved_tracker_path=resolved_tracker,
    )
    if calib_source is not None and calib_source.is_dir():
        for label, target in (("Output JSON", out_path), ("Summary JSON", summary_path)):
            if target is not None and target.is_relative_to(calib_source):
                raise ValueError(
                    f"{label} must not be inside calibration directory (read-only): {target}"
                )
    resolved_work_dir = (
        validate_work_dir(
            Path(work_dir),
            video_path=metadata.path,
            calibration_path=calib_source,
            output_path=out_path,
            summary_path=summary_path,
            config_path=Path(config_path) if config_path is not None else None,
        )
        if work_dir is not None
        else None
    )

    original_frames = (
        min(max_frames, metadata.reported_frame_count)
        if max_frames is not None
        else metadata.reported_frame_count
    )
    overall_start = time.perf_counter()
    frame_map: FrameMap | None = None
    repeated_report: dict[str, Any] | None = None
    if skip_repeated_frames:
        frame_map, found = detect_repeated_frames(
            metadata.path, metadata.fps, original_frames, mask
        )
        repeated_report = {
            "found": found,
            "skipped": 0 if frame_map is None else original_frames - len(frame_map.kept),
            "detection_seconds": round(time.perf_counter() - overall_start, 3),
        }
    # From here on, frames are numbered and timed as in the run.
    target_frames = original_frames if frame_map is None else len(frame_map.kept)
    fps = metadata.fps if frame_map is None else frame_map.content_fps
    tracker_source, tracker_yaml_text = _prepare_tracker_config(tracker, cfg, effective_conf, fps)
    video_hash = sha256_file(metadata.path)

    frame_records: list[dict[str, Any]] = []
    batches_sha256: str | None = None
    if resolved_work_dir is not None:
        checkpoint_meta = build_checkpoint_meta(
            video_sha256=video_hash,
            calibration_path=calib_source,
            target_frames=target_frames,
            batch_size=batch_size,
            tracker=tracker,
            tracker_source=tracker_source,
            imgsz=imgsz,
            effective_conf=effective_conf,
            person_model=person_load_path,
            ball_model=ball_load_path,
            frame_mask=mask,
            pitch_margin=effective_margin,
            ball_policy=ball_policy,
            config=cfg,
        )
        if frame_map is not None:
            checkpoint_meta["kept_frames"] = list(frame_map.kept)
        frame_records, batches_sha256 = prepare_work_dir(
            resolved_work_dir,
            checkpoint_meta,
            target_frames=target_frames,
            batch_size=batch_size,
            resume=resume,
        )
    resumed_frames = len(frame_records)

    model_load_start = time.perf_counter()
    person_det, ball_det = detector, ball_detector
    if resumed_frames < target_frames:
        if person_det is None:
            person_det = detector_factory(person_load_path)
        if ball_det is None and ball_load_path:
            ball_det = detector_factory(ball_load_path)
        if ball_det is not None:
            ball_class_ids(ball_det)
    model_load_seconds = time.perf_counter() - model_load_start

    # Stage 1: Per-frame camera calibration (TA-109).
    calib_start = time.perf_counter()
    write_progress(
        resolved_work_dir,
        stage="calibration",
        completed_frames=0,
        total_frames=target_frames,
        started_at=overall_start,
        resumed_frames=0,
    )
    calibration, calib_kind = resolve_calibration(
        calibration_path=calib_source,
        video_path=metadata.path,
        video_sha256=video_hash,
        config=cfg,
        frame_mask=mask,
        work_dir=resolved_work_dir,
        resume=resume,
        write_calibration_video=write_calibration_video,
        config_path=Path(config_path) if config_path is not None else None,
    )
    for frame_index in range(1, original_frames + 1):
        if frame_index not in calibration.matrices:
            raise ValueError(
                f"Calibration is missing frame {frame_index} (need 1..{original_frames})"
            )
    if frame_map is not None:
        calibration = frame_map.calibration(calibration)
    if resolved_work_dir is not None:
        check_resumed_calibration(resolved_work_dir, calibration, batches_sha256)
    # From the loaded data: the report file may have been replaced since it was read.
    if calib_kind.startswith("fixed_camera") or calibration.fixed_camera:
        calibration_method = "fixed_camera"
    elif calib_kind == "camera_calibration":
        calibration_method = "precomputed"
    else:
        calibration_method = cfg.camera_motion.propagation_method
    active_pitch_filter = PitchFilter(
        calibration,
        margin_metres=effective_margin,
        pitch_config=cfg.pitch,
        ball_policy=ball_policy,
    )
    active_pitch_filter.validate_resolution(metadata.width, metadata.height)
    calib_seconds = time.perf_counter() - calib_start

    # Stage 2: Detection, BoT-SORT tracking, dedicated ball, pitch filter, jersey features.
    track_start = time.perf_counter()
    if resumed_frames < target_frames:
        _run_tracking_batches(
            video_path=metadata.path,
            width=metadata.width,
            height=metadata.height,
            target_frames=target_frames,
            fps=fps,
            frame_records=frame_records,
            calibration=calibration,
            active_pitch_filter=active_pitch_filter,
            config=cfg,
            mask=mask,
            person_det=person_det,
            ball_det=ball_det,
            tracker=tracker,
            tracker_source=tracker_source,
            tracker_yaml_text=tracker_yaml_text,
            imgsz=imgsz,
            effective_conf=effective_conf,
            resolved_device=resolved_device,
            effective_margin=effective_margin,
            ball_policy=ball_policy,
            work_dir=resolved_work_dir,
            batch_size=batch_size,
            progress_every=progress_every,
            frame_map=frame_map,
        )
    track_seconds = model_load_seconds + time.perf_counter() - track_start

    # Stages 3-5: Team classification, export rules, JSON v1 export, validation.
    export_start = time.perf_counter()
    write_progress(
        resolved_work_dir,
        stage="export",
        completed_frames=target_frames,
        total_frames=target_frames,
        started_at=overall_start,
        resumed_frames=resumed_frames,
    )
    classifier, frame_results, player_confidence, calibrated_count = _classify_and_build_frames(
        frame_records, calibration, cfg
    )
    ruled_frames, rules_report = apply_export_rules(
        frame_results,
        frame_rate=fps,
        player_confidence=player_confidence,
        clamp_tolerance_metres=effective_margin,
        min_player_trail_frames=effective_min_trail,
        require_player_teams=True,
        max_ball_speed_kmh=cfg.export.max_ball_speed_kmh,
        stationary_ball_min_seconds=cfg.export.stationary_ball_min_seconds,
    )
    ball_frames = sum(
        any(entity.entity_type == "ball" for entity in frame.entities) for frame in ruled_frames
    )
    omitted_team_tracks = {
        discard.track_id
        for frame in ruled_frames
        for discard in frame.discarded
        if discard.reason == MISSING_TEAM
    }

    def before_replace(tracking_sha256: str) -> None:
        if calibration_method == "fixed_camera":
            mark_fixed_camera_content(out_path, tracking_sha256)
        if frame_map is not None:
            _atomic_write_json(
                frame_map_path(out_path, tracking_sha256),
                frame_map_payload(frame_map, tracking_sha256, video_hash),
                compact=True,
            )

    export_summary = export_tracking_json(
        contract_version=contract_version,
        output_path=out_path,
        video_name=metadata.path.name,
        frame_rate=fps,
        resolution=(metadata.width, metadata.height),
        frames=(frame.to_frame_observation() for frame in ruled_frames),
        clamp_tolerance_metres=effective_margin,
        expected_total_frames=len(ruled_frames),
        max_ball_speed_kmh=cfg.export.max_ball_speed_kmh,
        before_replace=before_replace,
    )
    validation: ValidationReport = validate_file(
        out_path, max_ball_speed_kmh=cfg.export.max_ball_speed_kmh
    )
    if not validation.is_valid:
        details = "; ".join(issue.format() for issue in validation.errors[:5])
        raise ExportContractError(f"Exported JSON failed contract validation: {details}")
    write_run_record(out_path, calibration_method, export_summary.sha256)

    if repeated_report is not None and frame_map is not None:
        repeated_report.update(
            original_fps=metadata.fps,
            content_fps=frame_map.content_fps,
            max_time_error_seconds=round(frame_map.max_time_error_seconds, 3),
            frame_map=str(frame_map_path(out_path, export_summary.sha256)),
        )

    export_seconds = time.perf_counter() - export_start
    elapsed_seconds = time.perf_counter() - overall_start
    summary = PipelineSummary(
        video_path=str(metadata.path),
        output_path=str(out_path),
        calibration_source="fixed_camera" if calib_source is None else str(calib_source),
        calibration_kind=calib_kind,
        device=resolved_device,
        tracker=tracker,
        person_model=person_weights,
        ball_model=ball_weights,
        total_frames=len(ruled_frames),
        resumed_frames=resumed_frames,
        calibrated_frames=calibrated_count,
        uncalibrated_frames=len(ruled_frames) - calibrated_count,
        ball_frames=ball_frames,
        team_fitted=classifier.is_fitted,
        team_fit_warning=classifier.fit_warning,
        team_omitted_tracks=len(omitted_team_tracks),
        team_centroids=classifier.centroids,
        export_rules=rules_report,
        export_summary=export_summary,
        validation_valid=validation.is_valid,
        validation_errors=len(validation.errors),
        validation_warnings=len(validation.warnings),
        validation_metrics=validation.metrics,
        elapsed_seconds=elapsed_seconds,
        calibration_seconds=calib_seconds,
        tracking_seconds=track_seconds,
        export_seconds=export_seconds,
        lifecycle=summarize_lifecycle(
            frame_records,
            fps=fps,
            limit=cfg.tracking.lost_frames(fps),
            configured_seconds=(
                2.0
                if cfg.tracking.max_lost_seconds is None and cfg.tracking.max_lost_frames is None
                else cfg.tracking.max_lost_seconds
            ),
            configured_frames=cfg.tracking.max_lost_frames,
            exported={
                "player": len(rules_report.player_ids),
                "referee": len(rules_report.referee_ids),
            },
        ),
        repeated_frames=repeated_report,
    )
    if summary_path is not None:
        _write_json_atomic(summary_path, summary.to_dict())
    write_progress(
        resolved_work_dir,
        stage="completed",
        completed_frames=target_frames,
        total_frames=target_frames,
        started_at=overall_start,
        resumed_frames=resumed_frames,
    )
    return summary
