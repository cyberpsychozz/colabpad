import { splitAtChunks } from './draw.js';

const interpolate = (a, b, t) => a.map((point, i) => point + (b[i] - point) * t);

export function makePattern(stroke, pattern) {
  if (!pattern || pattern === 'solid' || !stroke.points.length) return stroke;
  const period = pattern === 'dot' ? Math.max(4, 2.6 * stroke.width) : Math.max(6, 4.2 * stroke.width);
  const dash = period * 0.57;
  const points = [];
  let distance = 0, next = 0;
  for (let i = 1; i < stroke.points.length; i++) {
    const a = stroke.points[i - 1], b = stroke.points[i];
    const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (!length) continue;
    const end = distance + length;
    if (pattern === 'dot') {
      while (next <= end) {
        const dot = interpolate(a, b, (next - distance) / length);
        points.push(dot, [...dot]);
        next += period;
      }
    } else {
      while (next < end) {
        const from = Math.max(distance, next), to = Math.min(end, next + dash);
        if (from < to) points.push(interpolate(a, b, (from - distance) / length), interpolate(a, b, (to - distance) / length));
        if (next + dash > end) break;
        next += period;
      }
    }
    distance = end;
  }
  if (!points.length) points.push(stroke.points[0], [...stroke.points[0]]);
  return { ...stroke, kind: 'marks', points };
}

export const isPaired = stroke => stroke.kind === 'fill' || stroke.kind === 'marks';

// Pairs are individual dashes, dots or filled rectangles. Split on chunk
// borders without joining pairs to one another.
export function pairedChunks(stroke, size, bounds) {
  const groups = new Map();
  function add(a, b) {
    const cx = Math.min(Math.ceil(bounds.w / size) - 1, Math.floor((a[0] + b[0]) / 2 / size));
    const cy = Math.min(Math.ceil(bounds.h / size) - 1, Math.floor((a[1] + b[1]) / 2 / size));
    const key = cy * Math.ceil(bounds.w / size) + cx;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(a, b);
  }
  for (let i = 0; i < stroke.points.length; i += 2) {
    const a = stroke.points[i], b = stroke.points[i + 1];
    if (stroke.kind === 'marks') {
      for (const piece of splitAtChunks([a, b], size)) {
        for (let j = 1; j < piece.length; j++) add(piece[j - 1], piece[j]);
      }
    } else {
      for (let cy = Math.floor(a[1] / size); cy * size < b[1]; cy++) {
        for (let cx = Math.floor(a[0] / size); cx * size < b[0]; cx++) {
          add([Math.max(a[0], cx * size), Math.max(a[1], cy * size), 0.5],
              [Math.min(b[0], (cx + 1) * size), Math.min(b[1], (cy + 1) * size), 0.5]);
        }
      }
    }
  }
  return [...groups.values()];
}
