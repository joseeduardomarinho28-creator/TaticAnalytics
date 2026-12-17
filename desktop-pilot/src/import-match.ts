import { invoke, isTauri } from '@tauri-apps/api/core'
import { apiBase } from './library.ts'
import type { Metadata, SaveResult } from './library.ts'

// Same inclusive per-file limit as Spring and TrackingFileValidator.
export const MAX_FILE_BYTES = 640 * 1024 * 1024

export function fileIssue(file: Pick<File, 'name' | 'size'>) {
  if (!/\.json$/i.test(file.name)) return 'extension'
  if (file.size > MAX_FILE_BYTES) return 'tooLarge'
}

export class UploadError extends Error {
  status: number
  detail?: string

  constructor(status: number, detail?: string) {
    super(`Upload failed (HTTP ${status})`)
    this.status = status
    this.detail = detail
  }
}

export function confirmedSave(status: number, body: unknown): SaveResult {
  const data = body as (Partial<SaveResult> & { message?: unknown }) | null
  if ((status === 201 && data?.created === true || status === 200 && data?.created === false)
    && typeof data.entry?.id === 'string' && data.entry.id.trim()
    && typeof data.entry.metadata?.homeTeam === 'string' && typeof data.entry.metadata.awayTeam === 'string') {
    return { entry: data.entry, created: data.created }
  }
  const detail = [400, 413, 415].includes(status) && typeof data?.message === 'string'
    ? data.message.slice(0, 500) : undefined
  throw new UploadError(status, detail)
}

export async function uploadMatch(file: File, metadata: Metadata, signal: AbortSignal, progress: (value: number) => void) {
  if (isTauri()) await invoke('prepare_upload')
  signal.throwIfAborted()
  return new Promise<SaveResult>((resolve, reject) => {
    const request = new XMLHttpRequest()
    const cancel = () => request.abort()
    request.upload.onprogress = event => {
      if (event.lengthComputable) progress(event.loaded / event.total)
    }
    request.upload.onload = () => progress(1)
    request.onload = () => {
      try {
        resolve(confirmedSave(request.status, request.response))
      } catch (error) {
        reject(error)
      }
    }
    request.onerror = request.ontimeout = () => reject(new UploadError(0))
    request.onabort = () => reject(signal.reason)
    request.onloadend = () => signal.removeEventListener('abort', cancel)
    request.open('POST', `${apiBase()}/library`)
    request.responseType = 'json'
    request.timeout = 300000
    const body = new FormData()
    body.append('file', file)
    body.append('metadata', new Blob([JSON.stringify(metadata)], { type: 'application/json' }))
    signal.addEventListener('abort', cancel, { once: true })
    request.send(body)
  })
}
