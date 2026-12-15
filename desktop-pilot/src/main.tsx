import { invoke, isTauri } from '@tauri-apps/api/core'
import { useEffect, useState } from 'react'
import type { CSSProperties } from 'react'
import { createRoot } from 'react-dom/client'
import logo from '../../frontend/src/main/resources/images/icon-128.png'
import './style.css'

type Player = { id: number; type: string; team_id: number | null; frame_count: number }
type Stats = { totalDistance: number; maxSpeedKmh: number | null }
type Grid = { rows: number; cols: number; grid: number[][] }
type Result<T> = { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; value: T }

async function query<T>(view: 'players' | 'stats' | 'heatmap', player?: number): Promise<T> {
  if (isTauri()) return invoke<T>('analytics', { view, player })
  const path = player === undefined ? 'players' : `player/${player}/${view}`
  const response = await fetch(`/api/v1/analytics/${path}`, { signal: AbortSignal.timeout(10000) })
  if (!response.ok) throw new Error(`Spring respondeu com HTTP ${response.status}.`)
  return response.json() as Promise<T>
}

const number = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 2 })
const heatColors = ['#55cdb9', '#e4df70', '#ffae63', '#ff6d61']

function Heatmap({ data }: { data: Grid }) {
  const cells = data.grid.flat()
  const max = cells.reduce((highest, value) => Math.max(highest, value), 0)
  if (!max) return <p role="status">Nenhuma permanência registrada no campo.</p>

  return <>
    <div className="pitch" aria-hidden="true" style={{ '--cols': data.cols, '--rows': data.rows } as CSSProperties}>
      {cells.map((value, index) => <span key={index} style={{
        backgroundColor: value > 0 ? heatColors[Math.ceil(value / max * heatColors.length) - 1] : undefined,
      }} />)}
      <div className="markings"><i /><b /><em /></div>
    </div>
    <div className="legend">
      <span>Menor permanência</span>
      <span className="swatches" aria-hidden="true">{heatColors.map(color => <i key={color} style={{ backgroundColor: color }} />)}</span>
      <span>Máx. {number.format(max)} s</span>
    </div>
    <details>
      <summary>Ver tempos por zona</summary>
      <table>
        <caption>Zonas ocupadas · linhas de cima para baixo, colunas da esquerda para a direita</caption>
        <thead><tr><th scope="col">Linha</th><th scope="col">Coluna</th><th scope="col">Tempo (s)</th></tr></thead>
        <tbody>{cells.map((value, index) => value > 0 && <tr key={index}>
          <td>{Math.floor(index / data.cols) + 1}</td>
          <td>{index % data.cols + 1}</td>
          <td>{number.format(value)}</td>
        </tr>)}</tbody>
      </table>
    </details>
  </>
}

function Failure({ message, retry }: { message: string; retry: () => void }) {
  return <div><p role="alert">{message}</p><button onClick={retry}>Tentar novamente</button></div>
}

function PlayerAnalysis({ player }: { player: Player }) {
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<Result<[Stats, Grid]>>({ status: 'loading' })
  useEffect(() => {
    let current = true
    Promise.all([query<Stats>('stats', player.id), query<Grid>('heatmap', player.id)]).then(
      value => { if (current) setResult({ status: 'ready', value }) },
      error => { if (current) setResult({ status: 'error', message: String(error) }) },
    )
    return () => { current = false }
  }, [player.id, attempt])

  return <section className="panel" aria-labelledby="player-title">
    <div className="panel-head"><h2 id="player-title">Jogador {player.id}</h2>
      <span>{player.team_id == null ? 'Sem time' : `Time ${player.team_id}`}</span></div>
    <div className="panel-body">
      {result.status === 'loading' && <p role="status">Carregando análise…</p>}
      {result.status === 'error' && <Failure message={result.message} retry={() => {
        setResult({ status: 'loading' })
        setAttempt(attempt + 1)
      }} />}
      {result.status === 'ready' && <>
        <dl className="metrics">
          <div><dt>Distância total</dt><dd>{number.format(result.value[0].totalDistance)} <small>m</small></dd></div>
          <div><dt>Velocidade máxima</dt><dd>{result.value[0].maxSpeedKmh == null ? <small>Indisponível</small> :
            <>{number.format(result.value[0].maxSpeedKmh)} <small>km/h</small></>}</dd></div>
          <div><dt>Quadros com presença</dt><dd>{number.format(player.frame_count)}</dd></div>
        </dl>
        <h3>Mapa de calor</h3>
        <Heatmap data={result.value[1]} />
      </>}
    </div>
  </section>
}

function App() {
  const [attempt, setAttempt] = useState(0)
  const [players, setPlayers] = useState<Result<Player[]>>({ status: 'loading' })
  const [selected, select] = useState<number>()
  useEffect(() => {
    let current = true
    query<Player[]>('players').then(
      entities => {
        if (!current) return
        const value = entities.filter(entity => entity.type.toLowerCase() === 'player')
        select(value[0]?.id)
        setPlayers({ status: 'ready', value })
      },
      error => { if (current) setPlayers({ status: 'error', message: String(error) }) },
    )
    return () => { current = false }
  }, [attempt])

  const player = players.status === 'ready' ? players.value.find(entry => entry.id === selected) : undefined
  return <>
    <header className="brand"><img src={logo} alt="" /><span>TaticAnalytics</span></header>
    <main>
      <div className="intro"><h1>Análise do jogador</h1><p>Partida de exemplo</p></div>
      {players.status === 'loading' && <p role="status">Conectando ao Spring e carregando jogadores…</p>}
      {players.status === 'error' && <Failure message={players.message} retry={() => {
        setPlayers({ status: 'loading' })
        setAttempt(attempt + 1)
      }} />}
      {players.status === 'ready' && (player ? <div className="workspace">
        <section className="selection">
          <label htmlFor="player">Jogador</label>
          <select id="player" value={selected} onChange={event => select(Number(event.target.value))}>
            {players.value.map(entry => <option key={entry.id} value={entry.id}>
              Jogador {entry.id}{entry.team_id == null ? '' : ` · Time ${entry.team_id}`}
            </option>)}
          </select>
          <p>{players.value.length} jogadores rastreados</p>
        </section>
        <PlayerAnalysis key={player.id} player={player} />
      </div> : <p role="status">Nenhum jogador encontrado nesta partida.</p>)}
    </main>
  </>
}

createRoot(document.getElementById('root')!).render(<App />)
