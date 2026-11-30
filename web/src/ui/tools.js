// The floating toolbar: tool choice, palette, brush width, zoom.
import { t } from '../i18n/i18n.js';
import { element } from './dom.js';

const TOOLS = [
  ['draw', '✎', 'tool.draw'], ['line', '╱', 'tool.line'], ['rectangle', '□', 'tool.rectangle'], ['ellipse', '○', 'tool.ellipse'],
  ['fill', '◩', 'tool.fill'], ['erase', '▱', 'tool.erase'], ['hand', '✋', 'tool.hand'], ['alive', '✨', 'tool.alive'],
];

export function createTools({ palette, limits, canEdit, onTool, onZoom, history, onHistory }) {
  const state = {
    tool: canEdit ? 'draw' : 'hand',
    color: palette[0],
    pattern: 'solid',
    width: Math.max(limits.brushWidthMin, Math.min(6, limits.brushWidthMax)),
  };
  const toolButtons = TOOLS.filter(([name]) => canEdit || name === 'hand').map(([name, icon, key]) => element('button', {
    class: 'tool-button', type: 'button', 'data-tool': name, 'data-i18n-label': key, 'data-i18n-title': key,
    onclick: () => { state.tool = name; refresh(); onTool(name); },
  }, icon));
  const colors = element('div', { class: 'palette', role: 'group', 'data-i18n-label': 'tool.colors' });
  for (const value of palette) {
    const button = element('button', {
      class: 'color-button', type: 'button', 'data-color': value,
      onclick: () => { state.color = value; refresh(); },
    });
    button.style.setProperty('--color', value);
    colors.append(button);
  }
  const slider = element('input', {
    type: 'range', class: 'width-slider', step: '1', min: limits.brushWidthMin, max: limits.brushWidthMax,
    'data-i18n-label': 'tool.width',
    oninput: () => { state.width = Number(slider.value); refresh(); },
  });
  slider.value = state.width;
  const patternIcon = element('span', { 'aria-hidden': 'true' }, '━');
  const pattern = element('select', { 'data-i18n-label': 'tool.pattern',
    'data-i18n-title': 'tool.pattern', onchange: () => {
      state.pattern = pattern.value;
      patternIcon.textContent = { solid: '━', dash: '╍', dot: '┈' }[state.pattern];
    } },
  ...['solid', 'dash', 'dot'].map(value => element('option', { value, 'data-i18n': `tool.pattern.${value}` })));
  const brush = canEdit ? [element('span', { class: 'tool-divider' }), colors, slider,
    element('label', { class: 'tool-pattern' }, patternIcon, pattern)] : [];
  const undo = element('button', { class: 'tool-button', type: 'button', 'data-i18n-label': 'tool.undo', 'data-i18n-title': 'tool.undoHint',
    'aria-keyshortcuts': 'Control+Z Meta+Z', onclick: () => onHistory('undo') }, '↶');
  const redo = element('button', { class: 'tool-button', type: 'button', 'data-i18n-label': 'tool.redo', 'data-i18n-title': 'tool.redoHint',
    'aria-keyshortcuts': 'Control+Y Control+Shift+Z Meta+Shift+Z', onclick: () => onHistory('redo') }, '↷');
  const el = element('aside', { class: 'tools', 'data-i18n-label': 'tool.group' },
    ...toolButtons, ...brush, ...(canEdit ? [element('div', { class: 'tool-history' }, undo, redo)] : []),
    element('span', { class: 'tool-divider' }),
    element('button', { class: 'tool-button', type: 'button', 'data-i18n-label': 'tool.zoomIn', 'data-i18n-title': 'tool.zoomIn', onclick: () => onZoom(1.4) }, '+'),
    element('button', { class: 'tool-button', type: 'button', 'data-i18n-label': 'tool.zoomOut', 'data-i18n-title': 'tool.zoomOut', onclick: () => onZoom(1 / 1.4) }, '−'));

  function refresh() {
    for (const button of toolButtons) button.setAttribute('aria-pressed', String(button.dataset.tool === state.tool));
    for (const button of colors.children) {
      button.setAttribute('aria-pressed', String(button.dataset.color === state.color));
      button.setAttribute('aria-label', t('tool.color', { color: button.dataset.color }));
    }
    undo.disabled = !history.canUndo;
    redo.disabled = !history.canRedo;
  }
  refresh();
  return { el, state, refresh };
}
