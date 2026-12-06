// Community places gallery (/places), "My Worlds" (bounded drafts & downloaded copies), and publish dialog.
import {
  ApiError, deleteWorld, getMyPlaceWorlds, getPlaces,
  postActivatePlaceWorld, postPlace, postPlaceLike, postPlacePlay,
  postPlaceReport, postPlaceWorld,
} from '../api.js';
import { onLocaleChange, t } from '../i18n/i18n.js';
import { currentMe } from '../me.js';
import { accountButton, openAccount, openPrivateWorlds } from './account.js';
import { brand, languageSwitch, refreshLanguageSwitch, siteFooter, trashIcon } from './chrome.js';
import { element, localize, modal, toast } from './dom.js';
import { errorText } from './errors.js';
import { createNavMenu } from './menu.js';

export const PLACE_CATEGORIES = ['race', 'park', 'battle', 'art', 'puzzle', 'other'];
const REPORT_PRESETS = ['nsfw', 'abuse', 'spam', 'broken'];

export function publishButton(canvasId, currentTitle = '') {
  return element('button', {
    class: 'button quiet', type: 'button', 'data-i18n': 'publish.open',
    onclick: () => openPublish(canvasId, currentTitle),
  });
}

export function openPublish(canvasId, currentTitle = '', onSuccess = null) {
  const titleInput = element('input', {
    type: 'text', required: true, maxlength: 60, value: currentTitle || '',
    placeholder: t('publish.worldTitle'), 'aria-label': t('publish.worldTitle'),
  });
  const select = element('select', { 'aria-label': t('publish.category') },
    ...PLACE_CATEGORIES.map(cat => element('option', { value: cat }, t(`places.cat.${cat}`))));
  const problem = element('p', { class: 'form-error', role: 'alert' });
  const submit = element('button', { class: 'button primary', type: 'submit', 'data-i18n': 'publish.submit' });

  const form = element('form', { class: 'stack-form', onsubmit: async event => {
    event.preventDefault();
    problem.textContent = '';
    submit.disabled = true;
    try {
      await postPlace(canvasId, titleInput.value.trim(), select.value);
      dialog.close();
      toast(t(currentMe().plan === 'plus' ? 'publish.sentPlus' : 'publish.sent'), 5000);
      if (onSuccess) onSuccess();
    } catch (error) {
      problem.textContent = errorText(error.code, error.details);
    } finally {
      submit.disabled = false;
    }
  } },
    element('h2', { 'data-i18n': 'publish.title' }),
    element('p', { class: 'small-note', 'data-i18n': 'publish.lead' }),
    element('label', { 'data-i18n': 'publish.worldTitle' }), titleInput,
    element('label', { 'data-i18n': 'publish.category' }), select,
    problem,
    element('div', { class: 'dialog-actions' }, submit));

  const dialog = modal(t('publish.title'), form);
  localize(dialog);
  titleInput.focus();
}

function openReplaceConfirm(activeTitle, onConfirm) {
  const problem = element('p', { class: 'form-error', role: 'alert' });
  const confirmBtn = element('button', {
    class: 'button danger', type: 'button', 'data-i18n': 'places.replaceConfirm',
    onclick: async () => {
      problem.textContent = '';
      confirmBtn.disabled = true;
      try {
        await onConfirm();
        dialog.close();
      } catch (error) {
        problem.textContent = errorText(error.code, error.details);
        confirmBtn.disabled = false;
      }
    },
  });
  const cancelBtn = element('button', {
    class: 'button', type: 'button', 'data-i18n': 'account.cancel',
    onclick: () => dialog.close(),
  });
  const body = element('div', { class: 'stack-form' },
    element('h2', { 'data-i18n': 'places.replaceTitle' }),
    element('p', {}, t('places.replaceBody', { title: activeTitle || '' })),
    problem,
    element('div', { class: 'dialog-actions' }, cancelBtn, confirmBtn));
  const dialog = modal(t('places.replaceTitle'), body);
  localize(dialog);
  cancelBtn.focus();
}

