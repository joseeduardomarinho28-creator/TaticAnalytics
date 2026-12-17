import { ArrowDown, ArrowLeft, FileText, UploadSimple, ChartBar, Clock, Gauge, GridFour, IconContext, Path, Spinner,
  SquaresFour, User, Users, Warning, ArrowClockwise, SoccerBall, MagnifyingGlass } from '@phosphor-icons/react'
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import type { ComponentProps, CSSProperties, ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { loadTeamPossession, loadPlayerPossession, loadBallInPlay, parsePossessionRadius,
  possessionDuration, loadPlayers, occupiedZones, query, rankPlayers, distancePosition,
  filterPlayers, loadProfileRanking } from './analytics'
import type { Grid, Player, RankedPlayer, Stats } from './analytics'
import { fileIssue, UploadError, uploadMatch } from './import-match'
import { copy } from './copy'
import type { Language } from './copy'
import '@fontsource/inter/latin-400.css'
import '@fontsource/inter/latin-600.css'
import './style.css'

const ActiveMatch = createContext<{ id: string; name: string } | undefined>(undefined)
const Locale = createContext<Language>('pt-BR')
function useCopy() {
  const language = useContext(Locale)
  return { t: copy[language], format: new Intl.NumberFormat(language, { maximumFractionDigits: 2 }) }
}

type Result<T> = { status: 'loading' | 'error' } | { status: 'ready'; value: T }

function useQuery<T>(load: () => Promise<T>) {
  const [attempt, setAttempt] = useState(0)
  const [response, setResponse] = useState<{ load: typeof load; result: Result<T> }>()
  const result: Result<T> = response?.load === load ? response.result : { status: 'loading' }
  useEffect(() => {
    let active = true
    load().then(
      value => { if (active) setResponse({ load, result: { status: 'ready', value } }) },
      () => { if (active) setResponse({ load, result: { status: 'error' } }) },
    )
    return () => { active = false }
  }, [attempt, load])
  return { result, retry: () => {
    setResponse(undefined)
    setAttempt(value => value + 1)
  } }
}

function Button(props: ComponentProps<'button'>) {
  return <button type="button" {...props} />
}

function StatePanel({ state, retry, message }: {
  state: 'loading' | 'empty' | 'error'; retry?: () => void; message?: string
}) {
  const { t } = useCopy()
  const Icon = { loading: Spinner, error: Warning, empty: SquaresFour }[state]
  return <div className="state">
    <p role={state === 'error' ? 'alert' : 'status'}>
      <Icon size={state === 'error' ? 24 : 20} />{message ?? t[state]}
    </p>
    {state === 'error' && <Button onClick={retry}><ArrowClockwise />{t.retry}</Button>}
  </div>
}

function StatCard({ label, value, icon }: { label: string; value: ReactNode; icon: ReactNode }) {
  return <div><dt>{icon}{label}</dt><dd>{value}</dd></div>
}

function Table({ headings, children }: { headings: ReactNode[]; children: ReactNode }) {
  return <table><thead><tr>{headings}</tr></thead><tbody>{children}</tbody></table>
}

const heatColors = ['#29422e', '#335949', '#54906f', '#d2b35b', '#f48368']

function Heatmap({ data }: { data: Grid }) {
  const { t, format } = useCopy()
  const [expanded, expand] = useState(false)
  const zones = occupiedZones(data)
  const max = zones[0]?.seconds ?? 0
  return <div className="heat-layout">
    <section aria-labelledby="heat-title">
      <h2 id="heat-title">{t.heat}</h2><p>{t.pitch}</p>
      <div className="pitch" aria-hidden="true" style={{ '--cols': data.cols, '--rows': data.rows } as CSSProperties}>
        {data.grid.flat().map((value, index) => <span key={index} style={{
          backgroundColor: value > 0 ? heatColors[Math.ceil(value / max * 4)] : undefined,
        }} />)}
        <div className="markings"><i /><b /></div>
      </div>
      {max > 0 && <ul className="legend" aria-hidden="true">{heatColors.map((color, index) =>
        <li key={color}><i style={{ backgroundColor: color }} />
          {index === 0 ? '0 s' : `>${format.format(max * (index - 1) / 4)}–${format.format(max * index / 4)} s`}
        </li>)}</ul>}
    </section>
    <section className="zone-panel" aria-labelledby="zones-title">
      <h2 id="zones-title">{t.zones}</h2>
      {max === 0 ? <StatePanel state="empty" message={t.noZones} /> :
        <Table headings={[<th key="cell" scope="col">{t.cell}</th>, <th key="time" scope="col">{t.time}</th>]}>
          {(expanded ? zones : zones.slice(0, 4)).map(zone => <tr key={`${zone.row}-${zone.col}`}>
            <td>{t.row} {zone.row} · {t.col} {zone.col}</td><td>{format.format(zone.seconds)} s</td>
          </tr>)}
        </Table>}
      {zones.length > 4 && <Button aria-expanded={expanded} onClick={() => expand(!expanded)}>
        <GridFour />{expanded ? t.fewerZones : t.allZones}
      </Button>}
    </section>
  </div>
}

function useDistance() {
  const { format } = useCopy()
  return (meters: number) => meters >= 1000 ? `${format.format(meters / 1000)} km` : `${format.format(meters)} m`
}

function Profile({ player, players }: { player: Player; players: Player[] }) {
  const matchId = useContext(ActiveMatch)?.id
  const language = useContext(Locale)
  const { t } = useCopy()
  const [load] = useState(() => () => loadPlayerPossession(matchId, undefined, true))
  const possession = useQuery(load)
  const seconds = possession.result.status === 'ready'
    ? possession.result.value.find(row => row.id === player.id)?.seconds : undefined
  return <ProfileDetail player={player} metrics={<>
      <StatCard label={t.timeOnBall} icon={<SoccerBall />} value={possession.result.status !== 'ready'
        ? <span className="metric-state" role="status">{t[possession.result.status]}</span>
        : seconds === undefined ? t.unavailable : possessionDuration(seconds, language)} />
      <ProfilePosition player={player} players={players} />
    </>} summary={<aside aria-label={t.possessionOverview} className="profile-possession">
      <PossessionPanel teams players={players} compact />
      <PossessionContent players={players} compact selectedId={player.id} {...possession} />
    </aside>} />
}

function ProfilePosition({ player, players }: { player: Player; players: Player[] }) {
  const { t, format } = useCopy()
  const matchId = useContext(ActiveMatch)?.id
  const [load] = useState(() => () => loadProfileRanking(players, matchId))
  const { result, retry } = useQuery(load)
  if (result.status !== 'ready') return <StatCard label={t.distancePosition} icon={<ChartBar />}
    value={<div className="metric-state"><StatePanel state={result.status} retry={retry} /></div>} />
  const { entries, failed } = result.value
  const { position, total } = distancePosition([...entries.values()], entries.get(player.id)?.totalDistance)
  return <StatCard label={t.distancePosition} icon={<ChartBar />} value={<>
    {position === undefined ? t.unavailable : t.rankOf(position, format.format(total))}
    {failed && <div className="metric-state">
      <p>{t.partialRanking}</p><Button onClick={retry}><ArrowClockwise />{t.retry}</Button>
    </div>}
  </>} />
}

function ProfileDetail({ player, metrics, summary }: { player: Player; metrics: ReactNode; summary: ReactNode }) {
  const { t, format } = useCopy()
  const distance = useDistance()
  const matchId = useContext(ActiveMatch)?.id
  const load = useCallback(() => Promise.all([
    query<Stats>('stats', player.id, matchId), query<Grid>('heatmap', player.id, matchId),
  ]), [player.id, matchId])
  const { result, retry } = useQuery(load)
  const [stats, grid] = result.status === 'ready' ? result.value : []
  return <>
    <dl className="metrics profile-metrics">
      {stats && grid && <>
        <StatCard label={t.distance} value={distance(stats.totalDistance)} icon={<Path />} />
        <StatCard label={t.speed} value={stats.maxSpeedKmh == null ? t.unavailable : `${format.format(stats.maxSpeedKmh)} km/h`} icon={<Gauge />} />
        <StatCard label={t.frames} value={format.format(player.frame_count)} icon={<GridFour />} />
        <StatCard label={t.peak} value={`${format.format(occupiedZones(grid)[0]?.seconds ?? 0)} s`} icon={<Clock />} />
      </>}
      {metrics}
    </dl>
    <div className="profile-layout">
      <div>{result.status === 'ready' ? <Heatmap key={player.id} data={result.value[1]} />
        : <StatePanel state={result.status} retry={retry} />}</div>
      {summary}
    </div>
  </>
}

function teamName(player: Player, t: ReturnType<typeof useCopy>['t']) {
  return player.team_id == null ? t.noTeam : `${t.team} ${player.team_id}`
}

async function loadRanking(players: Player[], matchId?: string) {
  const entries: RankedPlayer[] = []
  for (const player of players) {
    entries.push({ ...player, ...await query<Stats>('stats', player.id, matchId) })
  }
  return entries
}

function Ranking({ players, open }: { players: Player[]; open: (id: number) => void }) {
  const { t, format } = useCopy()
  const distance = useDistance()
  const [sort, setSort] = useState<'distance' | 'speed'>('distance')
  const matchId = useContext(ActiveMatch)?.id
  const [load] = useState(() => () => loadRanking(players, matchId))
  const { result, retry } = useQuery<RankedPlayer[]>(load)
  if (result.status !== 'ready') return <StatePanel state={result.status} retry={retry} />
  const labels = [t.position, t.player, t.team]
  return <div className="ranking" role="region" aria-label={t.ranking} tabIndex={0}>
    <Table headings={[
      ...labels.map(label => <th key={label} scope="col">{label}</th>),
      <th key="distance" scope="col" aria-sort={sort === 'distance' ? 'descending' : undefined}>
        <Button onClick={() => setSort('distance')} aria-label={t.sortDistance}>{t.distance}{sort === 'distance' && <ArrowDown />}</Button>
      </th>,
      <th key="speed" scope="col" aria-sort={sort === 'speed' ? 'descending' : undefined}>
        <Button onClick={() => setSort('speed')} aria-label={t.sortSpeed}>{t.speed}{sort === 'speed' && <ArrowDown />}</Button>
      </th>,
      <th key="profile" scope="col"><span className="sr-only">{t.profile}</span></th>,
    ]}>
      {rankPlayers(result.value, sort).map((player, index) => <tr key={player.id}>
        <td>{String(index + 1).padStart(2, '0')}</td><th scope="row">{t.player} {player.id}</th>
        <td><span className="team"><Users />{teamName(player, t)}</span></td>
        <td>{distance(player.totalDistance)}</td>
        <td>{player.maxSpeedKmh == null ? t.unavailable : `${format.format(player.maxSpeedKmh)} km/h`}</td>
        <td><Button onClick={() => open(player.id)} aria-label={`${t.open} · ${t.player} ${player.id}`}><User />{t.open}</Button></td>
      </tr>)}
    </Table>
  </div>
}

type View = 'match' | 'ranking' | 'profile' | 'import'

function BallTime() {
  const { t } = useCopy()
  const language = useContext(Locale)
  const matchId = useContext(ActiveMatch)?.id
  const [load] = useState(() => () => loadBallInPlay(matchId))
  const { result, retry } = useQuery(load)
  return <StatCard label={t.ballInPlay} icon={<Clock />} value={result.status === 'ready'
    ? possessionDuration(result.value, language)
    : <div className="metric-state">
      <p role={result.status === 'error' ? 'alert' : 'status'}>{t[result.status]}</p>
      {result.status === 'error' && <Button onClick={retry}><ArrowClockwise />{t.retry}</Button>}
    </div>} />
}

function PossessionRadius({ radius, apply }: { radius?: number; apply: (radius?: number) => void }) {
  const { t } = useCopy()
  const language = useContext(Locale)
  const [draft, setDraft] = useState(() => radius === undefined ? ''
    : new Intl.NumberFormat(language, { maximumSignificantDigits: 17 }).format(radius))
  const [invalid, setInvalid] = useState(false)
  return <form className="radius-form" onSubmit={event => {
    event.preventDefault()
    try {
      apply(parsePossessionRadius(draft))
      setInvalid(false)
    } catch {
      setInvalid(true)
    }
  }}>
    <div className="radius-actions">
      <label htmlFor="possession-radius">{t.radius}</label>
      <input id="possession-radius" type="text" inputMode="decimal" value={draft}
        aria-invalid={invalid || undefined} aria-describedby={invalid ? 'radius-help radius-error' : 'radius-help'}
        onChange={event => setDraft(event.target.value)} />
      <Button type="submit">{t.apply}</Button>
    </div>
    <p id="radius-help">{t.radiusHelp}</p>
    {invalid && <p id="radius-error" role="alert">{t.radiusInvalid}</p>}
  </form>
}

type PossessionProps = {
  teams?: boolean; players: Player[]; open?: (id: number) => void; radius?: number
  playerStatus?: Result<Player[]>['status']; retryPlayers?: () => void
  compact?: boolean; selectedId?: number
}

function PossessionPanel(props: PossessionProps) {
  const { teams, radius } = props
  const matchId = useContext(ActiveMatch)?.id
  const [load] = useState(() => () => (teams ? loadTeamPossession : loadPlayerPossession)(matchId, radius))
  return <PossessionContent {...props} {...useQuery(load)} />
}

function PossessionContent({ teams, players, open, playerStatus, retryPlayers, radius, compact, selectedId,
  result, retry }: PossessionProps & { result: Result<Awaited<ReturnType<typeof loadPlayerPossession>>>; retry: () => void }) {
  const { t } = useCopy()
  const language = useContext(Locale)
  const percent = new Intl.NumberFormat(language, { minimumFractionDigits: 1, maximumFractionDigits: 1 })
  const title = teams ? 'team-possession' : 'player-possession'
  const rows = result.status === 'ready' ? result.value : []
  const teamIds = [1, 2]
  const firstShare = rows.find(row => row.id === 1)?.share ?? 0
  const firstTenths = Math.round(firstShare * 1000)
  const tableRegion = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const region = tableRegion.current
    const selected = region?.querySelector('tr[aria-current]')
    if (!region || !selected) return
    const item = selected.getBoundingClientRect()
    const viewport = region.getBoundingClientRect()
    if (item.bottom > viewport.bottom || item.top < viewport.top) {
      region.scrollTop += item.top - viewport.top
    }
  }, [result, selectedId])

  function share(seconds: number, percentage: number, bounded = false) {
    if (bounded && percentage === 0 && seconds > 0) return `< ${percent.format(0.1)}%`
    if (bounded && percentage === 100 && rows.some(row => row.seconds > 0 && row.share < 1)) {
      return `> ${percent.format(99.9)}%`
    }
    return `${percent.format(percentage)}%`
  }

  return <section className={compact ? 'possession-panel compact-possession' : 'possession-panel'} aria-labelledby={title}>
    <div className="possession-heading">
      <h2 id={title}>{teams ? t.teamPossession : t.playerPossession}</h2>
      {!compact && <Button onClick={retry} disabled={result.status === 'loading'}><ArrowClockwise />{t.refresh}</Button>}
    </div>
    <p>{radius === undefined ? t.defaultRadius : `${t.radius} · ${String(radius).replace('.', language === 'pt-BR' ? ',' : '.')} m`}</p>
    {!compact && <p>{t.attributed}</p>}
    {result.status !== 'ready' ? <StatePanel state={result.status} retry={retry} /> : !rows.length ?
      <StatePanel state="empty" message={t.noPossession} /> : teams ? <>
        <dl className="possession-scores">
          {teamIds.map(id => {
            const row = rows.find(entry => entry.id === id)
            return <div key={id} className={`possession-team team-${id}`}>
              <dt><i aria-hidden="true" />{t.team} {id}</dt>
              <dd>{row ? share(row.seconds, (id === 1 ? firstTenths : 1000 - firstTenths) / 10, true) : t.unavailable}</dd>
              {row && <dd className="possession-duration" aria-label={t.possessionTime}>
                {possessionDuration(row.seconds, language)}
              </dd>}
            </div>
          })}
        </dl>
        <div className="possession-bar" aria-hidden="true">
          <span style={{ width: `${firstShare * 100}%` }} />
        </div>
        <p>{t.totalAttributed} · {possessionDuration(rows.reduce((total, row) => total + row.seconds, 0), language)}</p>
      </> :
      <>{playerStatus && playerStatus !== 'ready' && <StatePanel state={playerStatus} retry={retryPlayers} />}
      <div ref={tableRegion} className={compact ? 'compact-possession-table' : undefined}
        tabIndex={compact ? 0 : undefined} role={compact ? 'region' : undefined}
        aria-label={compact ? t.playerPossession : undefined}>
      <Table headings={[t.player, t.team, t.possessionTime, t.share].map(label =>
        <th key={label} scope="col">{label}</th>
      )}>
        {rows.map(row => {
          const player = players.find(entry => entry.id === row.id)
          return <tr key={row.id} aria-current={row.id === selectedId ? 'true' : undefined}>
            <th scope="row">{player && open ?
              <Button onClick={() => open(row.id)} aria-label={`${t.open} · ${t.player} ${row.id}`}>
                <User />{t.player} {row.id}
              </Button> : `${t.player} ${row.id}`}</th>
            <td>{player ? teamName(player, t) : t.unavailable}</td>
            <td>{possessionDuration(row.seconds, language)}</td>
            <td>{share(row.seconds, row.share * 100)}</td>
          </tr>
        })}
      </Table></div></>}
  </section>
}

