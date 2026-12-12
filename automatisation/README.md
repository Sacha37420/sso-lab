# Relectures de nuit — `automatisation/`

Claude Code relit le lab chaque nuit, **sans intervention humaine** : deux apps par nuit en
semaine (sécurité les lundi, mercredi, vendredi ; validité métier et interface les mardi et
jeudi), `lab-admin` et le gabarit le samedi, les services du cadriciel le dimanche. Chaque
passage produit un rapport (email) et, si les tests sont verts, une PR par dépôt. **Rien n'est
déployé ; la fusion reste humaine**, le déploiement reste le bouton « Déployer ».

Contrat : `chantiers/nuit-auto/CONTRAT.md` (v1). Quel prompt à quel moment :
`calendrier.conf` et `prompts/` (secteur « prompts »).

## Ce qu'il faut faire une fois (gestes humains)

1. **Jeton Claude** — sur l'hôte, `claude setup-token` (abonnement Claude), puis :
   ```bash
   install -d -m 700 .lab-state/auto
   ( umask 077; printf '%s\n' '<jeton affiché>' > .lab-state/auto/claude-token )
   ```
2. **Jeton GitHub à portée fine** — github.com → Settings → Developer settings → *Fine-grained
   tokens* : propriétaire `Sacha37420`, accès aux dépôts des apps du superutilisateur et à
   `sso-lab` ; permissions **Contents : Read and write**, **Pull requests : Read and write**,
   **Issues : Read and write** (alerte, voir « Alerte hors SMTP »), rien d'autre (surtout pas
   *Administration*). Puis :
   ```bash
   ( umask 077; printf '%s\n' 'github_pat_…' > .lab-state/auto/github-token )
   ```
   Il n'est utilisé que par l'hôte (clone, push, création de PR), jamais transmis à Claude.
   Le `gh` de l'hôte (portée `delete_repo`) n'est jamais utilisé.
3. **Vérifier** : `bash automatisation/bin/auto.sh verifier` doit conclure « Rien ne peut
   attendre l'utilisateur ». Chaque ligne `✘ [point]` dit ce qui bloque.
4. **Un essai réel** (6 tours de Claude, ni push, ni PR, ni email) :
   `bash automatisation/bin/auto.sh lancer --tache securite --essai`, puis
   `bash automatisation/bin/auto.sh etat`.
5. **Planifier** : `bash automatisation/bin/auto.sh planifier --check` (ne fait rien), puis
   `bash automatisation/bin/auto.sh planifier`. Deux lignes dans la crontab de l'utilisateur
   (les nuits restent sur cron), aucune autre ligne touchée ; et les deux unités systemd
   **utilisateur** qui traitent les demandes de lab-admin (voir « Réglages et demandes depuis
   lab-admin ») — elles demandent une session utilisateur permanente :
   `sudo loginctl enable-linger sacha`. Sans session, `planifier` le dit et pose quand même la
   crontab ; `--check` rend alors 1. `--retirer` enlève les deux.

## Commandes

