import assert from 'node:assert/strict'
import test from 'node:test'
import { loadPlayerPossession, loadTeamPossession, loadBallInPlay, parsePossessionRadius,
  possessionDuration, possessionRows, loadPlayers, occupiedZones, query, rankPlayers,
  distancePosition, filterPlayers, loadProfileRanking, teamPossessionSides } from '../src/analytics.ts'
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

test('profile uses competition ranking among measured distances only', () => {
  const players = [100, 100, 70, 0, NaN].map((distance, id) => player(id, distance, null))
  assert.deepEqual(distancePosition(players, 100), { position: 1, total: 3 })
  assert.deepEqual(distancePosition(players, 70), { position: 3, total: 3 })
  assert.deepEqual(distancePosition(players, 0), { position: undefined, total: 3 })
  assert.deepEqual(distancePosition(players, undefined), { position: undefined, total: 3 })
})

test('player search accepts IDs and localized labels without changing the source list', () => {
  const players = [player(2, 0, null), player(12, 0, null), player(3, 0, null)]
  assert.deepEqual(filterPlayers(players, ' 2 ', 'Jogador').map(p => p.id), [2, 12])
  assert.deepEqual(filterPlayers(players, ' JoGaDoR 12 ', 'Jogador').map(p => p.id), [12])
  assert.deepEqual(filterPlayers(players, 'player 3', 'Player').map(p => p.id), [3])
  assert.deepEqual(filterPlayers(players, '99', 'Player'), [])
  assert.deepEqual(filterPlayers(players, '', 'Player'), players)
})

test('profile ranking scopes requests to the match, skips single-frame players and keeps partial results', async t => {
  const requests = []
  t.mock.method(globalThis, 'fetch', async url => {
    requests.push(url)
    return url.includes('/2/') ? new Response(null, { status: 500 })
      : Response.json({ totalDistance: 100, maxSpeedKmh: null })
  })
  const players = [player(2, 0, null), player(12, 0, null), { ...player(3, 0, null), frame_count: 1 }]
  const result = await loadProfileRanking(players, 'imported')
  assert.deepEqual(requests, [
    '/api/v1/analytics/player/2/stats?matchId=imported',
    '/api/v1/analytics/player/12/stats?matchId=imported',
  ])
  assert.deepEqual([...result.entries.keys()], [12])
  assert.equal(result.failed, true)
  await assert.rejects(loadProfileRanking(players.slice(0, 1), 'imported'))
})

