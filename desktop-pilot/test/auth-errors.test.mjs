import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { isServerAuthError, LibraryError, rethrowInvokeError, ServerAuthError } from '../src/library.ts'
import { uploadMatch } from '../src/import-match.ts'
import { loadProfileRanking } from '../src/analytics.ts'
import { copy } from '../src/copy.ts'

test('rethrowInvokeError maps AUTH_FAILED to ServerAuthError and HTTP status to LibraryError', () => {
  assert.throws(
    () => rethrowInvokeError('AUTH_FAILED: identidade do servidor local não pôde ser verificada'),
    error => error instanceof ServerAuthError && isServerAuthError(error),
  )
  assert.throws(
    () => rethrowInvokeError(new Error('HTTP 404')),
    error => error instanceof LibraryError && error.status === 404 && !isServerAuthError(error),
  )
  assert.equal(isServerAuthError('AUTH_FAILED: Porta 18780 ocupada'), true)
  assert.equal(isServerAuthError(new Error('network error')), false)
})

test('uploadMatch in Tauri mode streams chunks and returns saved result if cancel arrives after body is sent', async () => {
  const calls = []
  let resolveFinish
  const prevIsTauri = globalThis.isTauri
  const prevWindow = globalThis.window
  globalThis.isTauri = true
  globalThis.window = {
    __TAURI_INTERNALS__: {
      invoke: (cmd, args, options) => {
        calls.push({ cmd, args, options })
        if (cmd === 'upload_begin') return Promise.resolve('up-1')
        if (cmd === 'upload_chunk') return Promise.resolve(null)
        if (cmd === 'upload_cancel') return Promise.resolve(null)
        if (cmd === 'upload_finish') {
          return new Promise(resolve => { resolveFinish = resolve })
        }
        return Promise.reject(new Error(`Unexpected command ${cmd}`))
      },
    },
  }
  try {
    const file = new File(['{"frames":[]}'], 'match.json', { type: 'application/json' })
    const controller = new AbortController()
    const progress = []
    const promise = uploadMatch(file, { homeTeam: 'A', awayTeam: 'B' }, controller.signal, value => progress.push(value))

    for (let i = 0; i < 20 && !resolveFinish; i++) {
      await new Promise(r => setTimeout(r, 10))
    }
    assert.ok(resolveFinish, 'upload_finish should have been called')
    assert.deepEqual(calls.map(c => c.cmd), ['upload_begin', 'upload_chunk', 'upload_finish'])
    assert.equal(calls[1].options?.headers?.['x-upload-id'], 'up-1')
    assert.equal(progress.at(-1), 1)

    // Cancel after body is already sent and server responds 201 Created: return saved result honestly.
    controller.abort(new DOMException('Cancelled', 'AbortError'))
    resolveFinish({ status: 201, body: { created: true, entry: { id: 'm1', metadata: { homeTeam: 'A', awayTeam: 'B' } } } })

    const saved = await promise
    assert.equal(saved.created, true)
    assert.equal(saved.entry.id, 'm1')
    assert.ok(calls.some(c => c.cmd === 'upload_cancel' && c.args?.uploadId === 'up-1'))
  } finally {
    globalThis.isTauri = prevIsTauri
    globalThis.window = prevWindow
  }
})

test('loadProfileRanking stops immediately and rethrows ServerAuthError without retrying remaining players', async () => {
  let invokeCount = 0
  const prevIsTauri = globalThis.isTauri
  const prevWindow = globalThis.window
  globalThis.isTauri = true
  globalThis.window = {
    __TAURI_INTERNALS__: {
      invoke: () => {
        invokeCount++
        return Promise.reject('AUTH_FAILED: identidade do servidor local não pôde ser verificada')
      },
    },
  }
  try {
    const players = [
      { id: 1, type: 'player', team_id: 1, frame_count: 10 },
      { id: 2, type: 'player', team_id: 1, frame_count: 10 },
      { id: 3, type: 'player', team_id: 2, frame_count: 10 },
    ]
    await assert.rejects(
      () => loadProfileRanking(players),
      error => error instanceof ServerAuthError,
    )
    assert.equal(invokeCount, 1, 'should stop at the first ServerAuthError')
  } finally {
    globalThis.isTauri = prevIsTauri
    globalThis.window = prevWindow
  }
})

test('cancelledTooLate notice is localized in pt-BR and en and reports the saved match in main.tsx', () => {
  assert.match(copy['pt-BR'].cancelledTooLate, /salva/i)
  assert.match(copy.en.cancelledTooLate, /saved/i)
  assert.notEqual(copy['pt-BR'].cancelledTooLate, copy.en.cancelledTooLate)

  const mainSource = readFileSync(new URL('../src/main.tsx', import.meta.url), 'utf8')
  assert.match(
    mainSource,
    /if\s*\(operation\.signal\.aborted\)\s*\{\s*setSaved\(result\)\s*setNotice\(\{\s*text:\s*'cancelledTooLate'\s*\}\)\s*return\s*\}/,
  )
})
