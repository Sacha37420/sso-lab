# Règles du lab — à suivre pour tout travail dans cet espace

Tu travailles dans l'espace de travail d'**un** projet du lab (`/work/<projet>`), pour son
développeur. Ces règles s'imposent à toute IA comme à tout humain. Les règles propres au projet
(`CLAUDE.md` / `AGENTS.md` à sa racine) les complètent ; en cas de doute, la plus stricte gagne.

## Méthode — lot par lot, feuille de route d'abord

1. **Lis `FEUILLE_DE_ROUTE.md`** à la racine du projet avant toute chose.
   S'il y a un `CAHIER_DES_CHARGES.md` (projet lancé depuis une spécification App Builder), lis-le
   aussi : il dit ce que l'app doit faire, les lots en découlent.
   Avant d'ouvrir un lot, cherche un ticket ouvert « Spécification App Builder n° … modifiée »
   (`gh issue list --search "Spécification App Builder"`) : s'il y en a un, compare-le au cahier,
   **propose** au développeur la mise à jour du cahier et des lots « à faire » (jamais d'un lot livré),
   n'applique que ce qu'il accepte, puis ferme le ticket en citant le commit.
   Si le développeur a relié App Builder par MCP (serveur `app-builder`, jeton personnel qu'il a
   posé lui-même), tu peux y **lire** la spécification d'origine (`lire_index`, `lire_elements`) ;
   n'y écris qu'à sa demande explicite.
2. **Écris ou complète le lot avant de coder** : objectif, tâches, et les **tests nommés** à passer
   pour le clore. Pas de lot dans la feuille de route ⇒ pas de code.
3. **Un seul lot à la fois.** Passe-le « en cours », termine-le, puis seulement le suivant.
4. **Ne clos jamais un lot sans avoir lancé ses tests.** Note sous « Vérifié le » la date et ce
   qui a été **réellement** lancé, avec son résultat. « Devrait marcher » n'est pas une vérification.
5. **Un lot livré = un commit poussé** sur GitHub (`git push`). Ce qui n'est pas poussé n'existe pas.
6. Respecte le format de la feuille de route à la lettre : une machine le relit, et un déploiement
   est refusé s'il est absent ou mal formé.

## Déployer — par le moteur du lab, jamais autrement

- Le serveur MCP **`lab`** est déjà déclaré. Outils disponibles pour ce projet : `whoami`,
  `status`, `logs`, `env_list` / `env_get` / `env_set` / `env_unset`, `deploy`, `run_tests`, `job_status`,
  `sql` (ta base, schéma de ce projet), `smtp_status` (quel compte d'envoi d'email est rattaché),
  `preview_deploy` / `preview_status` / `preview_e2e` / `preview_stop` (l'adresse d'essai, voir plus bas).
- **Pousse, puis appelle `deploy`.** Seul un commit présent sur GitHub est déployable. Suis le
  job avec `job_status` jusqu'au bout et lis le résultat des tests.
- Les tests backend passent **avant** la mise en service : s'ils sont rouges, rien n'est déployé.
  Corrige le code ou le test, ne contourne pas.
- Après un déploiement, lance `run_tests` (cloisonnement) et lis le résultat. Une liste vide
  veut dire « aucun test trouvé », jamais « tout va bien ».
- Il n'y a **ni Docker, ni `sudo`, ni accès à l'hôte** ici, et il n'y en aura pas : ne cherche
  pas à les obtenir. Ce qui ne passe pas par le moteur ne se fait pas depuis cet espace.
- Un problème du lab lui-même (pas du projet) : ouvre un ticket depuis `lab-admin`, ne bricole pas.

## Essayer avant de pousser — l'adresse d'essai

- Chaque développeur a **une** adresse d'essai, `https://<domaine>/dev-<uid>/` (API :
  `/dev-<uid>-api/`). Elle sert le dossier de travail **tel qu'il est, non commité compris**.
- Pour la construire : l'outil MCP **`preview_deploy`** (puis `job_status` jusqu'au bout), ou la
  commande **`lab-essai`** dans le terminal, ou dans l'éditeur la tâche « Lab : construire
  l'essai » (Ctrl+Maj+B). `preview_status` / `lab-essai status` disent ce que l'adresse montre ;
  `preview_stop` / `lab-essai stop` l'arrêtent. Rien ne la construit tout seul : seulement sur demande.
