// Moderation panel (/moderation) for DB-appointed moderators. Remoderation (5+ reports) first, then Plus.
import { getModerationPlaces, postModerationDecision, postModerationPurge } from '../api.js';
import { onLocaleChange, t } from '../i18n/i18n.js';
import { accountButton, openPrivateWorlds } from './account.js';
import { brand, languageSwitch, refreshLanguageSwitch, siteFooter } from './chrome.js';
import { element, localize } from './dom.js';
import { errorText } from './errors.js';
import { createNavMenu } from './menu.js';

export function openModeration(root) {
  let active = true;
  let mode = 'pending';

  const menu = createNavMenu(() => [
    { href: '/places', key: 'nav.gallery' },
    { href: '/w', key: 'account.sharedWorld' },
    { key: 'account.worlds', onclick: openPrivateWorlds },
  ]);

  const tabs = element('div', { class: 'places-cats', role: 'group' });
  const problem = element('p', { class: 'form-error', role: 'alert' });
  const listBox = element('div', { class: 'moderation-list' }, element('span', { class: 'spinner small' }));

  function renderTabs() {
    tabs.replaceChildren(
      ...['pending', 'reported'].map(m => element('button', {
        class: 'chip-button', type: 'button', 'aria-pressed': String(mode === m),
        'data-i18n': `moderation.tab.${m}`,
        onclick: () => { mode = m; renderTabs(); localize(tabs); load(); },
      })));
  }
  renderTabs();

  const page = element('div', { class: 'home places-page' },
    element('header', { class: 'site-header' },
      brand(), element('span', { class: 'spacer' }),
      menu.el, accountButton(), languageSwitch()),
    element('main', { class: 'places-main' },
      element('h1', { 'data-i18n': 'moderation.title' }),
      tabs,
      problem,
      listBox),
    siteFooter());

  root.replaceChildren(page);
  localize(page);

  function renderItem(item) {
    const noteInput = element('input', {
      type: 'text', maxlength: 200, value: item.moderationNote || '',
      placeholder: t('moderation.note'), 'aria-label': t('moderation.note'),
    });
    const isReportedReview = item.status === 'approved' || item.remoderation;
    const approveBtn = element('button', {
      class: 'button primary', type: 'button',
      'data-i18n': isReportedReview ? 'moderation.keepWorld' : 'moderation.approve',
      onclick: () => decide('approved'),
    });
    const rejectBtn = element('button', {
      class: 'button', type: 'button',
      'data-i18n': isReportedReview ? 'moderation.removeWorld' : 'moderation.reject',
      onclick: () => decide('rejected'),
    });
    const purgeBtn = element('button', {
      class: 'button danger', type: 'button', 'data-i18n': 'moderation.purge',
      onclick: () => {
        const confirmBox = element('div', { class: 'world-confirm', role: 'alertdialog' },
          element('p', { 'data-i18n': 'moderation.purgeConfirm' }),
          element('div', { class: 'world-confirm-actions' },
            element('button', {
              class: 'button danger', type: 'button', 'data-i18n': 'moderation.purgeYes',
              onclick: async () => {
                problem.textContent = '';
                try { await postModerationPurge(item.id); await load(); }
                catch (error) { problem.textContent = errorText(error.code, error.details); }
              },
            }),
            element('button', { class: 'button', type: 'button', 'data-i18n': 'account.cancel', onclick: load })));
        actionsRow.replaceWith(confirmBox);
        localize(confirmBox);
      },
    });
    const actionsRow = element('div', { class: 'inline-form' }, noteInput, approveBtn, rejectBtn, purgeBtn);

    const decide = async status => {
      problem.textContent = '';
      approveBtn.disabled = rejectBtn.disabled = purgeBtn.disabled = true;
      try {
        await postModerationDecision(item.id, status, noteInput.value.trim());
        await load();
      } catch (error) {
        approveBtn.disabled = rejectBtn.disabled = purgeBtn.disabled = false;
        problem.textContent = errorText(error.code, error.details);
      }
    };

    const cardClass = `moderation-card${item.remoderation ? ' remoderation' : item.authorPlus ? ' priority' : ''}`;
    return element('article', { class: cardClass },
      item.previewUrl
        ? element('img', { class: 'place-preview', src: item.previewUrl, alt: item.title })
        : element('div', { class: 'place-preview' }),
      element('div', { class: 'moderation-body' },
        element('div', { class: 'place-meta' },
          ...(item.remoderation ? [element('span', { class: 'remod-pill' }, t('moderation.remoderationBadge', { n: item.reports }))] : []),
          element('span', { class: 'place-cat', 'data-i18n': `places.cat.${item.category}` }),
          ...(item.authorPlus ? [element('span', { class: 'plus-pill', 'data-i18n': 'places.plusBadge' })] : []),
          element('span', { class: 'small-note' }, t('moderation.stats', { strokes: item.strokeCount, entities: item.entityCount })),
          ...(!item.remoderation && item.reports ? [element('span', { class: 'report-pill' }, t('moderation.reports', { n: item.reports }))] : [])),
        element('h3', {}, item.title),
        item.reportReasons?.length
          ? element('ul', { class: 'report-reasons' }, ...item.reportReasons.map(r => element('li', {}, r)))
          : '',
        actionsRow));
  }

  let loadSeq = 0;
  async function load() {
    const reqId = ++loadSeq;
    problem.textContent = '';
    try {
      const data = await getModerationPlaces(mode);
      if (!active || reqId !== loadSeq) return;
      if (!data.places.length) {
        listBox.replaceChildren(element('p', { class: 'small-note', 'data-i18n': 'moderation.empty' }));
      } else {
        listBox.replaceChildren(...data.places.map(renderItem));
      }
      localize(listBox);
    } catch (error) {
      if (!active || reqId !== loadSeq) return;
      const msg = error.code === 'FORBIDDEN_ROLE' ? t('canvas.noAccess') : errorText(error.code, error.details);
      listBox.replaceChildren(element('p', { class: 'form-error' }, msg));
    }
  }

  load();
  const stop = onLocaleChange(() => { localize(page); refreshLanguageSwitch(page); menu.refresh(); load(); });
  return () => { active = false; stop(); menu.destroy(); };
}
