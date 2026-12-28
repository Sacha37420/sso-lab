import { test, expect } from '@playwright/test';

test('arrive connecté, avec les groupes de l\'app', async ({ page }) => {
  await page.goto('./');
  await expect(page.locator('#qui')).toHaveText('dev-zzinfra : amis,developers');
});

test('le navigateur parle au storage de l\'essai', async ({ page }) => {
  await page.goto('./');
  await expect(page.locator('#storage')).toHaveText('storage https://essai.test/dev-zzinfra-storage-api 200');
});

test('un visiteur est renvoyé à la connexion', async ({ browser }) => {
  const context = await browser.newContext({ storageState: { cookies: [], origins: [] }, ignoreHTTPSErrors: true });
  const page = await context.newPage();
  await page.goto('/dev-zzinfra/');
  await expect(page.locator('#kc-login')).toBeVisible();
});
