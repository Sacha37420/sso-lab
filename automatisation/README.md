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
   (cron, pas systemd : `Linger=no`), aucune autre ligne touchée ; `--retirer` les enlève.

## Commandes

| Commande | Rôle |
|---|---|
| `auto.sh lancer [--date AAAA-MM-JJ] [--tache T] [--essai]` | Passage de 0 h (tâche du jour d'après `calendrier.conf`). S'arrête de lui-même à 5 h 00 (`limite`) |
| `auto.sh rattraper` | 5 h 10 : reprend le passage de la nuit si son statut n'est pas `fini` (session reprise par `--resume`), ou le lance s'il n'a pas eu lieu (`manque`) ; s'arrête à 8 h 00 |
| `auto.sh verifier` | Contrôle tout ce qui pourrait faire attendre l'utilisateur ; code 0 = rien |
| `auto.sh etat [--json]` | Derniers passages : statut, phase, PR |
| `auto.sh planifier [--retirer] [--check]` | Crontab |
| `auto.sh rotation [<tache> <app>]` | Position de chaque rotation et prochaines apps ; `securite craft-lab` place la position sur `craft-lab` (relue en premier la prochaine nuit de la tâche) |

## Ce que fait un passage

1. Choisit les cibles (`rotation:N` : les N apps suivantes de la rotation propre à la tâche,
   `.lab-state/auto/rotation-<tache>` ; ou la liste fixe). Rotation = apps du superutilisateur
   qui ont leur propre dépôt GitHub (`lab-mcp`, `lab-media`, sans dépôt propre, n'y sont pas).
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
- **fermée**, avec un commentaire, au premier passage fini dont le rapport est parti ;
- jamais bloquante : un refus de GitHub (droit *Issues* absent du jeton) est noté au journal.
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
`AUTO_CRONTAB_FILE`, `AUTO_FIN`, `AUTO_FIN_RATTRAPAGE`, `AUTO_MODEL`… (en tête de `lib/commun.sh`).

## Relais (journée, compte `relais` délégué)

`automatisation/relais/` traite de jour, un élément à la fois, ce que les nuits laissent :
PR de nuit `auto/…`, issues « Ⓟ » étiquetées `décidé` avec la réponse du propriétaire,
constats « Proposé » de coût S. L'agent travaille dans `ws-relais` (espace ouvert par le moteur
au nom du délégué) ; le chef d'orchestre (`relais.py`) vérifie hors conteneur (réseau coupé),
teste comme les nuits, pousse le commit testé et ouvre la PR (`<!-- relais:<id> -->`). Il ne
déploie rien ; il suit le déploiement fait par le moteur et ouvre un ticket s'il échoue.
Contrat : `chantiers/relais/CONTRAT.md` (non versionné).

- État : `bash automatisation/relais/relais.sh etat` (I6 : `.lab-state/relais/etat.json`).
- Suspendre : créer `.lab-state/relais/suspendu` (lab-admin le fait) — session tuée en < 10 s.
- Bilan : `bash automatisation/relais/relais.sh verifier`.
- Réglages : `automatisation/relais/relais.conf` (plage, sessions/jour, durées…).
- Pause automatique tant qu'une session Claude du propriétaire est active (transcript de moins
  de 10 min sous `~/.claude/projects` ou l'espace du superutilisateur).
- Essais sans rien de réel : `bash automatisation/tests/relais/run.sh`.