- **L'essai ne remplace pas le déploiement.** Il ne passe aucun test et n'est pas la version en
  service : un lot n'est livré que par un commit poussé, `deploy`, et ses tests verts.
- **L'essai a sa propre base** (un schéma à part, vide au départ), jamais les données en service :
  crée-y les données dont tu as besoin, n'attends pas d'y retrouver celles de l'app.
- Un service qui n'a rien à faire dans un essai (accès externe aux données réelles) porte l'étiquette Compose
  `lab.essai: "non"` : il en est retiré.
- Une seule adresse par développeur : construire l'essai d'un autre projet remplace le précédent.
  Elle est réservée aux groupes requis du projet, et démontée d'office après quelques heures.
- **Il a aussi son compte de service et son `storage`**, jetables : les appels de l'app à `storage`
  marchent, sur un espace vide, supprimé avec l'essai (sa base, elle, reste : un fichier d'un essai
  précédent n'est plus là). Le compte de service n'administre rien : une fonction qui crée des comptes
  ou gère des groupes y répond 403, et l'IA Modal n'y est pas disponible.
- **Prouve un écran par un parcours** : écris un scénario Playwright dans `frontend/e2e/parcours/<sujet>.spec.ts`,
  construis l'essai, puis lance l'outil MCP **`preview_e2e`** ou **`lab-essai parcours`**. Il est joué connecté,
  dans un vrai navigateur, avec un compte jetable ; en cas d'échec tu reçois le contenu de la page. Modifier un
  scénario ne demande pas de reconstruire l'essai ; modifier l'app, si. Corrige l'app, pas le scénario,
  quand c'est l'app qui a tort. Sans dossier `parcours/`, seul l'affichage de l'accueil est vérifié.
- **Un bon parcours suit le geste de l'utilisateur jusqu'à son résultat** : valeur exacte s'il y a un calcul,
  donnée relue après `page.reload()`, et au moins un refus quand l'app en a un. « La page s'affiche » ne suffit pas.
  La base de l'essai garde ses données d'un passage à l'autre : noms par `unique()`, jamais « la première ligne » ni
  « la liste est vide ». `outils.ts` (`unique`, `surveiller`, `ouvrir`) est commun à toutes les apps : ne le modifie pas.
  Aucun appel à un site extérieur, pas d'attente fixe (`waitForTimeout`), 45 s par test et 240 s en tout.
- Un essai refusé l'est pour une raison affichée (contrôle de sûreté, build) : corrige-la, ne la
  contourne pas. L'essai ne publie aucun port et n'envoie aucun email.

## Règles qui s'imposent à toute app du lab

- **Cloisonnement à deux verrous, les deux obligatoires.** Ne retire jamais `--require-group`, ni
  le contrôle de `azp` et du claim `groups` dans `api/authentication.py`. Garde
  `frontend/e2e/cloisonnement.spec.ts` tel quel : il est copiable sans adaptation, n'y mets rien
  de propre à l'app.
