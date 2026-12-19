export type TeamId = 1 | 2
export type TeamMarkerPattern = 'solid' | 'ring'

export type TeamDisplayColor = {
  /** Sanitized original CSS hex color if valid, or null when missing/invalid. Never mutated. */
  original: string | null
  /** Display-only hex color guaranteed >= 4.5:1 against the pitch green. */
  display: string
  /** High-contrast outline color (dark for white/very light uniforms). */
  outline: string
  /** True when the display color is very light and needs a dark outline. */
  isLight: boolean
  /** True when the display color differs from the sanitized original. */
  adjusted: boolean
  /** Marker pattern: 'solid' (filled) or 'ring' (hollow ring, Plan B). */
  pattern: TeamMarkerPattern
  /** WCAG 2.1 contrast ratio of display against the pitch green. */
  pitchContrast: number
}

export type ResolvedTeamColors = {
  1: TeamDisplayColor
  2: TeamDisplayColor
  /** CIEDE2000 color difference (ΔE00) between team 1 and team 2 display colors. */
  deltaE: number
  /** True when ΔE00 >= 25 could not be reached within the finite attempt list; Plan B pattern is active. */
  planB: boolean
}

export type TeamColorMetadata = {
  homeTeamId?: TeamId | null
  homeTeamColor?: unknown
  awayTeamColor?: unknown
  teamColors?: Partial<Record<TeamId, unknown>> | null
}

/** Lighter stripe of `.pitch` in style.css (`--pitch-green`). */
export const PITCH_GREEN = '#29422e'
export const MIN_PITCH_CONTRAST = 4.5
/** Minimum CIEDE2000 ΔE between the two teams' display colors. */
export const MIN_TEAM_DELTA_E = 25
export const DEFAULT_TEAM_COLORS: Readonly<Record<TeamId, string>> = Object.freeze({
  1: '#a9d6ff',
  2: '#f8d396',
})

const LIGHT_OUTLINE = '#16181a'
const DARK_OUTLINE = '#f4f2ed'
const LIGHT_LUMINANCE_THRESHOLD = 0.6
const ACHROMATIC_SATURATION_THRESHOLD = 0.08

type Rgb = { r: number; g: number; b: number }
type Hsl = { h: number; s: number; l: number }
type Lab = { L: number; a: number; b: number }

const HEX_SHORT = /^#([0-9a-f]{3})$/i
const HEX_LONG = /^#([0-9a-f]{6})$/i
const RGB_COMMA = /^rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)$/i
const RGB_SPACE = /^rgb\(\s*(\d{1,3})\s+(\d{1,3})\s+(\d{1,3})\s*\)$/i

const clampByte = (value: number) => Math.max(0, Math.min(255, Math.round(value)))
const toHexByte = (value: number) => clampByte(value).toString(16).padStart(2, '0')
const rgbToHex = ({ r, g, b }: Rgb) => `#${toHexByte(r)}${toHexByte(g)}${toHexByte(b)}`

function hexToRgb(hex: string): Rgb {
  return {
    r: parseInt(hex.slice(1, 3), 16),
    g: parseInt(hex.slice(3, 5), 16),
    b: parseInt(hex.slice(5, 7), 16),
  }
}

/**
 * Strictly validates untrusted CSS color strings.
 * Accepts only `#rgb`, `#rrggbb`, `rgb(r, g, b)`, or `rgb(r g b)` with 0..255 integer channels.
 * Returns a canonical lowercase `#rrggbb` string or `null`. Never throws.
 */
export function parseCssColor(input: unknown): string | null {
  if (typeof input !== 'string' || input.length > 64 || /[^\t -~]/.test(input)) return null
  const trimmed = input.trim()
  if (!trimmed || trimmed.length > 32) return null

  const shortMatch = HEX_SHORT.exec(trimmed)
  if (shortMatch) {
    const [r, g, b] = shortMatch[1].toLowerCase()
    return `#${r}${r}${g}${g}${b}${b}`
  }

  const longMatch = HEX_LONG.exec(trimmed)
  if (longMatch) {
    return `#${longMatch[1].toLowerCase()}`
  }

  const rgbMatch = RGB_COMMA.exec(trimmed) ?? RGB_SPACE.exec(trimmed)
  if (rgbMatch) {
    const r = Number(rgbMatch[1])
    const g = Number(rgbMatch[2])
    const b = Number(rgbMatch[3])
    if (r <= 255 && g <= 255 && b <= 255) {
      return rgbToHex({ r, g, b })
    }
  }

  return null
}