| Commande | Rôle |
|---|---|
| `auto.sh lancer [--date AAAA-MM-JJ] [--tache T] [--essai]` | Passage de 0 h (tâche du jour d'après `calendrier.conf`). S'arrête de lui-même à 5 h 00 (`limite`) |
| `auto.sh rattraper` | 5 h 10 : reprend le passage de la nuit si son statut n'est pas `fini` (session reprise par `--resume`), ou le lance s'il n'a pas eu lieu (`manque`) ; s'arrête à 8 h 00 |
| `auto.sh verifier` | Contrôle tout ce qui pourrait faire attendre l'utilisateur ; code 0 = rien |
| `auto.sh etat [--json]` | Derniers passages : statut, phase, PR |
| `auto.sh planifier [--retirer] [--check]` | Crontab |
| `auto.sh rotation [<tache> <app>] [--json]` | Position de chaque rotation et prochaines apps (non exclues) ; `securite craft-lab` place la position sur `craft-lab` (relue en premier la prochaine nuit de la tâche) ; une app exclue est refusée |
| `auto.sh reglages --json` | Calendrier effectif, tâches, apps, exclusions, rotations, pause (lu par le moteur) |
| `auto.sh journal <passage> [n]` | Les n dernières lignes (400 ; 2000 au plus) du journal d'un passage, en JSON |
| `auto.sh calendrier ecrire <fichier>` · `calendrier depot` | Calendrier réglé depuis lab-admin ; retour à celui du dépôt |
| `auto.sh exclus ecrire <fichier>` | Apps exclues des rotations |
| `auto.sh demande` | Traite la demande déposée par lab-admin (lancé par l'unité systemd) |
| `auto.sh prompts --json` · `prompts ecrire <fichier>` · `prompts depot <nom>` | Prompts : texte effectif, surcharge réglée depuis lab-admin, retour au texte du dépôt |

## Réglages et demandes depuis lab-admin

Page **Automatisation** de lab-admin (superutilisateur), onglet « Nuits ». Le moteur lab-mcp écrit
des fichiers dans `.lab-state/auto/` et lit les sorties JSON d'`auto.sh` ; il ne lance jamais
Claude lui-même. Contrat : `chantiers/automatisation-ui/CONTRAT.md` (v3).

- **Pause** — `.lab-state/auto/pause` (`{"by","at","reason"}`). Tant qu'il existe, `lancer` et
  `rattraper` (cron ou demande) n'ouvrent aucun passage, ne touchent pas la rotation, n'envoient
  ni email ni alerte, sortent 0 et notent une ligne dans `pause.journal` (100 dernières gardées).
  Un passage déjà en cours n'est pas interrompu. `verifier` signale la pause sans la compter
  comme bloquante. Se lève dans lab-admin (ou en supprimant le fichier).
- **Calendrier réglé** — `.lab-state/auto/calendrier.conf`, même format que `calendrier.conf`,
  avec un en-tête « écrit depuis lab-admin par <uid> le <date> ». S'il existe, il remplace celui
  du dépôt **partout** (lancer, rattraper, rotation, verifier) ; « Revenir au calendrier du
  dépôt » (`auto.sh calendrier depot`) le supprime. `AUTO_CALENDRIER` explicite garde la
  priorité (essais). Validation : tâche connue (`prompts/<t>.md`, hors `_*`, `*-suite`,
  `relais-*`), cibles `rotation:N` (1 à 5) ou liste d'apps de la rotation et `_racine`.
- **Exclusions** — `.lab-state/auto/exclus` (une app par ligne). Une app exclue est sautée dans
  une rotation comme une app à PR de nuit ouverte (la position passe par-dessus, elle ne compte
  pas comme relue) ; la liste de rotation elle-même ne change pas, donc les positions
  enregistrées gardent leur sens. Une liste fixe du calendrier n'est pas filtrée.
- **Jetons Claude** — déposés par le moteur en écriture seule : `.lab-state/auto/claude-token`
  (nuits) et `.lab-state/relais/claude-token` (relais), 0600. Jamais relus par l'interface.
- **Demandes** (« Lancer maintenant », « Rattraper », « Vérifier », « Vérifier le relais ») — le
  moteur dépose `.lab-state/auto/demande.json` ; l'unité `lab-auto-demande.path` (systemd
  utilisateur, posée par `planifier`) déclenche `lab-auto-demande.service` → `auto.sh demande`,
  qui renomme la demande en `demande.en-cours.json` (ce que lab-admin montre « en cours »),
  l'exécute, puis écrit `demande-resultat.json` (code, 8 Kio de sortie au plus, **filtrée** :
  aucun secret ni code ANSI). Une demande à la fois (`demande.lock`). Un passage lancé à la main
  s'arrête au bout de `AUTO_DUREE_MANUELLE` minutes (300), pas à 5 h du lendemain ; si un autre
  passage tient le verrou, la demande rend 75 au bout de 10 s (`AUTO_DEMANDE_ATTENTE`).
  « Lancer » prend la date du jour : si la nuit a déjà fait la même tâche ce jour-là, `lancer`
  refuse (code 1) — c'est « Rattraper » qui reprend un passage du jour non fini.