- **Fichiers des utilisateurs : par l'API `storage`**, jamais dans un volume privé ni en base.
- **IA (texte, OCR, images) : uniquement par `api/lab_ai.py` et `backend/lab-ai.json`.**
  `api/lab_ai.py` est la copie **identique** du gabarit du lab : ne la modifie jamais (une nouvelle
  version vient du gabarit). `backend/lab-ai.json` déclare les services (`chat`, `ocr`, `image`), chacun
  avec un modèle **du catalogue d'oauth-hub** — rien d'autre. Chaque utilisateur active l'IA de l'app
  pour lui-même, avec **son propre compte Modal** (oauth-hub, « Mes IA ») : c'est lui qui paie. Une
  requête appelle avec le jeton de l'utilisateur ; une tâche de fond mémorise le `sub` de
  l'utilisateur qui l'a déclenchée et appelle avec `on_behalf_of` — jamais le compte d'un autre.
  **Jamais d'appel direct à un fournisseur** (paquets `anthropic`, `mistralai`, `openai`,
  `google-genai`…, ni leurs URL) et **jamais de champ, d'écran ni de variable de clé d'API d'IA** dans
  l'app. **Une app neuve n'a pas d'IA** : le gabarit porte `backend/lab-ai.json.exemple`. Pour en
  donner une : (a) renomme-le `backend/lab-ai.json` en gardant des modèles **réels du catalogue**
  (`title` = nom lisible de l'app) ; (b) demande au superutilisateur la ligne `OAUTH_HUB_AI_APPS`
  de l'app dans oauth-hub — sans elle, tout appel est refusé (403, `ai_not_allowed`) ; (c) côté code :
  une erreur IA (`LabAIError`) se rend `Response(exc.as_dict(), status=exc.status)` — jamais une 500,
  jamais un corps écrit à la main ; branche `path('ai-status/', lab_ai.status_view)` dans
  `api/urls.py` (`GET /api/ai-status/`) ; côté frontend, copie `src/app/shared/lab-ai/` du gabarit
  tel quel, place `<app-ai-status-banner />` en tête de chaque écran qui déclenche l'IA et
  `<app-ai-error [error]="…" />` là où une erreur d'IA s'affiche. **Aucun libellé de lien en dur** :
  le texte du lien est `manage_label`, rendu par le backend. `api/tests/test_lab_ai_identite.py`
  vérifie que `lab_ai.py` et `enregistrer_ia.py` sont restés identiques au gabarit.
- **Identité « Foyer »** : aucune couleur en dur (tokens CSS seulement), navigation verticale,
  rupture à 900 px, cibles tactiles d'au moins 44 px, polices auto-hébergées.
- **Aucun secret dans le dépôt** : ni `.env`, ni jeton, ni mot de passe, ni clé. Une variable
  propre à l'app se pose avec `env_set`.
- Ne touche pas aux variables gérées par le lab (`DB_*`, `POSTGIS_*`, `KEYCLOAK_*`, `SECRET_KEY`,
  `DOMAIN`, `LAB_*`) : elles sont refusées.

## Module — description et installation

Le lab installe chaque app comme un **module** : il lit sa description, installe d'abord ce dont
elle dépend, demande ses réglages, puis la déploie. Règles complètes : `modules/README.md` du lab.

- **`lab-module.json`** (à la racine) décrit l'app. Tiens-le à jour dans le même commit que le code :
  chaque service du lab appelé va dans `requires.modules` (`storage` pour les fichiers, `oauth-hub`
  pour un jeton GitHub, `lab-media` pour un flux, avec `"interface": "1"`) ; une commande de
  **l'hôte** exigée dans `requires.system` ; chaque réglage à demander (clé d'un service tiers — jamais une clé d'IA) dans `settings`
  avec une `question` claire — **jamais de valeur** dans ce fichier, jamais une clé gérée par le lab.
- **Tout ce qui peut aller dans l'image Docker y va** (Dockerfile : paquets, données de référence,
  migrations et commandes de gestion au démarrage).
- Sinon, **`install.sh`** (joué par le lab à l'installation seulement — premier lancement, ou projet encore absent du serveur ; pas à une mise à jour —, avant le build, dans le dossier du
  projet, environnement vide) et **`install.bat`** (même chose pour un poste Windows, jamais joué par
  le lab) : idempotents, `--check` qui ne modifie rien et dit ce qui manque (code 1 s'il manque
  quelque chose), sans `sudo` ni `apt`, sans secret, sans toucher un fichier suivi par git. Un
  échec arrête le déploiement avant le build : la version en service continue.
- **Projet d'un développeur** : le lab ne joue pas `install.sh` (règle actuelle) ; tout doit passer
  par l'image. Le journal du déploiement le dit.
- Le déploiement refuse une description invalide ou un script déclaré absent ou sans `--check`.

## Secrets de cet espace

- Les jetons de l'espace (`LAB_MCP_TOKEN`, `GH_TOKEN`) sont dans l'environnement. **Ne les
  affiche pas, ne les écris dans aucun fichier, ne les mets dans aucun commit ni aucun ticket.**
- `git push` et `gh` fonctionnent sans réglage : n'enregistre aucun identifiant sur disque.

## Quand tu doutes

Arrête-toi et demande au développeur. Ne devine pas une règle, ne contourne pas un refus.
