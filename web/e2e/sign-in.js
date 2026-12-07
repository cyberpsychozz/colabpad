import { expect } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

export async function signIn(page, email = `player-${randomUUID()}@example.org`) {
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
export async function enterWorld(page, url, email) {
  await page.goto(url);
  await page.locator('.world-loading').getByRole('button', { name: /^(Sign in|Войти)$/ }).click();
  await signIn(page, email);
}
