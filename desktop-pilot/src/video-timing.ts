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

export function playbackClock(seconds: number) {
  const whole = Number.isFinite(seconds) ? Math.max(0, Math.floor(seconds)) : 0
  const pad = (value: number) => String(value).padStart(2, '0')
  const minutes = Math.floor(whole / 60)
  const time = `${pad(minutes % 60)}:${pad(whole % 60)}`
  return minutes >= 60 ? `${Math.floor(minutes / 60)}:${time}` : time
}
