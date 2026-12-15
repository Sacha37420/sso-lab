# Socle `django-angular@3` — conventions de l'API

Ce que le gabarit du lab fournit une fois pour toutes. Une route, une page, une tâche suivent ces
conventions **sans en écrire une variante** : un autre lot, le frontend et les outils du lab
lisent ces formes telles quelles. Les tests du socle (`backend/api/tests/test_socle.py`) les
tiennent ; ne les modifie pas pour faire passer ton code.

## Commande de test

Celle de la section « Commande de test » de `FEUILLE_DE_ROUTE.md`, **recopiée telle quelle** :
`python manage.py test`, dans `backend/`, sans option. Le lab la joue avant toute mise en service,
sans réseau sortant : tout appel HTTP d'un test est simulé.

## Erreurs (`backend/api/erreurs.py`)

Ne construis jamais un corps d'erreur à la main : **lève**, le gestionnaire rend la forme.

| Statut | Corps | Quand | Comment |
|---|---|---|---|
| 400 | `{"champ": ["message", …], "non_field_errors": ["…"]}` | saisie fausse | `serializers.ValidationError`, `django.core.exceptions.ValidationError` |
| 409 | `{"detail": "…", "code": "conflit", …}` | saisie juste, refus métier | `raise Conflit("…")` |
| 409 | `{"detail": "…", "code": "etat", …}` | l'état de l'objet interdit l'écriture (clos, payé, gelé…) | `raise Conflit("…", code="etat")` — **jamais un 400** |
| 409 | `{"detail": "…", "code": "deja_en_cours"}` | tâche `one_per` déjà en file | `TacheDejaEnCours` (levée par `lancer`) |
| 409 | `{"detail": "…", "code": "utilise"}` | suppression d'un objet référencé | `ProtectedError` / `RestrictedError` (automatique) |
| 409 | `{"detail": "…", "code": "doublon"}` | contrainte de base violée | `IntegrityError` (automatique, message fixe) |
| 401, 403, 404, 405, 406… | `{"detail": "…", "code": "<code DRF>"}` | | automatique |

- Un 400 est **toujours un objet** ; une erreur hors champ va sous `non_field_errors` (un JSON
  illisible aussi).
- Les codes 409 forment une liste fermée (`CODES_409`) : un autre code lève `ValueError`.
  `Conflit("…", code="etat", **details)` ajoute des détails au corps (`detail` et `code` réservés).
- Une erreur d'IA (`api.lab_ai.LabAIError`) est rendue `exc.as_dict()` avec son statut.
- Aucun texte d'exception n'est jamais rendu.

## Décimaux et montants (`backend/api/rendu.py`, `backend/api/reponses.py`)

- Un `Decimal` est **toujours rendu en chaîne**, au moins deux chiffres après la virgule :
  `Decimal("40")` → `"40.00"`, `Decimal("12.345")` → `"12.345"`. NaN et infini : refusés.
- Côté modèle : `DecimalField` avec `max_digits` et `decimal_places`.
- Une route qui rend autre chose qu'un sérialiseur passe par `donnees(objet, status=200)` de
  `api/reponses.py`. Jamais un `float` pour un montant.

## Listes (`backend/api/pagination.py`)

Toute liste est paginée : `{"count", "next", "previous", "results"}`, `?page=` (à partir de 1),
`?taille=` (200 au plus, 50 par défaut). Une page hors limite rend 404.

## Tâches de fond (`backend/api/taches/`)

File en base (modèle `TacheFond`), sans Celery ni Redis ; le worker (`python manage.py worker`)
tourne déjà dans le conteneur backend. Celery seulement avec une raison écrite dans la feuille de route.

```python
# backend/api/taches/definitions.py
from . import tache

@tache('recalculer', one_per='Facture')     # une seule en file par objet_id ; every=<s> : planifiée
def recalculer(t):                          # t : TacheFond (t.objet_id, t.owner_sub, t.parametres)
    ...

# dans une vue
from api import taches
taches.lancer('recalculer', objet_id=facture.pk, owner_sub=request.user.claims['sub'])  # 409 si occupé
```

- `owner_sub` est le `sub` Keycloak de l'utilisateur, **jamais son email ni son jeton** ;
  `parametres` ne contient ni jeton ni secret.
- Un échec prévu : `raise ErreurLisible("message fixe")` ; tout autre échec est enregistré avec un
  message fixe. `lancer_si_libre(...)` ne lève pas si la tâche attend déjà.
- Dans un test : pas de worker, appelle `taches.executer_en_attente()`.

## Frontend (`frontend/src/app/core/`)

- `types-api.ts` : `Decimal` (= `string`, jamais `number`), `Page<T>`, `Erreur400`, `Erreur409`.
- `erreurs.ts` : `messageErreur(err)` (texte à afficher), `champsEnErreur(err)`,
  `erreursParChamp(err)` (champ → message, pour un formulaire), `conflit(err)` (`Erreur409` ou
  `null`, pour réagir à un `code`). Jamais un message tiré à la main d'une `HttpErrorResponse`.
- Tests : `npx esbuild src/app/core/erreurs.spec.ts --bundle --platform=node --format=esm
  --outfile=/tmp/erreurs.spec.mjs && node --test /tmp/erreurs.spec.mjs`.
