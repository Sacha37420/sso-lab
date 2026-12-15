/**
 * Lecture des erreurs de l'API (`erreurs.ts`, contrat socle v3 I5), d'après les corps I1/I2.
 * Fichier sans service Angular, joué sous Node :
 *   npx esbuild src/app/core/erreurs.spec.ts --bundle --platform=node --format=esm \
 *     --outfile=/tmp/erreurs.spec.mjs && node --test /tmp/erreurs.spec.mjs
 * Ne dépend d'aucune route propre à l'app : à garder tel quel.
 */
// Hors d'Angular, `@angular/common/http` exige le compilateur JIT dès son chargement.
import '@angular/compiler';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { HttpErrorResponse } from '@angular/common/http';
import { champsEnErreur, conflit, erreursParChamp, messageErreur } from './erreurs';

const rep = (status: number, error: unknown) => new HttpErrorResponse({ status, error, url: '/mon-app-api/api/x/' });

const SAISIE = { quantite: ['Doit être positif.', 'Trop grand.'], non_field_errors: ['Période incohérente.'] };
const IMBRIQUE = {
  adresse: { ville: ['Champ requis.'] },
  lignes: [{}, { prix: ['Nombre invalide.'] }],
  nom: ['Trop long.'],
};

test("messageErreur : ce qui n'est pas une réponse HTTP", () => {
  for (const err of [new Error('boum'), 'texte', null, undefined, { status: 400, error: SAISIE }]) {
    assert.equal(messageErreur(err), 'Une erreur inattendue est survenue.');
  }
});

test('messageErreur : serveur injoignable (status 0)', () => {
  assert.equal(messageErreur(rep(0, null)), 'Le serveur ne répond pas. Vérifiez votre connexion puis réessayez.');
  assert.equal(messageErreur(rep(0, { detail: 'ignoré' })), 'Le serveur ne répond pas. Vérifiez votre connexion puis réessayez.');
});

test('messageErreur : detail chaîne, quel que soit le statut', () => {
  assert.equal(messageErreur(rep(409, { detail: 'Facture déjà payée.', code: 'etat' })), 'Facture déjà payée.');
  assert.equal(messageErreur(rep(403, { detail: 'Refusé ici.', code: 'permission_denied' })), 'Refusé ici.');
  assert.equal(messageErreur(rep(404, { detail: 'Page invalide.', code: 'not_found' })), 'Page invalide.');
  assert.equal(messageErreur(rep(500, { detail: 'Indisponible.' })), 'Indisponible.');
});

test('messageErreur : 400 — tous les champs, non_field_errors sans préfixe, joints par « — »', () => {
  assert.equal(
    messageErreur(rep(400, SAISIE)),
    'quantite : Doit être positif. Trop grand. — Période incohérente.',
  );
  assert.equal(messageErreur(rep(400, { non_field_errors: ['x'] })), 'x');
});

test('messageErreur : 400 au corps imbriqué', () => {
  assert.equal(messageErreur(rep(400, IMBRIQUE)), 'adresse : Champ requis. — lignes : Nombre invalide. — nom : Trop long.');
});

test('messageErreur : 400 dont le champ se nomme « detail » (liste, pas chaîne)', () => {
  assert.equal(messageErreur(rep(400, { detail: ['Trop court.'] })), 'detail : Trop court.');
});

