import { chromium, type FullConfig } from '@playwright/test';

/**
 * Ouvre la session du compte jetable, une fois, avant les scénarios. Passe par la page de connexion
 * du client de l'essai et non par l'app : marche aussi pour une app à page publique, et ne dépend
 * d'aucun de ses écrans. L'app retrouve ensuite la session d'elle-même.
 */
export default async function connexion(config: FullConfig): Promise<void> {
  const use = config.projects[0].use;
  const base = process.env['ESSAI_URL'] ?? '';
  const realm = `${new URL(base).origin}/auth/realms/ssolab/`;
  const query = new URLSearchParams({
    client_id: process.env['ESSAI_CLIENT'] ?? '', redirect_uri: base, response_type: 'code', scope: 'openid',
    // PKCE est exigé du client. Le code rendu n'est jamais échangé : seule la session compte.
    code_challenge: 'E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM', code_challenge_method: 'S256',
  });
  const browser = await chromium.launch(use.launchOptions);
  try {
    const context = await browser.newContext({ ignoreHTTPSErrors: use.ignoreHTTPSErrors });
    const page = await context.newPage();
    page.setDefaultTimeout(30_000);
    await page.goto(`${realm}protocol/openid-connect/auth?${query}`);
    await page.locator('#username').fill(process.env['ESSAI_COMPTE'] ?? '');
    await page.locator('#password').fill(process.env['ESSAI_PASSWORD'] ?? '');
    // `commit` : l'arrivée à l'adresse de l'essai suffit, que la page marche ou non — c'est aux scénarios de le dire.
    const arrived = page.waitForURL((url) => url.href.startsWith(base), { waitUntil: 'commit' });
    await page.locator('#kc-login').click();
    await arrived;
    const { cookies } = await context.storageState();
    // Les seuls cookies de Keycloak : rien de ce que l'app a pu poser pendant la connexion.
    await context.clearCookies();
    await context.addCookies(cookies.filter((c) => c.path.startsWith('/auth') || c.path.startsWith('/realms')));
    const state = await context.storageState();
    if (!state.cookies.length) throw new Error('aucune session Keycloak après la connexion');
    const { writeFileSync } = await import('node:fs');
    writeFileSync('/tmp/etat.json', JSON.stringify({ cookies: state.cookies, origins: [] }), { mode: 0o600 });
  } finally {
    await browser.close();
  }
}