function srgbToLinear(channel: number): number {
  const c = channel / 255
  return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
}

export function relativeLuminance(hex: string): number {
  const { r, g, b } = hexToRgb(hex)
  return 0.2126 * srgbToLinear(r) + 0.7152 * srgbToLinear(g) + 0.0722 * srgbToLinear(b)
}

export function contrastRatio(hexA: string, hexB: string): number {
  const l1 = relativeLuminance(hexA)
  const l2 = relativeLuminance(hexB)
  const lighter = Math.max(l1, l2)
  const darker = Math.min(l1, l2)
  return (lighter + 0.05) / (darker + 0.05)
}

function rgbToHsl({ r, g, b }: Rgb): Hsl {
  const rn = r / 255
  const gn = g / 255
  const bn = b / 255
  const max = Math.max(rn, gn, bn)
  const min = Math.min(rn, gn, bn)
  const l = (max + min) / 2
  const d = max - min
  if (d === 0) return { h: 0, s: 0, l }
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min)
  let h = 0
  if (max === rn) h = ((gn - bn) / d + (gn < bn ? 6 : 0)) * 60
  else if (max === gn) h = ((bn - rn) / d + 2) * 60
  else h = ((rn - gn) / d + 4) * 60
  return { h, s, l }
}

function hslToRgb({ h, s, l }: Hsl): Rgb {
  const hue = ((h % 360) + 360) % 360
  const sat = Math.max(0, Math.min(1, s))
  const light = Math.max(0, Math.min(1, l))
  const c = (1 - Math.abs(2 * light - 1)) * sat
  const x = c * (1 - Math.abs(((hue / 60) % 2) - 1))
  const m = light - c / 2
  let rn = 0
  let gn = 0
  let bn = 0
  if (hue < 60) [rn, gn, bn] = [c, x, 0]
  else if (hue < 120) [rn, gn, bn] = [x, c, 0]
  else if (hue < 180) [rn, gn, bn] = [0, c, x]
  else if (hue < 240) [rn, gn, bn] = [0, x, c]
  else if (hue < 300) [rn, gn, bn] = [x, 0, c]
  else [rn, gn, bn] = [c, 0, x]
  return {
    r: clampByte((rn + m) * 255),
    g: clampByte((gn + m) * 255),
    b: clampByte((bn + m) * 255),
  }
}

function rgbToLab(rgb: Rgb): Lab {
  const rl = srgbToLinear(rgb.r)
  const gl = srgbToLinear(rgb.g)
  const bl = srgbToLinear(rgb.b)

  // sRGB to CIE XYZ (D65)
  const x = (rl * 0.4124564 + gl * 0.3575761 + bl * 0.1804375) / 0.95047
  const y = rl * 0.2126729 + gl * 0.7151522 + bl * 0.072175
  const z = (rl * 0.0193339 + gl * 0.119192 + bl * 0.9503041) / 1.08883

  const f = (t: number) => (t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116)
  const fx = f(x)
  const fy = f(y)
  const fz = f(z)

  return {
    L: 116 * fy - 16,
    a: 500 * (fx - fy),
    b: 200 * (fy - fz),
  }
}

/**
 * CIEDE2000 color difference (ΔE00) between two CIELAB colors.
 * Reference: Sharma, Wu, Dalal (2005).
 */
