import { loadPlayerPossession, occupiedZones, possessionDuration, query } from './analytics.ts'
import type { Grid, Stats } from './analytics.ts'
import type { Language } from './copy.ts'
import type { MatchSession } from './library.ts'

export type PlayerCardMetricId =
  | 'distance'
  | 'speed'
  | 'possession'
  | 'sprints'
  | 'highIntensityDistance'
  | 'maxAcceleration'
  | 'maxDeceleration'
  | 'accelerationCount'
  | 'decelerationCount'

export type PlayerCardMetric = {
  id: PlayerCardMetricId
  label: string
  value: string
  available: boolean
  group: 'core' | 'intensity'
}

export type PlayerCardLabels = {
  distance: string
  speed: string
  possession: string
  sprints: string
  highIntensityDistance: string
  maxAcceleration: string
  maxDeceleration: string
  accelerationCount: string
  decelerationCount: string
  unavailable: string
}

export type PlayerCardData = {
  stats: Stats | null
  grid: Grid | null
  possessionSeconds: number | null
}

export type PlayerCardCached = {
  stats?: Stats | null
  grid?: Grid | null
  possessionSeconds?: number | null
}

export function isMeasuredNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0
}

const MAX_HEATMAP_DIMENSION = 100

export function validateHeatmapGrid(payload: unknown): Grid {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new Error('Invalid heatmap data')
  }
  const { rows, cols, grid } = payload as Record<string, unknown>
  if (
    typeof rows !== 'number' || !Number.isInteger(rows) || rows < 1 || rows > MAX_HEATMAP_DIMENSION ||
    typeof cols !== 'number' || !Number.isInteger(cols) || cols < 1 || cols > MAX_HEATMAP_DIMENSION ||
    !Array.isArray(grid) || grid.length !== rows
  ) {
    throw new Error('Invalid heatmap dimensions')
  }
  const validated: number[][] = []
  for (const row of grid) {
    if (!Array.isArray(row) || row.length !== cols) {
      throw new Error('Invalid heatmap row')
    }
    const cleanRow: number[] = []
    for (const cell of row) {
      if (!isMeasuredNumber(cell)) {
        throw new Error('Invalid heatmap cell')
      }
      cleanRow.push(cell)
    }
    validated.push(cleanRow)
  }
  return { rows, cols, grid: validated }
}

