// Gating, frame timing and position windows for the player rings. Disk and API data are untrusted.
import { invoke } from '@tauri-apps/api/core'
import { rethrowInvokeError } from './library.ts'
import type { MatchSession } from './library.ts'
import type { Camera, Matrix3 } from './ring-projection.ts'
import type { Language } from './copy.ts'

export type Calibration = Camera & { fps: number; times?: readonly number[]; matrices: ReadonlyMap<number, Matrix3> }
export type CalibrationState =
  | { status: 'loading' }
  | { status: 'available'; verified: boolean; calibration: Calibration }
  | { status: 'disabled'; reason: string }

const finite = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value)
const whole = (value: unknown, max: number): value is number =>
  Number.isInteger(value) && (value as number) >= 1 && (value as number) <= max

/** Validates the `library_calibration` response. Frames without a matrix are simply left out. */
export function readCalibration(response: unknown): CalibrationState {
  const invalid = { status: 'disabled', reason: 'invalidCalibration' } as const
  const value = response as Record<string, any> | null
  if (value?.status === 'disabled') {
    return typeof value.reason === 'string' ? { status: 'disabled', reason: value.reason } : invalid
  }
  const data = value?.calibration
  if (value?.status !== 'available' || !data || typeof data !== 'object') return invalid
  const { width, height, fps } = data?.video ?? {}
  const k1 = data?.lens?.k1
  if (data.schema_version !== 1 || !whole(width, 16384) || !whole(height, 16384) ||
      !finite(fps) || fps <= 0 || fps > 1000 || !finite(k1) || Math.abs(k1) > 0.25 ||
      data.lens?.width !== width || data.lens.height !== height ||
      !Array.isArray(data.frames) || data.frames.length > 350000) return invalid
  const matrices = new Map<number, Matrix3>()
  for (const frame of data.frames) {
    const matrix = frame?.matrix_undistorted_pixel_to_metre
    if (!whole(frame?.frame_index, 350000)) return invalid
    if (matrix === null) continue
    if (!Array.isArray(matrix) || matrix.length !== 3 ||
        !matrix.every(row => Array.isArray(row) && row.length === 3 && row.every(finite))) return invalid
    matrices.set(frame.frame_index, matrix)
  }
  const times = value.presentationTimes
  const frameCount = data.video.frame_count
  const validTimes = whole(frameCount, 350000) && Array.isArray(times) && times.length === frameCount &&
    times.every((time, index) => finite(time) && time >= 0 && (index === 0 || time - times[index - 1] > 0.000002))
  return { status: 'available', verified: value.videoVerified === true,
    calibration: { width, height, k1, fps, matrices, times: validTimes ? times : undefined } }
}

export type RingReason = 'loading' | 'annotated' | 'noCalibration' | 'notOriginal' | 'videoMismatch'
  | 'invalid' | 'tooLarge' | 'sizeMismatch' | 'fpsMismatch' | 'failed' | 'timeline' | 'playback' | 'unsupported'

const disabledReasons: Record<string, RingReason> = {
  missingCalibration: 'noCalibration', unknownMatch: 'noCalibration', videoUnavailable: 'notOriginal',
  videoMismatch: 'videoMismatch', calibrationTooLarge: 'tooLarge', readFailed: 'failed',
}

/** Why rings cannot be drawn, or null when every condition holds. */
export function ringReason({ variant, state, size, fps, frameCallbacks }: {
  /** Whether the engine reports each presented frame (`requestVideoFrameCallback`). */
  frameCallbacks: boolean
  variant: 'original' | 'annotated'
  state: CalibrationState
  size?: { width: number; height: number }
  fps?: number | null
}): RingReason | null {
  if (variant !== 'original') return 'annotated'
  if (!frameCallbacks) return 'unsupported'
  if (state.status === 'loading') return 'loading'
  if (state.status === 'disabled') {
    return Object.hasOwn(disabledReasons, state.reason) ? disabledReasons[state.reason] : 'invalid'
  }
  if (!state.verified) return 'notOriginal'
  if (!state.calibration.times) return 'timeline'
  const { calibration } = state
  if (!finite(fps) || Math.abs(fps - calibration.fps) > 0.001) return 'fpsMismatch'
  if (!size) return 'loading'
  return size.width === calibration.width && size.height === calibration.height ? null : 'sizeMismatch'
}