export function deltaE2000Lab(lab1: Lab, lab2: Lab): number {

  const deg2rad = (deg: number) => (deg * Math.PI) / 180
  const rad2deg = (rad: number) => (rad * 180) / Math.PI

  const C1 = Math.hypot(lab1.a, lab1.b)
  const C2 = Math.hypot(lab2.a, lab2.b)
  const Cbar = (C1 + C2) / 2
  const Cbar7 = Cbar ** 7
  const G = 0.5 * (1 - Math.sqrt(Cbar7 / (Cbar7 + 25 ** 7)))

  const a1p = (1 + G) * lab1.a
  const a2p = (1 + G) * lab2.a
  const C1p = Math.hypot(a1p, lab1.b)
  const C2p = Math.hypot(a2p, lab2.b)

  const h1p = C1p === 0 ? 0 : (rad2deg(Math.atan2(lab1.b, a1p)) + 360) % 360
  const h2p = C2p === 0 ? 0 : (rad2deg(Math.atan2(lab2.b, a2p)) + 360) % 360

  const dLp = lab2.L - lab1.L
  const dCp = C2p - C1p

  let dhp = 0
  if (C1p * C2p !== 0) {
    const diff = h2p - h1p
    if (Math.abs(diff) <= 180) dhp = diff
    else if (diff > 180) dhp = diff - 360
    else dhp = diff + 360
  }
  const dHp = 2 * Math.sqrt(C1p * C2p) * Math.sin(deg2rad(dhp / 2))

  const Lbarp = (lab1.L + lab2.L) / 2
  const Cbarp = (C1p + C2p) / 2

  let hbarp = h1p + h2p
  if (C1p * C2p !== 0) {
    if (Math.abs(h1p - h2p) <= 180) hbarp = (h1p + h2p) / 2
    else if (h1p + h2p < 360) hbarp = (h1p + h2p + 360) / 2
    else hbarp = (h1p + h2p - 360) / 2
  }

  const T =
    1 -
    0.17 * Math.cos(deg2rad(hbarp - 30)) +
    0.24 * Math.cos(deg2rad(2 * hbarp)) +
    0.32 * Math.cos(deg2rad(3 * hbarp + 6)) -
    0.2 * Math.cos(deg2rad(4 * hbarp - 63))

  const dTheta = 30 * Math.exp(-(((hbarp - 275) / 25) ** 2))
  const Cbarp7 = Cbarp ** 7
  const RC = 2 * Math.sqrt(Cbarp7 / (Cbarp7 + 25 ** 7))
  const LbarpMinus50Sq = (Lbarp - 50) ** 2
  const SL = 1 + (0.015 * LbarpMinus50Sq) / Math.sqrt(20 + LbarpMinus50Sq)
  const SC = 1 + 0.045 * Cbarp
  const SH = 1 + 0.015 * Cbarp * T
  const RT = -Math.sin(deg2rad(2 * dTheta)) * RC

  const termL = dLp / SL
  const termC = dCp / SC
  const termH = dHp / SH

  return Math.sqrt(termL ** 2 + termC ** 2 + termH ** 2 + RT * termC * termH)
}

/**
 * CIEDE2000 color difference (ΔE00) between two valid `#rrggbb` hex colors.
 */
export function deltaE2000(hexA: string, hexB: string): number {
  return deltaE2000Lab(rgbToLab(hexToRgb(hexA)), rgbToLab(hexToRgb(hexB)))
}

/**
 * Lifts a dark uniform color along HSL lightness until it reaches at least `minContrast`
 * against `pitchColor` (WCAG relative luminance). Already-readable colors are returned unchanged.
 */
export function liftForPitchContrast(
  hex: string,
  pitchColor = PITCH_GREEN,
  minContrast = MIN_PITCH_CONTRAST,
): string {
  if (contrastRatio(hex, pitchColor) >= minContrast) return hex
  const hsl = rgbToHsl(hexToRgb(hex))
  let low = hsl.l
  let high = 1
  let best = '#ffffff'

  for (let i = 0; i < 24; i++) {
    const mid = (low + high) / 2
    const candidate = rgbToHex(hslToRgb({ h: hsl.h, s: hsl.s, l: mid }))
    if (contrastRatio(candidate, pitchColor) >= minContrast) {
      best = candidate
      high = mid
    } else {
      low = mid
    }
  }
  return best
}

const CHROMATIC_ATTEMPTS: ReadonlyArray<readonly [hueShift: number, lightShift: number, satBoost?: number]> = [
  // Prefer preserving team hue first (chroma / lightness adjustments in the same hue).
  [0, 0, 0.35],
  [0, -0.05, 0.45],
  [0, 0.08, 0.35],
  [0, 0.16, 0.25],
  [0, 0.24, 0.20],
  // Only shift hue if same-hue adjustments cannot reach ΔE00 >= 25.
  [25, 0, 0],
  [-25, 0, 0],
  [35, 0.10, 0],
  [-35, -0.10, 0],
  [55, 0, 0],
  [-55, 0, 0],
  [80, 0, 0],
  [-80, 0, 0],
  [110, 0, 0],
  [-110, 0, 0],
  [145, 0, 0],
  [-145, 0, 0],
  [180, 0, 0],
]

const ACHROMATIC_LIGHTNESS_ATTEMPTS: readonly number[] = [0.64, 0.72, 0.82, 0.92, 1.0]

function buildTeamColor(
  original: string | null,
  display: string,
  pitchColor: string,
  pattern: TeamMarkerPattern,
): TeamDisplayColor {
  const isLight = relativeLuminance(display) >= LIGHT_LUMINANCE_THRESHOLD
  return {
    original,
    display,
    outline: isLight ? LIGHT_OUTLINE : DARK_OUTLINE,
    isLight,
    adjusted: original !== null && display !== original,
    pattern,
    pitchContrast: contrastRatio(display, pitchColor),
  }
}

