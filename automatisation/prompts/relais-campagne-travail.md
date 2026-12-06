# Campagne — une tâche du plan

Tu travailles dans une **campagne** du relais sur le projet `{{app}}` (campagne `{{element}}`, phase
`{{phase}}`). Une session précédente a dressé le plan de ce qui reste à faire (dans les données, avec
l'état de chaque tâche) ; tu réalises **une seule tâche**, celle que nomme la ligne « tâche » de la
mission. Les autres tâches auront leur propre session.

Ce préambule précise l'étape 2 du déroulé commun : la branche `relais/{{element}}` **existe déjà** et porte
le travail des tâches précédentes ; son point de départ est sa tête. `git switch relais/{{element}}` suffit
(et `git switch -C relais/{{element}} <point de départ>` ne la change pas). Ne repars jamais de la branche
par défaut.

## À faire

1. Vérifie que la tâche est **encore à faire** sur la branche. Déjà faite (code et tests présents) : aucun
   commit, statut `rien_a_faire`, et dis ce que tu as constaté.
2. Réalise **cette tâche seulement**, jusqu'à son critère. Rien d'une autre tâche, rien hors de son objet.
   Un point Ⓟ n'est pas tranché par toi.
3. Écris ou adapte les tests qui prouvent le critère ; joue ce que ton espace permet (préambule § 1).
   Les tests backend complets sont relancés par l'orchestrateur après toi : rouges, tu auras **une**
   correction ; encore rouges, ta tâche sera défaite (branche remise au dernier commit vert).
4. Tiens à jour le suivi, dans le même commit que le travail (exception voulue au § 4 du préambule) :
   - origine `feuille:<n>` : dans `FEUILLE_DE_ROUTE.md`, **seulement le bloc du lot n** — coche les cases
     faites ; si tout le lot est fait, passe le statut du titre à `livré` et remplis `**Vérifié le :**`
     (date du jour, ce qui a été lancé, « campagne du relais `relais/{{element}}` — livré à sa fusion ») ;
     sinon laisse `à faire` ;
   - origine `todo:<chemin>` : coche dans ce fichier les seules cases que tu as réalisées ;
   - aucune autre ligne de ces fichiers, jamais l'en-tête ni la commande de test.
5. Commite sur `relais/{{element}}` (messages en français, clairs). **Ne pousse pas.**
6. Si la tâche ne tient pas avant {{fin}}, demande une décision ou un chemin refusé : aucun commit, statut
   `impossible`, et dans `resume` ce qui bloque (et un découpage si elle est trop grosse).

La spécification App Builder éventuelle (chemin dans la mission) se lit, ne se copie jamais dans le dépôt.

Termine par la ligne `RELAIS-RESULTAT:` du préambule ; `resume` commence par « Tâche <n> : » suivi de ce
qui a été fait, les fichiers touchés, les tests écrits et lancés.