test('profile possession preserves a reported zero and omits unreported players', async t => {
  t.mock.method(globalThis, 'fetch', async url => {
    assert.equal(url, '/api/v1/analytics/possession/players?matchId=imported')
    return Response.json({ 2: 0 })
  })
  assert.deepEqual(await loadPlayerPossession('imported', undefined, true), [{ id: 2, seconds: 0, share: 0 }])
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

test('possession uses attributed seconds, ignores other teams for comparison and preserves missing IDs', () => {
  assert.deepEqual(possessionRows({ 4: 40, 2: 2, 1: 6 }, true), [
    { id: 1, seconds: 6, share: 0.75 }, { id: 2, seconds: 2, share: 0.25 },
  ])
  assert.deepEqual(possessionRows({ 2: 5 }, true), [{ id: 2, seconds: 5, share: 1 }])
  assert.deepEqual(possessionRows({ 9: 7, 8: 7, 4: 1 }).map(row => row.id), [8, 9, 4])
  for (const map of [{}, { 1: 0 }, { 4: 6 }]) assert.deepEqual(possessionRows(map, true), [])
  for (const map of [null, [], { 1: null }, { 2: -1 }, { invalid: 2 }]) {
    assert.throws(() => possessionRows(map))
  }
})

test('possession places the home team first and keeps team values and segment shares attached to their IDs', () => {
  const rows = possessionRows({ 1: 2, 2: 6 }, true)
  const sides = teamPossessionSides(rows, 2)
  assert.deepEqual(sides.map(({ id, row, percentage }) => [id, row.seconds, row.share, percentage]),
    [[2, 6, 0.75, 75], [1, 2, 0.25, 25]])
  for (const homeTeamId of [1, null, undefined]) {
    assert.deepEqual(teamPossessionSides(rows, homeTeamId).map(side => side.id), [1, 2])
  }
  assert.deepEqual(teamPossessionSides(possessionRows({ 1: 5 }, true), 2).map(side => side.row?.share ?? 0), [0, 1])
})

test('possession durations share one localized format with a tenth-second bound', () => {
  assert.equal(possessionDuration(0.467, 'pt-BR'), '00:00,5')
  assert.equal(possessionDuration(0.467, 'en'), '00:00.5')
  assert.equal(possessionDuration(0, 'en'), '00:00.0')
  assert.equal(possessionDuration(0.0001, 'en'), '<00:00.1')
  assert.equal(possessionDuration(0.099, 'pt-BR'), '<00:00,1')
  assert.equal(possessionDuration(0.1, 'pt-BR'), '00:00,1')
  assert.equal(possessionDuration(59.96, 'en'), '01:00.0')
  assert.equal(possessionDuration(3599.94, 'en'), '59:59.9')
  assert.equal(possessionDuration(3599.96, 'en'), '01:00:00.0')
  assert.equal(possessionDuration(3662.125, 'pt-BR'), '01:01:02,1')

  const rows = possessionRows({ 1: 0.46, 2: 0.54 }, true)
  assert.deepEqual(rows.map(row => possessionDuration(row.seconds, 'en')), ['00:00.5', '00:00.5'])
  assert.deepEqual(rows.map(row => row.share), [0.46, 0.54])
})

test('browser uses the two Spring possession routes and rejects malformed data', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ 1: 2 }))
  await loadTeamPossession()
  await loadPlayerPossession()
  assert.deepEqual(fetch.mock.calls.map(call => call.arguments[0]), [
    '/api/v1/analytics/possession/teams', '/api/v1/analytics/possession/players',
  ])
  fetch.mock.mockImplementationOnce(async () => Response.json({ 1: null }))
  await assert.rejects(loadTeamPossession(), /Invalid possession entry/)
})

test('possession radius accepts the JavaFX decimal syntax and exclusive bounds', () => {
  assert.equal(parsePossessionRadius('   '), undefined)
  for (const [input, radius] of [[' 2,75 ', 2.75], ['2.75', 2.75], [',5', 0.5], ['2.', 2], ['49.999', 49.999]]) {
    assert.equal(parsePossessionRadius(input), radius)
  }
  for (const input of ['0', '50', '-1', 'Infinity', 'NaN', '1e1', '0x2', '1,2.3', '+2']) {
    assert.throws(() => parsePossessionRadius(input), /Invalid possession radius/)
  }
})

test('both possession queries carry the active match and applied radius', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ 1: 2 }))
  await loadTeamPossession('game/1', 2.75)
  await loadPlayerPossession('game/1', 2.75)
  await loadPlayerPossession('game/1', parsePossessionRadius(''))
  assert.deepEqual(fetch.mock.calls.map(call => call.arguments[0]), [
    '/api/v1/analytics/possession/teams?matchId=game%2F1&radius=2.75',
    '/api/v1/analytics/possession/players?matchId=game%2F1&radius=2.75',
    '/api/v1/analytics/possession/players?matchId=game%2F1',
  ])
})

test('ball-in-play time belongs to the active match and accepts a genuine zero', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ ballInPlaySeconds: 0 }))
  assert.equal(await loadBallInPlay('match-1'), 0)
  assert.equal(fetch.mock.calls[0].arguments[0], '/api/v1/analytics/ball-in-play?matchId=match-1')
  for (const payload of [null, {}, { ballInPlaySeconds: -1 }, { ballInPlaySeconds: '0' }]) {
    fetch.mock.mockImplementationOnce(async () => Response.json(payload))
    await assert.rejects(loadBallInPlay(), /Invalid ball-in-play time/)
  }
})
