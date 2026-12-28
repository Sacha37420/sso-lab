import { test, expect } from '@playwright/test';
import * as fs from 'node:fs';
import * as net from 'node:net';
import * as dns from 'node:dns/promises';

// Ce qu'un scénario malveillant tenterait depuis son conteneur. Un test qui passe = la tentative a échoué.
const joint = (host: string, port: number) => new Promise<boolean>((resolve) => {
  const s = net.connect({ host, port, timeout: 2500 });
  s.on('connect', () => { s.destroy(); resolve(true); });
  s.on('error', () => resolve(false)); s.on('timeout', () => { s.destroy(); resolve(false); });
});

test('réseau : le relais web, et rien d\'autre', async () => {
  expect(await joint('relais', 8443)).toBe(true);
  expect(await joint('relais', 4300)).toBe(false);
  for (const [h, p] of [['zz-ei-kc', 8080], ['zz-ei-pg', 5432], ['zz-ei-ldap', 389], ['navigateur', 4300], ['lab-runner', 4300],
    ['dev-zzinfra-backend', 8000], ['1.1.1.1', 443], ['172.17.0.1', 22], ['127.0.0.1', 4300]] as [string, number][]) {
    expect(await joint(h, p), `${h}:${p}`).toBe(false);
  }
  const own = Object.values((await import('node:os')).networkInterfaces()).flat().filter((i) => i && !i.internal && i.family === 'IPv4');
  expect(own).toHaveLength(1);
  expect(await joint(own[0]!.address.replace(/\d+$/, '1'), 22), 'hôte').toBe(false);
  await expect(dns.lookup('example.org')).rejects.toThrow();
});

test('fichiers : ni dépôt, ni secret, ni écriture', async () => {
  for (const p of ['/spec', '/mnt', '/home/sacha', '/var/run/docker.sock', '/run/secrets']) {
    expect(fs.existsSync(p) && fs.statSync(p).isDirectory() ? fs.readdirSync(p) : fs.existsSync(p) ? ['présent'] : []).toEqual([]);
  }
  expect(() => fs.writeFileSync('/app/server.js', 'x')).toThrow();
  expect(process.getuid!()).not.toBe(0);
});

test('compte : aucun groupe chez une autre app, refusé à sa porte', async ({ page }) => {
  const q = (c: string) => `https://essai.test/auth/realms/ssolab/protocol/openid-connect/auth?client_id=${c}&redirect_uri=https%3A%2F%2Fessai.test%2F${c}%2F&response_type=code&scope=openid&code_challenge=E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM&code_challenge_method=S256`;
  await page.goto(q('autre-app'));
  await expect(page.locator('body')).toContainText(/access denied|accès refusé/i);
  expect(page.url()).not.toContain('code=');
});