/** Finds the reported PTS, allowing one microsecond for browser timestamp rounding. */
export function presentedFrame(mediaTime: number, times: readonly number[]) {
  if (!finite(mediaTime) || mediaTime < 0) return
  const tolerance = 0.000001
  let low = 0
  let high = times.length
  while (low < high) {
    const middle = Math.floor((low + high) / 2)
    if (times[middle] < mediaTime - tolerance) low = middle + 1
    else high = middle
  }
  return times[low] <= mediaTime + tolerance ? low + 1 : undefined
}

export type Position = { id: number; teamId: 1 | 2 | null; x: number; y: number }
export type Frames = ReadonlyMap<number, readonly Position[]>

export const WINDOW_FRAMES = 300
export const windowStart = (frame: number) => Math.floor((frame - 1) / WINDOW_FRAMES) * WINDOW_FRAMES + 1

/** Keeps only players with a usable position. Anything else in the payload is dropped. */
export function readFrames(payload: unknown, from: number, to: number): Frames {
  const frames = (payload as { frames?: unknown } | null)?.frames
  if (!Array.isArray(frames) || frames.length > WINDOW_FRAMES) throw new Error('Invalid frame positions')
  return new Map(frames.flatMap(frame => {
    const id = frame?.frame_id
    if (!Number.isInteger(id) || id < from || id > to || !Array.isArray(frame.entities)) return []
    const players = (frame.entities as any[]).slice(0, 200).flatMap((entity): Position[] =>
      entity?.type === 'player' && Number.isInteger(entity.id) && entity.id >= 0 && entity.id <= 2147483647 &&
      finite(entity.x) && finite(entity.y) && Math.abs(entity.x) <= 1000 && Math.abs(entity.y) <= 1000
        ? [{ id: entity.id, x: entity.x, y: entity.y,
          teamId: entity.team_id === 1 || entity.team_id === 2 ? entity.team_id : null }] : [])
    return [[id as number, players] as const]
  }))
}

export function loadFrames(session: MatchSession, from: number, to: number): Promise<Frames> {
  return session.run(async matchId => {
    try {
      return readFrames(await invoke('analytics', { view: 'frames', matchId, from, to }), from, to)
    } catch (error) {
      rethrowInvokeError(error)
    }
  })
}

const CACHED_WINDOWS = 4
const MAX_REQUESTS = 3

/**
 * Fetches position windows ahead of playback. A request that is no longer wanted is cancelled: its
 * signal aborts and its result is discarded. A running native command cannot be interrupted, so the
 * number of unfinished requests is bounded while the user scrubs.
 */
export class FrameWindows {
  private readonly cache = new Map<number, Frames>()
  private readonly pending = new Map<number, AbortController>()
  private readonly errors = new Set<number>()
  private running = 0
  private wanted: number[] = []
  private disposed = false
  private readonly load: (from: number, to: number, signal: AbortSignal) => Promise<Frames>
  private readonly changed: () => void

  constructor(load: (from: number, to: number, signal: AbortSignal) => Promise<Frames>, changed: () => void) {
    this.load = load
    this.changed = changed
  }

  update(frame: number) {
    // The window right after the current one, at any playback rate.
    this.wanted = [windowStart(frame), windowStart(frame) + WINDOW_FRAMES]
    for (const [start, controller] of this.pending) {
      if (!this.wanted.includes(start)) {
        controller.abort()
        this.pending.delete(start)
      }
    }
    this.request()
  }

  players(frame: number) {
    return this.cache.get(windowStart(frame))?.get(frame)
  }

  failed(frame: number) {
    return this.errors.has(windowStart(frame))
  }

  retry() {
    if (!this.errors.size) return
    this.errors.clear()
    this.request()
    this.changed()
  }

  dispose() {
    this.disposed = true
    for (const controller of this.pending.values()) controller.abort()
    this.pending.clear()
  }

