// World backups dialog: daily automatic backups (everyone) and 30-day manual snapshots (Plus).
import { deleteBackup, getBackups, postBackup, postRestoreBackup } from '../api.js';
import { getLocale, t } from '../i18n/i18n.js';
import { trashIcon } from './chrome.js';
import { element, localize, modal, toast } from './dom.js';
import { errorText } from './errors.js';

function formatStamp(ms) {
  return new Date(ms).toLocaleString(getLocale() === 'ru' ? 'ru-RU' : 'en-GB', {
    day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
  });
}

export function backupsButton(canvasId) {
  return element('button', {
    class: 'button quiet', type: 'button', 'data-i18n': 'backups.open',
    onclick: () => openBackups(canvasId),
  });
}

export async function openBackups(canvasId) {
  const body = element('div', { class: 'share' }, element('span', { class: 'spinner small' }));
  const dialog = modal(t('backups.title'), body);
  const problem = element('p', { class: 'form-error', role: 'alert' });

  async function refresh() {
    problem.textContent = '';
    try {
      draw(await getBackups(canvasId));
    } catch (error) {
      body.replaceChildren(element('p', { class: 'form-error' }, errorText(error.code, error.details)));
    }
  }

  function draw(data) {
    const rows = data.backups.map(b => {
      const rowEl = element('div', { class: 'world-row' },
        element('div', { class: 'world-link' },
          element('span', {}, `${t(`backups.kind.${b.kind}`)} · ${formatStamp(b.createdAt)}`),
          element('small', {}, t('moderation.stats', { strokes: b.strokeCount, entities: b.entityCount }))),
        element('button', {
          class: 'button small-btn', type: 'button', 'data-i18n': 'backups.restore',
          onclick: () => {
            const confirmBox = element('div', { class: 'world-confirm', role: 'alertdialog' },
              element('p', { 'data-i18n': 'backups.restoreConfirm' }),
              element('div', { class: 'world-confirm-actions' },
                element('button', {
                  class: 'button primary', type: 'button', 'data-i18n': 'backups.restore',
                  onclick: async () => {
                    try {
                      const restored = await postRestoreBackup(canvasId, b.id);
                      location.href = `/p/${restored.id}`;
                    } catch (error) {
                      problem.textContent = errorText(error.code, error.details);
                      refresh();
                    }
                  },
                }),
                element('button', { class: 'button', type: 'button', 'data-i18n': 'account.cancel', onclick: refresh })));
            rowEl.replaceWith(confirmBox);
            localize(confirmBox);
          },
        }),
        ...(b.kind === 'manual' ? [element('button', {
          class: 'icon-button small', type: 'button', 'data-i18n-label': 'account.delete',
          onclick: async () => {
            try { await deleteBackup(canvasId, b.id); await refresh(); }
            catch (error) { problem.textContent = errorText(error.code, error.details); }
          },
        }, trashIcon())] : []));
      return rowEl;
    });

    const saveBtn = data.canManual
      ? element('button', {
          class: 'button primary', type: 'button', 'data-i18n': 'backups.createManual',
          onclick: async () => {
            problem.textContent = '';
            try {
              await postBackup(canvasId);
              toast(t('backups.saved'));
              await refresh();
            } catch (error) {
              problem.textContent = errorText(error.code, error.details);
            }
          },
        })
      : element('p', { class: 'small-note' },
          element('span', { 'data-i18n': 'backups.plusHint' }), ' ',
          element('a', { class: 'text-link', href: '/plans', 'data-i18n': 'gate.plus' }));

    body.replaceChildren(
      element('h2', { 'data-i18n': 'backups.title' }),
      element('p', { class: 'small-note', 'data-i18n': 'backups.lead' }),
      rows.length ? element('div', { class: 'world-list' }, ...rows) : element('p', { class: 'small-note', 'data-i18n': 'backups.empty' }),
      saveBtn,
      problem);
    localize(dialog);
  }

  await refresh();
}
