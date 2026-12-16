export const copy = {
  'pt-BR': {
    profile: 'Análise do jogador', ranking: 'Ranking de jogadores', rank: 'Ranking', sample: 'Partida de exemplo',
    player: 'Jogador', team: 'Time', noTeam: 'Sem time', distance: 'Distância', speed: 'Velocidade máxima',
    frames: 'Quadros com presença', peak: 'Pico por célula', heat: 'Mapa de calor',
    pitch: 'Permanência por célula · campo de 105 × 68 m', zones: 'Tempo por zona', cell: 'Célula',
    time: 'Permanência', row: 'Linha', col: 'Coluna', allZones: 'Ver todas as zonas', fewerZones: 'Mostrar menos zonas',
    loading: 'Carregando dados da partida…', error: 'O serviço local de análise não respondeu.',
    retry: 'Tentar novamente', empty: 'Nenhum jogador encontrado nesta partida.',
    noZones: 'Nenhuma permanência registrada no campo.', open: 'Abrir perfil', position: 'Pos.',
    language: 'Idioma', unavailable: 'Indisponível', sortDistance: 'Ordenar por distância',
    sortSpeed: 'Ordenar por velocidade máxima',
  },
  en: {
    profile: 'Player analysis', ranking: 'Player ranking', rank: 'Ranking', sample: 'Sample match',
    player: 'Player', team: 'Team', noTeam: 'No team', distance: 'Distance', speed: 'Top speed',
    frames: 'Frames present', peak: 'Peak per cell', heat: 'Heatmap',
    pitch: 'Time per cell · 105 × 68 m pitch', zones: 'Time by zone', cell: 'Cell',
    time: 'Time spent', row: 'Row', col: 'Column', allZones: 'Show all zones', fewerZones: 'Show fewer zones',
    loading: 'Loading match data…', error: 'The local analytics service did not respond.',
    retry: 'Try again', empty: 'No players found in this match.',
    noZones: 'No time on the pitch was recorded.', open: 'Open profile', position: 'Pos.',
    language: 'Language', unavailable: 'Unavailable', sortDistance: 'Sort by distance',
    sortSpeed: 'Sort by top speed',
  },
}

export type Language = keyof typeof copy