function TopNav({ language, setLanguage, view, navigate, busy }: {
  language: Language; setLanguage: (language: Language) => void; view: View; navigate: (view: View) => void; busy: boolean
}) {
  const { t } = useCopy()
  return <header className="toolbar">
    <span className="brand"><i aria-hidden="true" />TaticAnalytics</span>
    <nav aria-label="TaticAnalytics">
      <Button disabled={busy} aria-current={view === 'match' ? 'page' : undefined} onClick={() => navigate('match')}><SoccerBall />{t.match}</Button>
      <Button disabled={busy} aria-current={view === 'profile' ? 'page' : undefined} onClick={() => navigate('profile')}><User />{t.profile}</Button>
      <Button disabled={busy} aria-current={view === 'ranking' ? 'page' : undefined} onClick={() => navigate('ranking')}><ChartBar />{t.rank}</Button>
      <Button className="primary" disabled={busy} aria-current={view === 'import' ? 'page' : undefined} onClick={() => navigate('import')}><UploadSimple />{t.importTitle}</Button>
    </nav>
    <select aria-label={t.language} value={language} onChange={event => setLanguage(event.target.value as Language)}>
      <option value="pt-BR" lang="pt-BR">Português</option><option value="en" lang="en">English</option>
    </select>
  </header>
}

