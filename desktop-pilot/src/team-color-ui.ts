import { createElement } from 'react'
import type { CSSProperties } from 'react'
import { buildTeamLegend, teamColorCopy, teamMarkerDescriptor } from './team-colors.ts'
import type { ResolvedTeamColors, TeamDisplayColor, TeamId } from './team-colors.ts'

export { teamColorCopy }

export function teamColorVars(color: TeamDisplayColor): CSSProperties {
  return {
    '--team-color': color.display,
    '--team-outline': color.outline,
  } as CSSProperties
}

export function TeamMarker({ color, teamId }: { color: TeamDisplayColor; teamId: TeamId }) {
  const descriptor = teamMarkerDescriptor(color, teamId)
  return createElement('i', {
    className: descriptor.className,
    style: descriptor.cssVars as CSSProperties,
    'aria-hidden': 'true',
  })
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
  const legend = buildTeamLegend(colors, team1Name, team2Name, language, activeTeamId)
  return createElement(
    'div',
    { className: 'team-color-legend', role: 'group', 'aria-label': legend.heading },
    createElement(
      'ul',
      { className: 'legend' },
      legend.items.map(item =>
        createElement(
          'li',
          {
            key: item.id,
            className: item.isActive ? 'team-legend-active' : undefined,
            'aria-current': item.isActive ? 'true' : undefined,
          },
          createElement('i', {
            className: item.marker.className,
            style: item.marker.cssVars as CSSProperties,
            'aria-hidden': 'true',
          }),
          createElement('span', null, item.label),
        ),
      ),
    ),
    legend.planBNotice
      ? createElement('p', { className: 'team-plan-b-note' }, legend.planBNotice)
      : null,
  )
}
