import type { CSSProperties } from 'react'
import type { ResolvedTeamColors, TeamDisplayColor, TeamId } from './team-colors'

export type TeamColorCopy = {
  teamColorsLegend: string
  solidMarker: string
  ringMarker: string
  planBNotice: string
}

export const teamColorCopy: Record<'pt-BR' | 'en', TeamColorCopy> = {
  'pt-BR': {
    teamColorsLegend: 'Cores de exibição no campo',
    solidMarker: 'preenchido',
    ringMarker: 'anel vazado',
    planBNotice: 'Cores muito próximas: times diferenciados por marcador preenchido e anel vazado.',
  },
  en: {
    teamColorsLegend: 'Pitch display colors',
    solidMarker: 'filled',
    ringMarker: 'hollow ring',
    planBNotice: 'Very similar colors: teams are distinguished by filled marker and hollow ring.',
  },
}

export function teamColorVars(color: TeamDisplayColor): CSSProperties {
  return {
    '--team-color': color.display,
    '--team-outline': color.outline,
  } as CSSProperties
}

export function TeamMarker({ color, teamId }: { color: TeamDisplayColor; teamId: TeamId }) {
  const classes = [
    'team-marker',
    `team-${teamId}`,
    color.pattern === 'ring' ? 'team-marker-ring' : 'team-marker-solid',
    color.isLight ? 'team-marker-light' : '',
  ].filter(Boolean).join(' ')
  return <i className={classes} style={teamColorVars(color)} aria-hidden="true" />
}

export function TeamColorLegend({
  colors,
  team1Name,
  team2Name,
  language,
  activeTeamId,
}: {
  colors: ResolvedTeamColors
  team1Name: string
  team2Name: string
  language: 'pt-BR' | 'en'
  activeTeamId?: number | null
}) {
  const t = teamColorCopy[language]
  const teams: Array<{ id: TeamId; name: string; color: TeamDisplayColor }> = [
    { id: 1, name: team1Name, color: colors[1] },
    { id: 2, name: team2Name, color: colors[2] },
  ]
  return <div className="team-color-legend" role="group" aria-label={t.teamColorsLegend}>
    <ul className="legend">
      {teams.map(({ id, name, color }) => (
        <li key={id} className={activeTeamId === id ? 'team-legend-active' : undefined}>
          <TeamMarker color={color} teamId={id} />
          <span>
            {name}
            {colors.planB && ` (${color.pattern === 'ring' ? t.ringMarker : t.solidMarker})`}
          </span>
        </li>
      ))}
    </ul>
    {colors.planB && <p className="team-plan-b-note">{t.planBNotice}</p>}
  </div>
}
