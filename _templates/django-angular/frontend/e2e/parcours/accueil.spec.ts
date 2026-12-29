/**
 * Parcours de l'essai : joués à la demande sur l'adresse d'essai (`lab-essai parcours`, ou l'outil MCP
 * `preview_e2e`), dans un navigateur isolé. À compléter à chaque écran livré : un fichier par sujet.
 *
 * Chaque test part CONNECTÉ, avec un compte jetable membre des groupes requis de l'app et sans aucune
 * donnée. `page.goto('./')` mène à l'essai. Pour un visiteur sans compte :
 *   test.use({ storageState: { cookies: [], origins: [] } });
 * Seule l'adresse du lab est joignable. Rien à voir avec ../cloisonnement.spec.ts, qui ne se modifie pas.
 */
import { test, expect } from '@playwright/test';

test("l'accueil s'affiche, connecté, sans erreur", async ({ page }) => {
  const problems: string[] = [];
  page.on('pageerror', (error) => problems.push(error.message));
  page.on('response', (response) => {
    const status = response.status();
    // Pas d'IA Modal dans un essai : l'app l'affiche, ce n'est pas une panne.
    if (response.url().endsWith('/api/ai-status/')) return;
    if (status === 401 || status === 403 || status >= 500) problems.push(`${status} ${response.url()}`);
  });
  await page.goto('./');
  await page.waitForLoadState('networkidle');
  await expect(page.locator('app-root')).not.toBeEmpty();
  await expect(page).not.toHaveURL(/\/auth\/realms\//);
  expect(problems).toEqual([]);
});
