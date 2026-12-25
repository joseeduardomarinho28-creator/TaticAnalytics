import { invoke } from '@tauri-apps/api/core'
import { ArrowClockwise, CheckCircle, Clock, FileText, FolderSimple, MagnifyingGlass, Plugs, Warning } from '@phosphor-icons/react'
import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { cleanMetadata, dateAdded, listEntries, matchTitle, validMetadata } from './library'
import type { Entry, Metadata, SourceVideo } from './library'
import type { Language } from './copy'
import { libraryCopy } from './library-copy'

export const inboxCopy = {
  'pt-BR': {
    tab: 'Pasta local', title: 'Pasta de saída', manual: 'Importar manualmente', connected: 'Pasta conectada',
    disconnected: 'Pasta desconectada', change: 'Trocar pasta', reconnect: 'Reconectar pasta', refresh: 'Atualizar',
    exports: 'Exportações', unavailable: 'A pasta local está indisponível.',
    reconnectHelp: 'Reconecte a pasta ou faça a importação manual.', empty: 'Nenhuma exportação nesta pasta.',
    detected: 'Detectado', pending: 'Pendente', ready: 'Pronto', invalid: 'Inválido', imported: 'Já importado',
    detectedInfo: 'Verificando exportação', pendingInfo: 'Aguardando match.json', readyInfo: 'Rastreamento verificado',
    invalidTeamColor: 'O descritor contém uma cor de time inválida.',
    invalidInfo: 'Descritor ou rastreamento inválido', importedInfo: 'Rastreamento já salvo na biblioteca',
    review: 'Revisar importação', cancel: 'Cancelar', submit: 'Importar partida', done: 'Partida salva na biblioteca.',
    failed: 'Não foi possível concluir a operação. Atualize a pasta e tente novamente.',
    candidate: 'Esta exportação pode ser um reprocessamento. Compare com as partidas abaixo.',
    keep: 'Manter as duas', replace: 'Substituir, mantendo os nomes',
    original: 'Vídeo original', annotated: 'Vídeo anotado', unlinked: 'Sem vínculo', link: 'Vincular',
    chooseVideos: 'Escolher pasta de vídeos',
    changeVideos: 'Trocar pasta de vídeos',
    searching: 'Buscando vídeo original…',
    cancelSearch: "Cancelar busca",
    noMatches: 'Nenhum vídeo correspondente encontrado.',
    searchError: 'Não foi possível buscar na pasta de vídeos.',
    scanLimit: "A busca atingiu o limite de pastas ou arquivos.",
    suggestions: 'Sugestões de vídeo original',
    sampleNotice: 'A impressão digital pode usar só uma amostra. A coincidência não prova que é o mesmo vídeo.',
    searchAgain: "Buscar novamente",
    locate: 'Localizar', locateLater: 'Após salvar, use Localizar para escolher o arquivo.',
    linkFailed: 'Um vídeo não pôde ser vinculado. Use Localizar para escolher o arquivo.',
    doneReview: 'Fechar', loading: 'Carregando exportações…',
  },
  en: {
    tab: 'Local folder', title: 'Output folder', manual: 'Import manually', connected: 'Folder connected',
    disconnected: 'Folder disconnected', change: 'Change folder', reconnect: 'Reconnect folder', refresh: 'Refresh',
    exports: 'Exports', unavailable: 'The local folder is unavailable.',
    reconnectHelp: 'Reconnect the folder or import manually.', empty: 'No exports in this folder.',
    detected: 'Detected', pending: 'Pending', ready: 'Ready', invalid: 'Invalid', imported: 'Already imported',
    detectedInfo: 'Checking export', pendingInfo: 'Waiting for match.json', readyInfo: 'Tracking verified',
    invalidTeamColor: 'The descriptor contains an invalid team color.',
    invalidInfo: 'Invalid descriptor or tracking data', importedInfo: 'Tracking already saved in the library',
    review: 'Review import', cancel: 'Cancel', submit: 'Import match', done: 'Match saved to the library.',
    failed: 'The operation could not be completed. Refresh the folder and try again.',
    candidate: 'This export may be a reprocessing. Compare it with the matches below.',
    keep: 'Keep both', replace: 'Replace and keep names',
    original: 'Original video', annotated: 'Annotated video', unlinked: 'Unlinked', link: 'Link',
    chooseVideos: "Choose videos folder",
    changeVideos: "Change videos folder",
    searching: "Searching for the original video…",
    cancelSearch: "Cancel search",
    noMatches: "No matching video found.",
    searchError: "Could not search the videos folder.",
    scanLimit: "The search reached its folder or file limit.",
    suggestions: "Original video suggestions",
    sampleNotice: 'The fingerprint may use only a sample. A match does not prove this is the same video.',
    searchAgain: "Search again",
    locate: 'Locate', locateLater: 'After saving, use Locate to choose the file.',
    linkFailed: 'A video could not be linked. Use Locate to choose the file.',
    doneReview: 'Close', loading: 'Loading exports…',
  },
}

