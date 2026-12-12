/**
 * À quelles adresses le jeton de l'utilisateur est-il joint ? (`carriesToken`)
 * Fichier sans Angular, joué sous Node :
 *   npx esbuild src/app/core/token-scope.spec.ts --bundle --platform=node --format=esm \
 *     --outfile=/tmp/token-scope.spec.mjs && node --test /tmp/token-scope.spec.mjs
 * Ne dépend d'aucune adresse propre à l'app : à garder tel quel.
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { carriesToken } from './token-scope';

const ORIGIN = 'https://lab.example.org';
const BASES = ['https://lab.example.org/mon-app-api'];
const ok = (url: string, bases: readonly string[] = BASES, origin = ORIGIN) => carriesToken(url, bases, origin);

test("le jeton part vers l'API de l'app", () => {
  for (const url of [
    'https://lab.example.org/mon-app-api/api/me/',
    'https://lab.example.org/mon-app-api',
    '/mon-app-api/api/me/',                 // relative : résolue sur l'origine de la page
  ]) assert.equal(ok(url), true, url);
});

test('et nulle part ailleurs', () => {
  for (const url of [
    'https://evil.example/mon-app-api/api/me/',                         // autre origine
    'https://lab.example.org.evil.example/mon-app-api/api/me/',
    'https://lab.example.org@evil.example/mon-app-api/api/me/',
    'https://user:pass@lab.example.org/mon-app-api/api/me/',
    'http://lab.example.org/mon-app-api/api/me/',                       // autre protocole
    'https://lab.example.org:8443/mon-app-api/api/me/',
    '//evil.example/mon-app-api/api/me/',
    'https://lab.example.org/mon-app-api-autre/x',                      // chemin voisin
    'https://lab.example.org/mon-app-apix',
    'https://lab.example.org/mon-app-api/../storage-api/api/files/',    // remontée
    'https://lab.example.org/storage-api/api/files/',                   // une autre app du lab
    'https://lab.example.org/oauth-hub-api/api/providers/github/token/',
    'https://lab.example.org/ws/uid/_chat/',
    'https://lab.example.org/',
    'javascript:alert(1)', 'data:text/plain,x', 'pas une url', '',
  ]) assert.equal(ok(url), false, url);
});

test('sans base configurée, le jeton ne part nulle part', () => {
  assert.equal(ok('https://lab.example.org/mon-app-api/api/me/', []), false);
  assert.equal(ok('https://lab.example.org/mon-app-api/api/me/', ['', 'pas une url', 'javascript:x']), false);
});

test('ports locaux (sans domaine) : une base sans chemin couvre son origine, pas les autres ports', () => {
  const origin = 'http://192.168.1.10:4200';
  const bases = ['http://192.168.1.10:8000'];
  assert.equal(ok('http://192.168.1.10:8000/api/me/', bases, origin), true);
  assert.equal(ok('http://192.168.1.10:8093/api/files/', bases, origin), false);
  assert.equal(ok('http://192.168.1.10:4200/assets/env.js', bases, origin), false);
});
