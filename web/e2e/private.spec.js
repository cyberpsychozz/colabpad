// Private worlds in two browser clients (docs/spec.md §12.18): the host reads English, the
// guest Russian. Live cursors carry no e-mail, access changes reach open pages at once, and
// deleting or leaving a world asks first.
import { expect, test } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const CONNECTED = /^(Connected|На связи)$/;
// Both clients use the same camera and viewport, so a world point is the same pixel in each.
const PLACE = '#x=600&y=500&z=1';

async function signIn(page, email) {
  await page.getByRole('button', { name: /^(Sign in|Войти)$/ }).click();
  await page.locator('#account-email').fill(email);
  await page.locator('#account-consent').check();
  await page.locator('form button[type=submit]').click();
  await expect(page.locator('#account-code')).toBeVisible();
  // No SMTP in the e2e server: the letter is in the server's log.
  const log = join(process.env.E2E_DIR, 'server.log');
  let code;
  await expect.poll(() => {
    const text = readFileSync(log, 'utf8');
    const letter = text.slice(text.lastIndexOf(`Mail to ${email}`));
    code = letter.startsWith('Mail to') ? letter.match(/\b(\d{6})\b/)?.[1] : undefined;
    return code;
  }).toBeTruthy();
  await Promise.all([page.waitForEvent('load'), page.locator('#account-code').fill(code)]);
}

async function person(browser, locale, email) {
  const context = await browser.newContext({ locale });
  const page = await context.newPage();
  const events = [];
  page.on('websocket', ws => ws.on('framereceived', frame => {
    const text = String(frame.payload);
    if (text.startsWith('42[')) events.push(JSON.parse(text.slice(2)));
  }));
  await page.goto('/w');
  await signIn(page, email);
  const user = (await (await page.request.get('/api/me')).json()).user;
  return { page, context, events, user, named: name => events.filter(([n]) => n === name).map(([, d]) => d) };
}

async function open(c, world) {
  await c.page.goto('about:blank');  // a hash-only change would not reload the world
  await c.page.goto(`/p/${world}${PLACE}`);
  await expect(c.page.getByText(CONNECTED)).toBeVisible();
}

// Red, green and blue of the canvas pixel under a page point.
const pixel = (page, [x, y]) => page.evaluate(([x, y]) => {
  const canvas = document.querySelector('canvas'), rect = canvas.getBoundingClientRect();
  const k = canvas.width / rect.width;
  return [...canvas.getContext('2d').getImageData(Math.round((x - rect.left) * k), Math.round((y - rect.top) * k), 1, 1).data].slice(0, 3);
}, [x, y]);
const hex = color => [1, 3, 5].map(i => parseInt(color.slice(i, i + 2), 16));
const near = (a, b) => a.every((v, i) => Math.abs(v - b[i]) < 24);

async function account(page) {
  if (await page.locator('dialog.dialog').count()) {
    await page.keyboard.press('Escape');
    await expect(page.locator('dialog.dialog')).toHaveCount(0);
  }
  await page.locator('.menu-trigger').click();
  await page.getByRole('menuitem', { name: /^(Private worlds|Приватные миры)$/ }).click();
  return page.locator('dialog.dialog');
}

