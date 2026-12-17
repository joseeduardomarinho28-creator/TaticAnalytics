import assert from 'node:assert/strict'
import test from 'node:test'
import { cleanMetadata, deleteEntry, editEntry, forgetDeletedMatch, LibraryError, MatchSession,
  teamLabel, validMetadata, visibleEntries } from '../src/library.ts'
import { query } from '../src/analytics.ts'

const metadata = { homeTeam: 'Atlético da Serra', awayTeam: 'União do Vale', competition: 'Copa Horizonte' }

test('trims metadata and enforces the backend field limits', () => {
  assert.deepEqual(cleanMetadata({ homeTeam: ' Home ', awayTeam: ' Away ', competition: ' ' }),
    { homeTeam: 'Home', awayTeam: 'Away', competition: null, homeTeamId: null })
  assert.equal(cleanMetadata({ ...metadata, homeTeamId: 2 }).homeTeamId, 2)
  assert.equal(validMetadata(metadata), true)
  assert.equal(validMetadata({ ...metadata, homeTeam: ' ' }), false)
  assert.equal(validMetadata({ ...metadata, competition: 'a'.repeat(121) }), false)
})

test('labels both tracking teams according to the saved assignment and keeps the unknown fallback', () => {
  const labels = { team: 'Time', noTeam: 'Sem time' }
  assert.equal(teamLabel(1, metadata, labels), 'Time 1')
  assert.equal(teamLabel(2, { ...metadata, homeTeamId: null }, labels), 'Time 2')
  assert.equal(teamLabel(1, { ...metadata, homeTeamId: 1 }, labels), metadata.homeTeam)
  assert.equal(teamLabel(2, { ...metadata, homeTeamId: 1 }, labels), metadata.awayTeam)
  assert.equal(teamLabel(1, { ...metadata, homeTeamId: 2 }, labels), metadata.awayTeam)
  assert.equal(teamLabel(2, { ...metadata, homeTeamId: 2 }, labels), metadata.homeTeam)
  assert.equal(teamLabel(null, { ...metadata, homeTeamId: 2 }, labels), 'Sem time')
})

test('searches teams and competition, then sorts dated entries ahead of unknown dates', () => {
  const entries = [
    { id: 'unknown', metadata, savedAt: null },
    { id: 'older', metadata, savedAt: '2026-12-12T10:00:00Z' },
    { id: 'newer', metadata, savedAt: '2026-12-12T11:00:00.123456Z' },
    { id: 'missing', metadata },
  ]
  const list = (search, competition, oldest) => visibleEntries(entries, search, competition, oldest).map(entry => entry.id)
  assert.deepEqual(list('atletico horizonte', 'Copa Horizonte', false), ['newer', 'older', 'unknown', 'missing'])
  assert.deepEqual(list('uniao', '', true), ['older', 'newer', 'unknown', 'missing'])
  assert.deepEqual(list('atletico', 'Outra competição', true), [])
})

test('deleting the active entry drops its registration and returns to the library', () => {
  const session = new MatchSession('registration', async () => 'replacement')
  const selection = { entry: { id: 'active', metadata }, session, registration: 'registration' }
  assert.equal(forgetDeletedMatch(selection, 'active'), undefined)
  assert.equal(forgetDeletedMatch(selection, 'another'), selection)
  assert.equal(forgetDeletedMatch('sample', 'active'), 'sample')
})

test('never retries analytics with a deleted library entry after the reopen fails', async context => {
  const load = context.mock.fn(async () => { throw new LibraryError(404) })
  const reopen = context.mock.fn(async () => { throw new LibraryError(404) })
  const session = new MatchSession('evicted', reopen)
  await assert.rejects(session.run(load), { status: 404 })
  assert.equal(reopen.mock.callCount(), 1)
  assert.equal(load.mock.callCount(), 1)
})

test('mutates only the addressed library entry', async context => {
  const fetch = context.mock.method(globalThis, 'fetch', async (_url, options) =>
    options.method === 'PUT' ? Response.json({ id: 'entry', metadata }) : new Response(null, { status: 204 }))
  await editEntry('entry', metadata)
  await deleteEntry('entry')
  const [[editUrl, edit], [deleteUrl, remove]] = fetch.mock.calls.map(call => call.arguments)
  assert.equal(editUrl, '/api/v1/analytics/library/entry')
  assert.equal(deleteUrl, editUrl)
  assert.equal(edit.method, 'PUT')
  assert.deepEqual(JSON.parse(edit.body), metadata)
  assert.equal(remove.method, 'DELETE')
})

test('reopens an evicted match once for concurrent analytics queries', async context => {
  context.mock.method(globalThis, 'fetch', async url => url.endsWith('matchId=old')
    ? new Response(null, { status: 404 }) : Response.json(url))
  const reopen = context.mock.fn(async () => 'fresh')
  const session = new MatchSession('old', reopen)
  assert.deepEqual(await Promise.all([query('players', undefined, session), query('ball-in-play', undefined, session)]), [
    '/api/v1/analytics/players?matchId=fresh', '/api/v1/analytics/ball-in-play?matchId=fresh',
  ])
  assert.equal(reopen.mock.callCount(), 1)
  await assert.rejects(session.run(async () => { throw new LibraryError(500) }), { status: 500 })
  assert.equal(reopen.mock.callCount(), 1)
})
