import { expect, test } from '@playwright/test';
import { enterWorld } from './sign-in.js';

async function open(browser, locale, [x, y], zoom = 1) {
  const context = await browser.newContext({ locale });
  const page = await context.newPage();
  await enterWorld(page, `/w#x=${x}&y=${y}&z=${zoom}`);
  await expect(page.getByText(/^(Connected|На связи)$/)).toBeVisible();
  const canvas = page.locator('.world-canvas');
  const box = await canvas.boundingBox();
  const screen = (dx, dy) => [box.x + box.width / 2 + dx, box.y + box.height / 2 + dy];
  async function drag(from, to, shift = false) {
    await page.mouse.move(...screen(...from));
    if (shift) await page.keyboard.down('Shift');
    await page.mouse.down();
    await page.mouse.move(...screen(...to), { steps: 6 });
    await page.mouse.up();
    if (shift) await page.keyboard.up('Shift');
  }
  async function pixel(dx, dy) {
    return canvas.evaluate((el, [x, y]) => {
      const rect = el.getBoundingClientRect();
      const data = el.getContext('2d').getImageData(
        Math.round((x - rect.left) * el.width / rect.width),
        Math.round((y - rect.top) * el.height / rect.height), 1, 1,
      ).data;
      return [...data.slice(0, 3)];
    }, screen(dx, dy));
  }
  const button = name => page.getByRole('button', { name, exact: true });
  return { page, context, canvas, screen, drag, pixel, button };
}

test('line, square and circle outlines are visible in two languages across a chunk border', async ({ browser }, info) => {
  const place = [6144, 7680];
  const a = await open(browser, 'en-US', place), b = await open(browser, 'ru-RU', place);
  await expect(b.button('Овал')).toBeVisible();
  await a.button('Line').click();
  await a.drag([-105, -150], [105, -140], true);
  await a.button('Rectangle').click();
  await a.drag([-65, -90], [95, 25], true);
  await a.button('Ellipse').click();
  await a.drag([-60, 65], [100, 185], true);
  for (const c of [a, b]) {
    for (const point of [[30, -150], [0, -90], [50, -30], [-59, 125], [59, 125]]) {
      await expect.poll(() => c.pixel(...point)).toEqual([0, 0, 0]);
    }
    await expect.poll(() => c.pixel(0, -40)).toEqual([255, 255, 255]);
    await expect.poll(() => c.pixel(0, 125)).toEqual([255, 255, 255]);
    await c.page.screenshot({ path: info.outputPath(`shapes-${await c.page.locator('html').getAttribute('lang')}.png`) });
  }
  await a.context.close();
  await b.context.close();
});

test('the paint bucket stays inside the outline and line patterns retain their gaps after reload', async ({ browser }, info) => {
  const place = [11264, 8192];
  const a = await open(browser, 'en-US', place), b = await open(browser, 'ru-RU', place);
  await expect(b.button('Заливка')).toBeVisible();
  await a.button('Rectangle').click();
  await a.drag([-100, -100], [100, 65]);
  await a.button('Colour #E53935').click();
  await a.button('Paint bucket').click();
  await a.page.mouse.click(...a.screen(10, 0));
  await expect.poll(() => b.pixel(-80, 40)).toEqual([229, 57, 53]);
  await expect.poll(() => b.pixel(80, -40)).toEqual([229, 57, 53]);
  await expect.poll(() => b.pixel(0, 65)).toEqual([0, 0, 0]);
  await a.page.mouse.click(...a.screen(140, 90));
  await expect(a.page.getByText('Close the outline and make sure the whole area is visible.')).toBeVisible();
  await expect.poll(() => b.pixel(140, 90)).toEqual([255, 255, 255]);

  await a.button('Colour #000000').click();
  await a.page.getByLabel('Line pattern').selectOption('dot');
  await a.button('Line').click();
  await a.drag([-100, 135], [100, 135]);
  await expect.poll(() => b.pixel(-100, 135)).toEqual([0, 0, 0]);
  await expect.poll(() => b.pixel(-92, 135)).toEqual([255, 255, 255]);
  await expect.poll(() => b.pixel(-84, 135)).toEqual([0, 0, 0]);
  await b.page.reload();
  await expect(b.page.getByText('На связи')).toBeVisible();
  await expect.poll(() => b.pixel(80, -40)).toEqual([229, 57, 53]);
  await expect.poll(() => b.pixel(-84, 135)).toEqual([0, 0, 0]);
  await expect.poll(() => b.pixel(-92, 135)).toEqual([255, 255, 255]);
  await a.page.screenshot({ path: info.outputPath('fill-en.png') });
  await b.page.screenshot({ path: info.outputPath('fill-ru.png') });
  await a.context.close();
  await b.context.close();
});
