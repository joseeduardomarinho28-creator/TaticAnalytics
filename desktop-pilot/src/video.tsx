import { convertFileSrc, invoke } from '@tauri-apps/api/core'
import { ArrowsIn, ArrowsOut, CircleDashed, LinkSimple, Pause, Play, SpeakerHigh, SpeakerSlash,
  UserFocus, VideoCamera, Warning } from '@phosphor-icons/react'
import { useEffect, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import type { Language } from './copy'
import type { TrackingTiming } from './library'
import { ringCopy, ringReason } from './ring-data'
import { RingOverlay, useCalibration } from './ring-overlay'
import type { RingOptions } from './ring-overlay'
import { teamColorVars } from './team-color-ui'
import { playbackClock, segmentTiming, switchTime } from './video-timing'

const labels = {
  'pt-BR': {
    title: 'Vídeo da partida', optional: 'Vídeos opcionais', original: 'Original', annotated: 'Anotado',
    missing: 'Nenhum arquivo associado.', moved: 'Arquivo movido, excluído ou inacessível.',
    codec: 'Não foi possível reproduzir o vídeo. Tente um MP4 com H.264 ou um WebM.',
    loading: 'Carregando vídeo…', choose: 'Associar vídeo', replace: 'Localizar ou substituir',
    remove: 'Remover associação', error: 'Não foi possível atualizar o vídeo.',
    offset: 'Início do trecho neste vídeo (s)', save: 'Salvar início', jump: 'Ir ao início do trecho',
    range: 'Duração do trecho analisado', unknown: 'Duração do trecho indisponível no JSON.',
    fullscreen: 'Tela cheia', exitFullscreen: 'Sair da tela cheia', fullscreenError: 'Não foi possível alternar a tela cheia.',
    play: 'Reproduzir', pause: 'Pausar', seek: 'Posição do vídeo', volume: 'Volume',
    mute: 'Silenciar', unmute: 'Ativar som', transport: 'Controles de reprodução', segment: 'Trecho',
    settings: 'Ajustes do vídeo',
  },
  'en': {
    title: 'Match video', optional: 'Optional videos', original: 'Original', annotated: 'Annotated',
    missing: 'No file is associated.', moved: 'The file was moved, deleted, or cannot be accessed.',
    codec: 'This video could not be played. Try H.264 MP4 or WebM.',
    loading: 'Loading video…', choose: 'Associate video', replace: 'Locate or replace',
    remove: 'Remove association', error: 'The video could not be updated.',
    offset: 'Segment start in this video (s)', save: 'Save start', jump: 'Go to segment start',
    range: 'Analysed segment duration', unknown: 'Segment duration is unavailable in the JSON.',
    fullscreen: 'Fullscreen', exitFullscreen: 'Exit fullscreen', fullscreenError: 'Fullscreen could not be toggled.',
    play: 'Play', pause: 'Pause', seek: 'Playback position', volume: 'Volume',
    mute: 'Mute', unmute: 'Unmute', transport: 'Playback controls', segment: 'Segment',
    settings: 'Video settings',
  },
}
const variants = ['original', 'annotated'] as const
type Variant = typeof variants[number]
type Link = { name: string; available: boolean }
type Info = Partial<Record<Variant, Link>> & { originalOffset: number | null; annotatedOffset: number | null }
// The rings choice is kept in memory only, for as long as the window is open.
let ringsWanted = true

export function MatchVideo({ id, language, timing, importing = false, onBusy, rings, active = true }: {
  id: string; language: Language; timing?: TrackingTiming; importing?: boolean; onBusy?: (busy: boolean) => void
  rings?: RingOptions
  active?: boolean
}) {
  const t = labels[language]
  const [info, setInfo] = useState<Info>()
  const [variant, select] = useState<Variant>('original')
  const [problem, setProblem] = useState<'moved' | 'codec'>()
  const [failed, setFailed] = useState(false)
  const [loading, setLoading] = useState(true)
  const [fullscreen, setFullscreen] = useState(false)
  const [fullscreenFailed, setFullscreenFailed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [revision, revise] = useState(() => crypto.randomUUID())
  const [offsetDraft, setOffsetDraft] = useState<string>()
  const player = useRef<HTMLVideoElement>(null)
  const playerShell = useRef<HTMLDivElement>(null)
  const fullscreenButton = useRef<HTMLButtonElement>(null)
  const position = useRef<number | undefined>(undefined)
  const resume = useRef(false)
  const [sound, setSound] = useState({ volume: 1, muted: false })
  const [playback, setPlayback] = useState({ current: 0, duration: 0, playing: false })
  const segment = segmentTiming(timing)
  const offsetFor = (kind: Variant) => info?.[`${kind}Offset`] ?? (kind === 'original' ? segment?.start ?? 0 : 0)
  const offset = offsetFor(variant)
  const linked = info?.[variant]
  const silent = sound.muted || sound.volume === 0
  const [linkRevision, setLinkRevision] = useState(0)
  const calibration = useCalibration(rings && id, linkRevision)
  const [size, setSize] = useState<{ width: number; height: number }>()
  const [showRings, setShowRings] = useState(ringsWanted)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const ringToggle = useRef<HTMLButtonElement>(null)
  const settingsSummary = useRef<HTMLElement>(null)
  const unavailable = variant === 'original' && problem ? 'playback'
    : ringReason({ variant, state: calibration, size, fps: timing?.fps,
      frameCallbacks: 'requestVideoFrameCallback' in HTMLVideoElement.prototype })
  const mounted = Boolean(linked?.available && !problem)
  const status = problem ? t[problem] : !info ? (failed ? undefined : t.loading) :
    !linked ? t.missing : !linked.available ? t.moved : loading ? t.loading : undefined

  useEffect(() => {
    let active = true
    void invoke<Info>('video_info', { id }).then(value => {
      if (active) setInfo(value)
    }).catch(() => { if (active) setFailed(true) })
    return () => { active = false }
  }, [id])

  useEffect(() => {
    if (active) return
    resume.current = false
    player.current?.pause()
  }, [active])

  async function toggleFullscreen(enabled: boolean) {
    setFullscreenFailed(false)
    try {
      await invoke('video_fullscreen', { enabled })
      setFullscreen(enabled)
      fullscreenButton.current?.focus()
    } catch {
      setFullscreenFailed(true)
    }
  }

  useEffect(() => {
    if (!fullscreen) return
    // A dialog opened over the fullscreen player, such as a player card, keeps its own keys and focus.
    const inDialog = (target: EventTarget | null) => target instanceof Element && Boolean(target.closest('dialog[open]'))
    function escape(event: KeyboardEvent) {
      if (event.key === 'Escape' && !inDialog(event.target)) {
        event.preventDefault()
        void toggleFullscreen(false)
      }
    }
    function keepFocus(event: FocusEvent) {
      const button = fullscreenButton.current
      if (button && event.target instanceof Node && !playerShell.current?.contains(event.target) &&
          !inDialog(event.target)) button.focus()
    }
    document.addEventListener('keydown', escape)
    document.addEventListener('focusin', keepFocus)
    return () => {
      document.removeEventListener('keydown', escape)
      document.removeEventListener('focusin', keepFocus)
      void invoke('video_fullscreen', { enabled: false }).catch(console.error)
    }
  }, [fullscreen])

  function remember() {
    if (player.current && player.current.readyState > 0) {
      position.current = player.current.currentTime - offset
      resume.current = !player.current.paused && !player.current.ended
    }
  }

  function resetSource() {
    setProblem(undefined)
    setLoading(true)
    setSize(undefined)
    setPlayback({ current: 0, duration: 0, playing: false })
    revise(crypto.randomUUID())
  }

  function syncPlayback(video: HTMLVideoElement) {
    setPlayback({ current: video.currentTime, duration: Number.isFinite(video.duration) ? video.duration : 0,
      playing: !video.paused && !video.ended })
  }

  function togglePlayback() {
    const video = player.current
    if (!video) return
    if (video.paused) void video.play().catch(() => syncPlayback(video))
    else video.pause()
  }

  function setVolume(volume: number) {
    if (!player.current) return
    player.current.volume = volume
    player.current.muted = false
  }

  function seekTo(seconds: number) {
    if (!player.current) return
    player.current.currentTime = switchTime(seconds, 0, playback.duration)
    syncPlayback(player.current)
  }

  async function change(command: string, args: object, reload: boolean) {
    setBusy(true)
    onBusy?.(true)
    setFailed(false)
    try {
      const changed = await invoke(command, { id, ...args })
      if (changed === false) return
      if (reload) remember()
      setInfo(await invoke<Info>('video_info', { id }))
      if (reload) {
        resetSource()
        setLinkRevision(value => value + 1)
      }
      setOffsetDraft(undefined)
    } catch {
      setFailed(true)
    } finally {
      setBusy(false)
      onBusy?.(false)
    }
  }

  function association(kind: Variant) {
    const link = info?.[kind]
    return <div className="video-association" key={kind}>
      {importing && <strong>{t[kind]}</strong>}
      {link && <span title={link.name}>{link.name}</span>}
      <button className="button" type="button" disabled={busy}
        onClick={() => void change('choose_video', { variant: kind }, true)}>
        <LinkSimple aria-hidden />{link ? t.replace : t.choose}
      </button>
      {link && <button className="button" type="button" disabled={busy}
        onClick={() => void change('remove_video', { variant: kind }, true)}>{t.remove}</button>}
    </div>
  }

  const ringControls = rings && <div className="video-rings">
    <button type="button" ref={ringToggle} aria-pressed={showRings && !unavailable} disabled={Boolean(unavailable)}
      onClick={() => {
        ringsWanted = !showRings
        setShowRings(ringsWanted)
      }}><CircleDashed aria-hidden />{ringCopy[language].toggle}</button>
    {unavailable ? <p role="status">{ringCopy[language].reasons[unavailable]}</p> : showRings && <>
      <ul>{([1, 2] as const).map(team => <li key={team}>
        <svg className={team === 2 ? 'ring ring-dashed' : 'ring'} style={teamColorVars(rings.colors[team])}
          viewBox="0 0 28 14" width="28" height="14" aria-hidden="true">
          <ellipse className="ring-outline" cx="14" cy="7" rx="11" ry="4.5" />
          <ellipse className="ring-line" cx="14" cy="7" rx="11" ry="4.5" />
        </svg>{ringCopy[language].team(rings.teamName(team), team === 2)}
      </li>)}</ul>
      <p>{ringCopy[language].keyboard}</p>
    </>}
  </div>

  return <section className={importing ? 'match-video import-videos' : 'match-video'} aria-label={importing ? t.optional : t.title}>
    {importing ? <>
      <div className="video-heading">
        <h2>{t.optional}</h2>
      </div>
      {failed && <p role="alert">{t.error}</p>}
      {variants.map(association)}
    </> : <div className="video-stage">
      <div className="video-heading">
        <h2>{t.title}</h2>
        <div role="group" aria-label={t.title}>
          {variants.map(kind => <button className="button" key={kind} type="button" disabled={busy}
            aria-pressed={variant === kind} onClick={() => {
              if (variant === kind) return
              remember()
              setOffsetDraft(undefined)
              select(kind)
              resetSource()
            }}>{kind === 'original' ? <VideoCamera aria-hidden /> : <UserFocus aria-hidden />}{t[kind]}</button>)}
        </div>
      </div>
      {failed && <p role="alert">{t.error}</p>}
      <div className={fullscreen ? 'video-player video-fullscreen' : 'video-player'} ref={playerShell}
        role={fullscreen ? 'dialog' : undefined} aria-modal={fullscreen || undefined}
        aria-label={fullscreen ? t.title : undefined}>
        <div className="video-surface">
          {linked?.available && !problem && <video key={`video:${revision}`} ref={player} preload="metadata" playsInline
            disablePictureInPicture lang={language} aria-label={`${t.title} · ${t[variant]}`}
            src={`${convertFileSrc(`${id}/${variant}`, 'match-video').replace('%2F', '/')}?v=${revision}`}
            onLoadedMetadata={event => {
              const node = event.currentTarget
              node.currentTime = switchTime(position.current ?? 0, offset, node.duration)
              Object.assign(node, sound)
              syncPlayback(node)
              setSize({ width: node.videoWidth, height: node.videoHeight })
              if (active && resume.current) void node.play().catch(() => syncPlayback(node))
            }}
            onVolumeChange={event => setSound({ volume: event.currentTarget.volume, muted: event.currentTarget.muted })}
            onTimeUpdate={event => syncPlayback(event.currentTarget)}
            onDurationChange={event => syncPlayback(event.currentTarget)}
            onPlay={event => syncPlayback(event.currentTarget)}
            onPause={event => syncPlayback(event.currentTarget)}
            onEnded={event => syncPlayback(event.currentTarget)}
            onCanPlay={() => setLoading(false)}
            onWaiting={() => setLoading(true)}
            onError={() => {
              const sourceRevision = revision
              void invoke<Info>('video_info', { id }).then(value => {
                if (player.current?.dataset.revision === sourceRevision) {
                  setProblem(value[variant]?.available ? 'codec' : 'moved')
                }
              }).catch(() => {
                if (player.current?.dataset.revision === sourceRevision) setProblem('codec')
              })
            }} data-revision={revision} />}
          {rings && mounted && !unavailable && calibration.status === 'available' &&
            // Stays mounted while hidden, so it keeps following the presented frames.
            <RingOverlay key={`rings:${revision}`} video={player} calibration={calibration.calibration}
              language={language} options={rings} opener={fullscreen || settingsOpen ? ringToggle : settingsSummary} hidden={!showRings} />}
          {status && <p className="video-status" role="status">
            {status !== t.loading && <Warning aria-hidden />}{status}
          </p>}
          {fullscreenFailed && <p className="video-status" role="alert">{t.fullscreenError}</p>}
        </div>
        {(fullscreen || linked?.available && !problem) && <div className="video-transport" role="group" aria-label={t.transport}>
          <input className="video-seek" type="range" min="0" max={playback.duration || 1} step="0.01"
            style={{ '--played': `${playback.duration ? Math.min(100, playback.current / playback.duration * 100) : 0}%` } as CSSProperties}
            disabled={!playback.duration || Boolean(problem)}
            value={Math.min(playback.current, playback.duration)} aria-label={t.seek}
            aria-valuetext={`${playbackClock(playback.current)} / ${playbackClock(playback.duration)}`}
            onChange={event => seekTo(event.currentTarget.valueAsNumber)}
            onKeyDown={event => {
              const backward = event.key === 'ArrowLeft' || event.key === 'ArrowDown'
              if (backward || event.key === 'ArrowRight' || event.key === 'ArrowUp') {
                event.preventDefault()
                seekTo(playback.current + (backward ? -5 : 5))
              }
            }} />
          <div className="video-transport-row">
            <button type="button" aria-label={playback.playing ? t.pause : t.play}
              disabled={!playback.duration || Boolean(problem)} onClick={togglePlayback}>
              {playback.playing ? <Pause aria-hidden /> : <Play aria-hidden />}
            </button>
            <span className="video-clock">{playbackClock(playback.current)} / {playbackClock(playback.duration)}</span>
            {segment && <span className="video-segment">{t.segment} {playbackClock(offset)}–{playbackClock(offset + segment.duration)}</span>}
            <div className="video-audio">
              <button type="button" aria-label={silent ? t.unmute : t.mute} disabled={Boolean(problem)}
                onClick={() => {
                  if (!player.current) return
                  if (!sound.volume) setVolume(0.5)
                  else player.current.muted = !player.current.muted
                }}>
                {silent ? <SpeakerSlash aria-hidden /> : <SpeakerHigh aria-hidden />}
              </button>
              <input className="video-volume" type="range" min="0" max="100" step="1"
                value={sound.muted ? 0 : Math.round(sound.volume * 100)} aria-label={t.volume} disabled={Boolean(problem)}
                onChange={event => setVolume(event.currentTarget.valueAsNumber / 100)} />
            </div>
            <button type="button" ref={fullscreenButton} aria-label={fullscreen ? t.exitFullscreen : t.fullscreen}
              title={fullscreen ? t.exitFullscreen : t.fullscreen}
              onClick={() => void toggleFullscreen(!fullscreen)}>
              {fullscreen ? <ArrowsIn aria-hidden /> : <ArrowsOut aria-hidden />}
            </button>
          </div>
        </div>}
        {fullscreen && ringControls}
      </div>
      <details className="video-settings" onToggle={event => setSettingsOpen(event.currentTarget.open)}>
        <summary ref={settingsSummary}>{t.settings}</summary>
        <div className="video-settings-body">
          {!fullscreen && ringControls}
          {association(variant)}
          <div className="video-alignment">
            <label>{t.offset}
              <input type="number" min="0" step="any" value={offsetDraft ?? offset}
                onChange={event => setOffsetDraft(event.currentTarget.value)} />
            </label>
            <button className="button" type="button" disabled={busy || !offsetDraft?.trim() ||
              !Number.isFinite(Number(offsetDraft)) || Number(offsetDraft) < 0}
              onClick={() => void change('video_offset', { variant, offset: Number(offsetDraft) }, false)}>{t.save}</button>
            <button className="button" type="button" disabled={!linked?.available || Boolean(problem) || loading}
              onClick={() => {
                if (player.current) player.current.currentTime = switchTime(0, offset, player.current.duration)
              }}>{t.jump}</button>
            <span>{segment ? `${t.range} · ${new Intl.NumberFormat(language, { maximumFractionDigits: 2 }).format(segment.duration)} s`
              : t.unknown}</span>
          </div>
        </div>
      </details>
    </div>}
  </section>
}