/**
 * Resolves display-only team colors for the pitch and legends.
 * - Never mutates or writes back original metadata.
 * - Untrusted/invalid colors fall back to DEFAULT_TEAM_COLORS.
 * - Lifts dark uniforms to >= 4.5:1 against `pitchColor`.
 * - Separates similar team colors to CIEDE2000 ΔE >= 25 within a finite attempt list.
 * - Activates Plan B (`pattern: 'ring'` on team 2) when separation cannot be reached.
 */
export function resolveTeamColors(
  rawTeam1?: unknown,
  rawTeam2?: unknown,
  options?: { pitchColor?: string; maxAttempts?: number },
): ResolvedTeamColors {
  const pitchColor = parseCssColor(options?.pitchColor) ?? PITCH_GREEN
  const orig1 = parseCssColor(rawTeam1)
  const orig2 = parseCssColor(rawTeam2)

  let display1 = liftForPitchContrast(orig1 ?? DEFAULT_TEAM_COLORS[1], pitchColor)
  let display2 = liftForPitchContrast(orig2 ?? DEFAULT_TEAM_COLORS[2], pitchColor)
  let currentDeltaE = deltaE2000(display1, display2)
  let planB = false

  if (currentDeltaE < MIN_TEAM_DELTA_E) {
    const hsl1 = rgbToHsl(hexToRgb(display1))
    const hsl2 = rgbToHsl(hexToRgb(display2))
    const maxAttempts = options?.maxAttempts ?? Number.POSITIVE_INFINITY
    let bestDisplay = display2
    let bestDeltaE = currentDeltaE
    let separated = false

    // If team 1 is achromatic (e.g. lifted black/grey) and team 2 is chromatic (e.g. lifted navy),
    // try lightening team 1 first so team 2 keeps its original hue instead of shifting to another color.
    if (hsl1.s < ACHROMATIC_SATURATION_THRESHOLD && hsl2.s >= ACHROMATIC_SATURATION_THRESHOLD && maxAttempts > 0) {
      const boosted2 = liftForPitchContrast(
        rgbToHex(hslToRgb({ h: hsl2.h, s: Math.min(1, hsl2.s + 0.35), l: hsl2.l })),
        pitchColor,
      )
      for (const l1 of [0.82, 0.90, 0.96]) {
        const cand1 = liftForPitchContrast(rgbToHex(hslToRgb({ h: 0, s: 0, l: l1 })), pitchColor)
        const dE = deltaE2000(cand1, boosted2)
        if (dE >= MIN_TEAM_DELTA_E) {
          display1 = cand1
          bestDisplay = boosted2
          bestDeltaE = dE
          separated = true
          break
        }
      }
    }

    if (!separated && hsl2.s >= ACHROMATIC_SATURATION_THRESHOLD) {
      const limit = Math.min(CHROMATIC_ATTEMPTS.length, Math.max(0, maxAttempts))
      for (let i = 0; i < limit; i++) {
        const [hueShift, lightShift, satBoost = 0] = CHROMATIC_ATTEMPTS[i]
        const rawCandidate = rgbToHex(hslToRgb({
          h: hsl2.h + hueShift,
          s: Math.max(0, Math.min(1, hsl2.s + satBoost)),
          l: Math.max(0, Math.min(1, hsl2.l + lightShift)),
        }))
        const candidate = liftForPitchContrast(rawCandidate, pitchColor)
        const dE = deltaE2000(display1, candidate)
        if (dE > bestDeltaE) {
          bestDeltaE = dE
          bestDisplay = candidate
        }
        if (dE >= MIN_TEAM_DELTA_E) {
          separated = true
          break
        }
      }
    } else {
      const limit = Math.min(ACHROMATIC_LIGHTNESS_ATTEMPTS.length, Math.max(0, maxAttempts))
      for (let i = 0; i < limit; i++) {
        const rawCandidate = rgbToHex(hslToRgb({ h: 0, s: 0, l: ACHROMATIC_LIGHTNESS_ATTEMPTS[i] }))
        const candidate = liftForPitchContrast(rawCandidate, pitchColor)
        const dE = deltaE2000(display1, candidate)
        if (dE > bestDeltaE) {
          bestDeltaE = dE
          bestDisplay = candidate
        }
        if (dE >= MIN_TEAM_DELTA_E) {
          separated = true
          break
        }
      }
    }

    display2 = bestDisplay
    currentDeltaE = bestDeltaE
    planB = !separated
  }

  return {
    1: buildTeamColor(orig1, display1, pitchColor, 'solid'),
    2: buildTeamColor(orig2, display2, pitchColor, planB ? 'ring' : 'solid'),
    deltaE: currentDeltaE,
    planB,
  }
}

