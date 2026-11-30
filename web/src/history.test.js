import test from 'node:test';
import assert from 'node:assert/strict';
import { createStrokeHistory } from './history.js';

test('draw and erase undo in gesture order, redo clears after a new gesture', () => {
  const applied = [], history = createStrokeHistory(action => applied.push(action));
  const drawing = { strokeIds: ['left', 'right'], hidden: false };
  const erasing = { seqs: [2], hidden: true };
  history.remember(drawing);
  history.remember(erasing);
  history.undo();
  history.undo();
  assert.deepEqual(applied, [{ ...erasing, hidden: false }, { ...drawing, hidden: true }]);
  assert.equal(history.canUndo, false);
  history.redo();
  assert.deepEqual(applied.at(-1), drawing);
  history.remember({ seqs: [1], hidden: true });
  assert.equal(history.canRedo, false);
});
