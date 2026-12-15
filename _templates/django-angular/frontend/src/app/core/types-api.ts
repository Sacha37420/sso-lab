/**
 * Formes des réponses de l'API — convention `django-angular@3` (socle v3, contrat I2 et I5).
 * À garder telles quelles : les paquets d'App Builder et les pages des apps s'y réfèrent.
 */

/** Nombre décimal rendu par l'API : toujours une chaîne (`"40.00"`, `"12.345"`), jamais un `number`. */
export type Decimal = string;

/** Liste paginée (`?page=`, `?taille=`). */
export interface Page<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

/** Corps d'un 400 : champ → messages ; `non_field_errors` pour ce qui ne vise aucun champ ; imbrication DRF. */
export type Erreur400 = { [champ: string]: string[] | Erreur400 | Erreur400[] };

/** Corps d'un 409 : refus métier ou conflit d'état ; détails facultatifs selon le code. */
export interface Erreur409 {
  detail: string;
  code: 'conflit' | 'etat' | 'deja_en_cours' | 'utilise' | 'doublon';
  [cle: string]: unknown;
}
