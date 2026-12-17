import test from 'node:test'
import assert from 'node:assert/strict'
import { playbackClock, segmentTiming, switchTime } from '../src/video-timing.ts'

test('formats playback time for short and full-match clips', () => {
  assert.equal(playbackClock(0), '00:00')
  assert.equal(playbackClock(37.9), '00:37')
  assert.equal(playbackClock(5403), '1:30:03')
  assert.equal(playbackClock(NaN), '00:00')
})

test('uses one-based frame IDs and includes gaps and the final frame', () => {
  assert.deepEqual(segmentTiming({ fps: 25, firstFrame: 51, lastFrame: 100 }), { start: 2, duration: 2 })
  assert.equal(segmentTiming({ fps: null, firstFrame: 1, lastFrame: 10 }), undefined)
})

test('switches at the same segment-relative position, bounded by video duration', () => {
  assert.equal(switchTime(14 - 10, 2, 20), 6)
  assert.equal(switchTime(-3, 2, 20), 0)
  assert.equal(switchTime(22, 2, 20), 20)
})
