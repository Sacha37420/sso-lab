import { HttpErrorResponse } from '@angular/common/http';

import { Erreur409 } from './types-api';

/**
 * Lecture des erreurs de l'API — convention `django-angular@3` (socle v3, contrat I1 et I5).
 * Fonctions pures, sans service Angular : testées sous Node (`erreurs.spec.ts`).
 * Ne jamais afficher l'exception brute : toujours passer par ces fonctions.
 */

const CODES_409: readonly Erreur409['code'][] = ['conflit', 'etat', 'deja_en_cours', 'utilise', 'doublon'];

/** Message lisible tiré d'une erreur (règles dans l'ordre du contrat I5). */
export function messageErreur(err: unknown): string {
  if (!(err instanceof HttpErrorResponse)) return 'Une erreur inattendue est survenue.';
  if (err.status === 0) return 'Le serveur ne répond pas. Vérifiez votre connexion puis réessayez.';
  const corps = objet(err.error);
  if (corps && typeof corps['detail'] === 'string') return corps['detail'];
  if (err.status === 400 && corps) {
    const morceaux: string[] = [];
    for (const [champ, valeur] of Object.entries(corps)) {
      const texte = aplatir(valeur);
      if (texte) morceaux.push(champ === 'non_field_errors' ? texte : `${champ} : ${texte}`);
    }
    if (morceaux.length) return morceaux.join(' — ');
  }
  if (err.status === 403) return 'Action non autorisée.';
  if (err.status === 404) return 'Élément introuvable.';
  return `Erreur ${err.status}.`;
}

/** Champs en erreur d'un 400 (clés de premier niveau, sans `non_field_errors`). */
export function champsEnErreur(err: unknown): string[] {
  const corps = corps400(err);
  return corps ? Object.keys(corps).filter((champ) => champ !== 'non_field_errors') : [];
}

/** Messages d'un 400, par champ de premier niveau (messages joints par une espace). */
export function erreursParChamp(err: unknown): Record<string, string> {
  const corps = corps400(err);
  const resultat: Record<string, string> = {};
  if (!corps) return resultat;
  for (const [champ, valeur] of Object.entries(corps)) {
    const texte = aplatir(valeur);
    if (texte) resultat[champ] = texte;
  }
  return resultat;
}

/** Corps d'un 409 de forme I1 (`detail` chaîne, `code` de la table), sinon `null`. */
export function conflit(err: unknown): Erreur409 | null {
  if (!(err instanceof HttpErrorResponse) || err.status !== 409) return null;
  const corps = objet(err.error);
  if (!corps || typeof corps['detail'] !== 'string') return null;
  const code = corps['code'];
  if (typeof code !== 'string' || !(CODES_409 as readonly string[]).includes(code)) return null;
  return corps as Erreur409;
}

function corps400(err: unknown): Record<string, unknown> | null {
  return err instanceof HttpErrorResponse && err.status === 400 ? objet(err.error) : null;
}

function objet(v: unknown): Record<string, unknown> | null {
  return v !== null && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
}

/** Messages d'une valeur d'erreur, imbrications comprises, joints par une espace. */
function aplatir(v: unknown): string {
  if (typeof v === 'string') return v;
  if (Array.isArray(v)) return v.map(aplatir).filter(Boolean).join(' ');
  if (v !== null && typeof v === 'object') return Object.values(v).map(aplatir).filter(Boolean).join(' ');
  return '';
}
