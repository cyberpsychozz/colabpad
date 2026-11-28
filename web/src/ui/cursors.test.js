import assert from 'node:assert/strict';
import { test } from 'node:test';
import { setLocale } from '../i18n/i18n.js';
import { cursorLabel } from './cursors.js';

test('a cursor tag names the host or a numbered guest in the viewer\'s language, never an e-mail', () => {
  setLocale('en');
  assert.equal(cursorLabel({ n: 1, owner: true, role: 'editor' }), '✎ Host');
  assert.equal(cursorLabel({ n: 3, owner: false, role: 'player' }), '▶ Guest 3');
  // Whatever else a payload carries is not shown.
  assert.equal(cursorLabel({ n: 2, owner: false, role: 'editor', name: 'ivan.petrov' }), '✎ Guest 2');
  setLocale('ru');
  assert.equal(cursorLabel({ n: 1, owner: true, role: 'editor' }), '✎ Хозяин');
  assert.equal(cursorLabel({ n: 3, owner: false, role: 'player' }), '▶ Гость 3');
  setLocale('en');
});
