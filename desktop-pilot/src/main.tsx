import { ArrowDown, ArrowLeft, ChartBar, Clock, Gauge, GridFour, IconContext, Path, Spinner,
  SquaresFour, User, Users, Warning, ArrowClockwise, SoccerBall } from '@phosphor-icons/react'
import { createContext, useContext, useEffect, useRef, useState } from 'react'
import type { ComponentProps, CSSProperties, ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { loadTeamPossession, loadPlayerPossession, possessionDuration, loadPlayers, occupiedZones, query, rankPlayers } from './analytics'
import type { Grid, Player, RankedPlayer, Stats } from './analytics'
import { copy } from './copy'
import type { Language } from './copy'
import '@fontsource/inter/latin-400.css'
import '@fontsource/inter/latin-600.css'
import './style.css'

const Locale = createContext<Language>('pt-BR')
function useCopy() {
  const language = useContext(Locale)
  return { t: copy[language], format: new Intl.NumberFormat(language, { maximumFractionDigits: 2 }) }
}

type Result<T> = { status: 'loading' | 'error' } | { status: 'ready'; value: T }

function useQuery<T>(load: () => Promise<T>) {
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<Result<T>>({ status: 'loading' })
  useEffect(() => {
    let active = true
    load().then(
      value => { if (active) setResult({ status: 'ready', value }) },
      () => { if (active) setResult({ status: 'error' }) },
    )
    return () => { active = false }
  }, [attempt, load])
  return { result, retry: () => {
    setResult({ status: 'loading' })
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

function Profile({ player }: { player: Player }) {
  const { t, format } = useCopy()
  const distance = useDistance()
  const [load] = useState(() => () => Promise.all([query<Stats>('stats', player.id), query<Grid>('heatmap', player.id)]))
  const { result, retry } = useQuery(load)
  if (result.status !== 'ready') return <StatePanel state={result.status} retry={retry} />
  const [stats, grid] = result.value
  return <>
    <dl className="metrics">
      <StatCard label={t.distance} value={distance(stats.totalDistance)} icon={<Path />} />
      <StatCard label={t.speed} value={stats.maxSpeedKmh == null ? t.unavailable : `${format.format(stats.maxSpeedKmh)} km/h`} icon={<Gauge />} />
      <StatCard label={t.frames} value={format.format(player.frame_count)} icon={<GridFour />} />
      <StatCard label={t.peak} value={`${format.format(occupiedZones(grid)[0]?.seconds ?? 0)} s`} icon={<Clock />} />
    </dl>
    <Heatmap data={grid} />
  </>
}

function teamName(player: Player, t: ReturnType<typeof useCopy>['t']) {
  return player.team_id == null ? t.noTeam : `${t.team} ${player.team_id}`
}

async function loadRanking(players: Player[]) {
  const entries: RankedPlayer[] = []
  for (const player of players) {
    entries.push({ ...player, ...await query<Stats>('stats', player.id) })
  }
  return entries
}

function Ranking({ players, open }: { players: Player[]; open: (id: number) => void }) {
  const { t, format } = useCopy()
  const distance = useDistance()
  const [sort, setSort] = useState<'distance' | 'speed'>('distance')
  const [load] = useState(() => () => loadRanking(players))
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

type View = 'match' | 'ranking' | 'profile'

function PossessionPanel({ teams, players, open, playerStatus, retryPlayers }: {
  teams?: boolean; players: Player[]; open: (id: number) => void
  playerStatus?: Result<Player[]>['status']; retryPlayers?: () => void
}) {
  const { t } = useCopy()
  const language = useContext(Locale)
  const percent = new Intl.NumberFormat(language, { minimumFractionDigits: 1, maximumFractionDigits: 1 })
  const { result, retry } = useQuery(teams ? loadTeamPossession : loadPlayerPossession)
  const title = teams ? 'team-possession' : 'player-possession'
  const rows = result.status === 'ready' ? result.value : []
  const teamIds = [1, 2]
  const firstShare = rows.find(row => row.id === 1)?.share ?? 0
  const firstTenths = Math.round(firstShare * 1000)

  function share(seconds: number, percentage: number, bounded = false) {
    if (bounded && percentage === 0 && seconds > 0) return `< ${percent.format(0.1)}%`
    if (bounded && percentage === 100 && rows.some(row => row.seconds > 0 && row.share < 1)) {
      return `> ${percent.format(99.9)}%`
    }
    return `${percent.format(percentage)}%`
  }

  return <section className="possession-panel" aria-labelledby={title}>
    <h2 id={title}>{teams ? t.teamPossession : t.playerPossession}</h2>
    <p>{t.attributed}</p>
    {result.status !== 'ready' ? <StatePanel state={result.status} retry={retry} /> : !rows.length ?
      <StatePanel state="empty" message={t.noPossession} /> : teams ? <>
        <dl className="possession-scores">
          {teamIds.map(id => {
            const row = rows.find(entry => entry.id === id)
            return <div key={id} className={`possession-team team-${id}`}>
              <dt><i aria-hidden="true" />{t.team} {id}</dt>
              <dd>{row ? share(row.seconds, (id === 1 ? firstTenths : 1000 - firstTenths) / 10, true) : t.unavailable}</dd>
              {row && <dd className="possession-duration" aria-label={t.possessionTime}>
                {possessionDuration(row.seconds, language, true)}
              </dd>}
            </div>
          })}
        </dl>
        <div className="possession-bar" aria-hidden="true">
          <span style={{ width: `${firstShare * 100}%` }} />
        </div>
      </> :
      <>{playerStatus && playerStatus !== 'ready' && <StatePanel state={playerStatus} retry={retryPlayers} />}
      <Table headings={[t.player, t.team, t.possessionTime, t.share].map(label =>
        <th key={label} scope="col">{label}</th>
      )}>
        {rows.map(row => {
          const player = players.find(entry => entry.id === row.id)
          return <tr key={row.id}>
            <th scope="row">{player ?
              <Button onClick={() => open(row.id)} aria-label={`${t.open} · ${t.player} ${row.id}`}>
                <User />{t.player} {row.id}
              </Button> : `${t.player} ${row.id}`}</th>
            <td>{player ? teamName(player, t) : t.unavailable}</td>
            <td>{possessionDuration(row.seconds, language, false)}</td>
            <td>{share(row.seconds, row.share * 100)}</td>
          </tr>
        })}
      </Table></>}
  </section>
}

function TopNav({ language, setLanguage, view, navigate }: {
  language: Language; setLanguage: (language: Language) => void; view: View; navigate: (view: View) => void
}) {
  const { t } = useCopy()
  return <header className="toolbar">
    <span className="brand"><i aria-hidden="true" />TaticAnalytics</span>
    <nav aria-label="TaticAnalytics">
      <Button aria-current={view === 'match' ? 'page' : undefined} onClick={() => navigate('match')}><SoccerBall />{t.match}</Button>
      <Button aria-current={view === 'profile' ? 'page' : undefined} onClick={() => navigate('profile')}><User />{t.profile}</Button>
      <Button aria-current={view === 'ranking' ? 'page' : undefined} onClick={() => navigate('ranking')}><ChartBar />{t.rank}</Button>
    </nav>
    <select aria-label={t.language} value={language} onChange={event => setLanguage(event.target.value as Language)}>
      <option value="pt-BR" lang="pt-BR">Português</option><option value="en" lang="en">English</option>
    </select>
  </header>
}

function Workspace({ language, setLanguage }: { language: Language; setLanguage: (language: Language) => void }) {
  const { t } = useCopy()
  const { result, retry } = useQuery(loadPlayers)
  const [selected, select] = useState<number>()
  const [view, setView] = useState<View>('match')
  const heading = useRef<HTMLHeadingElement>(null)
  const focusHeading = useRef(false)
  function navigate(next: View) {
    if (next === view) return
    focusHeading.current = true
    setView(next)
  }
  useEffect(() => {
    if (focusHeading.current) heading.current?.focus()
    focusHeading.current = false
  }, [view])
  const viewTitle = { match: t.match, ranking: t.ranking, profile: t.profile }[view]
  const open = (id: number) => { select(id); navigate('profile') }
  useEffect(() => {
    document.title = `TaticAnalytics · ${viewTitle}`
  }, [viewTitle])
  const players = result.status === 'ready' ? result.value : []
  const player = players.find(entry => entry.id === selected) ?? players[0]
  return <>
    <TopNav {...{ language, setLanguage, view, navigate }} />
    <main>
      <div className="page-head">
        <div>
          <h1 ref={heading} tabIndex={-1}>{view !== 'profile' ? viewTitle : player ? `${t.player} ${player.id}` : t.profile}</h1>
          <p>{view === 'profile' && player ? `${teamName(player, t)} · ` : ''}{t.sample}</p>
        </div>
        {view === 'match' ? <Button onClick={() => navigate('ranking')}><ChartBar />{t.ranking}</Button> : player && (view === 'ranking' ?
          <Button onClick={() => navigate('profile')}><ArrowLeft />{t.profile}</Button> :
          <label className="picker"><User size={20} /><span className="sr-only">{t.player}</span>
            <select value={player.id} onChange={event => select(Number(event.target.value))}>
              {players.map(entry => <option value={entry.id} key={entry.id}>{t.player} {entry.id}</option>)}
            </select>
          </label>)}
      </div>
      {view === 'match' ? <div className="possession-layout">
        <PossessionPanel teams players={players} open={open} />
        <PossessionPanel players={players} open={open} playerStatus={result.status} retryPlayers={retry} />
      </div> : result.status !== 'ready' ? <StatePanel state={result.status} retry={retry} /> : !player ?
        <StatePanel state="empty" /> : view === 'ranking' ?
        <Ranking players={players} open={open} /> :
        <Profile key={player.id} player={player} />}
    </main>
  </>
}

function App() {
  const [language, setLanguage] = useState<Language>(() => localStorage.getItem('language') === 'en' ? 'en' : 'pt-BR')
  useEffect(() => {
    localStorage.setItem('language', language)
    document.documentElement.lang = language
  }, [language])
  return <Locale.Provider value={language}><IconContext.Provider value={{ size: 16, weight: 'light', 'aria-hidden': true }}>
    <Workspace language={language} setLanguage={setLanguage} />
  </IconContext.Provider></Locale.Provider>
}

createRoot(document.getElementById('root')!).render(<App />)
