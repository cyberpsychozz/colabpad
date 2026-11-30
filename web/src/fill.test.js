import test from 'node:test';
import assert from 'node:assert/strict';
import { floodRectangles } from './fill.js';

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
