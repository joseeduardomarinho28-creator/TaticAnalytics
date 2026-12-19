import assert from 'node:assert/strict'
import test from 'node:test'
import { copy } from '../src/copy.ts'
import {
  buildPlayerCardMetrics,
  createPlayerCardLoader,
  formatAccelerationValue,
  formatCountValue,
  formatDistanceValue,
  formatPossessionValue,
  formatSpeedValue,
  hasAnyCardData,
} from '../src/player-card-model.ts'

const labelsFor = language => ({
  distance: copy[language].distance,
  speed: copy[language].speed,
  possession: copy[language].timeOnBall,
  sprints: copy[language].sprints,
  highIntensityDistance: copy[language].highIntensityDistance,
  maxAcceleration: copy[language].maxAcceleration,
  maxDeceleration: copy[language].maxDeceleration,
  accelerationCount: copy[language].accelerationCount,
  decelerationCount: copy[language].decelerationCount,
  unavailable: copy[language].unavailable,
})

test('formats distance, speed, acceleration, counts and possession with localized decimals', () => {
  assert.equal(formatDistanceValue(452.35, 'pt-BR', 'Indisponível'), '452,35 m')
  assert.equal(formatDistanceValue(452.35, 'en', 'Unavailable'), '452.35 m')
  assert.equal(formatDistanceValue(1250, 'pt-BR', 'Indisponível'), '1,25 km')
  assert.equal(formatDistanceValue(1250, 'en', 'Unavailable'), '1.25 km')

  assert.equal(formatSpeedValue(28.45, 'pt-BR', 'Indisponível'), '28,45 km/h')
  assert.equal(formatSpeedValue(28.45, 'en', 'Unavailable'), '28.45 km/h')

  assert.equal(formatAccelerationValue(3.75, 'pt-BR', 'Indisponível'), '3,75 m/s²')
  assert.equal(formatAccelerationValue(3.75, 'en', 'Unavailable'), '3.75 m/s²')

  assert.equal(formatCountValue(4, 'pt-BR', 'Indisponível'), '4')
  assert.equal(formatCountValue(0, 'en', 'Unavailable'), '0')

  assert.equal(formatPossessionValue(12.4, 'pt-BR', 'Indisponível'), '00:12,4')
  assert.equal(formatPossessionValue(12.4, 'en', 'Unavailable'), '00:12.4')
})

test('treats missing, null, non-finite and negative metrics as unavailable while preserving genuine zero', () => {
  for (const invalid of [null, undefined, Number.NaN, Number.POSITIVE_INFINITY, -1]) {
    assert.equal(formatDistanceValue(invalid, 'pt-BR', 'Indisponível'), 'Indisponível')
    assert.equal(formatSpeedValue(invalid, 'en', 'Unavailable'), 'Unavailable')
    assert.equal(formatAccelerationValue(invalid, 'pt-BR', 'Indisponível'), 'Indisponível')
    assert.equal(formatCountValue(invalid, 'en', 'Unavailable'), 'Unavailable')
    assert.equal(formatPossessionValue(invalid, 'pt-BR', 'Indisponível'), 'Indisponível')
  }
  assert.equal(formatCountValue(1.5, 'en', 'Unavailable'), 'Unavailable')

  assert.equal(formatDistanceValue(0, 'pt-BR', 'Indisponível'), '0 m')
  assert.equal(formatSpeedValue(0, 'en', 'Unavailable'), '0 km/h')
  assert.equal(formatAccelerationValue(0, 'pt-BR', 'Indisponível'), '0 m/s²')
  assert.equal(formatCountValue(0, 'pt-BR', 'Indisponível'), '0')
  assert.equal(formatPossessionValue(0, 'pt-BR', 'Indisponível'), '00:00,0')
  assert.equal(formatPossessionValue(0, 'en', 'Unavailable'), '00:00.0')
})

test('builds core and intensity cards and handles older payloads missing optional fields', () => {
  const legacyStats = { totalDistance: 840.5, maxSpeedKmh: null }
  const metrics = buildPlayerCardMetrics(legacyStats, null, 'pt-BR', labelsFor('pt-BR'))
  assert.deepEqual(
    metrics.map(item => [item.id, item.group, item.available, item.value]),
    [
      ['distance', 'core', true, '840,5 m'],
      ['speed', 'core', false, 'Indisponível'],
      ['possession', 'core', false, 'Indisponível'],
      ['sprints', 'intensity', false, 'Indisponível'],
      ['highIntensityDistance', 'intensity', false, 'Indisponível'],
      ['maxAcceleration', 'intensity', false, 'Indisponível'],
      ['maxDeceleration', 'intensity', false, 'Indisponível'],
      ['accelerationCount', 'intensity', false, 'Indisponível'],
      ['decelerationCount', 'intensity', false, 'Indisponível'],
    ],
  )
  assert.equal(hasAnyCardData(metrics, null), true)
})

test('detects empty player card state only when all metrics are unavailable and heatmap has no time', () => {
  const emptyMetrics = buildPlayerCardMetrics(null, null, 'en', labelsFor('en'))
  assert.equal(hasAnyCardData(emptyMetrics, null), false)
  assert.equal(hasAnyCardData(emptyMetrics, { rows: 2, cols: 2, grid: [[0, 0], [0, 0]] }), false)
  assert.equal(hasAnyCardData(emptyMetrics, { rows: 2, cols: 2, grid: [[0, 0.5], [0, 0]] }), true)
})

test('reuses cached stats or possession without fetching the same endpoint twice', async () => {
  const calls = []
  const loader = createPlayerCardLoader({
    fetchStats: async id => {
      calls.push(`stats:${id}`)
      return { totalDistance: 100, maxSpeedKmh: 20 }
    },
    fetchHeatmap: async id => {
      calls.push(`heatmap:${id}`)
      return { rows: 1, cols: 1, grid: [[1]] }
    },
    fetchPossession: async () => {
      calls.push('possession')
      return [{ id: 7, seconds: 3.5 }]
    },
  })

  const result = await loader.load(7, undefined, {
    stats: { totalDistance: 250, maxSpeedKmh: 24.5, sprintCount: 2 },
    possessionSeconds: 4.2,
  })
  assert.equal(result.stale, false)
  if (!result.stale) {
    assert.equal(result.data.stats?.totalDistance, 250)
    assert.equal(result.data.possessionSeconds, 4.2)
  }
  assert.deepEqual(calls, ['heatmap:7'])
})

test('ignores stale responses and stale errors when switching players quickly', async () => {
  const deferred = {}
  const makeDeferred = key =>
    new Promise((resolve, reject) => {
      deferred[key] = { resolve, reject }
    })

  const loader = createPlayerCardLoader({
    fetchStats: id => makeDeferred(`stats:${id}`),
    fetchHeatmap: async () => ({ rows: 1, cols: 1, grid: [[0.5]] }),
    fetchPossession: async () => [{ id: 1, seconds: 1 }, { id: 2, seconds: 2 }],
  })

  const first = loader.load(1)
  const second = loader.load(2)

  deferred['stats:2'].resolve({ totalDistance: 200, maxSpeedKmh: 25 })
  const secondResult = await second
  assert.equal(secondResult.stale, false)
  if (!secondResult.stale) {
    assert.equal(secondResult.data.stats?.totalDistance, 200)
  }

  deferred['stats:1'].resolve({ totalDistance: 100, maxSpeedKmh: 15 })
  assert.deepEqual(await first, { stale: true })

  const third = loader.load(3)
  loader.cancel()
  deferred['stats:3'].reject(new Error('late network error'))
  assert.deepEqual(await third, { stale: true })
})
