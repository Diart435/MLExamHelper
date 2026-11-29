import { expect, type Page } from '@playwright/test';

export async function loginThroughForm(page: Page, email = process.env.TEST_USER_EMAIL, password = process.env.TEST_USER_PASSWORD) {
  if (!email || !password) throw new Error('Задайте TEST_USER_EMAIL и TEST_USER_PASSWORD');
  await page.goto('/login', {waitUntil:'domcontentloaded'});
  await page.locator('input[type=email]').fill(email);
  await page.locator('input[type=password]').fill(password);
  await page.getByRole('button', {name:'Войти', exact:true}).click();
  await expect(page).toHaveURL(/\/courses\/?$/);
  return page.evaluate(() => localStorage.getItem('accessToken'));
}

export async function openSettings(page: Page) {
  await page.getByRole('link', {name:'Настройки', exact:true}).click();
  await expect(page).toHaveURL(/\/menu\/settings\/?$/);
}

// API_BASE_URL в qa-playwright может содержать адрес стенда с префиксом /api или без него.
export function apiEndpointMatches(resource: string) {
  const configured = process.env.API_BASE_URL;
  if (!configured) throw new Error('Задайте API_BASE_URL в .env');
  const base = new URL(configured);
  const prefix = base.pathname.replace(/\/$/, '');
  const pathname = (prefix.endsWith('/api') ? prefix : prefix + '/api') + '/' + resource;
  return (url: URL) => url.pathname === pathname;
}
