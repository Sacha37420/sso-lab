import { defineConfig } from '@playwright/test';

// Parcours d'un ESSAI (scripts/app-preview-e2e.sh) — jamais utilisé par server.js : ici le code
// des scénarios vient du dépôt d'une app, d'où un conteneur jetable à lui seul (parcours.js).
const domain = process.env.ESSAI_DOMAINE ?? '';

export default defineConfig({
  testDir: '/tmp/parcours',
  testMatch: '*.spec.ts',
  globalSetup: '/app/parcours-connexion.ts',
  outputDir: '/tmp/test-results',
  reporter: [['json', { outputFile: '/tmp/rapport.json' }]],
  workers: 1,
  retries: 0,
  maxFailures: 10,
  timeout: 45_000,
  globalTimeout: 240_000,
  use: {
    baseURL: process.env.ESSAI_URL,
    // Chaque test part connecté. Pour un visiteur : test.use({ storageState: { cookies: [], origins: [] } })
    storageState: '/tmp/etat.json',
    headless: true,
    trace: 'off',
    ignoreHTTPSErrors: process.env.RUNNER_BANC === '1',
    launchOptions: {
      args: [`--host-resolver-rules=MAP ${domain}:443 relais:8443,MAP * ~NOTFOUND,EXCLUDE relais`],
      chromiumSandbox: true,
      env: { PATH: process.env.PATH ?? '', HOME: '/tmp' },
    },
  },
});