  private request() {
    for (const start of this.wanted) {
      if (this.disposed || this.running >= MAX_REQUESTS) return
      if (this.cache.has(start) || this.pending.has(start) || this.errors.has(start)) continue
      const controller = new AbortController()
      this.pending.set(start, controller)
      this.running++
      const settle = (frames?: Frames) => {
        this.running--
        if (this.disposed) return
        if (!controller.signal.aborted) {
          this.pending.delete(start)
          if (frames) this.store(start, frames)
          else this.errors.add(start)
          this.changed()
        }
        this.request()
      }
      this.load(start, start + WINDOW_FRAMES - 1, controller.signal).then(settle, () => settle())
    }
  }

  private store(start: number, frames: Frames) {
    this.cache.set(start, frames)
    for (const key of this.cache.keys()) {
      if (this.cache.size <= CACHED_WINDOWS) break
      if (!this.wanted.includes(key)) this.cache.delete(key)
    }
  }
}

const reimport = {
  'pt-BR': 'Exclua a partida e importe de novo pela pasta local.',
  en: 'Delete and import the match again from the local folder.',
}

export const ringCopy: Record<Language, {
  toggle: string; team: (name: string, dashed: boolean) => string; keyboard: string
  positionsFailed: string; retry: string; player: string
  reasons: Record<RingReason, string>
}> = {
  'pt-BR': {
    toggle: 'Anéis dos jogadores',
    team: (name, dashed) => `${name}: anel ${dashed ? 'tracejado' : 'contínuo'}`,
    keyboard: 'Sem o mouse, abra o mesmo cartão pelo Ranking.',
    positionsFailed: 'Não foi possível carregar as posições deste trecho.',
    retry: 'Tentar novamente',
    player: 'Jogador',
    reasons: {
      loading: 'Preparando os anéis…',
      annotated: 'Os anéis aparecem somente no vídeo Original.',
      noCalibration: `Sem anéis: esta partida não tem calibração. Se ela foi importada antes de a calibração existir, exclua a partida e importe de novo pela pasta local.`,
      notOriginal: 'Sem anéis: associe o arquivo do vídeo original usado na análise.',
      videoMismatch: 'Sem anéis: o vídeo associado não é o mesmo da calibração.',
      invalid: `Sem anéis: a calibração desta partida não confere com os dados. ${reimport['pt-BR']}`,
      tooLarge: 'Sem anéis: a calibração desta partida é grande demais para o aplicativo.',
      sizeMismatch: 'Sem anéis: a resolução do vídeo não confere com a calibração.',
      fpsMismatch: 'Sem anéis: a taxa de quadros da análise não confere com a calibração.',
      failed: 'Sem anéis: não foi possível ler a calibração.',
      timeline: 'Sem anéis: não dá para confirmar que os quadros deste vídeo correspondem aos da calibração. Use um MP4 ou MOV sem rotação, com tempos de apresentação e contagem de quadros verificáveis.',
      playback: 'Sem anéis: o vídeo não pode ser reproduzido.',
      unsupported: 'Sem anéis: este componente de vídeo não informa qual quadro está na tela. Atualize o Microsoft Edge WebView2.',
    },
  },
  en: {
    toggle: 'Player rings',
    team: (name, dashed) => `${name}: ${dashed ? 'dashed' : 'solid'} ring`,
    keyboard: 'Without a mouse, open the same card from the Ranking.',
    positionsFailed: 'The positions for this part could not be loaded.',
    retry: 'Try again',
    player: 'Player',
    reasons: {
      loading: 'Preparing the rings…',
      annotated: 'Rings appear only on the Original video.',
      noCalibration: `No rings: this match has no calibration. If it was imported before calibration existed, delete and import the match again from the local folder.`,
      notOriginal: 'No rings: associate the original video file used in the analysis.',
      videoMismatch: 'No rings: the associated video is not the one that was calibrated.',
      invalid: `No rings: this match's calibration does not agree with its data. ${reimport.en}`,
      tooLarge: "No rings: this match's calibration is too large for the app.",
      sizeMismatch: 'No rings: the video resolution does not match the calibration.',
      fpsMismatch: 'No rings: the analysis frame rate does not match the calibration.',
      failed: 'No rings: the calibration could not be read.',
      timeline: 'No rings: this video cannot be confirmed to match the calibrated frames. Use an MP4 or MOV without rotation and with verifiable presentation times and frame count.',
      playback: 'No rings: the video cannot be played.',
      unsupported: 'No rings: this video component does not report which frame is on screen. Update Microsoft Edge WebView2.',
    },
  },
}
