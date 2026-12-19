import { invoke, isTauri } from '@tauri-apps/api/core'
import { parseCssColor } from './team-colors.ts'

export const trackingTeamIds = [1, 2] as const
export type TrackingTeamId = typeof trackingTeamIds[number]
export type Metadata = {
  homeTeam: string; awayTeam: string; competition?: string | null; homeTeamId?: TrackingTeamId | null
  homeTeamColor?: string | null; awayTeamColor?: string | null
  teamColors?: Partial<Record<TrackingTeamId, string | null>> | null
}
export type SourceVideo = { fileName: string; fileSizeBytes: number | null; fingerprintSha256: string | null }
export type Entry = { id: string; metadata: Metadata; savedAt?: string | null
  trackingSha256?: string; supersededHashes?: string[]; sourceVideo?: SourceVideo | null }
export type SaveResult = { entry: Entry; created: boolean }
export type TrackingTiming = { fps: number | null; firstFrame: number | null; lastFrame: number | null }
export type ActiveMatch = { entry: Entry; session: MatchSession; registration: string; timing: TrackingTiming }
export type MatchSelection = ActiveMatch | 'sample' | undefined

export function forgetDeletedMatch(selection: MatchSelection, id: string): MatchSelection {
  return typeof selection === 'object' && selection.entry.id === id ? undefined : selection
}

export const apiBase = () => '/api/v1/analytics'

export class ServerAuthError extends Error {
  constructor(message = 'Local server authentication failed') {
    super(message)
  }
}

export function isServerAuthError(error: unknown): boolean {
  if (error instanceof ServerAuthError) return true
  const msg = typeof error === 'string' ? error : error instanceof Error ? error.message : ''
  return msg.includes('AUTH_FAILED:')
}

export function rethrowInvokeError(error: unknown): never {
  const msg = typeof error === 'string' ? error : error instanceof Error ? error.message : String(error)
  if (msg.includes('AUTH_FAILED:')) throw new ServerAuthError(msg)
  const match = /^HTTP (\d{3})\b/.exec(msg)
  if (match) throw new LibraryError(Number(match[1]))
  throw error instanceof Error ? error : new Error(msg)
}

export class LibraryError extends Error {
  readonly status: number

  constructor(status: number) {
    super(`HTTP ${status}`)
    this.status = status
  }
}

async function request(path = '', options?: RequestInit, signal = AbortSignal.timeout(30000)) {
  const response = await fetch(`${apiBase()}/library${path}`, { ...options, signal })
  if (!response.ok) throw new LibraryError(response.status)
  return response
}

export async function listEntries(): Promise<Entry[]> {
  if (isTauri()) {
    try {
      return await invoke<Entry[]>('library_list')
    } catch (error) {
      rethrowInvokeError(error)
    }
  }
  return (await request()).json()
}
const item = (id: string) => '/' + encodeURIComponent(id)
export async function editEntry(id: string, metadata: Metadata): Promise<Entry> {
  if (isTauri()) {
    try {
      return await invoke<Entry>('library_edit', { id, metadata })
    } catch (error) {
      rethrowInvokeError(error)
    }
  }
  return (await request(item(id), {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(metadata),
  })).json()
}
export async function deleteEntry(id: string) {
  if (isTauri()) {
    try {
      await invoke('library_delete', { id })
      return
    } catch (error) {
      rethrowInvokeError(error)
    }
  }
  await request(item(id), { method: 'DELETE' })
}
export async function openEntry(id: string, signal = AbortSignal.timeout(300000)) {
  let payload: { matchId?: unknown; fps?: number | null; firstFrame?: number | null; lastFrame?: number | null }
  if (isTauri()) {
    try {
      payload = await invoke('library_open', { id })
    } catch (error) {
      rethrowInvokeError(error)
    }
    signal.throwIfAborted()
  } else {
    payload = await (await request(item(id) + '/open', { method: 'POST' }, signal)).json()
  }
  const { matchId, fps = null, firstFrame = null, lastFrame = null } = payload
  if (typeof matchId !== 'string' || !matchId.trim()) throw new Error('Missing matchId')
  return { matchId: matchId as string, timing: { fps, firstFrame, lastFrame } as TrackingTiming }
}

// Share one reopen among analytics requests that saw the same evicted registration.
export class MatchSession {
  matchId: string
  private readonly reopen: () => Promise<string>
  private reopening?: Promise<string>

  constructor(matchId: string, reopen: () => Promise<string>) {
    this.matchId = matchId
    this.reopen = reopen
  }

  async run<T>(load: (id: string) => Promise<T>): Promise<T> {
    const id = this.matchId
    try {
      return await load(id)
    } catch (error) {
      if (!(error instanceof LibraryError) || error.status !== 404) throw error
      if (id === this.matchId) {
        this.reopening ??= this.reopen().then(next => {
          this.matchId = next
          return next
        }).finally(() => { this.reopening = undefined })
        await this.reopening
      }
      return load(this.matchId)
    }
  }
}

export const matchTitle = ({ homeTeam, awayTeam }: Metadata) => `${homeTeam} × ${awayTeam}`

export function isValidOptionalColor(value: string | null | undefined): boolean {
  if (value == null || /^[ \t]{0,64}$/.test(value)) return true
  return parseCssColor(value) !== null
}

export function cleanMetadata({ homeTeam, awayTeam, competition, homeTeamId, homeTeamColor, awayTeamColor }: Metadata): Metadata {
  if (!isValidOptionalColor(homeTeamColor) || !isValidOptionalColor(awayTeamColor)) {
    throw new Error('Invalid team color')
  }
  return {
    homeTeam: homeTeam.trim(),
    awayTeam: awayTeam.trim(),
    competition: competition?.trim() || null,
    homeTeamId: homeTeamId ?? null,
    homeTeamColor: homeTeamColor?.trim() ? parseCssColor(homeTeamColor) : null,
    awayTeamColor: awayTeamColor?.trim() ? parseCssColor(awayTeamColor) : null,
  }
}
export function validMetadata(metadata: Metadata) {
  const { homeTeam, awayTeam, competition } = metadata
  return Boolean(
    homeTeam.trim() && awayTeam.trim()
    && [homeTeam, awayTeam, competition ?? ''].every(value => value.trim().length <= 120)
    && isValidOptionalColor(metadata.homeTeamColor)
    && isValidOptionalColor(metadata.awayTeamColor),
  )
}

export function dateAdded(entry: Entry) {
  const timestamp = Date.parse(entry.savedAt ?? '')
  return Number.isFinite(timestamp) ? timestamp : undefined
}

export function teamLabel(id: number | null, metadata: Metadata | undefined, labels: { team: string; noTeam: string }) {
  if (id === null) return labels.noTeam
  if ((id === 1 || id === 2) && (metadata?.homeTeamId === 1 || metadata?.homeTeamId === 2)) {
    return id === metadata.homeTeamId ? metadata.homeTeam : metadata.awayTeam
  }
  return `${labels.team} ${id}`
}
const normalize = (value: string) => value.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()

export function visibleEntries(entries: Entry[], search: string, competition: string, oldest: boolean) {
  const terms = normalize(search).trim().split(/\s+/)
  return entries.filter(({ metadata }) => {
    const names = normalize([metadata.homeTeam, metadata.awayTeam, metadata.competition].join(' '))
    return (!competition || metadata.competition === competition) && terms.every(term => names.includes(term))
  }).sort((a, b) => {
    const first = dateAdded(a)
    const second = dateAdded(b)
    if (first === undefined || second === undefined) {
      return Number(first === undefined) - Number(second === undefined)
    }
    return oldest ? first - second : second - first
  })
}
