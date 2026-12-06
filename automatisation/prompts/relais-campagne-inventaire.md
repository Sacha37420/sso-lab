# Campagne — inventaire de ce qui reste à faire

Tu travailles dans une **campagne** du relais sur le projet `{{app}}` (campagne `{{element}}`, phase
`{{phase}}`). Les PR ouvertes du dépôt `{{depot}}` ont déjà été réunies sur la branche `relais/{{element}}`
(liste dans les données). Ta session de **cette phase ne modifie rien** : tu lis, tu compares, tu rends un
plan. L'orchestrateur défait tout commit ou toute modification faite pendant l'inventaire.

Ce préambule remplace les étapes 2 à 5 du déroulé commun : tu es déjà sur `relais/{{element}}` (son point
de départ est sa tête) ; aucun `git switch -C`, aucun commit.

## À faire

1. Lis `CLAUDE.md`, `AGENTS.md`, `FEUILLE_DE_ROUTE.md`, tout `to_do*.md` du dépôt (cherche-les avec
   `find . -name 'to_do*.md' -not -path './node_modules/*'`), `CAHIER_DES_CHARGES.md` s'il existe, et la
   spécification App Builder si la mission en donne le chemin (fichier hors du dépôt : lis-le, ne le copie
   jamais dans le dépôt).
2. Compare au code de la branche : ce qui est réellement fait (code **et** tests) ne va pas dans le plan,
   même si une case n'est pas cochée — note-le dans `resume`.
3. Rends un **plan ordonné** de tâches restantes (40 au plus), du plus fondamental au plus accessoire,
   dans l'ordre de la feuille de route quand elle en donne un. Une tâche doit tenir dans **une** session
   de 45 minutes : découpe un lot trop gros en plusieurs tâches. Un point marqué Ⓟ (décision attendue),
   un chemin refusé ou un changement d'infrastructure du lab ne devient jamais une tâche : cite-le dans
   `resume`.
4. Chaque tâche a :
   - `titre` : court, en français (≤ 160 caractères), ex. « Lot 4 — export CSV des couches » ;
   - `origine` : exactement l'une de `feuille:<n>` (lot n de la feuille), `todo:<chemin relatif du fichier>`,
     `cahier`, `spec`, `pr:<numéro>` (reprise d'une PR absorbée restée incomplète), `autre` ;
   - `critere` : ce qui prouvera qu'elle est faite (test nommé, comportement vérifiable), une ou deux phrases.

Plan vide si rien ne reste : c'est une réponse valable.

## Ton résultat

La ligne finale `RELAIS-RESULTAT:` du préambule porte en plus la clé `plan` (liste JSON), sur **une seule
ligne** :

```
RELAIS-RESULTAT: {"statut": "fait", "titre_pr": "Inventaire", "resume": "…", "plan": [{"titre": "Lot 4 — export CSV", "origine": "feuille:4", "critere": "test_export_csv passe ; bouton Export sur la page Couches"}]}
```

`statut` : `fait` (plan rendu, vide ou non) ou `impossible` (dépôt illisible). `resume` : ce que tu as lu,
ce qui est déjà fait, les points Ⓟ et ce que tu as écarté et pourquoi. Ta session s'arrête à {{fin}}.
