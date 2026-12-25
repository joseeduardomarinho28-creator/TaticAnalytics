import { readFileSync } from 'node:fs'
import test from 'node:test'
import assert from 'node:assert/strict'
import ts from 'typescript'

test('the player and its sibling overlay have distinct revision keys', () => {
  const source = ts.createSourceFile('video.tsx',
    readFileSync(new URL('../src/video.tsx', import.meta.url), 'utf8'),
    ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  const keys = new Map()
  function visit(node) {
    if (ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node)) {
      const name = node.tagName.getText(source)
      if (name === 'video' || name === 'RingOverlay') {
        keys.set(name, node.attributes.properties.find(attr =>
          ts.isJsxAttribute(attr) && attr.name.getText(source) === 'key')?.initializer?.getText(source))
      }
    }
    ts.forEachChild(node, visit)
  }
  visit(source)
  assert.match(keys.get('video'), /revision/)
  assert.match(keys.get('RingOverlay'), /revision/)
  assert.notEqual(keys.get('video'), keys.get('RingOverlay'))
})

test('video settings are collapsed in a native details disclosure with localized labels', () => {
  const raw = readFileSync(new URL('../src/video.tsx', import.meta.url), 'utf8')
  const source = ts.createSourceFile('video.tsx', raw, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  let settingsDetails = null
  function visit(node) {
    if (ts.isJsxOpeningElement(node) && node.tagName.getText(source) === 'details') {
      const cls = node.attributes.properties.find(attr =>
        ts.isJsxAttribute(attr) && attr.name.getText(source) === 'className')
      if (cls?.initializer?.getText(source).includes('video-settings')) {
        settingsDetails = node
      }
    }
    ts.forEachChild(node, visit)
  }
  visit(source)
  assert.ok(settingsDetails, 'expected <details className="video-settings">')
  const hasOpen = settingsDetails.attributes.properties.some(attr =>
    ts.isJsxAttribute(attr) && attr.name.getText(source) === 'open')
  assert.equal(hasOpen, false, 'video settings should start collapsed')
  assert.match(raw, /settings:\s*'Ajustes do vídeo'/)
  assert.match(raw, /settings:\s*'Video settings'/)
  assert.match(raw, /opener=\{fullscreen \|\| settingsOpen \? ringToggle : settingsSummary\}/)
})
