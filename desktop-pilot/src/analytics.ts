import { invoke, isTauri } from '@tauri-apps/api/core'
import { apiBase, isServerAuthError, LibraryError, MatchSession, rethrowInvokeError } from './library.ts'
import type { TrackingTeamId } from './library.ts'

export type Player = { id: number; type: string; team_id: number | null; frame_count: number }
export type Stats = {
  totalDistance: number
  maxSpeedKmh: number | null
  sprintCount?: number | null
  maxAcceleration?: number | null
  maxDeceleration?: number | null
  accelerationCount?: number | null
  decelerationCount?: number | null
  highIntensityDistance?: number | null
  discardedAccelerationSamples?: number | null
}
export type Grid = { rows: number; cols: number; grid: number[][] }
export type RankedPlayer = Player & Stats

export async function query<T>(view: 'players' | 'stats' | 'heatmap' | 'ball-in-play' | 'possession/teams' | 'possession/players', player?: number, match?: string | MatchSession, radius?: number): Promise<T> {
  async function load(matchId?: string): Promise<T> {
    if (isTauri()) {
      try {
        return await invoke<T>('analytics', { view, player, matchId, radius })
      } catch (error) {
        rethrowInvokeError(error)
      }
    }
    const path = player === undefined ? view : `player/${player}/${view}`
    const params = new URLSearchParams()
    if (matchId) params.set('matchId', matchId)
    if (radius !== undefined) params.set('radius', String(radius))
    const response = await fetch(`${apiBase()}/${path}${params.size ? `?${params}` : ''}`, { signal: AbortSignal.timeout(10000) })
    if (!response.ok) throw new LibraryError(response.status)
    return response.json()
  }
  return match instanceof MatchSession ? match.run(load) : load(match)
}

export async function loadPlayers(matchId?: string | MatchSession) {
  return (await query<Player[]>('players', undefined, matchId)).filter(player => player.type.toLowerCase() === 'player')
}

export function rankPlayers(players: RankedPlayer[], sort: 'distance' | 'speed') {
  return [...players].sort((a, b) => {
    const difference = sort === 'distance' ? b.totalDistance - a.totalDistance
      : (b.maxSpeedKmh ?? -1) - (a.maxSpeedKmh ?? -1)
    return difference || a.id - b.id
  })
}

export function distancePosition(players: Stats[], distance: number | undefined) {
  const measured = players.filter(player => Number.isFinite(player.totalDistance) && player.totalDistance > 0)
  return {
    position: distance === undefined || !Number.isFinite(distance) || distance <= 0
      ? undefined : measured.filter(player => player.totalDistance > distance).length + 1,
    total: measured.length,
  }
}

export function filterPlayers(players: Player[], input: string, playerLabel: string) {
  const search = input.trim().toLowerCase()
  return players.filter(player => `${playerLabel} ${player.id}`.toLowerCase().includes(search))
}

export async function loadProfileRanking(players: Player[], matchId?: string | MatchSession) {
  const entries = new Map<number, Stats>()
  let failed = false
  for (const { id, frame_count } of players) {
    if (frame_count < 2) continue
    try {
      const stats = await query<Stats>('stats', id, matchId)
      if (!Number.isFinite(stats.totalDistance) || stats.totalDistance < 0) throw new Error('Invalid distance')
      entries.set(id, stats)
    } catch (error) {
      if (isServerAuthError(error)) throw error
      failed = true
    }
  }
  if (!entries.size && failed) throw new Error('Ranking unavailable')
  return { entries, failed }
}

export function occupiedZones(data: Grid) {
  return data.grid.flat().flatMap((seconds, index) => seconds > 0 ? [{
    row: Math.floor(index / data.cols) + 1,
    col: index % data.cols + 1,
    seconds,
  }] : []).sort((a, b) => b.seconds - a.seconds)
}


export function possessionRows(payload: unknown, teams = false, includeZeroTotal = false) {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new Error('Invalid possession data')
  }
  const entries = Object.entries(payload).map(([key, seconds]) => {
    const id = Number(key)
    if (String(id) !== key || !Number.isInteger(id) || id < -2147483648 || id > 2147483647 ||
      typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds < 0 || seconds >= 2 ** 63) {
      throw new Error('Invalid possession entry')
    }
    return { id, seconds }
  })
  const rows = teams ? entries.filter(row => row.id === 1 || row.id === 2) : entries
  const total = rows.reduce((sum, row) => sum + row.seconds, 0)
  if (total >= 2 ** 63) throw new Error('Invalid possession total')
  if (!total && !includeZeroTotal) return []
  return rows.sort((a, b) => teams ? a.id - b.id : b.seconds - a.seconds || a.id - b.id)
    .map(row => ({ ...row, share: total ? row.seconds / total : 0 }))
}

export function teamPossessionSides(rows: ReturnType<typeof possessionRows>, homeTeamId?: TrackingTeamId | null) {
  const team1 = rows.find(row => row.id === 1)
  const team2 = rows.find(row => row.id === 2)
  const team1Tenths = Math.round((team1?.share ?? 0) * 1000)
  const first = { id: 1, row: team1, percentage: team1Tenths / 10 }
  const second = { id: 2, row: team2, percentage: (1000 - team1Tenths) / 10 }
  return homeTeamId === 2 ? [second, first] : [first, second]
}

export function possessionDuration(seconds: number, language: string) {
  const decimal = language === 'pt-BR' ? ',' : '.'
  if (seconds > 0 && seconds < 0.1) return `<00:00${decimal}1`
  const tenths = Math.round(seconds * 10)
  const whole = Math.floor(tenths / 10)
  const hours = Math.floor(whole / 3600)
  const clock = [Math.floor(whole / 60) % 60, whole % 60]
  if (hours) clock.unshift(hours)
  const time = clock.map(part => String(part).padStart(2, '0')).join(':')
  return `${time}${decimal}${tenths % 10}`
}

export function parsePossessionRadius(input: string): number | undefined {
  const value = input.trim()
  if (!value) return undefined
  if (/^(?:\d+(?:[.,]\d*)?|[.,]\d+)$/.test(value)) {
    const radius = Number(value.replace(',', '.'))
    if (radius > 0 && radius < 50) return radius
  }
  throw new Error('Invalid possession radius')
}

export async function loadBallInPlay(matchId?: string | MatchSession) {
  const payload = await query<{ ballInPlaySeconds?: unknown } | null>('ball-in-play', undefined, matchId)
  const seconds = payload?.ballInPlaySeconds
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds < 0 || seconds >= 2 ** 63) {
    throw new Error('Invalid ball-in-play time')
  }
  return seconds
}

export async function loadTeamPossession(matchId?: string | MatchSession, radius?: number) {
  return possessionRows(await query('possession/teams', undefined, matchId, radius), true)
}

export async function loadPlayerPossession(matchId?: string | MatchSession, radius?: number, includeZeroTotal = false) {
  return possessionRows(await query('possession/players', undefined, matchId, radius), false, includeZeroTotal)
}
