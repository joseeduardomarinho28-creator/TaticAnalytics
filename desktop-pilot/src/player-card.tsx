import {
  ArrowClockwise,
  Flame,
  Gauge,
  Lightning,
  Path,
  SoccerBall,
  Spinner,
  SquaresFour,
  TrendDown,
  TrendUp,
  User,
  Warning,
  X,
} from '@phosphor-icons/react'
import { useEffect, useRef, useState } from 'react'
import type { CSSProperties, KeyboardEvent, ReactNode } from 'react'
import { occupiedZones } from './analytics.ts'
import type { Grid, Player } from './analytics.ts'
import { copy } from './copy.ts'
import type { Language } from './copy.ts'
import { isServerAuthError } from './library.ts'
import type { MatchSession } from './library.ts'
import { libraryCopy } from './library-copy.ts'
import {
  buildPlayerCardMetrics,
  createPlayerCardLoader,
  hasAnyCardData,
  summarizeTopZones,
} from './player-card-model.ts'
import type { PlayerCardCached, PlayerCardData, PlayerCardMetricId } from './player-card-model.ts'
import './player-card.css'

const heatColors = ['#29422e', '#335949', '#54906f', '#d2b35b', '#f48368']

type CardState =
  | { status: 'loading' }
  | { status: 'error'; authFailed: boolean }
  | { status: 'ready'; data: PlayerCardData }

const metricIcons: Record<PlayerCardMetricId, ReactNode> = {
  distance: <Path />,
  speed: <Gauge />,
  possession: <SoccerBall />,
  sprints: <Lightning />,
  highIntensityDistance: <Flame />,
  maxAcceleration: <TrendUp />,
  maxDeceleration: <TrendDown />,
  accelerationCount: <TrendUp />,
  decelerationCount: <TrendDown />,
}

function MiniHeatmap({ data, language }: { data: Grid; language: Language }) {
  const t = copy[language]
  const zones = occupiedZones(data)
  const max = zones[0]?.seconds ?? 0
  const summary = summarizeTopZones(data, language, {
    row: t.row,
    col: t.col,
    noZones: t.noZones,
    topZones: t.topZones,
  })
  return (
    <section className="player-card-mini-heat" aria-label={t.miniHeatmap}>
      <h3>{t.heat}</h3>
      <div
        className="pitch"
        aria-hidden="true"
        style={{ '--cols': data.cols, '--rows': data.rows } as CSSProperties}
      >
        {data.grid.flat().map((value, index) => (
          <span
            key={index}
            style={{
              backgroundColor: value > 0 && max > 0 ? heatColors[Math.ceil((value / max) * 4)] : undefined,
            }}
          />
        ))}
        <div className="markings">
          <i />
          <b />
        </div>
      </div>
      <p className="player-card-mini-peak">{summary}</p>
    </section>
  )
}

