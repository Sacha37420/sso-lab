import { defineConfig } from '@playwright/test';

// testDir piloté par E2E_TEST_DIR (posé par server.js avant chaque appel) :
// c'est le dossier temporaire où server.js a copié le spec du GABARIT
// (jamais le dossier e2e/ d'une app — contrat « urgences » v1, I2). Il est hors
// de l'arborescence de ce fichier de config, et Playwright résout ses
// arguments positionnels comme des FILTRES à l'intérieur de testDir, pas
// comme des chemins arbitraires — passer le dossier en argument CLI donne
// silencieusement "No tests found" (vérifié). D'où testDir dynamique.
const testDir = process.env.E2E_TEST_DIR ?? process.cwd();

// Seul fichier que le runner joue : cloisonnement.spec.ts. Second rempart
// derrière le dossier temporaire (qui ne contient que lui).
// Exception : storage/frontend/e2e/jouer-gestes.sh réutilise cette config par
// `docker exec` (geste humain, pas une route du runner) pour gestes.spec.ts,
// en posant E2E_GESTES=1 ; server.js ne pose jamais cette variable.
const testMatch = ['cloisonnement.spec.ts', ...(process.env.E2E_GESTES ? ['gestes.spec.ts'] : [])];
//
// E2E_DOMAIN (posé par server.js avant de lancer Playwright) : remappe la
// résolution DNS du domaine public vers le relais du runner, qui mène à `caddy`
// et à rien d'autre (relay.js). Tout autre nom échoue tout de suite : une page
// qui appelle Internet ne fait pas attendre le test, et le réseau du conteneur
// est fermé de toute façon. SNI/Host restent le vrai domaine : le certificat Caddy
// valide normalement, et l'URI de retour est celle du domaine public, que le
// client Keycloak déclare déjà (plus de joker `*` depuis le 2026-11-01 :
// create-app-client.sh --prune-uris), donc rien à adapter côté redirection OAuth.
const domain = process.env.E2E_DOMAIN;
const resolverArgs = domain
  ? [`--host-resolver-rules=MAP ${domain}:443 relais:8443,MAP * ~NOTFOUND,EXCLUDE relais`]
  : [];

export default defineConfig({
  testDir,
  testMatch,
  timeout: 30_000,
  // Le conteneur est en lecture seule, sauf /tmp.
  outputDir: '/tmp/test-results',
  use: {
    headless: true,
    // Une trace garderait les valeurs saisies, mots de passe compris.
    trace: 'off',
    // Banc d'essai seulement (tests/run.sh) : faux site au certificat auto-signé.
    ignoreHTTPSErrors: process.env.RUNNER_BANC === '1',
    launchOptions: {
      args: resolverArgs,
      // Bac à sable de Chromium : le processus qui exécute la page d'une app ne
      // voit ni les fichiers ni les processus du conteneur (seccomp.json).
      chromiumSandbox: true,
      // Sans quoi Chromium hérite de l'environnement du test, mots de passe compris.
      env: { PATH: process.env.PATH ?? '', HOME: '/tmp' },
    },
  },
});
