// Pitch metres -> pixels of the ORIGINAL video, as defined in docs/reference/calibration-sidecar-v1.md
// and cv_pipeline/src/camera_motion.py. Integer pixel coordinates denote pixel centres.

export type Matrix3 = readonly (readonly number[])[]
export type Camera = { width: number; height: number; k1: number }
export type Point = readonly [number, number]

/** Ring radius on the ground, in metres. */
export const RING_RADIUS_METRES = 1
const RING_SAMPLES = 48
// OpenCV perspectiveTransform treats a smaller homogeneous denominator as degenerate (FLT_EPSILON).
const DENOMINATOR_EPSILON = 2 ** -23

const dot = (row: readonly number[], x: number, y: number) => row[0] * x + row[1] * y + row[2]

function perspective(matrix: Matrix3, x: number, y: number): Point | null {
  const w = dot(matrix[2], x, y)
  if (!(Math.abs(w) > DENOMINATOR_EPSILON)) return null
  return [dot(matrix[0], x, y) / w, dot(matrix[1], x, y) / w]
}

export function invert(matrix: Matrix3): Matrix3 | null {
  const [[a, b, c], [d, e, f], [g, h, i]] = matrix
  const A = e * i - f * h, B = f * g - d * i, C = d * h - e * g
  const determinant = a * A + b * B + c * C
  if (!determinant) return null
  const inverse = [
    [A / determinant, (c * h - b * i) / determinant, (b * f - c * e) / determinant],
    [B / determinant, (a * i - c * g) / determinant, (c * d - a * f) / determinant],
    [C / determinant, (b * g - a * h) / determinant, (a * e - b * d) / determinant],
  ]
  return inverse.every(row => row.every(Number.isFinite)) ? inverse : null
}

/** `Lens.distort`: undistorted calibrated pixel -> original video pixel. */
export function distort([px, py]: Point, { width, height, k1 }: Camera): Point {
  const cx = width / 2, cy = height / 2, scale = width / 2
  const ux = (px - cx) / scale, uy = (py - cy) / scale
  let qx = ux, qy = uy
  for (let i = 0; i < 20; i++) {
    const factor = 1 + k1 * Math.min(qx * qx + qy * qy, 2.5)
    qx = ux / factor
    qy = uy / factor
  }
  return [cx + scale * qx, cy + scale * qy]
}

/**
 * Projector for one frame. `matrix` maps undistorted pixels to metres. A point behind the camera,
 * on the horizon, or too far out for the lens model returns null.
 */
export function createProjector(matrix: Matrix3, camera: Camera) {
  const inverse = invert(matrix)
  const anchor = perspective(matrix, camera.width / 2, camera.height * 0.6)
  if (!inverse || !anchor) return null
  const sign = Math.sign(dot(inverse[2], anchor[0], anchor[1]))
  if (!sign) return null
  return (x: number, y: number): Point | null => {
    if (!(dot(inverse[2], x, y) * sign > 0)) return null
    const undistorted = perspective(inverse, x, y)
    if (!undistorted || !(Math.hypot(undistorted[0] - camera.width / 2, undistorted[1] - camera.height / 2)
      < camera.width)) return null
    const pixel = distort(undistorted, camera)
    return Number.isFinite(pixel[0]) && Number.isFinite(pixel[1]) ? pixel : null
  }
}

/**
 * SVG path of a circle on the ground, projected point by point. Null when any sample cannot be
 * projected or the whole ring lies outside the image; a partly visible ring is clipped when drawn.
 */
export function ringPath(project: (x: number, y: number) => Point | null, camera: Camera,
  x: number, y: number, radius = RING_RADIUS_METRES) {
  const points: Point[] = []
  for (let i = 0; i < RING_SAMPLES; i++) {
    const angle = 2 * Math.PI * i / RING_SAMPLES
    const point = project(x + radius * Math.cos(angle), y + radius * Math.sin(angle))
    if (!point) return null
    points.push(point)
  }
  const xs = points.map(point => point[0]), ys = points.map(point => point[1])
  if (Math.max(...xs) < -0.5 || Math.min(...xs) > camera.width - 0.5 ||
      Math.max(...ys) < -0.5 || Math.min(...ys) > camera.height - 0.5) return null
  return `M${points.map(([px, py]) => `${px.toFixed(2)} ${py.toFixed(2)}`).join('L')}Z`
}

/**
 * Downward triangle floating above the player, sized by the ring's width on screen. The homography
 * has no height, so the offset is that width: about twice the ring radius above the feet.
 */
export function markerPath(project: (x: number, y: number) => Point | null, x: number, y: number,
  radius = RING_RADIUS_METRES) {
  const [centre, west, east, south, north] = [[0, 0], [-radius, 0], [radius, 0], [0, -radius], [0, radius]]
    .map(([dx, dy]) => project(x + dx, y + dy))
  if (!centre || !west || !east || !south || !north) return null
  const width = Math.max(Math.abs(east[0] - west[0]), Math.abs(north[0] - south[0]))
  const [px, tip] = [centre[0], centre[1] - width * 0.8]
  const half = width * 0.3, top = tip - width * 0.45
  return `M${(px - half).toFixed(2)} ${top.toFixed(2)}L${(px + half).toFixed(2)} ${top.toFixed(2)}L${px.toFixed(2)} ${tip.toFixed(2)}Z`
}