function PlayerPicker({ players, player, select, inputRef }: {
  players: Player[]; player: Player; select: (id: number) => void
  inputRef: React.Ref<HTMLInputElement>
}) {
  const { t } = useCopy()
  const [search, setSearch] = useState('')
  const matches = filterPlayers(players, search, t.player)
  const selectedMatches = matches.some(entry => entry.id === player.id)
  function choose(id: number) {
    select(id)
    setSearch('')
  }
  return <div className="player-picker">
    <label className="player-search"><MagnifyingGlass /><span className="sr-only">{t.searchPlayers}</span>
      <input ref={inputRef} type="search" value={search} placeholder={t.searchPlayers} aria-controls="profile-player"
        onChange={event => setSearch(event.target.value)} onKeyDown={event => {
          if (event.key === 'Escape') setSearch('')
          if (event.key === 'Enter' && matches.length === 1) choose(matches[0].id)
        }} />
    </label>
    <select id="profile-player" aria-label={t.player} value={selectedMatches ? player.id : ''} disabled={!matches.length}
      onChange={event => choose(Number(event.target.value))}>
      {!selectedMatches && <option value="" disabled>{t.choosePlayer}</option>}
      {matches.map(entry => <option value={entry.id} key={entry.id}>{t.player} {entry.id}</option>)}
    </select>
    {search && <span role="status" className={matches.length ? 'sr-only' : 'picker-status'}>
      {matches.length ? t.matchingPlayers(matches.length) : t.noMatchingPlayers}
    </span>}
  </div>
}

