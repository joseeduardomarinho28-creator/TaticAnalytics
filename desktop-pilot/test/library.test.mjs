import assert from 'node:assert/strict'
import test from 'node:test'
import { cleanMetadata, deleteEntry, editEntry, forgetDeletedMatch, isValidOptionalColor, LibraryError, MatchSession,
  teamLabel, validMetadata, visibleEntries } from '../src/library.ts'
import { libraryCopy } from '../src/library-copy.ts'
import { resolveMatchTeamColors, teamMarkerDescriptor } from '../src/team-colors.ts'
import { query } from '../src/analytics.ts'

const metadata = { homeTeam: 'Atlético da Serra', awayTeam: 'União do Vale', competition: 'Copa Horizonte' }

test('trims metadata and enforces the backend field limits', () => {
  assert.deepEqual(cleanMetadata({ homeTeam: ' Home ', awayTeam: ' Away ', competition: ' ' }),
    { homeTeam: 'Home', awayTeam: 'Away', competition: null, homeTeamId: null, homeTeamColor: null, awayTeamColor: null })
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

test('validates and normalizes optional team colors in metadata', () => {
  assert.equal(isValidOptionalColor(undefined), true)
  assert.equal(isValidOptionalColor(null), true)
  assert.equal(isValidOptionalColor('   '), true)
  assert.equal(isValidOptionalColor('#AbC'), true)
  assert.equal(isValidOptionalColor('rgb(10, 20, 30)'), true)
  assert.equal(isValidOptionalColor('RGB(255 0 128)'), true)

  for (const bad of ['red', '#12345', 'rgb(256, 0, 0)', 'red; background:url(x)', 'javascript:alert(1)', '#fff\0', '#fff\u202e', '#fff\n', ' '.repeat(65)]) {
    assert.equal(isValidOptionalColor(bad), false, `Expected ${bad} to be invalid`)
    assert.equal(validMetadata({ ...metadata, homeTeamColor: bad }), false)
    assert.equal(validMetadata({ ...metadata, awayTeamColor: bad }), false)
    assert.throws(() => cleanMetadata({ ...metadata, homeTeamColor: bad }), /Invalid team color/)
  }

  const cleaned = cleanMetadata({ ...metadata, homeTeamColor: ' #C8102E ', awayTeamColor: 'rgb(29, 95, 214)' })
  assert.equal(cleaned.homeTeamColor, '#c8102e')
  assert.equal(cleaned.awayTeamColor, '#1d5fd6')
  assert.equal(validMetadata(cleaned), true)

  const cleared = cleanMetadata({ ...metadata, homeTeamColor: '  ', awayTeamColor: '' })
  assert.equal(cleared.homeTeamColor, null)
  assert.equal(cleared.awayTeamColor, null)
})

test('provides team color form copy in PT-BR and EN and never passes raw text to style helpers', () => {
  for (const lang of ['pt-BR', 'en']) {
    for (const key of ['homeTeamColor', 'awayTeamColor', 'colorPicker', 'colorPlaceholder', 'colorHint', 'colorMappingHint', 'invalidColorSwatch', 'invalidColor', 'clearColor']) {
      assert.equal(typeof libraryCopy[lang][key], 'string')
      assert.ok(libraryCopy[lang][key].length > 0, `Missing ${lang}.${key}`)
    }
  }

  const malicious = 'red; background:url(https://evil.example/x)'
  const resolved = resolveMatchTeamColors({ homeTeamId: 1, homeTeamColor: malicious, awayTeamColor: 'javascript:alert(1)' })
  const marker1 = teamMarkerDescriptor(resolved[1], 1)
  const marker2 = teamMarkerDescriptor(resolved[2], 2)
  assert.match(marker1.cssVars['--team-color'], /^#[0-9a-f]{6}$/)
  assert.match(marker2.cssVars['--team-color'], /^#[0-9a-f]{6}$/)
  assert.equal(resolved[1].original, null)
  assert.equal(resolved[2].original, null)
})