- **Prompts réglés** (contrat v3, I7) — `.lab-state/auto/prompts/<nom>.md` (0600, dossier 0700) et
  `<nom>.md.meta.json` (`by`, `at`). Texte effectif = la surcharge si elle existe, sinon le fichier
  de `prompts/` ; rien n'est jamais écrit dans `prompts/` depuis l'interface, et aucune tâche ne se
  crée par surcharge (seuls les noms du dépôt sont admis ; sinon « prompt inconnu : <nom> »).
  Marqueurs substitués à l'assemblage, liste fermée : `{{tache}}`, `{{date}}`, `{{cibles}}`
  (séparées par « , »), `{{fin}}` (HH:MM) pour les nuits ; `{{app}}`, `{{depot}}`, `{{element}}`,
  `{{source}}`, `{{phase}}`, `{{fin}}` pour les `relais-*.md` (validés ici, substitués par
  `relais.py`). Un marqueur inconnu est refusé à l'écriture ; un texte identique au dépôt supprime
  la surcharge. `AUTO_DIR_PROMPTS` explicite (essais) ignore les surcharges, sauf
  `AUTO_PROMPTS_SURCHARGES` explicite.
- **Dépôt racine** (contrat v3, I8) — la cible `_racine` ne produit **jamais** de branche ni de PR :
  elle est en rapport seul, et en fin de passage (`fini` ou `refuse`, une fois par passage) une
  issue « Relecture planifiée <date> — <tache> : constats sur le dépôt racine » est ouverte sur le
  dépôt racine, étiquette `relecture-planifiée` (vérifiée dans la réponse et posée à part si GitHub
  l'a ignorée — il le fait sans erreur quand le jeton n'a pas ce droit) : constats de `_racine` (resume.json), section
  « Non corrigé — proposé » et lignes Ⓟ du rapport, diff proposé (60 000 caractères au plus),
  secrets filtrés. URL dans `etat.json` → `issues`. Un refus de GitHub est noté dans le détail du
  passage, jamais un échec. Pas d'issue pour un essai.
- **Ce qui est affiché** (contrat v3, I10) — `reglages --json` rend aussi `planification`
  (`.lab-state/auto/planification.json`, écrit par `planifier` : lignes cron, fin, fin du
  rattrapage, durée manuelle, unité des demandes) et `relais` (lu de `relais/relais.conf`, sans les
  surcharges d'environnement de l'unité). Ni l'un ni l'autre ne se modifie depuis lab-admin.
- Unités : gabarits `automatisation/systemd/lab-auto-demande.{path,service}`, installés dans
  `~/.config/systemd/user/` avec les chemins de ce lab. État :
  `systemctl --user status lab-auto-demande.path` ; journal : `journalctl --user -u lab-auto-demande`.

## Ce que fait un passage

