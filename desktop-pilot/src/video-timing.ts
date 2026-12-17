import type { TrackingTiming } from './library.ts'

export function segmentTiming(timing?: TrackingTiming) {
  if (!timing) return
  const { fps, firstFrame, lastFrame } = timing
  if (fps == null || !Number.isFinite(fps) || fps <= 0 ||
      firstFrame == null || lastFrame == null || firstFrame < 1 || lastFrame < firstFrame) return
  return { start: (firstFrame - 1) / fps, duration: (lastFrame - firstFrame + 1) / fps }
}

export function switchTime(position: number, offset: number, duration: number) {
  return Math.max(0, Math.min(position + offset, Number.isFinite(duration) ? duration : Infinity))
}