type UnreadyRun = { id: string; reason?: 'invalidTeamColor'; state: 'detected' | 'pending' | 'invalid' }
type ReadyRun = { id: string; state: 'ready'; hash: string; createdAt: string; metadata: Metadata;
  sourceVideo: SourceVideo; originalInRun: boolean; annotatedInRun: boolean; original: string | null; annotated: string | null }
type Inbox = { path: string; connected: boolean; runs: (UnreadyRun | ReadyRun)[] }
const fileName = (path: string) => path.split(/[\\/]/).filter(Boolean).at(-1)
const variants = ['original', 'annotated'] as const
type Variant = typeof variants[number]
type Suggestion = { name: string; path: string }
type SearchResult = { matches: Suggestion[]; limited: boolean }
type Search = SearchResult | 'idle' | 'searching' | 'cancelled' | 'error' | 'picking'
type Saved = { id: string; linkFailed: boolean; replaced: boolean }

export function InboxPanel({ language, fields, setBusy, replaced }: {
  language: Language
  fields: (metadata: Metadata, change: (metadata: Metadata) => void, disabled: boolean) => ReactNode
  setBusy: (busy: boolean) => void
  replaced: (id: string) => void
}) {
  const t = inboxCopy[language]
  const libraryLabels = libraryCopy[language]
  const runDateFormat = new Intl.DateTimeFormat(language, { dateStyle: 'medium', timeStyle: 'short' })
  const addedDateFormat = new Intl.DateTimeFormat(language, { dateStyle: 'medium' })
  const [inbox, setInbox] = useState<Inbox>()
  const [entries, setEntries] = useState<Entry[]>([])
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)
  const [review, setReview] = useState<ReadyRun>()
  const [metadata, setMetadata] = useState<Metadata>({ homeTeam: '', awayTeam: '' })
  const [replacement, setReplacement] = useState('')
  const [links, setLinks] = useState<Partial<Record<Variant, string>>>({})
  const [linked, setLinked] = useState<Partial<Record<Variant, boolean>>>({})
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState<Saved>()
  const [reviewError, setReviewError] = useState(false)
  const [search, setSearch] = useState<Search>('idle')
  const [suggestion, setSuggestion] = useState<string>()
  const searchRequest = useRef<string | undefined>(undefined)
  const canSearch = !!review && !review.original && !!review.sourceVideo.fingerprintSha256
  const dialog = useRef<HTMLDialogElement>(null)
  const exportsHeading = useRef<HTMLHeadingElement>(null)
  const restoreFocus = useRef<HTMLElement | null>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const revision = useRef(0)

  async function refresh() {
    const generation = ++revision.current
    setLoading(true)
    setFailed(false)
    try {
      const first = await invoke<Inbox>('inbox_list', { verify: false })
      if (generation !== revision.current) return
      setInbox(first)
      if (!first.connected) return
      const [verified, library] = await Promise.all([invoke<Inbox>('inbox_list', { verify: true }), listEntries()])
      if (generation !== revision.current) return
      setEntries(library)
      setInbox(verified)
    } catch {
      if (generation === revision.current) setFailed(true)
    } finally {
      if (generation === revision.current) setLoading(false)
    }
  }

  useEffect(() => {
    void refresh()
    return () => { revision.current++ }
  }, [])

  useEffect(() => {
    if (review) {
      dialog.current?.showModal()
    } else {
      restoreFocus.current?.focus()
      restoreFocus.current = null
    }
  }, [review])

  function cancelSearch() {
    const request = searchRequest.current
    searchRequest.current = undefined
    if (request) void invoke('inbox_cancel_video_search', { request }).catch(() => {})
  }

  async function findVideos(id: string, pick = false) {
    const request = crypto.randomUUID()
    searchRequest.current = request
    if (!pick) setSuggestion(undefined)
    setSearch(pick ? 'picking' : 'searching')
    try {
      if (pick) {
        const chosen = await invoke<boolean>('inbox_choose_videos')
        if (searchRequest.current !== request) return
        if (!chosen) {
          setSearch(search)
          return
        }
        setSuggestion(undefined)
        setSearch('searching')
      }
      const result = await invoke<SearchResult | null>('inbox_search_videos', { id, request })
      if (searchRequest.current === request) setSearch(result ?? 'idle')
    } catch {
      if (searchRequest.current === request) {
        setSuggestion(undefined)
        setSearch('error')
      }
    } finally {
      if (searchRequest.current === request) searchRequest.current = undefined
    }
  }

  useEffect(() => {
    if (review && canSearch) void findVideos(review.id)
    return cancelSearch
  }, [review, canSearch])

  async function changeFolder() {
    setLoading(true)
    try {
      if (await invoke<boolean>('inbox_choose')) await refresh()
    } catch {
      setFailed(true)
    } finally {
      setLoading(false)
    }
  }

  const candidates = review ? entries.filter(entry => {
    const prior = entry.sourceVideo
    const next = review.sourceVideo
    return prior && ((next.fileName && prior.fileName?.toLowerCase() === next.fileName.toLowerCase())
      || (prior.fingerprintSha256 && prior.fingerprintSha256 === next.fingerprintSha256
        && prior.fileSizeBytes === next.fileSizeBytes))
  }) : []
  const target = candidates.find(entry => entry.id === replacement)

  function closeReview() {
    restoreFocus.current = !saved && trigger.current?.isConnected ? trigger.current : exportsHeading.current
    cancelSearch()
    dialog.current?.close()
    setReview(undefined)
    setBusy(false)
    if (saved?.replaced) replaced(saved.id)
    if (saved) void refresh()
  }

  async function save() {
    if (!review || saving || (!target && !validMetadata(metadata)) || (candidates.length && !replacement)) return
    cancelSearch()
    setSaving(true)
    setReviewError(false)
    try {
      const result = await invoke<Saved>('inbox_import', {
        id: review.id, reviewed: review, metadata: cleanMetadata(target?.metadata ?? metadata),
        replacement: target ? { id: target.id, hash: target.trackingSha256 } : null, links, suggestion: suggestion ?? null,
      })
      setSaved(result)
      const info = await invoke<Partial<Record<Variant, { available: boolean }>>>('video_info', { id: result.id })
      setLinked({ original: info.original?.available, annotated: info.annotated?.available })
    } catch {
      setReviewError(true)
    } finally {
      setSaving(false)
    }
  }

  async function locate(variant: Variant) {
    if (!saved) return
    setSaving(true)
    setReviewError(false)
    try {
      if (await invoke<boolean>('choose_video', { id: saved.id, variant })) {
        setLinked(value => ({ ...value, [variant]: true }))
      }
    } catch {
      setReviewError(true)
    } finally {
      setSaving(false)
    }
  }

  return <>
    <div className="inbox-folder">
      <div role="status" className={inbox?.connected ? 'inbox-ready' : 'inbox-pending'}>
        {inbox && <><strong>{inbox.connected ? <CheckCircle aria-hidden="true" /> : <Warning aria-hidden="true" />}
          {inbox.connected ? t.connected : t.disconnected}</strong></>}
      </div>
      <div className="library-actions">
        <button onClick={changeFolder} disabled={loading}>{inbox?.connected ? <FolderSimple aria-hidden="true" /> : <Plugs aria-hidden="true" />}
          {inbox?.connected ? t.change : t.reconnect}</button>
        <button onClick={refresh} disabled={loading}><ArrowClockwise aria-hidden="true" />{t.refresh}</button>
      </div>
    </div>
    <section className="inbox-exports" aria-labelledby="exports-title" aria-busy={loading}>
      <h2 id="exports-title" tabIndex={-1} ref={exportsHeading}>{t.exports}</h2>
      {failed && <p role="alert">{t.failed}</p>}
      {loading && !inbox && <p role="status">{t.loading}</p>}
      {inbox && !inbox.connected && <div className="inbox-unavailable">
        <strong><Warning aria-hidden="true" />{t.unavailable}</strong><p>{t.reconnectHelp}</p>
      </div>}
      {inbox?.connected && !inbox.runs.length && <p>{t.empty}</p>}
      {inbox?.connected && !!inbox.runs.length && <ul className="inbox-runs">{inbox.runs.map(run => {
        const state = run.state === 'ready' && entries.some(entry => (entry.trackingSha256 === run.hash || entry.supersededHashes?.includes(run.hash))) ? 'imported' : run.state
        const StatusIcon = state === 'ready' || state === 'imported' ? CheckCircle
          : state === 'invalid' ? Warning : state === 'pending' ? Clock : FileText
        const createdAt = run.state === 'ready' ? Date.parse(run.createdAt) : NaN
        return <li key={run.id} className="inbox-run">
          <strong>{run.id}</strong>
          <span className={`inbox-status inbox-${state}`}><StatusIcon aria-hidden="true" />{t[state]}</span>
          <div><p>{run.state === 'invalid' && run.reason === 'invalidTeamColor' ? t.invalidTeamColor : t[`${state}Info`]}</p>{Number.isFinite(createdAt) && <small>{runDateFormat.format(createdAt)}</small>}</div>
          {run.state === 'ready' && state === 'ready' && <button disabled={loading || failed} onClick={event => {
            trigger.current = event.currentTarget
            setMetadata(run.metadata)
            setReplacement('')
            setLinks({
              original: run.originalInRun ? run.original ?? undefined : undefined,
              annotated: run.annotatedInRun ? run.annotated ?? undefined : undefined,
            })
            setSearch('idle')
            setSuggestion(undefined)
            setLinked({})
            setReviewError(false)
            setSaved(undefined)
            setReview(run)
            setBusy(true)
          }}><FileText aria-hidden="true" />{t.review}</button>}
        </li>
      })}</ul>}
    </section>
    {review && <dialog ref={dialog} className="library-dialog" aria-labelledby="inbox-review-title" onCancel={event => {
      event.preventDefault()
      if (!saving && search !== 'picking') closeReview()
    }}>
      <form onSubmit={event => { event.preventDefault(); if (!saved) void save() }}>
        <h2 id="inbox-review-title">{saved ? t.done : t.review}</h2>
        <div className="dialog-content">
          {reviewError && <p role="alert">{t.failed}</p>}
          {saved ? <>
            {saved.linkFailed && <p role="status">{t.linkFailed}</p>}
            {variants.map(variant => !linked[variant] && <div className="inbox-video" key={variant}>
              <span>{t[variant]} · {t.unlinked}</span>
              <button type="button" disabled={saving} onClick={() => locate(variant)} aria-label={`${t.locate} ${t[variant]}`}>{t.locate}</button>
            </div>)}
          </> : <>
            {candidates.length > 0 && <fieldset className="inbox-choice" disabled={saving}>
              <legend>{t.candidate}</legend>
              {candidates.map(entry => {
                const added = dateAdded(entry)
                return <label key={entry.id}>
                  <input type="radio" name="inbox-reprocessing" value={entry.id} checked={replacement === entry.id}
                    onChange={() => setReplacement(entry.id)} required />
                  <span><strong>{matchTitle(entry.metadata)}</strong>
                    <small>{entry.metadata.competition ?? libraryLabels.noCompetition}</small>
                    <small>{added === undefined ? libraryLabels.noDate : libraryLabels.addedOn(addedDateFormat.format(added))}</small>
                    <span className="inbox-replace-label">{t.replace}</span>
                  </span>
                </label>
              })}
              <label>
                <input type="radio" name="inbox-reprocessing" value="keep" checked={replacement === 'keep'}
                  onChange={() => setReplacement('keep')} />
                {t.keep}
              </label>
            </fieldset>}
            {fields(target?.metadata ?? metadata, setMetadata, saving || !!target)}
            {variants.map(variant => <div key={variant} className="inbox-video">
              {review[variant] ? <label>
                <input type="checkbox" disabled={saving} checked={!!links[variant]} onChange={event =>
                  setLinks(value => ({ ...value, [variant]: event.target.checked ? review[variant]! : undefined }))} />
                {t.link} · {t[variant]}<small>{fileName(review[variant])}</small>
              </label> : <span>{t[variant]} · {t.unlinked}{(variant !== 'original' || !suggestion) && <small>{t.locateLater}</small>}</span>}
            </div>)}
            {canSearch && <fieldset className="inbox-choice inbox-suggestions" disabled={saving}>
              <legend>{t.suggestions}</legend>
              <div className="library-actions">
                <button type="button" disabled={search === 'searching' || search === 'picking'}
                  onClick={() => void findVideos(review.id, true)}>
                  <FolderSimple aria-hidden="true" />{search === 'idle' ? t.chooseVideos : t.changeVideos}
                </button>
                {search === 'searching' && <button type="button" onClick={() => {
                  cancelSearch()
                  setSearch('cancelled')
                }}>{t.cancelSearch}</button>}
                {(search === 'cancelled' || search === 'error') && <button type="button"
                  onClick={() => void findVideos(review.id)}><MagnifyingGlass aria-hidden="true" />{t.searchAgain}</button>}
              </div>
              <div role="status">
                {search === 'searching' && <p>{t.searching}</p>}
                {search === 'error' && <p>{t.searchError}</p>}
                {typeof search === 'object' && <>
                  {!search.matches.length && <p>{t.noMatches}</p>}
                  {search.limited && <p>{t.scanLimit}</p>}
                  {!!search.matches.length && <p>{t.sampleNotice}</p>}
                </>}
              </div>
              {typeof search === 'object' && !!search.matches.length && <label>
                <input type="radio" name="original-suggestion" checked={!suggestion}
                  onChange={() => setSuggestion(undefined)} />
                {t.unlinked}
              </label>}
              {typeof search === 'object' && search.matches.map(file => <label key={file.path}>
                <input type="radio" name="original-suggestion" checked={suggestion === file.path}
                  onChange={() => setSuggestion(file.path)} />
                <span><strong>{t.link} · {file.name}</strong>
                </span>
              </label>)}
            </fieldset>}
          </>}
        </div>
        <div className="library-actions dialog-actions">
          {saved ? <button type="button" onClick={closeReview} disabled={saving}>{t.doneReview}</button> : <>
            <button type="button" onClick={closeReview} disabled={saving || search === 'picking'}>{t.cancel}</button>
            <button className="primary" disabled={saving || search === 'picking' || (!target && !validMetadata(metadata))
              || (candidates.length > 0 && !replacement)}>{t.submit}</button>
          </>}
        </div>
      </form>
    </dialog>}
  </>
}