1. Choisit les cibles (`rotation:N` : les N apps suivantes de la rotation propre à la tâche,
   `.lab-state/auto/rotation-<tache>` ; ou la liste fixe). Rotation = apps du superutilisateur
   qui ont leur propre dépôt GitHub (`lab-mcp`, `lab-media`, sans dépôt propre, n'y sont pas).
   Le dépôt racine (`_racine`) n'a jamais de PR : rapport et issue seulement (voir plus haut).
   **Une cible qui a déjà une PR de nuit ouverte (branche `auto/…`) est sautée**, en rotation
   comme en liste fixe : la relire sur un `main` où la PR n'est pas fusionnée ne produit que des
   doublons. Si toutes le sont : passage `fini`, « rien à relire », sans Claude. Une erreur de
   l'API GitHub ne fait jamais sauter une cible.
   **La rotation n'avance qu'une fois les cibles relues** (ou toutes sautées) : la position
   suivante attend dans `runs/<passage>/rotation-suivante`. Un passage coupé avant la relecture
   (jeton refusé, limite, délai) reprend les mêmes apps la nuit suivante.
2. Clone chaque cible deux fois depuis GitHub, au même commit : `work/<cible>` (monté pour
   Claude) et `propre/<cible>` (**jamais monté**).
3. Lance Claude dans `lab-workspace` (I3) : réseau dédié `lws…` derrière le pare-feu des espaces,
   sans étiquette `lab.ws`, `--cap-drop ALL`, 2 Go, 1 CPU, uid 1000 ; montages `/work/<cible>`
   (son `.git` en lecture seule), `/entree` (lecture seule : `mission.md`, contexte), `/sortie`,
   `/home/coder` (`~/lab-work/auto/home`, pour `--resume`). Seul secret transmis :
   `CLAUDE_CODE_OAUTH_TOKEN`, par l'environnement du client docker. Phase 2 (`<tache>-suite.md`)
   si `resume.json` dit `"charge": "faible"`.
4. Pour chaque cible : correctif calculé **dans un conteneur sans réseau** (le clone de travail
   y est en lecture seule ; `__pycache__`, `*.pyc`, `node_modules`, `.venv` ignorés), appliqué
   par `git apply` sur le clone propre, puis **rejeté en entier** s'il touche un chemin refusé
   (I3 : `.github/`, `.env*`, `Dockerfile*`, `docker-compose*.yml`, `nginx*.conf`, liens,
   > 1 Mo, et pour le dépôt racine `sso-lab/`, `infra/`, `.claude/`, `CLAUDE.md`) ou s'il
   contient un secret du lab.
5. `validate-app.sh --quality-only` sur l'arbre corrigé (ce que `setup_unit.sh` joue pour une
   app du superutilisateur), puis tests backend sous `scripts/lab-lock.sh` : commande de la
   feuille de route **du commit de base**, PostgreSQL jetable sur réseau `--internal`, `.env`
   **assaini** ; image en service, ou `<image>:auto` reconstruite si un `requirements*.txt` a
   changé (jamais pour une app à `.heavy-build` : rapport seul) ; frontend modifié ⇒
   `npm ci && npx ng build`. Dépôt racine : contrôle de syntaxe des fichiers modifiés.
6. Rouge ⇒ une phase `_correction` (avec `/entree/tests.txt`), puis on reteste ; encore rouge ⇒
   rapport seul. Vert ⇒ commit, branche `auto/<date>-<tache>`, push, PR (brouillon si un constat
   `critique` reste non corrigé).
7. Email du rapport (SMTP de `sso-lab/.env`, à `LAB_BACKUP_EMAIL` ou `SMTP_FROM`) : passage
   fini, ou fin de nuit (rattrapage).
8. Alerte hors SMTP (ci-dessous) : ouverte ou fermée selon l'issue.

## Alerte hors SMTP

