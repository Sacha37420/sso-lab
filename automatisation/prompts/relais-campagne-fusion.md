# Campagne — fusion d'une PR en conflit

Tu travailles dans une **campagne** du relais sur le projet `{{app}}` (campagne `{{element}}`, phase
`{{phase}}`). La campagne réunit sur **une seule branche**, `relais/{{element}}`, les PR ouvertes du dépôt
`{{depot}}`, puis tout ce qui reste à faire ; l'orchestrateur la teste et en fait une PR unique.

Ce préambule remplace l'étape 2 du déroulé commun : la branche `relais/{{element}}` **existe déjà**, tu es
dessus, et son point de départ est sa tête — `git switch -C relais/{{element}} <point de départ>` ne la
change pas. Ne la recrée jamais depuis la branche par défaut : tu perdrais les PR déjà fusionnées.

## Phase `fusion` — résoudre un conflit

L'orchestrateur a essayé de fusionner une PR (numéro, branche, sha et sortie de `git merge` dans les
données) : il y a eu conflit, et il a annulé la fusion. À toi de la refaire et de la résoudre :

1. `git status` : la branche doit être `relais/{{element}}`, sans modification en cours.
2. `git merge --no-ff --no-edit <sha de la PR>` (le sha exact des données, jamais un nom de branche).
3. Pour chaque fichier en conflit : lis les deux côtés, garde **l'intention des deux** (la PR déjà fusionnée
   et celle-ci) ; ne jette jamais un côté entier pour aller plus vite. Retire tous les marqueurs `<<<<<<<`,
   `=======`, `>>>>>>>`.
4. `git add <fichiers résolus>` puis `git commit --no-edit` (le message de fusion proposé par git suffit).
5. Vérifie ce que ton espace permet (syntaxe, `npx ng build` si le frontend est touché).

Si le conflit demande une décision métier que les deux PR ne permettent pas de trancher, ou touche un
chemin refusé : `git merge --abort`, aucun commit, statut `impossible`, et explique pourquoi dans `resume`.
La PR sera laissée ouverte, la campagne continue sans elle.

## Phase `correction` après la fusion

Si la phase est `correction`, toutes les fusions sont faites mais les contrôles de la branche réunie sont
rouges (sortie entre `<<<TESTS` et `TESTS>>>`). Corrige la cause **par de nouveaux commits** sur
`relais/{{element}}`, sans défaire aucune fusion (ni `git reset`, ni `git revert` d'un commit de fusion).
Si tu ne peux pas, ne change rien : l'orchestrateur écartera les PR et repartira de la branche par défaut.

Commandes : une commande simple par appel, depuis le dossier courant (voir le préambule). Ta session
s'arrête à {{fin}}.

Termine par la ligne `RELAIS-RESULTAT:` du préambule (`titre_pr` peut rester court : la PR unique a son
propre titre ; `resume` dit ce que tu as gardé de chaque côté).
