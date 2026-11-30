import { renderStroke } from './draw.js';

// Flood from a seed in the static ink, joining equal runs on successive rows.
// An open region reaches the sample edge. Return null before writing any ink.
// fillAt returns 'loading' while a chunk under the sample has no tile yet.
export function floodRectangles({ data, width, height }, x, y) {
  if (x < 0 || y < 0 || x >= width || y >= height) return null;
  const total = width * height, first = y * width + x;
  const seen = new Uint8Array(total), queue = new Int32Array(total);
  const target = data.subarray(first * 4, first * 4 + 3);
  let end = 0;
  const visit = index => {
    if (seen[index]) return;
    seen[index] = 1;
    if (!target.every((value, i) => Math.abs(data[index * 4 + i] - value) <= 36)) return;
    seen[index] = 2;
    queue[end++] = index;
  };
  visit(first);
  for (let i = 0; i < end; i++) {
    const index = queue[i], column = index % width;
    if (!column || column === width - 1 || index < width || index >= total - width) return null;
    visit(index - 1);
    visit(index + 1);
    visit(index - width);
    visit(index + width);
  }

  const rectangles = [];
  let previous = new Map();
  for (let row = 0; row < height; row++) {
    const current = new Map();
    for (let start = 0; start < width;) {
      if (seen[row * width + start] !== 2) { start++; continue; }
      let stop = start + 1;
      while (stop < width && seen[row * width + stop] === 2) stop++;
      const key = start * (width + 1) + stop;
      const rectangle = previous.get(key) ?? [start, row, stop, row + 1];
      if (previous.has(key)) rectangle[3] = row + 1;
      else rectangles.push(rectangle);
      current.set(key, rectangle);
      start = stop;
    }
    previous = current;
  }
  return rectangles;
}

export function fillAt({ camera, store, pending, point: [x, y], color }) {
  const [left, top] = camera.toWorld(0, 0), [right, bottom] = camera.toWorld(camera.viewW, camera.viewH);
  const x0 = Math.max(0, Math.ceil(left), Math.floor(x) - 512);
  const y0 = Math.max(0, Math.ceil(top), Math.floor(y) - 512);
  const x1 = Math.min(camera.bounds.w, Math.floor(right), Math.floor(x) + 512);
  const y1 = Math.min(camera.bounds.h, Math.floor(bottom), Math.floor(y) + 512);
  if (x1 <= x0 || y1 <= y0) return null;
  const size = camera.chunkSize;
  const tiles = [];
  for (let cy = Math.floor(y0 / size); cy < Math.ceil(y1 / size); cy++) {
    for (let cx = Math.floor(x0 / size); cx < Math.ceil(x1 / size); cx++) {
      const tile = store.tile(cx, cy);
      // Unloaded ink would let the paint leak: wait for it rather than guess.
      if (!tile) return 'loading';
      tiles.push([tile, cx, cy]);
    }
  }
  const sample = document.createElement('canvas');
  sample.width = x1 - x0;
  sample.height = y1 - y0;
  const ctx = sample.getContext('2d', { willReadFrequently: true });
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, sample.width, sample.height);
  ctx.translate(-x0, -y0);
  for (const [tile, cx, cy] of tiles) ctx.drawImage(tile, cx * size, cy * size);
  for (const stroke of pending) renderStroke(ctx, stroke);
  const seedX = Math.floor(x) - x0, seedY = Math.floor(y) - y0;
  if (seedX < 0 || seedY < 0 || seedX >= sample.width || seedY >= sample.height) return null;
  const pixels = ctx.getImageData(0, 0, sample.width, sample.height);
  const seed = (seedY * sample.width + seedX) * 4;
  if ([1, 3, 5].every((offset, i) => Number.parseInt(color.slice(offset, offset + 2), 16) === pixels.data[seed + i])) return [];
  const rectangles = floodRectangles(pixels, seedX, seedY);
  return rectangles?.flatMap(([l, t, r, b]) => [[l + x0, t + y0, 0.5], [r + x0, b + y0, 0.5]]) ?? null;
}