export function summarizeTopZones(
  grid: Grid,
  language: Language,
  labels: { row: string; col: string; noZones: string; topZones: string },
  limit = 3,
): string {
  const zones = occupiedZones(grid).slice(0, limit)
  if (!zones.length) return labels.noZones
  const format = new Intl.NumberFormat(language, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  const items = zones.map(zone => `${labels.row} ${zone.row}, ${labels.col} ${zone.col} (${format.format(zone.seconds)} s)`)
  return `${labels.topZones}: ${items.join('; ')}.`
}

export function formatDistanceValue(meters: unknown, language: Language, unavailable: string): string {
  if (!isMeasuredNumber(meters)) return unavailable
  const format = new Intl.NumberFormat(language, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  return meters >= 1000 ? `${format.format(meters / 1000)} km` : `${format.format(meters)} m`
}

export function formatSpeedValue(kmh: unknown, language: Language, unavailable: string): string {
  if (!isMeasuredNumber(kmh)) return unavailable
  const format = new Intl.NumberFormat(language, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  return `${format.format(kmh)} km/h`
}

export function formatAccelerationValue(ms2: unknown, language: Language, unavailable: string): string {
  if (!isMeasuredNumber(ms2)) return unavailable
  const format = new Intl.NumberFormat(language, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  return `${format.format(ms2)} m/s²`
}

export function formatCountValue(count: unknown, language: Language, unavailable: string): string {
  if (!isMeasuredNumber(count) || !Number.isInteger(count)) return unavailable
  return new Intl.NumberFormat(language, { maximumFractionDigits: 0 }).format(count)
}

export function formatPossessionValue(seconds: unknown, language: Language, unavailable: string): string {
  if (!isMeasuredNumber(seconds)) return unavailable
  return possessionDuration(seconds, language)
}

export function buildPlayerCardMetrics(
  stats: Stats | null | undefined,
  possessionSeconds: number | null | undefined,
  language: Language,
  labels: PlayerCardLabels,
): PlayerCardMetric[] {
  const unavailable = labels.unavailable
  const metric = (
    id: PlayerCardMetricId,
    label: string,
    value: string,
    available: boolean,
    group: 'core' | 'intensity',
  ): PlayerCardMetric => ({ id, label, value, available, group })

  return [
    metric(
      'distance',
      labels.distance,
      formatDistanceValue(stats?.totalDistance, language, unavailable),
      isMeasuredNumber(stats?.totalDistance),
      'core',
    ),
    metric(
      'speed',
      labels.speed,
      formatSpeedValue(stats?.maxSpeedKmh, language, unavailable),
      isMeasuredNumber(stats?.maxSpeedKmh),
      'core',
    ),
    metric(
      'possession',
      labels.possession,
      formatPossessionValue(possessionSeconds, language, unavailable),
      isMeasuredNumber(possessionSeconds),
      'core',
    ),
    metric(
      'sprints',
      labels.sprints,
      formatCountValue(stats?.sprintCount, language, unavailable),
      isMeasuredNumber(stats?.sprintCount) && Number.isInteger(stats.sprintCount),
      'intensity',
    ),
    metric(
      'highIntensityDistance',
      labels.highIntensityDistance,
      formatDistanceValue(stats?.highIntensityDistance, language, unavailable),
      isMeasuredNumber(stats?.highIntensityDistance),
      'intensity',
    ),
    metric(
      'maxAcceleration',
      labels.maxAcceleration,
      formatAccelerationValue(stats?.maxAcceleration, language, unavailable),
      isMeasuredNumber(stats?.maxAcceleration),
      'intensity',
    ),
    metric(
      'maxDeceleration',
      labels.maxDeceleration,
      formatAccelerationValue(stats?.maxDeceleration, language, unavailable),
      isMeasuredNumber(stats?.maxDeceleration),
      'intensity',
    ),
    metric(
      'accelerationCount',
      labels.accelerationCount,
      formatCountValue(stats?.accelerationCount, language, unavailable),
      isMeasuredNumber(stats?.accelerationCount) && Number.isInteger(stats.accelerationCount),
      'intensity',
    ),
    metric(
      'decelerationCount',
      labels.decelerationCount,
      formatCountValue(stats?.decelerationCount, language, unavailable),
      isMeasuredNumber(stats?.decelerationCount) && Number.isInteger(stats.decelerationCount),
      'intensity',
    ),
  ]
}

export function hasAnyCardData(metrics: PlayerCardMetric[], grid: Grid | null | undefined): boolean {
  if (metrics.some(item => item.available)) return true
  if (grid && grid.grid.some(row => row.some(value => isMeasuredNumber(value) && value > 0))) return true
  return false
}

export type PlayerCardLoaderDeps = {
  fetchStats: (playerId: number, matchId?: string | MatchSession) => Promise<Stats>
  fetchHeatmap: (playerId: number, matchId?: string | MatchSession) => Promise<unknown>
  fetchPossession: (matchId?: string | MatchSession, radius?: number) => Promise<{ id: number; seconds: number }[]>
}

const defaultDeps: PlayerCardLoaderDeps = {
  fetchStats: (playerId, matchId) => query<Stats>('stats', playerId, matchId),
  fetchHeatmap: (playerId, matchId) => query<Grid>('heatmap', playerId, matchId),
  fetchPossession: (matchId, radius) => loadPlayerPossession(matchId, radius, true),
}

export function createPlayerCardLoader(deps: PlayerCardLoaderDeps = defaultDeps) {
  let latestToken = 0
  return {
    async load(
      playerId: number,
      matchId?: string | MatchSession,
      cached?: PlayerCardCached,
      radius?: number,
    ): Promise<{ stale: true } | { stale: false; data: PlayerCardData }> {
      const token = ++latestToken
      const statsPromise = cached?.stats !== undefined
        ? Promise.resolve(cached.stats)
        : deps.fetchStats(playerId, matchId)
      const gridPromise = cached?.grid !== undefined
        ? Promise.resolve(cached.grid === null ? null : validateHeatmapGrid(cached.grid))
        : deps.fetchHeatmap(playerId, matchId).then(raw => validateHeatmapGrid(raw))
      const possessionPromise = cached?.possessionSeconds !== undefined
        ? Promise.resolve(cached.possessionSeconds)
        : deps.fetchPossession(matchId, radius).then(rows => rows.find(row => row.id === playerId)?.seconds ?? null)

      try {
        const [stats, grid, possessionSeconds] = await Promise.all([statsPromise, gridPromise, possessionPromise])
        if (token !== latestToken) return { stale: true }
        return { stale: false, data: { stats, grid, possessionSeconds } }
      } catch (error) {
        if (token !== latestToken) return { stale: true }
        throw error
      }
    },
    cancel() {
      latestToken++
    },
  }
}
