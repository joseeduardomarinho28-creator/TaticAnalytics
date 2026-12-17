import assert from 'node:assert/strict'
import test from 'node:test'
import { confirmedSave, fileIssue, MAX_FILE_BYTES, UploadError, uploadMatch } from '../src/import-match.ts'
import { query } from '../src/analytics.ts'

test('accepts the inclusive Spring limit and rejects one byte over', () => {
  assert.equal(MAX_FILE_BYTES, 671088640)
  assert.equal(fileIssue({ name: 'tracking.JSON', size: MAX_FILE_BYTES }), undefined)
  assert.equal(fileIssue({ name: 'tracking.json', size: MAX_FILE_BYTES + 1 }), 'tooLarge')
  assert.equal(fileIssue({ name: 'tracking.txt', size: 1 }), 'extension')
})

const metadata = { homeTeam: 'Home', awayTeam: 'Away', competition: 'Cup', homeTeamId: 2 }

test('distinguishes a new save from an existing entry', () => {
  const entry = { id: 'saved-match', metadata }
  assert.deepEqual(confirmedSave(201, { created: true, entry }), { created: true, entry })
  assert.deepEqual(confirmedSave(200, { created: false, entry }), { created: false, entry })
  for (const [status, body] of [[201, null], [201, { created: false, entry }], [200, { created: true, entry }]]) {
    assert.throws(() => confirmedSave(status, body), UploadError)
  }
  for (const status of [400, 413, 415]) {
    assert.throws(() => confirmedSave(status, { message: 'Server detail' }),
      { status, detail: 'Server detail' })
  }
})

test('scopes every analytics endpoint to the imported ID and keeps the sample route', async context => {
  const fetch = context.mock.method(globalThis, 'fetch', async () => Response.json({}))
  await query('players')
  await query('players', undefined, 'two + three')
  await query('possession/teams', undefined, 'two + three')
  await query('possession/players', undefined, 'two + three')
  await query('stats', 22, 'two + three')
  await query('heatmap', 22, 'two + three')
  assert.deepEqual(fetch.mock.calls.map(call => call.arguments[0]), [
    '/api/v1/analytics/players',
    ...['players', 'possession/teams', 'possession/players', 'player/22/stats', 'player/22/heatmap']
      .map(path => `/api/v1/analytics/${path}?matchId=two+%2B+three`),
  ])
})

test('uploads the selected file as multipart, publishes progress and aborts on cancellation', async context => {
  const requests = []
  class Request {
    upload = {}
    constructor() { requests.push(this) }
    open(method, path) { Object.assign(this, { method, path }) }
    send(body) { this.body = body }
    abort() { this.onabort(); this.onloadend() }
  }
  Object.defineProperty(globalThis, 'XMLHttpRequest', { configurable: true, value: Request })
  context.after(() => { delete globalThis.XMLHttpRequest })

  const file = new File(['{}'], 'tracking.json')
  const controller = new AbortController()
  const progress = []
  const upload = uploadMatch(file, metadata, controller.signal, value => progress.push(value))
  const [request] = requests
  assert.equal(request.method, 'POST')
  assert.equal(request.path, '/api/v1/analytics/library')
  assert.equal(request.body.get('file'), file)
  const part = request.body.get('metadata')
  assert.equal(part.type, 'application/json')
  assert.deepEqual(JSON.parse(await part.text()), metadata)
  request.upload.onprogress({ lengthComputable: true, loaded: 1, total: 2 })
  request.upload.onload()
  assert.deepEqual(progress, [0.5, 1])

  controller.abort()
  await assert.rejects(upload, { name: 'AbortError' })
})
