import test from 'node:test';
import assert from 'node:assert/strict';
import { shapePoints } from './shapes.js';

test('line endpoints and Shift snapping work in both directions', () => {
  assert.deepEqual(shapePoints('line', [10, 20], [80, 24], true), [[10, 20, 0.5], [80, 20, 0.5]]);
  assert.deepEqual(shapePoints('line', [50, 50], [21, 81], true), [[50, 50, 0.5], [21, 79, 0.5]]);
});

test('Shift produces square and circular outlines in the drag box', () => {
  const square = shapePoints('rectangle', [20, 20], [5, 30], true);
  assert.deepEqual([...new Set(square.map(p => p.join(',')))], ['20,20,0.5', '10,20,0.5', '10,30,0.5', '20,30,0.5']);
  const circle = shapePoints('ellipse', [20, 20], [5, 30], true);
  assert.deepEqual(circle[0], circle.at(-1));
  for (const [x, y] of circle) assert.ok(Math.abs(Math.hypot(x - 15, y - 25) - 5) < 1e-8);
});
