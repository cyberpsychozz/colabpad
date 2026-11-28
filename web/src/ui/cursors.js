// The tag under another player's cursor in a private world. The server sends no name or
// e-mail: the owner is "Host", everyone else "Guest {n}", in this viewer's own language.
import { t } from '../i18n/i18n.js';

export function cursorLabel(cursor) {
  const name = cursor.owner ? t('cursors.host') : t('cursors.guest', { n: cursor.n });
  return `${cursor.role === 'editor' ? '✎' : '▶'} ${name}`;
}
