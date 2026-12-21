import { invoke } from '@tauri-apps/api/core'
import { useEffect, useId, useRef, useState } from 'react'
import type { RefObject } from 'react'
import { flushSync } from 'react-dom'
import type { Language } from './copy'
import type { MatchSession } from './library'
import { FrameWindows, frameForCurrentTime, loadFrames, presentedFrame, readCalibration, ringCopy } from './ring-data'
import type { Calibration, CalibrationState } from './ring-data'
import { createProjector, markerPath, ringPath } from './ring-projection'
import type { ResolvedTeamColors } from './team-colors'
import { teamColorVars } from './team-color-ui'

export type RingOptions = {
  session: MatchSession
  colors: ResolvedTeamColors
  teamName: (id: number | null) => string
  selected?: number
  open: (id: number, opener?: HTMLElement | null) => void
}

/** Asks again whenever `revision` changes, which happens when the linked video changes. */
export function useCalibration(id: string | undefined, revision: number): CalibrationState {
  const key = `${id}:${revision}`
  const [response, setResponse] = useState<{ key: string; state: CalibrationState }>()
  useEffect(() => {
    if (!id) return
    let active = true
    void invoke('library_calibration', { id }).then(readCalibration)
      .catch((): CalibrationState => ({ status: 'disabled', reason: 'readFailed' }))
      .then(state => { if (active) setResponse({ key, state }) })
    return () => { active = false }
  }, [id, key])
  return response?.key === key ? response.state : { status: 'loading' }
}

export function RingOverlay({ video, calibration, language, options, opener, hidden }: {
  hidden: boolean
  video: RefObject<HTMLVideoElement | null>
  calibration: Calibration
  language: Language
  options: RingOptions
  opener: RefObject<HTMLElement | null>
}) {
  const t = ringCopy[language]
  const [frame, setFrame] = useState<number>()
  const [, setLoaded] = useState(0)
  const windows = useRef<FrameWindows>(undefined)
  const clip = useId()
  const { session } = options

  useEffect(() => {
    const node = video.current
    if (!node) return
    const store = new FrameWindows((from, to) => loadFrames(session, from, to), () => setLoaded(value => value + 1))
    windows.current = store
    let callback = 0
    function present(next: number | undefined) {
      if (next !== undefined) store.update(next)
      setFrame(next)
    }
    const fromClock = () => {
      if (node.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA) {
        present(frameForCurrentTime(node.currentTime, calibration.fps))
      }
    }
    // With frame callbacks, only the presented frame says what is on screen.
    const retry = () => store.retry()
    const frames = 'requestVideoFrameCallback' in node
    if (frames) {
      const onFrame: VideoFrameRequestCallback = (_, metadata) => {
        // Commit before this repaint so the rings do not trail the picture.
        flushSync(() => present(presentedFrame(metadata.mediaTime, calibration.fps)))
        callback = node.requestVideoFrameCallback(onFrame)
      }
      callback = node.requestVideoFrameCallback(onFrame)
      // A paused frame shown before this subscription is presented again by seeking in place.
      if (node.paused && node.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA) {
        const time = node.currentTime
        node.currentTime = time
      }
    } else {
      const element: HTMLVideoElement = node
      const tick = () => {
        if (!element.seeking) fromClock()
        callback = requestAnimationFrame(tick)
      }
      callback = requestAnimationFrame(tick)
    }
    node.addEventListener('seeked', retry)
    node.addEventListener('play', retry)
    return () => {
      if (frames) node.cancelVideoFrameCallback(callback)
      else cancelAnimationFrame(callback)
      node.removeEventListener('seeked', retry)
      node.removeEventListener('play', retry)
      store.dispose()
    }
  }, [video, calibration, session])

  const matrix = frame === undefined ? undefined : calibration.matrices.get(frame)
  const project = matrix && createProjector(matrix, calibration)
  const players = frame === undefined ? undefined : windows.current?.players(frame)
  const failed = frame !== undefined && windows.current?.failed(frame)

  return <>
    {/* Pointer shortcut only: keyboard and screen reader users reach the players through the lists. */}
    <svg className="ring-overlay" aria-hidden="true" focusable="false" data-frame={frame}
      style={hidden ? { display: 'none' } : undefined}
      viewBox={`-0.5 -0.5 ${calibration.width} ${calibration.height}`} preserveAspectRatio="xMidYMid meet">
      <clipPath id={clip}>
        <rect x="-0.5" y="-0.5" width={calibration.width} height={calibration.height} />
      </clipPath>
      <g clipPath={`url(#${clip})`}>
        {project && players?.map(player => {
          const path = ringPath(project, calibration, player.x, player.y)
          if (!path) return null
          const color = player.teamId ? options.colors[player.teamId] : undefined
          const selected = player.id === options.selected
          // A shape no team uses marks the selected player and leaves the team pattern intact.
          const marker = selected && markerPath(project, player.x, player.y)
          const pattern = player.teamId === 2 ? ' ring-dashed' : player.teamId ? '' : ' ring-dotted'
          return <g key={player.id} className={`ring${pattern}${selected ? ' ring-selected' : ''}`}
            style={color && teamColorVars(color)} data-player={player.id}
            onClick={() => options.open(player.id, opener.current)}>
            <title>{`${t.player} ${player.id} · ${options.teamName(player.teamId)}`}</title>
            <path className="ring-outline" d={path} />
            <path className="ring-line" d={path} />
            {marker && <path className="ring-marker" d={marker} />}
          </g>
        })}
      </g>
    </svg>
    {failed && !hidden && <p className="video-status ring-error" role="alert">{t.positionsFailed}
      <button type="button" onClick={() => windows.current?.retry()}>{t.retry}</button></p>}
  </>
}
