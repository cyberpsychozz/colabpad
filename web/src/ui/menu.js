// Compact unified header menu button + popover anchored next to the account button.
import { element, localize } from './dom.js';

export function createNavMenu(getItems) {
  let open = false;
  const trigger = element('button', {
    class: 'button quiet menu-trigger',
    type: 'button',
    'aria-haspopup': 'menu',
    'aria-expanded': 'false',
    'data-i18n-label': 'nav.menu',
    'data-i18n-title': 'nav.menu',
    onclick: event => {
      event.stopPropagation();
      if (open) close();
      else show();
    },
  }, element('span', { class: 'menu-glyph', 'aria-hidden': 'true' }, '☰'));

  const popover = element('div', { class: 'world-menu-popover', role: 'menu', hidden: true });
  const wrap = element('div', { class: 'menu-wrap' }, trigger, popover);

  function renderItems() {
    const items = getItems() || [];
    const nodes = [];
    for (const item of items) {
      if (!item) continue;
      if (item.divider) {
        if (nodes.length && !nodes.at(-1).classList?.contains('menu-divider')) {
          nodes.push(element('hr', { class: 'menu-divider' }));
        }
        continue;
      }
      if (item.href) {
        nodes.push(element('a', {
          class: 'menu-item',
          role: 'menuitem',
          href: item.href,
          'data-i18n': item.key,
          onclick: () => close(),
        }));
      } else {
        nodes.push(element('button', {
          class: 'menu-item',
          role: 'menuitem',
          type: 'button',
          'data-i18n': item.key,
          onclick: () => {
            close();
            item.onclick?.();
          },
        }));
      }
    }
    if (nodes.at(-1)?.classList?.contains('menu-divider')) nodes.pop();
    popover.replaceChildren(...nodes);
    localize(popover);
  }

  function show() {
    renderItems();
    open = true;
    popover.hidden = false;
    trigger.setAttribute('aria-expanded', 'true');
  }

  function close() {
    if (!open) return;
    open = false;
    popover.hidden = true;
    trigger.setAttribute('aria-expanded', 'false');
  }

  const onDocClick = event => {
    if (open && !wrap.contains(event.target)) close();
  };
  const onKeyDown = event => {
    if (open && event.key === 'Escape') {
      close();
      trigger.focus();
    }
  };
  document.addEventListener('click', onDocClick);
  window.addEventListener('keydown', onKeyDown);

  return {
    el: wrap,
    close,
    refresh() {
      if (open) renderItems();
    },
    destroy() {
      document.removeEventListener('click', onDocClick);
      window.removeEventListener('keydown', onKeyDown);
    },
  };
}
