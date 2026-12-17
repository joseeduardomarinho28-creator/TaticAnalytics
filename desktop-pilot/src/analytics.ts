import { invoke, isTauri } from '@tauri-apps/api/core'

export type Player = { id: number; type: string; team_id: number | null; frame_count: number }
export type Stats = { totalDistance: number; maxSpeedKmh: number | null }
export type Grid = { rows: number; cols: number; grid: number[][] }
export type RankedPlayer = Player & Stats

export async function query<T>(view: 'players' | 'stats' | 'heatmap' | 'possession/teams' | 'possession/players', player?: number, matchId?: string): Promise<T> {
  if (isTauri()) return invoke<T>('analytics', { view, player, matchId })
  const path = player === undefined ? view : `player/${player}/${view}`
  const params = matchId ? `?${new URLSearchParams({ matchId })}` : ''
  const response = await fetch(`/api/v1/analytics/${path}${params}`, { signal: AbortSignal.timeout(10000) })
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return response.json() as Promise<T>
}

export async function loadPlayers(matchId?: string) {
  return (await query<Player[]>('players', undefined, matchId)).filter(player => player.type.toLowerCase() === 'player')
}

export function rankPlayers(players: RankedPlayer[], sort: 'distance' | 'speed') {
  return [...players].sort((a, b) => {
    const difference = sort === 'distance' ? b.totalDistance - a.totalDistance
      : (b.maxSpeedKmh ?? -1) - (a.maxSpeedKmh ?? -1)
    return difference || a.id - b.id
  })
}

export function occupiedZones(data: Grid) {
  return data.grid.flat().flatMap((seconds, index) => seconds > 0 ? [{
    row: Math.floor(index / data.cols) + 1,
    col: index % data.cols + 1,
    seconds,
  }] : []).sort((a, b) => b.seconds - a.seconds)
}


export function possessionRows(payload: unknown, teams = false) {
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
  if (!total) return []
  return rows.sort((a, b) => teams ? a.id - b.id : b.seconds - a.seconds || a.id - b.id)
    .map(row => ({ ...row, share: row.seconds / total }))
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

export async function loadTeamPossession(matchId?: string) {
  return possessionRows(await query('possession/teams', undefined, matchId), true)
}

export async function loadPlayerPossession(matchId?: string) {
  return possessionRows(await query('possession/players', undefined, matchId))
}