function focusableElements(container: HTMLElement): HTMLElement[] {
  return Array.from(
    container.querySelectorAll<HTMLElement>(
      'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    ),
  )
}

export function PlayerCardDialog({
  player,
  teamName,
  language,
  matchId,
  radius,
  cached,
  opener,
  onClose,
  onOpenProfile,
}: {
  player: Player
  teamName: string
  language: Language
  matchId?: string | MatchSession
  radius?: number
  cached?: PlayerCardCached
  opener?: HTMLElement | null
  onClose: () => void
  onOpenProfile?: (id: number) => void
}) {
  const t = { ...copy[language], ...libraryCopy[language] }
  const dialogRef = useRef<HTMLDialogElement>(null)
  const closeButtonRef = useRef<HTMLButtonElement>(null)
  const loaderRef = useRef(createPlayerCardLoader())
  const [attempt, setAttempt] = useState(0)
  const requestKey = `${player.id}:${typeof matchId === 'string' ? matchId : matchId ? 'session' : 'sample'}:${radius ?? 'default'}:${attempt}`
  const [loaded, setLoaded] = useState<{ key: string; state: CardState }>()
  const state: CardState = loaded?.key === requestKey ? loaded.state : { status: 'loading' }

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    if (!dialog.open) dialog.showModal()
    closeButtonRef.current?.focus()
    return () => {
      if (dialog.open) dialog.close()
    }
  }, [])

  useEffect(() => {
    const loader = loaderRef.current
    void loader
      .load(player.id, matchId, cached, radius)
      .then(result => {
        if (!result.stale) setLoaded({ key: requestKey, state: { status: 'ready', data: result.data } })
      })
      .catch(error => {
        setLoaded({ key: requestKey, state: { status: 'error', authFailed: isServerAuthError(error) } })
      })
    return () => {
      loader.cancel()
    }
  }, [player.id, matchId, cached, radius, attempt, requestKey])

  function handleClose() {
    const target = opener
    onClose()
    if (target && target.isConnected) {
      requestAnimationFrame(() => target.focus())
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLDialogElement>) {
    if (event.key !== 'Tab' || !dialogRef.current) return
    const items = focusableElements(dialogRef.current)
    if (!items.length) return
    const first = items[0]
    const last = items[items.length - 1]
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault()
      last.focus()
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault()
      first.focus()
    }
  }

  const metrics =
    state.status === 'ready'
      ? buildPlayerCardMetrics(state.data.stats, state.data.possessionSeconds, language, {
          distance: t.distance,
          speed: t.speed,
          possession: t.timeOnBall,
          sprints: t.sprints,
          highIntensityDistance: t.highIntensityDistance,
          maxAcceleration: t.maxAcceleration,
          maxDeceleration: t.maxDeceleration,
          accelerationCount: t.accelerationCount,
          decelerationCount: t.decelerationCount,
          unavailable: t.unavailable,
        })
      : []

  const coreMetrics = metrics.filter(item => item.group === 'core')
  const intensityMetrics = metrics.filter(item => item.group === 'intensity')
  const empty = state.status === 'ready' && !hasAnyCardData(metrics, state.data.grid)

  return (
    <dialog
      ref={dialogRef}
      className="player-card-dialog"
      role="dialog"
      aria-modal="true"
      aria-labelledby="player-card-title"
      onClose={handleClose}
      onKeyDown={handleKeyDown}
    >
      <div className="player-card-body">
        <header className="player-card-head">
          <div>
            <h2 id="player-card-title">
              {t.player} {player.id}
            </h2>
            <p>{teamName}</p>
          </div>
          <div className="player-card-actions">
            {onOpenProfile && (
              <button
                type="button"
                onClick={() => {
                  dialogRef.current?.close()
                  onOpenProfile(player.id)
                }}
              >
                <User />
                {t.open}
              </button>
            )}
            <button
              ref={closeButtonRef}
              type="button"
              aria-label={t.close}
              onClick={() => dialogRef.current?.close()}
            >
              <X />
              {t.close}
            </button>
          </div>
        </header>

        {state.status === 'loading' ? (
          <div className="state">
            <p role="status">
              <Spinner size={20} />
              {t.loading}
            </p>
          </div>
        ) : state.status === 'error' ? (
          <div className="state">
            <p role="alert">
              <Warning size={24} />
              {state.authFailed ? t.serverAuthFailed : t.error}
            </p>
            <button type="button" onClick={() => setAttempt(value => value + 1)}>
              <ArrowClockwise />
              {t.retry}
            </button>
          </div>
        ) : empty ? (
          <div className="state">
            <p role="status">
              <SquaresFour size={20} />
              {t.playerCardEmpty}
            </p>
          </div>
        ) : (
          <>
            <div className="player-card-top">
              <dl className="player-card-metrics">
                {coreMetrics.map(item => (
                  <div key={item.id}>
                    <dt>
                      {metricIcons[item.id]}
                      {item.label}
                    </dt>
                    <dd className={item.available ? undefined : 'metric-unavailable'}>{item.value}</dd>
                  </div>
                ))}
              </dl>
              {state.data.grid && <MiniHeatmap data={state.data.grid} language={language} />}
            </div>

            <dl className="player-card-metrics">
              {intensityMetrics.map(item => (
                <div key={item.id}>
                  <dt>
                    {metricIcons[item.id]}
                    {item.label}
                  </dt>
                  <dd className={item.available ? undefined : 'metric-unavailable'}>{item.value}</dd>
                </div>
              ))}
            </dl>

            <p className="player-card-honesty">{t.playerCardHonesty}</p>
          </>
        )}
      </div>
    </dialog>
  )
}
