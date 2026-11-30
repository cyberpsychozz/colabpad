import test from 'node:test';
import assert from 'node:assert/strict';
import { makePattern, pairedChunks } from './marks.js';

const point = x => [x, 10, 0.5];

test('dots keep their spacing across bends and input samples', () => {
  const result = makePattern({ width: 2, points: [point(0), point(3), point(9), [9, 14, 0.5]] }, 'dot');
  assert.equal(result.kind, 'marks');
  assert.deepEqual(result.points.map(p => p.map(n => Math.round(n * 10) / 10)),
    [point(0), point(0), point(5.2), point(5.2), [9, 11.4, 0.5], [9, 11.4, 0.5]]);
});

test('a fill rectangle crossing four chunks is tiled without lost area', () => {
  const stroke = { kind: 'fill', points: [[8, 6, 0.5], [14, 16, 0.5]] };
  const chunks = pairedChunks(stroke, 10, { w: 20, h: 20 });
  assert.equal(chunks.length, 4);
  assert.equal(chunks.reduce((sum, [a, b]) => sum + (b[0] - a[0]) * (b[1] - a[1]), 0), 60);
});