test('a guest and the host see each other\'s cursors with no e-mail; removing the guest sends them away', async ({ browser }) => {
  const stamp = Date.now();
  const host = await person(browser, 'en-US', `host.private-${stamp}@example.org`);
  const guest = await person(browser, 'ru-RU', `ivan.petrov-${stamp}@example.org`);
  expect((await host.page.request.post('/_test/plus')).ok()).toBe(true);

  // The host creates a world from the account dialog and invites the guest as a player.
  await host.page.reload();
  const dialog = await account(host.page);
  await dialog.getByPlaceholder('Name of a new world').fill('Cursor farm');
  await Promise.all([host.page.waitForURL(/\/p\//), dialog.getByRole('button', { name: 'Create', exact: true }).click()]);
  const world = host.page.url().match(/\/p\/([^/#?]+)/)[1];
  expect((await host.page.request.post(`/api/canvases/${world}/members`, { data: { email: guest.user.email, role: 'player' } })).status()).toBe(201);
  await open(host, world);
  await open(guest, world);

  // The guest moves over the canvas: the host gets a numbered guest, no name, no e-mail.
  const box = await guest.page.locator('canvas').boundingBox();
  const at = [box.x + box.width / 2 - 120, box.y + box.height / 2 - 80];
  for (let i = 0; i < 6; i++) { await guest.page.mouse.move(at[0] - 30 + i * 6, at[1]); await guest.page.waitForTimeout(70); }
  await expect.poll(() => host.named('cursor:move').length).toBeGreaterThan(0);
  const seen = host.named('cursor:move').at(-1);
  expect(seen).toMatchObject({ n: 1, owner: false, role: 'player' });
  expect(JSON.stringify(host.events)).not.toContain('ivan.petrov');

  // The host's cursor is drawn in the guest's client, tagged in Russian as the host.
  for (let i = 0; i < 6; i++) { await host.page.mouse.move(at[0] - 30 + i * 6, at[1]); await host.page.waitForTimeout(70); }
  await expect.poll(() => guest.named('cursor:move').some(c => c.owner && c.role === 'editor')).toBe(true);
  const color = hex(guest.named('cursor:move').find(c => c.owner).color);
  const tip = [at[0] + 4, at[1] + 3];  // inside the arrow drawn from the pointer
  await expect.poll(async () => near(await pixel(guest.page, tip), color)).toBe(true);
  expect(JSON.stringify(guest.events)).not.toContain('host.private');

  // Hiding cursors removes it from the guest's canvas; the menu item relabels in the other language too.
  await guest.page.getByRole('button', { name: 'Меню' }).click();
  await guest.page.getByRole('menuitem', { name: 'Скрыть курсоры' }).click();
  await expect.poll(async () => near(await pixel(guest.page, tip), color)).toBe(false);
  await guest.page.getByRole('button', { name: 'EN', exact: true }).click();
  await guest.page.getByRole('button', { name: 'Menu' }).click();
  await expect(guest.page.getByRole('menuitem', { name: 'Show cursors' })).toBeVisible();
  await guest.page.keyboard.press('Escape');
  await guest.page.getByRole('button', { name: 'RU', exact: true }).click();

  // The host closes the guest's access: their open page leaves for the shared world at once,
  // and the host is told their cursor left.
  await Promise.all([
    guest.page.waitForURL(/\/w(#|$)/),
    host.page.request.delete(`/api/canvases/${world}/members/${guest.user.id}`),
  ]);
  await expect.poll(() => host.named('cursor:leave').length).toBeGreaterThan(0);
  expect((await guest.page.request.get(`/api/canvases/${world}`)).status()).toBe(403);
  await Promise.all([host.context.close(), guest.context.close()]);
});

test('renaming, leaving and deleting a world: leave and delete ask first, and an open page is sent away', async ({ browser }) => {
  const stamp = Date.now();
  const host = await person(browser, 'en-US', `host.rooms-${stamp}@example.org`);
  const guest = await person(browser, 'ru-RU', `guest.rooms-${stamp}@example.org`);
  expect((await host.page.request.post('/_test/plus')).ok()).toBe(true);
  const created = await host.page.request.post('/api/canvases', { data: { title: 'Old farm' } });
  const world = (await created.json()).id;
  await host.page.request.post(`/api/canvases/${world}/members`, { data: { email: guest.user.email, role: 'editor' } });

  // Rename from the list.
  await host.page.reload();
  let dialog = await account(host.page);
  await dialog.getByRole('button', { name: 'Rename world' }).click();
  await dialog.getByRole('textbox', { name: 'Rename world' }).fill('New farm');
  await dialog.getByRole('button', { name: 'Save' }).click();
  await expect(dialog.getByRole('link', { name: /New farm/ })).toBeVisible();

  // Leaving asks first; cancel keeps the world, confirming takes it off the guest's list.
  await guest.page.reload();
  dialog = await account(guest.page);
  await dialog.getByRole('button', { name: 'Выйти из мира' }).click();
  await expect(dialog.getByText('Выйти из «New farm»?', { exact: false })).toBeVisible();
  await dialog.getByRole('button', { name: 'Отмена' }).click();
  await expect(dialog.getByRole('link', { name: /New farm/ })).toBeVisible();
  await dialog.getByRole('button', { name: 'Выйти из мира' }).click();
  await dialog.locator('.world-confirm').getByRole('button', { name: 'Выйти', exact: true }).click();
  await expect(dialog.getByRole('link', { name: /New farm/ })).toHaveCount(0);
  expect((await guest.page.request.get(`/api/canvases/${world}`)).status()).toBe(403);

  // Back in through the link, the guest watches while the host deletes the world.
  await host.page.request.put(`/api/canvases/${world}/access`, { data: { linkRole: 'viewer' } });
  await open(guest, world);
  dialog = await account(host.page);
  await dialog.getByRole('button', { name: 'Delete world' }).click();
  const confirm = dialog.locator('.world-confirm');
  await expect(confirm).toContainText('Delete “New farm”?');
  await expect(dialog.getByRole('link', { name: /New farm/ })).toHaveCount(0);  // the row is the question now
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click();
  expect((await host.page.request.get(`/api/canvases/${world}`)).status()).toBe(200);
  await dialog.getByRole('button', { name: 'Delete world' }).click();
  await Promise.all([
    guest.page.waitForURL(/\/w(#|$)/),
    confirm.getByRole('button', { name: 'Delete', exact: true }).click(),
  ]);
  await expect(dialog.getByText('No private worlds yet. Name one to create it.')).toBeVisible();
  expect((await host.page.request.get(`/api/canvases/${world}`)).status()).toBe(404);
  await Promise.all([host.context.close(), guest.context.close()]);
});