function openReportDialog(placeId) {
  let selected = '';
  const customInput = element('input', {
    type: 'text', minlength: 3, maxlength: 200, hidden: true,
    placeholder: t('places.reportPrompt'), 'aria-label': t('places.reportPrompt'),
  });
  const problem = element('p', { class: 'form-error', role: 'alert' });
  const send = element('button', { class: 'button danger', type: 'submit', 'data-i18n': 'places.reportSend' });
  const chipsBox = element('div', { class: 'report-presets', role: 'group' });

  function renderPresets() {
    const keys = [...REPORT_PRESETS, 'other'];
    chipsBox.replaceChildren(...keys.map(key => element('button', {
      class: 'chip-button', type: 'button',
      'aria-pressed': String(selected === key),
      'data-i18n': `places.reportPreset.${key}`,
      onclick: () => {
        selected = key;
        customInput.hidden = key !== 'other';
        customInput.required = key === 'other';
        problem.textContent = '';
        renderPresets();
        localize(chipsBox);
        if (key === 'other') customInput.focus();
      },
    })));
  }
  renderPresets();

  const form = element('form', { class: 'stack-form', onsubmit: async event => {
    event.preventDefault();
    problem.textContent = '';
    if (!selected) {
      problem.textContent = t('places.reportPick');
      return;
    }
    const reason = selected === 'other'
      ? customInput.value.trim()
      : t(`places.reportPreset.${selected}`);
    if (reason.length < 3) {
      problem.textContent = t('places.reportPick');
      return;
    }
    send.disabled = true;
    try {
      await postPlaceReport(placeId, reason);
      dialog.close();
      toast(t('places.reported'));
    } catch (error) {
      problem.textContent = errorText(error.code, error.details);
    } finally {
      send.disabled = false;
    }
  } },
    element('h2', { 'data-i18n': 'places.report' }),
    chipsBox,
    customInput,
    problem,
    element('div', { class: 'dialog-actions' }, send));
  const dialog = modal(t('places.report'), form);
  localize(dialog);
}

