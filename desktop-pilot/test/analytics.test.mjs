import assert from 'node:assert/strict'
import test from 'node:test'
import { occupiedZones, rankPlayers } from '../src/analytics.ts'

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
