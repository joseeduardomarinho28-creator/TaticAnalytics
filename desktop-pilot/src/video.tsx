import { convertFileSrc, invoke } from '@tauri-apps/api/core'
import { ArrowsIn, ArrowsOut, LinkSimple, UserFocus, VideoCamera, Warning } from '@phosphor-icons/react'
import { useEffect, useRef, useState } from 'react'
import type { Language } from './copy'
import type { TrackingTiming } from './library'
import { segmentTiming, switchTime } from './video-timing'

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
  },
}
const variants = ['original', 'annotated'] as const
type Variant = typeof variants[number]
type Link = { name: string; available: boolean }
type Info = Partial<Record<Variant, Link>> & { originalOffset: number | null; annotatedOffset: number | null }

export function MatchVideo({ id, language, timing, importing = false, onBusy }: {
  id: string; language: Language; timing?: TrackingTiming; importing?: boolean; onBusy?: (busy: boolean) => void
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
  const fullscreenButton = useRef<HTMLButtonElement>(null)
  const position = useRef<number | undefined>(undefined)
  const sound = useRef({ volume: 1, muted: false })
  const segment = segmentTiming(timing)
  const offsetFor = (kind: Variant) => info?.[`${kind}Offset`] ?? (kind === 'original' ? segment?.start ?? 0 : 0)
  const offset = offsetFor(variant)
  const linked = info?.[variant]
  const status = problem ? t[problem] : !info ? (failed ? undefined : t.loading) :
    !linked ? t.missing : !linked.available ? t.moved : loading ? t.loading : undefined

  useEffect(() => {
    let active = true
    void invoke<Info>('video_info', { id }).then(value => {
      if (active) setInfo(value)
    }).catch(() => { if (active) setFailed(true) })
    return () => { active = false }
  }, [id])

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
    function escape(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault()
        void toggleFullscreen(false)
      }
    }
    function keepFocus(event: FocusEvent) {
      const button = fullscreenButton.current
      if (button && event.target instanceof Node && !button.parentElement?.contains(event.target)) button.focus()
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
    }
  }

  function resetSource() {
    setProblem(undefined)
    setLoading(true)
    revise(crypto.randomUUID())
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
      if (reload) resetSource()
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

  return <section className="match-video" aria-label={importing ? t.optional : t.title}>
    <div className="video-heading">
      <h2>{importing ? t.optional : t.title}</h2>
      {!importing && <div role="group" aria-label={t.title}>
        {variants.map(kind => <button className="button" key={kind} type="button" disabled={busy}
          aria-pressed={variant === kind} onClick={() => {
            if (variant === kind) return
            remember()
            setOffsetDraft(undefined)
            select(kind)
            resetSource()
          }}>{kind === 'original' ? <VideoCamera aria-hidden /> : <UserFocus aria-hidden />}{t[kind]}</button>)}
      </div>}
    </div>
    {failed && <p role="alert">{t.error}</p>}
    {importing ? variants.map(association) : <>
      <div className={fullscreen ? 'video-surface video-fullscreen' : 'video-surface'}>
        {linked?.available && !problem && <video key={revision} ref={player} controls preload="metadata" playsInline
          controlsList="nodownload nofullscreen"
          lang={language} aria-label={`${t.title} · ${t[variant]}`}
          src={`${convertFileSrc(`${id}/${variant}`, 'match-video').replace('%2F', '/')}?v=${revision}`}
          onLoadedMetadata={event => {
            const node = event.currentTarget
            node.currentTime = switchTime(position.current ?? 0, offset, node.duration)
            Object.assign(node, sound.current)
          }}
          onVolumeChange={event => {
            sound.current = { volume: event.currentTarget.volume, muted: event.currentTarget.muted }
          }}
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
        {status && <p className="video-status" role="status">
          {status !== t.loading && <Warning aria-hidden />}{status}
        </p>}
        {fullscreenFailed && <p className="video-status" role="alert">{t.fullscreenError}</p>}
        {(fullscreen || linked?.available && !problem) &&
          <button className="video-fullscreen-button" type="button" ref={fullscreenButton}
            aria-pressed={fullscreen} onClick={() => void toggleFullscreen(!fullscreen)}>
            {fullscreen ? <ArrowsIn aria-hidden /> : <ArrowsOut aria-hidden />}
            {fullscreen ? t.exitFullscreen : t.fullscreen}
          </button>}
      </div>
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
    </>}
  </section>
}
