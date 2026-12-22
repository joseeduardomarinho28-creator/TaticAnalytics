import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { nextTabIndex } from '../src/match-tabs.ts'

test('arrow keys wrap and Home and End jump to the edges', () => {
  assert.equal(nextTabIndex('ArrowLeft', 0, 3), 2)
  assert.equal(nextTabIndex('ArrowLeft', 2, 3), 1)
  assert.equal(nextTabIndex('ArrowRight', 2, 3), 0)
  assert.equal(nextTabIndex('ArrowRight', 0, 3), 1)
  assert.equal(nextTabIndex('Home', 1, 3), 0)
  assert.equal(nextTabIndex('End', 1, 3), 2)
})

test('Tab, Shift+Tab and vertical navigation retain native behavior', () => {
  for (const key of ['Tab', 'Shift', 'ArrowUp', 'ArrowDown', 'Escape']) {
    assert.equal(nextTabIndex(key, 1, 3), undefined)
  }
})

test('match views wire one tab stop and reciprocal panel relationships', () => {
  const source = readFileSync(new URL('../src/main.tsx', import.meta.url), 'utf8')
  assert.match(source, /const inMatch = \(match \|\| sample\) && isMatchView\(view\)/)
  assert.match(source, /inMatch && <div[^\n]*role="tablist"/)
  assert.match(source, /id=\{'match-tab-' \+ tab\} role="tab"/)
  assert.match(source, /aria-selected=\{view === tab\} aria-controls=\{'match-panel-' \+ tab\} tabIndex=\{view === tab \? 0 : -1\}/)
  assert.match(source, /role="tabpanel" id=\{'match-panel-' \+ tab\}\s+aria-labelledby=\{'match-tab-' \+ tab\} tabIndex=\{0\} hidden=\{view !== tab\}/)
})
