import { ArrowDown, ArrowLeft, FileText, UploadSimple, ChartBar, Clock, Gauge, GridFour, IconContext, Path, Spinner,
  SquaresFour, User, Users, Warning, ArrowClockwise, SoccerBall, MagnifyingGlass, Books,
  PencilSimple, Trash, FolderSimple, IdentificationCard } from '@phosphor-icons/react'
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import type { ComponentProps, CSSProperties, ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { invoke, isTauri } from '@tauri-apps/api/core'
import { InboxPanel, inboxCopy } from './inbox'
import { PlayerCardDialog } from './player-card'
import type { PlayerCardCached } from './player-card-model'
import { MatchVideo } from './video'
import { loadTeamPossession, loadPlayerPossession, loadBallInPlay, parsePossessionRadius,
  possessionDuration, loadPlayers, occupiedZones, query, rankPlayers, distancePosition,
  filterPlayers, loadProfileRanking, teamPossessionSides } from './analytics'
import type { Grid, Player, RankedPlayer, Stats } from './analytics'
import { fileIssue, UploadError, uploadMatch } from './import-match'
import { cleanMetadata, dateAdded, isValidOptionalColor, deleteEntry, editEntry, forgetDeletedMatch, isServerAuthError, LibraryError, listEntries,
  MatchSession, matchTitle, openEntry, teamLabel, trackingTeamIds, validMetadata, visibleEntries } from './library.ts'
import type { ActiveMatch as SavedMatch, Entry, MatchSelection, Metadata } from './library.ts'
import { libraryCopy } from './library-copy'
import { nextTabIndex } from './match-tabs.ts'
import { copy } from './copy'
import type { Language } from './copy'
import { parseCssColor, resolveMatchTeamColors } from './team-colors'
import type { TeamColorMetadata } from './team-colors'
import { TeamColorLegend, TeamMarker, teamColorCopy, teamColorVars } from './team-color-ui'
import '@fontsource/inter/latin-400.css'
import '@fontsource/inter/latin-600.css'
import './style.css'

type Activate = (match: SavedMatch) => void
const ActiveMatch = createContext<SavedMatch | undefined>(undefined)
const Locale = createContext<Language>('pt-BR')
function useCopy() {
  const language = useContext(Locale)
  return { t: { ...copy[language], ...libraryCopy[language] }, language,
    format: new Intl.NumberFormat(language, { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    formatInt: new Intl.NumberFormat(language, { maximumFractionDigits: 0 }) }
}

type Result<T> = { status: 'loading' } | { status: 'error'; authFailed?: boolean } | { status: 'ready'; value: T }

function useQuery<T>(load: () => Promise<T>) {
  const [attempt, setAttempt] = useState(0)
  const [response, setResponse] = useState<{ load: typeof load; result: Result<T> }>()
  const result: Result<T> = response?.load === load ? response.result : { status: 'loading' }
  useEffect(() => {
    let active = true
    load().then(
      value => { if (active) setResponse({ load, result: { status: 'ready', value } }) },
      error => { if (active) setResponse({ load, result: { status: 'error', authFailed: isServerAuthError(error) } }) },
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

function StatePanel({ state, retry, message, authFailed, action }: {
  state: 'loading' | 'empty' | 'error'; retry?: () => void; message?: string; authFailed?: boolean; action?: ReactNode
}) {
  const { t } = useCopy()
  const Icon = { loading: Spinner, error: Warning, empty: SquaresFour }[state]
  return <div className="state">
    <p role={state === 'error' ? 'alert' : 'status'}>
      <Icon size={state === 'error' ? 24 : 20} />{message ?? (state === 'error' && authFailed ? t.serverAuthFailed : t[state])}
    </p>
    {state === 'error' && <Button onClick={retry}><ArrowClockwise />{t.retry}</Button>}
    {action}
  </div>
}

function StatCard({ label, value, icon }: { label: string; value: ReactNode; icon: ReactNode }) {
  return <div><dt>{icon}{label}</dt><dd>{value}</dd></div>
}

function Table({ headings, children }: { headings: ReactNode[]; children: ReactNode }) {
  return <table><thead><tr>{headings}</tr></thead><tbody>{children}</tbody></table>
}

const heatColors = ['#29422e', '#335949', '#54906f', '#d2b35b', '#f48368']

function Heatmap({ data, teamId }: { data: Grid; teamId?: number | null }) {
  const { t, format, language } = useCopy()
  const teamName = useTeamLabel()
  const teamColors = useTeamColors()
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
          {index === 0 ? `${format.format(0)} s` : `>${format.format(max * (index - 1) / 4)}–${format.format(max * index / 4)} s`}
        </li>)}</ul>}
      <TeamColorLegend colors={teamColors} team1Name={teamName(1)} team2Name={teamName(2)} language={language} activeTeamId={teamId} />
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

function Profile({ player, players, configureTeams }: { player: Player; players: Player[]; configureTeams?: () => void }) {
  const matchId = useContext(ActiveMatch)?.session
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
      <PossessionPanel teams players={players} configureTeams={configureTeams} compact />
      <PossessionContent players={players} compact selectedId={player.id} {...possession} />
    </aside>} />
}

function ProfilePosition({ player, players }: { player: Player; players: Player[] }) {
  const { t, formatInt } = useCopy()
  const matchId = useContext(ActiveMatch)?.session
  const [load] = useState(() => () => loadProfileRanking(players, matchId))
  const { result, retry } = useQuery(load)
  if (result.status !== 'ready') return <StatCard label={t.distancePosition} icon={<ChartBar />}
    value={<div className="metric-state"><StatePanel state={result.status} authFailed={result.status === 'error' && result.authFailed} retry={retry} /></div>} />
  const { entries, failed } = result.value
  const { position, total } = distancePosition([...entries.values()], entries.get(player.id)?.totalDistance)
  return <StatCard label={t.distancePosition} icon={<ChartBar />} value={<>
    {position === undefined ? t.unavailable : t.rankOf(position, formatInt.format(total))}
    {failed && <div className="metric-state">
      <p>{t.partialRanking}</p><Button onClick={retry}><ArrowClockwise />{t.retry}</Button>
    </div>}
  </>} />
}

function ProfileDetail({ player, metrics, summary }: { player: Player; metrics: ReactNode; summary: ReactNode }) {
  const { t, format, formatInt } = useCopy()
  const distance = useDistance()
  const matchId = useContext(ActiveMatch)?.session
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
        <StatCard label={t.frames} value={formatInt.format(player.frame_count)} icon={<GridFour />} />
        <StatCard label={t.peak} value={`${format.format(occupiedZones(grid)[0]?.seconds ?? 0)} s`} icon={<Clock />} />
      </>}
      {metrics}
    </dl>
    <div className="profile-layout">
      <div>{result.status === 'ready' ? <Heatmap key={player.id} data={result.value[1]} teamId={player.team_id} />
        : <StatePanel state={result.status} authFailed={result.status === 'error' && result.authFailed} retry={retry} />}</div>
      {summary}
    </div>
  </>
}

function useTeamLabel() {
  const { t } = useCopy()
  const metadata = useContext(ActiveMatch)?.entry.metadata
  return (id: number | null) => teamLabel(id, metadata, t)
}

const SAMPLE_TEAM_COLORS: TeamColorMetadata = {
  homeTeamId: 1,
  homeTeamColor: '#c8102e',
  awayTeamColor: '#1d5fd6',
}

function useTeamColors() {
  const metadata = useContext(ActiveMatch)?.entry.metadata
  return resolveMatchTeamColors(metadata ?? SAMPLE_TEAM_COLORS)
}

async function loadRanking(players: Player[], matchId?: MatchSession) {
  const entries: RankedPlayer[] = []
  for (const player of players) {
    entries.push({ ...player, ...await query<Stats>('stats', player.id, matchId) })
  }
  return entries
}

function Ranking({ players, open, openCard }: {
  players: Player[]; open: (id: number) => void
  openCard: (id: number, opener?: HTMLElement | null, cached?: PlayerCardCached) => void
}) {
  const { t, format } = useCopy()
  const teamName = useTeamLabel()
  const teamColors = useTeamColors()
  const distance = useDistance()
  const [sort, setSort] = useState<'distance' | 'speed'>('distance')
  const matchId = useContext(ActiveMatch)?.session
  const [load] = useState(() => () => loadRanking(players, matchId))
  const { result, retry } = useQuery<RankedPlayer[]>(load)
  if (result.status !== 'ready') return <StatePanel state={result.status}
    message={result.status === 'loading' ? t.loadingRanking : undefined}
    authFailed={result.status === 'error' && result.authFailed} retry={retry} />
  const labels = [t.position, t.player, t.team]
  return <div className="ranking" role="region" aria-label={t.ranking} tabIndex={0}>
    <Table headings={[
      ...labels.map(label => <th key={label} scope="col">{label}</th>),
      <th key="distance" scope="col" className="ranking-sort-col" aria-sort={sort === 'distance' ? 'descending' : undefined}>
        <Button onClick={() => setSort('distance')} aria-label={t.sortDistance}>{t.distance}{sort === 'distance' && <ArrowDown />}</Button>
      </th>,
      <th key="speed" scope="col" className="ranking-sort-col" aria-sort={sort === 'speed' ? 'descending' : undefined}>
        <Button onClick={() => setSort('speed')} aria-label={t.sortSpeed}>{t.speed}{sort === 'speed' && <ArrowDown />}</Button>
      </th>,
      <th key="profile" scope="col"><span className="sr-only">{t.playerCard}</span></th>,
    ]}>
      {rankPlayers(result.value, sort).map((player, index) => <tr key={player.id}>
        <td className="ranking-pos">{String(index + 1).padStart(2, '0')}</td>
        <th scope="row" className="ranking-player">
          <Button className="ranking-player-link" onClick={() => open(player.id)}
            aria-label={`${t.open} · ${t.player} ${player.id}`}>{t.player} {player.id}</Button>
        </th>
        <td className="ranking-team"><span className="team">{player.team_id === 1 || player.team_id === 2
          ? <TeamMarker color={teamColors[player.team_id]} teamId={player.team_id} /> : <Users />}<span className="team-name">{teamName(player.team_id)}</span></span></td>
        <td className="ranking-metric ranking-distance" data-label={t.distance}>{distance(player.totalDistance)}</td>
        <td className="ranking-metric ranking-speed" data-label={t.speed}>{player.maxSpeedKmh == null ? t.unavailable : `${format.format(player.maxSpeedKmh)} km/h`}</td>
        <td className="ranking-action">
          <Button onClick={event => openCard(player.id, event.currentTarget, { stats: player })}
            aria-label={`${t.playerCard} · ${t.player} ${player.id}`}><IdentificationCard />{t.openCard}</Button>
        </td>
      </tr>)}
    </Table>
  </div>
}

const matchViews = ['match', 'profile', 'ranking'] as const
type MatchView = typeof matchViews[number]

function isMatchView(view: View): view is MatchView {
  return matchViews.some(tab => tab === view)
}

type View = 'match' | 'ranking' | 'profile' | 'import' | 'library' | 'inbox'

function BallTime() {
  const { t } = useCopy()
  const language = useContext(Locale)
  const matchId = useContext(ActiveMatch)?.session
  const [load] = useState(() => () => loadBallInPlay(matchId))
  const { result, retry } = useQuery(load)
  return <StatCard label={t.ballInPlay} icon={<Clock />} value={result.status === 'ready'
    ? possessionDuration(result.value, language)
    : <div className="metric-state">
      <p role={result.status === 'error' ? 'alert' : 'status'}>
        {result.status === 'error' && result.authFailed ? t.serverAuthFailed : t[result.status]}
      </p>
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
  teams?: boolean; players: Player[]; open?: (id: number) => void
  openCard?: (id: number, opener?: HTMLElement | null, cached?: PlayerCardCached) => void
  radius?: number
  playerStatus?: Result<Player[]>['status']; retryPlayers?: () => void
  compact?: boolean; selectedId?: number
  configureTeams?: () => void
}

function PossessionPanel(props: PossessionProps) {
  const { teams, radius } = props
  const matchId = useContext(ActiveMatch)?.session
  const [load] = useState(() => () => (teams ? loadTeamPossession : loadPlayerPossession)(matchId, radius))
  return <PossessionContent {...props} {...useQuery(load)} />
}

function PossessionContent({ teams, players, open, openCard, playerStatus, retryPlayers, radius, compact, selectedId, configureTeams,
  result, retry }: PossessionProps & { result: Result<Awaited<ReturnType<typeof loadPlayerPossession>>>; retry: () => void }) {
  const { t } = useCopy()
  const teamName = useTeamLabel()
  const teamColors = useTeamColors()
  const language = useContext(Locale)
  const homeTeamId = useContext(ActiveMatch)?.entry.metadata.homeTeamId
  const percent = new Intl.NumberFormat(language, { minimumFractionDigits: 1, maximumFractionDigits: 1 })
  const title = teams ? 'team-possession' : 'player-possession'
  const rows = result.status === 'ready' ? result.value : []
  const sides = teams ? teamPossessionSides(rows, homeTeamId) : []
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
      {(configureTeams || !compact) && <div className="radius-actions">
        {configureTeams && <Button onClick={configureTeams}><PencilSimple />{t.setTeams}</Button>}
        {!compact && <Button onClick={retry} disabled={result.status === 'loading'}><ArrowClockwise />{t.refresh}</Button>}
      </div>}
    </div>
    <p>{radius === undefined ? t.defaultRadius : `${t.radius} · ${String(radius).replace('.', language === 'pt-BR' ? ',' : '.')} m`}</p>
    {!compact && <p>{t.attributed}</p>}
    {result.status !== 'ready' ? <StatePanel state={result.status} authFailed={result.status === 'error' && result.authFailed} retry={retry} /> : !rows.length ?
      <StatePanel state="empty" message={t.noPossession} /> : teams ? <>
        <dl className="possession-scores">
          {sides.map(({ id, row, percentage }) => {
            const teamId = id === 2 ? 2 : 1
            const color = teamColors[teamId]
            return <div key={id} className={`possession-team team-${teamId}`} style={teamColorVars(color)}>
              <dt><TeamMarker color={color} teamId={teamId} />{teamName(id)}</dt>
              <dd>{row ? share(row.seconds, percentage, true) : t.unavailable}</dd>
              {row && <dd className="possession-duration" aria-label={t.possessionTime}>
                {possessionDuration(row.seconds, language)}
              </dd>}
            </div>
          })}
        </dl>
        <div className="possession-bar" aria-hidden="true">
          {sides.map(({ id, row }) => {
            const teamId = id === 2 ? 2 : 1
            return <span key={id} className={`team-${teamId}`} style={{ ...teamColorVars(teamColors[teamId]), width: `${(row?.share ?? 0) * 100}%` }} />
          })}
        </div>
        {teamColors.planB && <p className="team-plan-b-note">{teamColorCopy[language].planBNotice}</p>}
        <p>{t.totalAttributed} · {possessionDuration(rows.reduce((total, row) => total + row.seconds, 0), language)}</p>
      </> :
      <>{playerStatus && playerStatus !== 'ready' && <StatePanel state={playerStatus} retry={retryPlayers} />}
      <div ref={tableRegion} className={compact ? 'compact-possession-table' : 'possession-table-wrap'}
        tabIndex={compact ? 0 : undefined} role={compact ? 'region' : undefined}
        aria-label={compact ? t.playerPossession : undefined}>
      <Table headings={[t.player, t.team, t.possessionTime, t.share].map(label =>
        <th key={label} scope="col">{label}</th>
      )}>
        {rows.map(row => {
          const player = players.find(entry => entry.id === row.id)
          return <tr key={row.id} aria-current={row.id === selectedId ? 'true' : undefined}>
            <th scope="row">{player && open ?
              <span className="player-card-trigger-group">
                <Button onClick={() => open(row.id)} aria-label={`${t.open} · ${t.player} ${row.id}`}>
                  <User />{t.player} {row.id}
                </Button>
                {openCard && <Button onClick={event => openCard(row.id, event.currentTarget, { possessionSeconds: row.seconds })}
                  aria-label={`${t.playerCard} · ${t.player} ${row.id}`} title={t.playerCard}>
                  <IdentificationCard />
                </Button>}
              </span> : `${t.player} ${row.id}`}</th>
            <td>{player ? teamName(player.team_id) : t.unavailable}</td>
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
    <span className="brand"><i aria-hidden="true" /><span>TaticAnalytics</span></span>
    <nav aria-label="TaticAnalytics">
      <Button disabled={busy} aria-current={view === 'library' ? 'page' : undefined} onClick={() => navigate('library')}><Books />{t.library}</Button>
      {isTauri() && <Button disabled={busy} aria-current={view === 'inbox' ? 'page' : undefined}
        onClick={() => navigate('inbox')}><FolderSimple />{inboxCopy[language].tab}</Button>}
      <Button className="primary" disabled={busy} aria-current={view === 'import' ? 'page' : undefined} onClick={() => navigate('import')}><UploadSimple />{t.importTitle}</Button>
    </nav>
    <select aria-label={t.language} value={language} onChange={event => setLanguage(event.target.value as Language)}>
      <option value="pt-BR" lang="pt-BR" aria-label="Português">PT</option>
      <option value="en" lang="en" aria-label="English">EN</option>
    </select>
  </header>
}

function PlayerPicker({ players, player, select, inputRef, openCard }: {
  players: Player[]; player: Player; select: (id: number) => void
  inputRef: React.Ref<HTMLInputElement>
  openCard: (id: number, opener?: HTMLElement | null) => void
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
    <Button onClick={event => openCard(player.id, event.currentTarget)}
      aria-label={`${t.playerCard} · ${t.player} ${player.id}`}>
      <IdentificationCard />{t.openCard}
    </Button>
    {search && <span role="status" className={matches.length ? 'sr-only' : 'picker-status'}>
      {matches.length ? t.matchingPlayers(matches.length) : t.noMatchingPlayers}
    </span>}
  </div>
}

function Workspace({ language, setLanguage, activate, showSample, updateEntry, removeActiveEntry, sample }: {
  language: Language; setLanguage: (language: Language) => void; activate: Activate
  showSample: () => void
  updateEntry: (entry: Entry) => void
  removeActiveEntry: (id: string) => void
  sample: boolean
}) {
  const { t } = useCopy()
  const match = useContext(ActiveMatch)
  const teamName = useTeamLabel()
  const [load] = useState(() => () => loadPlayers(match?.session))
  const { result, retry } = useQuery(load)
  const [busy, setBusy] = useState(false)
  const [editing, setEditing] = useState<{ entry: Entry; refresh?: () => void }>()
  const configureTeams = match ? () => setEditing({ entry: match.entry }) : undefined
  const previous = useRef<View>('match')
  const [selected, select] = useState<number>()
  const [card, setCard] = useState<{ id: number; opener: HTMLElement | null; cached?: PlayerCardCached }>()
  const tabList = useRef<HTMLDivElement>(null)
  const [view, setView] = useState<View>(match || sample ? 'match' : 'library')
  const [possession, setPossession] = useState<{ radius?: number; revision: number }>({ revision: 0 })
  const heading = useRef<HTMLHeadingElement>(null)
  const playerSearch = useRef<HTMLInputElement>(null)
  const focusHeading = useRef(Boolean(match || sample))
  function navigate(next: View) {
    if (next === view || busy) return
    if (next === 'import') previous.current = view
    focusHeading.current = true
    setView(next)
  }
  useEffect(() => {
    if (focusHeading.current) (view === 'profile' ? playerSearch.current ?? heading.current : heading.current)?.focus()
    focusHeading.current = false
  }, [view])
  const name = match ? matchTitle(match.entry.metadata) : t.sample
  const inMatch = (match || sample) && isMatchView(view)
  const tabLabels = { match: t.match, profile: t.playerTab, ranking: t.rank }
  function selectTab(next: MatchView, moveFocus = false) {
    if (busy) return
    setView(next)
    if (moveFocus) tabList.current?.querySelector<HTMLButtonElement>('#match-tab-' + next)?.focus()
  }
  const viewTitle = { match: name, ranking: t.ranking, profile: t.profile,
    import: t.importTitle, library: t.matches, inbox: inboxCopy[language].title }[view]
  const open = (id: number) => { select(id); navigate('profile') }
  const openCard = (id: number, opener?: HTMLElement | null, cached?: PlayerCardCached) => {
    const target = opener ?? (document.activeElement instanceof HTMLElement ? document.activeElement : null)
    setCard({ id, opener: target, cached })
  }
  useEffect(() => {
    document.title = `TaticAnalytics · ${view === 'profile' ? `${viewTitle} · ${name}` : viewTitle}`
  }, [viewTitle, view, name])
  const players = result.status === 'ready' ? result.value : []
  const player = players.find(entry => entry.id === selected) ?? players[0]
  return <>
    <TopNav {...{ language, setLanguage, view, navigate, busy }} />
    <main>
      <div className="page-head">
        <div>
          <h1 className="page-title" ref={heading} tabIndex={-1}>{inMatch ? name : viewTitle}</h1>
          {view === 'import' ? <p>{t.importHelp}</p> :
            inMatch && match?.entry.metadata.competition ? <p>{match.entry.metadata.competition}</p> : null}
        </div>
        {view === 'inbox' ? <Button onClick={() => navigate('import')} disabled={busy}>
          <FileText />{inboxCopy[language].manual}</Button> : view === 'library' ?
          <Button disabled={busy} onClick={() => sample ? navigate('match') : showSample()}><SoccerBall />{t.showSample}</Button> :
          view === 'import' ? <Button disabled={busy} onClick={() => navigate(previous.current)}><ArrowLeft />{t.back}</Button> : null}
      </div>
      {inMatch && <div className="match-tabs" ref={tabList} role="tablist" aria-label={t.matchViews}>
        {matchViews.map((tab, index) => <Button key={tab} id={'match-tab-' + tab} role="tab"
          aria-selected={view === tab} aria-controls={'match-panel-' + tab} tabIndex={view === tab ? 0 : -1}
          onClick={() => selectTab(tab)} onKeyDown={event => {
            const next = nextTabIndex(event.key, index, matchViews.length)
            if (next === undefined) return
            event.preventDefault()
            selectTab(matchViews[next], true)
          }}>{tabLabels[tab]}</Button>)}
      </div>}
      {view === 'inbox' ? <InboxPanel language={language} setBusy={setBusy} replaced={removeActiveEntry}
        fields={(value, change, disabled) => <MetadataFields {...{ value, change, disabled }} />} />
        : view === 'library' ? <LibraryPanel {...{ activate, setBusy }} editing={Boolean(editing)}
        onEdit={(entry, refresh) => setEditing({ entry, refresh })}
        focusHeading={() => heading.current?.focus()} onDelete={removeActiveEntry} onImport={() => navigate('import')} /> :
        view === 'import' ? <ImportPanel {...{activate, setBusy}} /> : null}
      {inMatch && matchViews.map(tab => <section key={tab} role="tabpanel" id={'match-panel-' + tab}
        aria-labelledby={'match-tab-' + tab} tabIndex={0} hidden={view !== tab}>
        {tab === 'match' ? <>
          {match && isTauri() && <MatchVideo key={match.entry.id} id={match.entry.id} language={language} timing={match.timing} active={view === tab}
            rings={{ session: match.session, colors: resolveMatchTeamColors(match.entry.metadata), teamName, selected: card?.id ?? selected, open: openCard }} />}
          <div className="possession-summary">
            <dl><BallTime /></dl>
            <PossessionRadius radius={possession.radius} apply={radius =>
              setPossession(previous => ({ radius, revision: previous.revision + 1 }))} />
          </div>
          <div className="possession-layout" key={possession.revision}>
            <PossessionPanel teams players={players} open={open} radius={possession.radius} configureTeams={configureTeams} />
            <PossessionPanel players={players} open={open} openCard={openCard} radius={possession.radius} playerStatus={result.status} retryPlayers={retry} />
          </div>
        </> : view === tab && <>
          {tab === 'ranking' && configureTeams && <div className="match-tab-heading">
            <Button onClick={configureTeams}><PencilSimple />{t.setTeams}</Button>
          </div>}
          {result.status !== 'ready' ? <StatePanel state={result.status}
            message={result.status === 'loading' ? tab === 'ranking' ? t.loadingRanking : t.loadingPlayers : undefined}
            authFailed={result.status === 'error' && result.authFailed} retry={retry} /> : !player ?
            <StatePanel state="empty" /> : tab === 'ranking' ?
            <Ranking players={players} open={open} openCard={openCard} /> : <>
              <div className="page-head match-tab-heading">
                <div><h2>{t.player} {player.id}</h2><p>{teamName(player.team_id)}</p></div>
                <PlayerPicker players={players} player={player} select={select} inputRef={playerSearch} openCard={openCard} />
              </div>
              <Profile player={player} players={players} configureTeams={configureTeams} />
            </>}
        </>}
      </section>)}
      {card && (() => {
        const cardPlayer = players.find(entry => entry.id === card.id)
        return cardPlayer ? <PlayerCardDialog player={cardPlayer} teamName={teamName(cardPlayer.team_id)}
          language={language} matchId={match?.session} radius={possession.radius} cached={card.cached} opener={card.opener}
          onClose={() => setCard(undefined)}
          onOpenProfile={view === 'profile' && player?.id === cardPlayer.id ? undefined : open} /> : null
      })()}
      {editing && <EditMetadataDialog entry={editing.entry} close={() => setEditing(undefined)} onSaved={entry => {
        updateEntry(entry)
        if (editing.refresh) {
          heading.current?.focus()
          editing.refresh()
        }
      }} />}
    </main>
  </>
}

function MetadataFields({ value, change, disabled, showMappingHint }: {
  value: Metadata; change: (metadata: Metadata) => void; disabled: boolean; showMappingHint?: boolean
}) {
  const { t } = useCopy()
  return <fieldset className="metadata-fields" disabled={disabled}>
    {(['homeTeam', 'awayTeam', 'competition'] as const).map(field => <label key={field}>
      {field === 'competition' ? t.optionalCompetition : `${t[field]} *`}
      <input required={field !== 'competition'} maxLength={120} value={value[field] ?? ''}
        onChange={event => change({ ...value, [field]: event.target.value })} />
    </label>)}
    <label>{t.homeTrackingTeam}
      <select value={value.homeTeamId ?? ''} onChange={event => {
        const selected = event.target.value
        change({ ...value, homeTeamId: trackingTeamIds.find(id => String(id) === selected) ?? null })
      }}>
        <option value="">{t.unsure}</option>
        {trackingTeamIds.map(id => <option key={id} value={id}>{t.team} {id}</option>)}
      </select>
    </label>
    <div className="team-color-fields">
      {(['homeTeamColor', 'awayTeamColor'] as const).map(field => {
        const raw = value[field] ?? ''
        const parsed = raw.trim() ? parseCssColor(raw) : null
        const invalid = !isValidOptionalColor(raw)
        const inputId = `metadata-${field}`
        const errorId = `${inputId}-error`
        const hintId = `${inputId}-hint`
        return <div className="team-color-field" key={field}>
          <label htmlFor={inputId}>{t[field]}</label>
          <div className="team-color-row">
            <input
              type="color"
              className="team-color-swatch"
              aria-label={`${t[field]} — ${t.colorPicker}`}
              value={parsed ?? '#888888'}
              onChange={event => change({ ...value, [field]: event.target.value })}
            />
            <input
              id={inputId}
              type="text"
              className="team-color-input"
              maxLength={64}
              placeholder={t.colorPlaceholder}
              value={raw}
              aria-invalid={invalid ? 'true' : undefined}
              aria-describedby={invalid ? `${errorId} ${hintId}` : hintId}
              onChange={event => change({ ...value, [field]: event.target.value })}
            />
            {raw !== '' && <button
              type="button"
              className="team-color-clear"
              onClick={() => change({ ...value, [field]: null })}
              aria-label={`${t.clearColor} ${t[field]}`}
            >{t.clearColor}</button>}
          </div>
          <span id={errorId} className="field-error" aria-live="polite">
            {invalid && `${t.invalidColor} ${t.invalidColorSwatch}`}
          </span>
          <small id={hintId} className="field-hint">{t.colorHint}</small>
        </div>
      })}
    </div>
    {value.homeTeamId == null && <p className="field-hint">{t.colorMappingHint}</p>}
    {showMappingHint && <p>{t.mappingHint}</p>}
  </fieldset>
}

function EditMetadataDialog({ entry, close, onSaved }: { entry: Entry; close: () => void; onSaved: (entry: Entry) => void }) {
  const { t } = useCopy()
  const [metadata, setMetadata] = useState(entry.metadata)
  const [saving, setSaving] = useState(false)
  const [issue, setIssue] = useState<ReturnType<typeof libraryIssue>>()
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { dialog.current?.showModal() }, [])

  async function save() {
    if (saving || !validMetadata(metadata)) return
    setSaving(true)
    setIssue(undefined)
    try {
      const updated = await editEntry(entry.id, cleanMetadata(metadata))
      dialog.current?.close()
      onSaved(updated)
    } catch (error) {
      setIssue(libraryIssue(error))
    } finally {
      setSaving(false)
    }
  }

  return <dialog className="library-dialog" ref={dialog} aria-labelledby="edit-metadata-title" onClose={close}
    onCancel={event => { if (saving) event.preventDefault() }}>
    <form onSubmit={event => { event.preventDefault(); void save() }}>
      <h2 id="edit-metadata-title">{t.edit}</h2>
      <div className="dialog-content">
        <MetadataFields value={metadata} change={setMetadata} disabled={saving} />
        {issue && <p className="import-notice" role="alert">{t[issue]}</p>}
      </div>
      <div className="library-actions dialog-actions">
        <Button disabled={saving} onClick={() => dialog.current?.close()}>{t.cancel}</Button>
        <button className="primary" type="submit" disabled={saving || !validMetadata(metadata)}>{t.save}</button>
      </div>
    </form>
  </dialog>
}

function libraryIssue(error: unknown) {
  if (isServerAuthError(error)) return 'serverAuthFailed'
  if (error instanceof LibraryError) {
    if (error.status === 409) return 'corrupt'
    if (error.status === 404) return 'missing'
  }
  return 'libraryFailed'
}

async function activateEntry(entry: Entry, activate: Activate, signal?: AbortSignal) {
  const { matchId: registration, timing } = await openEntry(entry.id, signal)
  signal?.throwIfAborted()
  activate({ entry, registration, timing,
    session: new MatchSession(registration, async () => (await openEntry(entry.id)).matchId) })
}

function LibraryPanel({ activate, setBusy, editing, onEdit, focusHeading, onDelete, onImport }: {
  activate: Activate; setBusy: (busy: boolean) => void; onEdit: (entry: Entry, refresh: () => void) => void
  editing: boolean
  focusHeading: () => void
  onDelete: (id: string) => void
  onImport: () => void
}) {
  const { t, language } = useCopy()
  const { result, retry } = useQuery(listEntries)
  const [search, setSearch] = useState('')
  const [competition, setCompetition] = useState('')
  const [oldest, setOldest] = useState(false)
  const [opening, setOpening] = useState<string>()
  const [issue, setIssue] = useState<{ id: string; text: ReturnType<typeof libraryIssue> }>()
  const [removing, setRemoving] = useState<Entry>()
  const [saving, setSaving] = useState(false)
  const dialog = useRef<HTMLDialogElement>(null)
  const dateFormat = new Intl.DateTimeFormat(language, { dateStyle: 'medium' })
  const entries = result.status === 'ready' ? result.value : []
  const competitions = [...new Set(entries.flatMap(({ metadata }) => metadata.competition ? [metadata.competition] : []))]
    .sort((a, b) => a.localeCompare(b, language))
  const filter = competitions.includes(competition) ? competition : ''
  const visible = visibleEntries(entries, search, filter, oldest)
  const actionsDisabled = editing || Boolean(opening)

  useEffect(() => {
    if (removing) dialog.current?.showModal()
  }, [removing])

  async function open(entry: Entry) {
    setOpening(entry.id)
    setBusy(true)
    setIssue(undefined)
    try {
      await activateEntry(entry, activate)
    } catch (error) {
      setIssue({ id: entry.id, text: libraryIssue(error) })
    } finally {
      setOpening(undefined)
      setBusy(false)
    }
  }

  async function remove() {
    if (!removing || saving) return
    const { id } = removing
    setSaving(true)
    setBusy(true)
    setIssue(undefined)
    try {
      await deleteEntry(id)
      if (isTauri()) void invoke('forget_videos', { id }).catch(console.error)
      dialog.current?.close()
      focusHeading()
      setCompetition('')
      retry()
      onDelete(id)
    } catch (error) {
      setIssue({ id, text: libraryIssue(error) })
    } finally {
      setSaving(false)
      setBusy(false)
    }
  }

  return <section className="library-panel" aria-label={t.library}>
    {result.status !== 'ready' ? <StatePanel state={result.status}
      message={result.status === 'loading' ? t.loadingLibrary : result.authFailed ? undefined : t.libraryFailed}
      authFailed={result.status === 'error' && result.authFailed} retry={retry} /> :
      !entries.length ? <StatePanel state="empty" message={t.emptyLibrary}
        action={<Button className="primary" onClick={onImport}><UploadSimple />{t.importTitle}</Button>} /> : <>
        <div className="library-tools">
          <label className="player-search"><MagnifyingGlass /><span className="sr-only">{t.search}</span>
            <input type="search" value={search} placeholder={t.search} onChange={event => setSearch(event.target.value)} />
          </label>
          <select value={filter} aria-label={t.competition} onChange={event => setCompetition(event.target.value)}>
            <option value="">{t.all}</option>
            {competitions.map(name => <option key={name}>{name}</option>)}
          </select>
          <select value={oldest ? 'oldest' : 'recent'} aria-label={t.sort} onChange={event => setOldest(event.target.value === 'oldest')}>
            <option value="recent">{t.recent}</option><option value="oldest">{t.oldest}</option>
          </select>
        </div>
        {!visible.length ? <StatePanel state="empty" message={t.noResults}
          action={<Button onClick={() => { setSearch(''); setCompetition(''); setOldest(false) }}>{t.clear}</Button>} /> :
          <ul className="library-list">
          {visible.map(entry => {
            const added = dateAdded(entry)
            return <li key={entry.id}>
              <div className="library-row">
                <div><strong>{matchTitle(entry.metadata)}</strong>
                  <p>{entry.metadata.competition ?? t.noCompetition} · {added === undefined ? t.noDate : t.addedOn(dateFormat.format(added))}</p>
                </div>
                <div className="library-actions">
                  <Button disabled={actionsDisabled} onClick={() => open(entry)}><ChartBar />{opening === entry.id ? t.opening : t.open}</Button>
                  <Button disabled={actionsDisabled} aria-label={`${t.edit} · ${matchTitle(entry.metadata)}`}
                    title={t.edit} onClick={() => onEdit(entry, retry)}><PencilSimple /></Button>
                  <Button disabled={actionsDisabled} aria-label={`${t.remove} · ${matchTitle(entry.metadata)}`}
                    title={t.remove} onClick={() => { setIssue(undefined); setRemoving(entry) }}><Trash /></Button>
                </div>
              </div>
              {!removing && issue?.id === entry.id && <p className="import-notice" role="alert">{t[issue.text]}</p>}
            </li>
          })}
        </ul>}
      </>}
    <dialog className="library-dialog" ref={dialog} aria-labelledby="library-dialog-title" onClose={() => setRemoving(undefined)}
      onCancel={event => { if (saving) event.preventDefault() }}>
      {removing && <form onSubmit={event => { event.preventDefault(); void remove() }}>
        <h2 id="library-dialog-title">{t.remove}</h2>
        <div className="dialog-content">
          <p>{matchTitle(removing.metadata)}</p><p>{t.removePrompt}</p>
          {issue && <p className="import-notice" role="alert">{t[issue.text]}</p>}
        </div>
        <div className="library-actions dialog-actions">
          <Button autoFocus disabled={saving} onClick={() => dialog.current?.close()}>{t.cancel}</Button>
          <button className="primary" type="submit" disabled={saving}>{t.remove}</button>
        </div>
      </form>}
    </dialog>
  </section>
}

type ImportNotice = NonNullable<ReturnType<typeof fileIssue>> | 'oneFile' | 'invalidFile'
  | 'invalidFormat' | 'uploadFailed' | 'cancelled' | 'cancelledTooLate'

function ImportPanel({ activate, setBusy }: {
  activate: Activate; setBusy: (busy: boolean) => void
}) {
  const { t, language } = useCopy()
  const input = useRef<HTMLInputElement>(null)
  const choose = useRef<HTMLButtonElement>(null)
  const dragDepth = useRef(0)
  const pending = useRef<AbortController | null>(null)
  const [file, setFile] = useState<File>()
  const [sending, setSending] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [progress, setProgress] = useState<number>()
  const [notice, setNotice] = useState<{ text: ImportNotice | ReturnType<typeof libraryIssue> }>()
  const [metadata, setMetadata] = useState<Metadata>({ homeTeam: '', awayTeam: '' })
  const [saved, setSaved] = useState<{ entry: Entry; created: boolean }>()
  const [videoBusy, setVideoBusy] = useState(false)

  function select(files: FileList | null) {
    if (pending.current || videoBusy || !files?.length) return
    const candidate = files[0]
    const issue = files.length !== 1 ? 'oneFile' : fileIssue(candidate)
    setFile(issue ? undefined : candidate)
    setSaved(undefined)
    setNotice(issue ? { text: issue } : undefined)
  }

  async function submit(openSaved = false) {
    if (!file || !validMetadata(metadata) || pending.current || videoBusy) return
    const operation = new AbortController()
    pending.current = operation
    setSending(true)
    setBusy(true)
    setNotice(undefined)
    setProgress(undefined)
    try {
      const result = openSaved && saved ? saved : await uploadMatch(file, cleanMetadata(metadata), operation.signal, value => {
        if (!operation.signal.aborted) setProgress(value)
      })
      if (operation.signal.aborted) {
        setSaved(result)
        setNotice({ text: 'cancelledTooLate' })
        return
      }
      setSaved(result)
      if ((result.created && !isTauri()) || openSaved) {
        setProgress(1)
        await activateEntry(result.entry, activate, operation.signal)
      }
    } catch (error) {
      if (!operation.signal.aborted) {
        const response = error instanceof UploadError ? error : undefined
        const text = isServerAuthError(error) ? 'serverAuthFailed'
          : response?.status === 400 ? 'invalidFile' : response?.status === 413 ? 'tooLarge'
          : response?.status === 415 ? 'invalidFormat' : error instanceof LibraryError ? libraryIssue(error) : 'uploadFailed'
        setNotice({ text })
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

  return <form className="import-layout" onSubmit={event => { event.preventDefault(); void submit(Boolean(saved)) }}>
    <section className="metadata-panel" aria-labelledby="metadata-title">
      <h2 id="metadata-title">{t.metadata}</h2>
      <MetadataFields value={metadata} change={setMetadata} disabled={sending || Boolean(saved)} showMappingHint />
    </section>
    <section className="import-panel" aria-labelledby="local-files">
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
      <input hidden ref={input} id="tracking-file" type="file" accept=".json" disabled={sending || videoBusy}
        onChange={event => { select(event.currentTarget.files); event.currentTarget.value = '' }} />
      <button type="button" ref={choose} disabled={sending || videoBusy} onClick={() => input.current?.click()}
        aria-labelledby="choose-json tracking-label"
        aria-describedby={notice ? 'drop-hint tracking-selection tracking-notice' : 'drop-hint tracking-selection'}>
        <FileText /><span id="choose-json">{t.chooseJson}</span>
      </button>
      <p id="tracking-selection" role="status"><FileText /> {file?.name ?? t.noFile}</p>
    </div>
    {notice && <p className="import-notice" id="tracking-notice" role={notice.text === 'cancelled' ? 'status' : 'alert'}>
      <Warning /> <span>{t[notice.text]}</span>
    </p>}
    {sending && <div className="upload-progress">
      <progress aria-label={t.uploadProgress} max={1} value={progress} />
      <p role="status">{progress === 1 ? t.waiting : progress === undefined ? t.preparing
        : `${t.uploadProgress} ${Math.floor(progress * 100)}%`}</p>
    </div>}
    {saved && !saved.created && <p role="status">{t.duplicate}</p>}
    {saved && isTauri() && <MatchVideo key={saved.entry.id} id={saved.entry.id} language={language}
      importing onBusy={value => { setVideoBusy(value); setBusy(value) }} />}
    {sending ? <Button onClick={cancel}>{t.cancelUpload}</Button>
      : <button className="primary" type="submit" disabled={videoBusy || !file || !validMetadata(metadata)}>
        <UploadSimple />{saved ? saved.created ? t.open : t.openExisting : t.sendMatch}
      </button>}
    </section>
  </form>
}

function App() {
  const [selection, setSelection] = useState<MatchSelection>()
  const match = typeof selection === 'object' ? selection : undefined
  const sample = selection === 'sample'
  const focusAfterReset = useRef(false)
  function showSample() {
    setSelection('sample')
  }
  function removeActiveEntry(id: string) {
    const remaining = forgetDeletedMatch(selection, id)
    if (remaining === selection) return
    focusAfterReset.current = true
    setSelection(remaining)
  }
  useEffect(() => {
    if (!match && focusAfterReset.current) {
      document.querySelector<HTMLHeadingElement>('.page-title')?.focus()
      focusAfterReset.current = false
    }
  }, [match])
  const [language, setLanguage] = useState<Language>(() => localStorage.getItem('language') === 'en' ? 'en' : 'pt-BR')
  useEffect(() => {
    localStorage.setItem('language', language)
    document.documentElement.lang = language
  }, [language])
  return <Locale.Provider value={language}><IconContext.Provider value={{ size: 16, weight: 'light', 'aria-hidden': true }}>
    <ActiveMatch.Provider value={match}>
      <Workspace key={match?.registration ?? (sample ? 'sample' : 'library')}
        {...{language, setLanguage, showSample, removeActiveEntry, sample}} activate={setSelection}
        updateEntry={entry => setSelection(current =>
          typeof current === 'object' && current.entry.id === entry.id ? { ...current, entry } : current)} />
    </ActiveMatch.Provider>
  </IconContext.Provider></Locale.Provider>
}

createRoot(document.getElementById('root')!).render(<App />)

// Prevent a drop outside the picker from navigating the WebView to a local file.
window.addEventListener('dragover', event => { if (event.dataTransfer?.types.includes('Files')) event.preventDefault() })
window.addEventListener('drop', event => { if (event.dataTransfer?.types.includes('Files')) event.preventDefault() })