function Workspace({ language, setLanguage, activate, showSample }: {
  language: Language; setLanguage: (language: Language) => void; activate: (match: { id: string; name: string }) => void
  showSample: () => void
}) {
  const { t } = useCopy()
  const match = useContext(ActiveMatch)
  const [load] = useState(() => () => loadPlayers(match?.id))
  const { result, retry } = useQuery(load)
  const [busy, setBusy] = useState(false)
  const previous = useRef<View>('match')
  const [selected, select] = useState<number>()
  const [view, setView] = useState<View>('match')
  const [possession, setPossession] = useState<{ radius?: number; revision: number }>({ revision: 0 })
  const heading = useRef<HTMLHeadingElement>(null)
  const playerSearch = useRef<HTMLInputElement>(null)
  const focusHeading = useRef(false)
  function navigate(next: View) {
    if (next === view || busy) return
    if (next === 'import') previous.current = view
    focusHeading.current = true
    setView(next)
  }
  useEffect(() => {
    if (focusHeading.current || match) (view === 'profile' ? playerSearch.current ?? heading.current : heading.current)?.focus()
    focusHeading.current = false
  }, [view, match])
  const viewTitle = { match: t.match, ranking: t.ranking, profile: t.profile, import: t.importTitle }[view]
  const open = (id: number) => { select(id); navigate('profile') }
  useEffect(() => {
    document.title = `TaticAnalytics · ${viewTitle}`
  }, [viewTitle])
  const players = result.status === 'ready' ? result.value : []
  const player = players.find(entry => entry.id === selected) ?? players[0]
  return <>
    <TopNav {...{ language, setLanguage, view, navigate, busy }} />
    <main>
      <div className="page-head">
        <div>
          <h1 className="page-title" ref={heading} tabIndex={-1}>{view !== 'profile' ? viewTitle : player ? `${t.player} ${player.id}` : t.profile}</h1>
          {view === 'import' ? <p>{t.importHelp}</p> : <p>{view === 'profile' && player ? `${teamName(player, t)} · ` : ''}{match?.name ?? t.sample}</p>}
        </div>
        {view === 'import' ? <Button disabled={busy} onClick={() => navigate(previous.current)}><ArrowLeft />{t.back}</Button> : view === 'match' ? <Button onClick={() => navigate('ranking')}><ChartBar />{t.ranking}</Button> : player && (view === 'ranking' ?
          <Button onClick={() => navigate('profile')}><ArrowLeft />{t.profile}</Button> :
          <PlayerPicker players={players} player={player} select={select} inputRef={playerSearch} />)}
      </div>
      {match && view !== 'import' && <div className="sample-action">
        <Button onClick={showSample}><ArrowLeft />{t.showSample}</Button>
      </div>}
      {view === 'import' ? <ImportPanel {...{activate, setBusy}} /> : view === 'match' ? <>
        <div className="possession-summary">
          <dl><BallTime /></dl>
          <PossessionRadius radius={possession.radius} apply={radius =>
            setPossession(previous => ({ radius, revision: previous.revision + 1 }))} />
        </div>
        <div className="possession-layout" key={possession.revision}>
          <PossessionPanel teams players={players} open={open} radius={possession.radius} />
          <PossessionPanel players={players} open={open} radius={possession.radius} playerStatus={result.status} retryPlayers={retry} />
        </div>
      </> : result.status !== 'ready' ? <StatePanel state={result.status} retry={retry} /> : !player ?
        <StatePanel state="empty" /> : view === 'ranking' ?
        <Ranking players={players} open={open} /> :
        <Profile player={player} players={players} />}
    </main>
  </>
}

