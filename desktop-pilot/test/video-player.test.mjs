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
