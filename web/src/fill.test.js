import test from 'node:test';
import assert from 'node:assert/strict';
import { fillAt, floodRectangles } from './fill.js';

const pixels = rows => ({
  width: rows[0].length, height: rows.length,
  data: Uint8Array.from(rows.flatMap(row => [...row].flatMap(mark => mark === '#' ? [0, 0, 0, 255] : [255, 255, 255, 255]))),
});

test('fill joins rectangular runs and leaves an island alone', () => {
  const grid = pixels(['.......', '.#####.', '.#...#.', '.#.#.#.', '.#...#.', '.#####.', '.......']);
  assert.deepEqual(floodRectangles(grid, 2, 2), [[2, 2, 5, 3], [2, 3, 3, 4], [4, 3, 5, 4], [2, 4, 5, 5]]);
  assert.equal(floodRectangles(grid, 0, 0), null);
  assert.deepEqual(floodRectangles(grid, 3, 3), [[3, 3, 4, 4]]);
});

test('a gap to an edge prevents an accidental open fill', () => {
  assert.equal(floodRectangles(pixels(['#####', '#....', '#####']), 1, 1), null);
});

test('a fill over chunks that have not loaded yet says so instead of calling the area open', () => {
  const camera = { viewW: 100, viewH: 100, chunkSize: 1024, bounds: { w: 4096, h: 4096 }, toWorld: (x, y) => [x + 1000, y + 1000] };
  const store = { tile: (cx, cy) => (cx === 1 && cy === 1 ? null : {}) };
  assert.equal(fillAt({ camera, store, pending: [], point: [1050, 1050], color: '#000000' }), 'loading');
});
