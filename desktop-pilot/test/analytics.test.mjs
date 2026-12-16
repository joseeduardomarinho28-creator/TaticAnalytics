import assert from 'node:assert/strict'
import test from 'node:test'
import { loadPlayers, occupiedZones, query, rankPlayers } from '../src/analytics.ts'
import { copy } from '../src/copy.ts'

const player = (id, totalDistance, maxSpeedKmh) => ({
  id, totalDistance, maxSpeedKmh, type: 'player', team_id: null, frame_count: 10,
})

test('ranking sorts by distance or speed, uses ID to break ties and preserves the input', () => {
  const players = [player(8, 100, null), player(5, 70, 12), player(2, 100, 10), player(3, 7, 0)]
  assert.deepEqual(rankPlayers(players, 'distance').map(p => p.id), [2, 8, 5, 3])
  assert.deepEqual(rankPlayers(players, 'speed').map(p => p.id), [5, 2, 3, 8])
  assert.deepEqual(players.map(p => p.id), [8, 5, 2, 3])
})

test('zone table uses one-based rectangular coordinates and orders by time', () => {
  assert.deepEqual(occupiedZones({ rows: 2, cols: 3, grid: [[0, 0.5, 0], [1.25, 0, 0.1]] }), [
    { row: 2, col: 1, seconds: 1.25 },
    { row: 1, col: 2, seconds: 0.5 },
    { row: 2, col: 3, seconds: 0.1 },
  ])
  assert.deepEqual(occupiedZones({ rows: 1, cols: 1, grid: [[0]] }), [])
})

test('Portuguese and English define the same copy keys', () => {
  assert.deepEqual(Object.keys(copy.en).sort(), Object.keys(copy['pt-BR']).sort())
})

test('player listing excludes other tracked entities regardless of player type casing', async t => {
  const entries = [
    { id: 0, type: 'ball' },
    { id: 5, type: 'PLAYER' },
    { id: 9, type: 'referee' },
    { id: 12, type: 'player' },
  ]
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json(entries))
  assert.deepEqual(await loadPlayers(), [entries[1], entries[3]])
  assert.equal(fetch.mock.calls[0].arguments[0], '/api/v1/analytics/players')
})

test('failed queries propagate HTTP and transport errors', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => new Response(null, { status: 503 }))
  await assert.rejects(query('stats', 5), { message: 'HTTP 503' })
  assert.equal(fetch.mock.calls[0].arguments[0], '/api/v1/analytics/player/5/stats')

  const offline = new TypeError('fetch failed')
  fetch.mock.mockImplementationOnce(async () => { throw offline })
  await assert.rejects(query('heatmap', 5), offline)
})
