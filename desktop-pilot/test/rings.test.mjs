import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createProjector, invert, markerPath, ringPath } from '../src/ring-projection.ts'
import { FrameWindows, frameForCurrentTime, frameForMediaTime, presentedFrame, readCalibration, readFrames, ringCopy,
  ringReason, windowStart } from '../src/ring-data.ts'

// Synthetic camera 25 m behind the touchline, 22 m high, f = 1100 px, 1280x720. Expected pixels were
// produced by cv_pipeline/src/camera_motion.py (cv2.perspectiveTransform + Lens.distort, OpenCV 5.1.0).
const MATRIX = [
  [0.0009340399381658712, 0.00206953642384106, -0.4322226465188727],
  [-0.0, -0.0013323872595395788, 1.0],
  [0.0, 3.941974140649637e-05, 0.0031535793125197094],
]
const VECTORS = {
  '0': [
    [[52.5, 34], [639.9999999999994, 334.04129793510305]],
    [[30, 10], [31.402607412881366, 560.913242009132]],
    [[75, 60], [924.1851364106155, 219.27505330490396]],
    [[40, 0], [201.8578929106542, 750.5325443786975]],
    [[0, 68], [29.011262058904435, 195.75638506876226]],
  ],
  '-0.08': [
    [[52.5, 34], [639.9999999999994, 334.03788010482657]],
    [[30, 10], [-35.300477605589776, 582.9336009957233]],
    [[75, 60], [930.1242988604636, 216.33405389260267]],
    [[40, 0], [164.07617877354915, 784.2088076599698]],
    [[0, 68], [-35.556560859184174, 178.399514171202]],
  ],
  '0.1': [
    [[52.5, 34], [639.9999999999994, 334.04556642952144]],
    [[30, 10], [79.1635998027242, 545.146142216237]],
    [[75, 60], [917.6763561404794, 222.49812038059216]],
    [[40, 0], [231.68242069000132, 723.9488206733051]],
    [[0, 68], [75.98135248861445, 208.38270199862757]],
  ],
}
// (53.5, 34), (52.5, 35), (51.5, 34) and (52.5, 33) with k1 = 0, from the same Python functions.
const CARDINAL = [[657.4739860998461, 334.04129793510305], [639.9999999999994, 328.0232558139533],
  [622.5260139001531, 334.04129793510305], [639.9999999999995, 340.2395209580837]]
const camera = k1 => ({ width: 1280, height: 720, k1: Number(k1) })

test('projects pitch metres like the Python reference', () => {
  for (const [k1, vectors] of Object.entries(VECTORS)) {
    const project = createProjector(MATRIX, camera(k1))
    for (const [[x, y], expected] of vectors) {
      const pixel = project(x, y)
      assert.ok(Math.hypot(pixel[0] - expected[0], pixel[1] - expected[1]) < 1e-6, `${k1} ${x},${y}: ${pixel}`)
    }
  }
})

test('rejects points behind the camera, outside the lens range and degenerate matrices', () => {
  const project = createProjector(MATRIX, camera(-0.08))
  assert.equal(project(52.5, -60), null) // behind the camera
  assert.equal(project(105, 0), null) // farther than one image width from the centre
  assert.equal(createProjector([[1, 0, 0], [2, 0, 0], [0, 0, 1]], camera(0)), null)
  assert.equal(invert([[0, 0, 0], [0, 0, 0], [0, 0, 0]]), null)
  assert.equal(createProjector(MATRIX.map(row => row.map(() => Number.NaN)), camera(0)), null)
  // The sign of the whole matrix is arbitrary in a homography.
  const negated = createProjector(MATRIX.map(row => row.map(value => -value)), camera(0))
  assert.ok(Math.abs(negated(30, 10)[0] - 31.402607412881366) < 1e-6)
})

test('the ring is a circle of exactly 1 m on the ground', () => {
  const project = createProjector(MATRIX, camera(0))
  const points = ringPath(project, camera(0), 52.5, 34).slice(1, -1).split('L').map(pair => pair.split(' ').map(Number))
  // East, north, west and south of (52.5, 34) at 1 m, from the Python reference.
  const cardinal = [[0, CARDINAL[0]], [12, CARDINAL[1]], [24, CARDINAL[2]], [36, CARDINAL[3]]]
  for (const [index, expected] of cardinal) {
    assert.ok(Math.hypot(points[index][0] - expected[0], points[index][1] - expected[1]) <= 0.01,
      `${index}: ${points[index]}`)
  }
})