export function openPlaces(root) {
  let active = true;
  let query = '';
  let category = '';
  let sort = 'popular';
  let searchTimer = 0;

  const menu = createNavMenu(() => [
    { href: '/w', key: 'account.sharedWorld' },
    { key: 'account.worlds', onclick: openPrivateWorlds },
    ...(currentMe().moderator ? [{ href: '/moderation', key: 'nav.moderation' }] : []),
  ]);

  const searchInput = element('input', {
    class: 'places-search', type: 'search', maxlength: 60,
    'data-i18n-label': 'places.search', placeholder: t('places.search'),
    oninput: () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => { query = searchInput.value.trim(); loadGallery(); }, 220);
    },
  });

  const sortSelect = element('select', {
    'aria-label': t('places.sort.popular'),
    onchange: () => { sort = sortSelect.value; loadGallery(); },
  },
    element('option', { value: 'popular', 'data-i18n': 'places.sort.popular' }),
    element('option', { value: 'new', 'data-i18n': 'places.sort.new' }));

  const createBtn = element('button', {
    class: 'button primary', type: 'button', 'data-i18n': 'places.createOwn',
    onclick: () => {
      if (!currentMe().user) { openAccount(); return; }
      const titleInput = element('input', {
        type: 'text', required: true, maxlength: 60,
        placeholder: t('account.newWorld'), 'aria-label': t('account.newWorld'),
      });
      const err = element('p', { class: 'form-error', role: 'alert' });
      const dlg = modal(t('places.createOwn'), element('form', { class: 'stack-form', onsubmit: async e => {
        e.preventDefault();
        err.textContent = '';
        try {
          const created = await postPlaceWorld(titleInput.value.trim());
          location.href = `/p/${created.id}`;
        } catch (error) {
          err.textContent = errorText(error.code, error.details);
        }
      } }, element('h2', { 'data-i18n': 'places.createOwn' }), titleInput, err,
        element('div', { class: 'dialog-actions' }, element('button', { class: 'button primary', type: 'submit', 'data-i18n': 'account.create' }))));
      localize(dlg);
      titleInput.focus();
    },
  });

  const catsBar = element('div', { class: 'places-cats', role: 'group' });
  function renderCats() {
    const all = [['', 'places.cat.all'], ...PLACE_CATEGORIES.map(c => [c, `places.cat.${c}`])];
    catsBar.replaceChildren(...all.map(([val, key]) => element('button', {
      class: 'chip-button', type: 'button', 'aria-pressed': String(category === val), 'data-i18n': key,
      onclick: () => { category = val; renderCats(); localize(catsBar); loadGallery(); },
    })));
  }
  renderCats();

  const problem = element('p', { class: 'form-error', role: 'alert' });
  const grid = element('div', { class: 'place-grid' }, element('span', { class: 'spinner small' }));
  const mineBox = element('section', { class: 'places-mine', hidden: true });

  const page = element('div', { class: 'home places-page' },
    element('header', { class: 'site-header' },
      brand(), element('span', { class: 'spacer' }),
      menu.el, accountButton(), languageSwitch()),
    element('main', { class: 'places-main' },
      element('div', { class: 'places-hero' },
        element('div', {},
          element('h1', { 'data-i18n': 'places.title' }),
          element('p', { class: 'small-note', 'data-i18n': 'places.lead' })),
        createBtn),
      mineBox,
      element('div', { class: 'places-toolbar' }, searchInput, sortSelect),
      catsBar,
      problem,
      grid),
    siteFooter());

  root.replaceChildren(page);
  localize(page);

  function renderCard(place) {
    const likeBtn = element('button', {
      class: `button quiet small-btn${place.liked ? ' liked' : ''}`, type: 'button',
      'aria-pressed': String(Boolean(place.liked)),
      'aria-label': t('places.like'),
      onclick: async () => {
        if (!currentMe().user) { openAccount(); return; }
        try {
          const res = await postPlaceLike(place.id);
          place.liked = res.liked;
          place.likes = res.likes;
          likeBtn.classList.toggle('liked', res.liked);
          likeBtn.setAttribute('aria-pressed', String(res.liked));
          likeBtn.textContent = `♥ ${res.likes}`;
        } catch (error) {
          problem.textContent = errorText(error.code, error.details);
        }
      },
    }, `♥ ${place.likes}`);

    const playBtn = element('button', {
      class: 'button primary small-btn', type: 'button', 'data-i18n': 'places.play',
      onclick: async () => {
        if (!currentMe().user) { openAccount(); return; }
        problem.textContent = '';
        playBtn.disabled = true;
        try {
          const cloned = await postPlacePlay(place.id, false);
          location.href = `/p/${cloned.id}`;
        } catch (error) {
          if (error instanceof ApiError && error.code === 'REPLACE_CONFIRM_REQUIRED') {
            openReplaceConfirm(error.details?.activeTitle, async () => {
              const cloned = await postPlacePlay(place.id, true);
              location.href = `/p/${cloned.id}`;
            });
          } else {
            problem.textContent = errorText(error.code, error.details);
          }
        } finally {
          playBtn.disabled = false;
        }
      },
    });

    const reportBtn = element('button', {
      class: 'icon-button small', type: 'button', 'data-i18n-label': 'places.report', 'data-i18n-title': 'places.report',
      onclick: () => {
        if (!currentMe().user) { openAccount(); return; }
        openReportDialog(place.id);
      },
    }, '⚑');

    return element('article', { class: 'place-card' },
      place.previewUrl
        ? element('img', { class: 'place-preview', src: place.previewUrl, alt: place.title, loading: 'lazy' })
        : element('div', { class: 'place-preview' }),
      element('div', { class: 'place-body' },
        element('div', { class: 'place-meta' },
          element('span', { class: 'place-cat', 'data-i18n': `places.cat.${place.category}` }),
          ...(place.authorPlus ? [element('span', { class: 'plus-pill', 'data-i18n': 'places.plusBadge' })] : [])),
        element('h3', { class: 'place-title' }, place.title),
        element('div', { class: 'place-footer' },
          likeBtn,
          element('span', { class: 'place-plays' }, t('places.plays', { n: place.plays })),
          element('span', { class: 'spacer' }),
          reportBtn,
          playBtn)));
  }

  let gallerySeq = 0;
  async function loadGallery() {
    const reqId = ++gallerySeq;
    problem.textContent = '';
    try {
      const data = await getPlaces({ q: query, category, sort });
      if (!active || reqId !== gallerySeq) return;
      if (!data.places.length) {
        grid.replaceChildren(element('p', { class: 'small-note', 'data-i18n': 'places.empty' }));
      } else {
        grid.replaceChildren(...data.places.map(renderCard));
      }
      localize(grid);
    } catch (error) {
      if (active && reqId === gallerySeq) problem.textContent = errorText(error.code, error.details);
    }
  }

  function renderDraftRow(d) {
    const latest = d.latestPlace;
    const statusKey = !d.dirty && latest
      ? `places.status.${latest.status}`
      : latest?.status === 'rejected'
        ? 'places.status.rejected'
        : 'places.draftDirty';
    const rowEl = element('div', { class: 'world-row-wrap' });
    const mainRow = element('div', { class: 'world-row' },
      element('a', { class: 'world-link', href: `/p/${d.id}` },
        element('span', {}, d.title),
        element('small', { 'data-i18n': statusKey })),
      ...(d.dirty || !latest || latest.status === 'rejected'
        ? [element('button', {
            class: 'button quiet small-btn', type: 'button', 'data-i18n': 'publish.open',
            onclick: () => openPublish(d.id, d.title, () => { loadMyWorlds(); loadGallery(); }),
          })]
        : []),
      element('button', {
        class: 'icon-button small', type: 'button',
        'data-i18n-label': 'account.delete', 'data-i18n-title': 'account.delete',
        onclick: () => {
          const confirmBox = element('div', { class: 'world-confirm', role: 'alertdialog' },
            element('p', {}, t('account.deleteConfirm', { title: d.title })),
            element('div', { class: 'world-confirm-actions' },
              element('button', {
                class: 'button danger', type: 'button', 'data-i18n': 'account.deleteYes',
                onclick: async () => {
                  try { await deleteWorld(d.id); await loadMyWorlds(); }
                  catch (error) { problem.textContent = errorText(error.code, error.details); }
                },
              }),
              element('button', { class: 'button', type: 'button', 'data-i18n': 'account.cancel', onclick: loadMyWorlds })));
          rowEl.replaceWith(confirmBox);
          localize(confirmBox);
        },
      }, trashIcon()));
    rowEl.append(mainRow);
    if (latest?.status === 'rejected') {
      rowEl.append(element('div', { class: 'reject-banner', role: 'status' },
        t('places.rejectedNote', { note: latest.moderationNote || t('places.status.rejected') })));
    }
    return rowEl;
  }

  function renderClonedRow(c) {
    const rowEl = element('div', { class: 'world-row' });
    const openAction = async () => {
      problem.textContent = '';
      try {
        await postActivatePlaceWorld(c.id, false);
        location.href = `/p/${c.id}`;
      } catch (error) {
        if (error instanceof ApiError && error.code === 'REPLACE_CONFIRM_REQUIRED') {
          openReplaceConfirm(error.details?.activeTitle, async () => {
            await postActivatePlaceWorld(c.id, true);
            location.href = `/p/${c.id}`;
          });
        } else {
          problem.textContent = errorText(error.code, error.details);
        }
      }
    };
    const link = c.frozen
      ? element('button', { class: 'world-link world-link-btn', type: 'button', onclick: openAction },
          element('span', {}, c.title),
          element('small', { 'data-i18n': 'account.frozen' }))
      : element('a', { class: 'world-link', href: `/p/${c.id}` },
          element('span', {}, c.title),
          element('small', { 'data-i18n': 'places.open' }));

    rowEl.append(
      link,
      ...(c.frozen ? [element('button', {
        class: 'button quiet small-btn', type: 'button', 'data-i18n': 'places.unfreeze', onclick: openAction,
      })] : []),
      element('button', {
        class: 'icon-button small', type: 'button',
        'data-i18n-label': 'account.delete', 'data-i18n-title': 'account.delete',
        onclick: () => {
          const confirmBox = element('div', { class: 'world-confirm', role: 'alertdialog' },
            element('p', {}, t('account.deleteConfirm', { title: c.title })),
            element('div', { class: 'world-confirm-actions' },
              element('button', {
                class: 'button danger', type: 'button', 'data-i18n': 'account.deleteYes',
                onclick: async () => {
                  try { await deleteWorld(c.id); await loadMyWorlds(); }
                  catch (error) { problem.textContent = errorText(error.code, error.details); }
                },
              }),
              element('button', { class: 'button', type: 'button', 'data-i18n': 'account.cancel', onclick: loadMyWorlds })));
          rowEl.replaceWith(confirmBox);
          localize(confirmBox);
        },
      }, trashIcon()));
    return rowEl;
  }

  async function loadMyWorlds() {
    if (!currentMe().user) { mineBox.hidden = true; return; }
    try {
      const data = await getMyPlaceWorlds();
      if (!active) return;
      mineBox.hidden = false;
      const q = data.quotas;
      const draftsEl = data.drafts.length
        ? element('div', { class: 'world-list' }, ...data.drafts.map(renderDraftRow))
        : element('p', { class: 'small-note', 'data-i18n': 'places.draftEmpty' });
      const clonedEl = data.cloned.length
        ? element('div', { class: 'world-list' }, ...data.cloned.map(renderClonedRow))
        : element('p', { class: 'small-note', 'data-i18n': 'places.clonedEmpty' });
      mineBox.replaceChildren(
        element('div', { class: 'my-worlds-head' },
          element('h2', { 'data-i18n': 'places.myWorldsTitle' }),
          element('span', { class: 'small-note' }, t('places.quotas', {
            unpubUsed: q.unpublishedUsed, unpubMax: q.unpublishedMax,
            pubUsed: q.monthlyPublishesUsed, pubMax: q.monthlyPublishesMax,
            clonedUsed: data.cloned.filter(c => !c.frozen).length, clonedMax: q.clonedMax,
          }))),
        element('div', { class: 'my-worlds-grid' },
          element('div', { class: 'my-worlds-col' },
            element('h3', { 'data-i18n': 'places.draftsTitle' }),
            draftsEl),
          element('div', { class: 'my-worlds-col' },
            element('h3', { 'data-i18n': 'places.clonedTitle' }),
            clonedEl)));
      localize(mineBox);
    } catch {
      mineBox.hidden = true;
    }
  }

  loadGallery();
  loadMyWorlds();

  const stopLocale = onLocaleChange(() => {
    searchInput.placeholder = t('places.search');
    localize(page);
    refreshLanguageSwitch(page);
    menu.refresh();
    loadGallery();
    loadMyWorlds();
  });
  return () => { active = false; clearTimeout(searchTimer); stopLocale(); menu.destroy(); };
}