Une issue GitHub unique, **« Relectures de nuit : panne »**, sur le dépôt racine (`sso-lab`) :
GitHub prévient (email de GitHub, application mobile) sans dépendre du SMTP du lab. Le
24/11/2026, le jeton Claude et le mot de passe Gmail sont tombés la même nuit : douze nuits sans
relecture, et aucun email pour le dire.
- **ouverte** (ou commentée si elle l'est déjà) : jeton Claude refusé, dès 0 h ; passage encore
  non fini après le rattrapage ; passage fini dont l'email n'est pas parti ;
- **fermée**, avec un commentaire, au premier passage fini dont le rapport est parti — fermée
  même si le commentaire est refusé (jusqu'au 2026-12-12, un 403 sur le commentaire empêchait la
  fermeture : #37 est restée ouverte du 06/12 au 12/12) ;
- jamais bloquante : un refus de GitHub (droit *Issues* absent du jeton) est noté au journal, avec
  le message de l'API et le droit demandé (`X-Accepted-GitHub-Permissions`), jamais le jeton.
  `verifier` ne peut pas prouver ce droit sans écrire (l'API rend les droits de l'utilisateur,
  pas ceux du jeton) : la première alerte réelle le prouve.

## Où lire

- `.lab-state/auto/runs/<date>-<tache>/` : `etat.json`, `journal.txt` (filtré : aucun secret),
  `tests/<cible>/` (sorties des tests, refus), `sortie/` (ce que Claude a écrit),
  `rapport-publie.md` (rapport filtré, tel que publié).
- `~/lab-work/auto/travail/<passage>/` : clones, supprimés quand le passage est fini (ou après 7 jours).

## Statuts (`etat.json`)

`en_cours` · `fini` · `limite` (fin d'heure, limite d'usage) · `auth` (jeton Claude refusé :
révoqué, expiré, invalide — alerte immédiate ; le rattrapage refait un appel minimal et ne relance
la nuit, du début, que si le jeton a été renouvelé entre-temps) · `echec` (le moteur n'a pas pu :
clone, docker, verrou de déploiement occupé au-delà de 30 min) · `refuse` (un correctif rejeté :
le rattrapage reprend la session pour le corriger) · `manque` (pas de passage à 0 h).

## Essais

`bash automatisation/tests/run.sh` (≈ 10 min ; `unitaires` : sans conteneur). Faux Claude
(`tests/faux-claude`, scénario choisi par le jeton), faux GitHub sur 127.0.0.1, dépôts nus
locaux, faux lab ; vrais Docker, pare-feu (préfixe d'essai `lwtq`, retiré à la fin),
`validate-app.sh`, `lab-lock.sh`, PostgreSQL jetable. Tout est nettoyé.

Réglages surchargeables (essais) : `AUTO_LAB_ROOT`, `AUTO_DIR_PROMPTS`, `AUTO_CALENDRIER`,
`AUTO_IMAGE`, `AUTO_BRIDGE_PREFIX`, `AUTO_REMOTE_BASE`, `AUTO_GITHUB_API`, `AUTO_EMAIL_DIR`,
`AUTO_CRONTAB_FILE`, `AUTO_SYSTEMD_DIR` et `AUTO_SYSTEMCTL` (unités des demandes : dossier et
faux `systemctl`, `tests/faux-systemctl`), `AUTO_RELAIS_SH`, `AUTO_FIN`, `AUTO_FIN_RATTRAPAGE`,
`AUTO_MODEL`… (en tête de `lib/commun.sh`). Les essais « automatisation-ui » (pause, calendrier
réglé, exclusions, journal, demandes, unités, environnement minimal du conteneur du moteur) sont
dans la partie `unitaires`, plus un passage réel par demande dans la partie conteneurs.

## Relais (journée, compte `relais` délégué)

`automatisation/relais/` traite de jour, un élément à la fois, ce que les nuits laissent :
PR de nuit `auto/…`, issues « Ⓟ » étiquetées `décidé` avec la réponse du propriétaire,
constats « Proposé » de coût S. L'agent travaille dans `ws-relais` (espace ouvert par le moteur
au nom du délégué) ; le chef d'orchestre (`relais.py`) vérifie hors conteneur (réseau coupé),
teste comme les nuits, pousse le commit testé et ouvre la PR (`<!-- relais:<id> -->`). Il ne
déploie rien ; il suit le déploiement fait par le moteur et ouvre un ticket s'il échoue.
Contrat : `chantiers/relais/CONTRAT.md` (non versionné).

- État : `bash automatisation/relais/relais.sh etat` (I6 : `.lab-state/relais/etat.json`).
- PR pas encore en service : clé `prs` de `etat.json` (`a_fusionner`, `suivi_deploiement`,
  `a_deployer`), affichée en badges « PR IA » dans la liste des projets de lab-admin
  (superutilisateur). Une PR n'est ouverte qu'après des tests verts. Fusionnée sur un projet sans
  déploiement automatique, elle passe dans `orchestre/a-deployer.json` (sans bloquer l'app) et en
  sort quand la version en service la contient, si l'app n'est plus déléguée, ou après 30 jours.
- Suspendre : créer `.lab-state/relais/suspendu` (lab-admin le fait) — session tuée en < 10 s.
- Bilan : `bash automatisation/relais/relais.sh verifier`.
- Réglages : `automatisation/relais/relais.conf` (plage, sessions/jour, durées…).
- Sources, par priorité : décisions Ⓟ « décidé », PR de nuit ouvertes, constats « proposé » de
  coût S, puis **le premier lot « à faire » de `FEUILLE_DE_ROUTE.md`** (branche par défaut ;
  élément `feuille-<app>-<N>`, un lot à la fois par app ; un lot « en cours » ou « livré » n'est
  jamais pris ; règle exacte en tête de la source feuille dans `relais.py`). L'agent marque le lot
  dans sa PR ; un lot fermé sans fusion bloque l'app jusqu'à `relais.sh oublier feuille-<app>-<N>`.
- Prompts : `automatisation/prompts/relais-*.md`, surchargés depuis lab-admin (onglet Prompts,
  `<état>/auto/prompts/`) ; marqueurs `{{app}} {{depot}} {{element}} {{source}} {{phase}} {{fin}}`,
  jamais substitués dans les données de l'élément.
- Pause automatique tant qu'une session Claude du propriétaire est active (transcript de moins
  de 10 min sous `~/.claude/projects` ou l'espace du superutilisateur).
- **Campagne** (contrat `chantiers/relais-campagne/CONTRAT.md`, non versionné) : tout le travail
  restant d'**une** app déléguée, réuni en **une** PR testée. Lancement depuis lab-admin
  (`/automatisation`, onglet « Développeur IA ») : le moteur écrit
  `<état>/relais/campagne/demande.json` (app, budget de 1 à 40 sessions, défaut 15, spécification
  App Builder facultative) ; l'orchestrateur la revalide (invalide ⇒ supprimée, ligne au journal) et
  la prend dès qu'aucun élément n'est en cours. Une seule campagne à la fois ; pendant qu'elle tourne,
  **aucun élément ordinaire** n'est lancé (`mode` : `campagne`), la file attend.
  - Déroulé, un pas à la fois, état persisté (`.lab-state/relais/orchestre/campagne.json`, reprise au
    même point) : `preparation` (espace ouvert, branche `relais/campagne-<app>-<AAAAMMJJHHMM>` créée
    depuis la tête de la branche par défaut, spécification écrite dans la maison de l'espace,
    `~/.lab/campagne/spec.md`, jamais dans le dépôt) → `fusion` (PR ouvertes vers la branche par
    défaut, du dépôt, non brouillons, par numéro croissant : `git merge --no-ff` dans le conteneur ;
    conflit ⇒ une session de résolution, sinon PR laissée ouverte ; branche réunie rouge ⇒ une
    correction, sinon toutes écartées) → `inventaire` (une session lit feuille de route, `to_do*.md`,
    cahier des charges, spécification, et rend un plan de 40 tâches au plus ; elle ne modifie rien) →
    `travail` (une session par tâche ; rouge ⇒ une correction ; encore rouge ⇒ branche remise au
    dernier commit vert, tâche en échec, on continue) → `finale` (essai `/dev-relais`, non bloquant)
    → `pr` (push du dernier vert dans le conteneur, **une** PR, commentaire « Absorbée dans #N » sur
    chaque PR absorbée). La fusion reste humaine, **par merge commit** (les PR absorbées sont alors
    marquées fusionnées) ; le suivi du déploiement est celui des éléments.
  - Budget : **toute** session compte (fusion, inventaire, tâche, correction) ; la campagne ignore la
    plage horaire et la limite du jour. Budget épuisé ⇒ phase finale avec ce qui est fait (tâches
    restantes `non_commencee`). Elle s'**interrompt** (puis reprend) sur une session Claude active du
    propriétaire ou une limite d'usage ; elle **s'arrête** sur suspension (`annulee`, rien poussé),
    jeton refusé ou délégation retirée (`echec`).
  - Arrêt depuis lab-admin (`arret.json`, lu toutes les `RELAIS_TICK_S` secondes) : « annuler » tue la
    session en cours (< 10 s), rien n'est poussé ; « terminer » laisse la session finir puis passe à la
    phase finale (PR avec ce qui est fait).
  - Outils de l'agent : ceux d'un élément, plus `Bash(git merge:*)` (campagne seulement) ; prompts
    `relais-campagne-{fusion,inventaire,travail}.md` (mêmes marqueurs, surchargeables depuis
    l'onglet Prompts). État publié : clé `campagne` de `etat.json` (`relais.sh etat` l'affiche).
- Essais sans rien de réel : `bash automatisation/tests/relais/run.sh`.