type ImportNotice = NonNullable<ReturnType<typeof fileIssue>> | 'oneFile' | 'invalidFile'
  | 'invalidFormat' | 'uploadFailed' | 'cancelled'

function ImportPanel({ activate, setBusy }: {
  activate: (match: { id: string; name: string }) => void; setBusy: (busy: boolean) => void
}) {
  const { t } = useCopy()
  const input = useRef<HTMLInputElement>(null)
  const choose = useRef<HTMLButtonElement>(null)
  const dragDepth = useRef(0)
  const pending = useRef<AbortController | null>(null)
  const [file, setFile] = useState<File>()
  const [sending, setSending] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [progress, setProgress] = useState<number>()
  const [notice, setNotice] = useState<{ text: ImportNotice; detail?: string }>()

  function select(files: FileList | null) {
    if (pending.current || !files?.length) return
    const candidate = files[0]
    const issue = files.length !== 1 ? 'oneFile' : fileIssue(candidate)
    setFile(issue ? undefined : candidate)
    setNotice(issue ? { text: issue } : undefined)
  }

  async function submit() {
    if (!file || pending.current) return
    const operation = new AbortController()
    pending.current = operation
    setSending(true)
    setBusy(true)
    setNotice(undefined)
    setProgress(undefined)
    try {
      const id = await uploadMatch(file, operation.signal, value => {
        if (!operation.signal.aborted) setProgress(value)
      })
      if (!operation.signal.aborted) activate({ id, name: file.name })
    } catch (error) {
      if (!operation.signal.aborted) {
        const response = error instanceof UploadError ? error : undefined
        const text = response?.status === 400 ? 'invalidFile' : response?.status === 413 ? 'tooLarge'
          : response?.status === 415 ? 'invalidFormat' : 'uploadFailed'
        setNotice({ text, detail: response?.detail })
      }
    } finally {
      if (pending.current === operation) {
        pending.current = null
        setSending(false)
        setBusy(false)
      }
    }
  }

  function cancel() {
    pending.current?.abort()
    pending.current = null
    setSending(false)
    setBusy(false)
    setNotice({ text: 'cancelled' })
    requestAnimationFrame(() => choose.current?.focus())
  }

  return <section className="import-panel" aria-labelledby="local-files">
    <h2 id="local-files">{t.localFiles}</h2>
    <p className="import-label" id="tracking-label">{t.trackingFile}</p>
    <div className={dragging && !sending ? 'drop-area drop-active' : 'drop-area'}
      onDragEnter={event => {
        if (!event.dataTransfer.types.includes('Files')) return
        dragDepth.current++
        setDragging(true)
      }}
      onDragOver={event => {
        if (!event.dataTransfer.types.includes('Files')) return
        event.preventDefault()
        event.dataTransfer.dropEffect = sending ? 'none' : 'copy'
      }}
      onDragLeave={event => {
        if (!event.dataTransfer.types.includes('Files')) return
        dragDepth.current = Math.max(0, dragDepth.current - 1)
        if (!dragDepth.current) setDragging(false)
      }}
      onDrop={event => {
        event.preventDefault()
        dragDepth.current = 0
        setDragging(false)
        select(event.dataTransfer.files)
      }}>
      <p id="drop-hint">{dragging && !sending ? t.dropNow : t.dropHint}</p>
      <input hidden ref={input} id="tracking-file" type="file" accept=".json" disabled={sending}
        onChange={event => { select(event.currentTarget.files); event.currentTarget.value = '' }} />
      <button type="button" ref={choose} disabled={sending} onClick={() => input.current?.click()}
        aria-labelledby="choose-json tracking-label"
        aria-describedby={notice ? 'drop-hint tracking-selection tracking-notice' : 'drop-hint tracking-selection'}>
        <FileText /><span id="choose-json">{t.chooseJson}</span>
      </button>
      <p id="tracking-selection" role="status"><FileText /> {file?.name ?? t.noFile}</p>
    </div>
    {notice && <p className="import-notice" id="tracking-notice" role={notice.text === 'cancelled' ? 'status' : 'alert'}>
      <Warning /> <span>{t[notice.text]} {notice.detail && <span lang="pt-BR">{notice.detail}</span>}</span>
    </p>}
    {sending && <div className="upload-progress">
      <progress aria-label={t.uploadProgress} max={1} value={progress} />
      <p role="status">{progress === 1 ? t.waiting : progress === undefined ? t.preparing
        : `${t.uploadProgress} ${Math.floor(progress * 100)}%`}</p>
    </div>}
    {sending ? <Button onClick={cancel}>{t.cancelUpload}</Button>
      : <Button className="primary" disabled={!file} onClick={submit}><UploadSimple />{t.sendMatch}</Button>}
  </section>
}