test('messageErreur : repli par statut', () => {
  assert.equal(messageErreur(rep(403, null)), 'Action non autorisée.');
  assert.equal(messageErreur(rep(404, '<html>Not Found</html>')), 'Élément introuvable.');
  assert.equal(messageErreur(rep(502, '<html>Bad Gateway</html>')), 'Erreur 502.');
  assert.equal(messageErreur(rep(409, { code: 'etat' })), 'Erreur 409.');           // detail absent
  assert.equal(messageErreur(rep(409, { detail: 3, code: 'etat' })), 'Erreur 409.');  // detail non chaîne
  // 400 sans message exploitable : jamais une chaîne vide.
  assert.equal(messageErreur(rep(400, {})), 'Erreur 400.');
  assert.equal(messageErreur(rep(400, { champ: [] })), 'Erreur 400.');
  assert.equal(messageErreur(rep(400, ['liste nue'])), 'Erreur 400.');
  assert.equal(messageErreur(rep(400, null)), 'Erreur 400.');
  // Un corps de champs sur un autre statut n'est pas lu comme un 400.
  assert.equal(messageErreur(rep(422, SAISIE)), 'Erreur 422.');
  assert.equal(messageErreur(rep(403, SAISIE)), 'Action non autorisée.');
});

test('champsEnErreur : clés de premier niveau d\'un 400, sans non_field_errors', () => {
  assert.deepEqual(champsEnErreur(rep(400, SAISIE)), ['quantite']);
  assert.deepEqual(champsEnErreur(rep(400, IMBRIQUE)), ['adresse', 'lignes', 'nom']);
  assert.deepEqual(champsEnErreur(rep(400, { non_field_errors: ['x'] })), []);
});

test('champsEnErreur : rien hors d\'un 400 objet', () => {
  for (const err of [rep(409, { detail: 'x', code: 'etat' }), rep(403, SAISIE), rep(0, null), rep(400, ['x']),
    rep(400, null), rep(400, 'texte'), new Error('x'), null]) {
    assert.deepEqual(champsEnErreur(err), []);
  }
});

test('erreursParChamp : champ → messages joints par une espace', () => {
  assert.deepEqual(erreursParChamp(rep(400, SAISIE)), {
    quantite: 'Doit être positif. Trop grand.',
    non_field_errors: 'Période incohérente.',
  });
  assert.deepEqual(erreursParChamp(rep(400, IMBRIQUE)), {
    adresse: 'Champ requis.',
    lignes: 'Nombre invalide.',
    nom: 'Trop long.',
  });
  assert.deepEqual(erreursParChamp(rep(400, { vide: [], nom: ['x'] })), { nom: 'x' });
});

test('erreursParChamp : rien hors d\'un 400 objet', () => {
  for (const err of [rep(409, { detail: 'x', code: 'etat' }), rep(422, SAISIE), rep(400, ['x']), rep(400, null),
    rep(0, null), new Error('x'), undefined]) {
    assert.deepEqual(erreursParChamp(err), {});
  }
});

test('conflit : 409 conforme ⇒ le corps, détails compris', () => {
  for (const code of ['conflit', 'etat', 'deja_en_cours', 'utilise', 'doublon'] as const) {
    const corps = { detail: 'Refusé.', code };
    assert.deepEqual(conflit(rep(409, corps)), corps, code);
  }
  const avecDetails = { detail: 'Tâche déjà en file.', code: 'deja_en_cours', tache: 12 };
  const lu = conflit(rep(409, avecDetails));
  assert.deepEqual(lu, avecDetails);
  assert.equal(lu?.['tache'], 12);
});

test('conflit : 409 sans code, code hors table, detail absent ⇒ null', () => {
  for (const corps of [
    { detail: 'Refusé.' },
    { detail: 'Refusé.', code: 'inconnu' },
    { detail: 'Refusé.', code: 'CONFLIT' },
    { detail: 'Refusé.', code: 3 },
    { code: 'etat' },
    { detail: ['Refusé.'], code: 'etat' },
    ['Refusé.'],
    'Refusé.',
    null,
  ]) assert.equal(conflit(rep(409, corps)), null, JSON.stringify(corps));
});

test('conflit : autre statut ⇒ null, même avec un corps de forme 409', () => {
  const corps = { detail: 'Refusé.', code: 'etat' };
  for (const status of [0, 400, 403, 404, 422, 500]) assert.equal(conflit(rep(status, corps)), null, String(status));
  assert.equal(conflit(new Error('x')), null);
  assert.equal(conflit({ status: 409, error: corps }), null);
});