test('trusts a presented time only on the constant-rate grid', () => {
  assert.equal(presentedFrame(0, 25), 1)
  assert.equal(presentedFrame(2, 25), 51)
  assert.equal(presentedFrame(0.0400001, 25), 2)
  assert.equal(presentedFrame(0.06, 25), undefined)
  assert.equal(presentedFrame(-1, 25), undefined)
})

test('a ring is a perspective ellipse, dropped when it cannot be seen', () => {
  const project = createProjector(MATRIX, camera(0))
  const path = ringPath(project, camera(0), 52.5, 34)
  const points = path.slice(1, -1).split('L').map(pair => pair.split(' ').map(Number))
  assert.equal(points.length, 48)
  const span = axis => Math.max(...points.map(p => p[axis])) - Math.min(...points.map(p => p[axis]))
  assert.ok(span(0) > span(1) * 1.5 && span(1) > 0, `${span(0)} x ${span(1)}`)
  assert.equal(ringPath(project, camera(0), 52.5, -60), null) // behind the camera
  assert.equal(ringPath(project, camera(0), 40, -3), null) // entirely below the image
  assert.ok(ringPath(project, camera(0), 30, 10))
  // The selection marker sits above the ring, and is dropped with it behind the camera.
  const top = Math.min(...points.map(p => p[1]))
  const marker = markerPath(project, 52.5, 34).slice(1, -1).split('L').map(pair => Number(pair.split(' ')[1]))
  assert.ok(marker.length === 3 && Math.max(...marker) < top, `${marker} ${top}`)
  assert.equal(markerPath(project, 52.5, -60), null)
})

test('maps video time to the 1-based frame index at the edges', () => {
  assert.equal(frameForMediaTime(0, 25), 1)
  assert.equal(frameForMediaTime(1 / 25, 25), 2)
  assert.equal(frameForMediaTime(1001 / 30000, 30000 / 1001), 2)
  assert.equal(frameForMediaTime(299 / 25, 25), 300)
  assert.equal(frameForCurrentTime(0, 25), 1)
  assert.equal(frameForCurrentTime(0.039, 25), 1)
  assert.equal(frameForCurrentTime(0.04, 25), 2)
  assert.equal(frameForCurrentTime(0.11999999999, 25), 4)
  assert.equal(frameForCurrentTime(0.06, 25), 2)
  for (const bad of [-1, Number.NaN, Infinity]) assert.equal(frameForMediaTime(bad, 25), undefined)
  assert.equal(frameForCurrentTime(1, 0), undefined)
  assert.equal(windowStart(1), 1)
  assert.equal(windowStart(300), 1)
  assert.equal(windowStart(301), 301)
})

const response = (patch = {}) => ({
  status: 'available', videoVerified: true, timelineVerified: true,
  calibration: {
    schema_version: 1, video_sha256: 'a'.repeat(64),
    video: { width: 1280, height: 720, fps: 25, frame_count: 2 }, lens: { width: 1280, height: 720, k1: 0 },
    frames: [{ frame_index: 1, matrix_undistorted_pixel_to_metre: MATRIX },
      { frame_index: 2, matrix_undistorted_pixel_to_metre: null }],
    ...patch,
  },
})

test('validates the calibration payload and leaves uncalibrated frames out', () => {
  const state = readCalibration(response())
  assert.equal(state.status, 'available')
  assert.deepEqual([...state.calibration.matrices.keys()], [1])
  for (const patch of [{ schema_version: 2 }, { lens: { width: 1280, height: 720, k1: 9 } },
    { lens: { width: 640, height: 720, k1: 0 } },
    { frames: [{ frame_index: 1, matrix_undistorted_pixel_to_metre: [[1, 2, 'x']] }] },
    { frames: [{ frame_index: 0, matrix_undistorted_pixel_to_metre: null }] }]) {
    assert.deepEqual(readCalibration(response(patch)), { status: 'disabled', reason: 'invalidCalibration' })
  }
  assert.equal(readCalibration(null).status, 'disabled')
  for (const calibration of [undefined, null, 'x']) {
    assert.deepEqual(readCalibration({ status: 'available', videoVerified: true, calibration }),
      { status: 'disabled', reason: 'invalidCalibration' })
  }
})