/**
 * Extracts raw team colors from optional match metadata without mutating it,
 * mapping home/away colors using `homeTeamId` (defaulting to team 1 = home).
 */
export function resolveMatchTeamColors(
  metadata?: TeamColorMetadata | null,
  options?: { pitchColor?: string; maxAttempts?: number },
): ResolvedTeamColors {
  if (!metadata) return resolveTeamColors(undefined, undefined, options)
  const homeId: TeamId = metadata.homeTeamId === 2 ? 2 : 1
  const awayId: TeamId = homeId === 1 ? 2 : 1
  const raw: Partial<Record<TeamId, unknown>> = {
    1: metadata.teamColors?.[1],
    2: metadata.teamColors?.[2],
  }
  if (raw[homeId] === undefined && metadata.homeTeamColor !== undefined) raw[homeId] = metadata.homeTeamColor
  if (raw[awayId] === undefined && metadata.awayTeamColor !== undefined) raw[awayId] = metadata.awayTeamColor
  return resolveTeamColors(raw[1], raw[2], options)
}

export type TeamColorCopy = {
  teamColorsLegend: string
  solidMarker: string
  ringMarker: string
  activeTeam: string
  planBNotice: string
}

export const teamColorCopy: Record<'pt-BR' | 'en', TeamColorCopy> = {
  'pt-BR': {
    teamColorsLegend: 'Cores de exibição no campo',
    solidMarker: 'preenchido',
    ringMarker: 'anel vazado',
    activeTeam: 'time do jogador',
    planBNotice: 'Cores muito próximas: times diferenciados por marcador preenchido e anel vazado.',
  },
  en: {
    teamColorsLegend: 'Pitch display colors',
    solidMarker: 'filled',
    ringMarker: 'hollow ring',
    activeTeam: "player's team",
    planBNotice: 'Very similar colors: teams are distinguished by filled marker and hollow ring.',
  },
}

export type TeamMarkerDescriptor = {
  teamId: TeamId
  shape: 'circle' | 'square'
  pattern: TeamMarkerPattern
  display: string
  outline: string
  isLight: boolean
  className: string
  cssVars: { '--team-color': string; '--team-outline': string }
}

/**
 * Computes the marker descriptor shared by the pitch legend, possession panel, and ranking chips.
 */
export function teamMarkerDescriptor(color: TeamDisplayColor, teamId: TeamId): TeamMarkerDescriptor {
  const className = [
    'team-marker',
    `team-${teamId}`,
    color.pattern === 'ring' ? 'team-marker-ring' : 'team-marker-solid',
    color.isLight ? 'team-marker-light' : '',
  ].filter(Boolean).join(' ')
  return {
    teamId,
    shape: teamId === 1 ? 'circle' : 'square',
    pattern: color.pattern,
    display: color.display,
    outline: color.outline,
    isLight: color.isLight,
    className,
    cssVars: { '--team-color': color.display, '--team-outline': color.outline },
  }
}

export type TeamLegendItem = {
  id: TeamId
  label: string
  isActive: boolean
  marker: TeamMarkerDescriptor
}

export function buildTeamLegend(
  colors: ResolvedTeamColors,
  team1Name: string,
  team2Name: string,
  language: 'pt-BR' | 'en',
  activeTeamId?: number | null,
): { heading: string; items: TeamLegendItem[]; planBNotice: string | null } {
  const t = teamColorCopy[language]
  const teams: Array<{ id: TeamId; name: string; color: TeamDisplayColor }> = [
    { id: 1, name: team1Name, color: colors[1] },
    { id: 2, name: team2Name, color: colors[2] },
  ]
  const items: TeamLegendItem[] = teams.map(({ id, name, color }) => {
    const isActive = activeTeamId === id
    const details: string[] = []
    if (colors.planB) details.push(color.pattern === 'ring' ? t.ringMarker : t.solidMarker)
    if (isActive) details.push(t.activeTeam)
    return {
      id,
      label: details.length ? `${name} (${details.join(' · ')})` : name,
      isActive,
      marker: teamMarkerDescriptor(color, id),
    }
  })
  return {
    heading: t.teamColorsLegend,
    items,
    planBNotice: colors.planB ? t.planBNotice : null,
  }
}
