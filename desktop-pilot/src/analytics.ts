import { invoke, isTauri } from '@tauri-apps/api/core'

export type Player = { id: number; type: string; team_id: number | null; frame_count: number }
export type Stats = { totalDistance: number; maxSpeedKmh: number | null }
export type Grid = { rows: number; cols: number; grid: number[][] }
export type RankedPlayer = Player & Stats

export async function query<T>(view: 'players' | 'stats' | 'heatmap', player?: number): Promise<T> {
  if (isTauri()) return invoke<T>('analytics', { view, player })
  const path = player === undefined ? 'players' : `player/${player}/${view}`
  const response = await fetch(`/api/v1/analytics/${path}`, { signal: AbortSignal.timeout(10000) })
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return response.json() as Promise<T>
}

export async function loadPlayers() {
  return (await query<Player[]>('players')).filter(player => player.type.toLowerCase() === 'player')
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