test('draws only on a verified original with matching size and frame rate, with a reason otherwise', () => {
  const state = readCalibration(response())
  const good = { variant: 'original', state, size: { width: 1280, height: 720 }, fps: 25 }
  assert.equal(ringReason(good), null)
  const disabled = reason => ({ ...good, state: { status: 'disabled', reason } })
  for (const [input, expected] of [
    [{ ...good, variant: 'annotated' }, 'annotated'],
    [{ ...good, state: { status: 'loading' } }, 'loading'],
    [{ ...good, state: { ...state, verified: false } }, 'notOriginal'],
    [{ ...good, state: { ...state, timeline: false } }, 'timeline'],
    [disabled('toString'), 'invalid'],
    [{ ...good, size: undefined }, 'loading'],
    [{ ...good, size: { width: 1920, height: 1080 } }, 'sizeMismatch'],
    [{ ...good, fps: 30 }, 'fpsMismatch'],
    [{ ...good, fps: null }, 'fpsMismatch'],
    [disabled('missingCalibration'), 'noCalibration'],
    [disabled('unknownMatch'), 'noCalibration'],
    [disabled('videoUnavailable'), 'notOriginal'],
    [disabled('videoMismatch'), 'videoMismatch'],
    [disabled('calibrationTooLarge'), 'tooLarge'],
    [disabled('frameMismatch'), 'invalid'],
    [disabled('invalidMatrix'), 'invalid'],
    [disabled('readFailed'), 'failed'],
  ]) {
    assert.equal(ringReason(input), expected)
    for (const language of ['pt-BR', 'en']) assert.ok(ringCopy[language].reasons[expected])
  }
})

test('both languages cover the same copy, including the re-import advice', () => {
  const [pt, en] = [ringCopy['pt-BR'], ringCopy.en]
  assert.deepEqual(Object.keys(pt), Object.keys(en))
  assert.deepEqual(Object.keys(pt.reasons), Object.keys(en.reasons))
  assert.match(pt.reasons.noCalibration, /existir, exclua a partida e importe de novo/)
  assert.match(en.reasons.noCalibration, /existed, delete and import the match again/)
  assert.equal(pt.team('Azul', true), 'Azul: anel tracejado')
  assert.equal(en.team('Blue', false), 'Blue: solid ring')
})

test('keeps only players with usable positions inside the requested window', () => {
  const player = { id: 7, type: 'player', team_id: 2, x: 1, y: 2 }
  const frames = readFrames({ frames: [
    { frame_id: 1, entities: [player, { ...player, type: 'ball' }, { ...player, x: null },
      { ...player, y: 1e9 }, { ...player, id: -1 }, { ...player, id: 8, team_id: 5 }] },
    { frame_id: 999, entities: [player] },
  ] }, 1, 300)
  assert.deepEqual([...frames], [[1, [{ id: 7, x: 1, y: 2, teamId: 2 }, { id: 8, x: 1, y: 2, teamId: null }]]])
  assert.throws(() => readFrames({ frames: 'no' }, 1, 300))
  assert.throws(() => readFrames({ frames: Array(301).fill({}) }, 1, 300))
})

function harness() {
  const requests = []
  let changes = 0
  const windows = new FrameWindows((from, to, signal) => new Promise((resolve, reject) => {
    requests.push({ from, to, signal, resolve, reject })
  }), () => changes++)
  return { windows, requests, changes: () => changes }
}
const settled = () => new Promise(resolve => setImmediate(resolve))
const one = frame => new Map([[frame, []]])

test('fetches the current window and the one right after it', async () => {
  const { windows, requests } = harness()
  windows.update(1)
  assert.deepEqual(requests.map(r => [r.from, r.to]), [[1, 300], [301, 600]])
  windows.update(152)
  assert.equal(requests.length, 2)
  requests[0].resolve(one(152))
  await settled()
  assert.deepEqual(windows.players(152), [])
  assert.equal(windows.players(301), undefined)
  windows.update(301)
  assert.deepEqual(requests.map(r => r.from), [1, 301, 601])
})

test('cancels stale requests, ignores their results and bounds unfinished ones', async () => {
  const { windows, requests, changes } = harness()
  windows.update(1)
  windows.update(3001)
  assert.deepEqual(requests.map(r => r.signal.aborted), [true, true, false])
  windows.update(9001)
  assert.equal(requests.length, 3) // no pile-up while scrubbing
  requests[0].resolve(one(1))
  await settled()
  assert.equal(windows.players(1), undefined)
  assert.equal(changes(), 0)
  assert.deepEqual(requests.map(r => r.from), [1, 301, 3001, 9001])
})

test('a failed window is retried only when asked, and disposal silences late results', async () => {
  const { windows, requests, changes } = harness()
  windows.update(1)
  requests[0].reject(new Error('offline'))
  requests[1].resolve(new Map())
  await settled()
  assert.equal(windows.failed(1), true)
  windows.update(2)
  assert.equal(requests.length, 2)
  windows.retry()
  assert.equal(requests.length, 3)
  windows.dispose()
  assert.equal(requests[2].signal.aborted, true)
  const before = changes()
  requests[2].resolve(one(2))
  await settled()
  assert.equal(changes(), before)
  assert.equal(windows.players(2), undefined)
})
