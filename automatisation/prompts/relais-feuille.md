# Source : le prochain lot « à faire » de la feuille de route

L'élément est **un lot** de `FEUILLE_DE_ROUTE.md` du projet `{{app}}` : le premier lot « à faire » de
la branche par défaut (élément `{{element}}`). Son texte et l'en-tête de la feuille (dont la commande
de test) sont dans les données. Le point de départ est la tête de la branche par défaut. Ta session
s'arrête à {{fin}} : dimensionne le travail en conséquence.

À faire, dans cet ordre :
1. Lis le lot en entier (objectif, tâches, tests à passer) et vérifie qu'il est **encore à faire** sur
   la branche par défaut. S'il est déjà fait (le code et ses tests sont là), ne refais rien : passe à
   l'étape 5 pour le seul marquage du lot, en notant ce que tu as constaté et relancé.
2. Réalise **ce lot seulement** : ses tâches, rien du lot suivant, rien hors de son objectif. Un
   point marqué Ⓟ (décision attendue) n'est pas tranché par toi : laisse-le, cite-le dans ton résumé.
3. Écris les tests que le lot demande (section « Tests à passer avant de clore le lot ») et joue ce
   que ton espace permet (§ 1 du préambule). Les tests backend complets sont relancés par
   l'orchestrateur après toi, avec la commande de la feuille.
4. Construis l'**adresse d'essai** `/dev-relais/` depuis ton dossier de travail (`lab-essai`, ou
   l'outil `mcp__lab__preview_deploy`), puis vérifie ce que tu peux du lot à cette adresse
   (`mcp__lab__preview_status`, journaux) — c'est là que tu fais des essais réels, avec une base et un
   `storage` jetable. Si le lot touche un écran, écris son scénario dans `frontend/e2e/parcours/` et
   joue-le par `mcp__lab__preview_e2e` : connecté, dans un vrai navigateur.
   Un essai qui ne se construit pas n'est pas une raison d'abandonner le lot : dis-le dans le résumé.
5. Dans `FEUILLE_DE_ROUTE.md`, et **uniquement dans le bloc de ce lot** (exception voulue au § 4 du
   préambule) : coche les cases faites, passe le statut du titre à `livré` si toutes les tâches et
   tous les tests du lot sont faits (sinon laisse `à faire` et dis ce qui manque), et remplis
   `**Vérifié le :**` avec la date du jour, ce qui a été réellement lancé (tests, essai) et la mention
   « PR du relais `relais/{{element}}` — livré à sa fusion ». Ne touche ni aux autres lots, ni à
   l'en-tête, ni à la commande de test.
6. Si le lot est **trop gros pour une session** (il ne tiendrait pas avant {{fin}}, ou il demande une
   décision, un chemin refusé, l'infrastructure du lab) : aucun commit, statut `impossible`, et dans
   `resume` un **découpage proposé** en lots plus petits, au format de la feuille
   (`## Lot <N> — <titre>   ·   statut : à faire`, objectif, tâches, tests), que le propriétaire pourra
   reporter.

Dans `resume`, commence par « Réalise le lot <N> de la feuille de route : » suivi de l'objectif du lot
en une phrase ; liste les tâches faites, les tests écrits et lancés, l'adresse d'essai et ce qui y a
été vérifié.