function App() {
  const [match, activate] = useState<{ id: string; name: string }>()
  const sampleHeading = useRef(false)
  function showSample() {
    sampleHeading.current = true
    activate(undefined)
  }
  useEffect(() => {
    if (!match && sampleHeading.current) {
      document.querySelector<HTMLHeadingElement>('.page-title')?.focus()
      sampleHeading.current = false
    }
  }, [match])
  const [language, setLanguage] = useState<Language>(() => localStorage.getItem('language') === 'en' ? 'en' : 'pt-BR')
  useEffect(() => {
    localStorage.setItem('language', language)
    document.documentElement.lang = language
  }, [language])
  return <Locale.Provider value={language}><IconContext.Provider value={{ size: 16, weight: 'light', 'aria-hidden': true }}>
    <ActiveMatch.Provider value={match}>
      <Workspace key={match?.id} {...{language, setLanguage, activate, showSample}} />
    </ActiveMatch.Provider>
  </IconContext.Provider></Locale.Provider>
}

createRoot(document.getElementById('root')!).render(<App />)

// Prevent a drop outside the picker from navigating the WebView to a local file.
window.addEventListener('dragover', event => { if (event.dataTransfer?.types.includes('Files')) event.preventDefault() })
window.addEventListener('drop', event => { if (event.dataTransfer?.types.includes('Files')) event.preventDefault() })
