/**
 * Displacement-map generator for the Liquid Glass effect.
 *
 * Ported to framework-free TypeScript from liquid-glass-react
 * (https://github.com/rdev/liquid-glass-react, src/shader-utils.ts),
 * which in turn adapts https://github.com/shuding/liquid-glass.
 * Both are MIT licensed; see THIRD_PARTY_NOTICES.md in the repository root.
 *
 * Changes from upstream: no React, the map is rendered at a reduced
 * resolution (the SVG filter stretches it), and results are cached by size.
 */

export interface Vec2 {
  x: number;
  y: number;
}

export type Fragment = (uv: Vec2) => Vec2;

const smoothStep = (a: number, b: number, t: number): number => {
  const k = Math.max(0, Math.min(1, (t - a) / (b - a)));
  return k * k * (3 - 2 * k);
};

const len = (x: number, y: number): number => Math.sqrt(x * x + y * y);

const roundedRectSDF = (x: number, y: number, w: number, h: number, r: number): number => {
  const qx = Math.abs(x) - w + r;
  const qy = Math.abs(y) - h + r;
  return Math.min(Math.max(qx, qy), 0) + len(Math.max(qx, 0), Math.max(qy, 0)) - r;
};

/** Lens-like fragment: the centre is magnified, edges bend inward. */
export const liquidGlassFragment: Fragment = (uv) => {
  const ix = uv.x - 0.5;
  const iy = uv.y - 0.5;
  const distanceToEdge = roundedRectSDF(ix, iy, 0.3, 0.2, 0.6);
  const displacement = smoothStep(0.8, 0, distanceToEdge - 0.15);
  const scaled = smoothStep(0, 1, displacement);
  return { x: ix * scaled + 0.5, y: iy * scaled + 0.5 };
};

const MAX_MAP_SIDE = 160;
const cache = new Map<string, string>();

/** Returns a PNG data URL whose R/G(B) channels hold the X/Y displacement. */
export function createDisplacementMap(width: number, height: number, fragment: Fragment = liquidGlassFragment): string {
  const ratio = Math.min(1, MAX_MAP_SIDE / Math.max(width, height, 1));
  const w = Math.max(8, Math.round(width * ratio));
  const h = Math.max(8, Math.round(height * ratio));
  const key = `${w}x${h}`;
  const hit = cache.get(key);
  if (hit) return hit;

  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  if (!ctx) return "";

  const raw = new Float32Array(w * h * 2);
  let maxScale = 0;
  let i = 0;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const pos = fragment({ x: x / w, y: y / h });
      const dx = pos.x * w - x;
      const dy = pos.y * h - y;
      maxScale = Math.max(maxScale, Math.abs(dx), Math.abs(dy));
      raw[i++] = dx;
      raw[i++] = dy;
    }
  }
  maxScale = Math.max(maxScale, 1);

  const image = ctx.createImageData(w, h);
  const data = image.data;
  i = 0;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const edgeDistance = Math.min(x, y, w - x - 1, h - y - 1);
      const edgeFactor = Math.min(1, edgeDistance / 2);
      const dx = (raw[i++] ?? 0) * edgeFactor;
      const dy = (raw[i++] ?? 0) * edgeFactor;
      const r = (dx / maxScale + 0.5) * 255;
      const g = (dy / maxScale + 0.5) * 255;
      const p = (y * w + x) * 4;
      data[p] = Math.max(0, Math.min(255, r));
      data[p + 1] = Math.max(0, Math.min(255, g));
      data[p + 2] = Math.max(0, Math.min(255, g));
      data[p + 3] = 255;
    }
  }
  ctx.putImageData(image, 0, 0);
  const url = canvas.toDataURL();
  cache.set(key, url);
  return url;
}
