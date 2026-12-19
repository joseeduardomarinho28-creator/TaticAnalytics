import assert from 'node:assert/strict'
import test from 'node:test'
import {
  DEFAULT_TEAM_COLORS,
  MIN_PITCH_CONTRAST,
  MIN_TEAM_DELTA_E,
  PITCH_GREEN,
  contrastRatio,
  deltaE2000,
  parseCssColor,
  resolveMatchTeamColors,
  resolveTeamColors,
} from '../src/team-colors.ts'

test('lifts dark uniforms (black and navy) to at least 4.5:1 against pitch green', () => {
  const result = resolveTeamColors('#000000', '#0a1931')
  assert.equal(result[1].original, '#000000')
  assert.equal(result[2].original, '#0a1931')
  assert.equal(result[1].adjusted, true)
  assert.equal(result[2].adjusted, true)
  assert.ok(contrastRatio(result[1].display, PITCH_GREEN) >= MIN_PITCH_CONTRAST)
  assert.ok(contrastRatio(result[2].display, PITCH_GREEN) >= MIN_PITCH_CONTRAST)
  assert.ok(result[1].pitchContrast >= MIN_PITCH_CONTRAST)
  assert.ok(result[2].pitchContrast >= MIN_PITCH_CONTRAST)
  assert.ok(result.deltaE >= MIN_TEAM_DELTA_E)
  assert.equal(result.planB, false)
})

test('white and very light uniforms stay readable with a dark outline', () => {
  const result = resolveTeamColors('#ffffff', '#1d4ed8')
  assert.equal(result[1].display, '#ffffff')
  assert.equal(result[1].adjusted, false)
  assert.equal(result[1].isLight, true)
  assert.equal(result[1].outline, '#16181a')
  assert.ok(result[1].pitchContrast >= MIN_PITCH_CONTRAST)
  assert.equal(result.planB, false)
})

test('separates two similar blues to CIEDE2000 deltaE >= 25', () => {
  const result = resolveTeamColors('#1d4ed8', '#2563eb')
  assert.ok(contrastRatio(result[1].display, PITCH_GREEN) >= MIN_PITCH_CONTRAST)
  assert.ok(contrastRatio(result[2].display, PITCH_GREEN) >= MIN_PITCH_CONTRAST)
  assert.ok(deltaE2000(result[1].display, result[2].display) >= MIN_TEAM_DELTA_E)
  assert.ok(result.deltaE >= MIN_TEAM_DELTA_E)
  assert.equal(result.planB, false)
  assert.equal(result[1].original, '#1d4ed8')
  assert.equal(result[2].original, '#2563eb')
})

test('separates two similar reds to CIEDE2000 deltaE >= 25', () => {
  const result = resolveTeamColors('#b91c1c', '#dc2626')
  assert.ok(contrastRatio(result[1].display, PITCH_GREEN) >= MIN_PITCH_CONTRAST)
  assert.ok(contrastRatio(result[2].display, PITCH_GREEN) >= MIN_PITCH_CONTRAST)
  assert.ok(deltaE2000(result[1].display, result[2].display) >= MIN_TEAM_DELTA_E)
  assert.equal(result.planB, false)
})

test('triggers Plan B (solid vs ring) for white vs light grey when achromatic separation cannot reach deltaE >= 25', () => {
  const result = resolveTeamColors('#ffffff', '#d4d4d4')
  assert.ok(contrastRatio(result[1].display, PITCH_GREEN) >= MIN_PITCH_CONTRAST)
  assert.ok(contrastRatio(result[2].display, PITCH_GREEN) >= MIN_PITCH_CONTRAST)
  assert.equal(result.planB, true)
  assert.equal(result[1].pattern, 'solid')
  assert.equal(result[2].pattern, 'ring')
  assert.equal(result[1].isLight, true)
  assert.equal(result[1].outline, '#16181a')
})

test('triggers Plan B when finite attempt list is exhausted', () => {
  const result = resolveTeamColors('#2563eb', '#2563eb', { maxAttempts: 0 })
  assert.equal(result.planB, true)
  assert.equal(result[1].pattern, 'solid')
  assert.equal(result[2].pattern, 'ring')
})

test('rejects invalid and untrusted CSS color inputs without throwing and falls back to neutral defaults', () => {
  const badInputs = [
    '',
    '   ',
    'red',
    '#12345',
    '#zzzzzz',
    'rgb(256, 0, 0)',
    'rgba(10, 20, 30, 0.5)',
    'hsl(120, 50%, 50%)',
    'var(--accent)',
    '#fff; background-image: url(javascript:alert(1))',
    null,
    undefined,
    42,
    {},
    [],
  ]
  for (const bad of badInputs) {
    assert.equal(parseCssColor(bad), null)
  }

  assert.equal(parseCssColor('#AbC'), '#aabbcc')
  assert.equal(parseCssColor('  rgb(10, 20, 30)  '), '#0a141e')
  assert.equal(parseCssColor('rgb(255 128 0)'), '#ff8000')

  const fallback = resolveTeamColors('not-a-color; injection', 'rgb(999, 0, 0)')
  assert.equal(fallback[1].original, null)
  assert.equal(fallback[2].original, null)
  assert.equal(fallback[1].display, DEFAULT_TEAM_COLORS[1])
  assert.equal(fallback[2].display, DEFAULT_TEAM_COLORS[2])
  assert.equal(fallback.planB, false)
})

test('is idempotent when re-applied to resolved display colors', () => {
  const pairs = [
    ['#000000', '#0a1931'],
    ['#1d4ed8', '#2563eb'],
    ['#b91c1c', '#dc2626'],
    ['#d4d4d4', '#ffffff'],
    [undefined, undefined],
  ]
  for (const [a, b] of pairs) {
    const first = resolveTeamColors(a, b)
    const second = resolveTeamColors(first[1].display, first[2].display)
    assert.equal(second[1].display, first[1].display)
    assert.equal(second[2].display, first[2].display)
    assert.equal(second.planB, first.planB)
    assert.equal(second[1].pattern, first[1].pattern)
    assert.equal(second[2].pattern, first[2].pattern)
  }
})

test('preserves original match metadata untouched and maps homeTeamId correctly', () => {
  const metadata = Object.freeze({
    homeTeam: 'Serra FC',
    awayTeam: 'Vale AC',
    homeTeamId: 2,
    homeTeamColor: '#000000',
    awayTeamColor: '#0a1931',
  })
  const resolved = resolveMatchTeamColors(metadata)
  assert.equal(metadata.homeTeamColor, '#000000')
  assert.equal(metadata.awayTeamColor, '#0a1931')
  // homeTeamId = 2 => team 2 gets homeTeamColor (#000000), team 1 gets awayTeamColor (#0a1931)
  assert.equal(resolved[2].original, '#000000')
  assert.equal(resolved[1].original, '#0a1931')
  assert.ok(resolved[1].pitchContrast >= MIN_PITCH_CONTRAST)
  assert.ok(resolved[2].pitchContrast >= MIN_PITCH_CONTRAST)
})
