# API du moteur du lab — description faisant foi (contrat multi-dev, I5 v11, I9 v7, I10 v9 ; espace-chat v1 ; app-builder-lab v1 ; essai-dev v1 ; modules v1 ; claude-code-app-builder v3 ; relais v1 ; relais-campagne v1)

Écrite à partir de ce que le code rend réellement (`labmcp/engine.py`). Là où la table d'I5 et ce
document divergent sur une **forme**, ce document l'emporte.

**État de chaque route** — mis à jour à chaque livraison du secteur mcp :
`✅ testé` = appelé en réel contre le moteur (conteneur jetable, vrais scripts, vrai Docker, vraie
base) ; `🟡 codé` = implémenté, forme stable, pas éprouvé de bout en bout ; aucun point n'est
« seulement spécifié ». Les 22 opérations communes ont été comparées par les deux entrées
(`tests/compare.py`) : même objet rendu, succès comme erreurs.

Ce qui reste `🟡`, et pourquoi (rien de tout cela ne change une forme) :
- tout ce qui parle au **vrai GitHub** par le **vrai oauth-hub** (`POST /projects` mené à son terme,
  `…/commits`, `…/tickets`, création du webhook) : oauth-hub fait confiance à `lab-mcp` et à
  `lab-admin` (table `trusted_clients`, vérifié le 2026-11-01), mais ces routes n'ont été éprouvées que
  contre des doubles — il faut un compte GitHub humain (T10 de `to_do_global.md`) ;
- la branche de `POST /me/init` qui inscrit réellement un compte neuf : aucun compte réel
  inscriptible n'était disponible pour l'essai.

Le moteur et la passerelle des espaces sont en service depuis le 2026-10-10.

> ⚠ **Changement incompatible en v11** — `GET /projects/<app>/env` ne rend plus aucune valeur
> (`value` disparaît, `has_value` arrive). Une version de `lab-admin` antérieure à v11 afficherait des
> valeurs vides : moteur et `lab-admin` v11 se déploient **ensemble**. Même changement pour l'outil
> MCP `env_list`.

**Ajout du chantier « espace-chat » (contrat v1, I3)** — compatible : `POST /projects/<app>/workspace`
accepte un corps facultatif `{"target": "editor" | "chat-claude" | "chat-vibe"}` et rend `target` en
plus. Sans corps, rien ne change pour un appelant existant (§3.6).

**Chantier « claude-code-app-builder » (contrat v3, I1)** — ⚠ un changement incompatible, le reste
compatible :
- **`"chat-claude"` est supprimée** (`400 invalid`, `field: "target"`) : Claude n'est plus proposé dans
  l'écran de conversation ACP. Nouvelle cible **`"conversation"`** : VS Code en disposition
  « conversation » (extension officielle d'Anthropic). lab-admin doit passer à `conversation` **avec**
  ce moteur ;
- deux routes, `POST`/`DELETE /design/workspace` : l'espace du dev en **mode conception** (§3.6) ;
- l'objet `workspace` gagne `mode` (`"projet"` | `"conception"`), et `spec_id` en conception ;
- un espace en projet reçoit une variable de plus, `LAB_WS_MODE=projet`. Rien d'autre ne change pour lui.

**Ajout du chantier « app-builder-lab » (contrat v1, I2)** — compatible : `POST /projects` et l'outil
MCP `create_app` acceptent un champ facultatif `seed` (lots métier et cahier des charges d'une
spécification, posés dans le premier commit). Sans `seed`, rien ne change pour un appelant existant
(§3.2). Le job `create` a alors une étape de plus, `seed` (§4).

**Ajout du chantier « essai-dev » (contrat v1, I2)** — compatible : trois routes
(`POST`, `GET`, `DELETE /projects/<app>/preview`) et trois outils MCP (`preview_deploy`,
`preview_status`, `preview_stop`) pour l'**adresse d'essai** d'un développeur (§3.9), un genre de job
de plus (`preview`, §4) et une erreur de plus (`no_workspace`, §2). Rien d'existant ne change : un job
d'essai ne bloque ni un déploiement ni un test du même projet, et inversement.

**Ajout du chantier « modules » (contrat v1, I4)** — compatible : quatre routes, **web seulement** et
**réservées au superutilisateur** (`GET /modules`, `GET /modules/<nom>`, `POST /modules/plan`,
`POST /modules/install`, §3.10), un genre de job de plus (`modules`, §3.10). **Aucun outil MCP**
(décision D11 du contrat). Rien d'existant ne change : un job `modules` ne bloque ni ne se fait bloquer
par un `tests_all`, un déploiement ou un test.

**Ajout du chantier « relais » (contrat v1, I1–I5, I4bis)** — compatible :
- **troisième client Keycloak** accepté, `azp = lab-relais`, **aux deux entrées**, pour les seuls uid
  de `LAB_RELAIS_UIDS` (variable du moteur, CSV, défaut `relais`) **inscrits** ; sinon `403 forbidden`
  « Le client 'lab-relais' est réservé au compte du relais. ». Il en sort un développeur ordinaire,
  jamais le superutilisateur (§1) ;
- **délégations** (`.delegations`, `<app>:<uid>`, écrit par le moteur seul) : un **délégué** agit sur le
  projet d'un autre par une liste fermée d'opérations, dans **son** espace (`ws-<délégué>`), **son**
  clone et à **son** adresse d'essai ; sept routes d'administration, **web seulement, superutilisateur
  seulement**, aucun outil MCP (§3.11) ;
- champs **ajoutés pour tous** : `access` (`"owner" | "delegate" | "superuser"`) sur chaque élément de
  `GET /projects` et sur `GET /projects/<app>` (§3.2) ; `uid` de la réponse de
  `POST /projects/<app>/workspace` est **l'uid de l'espace** (celui du délégué quand c'est lui qui
  ouvre ; inchangé sinon, §3.6) ;
- quatrième signe d'activité d'un espace : `<maison>/.lab/agent-activity` (§3.6).
Rien ne change pour un appelant qui n'est ni délégué ni le relais. Le jeton d'espace du propriétaire
garde ses quinze outils.

**Ajout du chantier « relais-campagne » (contrat v1, I1, I3)** — compatible :
- deux routes, **web seulement, superutilisateur seulement**, aucun outil MCP :
  `POST /relais/campaign` (lancer une campagne du relais sur une app déléguée, **`202`**) et
  `POST /relais/campaign/stop` (`annuler` ou `terminer`) — §3.11, « Campagne du relais » ;
- `GET /relais` gagne le champ `campaign_request` (la demande en attente, sans les textes de la spec) ;
- un code d'erreur de plus, `conflict` (409, avec `field`) — §2.
Le moteur n'écrit que deux fichiers (`<LAB_STATE_DIR>/relais/campagne/{demande,arret}.json`, I3) ; c'est
l'orchestrateur du relais qui fait tout le reste. Rien ne change pour un appelant existant.

**Écarts avec la table d'I5** :
- routes **en plus** : `GET /mcp/api/groups` (v6) ; `GET /mcp/api/me/database-password`,
  `POST` et `DELETE /mcp/api/me/pgadmin` (I9, v7 — §3.7, formes reprises telles quelles du contrat) ;
  les six routes SMTP d'I10 (v9 — §3.8, formes reprises telles quelles du contrat) ;
  `GET /mcp/api/projects/<app>/env/<CLÉ>` et `POST /mcp/api/tests/run-all` (v11 — §3.4, §3.5) ;
- aucune route de la table n'est absente ;
- `GET /mcp/api/jobs/<id>` ne rend pas `{state, step, log}` seul : voir « Jobs » ;
- `POST …/tests` rend un job (`{job_id}`), comme la table le dit — l'outil MCP `run_tests`, qui était
  synchrone en v4, est maintenant asynchrone lui aussi (même fonction).

---

## 1. Deux entrées, une seule fonction derrière chacune

| Entrée | Base | Jeton (`Authorization: Bearer …`) |
|---|---|---|
| web | `https://<DOMAIN>/mcp/api` | jeton d'accès Keycloak **`azp = lab-admin`** (celui que le frontend de lab-admin a déjà) |
| MCP | `https://<DOMAIN>/mcp` | jeton d'accès Keycloak `azp = lab-mcp`, ou jeton d'espace de travail (`labws_…`) |
| web **et** MCP | les deux ci-dessus | (relais, I1) jeton d'accès Keycloak **`azp = lab-relais`** — accepté seulement si `preferred_username` ∈ `LAB_RELAIS_UIDS` **et** inscrit (`.devs`) ; sinon `403 forbidden`, `detail` fixe « Le client 'lab-relais' est réservé au compte du relais. » (aucun repli). Mêmes contrôles que les autres jetons (signature, expiration, émetteur, `typ = Bearer`). L'appelant obtenu est un **développeur ordinaire** — `is_superuser: false` même si l'uid était le superutilisateur ; son jeton sert à demander **son** jeton GitHub à oauth-hub |

Chaque route web et l'outil MCP correspondant appellent **la même opération** du moteur : mêmes
contrôles, même objet rendu, même erreur. Correspondance :

| Opération | Route web | Outil MCP |
|---|---|---|
| `me` | `GET /me` | `whoami` |
| `me_init` | `POST /me/init` | — |
| `groups` | `GET /groups` | — |
| `devs` | `GET /devs` | — |
| `projects` | `GET /projects` | `list_apps` |
| `check_name` | `POST /projects/check-name` | `check_name` |
| `create_project` | `POST /projects` | `create_app` |
| `project` | `GET /projects/<app>` | `status` |
| `deploy` | `POST /projects/<app>/deploy` | `deploy` |
| `commits` | `GET /projects/<app>/commits` | — |
| `logs` | `GET /projects/<app>/logs` | `logs` |
| `env_list` / `env_get` / `env_set` / `env_unset` | `GET …/env` · `GET` / `PUT` / `DELETE …/env/<CLÉ>` | `env_list` / `env_get` / `env_set` / `env_unset` |
| `run_all_tests` | `POST /tests/run-all` | — |
| `sql` | `POST /projects/<app>/sql` | `sql` |
| `run_tests` | `POST /projects/<app>/tests` | `run_tests` |
| `open_ticket` | `POST /projects/<app>/tickets` | `open_ticket` |
| `auto_deploy` | `PUT /projects/<app>/auto-deploy` | — |
| `workspace_open` / `workspace_close` | `POST` / `DELETE /projects/<app>/workspace` | — |
| `job` | `GET /jobs/<id>` | `job_status` |
| `preview_deploy` / `preview_status` / `preview_stop` | `POST` / `GET` / `DELETE /projects/<app>/preview` | `preview_deploy` / `preview_status` / `preview_stop` |
| `preview_e2e` | `POST /projects/<app>/preview/e2e` | `preview_e2e` |
| `smtp_status` | — | `smtp_status` |
| `delegations` / `delegation_put` / `delegation_delete` | `GET /delegations` · `PUT` / `DELETE /delegations/<app>/<uid>` | — (relais, §3.11) |
| `relais` / `relais_stop` / `relais_resume` / `relais_observe` | `GET /relais` · `POST /relais/stop` · `POST /relais/resume` · `POST /relais/observe` | — (relais, §3.11) |
| `relais_campaign` / `relais_campaign_stop` | `POST /relais/campaign` (`202`) · `POST /relais/campaign/stop` | — (relais-campagne, §3.11) |
| `auto` / `auto_journal` / `auto_pause_*` / `auto_calendrier_*` / `auto_exclus_put` / `auto_rotation_put` / `auto_token_put` / `auto_demande_post` / `auto_prompts` / `auto_prompt_put` / `auto_prompt_delete` | `GET /auto` · `GET /auto/passages/<id>/journal` · `PUT`/`DELETE /auto/pause` · `PUT`/`DELETE /auto/calendrier` · `PUT /auto/exclus` · `PUT /auto/rotation/<tache>` · `PUT /auto/jetons/<cible>` · `POST /auto/demandes` · `GET /auto/prompts` · `PUT`/`DELETE /auto/prompts/<nom>` | — (nuits, §3.12) |

Conventions de l'entrée web :
- corps de requête et de réponse en JSON (`Content-Type: application/json`) ; corps de requête ≤ 256 Kio
  (≤ 20 Mio pour `POST /projects`, qui peut porter une graine de 1 600 000 caractères échappés en JSON ;
  ≤ 1 Mio pour `PUT /auto/prompts/<nom>` ; ≤ 4 Mio pour `POST /relais/campaign`, qui peut porter une
  spécification ; ≤ 5 Mio pour `POST /hooks/github/<app>`) — au-delà : `400 invalid` (`labmcp/web.py`) ;
- **tout succès est un `200`** avec un objet JSON (jamais de tableau nu), sauf `POST /me/smtp` qui
  rend `201` (§3.8), `POST /auto/demandes` et `POST /relais/campaign` qui rendent `202` (§3.12, §3.11) ;
- `GET /mcp/healthz` → `{"ok": true}`, sans jeton (sonde de vie ; ne dit rien des scripts ni de
  Docker — `labmcp/web.py`, fonction `healthz`) ;
- toute erreur a le format du §2 ; un chemin qui n'existe pas rend un `404` sans corps JSON ;
- dates en ISO 8601 UTC (`2026-10-10T14:37:08Z`), sauf `deployed.at`, rendu tel que le lab
  l'enregistre (ISO 8601 avec décalage local).

---

## 2. Erreurs — un seul format (G2)

```json
{"error": "<code>", "detail": "<phrase en français, affichable telle quelle>", "…": "champs propres au code"}
```

`error` est stable et fait pour être testé ; `detail` est fait pour être affiché et peut être
reformulé. Entrée MCP : le même objet, en JSON, dans le texte de l'erreur d'outil
(`Error executing tool <outil>: {…}`).

| `error` | HTTP | Quand | Champs en plus |
|---|---|---|---|
| `unauthorized` | 401 | jeton absent, invalide, expiré, jeton d'identité | — |
| `forbidden` | 403 | jeton d'un autre client que celui de l'entrée ; jeton `lab-relais` d'un compte qui n'est pas le relais ; compte hors `developers` ou d'uid invalide ; action réservée au superutilisateur ; action interdite à un jeton d'espace ; création de projet par le relais ; signature de webhook invalide | — |
| `not_initialized` | 409 | compte éligible mais `me/init` pas encore fait | — |
| `not_found` | 404 | projet, job ou dev **inconnu, ou qui n'appartient pas à l'appelant** — volontairement indistinct | — |
| `invalid` | 400 | argument refusé (nom, sha, clé gérée par le lab, corps illisible, champ manquant, origine non GitHub…) | `reasons: [str]` parfois |
| `name_refused` | 400 | nom de projet refusé par les règles de nommage | `reasons: ["règle N : …"]` |
| `github_not_linked` | 409 | compte GitHub non relié dans oauth-hub | `connect_url` |
| `github_scope` | 409 | liaison GitHub sans la portée `repo` | `connect_url` parfois |
| `busy` | 423 | verrou de déploiement occupé (code 75 d'I4) sur une action synchrone — réessayer | — |
| `job_exists` | 409 | un job est déjà en file ou en cours pour ce projet (les jobs d'essai `preview` et `preview_e2e` ne comptent qu'entre eux, §3.9) | `job_id` |
| `no_preview` | 409 | parcours demandés alors que l'adresse d'essai ne montre pas ce projet : construire d'abord son essai (§3.9) | — |
| `no_workspace` | 409 | essai demandé pour un projet qui n'a pas de dossier de travail : ouvrir d'abord son espace | — |
| `queue_full` | 429 | 8 jobs en attente sur le lab | — |
| `workspace_limit` | 429 | `LAB_WS_MAX` espaces déjà ouverts | `open`, `max` |
| `pg_trust_enabled` | 409 | pgAdmin par dev refusé : PostgreSQL accepte encore le rôle d'administration sans mot de passe depuis les réseaux du lab | — |
| `pgadmin_limit` | 429 | `LAB_PG_MAX` pgAdmin déjà ouverts | `open`, `max` |
| `managed_key` | 403 | lecture de la valeur d'une variable gérée par le lab | — |
| `smtp_in_use` | 409 | suppression d'un profil SMTP rattaché à des projets | `projects: [str]` |
| `smtp_error` | 502 | l'email d'essai n'est pas parti ; `detail` = ce que le serveur SMTP a répondu, sans secret | — |
| `rate_limited` | 429 | plus d'un email d'essai en 30 s | `retry_after` (secondes) |
| `sql_error` | 400 | erreur rendue par PostgreSQL | `sqlstate` |
| `sql_timeout` | 400 | délai de la console SQL dépassé | — |
| `upstream` | 502 | oauth-hub, GitHub, PostgreSQL ou lab-runner injoignable ou en refus | `service` |
| `unavailable` | 503 | une pièce du lab manque (script, image, rôle de base non provisionné) | — |
| `failed` | 500 | l'opération était recevable et a échoué | — |
| `auto_unavailable` | 503 | `auto.sh` absent, en erreur ou illisible (§3.12) ; `detail` fixe | — |
| `paused` | 409 | demande de passage alors que les nuits sont en pause (§3.12) | — |
| `demande_en_cours` | 409 | une demande de nuit est déjà en attente ou en cours (§3.12) — distinct de `busy` | — |
| `conflict` | 409 | campagne du relais (§3.11) : relais suspendu, campagne déjà demandée ou en cours, aucune campagne à arrêter | `field` (`"suspended"` ou `"campaign"`) |

**Exception écrite par I9** : sur les trois routes du §3.7 (`/me/database-password`, `/me/pgadmin`),
`not_initialized` est rendu en **403** et non en 409 — le contrat le fixe ainsi pour ces routes.
Tester le champ `error`, pas le statut.

Un refus de `validate-app.sh` n'est **pas** une erreur HTTP : il arrive dans le résultat du job de
déploiement (`result.step = "validate"`, `result.reasons = ["[code] …"]`, §4).

---

## 3. Routes

`<app>` : nom du projet. Toute route `/projects/<app>…` exige que le projet existe **et**
appartienne à l'appelant (ou que l'appelant soit le superutilisateur) — sinon `404 not_found`.

**Délégué (chantier « relais », I3).** Un **délégué** d'un projet est un uid présent pour ce projet dans
`.delegations`, inscrit (`.devs`), différent du propriétaire, non superutilisateur, différent de
`essai` ; seuls les projets de `deploiement/` se délèguent ; **aucune délégation n'a d'effet pendant
une suspension** (§3.11). Sur un projet qui lui est délégué, un délégué peut appeler, par son jeton
Keycloak (web ou MCP), **et seulement** : `project`, `logs`, `env_list`, `run_tests`, `job`, `commits`,
`preview_deploy`, `preview_status`, `preview_stop`, `preview_e2e`, `workspace_open`, `workspace_close`,
`open_ticket` (`scope: "app"`). Toute autre opération sur ce projet (`deploy`, `env_get`, `env_set`,
`env_unset`, `sql`, `smtp_status`, `PUT …/smtp`, `PUT …/auto-deploy`…) rend `404 not_found` avec le
**même** `detail` qu'un projet inconnu ; un projet non délégué aussi. La délégation est relue à chaque
appel. Ses propres affaires (`create_app`, `check_name`, profils SMTP) restent ouvertes au délégué
comme à tout dev — **sauf pour un uid de `LAB_RELAIS_UIDS`** : `POST /projects` / `create_app` →
`403 forbidden` « Le relais ne crée pas de projet. » (contrôle par uid, quel que soit le client).
`GET /jobs/<id>` : un délégué voit les jobs qu'il a lancés tant que le projet lui est délégué.
Sauf `GET /me` et `POST /me/init`, toute route exige un dev initialisé : sinon `403 forbidden`
(compte non éligible) ou `409 not_initialized`. **Éligible se relit à chaque appel, dans le jeton** :
claim `groups` contenant `developers`, ou superutilisateur (`LAB_SUPERUSER`, jamais un groupe).
L'inscription (`.devs`) ne suffit pas : un inscrit **retiré de `developers`** est refusé (`403
forbidden`) dès son prochain jeton (constat sso-lab#45, chantier modal-ia). Un jeton d'espace
(`labws_`) reste admis tant que l'espace vit : son ouverture l'a exigé, il meurt avec l'espace.

### 3.1 Identité et initialisation (G3, G11)

#### `GET /me` ✅ — appelable par tout jeton `lab-admin` valide, avant comme après `init`
Paramètre : `?as=<uid>` (superutilisateur seulement ; sinon `403`).

```json
{
  "username": "hassan",            // preferred_username tel que Keycloak le donne
  "uid": "hassan",                 // = username s'il a la forme d'un uid du lab, sinon null
  "is_superuser": false,
  "eligible": true,                // peut devenir (ou est) un dev du lab
  "ineligible_reason": null,       // null | "invalid_uid" | "not_in_developers"
  "initialized": true,             // me/init a été fait (ligne .devs)
  "github_linked": true,           // true | false | null (inconnu : oauth-hub n'a pas répondu, ou vue ?as=)
  "github": {"account": "hassan-gh", "scope": "read:user,repo", "connect_url": "https://…/oauth-hub/providers?connect=github"},
                                   // ou {"error": "<pourquoi l'état est inconnu>"} ; null si non éligible
  "database": {"host": "postgres", "name": "dev_hassan", "user": "dev_hassan"},   // null tant que non initialisé
  "mcp_url": "https://<DOMAIN>/mcp",
  "oauth_hub_url": "https://<DOMAIN>/oauth-hub/",
  "workspace": {"open": false},    // ou la forme du §3.6 ; null tant que non initialisé
  "pgadmin": {"open": false},      // (v7) son pgAdmin est-il ouvert ? toujours présent
  "scope_app": null,               // nom du projet quand l'appelant est un jeton d'espace (entrée MCP)
  "viewed_as": null,               // l'uid regardé, quand ?as= est utilisé
  "remaining": [                   // ce qu'il reste à faire, dans l'ordre ; [] quand tout est prêt
    {"step": "init", "detail": "…"},
    {"step": "link_github", "url": "https://…", "detail": "…"}
  ]
}
```

Les quatre profils d'I6 :

| Profil | `uid` | `is_superuser` | `eligible` | `ineligible_reason` | `initialized` |
|---|---|---|---|---|---|
| superutilisateur (`sacha`) | `"sacha"` | `true` | `true` | `null` | selon `.devs` |
| dev (`hassan`) | `"hassan"` | `false` | `true` | `null` | `false` avant `init`, `true` après |
| admin non-dev (`e2e_member`) | `null` | `false` | `false` | `"invalid_uid"` | `false` |
| ni l'un ni l'autre (hors `developers`) | son uid | `false` | `false` | `"not_in_developers"` | `false` |
| inscrit puis retiré de `developers` | son uid | `false` | `false` | `"not_in_developers"` | `true` |

`eligible` est déduit du jeton (claim `groups` + forme de l'uid ; le superutilisateur l'est toujours) ; c'est `me/init` qui fait le
contrôle faisant foi dans l'annuaire. Le superutilisateur passe par `init` comme tout le monde.

#### `POST /me/init` ✅ (refus, rappel) · 🟡 (première inscription réelle) — **synchrone** (quelques secondes), idempotente, sans corps
Fait, dans l'ordre : contrôle du compte dans l'annuaire (`dev-enroll.sh --check`), inscription et
base (`dev-enroll.sh`), dossier de travail et maison. Rend l'objet de `GET /me` (avec
`initialized: true`) plus :

```json
"steps": [{"name": "enroll",  "done": true, "detail": "inscrit ; base dev_hassan provisionnée"},
          {"name": "workdir", "done": true, "detail": "dossier de travail et maison prêts"}]
```

L'« avancement visible » d'I6 se fait donc sans interrogation répétée : afficher un état d'attente
pendant l'appel, puis `steps` et `remaining`. Rappelée, elle rend `"detail": "déjà inscrit"`.
Erreurs : `403 forbidden` (uid invalide, hors `developers`, ou refus de l'annuaire — **rien n'est
créé**), `423 busy`, `503 unavailable` (dossier de travail inaccessible), `500 failed`.

#### `GET /groups` ✅ — route nouvelle (G9)
```json
{"groups": [{"name": "developers", "label": "Developers"}, {"name": "famille", "label": "Famille"}]}
```
Source : les groupes déclarés dans `sso-lab/ldap/init.ldif` (le fichier que `add-user.sh` tient à
jour) — pas l'API d'administration de Keycloak, dont le moteur n'utilise aucun identifiant.
L'annuaire ne porte pas de libellé : `label` est le nom mis en forme. `POST /projects` refuse un
groupe absent de cette liste.

#### `GET /devs` ✅ — superutilisateur (`403` sinon)
```json
{"devs": [{"uid": "hassan", "is_superuser": false, "projects": 2, "workspace": {"open": false}}]}
```
`?as=<uid>` vaut pour `GET /me`, `GET /projects` et `GET /me/smtp` (lecture, §3.8), et nulle part
ailleurs : le superutilisateur atteint déjà directement tout `/projects/<app>…`.

### 3.2 Projets (G4, G5, G9)

#### `GET /projects` ✅ — `?as=<uid>` (superutilisateur)
Un dev voit ses projets **et** (relais, I3) ceux qui lui sont délégués. Le superutilisateur voit
**tous** les projets du lab sans `?as=`, ceux d'un dev (et ses délégations) avec.

```json
{"count": 1, "projects": [{
  "name": "mon-app",
  "owner": "hassan",
  "access": "owner",           // (relais) "owner" : à l'appelant · "delegate" : délégué à l'appelant · "superuser" : vu par le superutilisateur, à un autre
  "kind": "application",       // (v10) "application" | "outil"
  "showcased": true,           // (v11) figure dans la vitrine publique (.app-descriptions, ligne non commentée)
  "description": "Suivi de capteurs LoRa : relevés, mesures…",   // (v11) sa description de vitrine, ou null
  "tests": {"cloisonnement": {"verdict": "ok", "at": "2026-10-11T10:20:00Z",          // (v11)
            "cases": [{"title": "non-membre : refusé au premier login", "status": "PASSED"}]}},
  "repo_url": "https://github.com/hassan-gh/mon-app.git",      // null si le projet n'a pas de dépôt enregistré
  "urls": {"app": "https://<DOMAIN>/mon-app/", "api": "https://<DOMAIN>/mon-app-api/"},   // chemins LUS dans les labels caddy.handle_path (comme la page 404) ; null si l'app n'en sert pas
          // convention du lab : app = interface (ou l'API seule pour un projet « django ») ;
          // api = null sans frontend ; les deux null sans port. Une app historique peut servir un autre chemin.
  "ports": {"backend": 8102, "frontend": 4216},                 // entiers ou null
  "state": "running",          // "running" | "partial" | "stopped" | "never_deployed" | "unknown"
  "deployed": {"sha": "6d7b9d5d…", "at": "2026-10-10T16:40:12+02:00",
               "tests": {"backend": "ok", "cloisonnement": "non-lancé"}},   // null si jamais déployé avec succès
  "workspace": {"open": false},// true si l'espace du propriétaire est ouvert SUR CE projet — pour un délégué : SON espace (ws-<délégué>)
  "github": {"status": "behind", "head": "4d63a070…", "behind": 2, "checked_at": "2026-10-11T08:12:47Z"}   // (v8)
}]}
```

- `state` : `running` = tous les conteneurs tournent ; `partial` = une partie ; `stopped` = aucun
  alors qu'il y a eu un déploiement ; `never_deployed` ; `unknown` = l'état n'a pas pu être lu.
- `deployed.tests.*` : `"ok" | "ko" | "absent" | "non-lancé"` (verdicts d'I4) ; `tests` peut être
  `null` pour un déploiement antérieur à l'enregistrement.

**`tests.cloisonnement` (v11) — dernier test de cloisonnement connu du moteur**, quelle qu'en soit
l'origine : bouton ou outil `run_tests`, « tout lancer », ou déploiement (le plus récent l'emporte).
- `verdict` : `"ok"` (tous les cas passés) | `"ko"` (au moins un cas en échec) | `"absent"` (aucun test
  trouvé — **jamais un succès**) | `"non-lancé"` (aucun lancement connu) ;
- `at` : date UTC du lancement, `null` si `non-lancé` ;
- `cases` : `[{"title", "status"}]`, `status` = `"PASSED" | "FAILED" | "ERROR"` ; `[]` quand le verdict
  vient d'un déploiement (qui n'enregistre que le verdict), ou qu'il n'y a pas de cas.
`deployed.tests` reste ce que le dernier déploiement a enregistré ; ce champ-ci est celui à afficher.

**`showcased`, `description` (v11) — vitrine publique.** Lus dans `.app-descriptions` à la racine :
une ligne non commentée `dossier | nom | description` = en vitrine. `description` est `null` hors
vitrine.

**`kind` (v10) — nature du projet.** `"application"` si son dossier est dans `deploiement/`, `"outil"`
s'il est à la racine du dépôt (services du cadriciel : `lab-admin`, `storage`, `oauth-hub`,
`app-builder`, `lab-mcp`). C'est l'emplacement réel qui décide, pas une liste de noms. Présent dans
`GET /projects`, `GET /projects/<app>` et les outils `list_apps` / `status`.

**`github` (v8) — écart entre GitHub et ce qui tourne.** Paramètre `?refresh=1` sur `GET /projects`
et `GET /projects/<app>`. Même champ dans l'outil MCP `status` (et `list_apps`).

| `status` | Sens | `head` | `behind` |
|---|---|---|---|
| `up_to_date` | la version en service est la tête de la branche par défaut | sha | `0` |
| `behind` | des commits poussés ne sont pas encore déployés | sha | entier ≥ 1 |
| `not_deployed` | rien n'est en service | sha | `null` |
| `unknown` | en service, mais la version déployée est inconnue (app historique jamais redéployée par le moteur) ou n'est plus dans l'historique — **ou pas encore vérifié** (`checked_at: null`) | sha ou `null` | `null` |
| `unreachable` | GitHub n'a pas répondu, ou le lab n'a pas le droit de lire le dépôt | `null` | `null` |
| `no_repo` | le projet n'a pas d'origine GitHub | `null` | `null` |

- `head` : SHA complet de la tête de la branche par défaut de GitHub ; `checked_at` : date (UTC) de la
  dernière vérification, `null` tant qu'il n'y en a pas eu (et toujours `null` pour `no_repo`).
- **La valeur vient d'un cache** : la requête n'appelle jamais GitHub et n'attend rien. Une
  vérification part en arrière-plan quand la valeur a plus de 5 minutes, après chaque déploiement, et
  à la réception d'un webhook `push` signé. Deux vérifications au plus tournent à la fois sur le lab.
- `?refresh=1` demande une vérification (au plus une toutes les 20 s par projet) et **rend aussitôt
  ce qui est connu** : relire la route quelques secondes plus tard (une vérification prend 1 à 15 s ;
  compter une minute ou deux pour une liste de vingt projets, cache vide).
- Le cache est en mémoire : après un redémarrage du moteur, tout est `unknown` / `checked_at: null`
  jusqu'à la première lecture.

#### `GET /projects/<app>` ✅ — l'élément ci-dessus, plus :
```json
"services": [{"service": "backend", "state": "running", "health": "", "image": "mon-app-backend"}],
            // un objet par conteneur, arrêtés compris ; health : "" | "healthy" | "unhealthy" | "starting"
"database": {"host": "postgres", "name": "dev_hassan", "user": "dev_hassan", "schema": "mon_app"},
            // null pour une app historique encore dans la base partagée : pas de console SQL (503 unavailable)
"auto_deploy": {"enabled": false, "available": true},   // available : le webhook existe côté GitHub
"smtp": {"profile": "8cafc7c2", "label": "Gmail perso", "stale": false},
            // (v9) profil SMTP rattaché ; {"profile": null, "label": null, "stale": false} s'il n'y en a pas.
            // stale : quelque chose tourne, et avec une ancienne version du profil (§3.8)
"mcp_url": "https://<DOMAIN>/mcp"
```
La branche par défaut n'est pas ici (elle demande GitHub) : elle est rendue par `…/commits`.
Les noms de `services[].service` sont les valeurs acceptées par `…/logs?service=`.

#### `POST /projects/check-name` ✅ — `{"name": "mon-app"}`
```json
{"ok": false, "reasons": ["règle 6 : le chemin Caddy /lora est déjà servi (par analyse-lora)"]}
```
Toujours `200` : un nom refusé n'est pas une erreur. Utilisable à chaque frappe (lecture seule).

#### `POST /projects` ✅ (refus, retour arrière) · 🟡 (création menée à son terme : demande le vrai GitHub)
```json
{"name": "mon-app", "type": "django-angular", "visibility": "private", "required_groups": ["developers"]}
```
- `type` : `"django"` (API seule) | `"django-angular"` | `"angular"` ;
- `visibility` : `"private"` (défaut) | `"public"` ;
- `required_groups` : **liste** non vide de noms pris dans `GET /groups`.

Réponse : `{"job_id", "kind": "create", "app", "state": "queued", "jobs_ahead": 0}` — suivre le job.
Erreurs immédiates : `400 invalid`, `400 name_refused`, `409 github_not_linked`, `409 github_scope`,
`502 upstream`, `409 job_exists`, `429 queue_full`.

##### Champ facultatif `seed` ✅ — graine d'une spécification (chantier « app-builder-lab », I2)
```json
{"name": "gestion-stock", "type": "django-angular", "visibility": "private",
 "required_groups": ["developers"],
 "seed": {"lots_md": "## Lot 2 — Modèles de données   ·   statut : à faire\n**Objectif :** …\n",
          "cahier_des_charges_md": "# Cahier des charges — Gestion de stock\n…"}}
```
Absent (ou `null`) : **comportement strictement inchangé**. Présent : après `new-app.sh` et avant
`app-register.sh` — donc **dans le premier commit** — le moteur
1. garde de `FEUILLE_DE_ROUTE.md` tout ce qui précède la première ligne commençant par
   `## Lot 2 — ` (en-tête, « Commande de test », Lot 1 du gabarit du lab) et remplace le reste par
   `lots_md`, tel quel ;
2. écrit `CAHIER_DES_CHARGES.md` à la racine du projet avec `cahier_des_charges_md`, tel quel.

Les deux noms de fichier sont fixes : aucun chemin ne vient de l'appelant. La réponse, le job et son
résultat ont la même forme qu'une création sans graine ; seule l'étape `seed` s'ajoute au journal.

**Validation** — refus immédiat `400 invalid` avec `reasons`, **avant toute création** (ni script, ni
appel à oauth-hub ou GitHub, ni job) ; la chaîne la refait sous le verrou :

| Règle | Exemple de `reasons[]` |
|---|---|
| `seed` est un objet ; seules clés admises : `lots_md`, `cahier_des_charges_md` | `seed : 1 clé(s) non admise(s) — seules « lots_md » et « cahier_des_charges_md » le sont` |
| les deux clés sont obligatoires, chaînes non vides | `seed.lots_md : champ manquant` · `seed.cahier_des_charges_md : une chaîne non vide est attendue` |
| ni octet nul, ni retour chariot (`\r`) | `seed.lots_md : retour chariot (\r) interdit — fins de ligne « \n » seulement` |
| `lots_md` ≤ 800 000 caractères, `cahier_des_charges_md` ≤ 800 000 (points de code Unicode) | `seed.lots_md : 800001 caractères, 800000 au plus` |
| texte encodable en UTF-8 (pas de demi-codet isolé `\ud800`…) — sans quoi le fichier ne s'écrit pas | `seed.cahier_des_charges_md : texte non encodable en UTF-8 (demi-codet isolé)` |
| dans `lots_md`, **toute** ligne commençant par `#` est un titre de lot `^## Lot ([0-9]+) — .+·[[:space:]]*statut : à faire[[:space:]]*$` | `seed.lots_md, ligne 9 : une ligne commençant par « # » doit être un titre de lot « ## Lot <N> — <titre>   ·   statut : à faire » (aucun autre titre, aucun autre statut)` |
| la première ligne non vide de `lots_md` est un titre de lot | `seed.lots_md, ligne 1 : la première ligne non vide doit être un titre de lot « ## Lot 2 — <titre>   ·   statut : à faire »` |
| les numéros se suivent à partir de 2 | `seed.lots_md, ligne 9 : le lot attendu ici est le Lot 3 (numéros qui se suivent à partir de 2)` |
| au moins un lot, au plus 40 | `seed.lots_md : aucun lot — …` · `seed.lots_md : 41 lots, 40 au plus` |
| dans `cahier_des_charges_md`, aucune contrainte de structure | — |

Précisions (toutes dans `labmcp/seed.py`) :
- les lignes de `lots_md` se coupent sur `\n` **seul**, comme `grep` et `awk` dans
  `validate-app.sh` et `app-test.sh` ; une ligne « vide » est une ligne sans autre caractère que
  des espaces et tabulations ; un `#` qui n'ouvre pas la ligne (`voir le ticket #12`, titre en
  retrait) n'est pas un titre ;
- un numéro s'écrit en chiffres ASCII ; des zéros de tête sont admis (`Lot 02` vaut `Lot 2`) ;
- `detail` vaut toujours « seed : graine refusée — rien n'a été créé. » ; `reasons` ne cite jamais le
  contenu de la graine (champ, numéro de ligne, nombre seulement), au plus 20 raisons de ligne
  suivies d'un décompte ;
- le contenu de la graine n'est jamais dans un argument de ligne de commande, une variable
  d'environnement, le journal d'un job ni le journal d'audit : il va du serveur à la chaîne par un
  fichier temporaire `0600` du conteneur du moteur, supprimé dès sa lecture ;
- le moteur n'appelle pas App Builder et ne garde aucun lien entre un projet et une spécification.

Échecs en cours de job, propres à la graine (forme du §4, `create`) :

| `result.step` | Sens | Retour arrière |
|---|---|---|
| `arguments` | graine illisible ou non recevable à la revalidation sous le verrou | rien n'avait été créé |
| `seed` | `FEUILLE_DE_ROUTE.md` du projet scaffoldé n'a aucune ligne `## Lot 2 — ` (gabarit du lab modifié), ou un des deux fichiers n'est pas un fichier ordinaire | complet : dossier, registre, schéma, dépôt GitHub — comme tout autre échec de la chaîne |

### 3.3 Déploiement (G1, G6)

#### `POST /projects/<app>/deploy` ✅ — `{"sha": "6d7b9d5"}` ou `{}` (tête de la branche par défaut)
`sha` : 7 à 40 hexadécimaux. Réponse : `{"job_id", "kind": "deploy", "app", "state", "jobs_ahead"}`.
Aucun compte GitHub n'est demandé : le lab lit le dépôt avec la clé de déploiement du projet.
Erreurs : `400 invalid`, `409 job_exists`, `429 queue_full`.

#### `GET /projects/<app>/commits` 🟡 (seul le refus « origine non GitHub » a été éprouvé) — les 20 derniers commits de la branche par défaut
```json
{"app": "mon-app", "repository": "hassan-gh/mon-app", "branch": "main",
 "commits": [{"sha": "6d7b9d5d…", "message": "feat: première page", "author": "Hassan",
              "date": "2026-10-10T12:00:00Z", "deployed": true}]}
```
`message` = première ligne. `deployed` = c'est le commit en service. Lus sur GitHub avec le compte
de l'appelant : `409 github_not_linked` s'il n'est pas relié, `400 invalid`/`502 upstream` si
l'origine n'est pas un dépôt GitHub lisible.

### 3.4 Journaux, variables, base (G7, G8, G13)

#### `GET /projects/<app>/logs?service=&tail=` ✅
`tail` : 1 à 2000 lignes **par conteneur** (défaut 200). `service` : facultatif, un des
`services[].service` du détail ; absent = tous.
```json
{"app": "mon-app", "service": null, "tail": 200, "truncated": false,
 "lines": ["backend | Applying auth.0001_initial... OK"]}       // chaque ligne préfixée « <service> | »
```
`truncated` : plus de 4000 lignes au total, seules les dernières sont rendues. Projet non déployé :
`500 failed` avec le message du lab (« aucun conteneur… »).

#### `GET /projects/<app>/env` ✅ — (v11) **plus aucune valeur, pour personne**
```json
{"app": "mon-app", "variables": [{"key": "DB_PASSWORD", "managed": true,  "has_value": true},
                                 {"key": "MA_CLE_API",  "managed": false, "has_value": true},
                                 {"key": "EMAIL_HOST",  "managed": false, "has_value": false}]}
```
`managed: true` = clé gérée par le lab : elle ne se lit ni ne se modifie. `has_value` : la variable
n'est pas vide. Visible par le propriétaire et par le superutilisateur.

#### `GET /projects/<app>/env/<CLÉ>` ✅ — (v11) → `{"app", "key", "value": "…"}`
- **Propriétaire du projet seulement** : `403 forbidden` pour le superutilisateur sur le projet d'un
  autre. Clé gérée → `403 managed_key`. Clé absente → `404 not_found`. Clé mal formée → `400 invalid`.
- En-tête `Cache-Control: no-store`, succès comme erreur. L'appel est journalisé sans la valeur.
- `value` est rendue telle qu'elle est écrite dans le `.env` (guillemets éventuels compris).
- Outil MCP `env_get(app, key)` : même réponse ; autorisé au jeton d'espace sur le projet ouvert.

#### `PUT /projects/<app>/env/<CLÉ>` ✅ — `{"value": "…"}` → `{"app", "key", "set": true, "effective": "next_deploy"}`
#### `DELETE /projects/<app>/env/<CLÉ>` ✅ → `{"app", "key", "unset": true, "effective": "next_deploy"}`
`<CLÉ>` : `^[A-Z][A-Z0-9_]{0,63}$` ; valeur sur une ligne, ≤ 4096 caractères. Une clé gérée, une clé
ou une valeur mal formée : `400 invalid`. `423 busy` si un déploiement est en cours. La modification
prend effet au prochain déploiement.

#### `POST /projects/<app>/sql` ✅ — `{"query": "select …"}`
```json
{"columns": ["id", "nom"], "rows": [[1, "a"], [2, "b"]], "truncated": false,
 "row_count": 2, "status": "SELECT 2",
 "database": "dev_hassan", "role": "dev_hassan", "schema": "mon_app"}
```
- exécutée avec le rôle `dev_<propriétaire>`, dans sa base, `search_path = <schéma du projet>, public` ;
- **500 lignes** au plus (`truncated: true` au-delà), **10 s** au plus, requête ≤ 100 000 caractères ;
- une instruction sans résultat rend `columns: []`, `rows: []`, `row_count` = lignes touchées ;
- cellules : nombres, booléens, `null`, objets/tableaux JSON tels quels ; dates en ISO ; `numeric`
  en chaîne ; binaire en `\x…` ; texte tronqué à 10 000 caractères.

Erreurs : `400 sql_error` `{"detail": "<message primaire rendu par PostgreSQL pour la requête>",
"sqlstate": "42501"}` — sans message du serveur (connexion perdue…), `detail` est une phrase fixe ;
`400 sql_timeout`, `400 invalid` (requête vide), `503 unavailable` (le projet n'a pas de base par
développeur — cas des apps historiques avant leur bascule), `502 upstream` (`service: "postgres"`,
`detail` fixe « Connexion à la base <base> impossible. », `sqlstate` si le serveur en a rendu un).
**Jamais le texte d'une exception psycopg** : il nomme l'hôte et l'adresse interne du serveur.

### 3.5 Tests, tickets, déploiement automatique (G10)

#### `POST /projects/<app>/tests` ✅ — sans corps → `{"job_id", "kind": "tests", …}`
Lance le test de cloisonnement (navigateur réel). Résultat dans le job, §4.
Le moteur est le seul lanceur : si le runner est déjà occupé (un seul test à la fois sur le lab), le
job attend jusqu'à 10 minutes au lieu d'échouer. Le résultat est gardé et rendu dans
`tests.cloisonnement` du projet (§3.2).

#### `POST /tests/run-all` ✅ — (v11) superutilisateur (`403` sinon), sans corps
```json
{"job_id": "ce6a363cc3eb2740", "kind": "tests_all", "apps": ["oauth-hub", "storage"]}
```
`apps` : les projets qui ont un spec (`frontend/e2e/cloisonnement.spec.ts`), dans l'ordre où ils
seront joués, **l'un après l'autre**. Un seul lancement à la fois : `409 job_exists` sinon.
Résultat du job (§4) :
```json
{"ok": true, "step": "done",
 "results": [{"app": "oauth-hub", "verdict": "ok", "cases": [{"title": "…", "status": "PASSED"}]}]}
```
`verdict` par app : `ok` | `ko` | `absent` | `non-lancé` (le runner n'a pas pu jouer ce test — la
raison est dans `log`). `ok: true` seulement si **tous** sont `ok`. Dans `GET /jobs/<id>`, `app` vaut
`""` et `step` nomme le projet en cours.

#### `POST /projects/<app>/tickets` ✅ (contre un double de GitHub) — `{"title", "body", "scope"}`
`scope` : `"app"` (défaut — dépôt du projet) | `"lab"` (dépôt du lab ; `<app>` sert de contexte).
```json
{"repository": "hassan-gh/mon-app", "number": 7, "url": "https://github.com/hassan-gh/mon-app/issues/7"}
```
Erreurs : `400 invalid` (titre vide ou > 256, corps > 60 000, origine non GitHub),
`409 github_not_linked`, `502 upstream`.

#### `PUT /projects/<app>/auto-deploy` ✅ — `{"enabled": true}` → `{"app", "enabled": true, "available": true}`
Désactivé par défaut. Le webhook GitHub est créé à la création du projet ; pour un projet qui n'en
a pas, l'activation le crée avec le compte GitHub de l'appelant (`409 github_not_linked` possible).
La valeur courante se lit dans `GET /projects/<app>` (`auto_deploy.enabled`). Si `available` est
`false` et que l'origine du projet n'est pas un dépôt GitHub : `400 invalid`.

#### `POST /hooks/github/<app>` ✅ — appelée par GitHub, pas par lab-admin
Authentifiée par `X-Hub-Signature-256` (HMAC du projet) : `403 forbidden` sinon. Rend
`{"ok": true, "deployed": true, "job_id"}` ou `{"ok": true, "deployed": false, "ignored": "ping" |
"event" | "disabled" | "branch" | "job_exists" | "queue_full"}`. Seul un `push` sur la branche par
défaut déploie, et toujours la tête de cette branche.

### 3.6 Espace de travail (G12)

#### `POST /projects/<app>/workspace` ✅ (image `lab-workspace` réelle, passerelle jetable) — corps facultatif `{"target"}`

Ouvre l'espace de travail du projet (ou le rejoint) et rend l'URL de **ce qu'on veut y voir** :

| `target` (corps JSON) | Ce que l'URL ouvre | `url` rendue |
|---|---|---|
| absent, `""`, `null`, ou **aucun corps** → `"editor"` | l'éditeur (VS Code) — comportement d'origine, inchangé | `https://<DOMAIN>/ws/<uid>/?ticket=…` |
| `"conversation"` (v3) | VS Code en disposition « conversation » : la conversation Claude (extension d'Anthropic) seule | `https://<DOMAIN>/ws/<uid>/?workspace=/tmp/lab-ws/conversation.code-workspace&ticket=…` |
| `"chat-vibe"` | l'écran de conversation, assistant Mistral Vibe | `https://<DOMAIN>/ws/<uid>/_chat/?agent=vibe&ticket=…` |

Toute autre valeur (autre chaîne, nombre, liste… ; la casse compte) : `400 invalid` avec
`"field": "target"` — rien n'est lancé. Les champs inconnus du corps sont ignorés. **`"chat-claude"`
n'existe plus** (contrat claude-code-app-builder v3) : elle rend ce `400`.

`/tmp/lab-ws/conversation.code-workspace` (`CONV`) est le fichier d'espace VS Code que l'image écrit à
chaque démarrage, dans les deux modes (hors maison, hors dépôt) ; le moteur ne fait que le nommer.
Dans l'URL, le `/` de sa valeur n'est pas échappé ; après l'échange du ticket, la passerelle renvoie
vers `/ws/<uid>/?workspace=%2Ftmp%2Flab-ws%2Fconversation.code-workspace` (même valeur, échappée).

Réponse — **la même forme pour les trois cibles** ; seule `url` change, et `target` dit la valeur
retenue :
```json
{"url": "https://<DOMAIN>/ws/hassan/_chat/?agent=vibe&ticket=…",   // à ouvrir dans un nouvel onglet, dans la minute
 "uid": "hassan", "app": "mon-app",
 "target": "chat-vibe",           // "editor" | "conversation" | "chat-vibe"
 "reused": false,                 // true : l'espace était déjà ouvert sur ce projet
 "ticket_expires_in": 60,
 "workspace": {"open": true, "mode": "projet", "app": "mon-app", "opened_by": "hassan", "opened_at": "…",
               "last_activity": "…", "github_token": true, "git_identity": true}}
```
- **`url` est à utiliser telle quelle** (ne pas la recomposer) : elle porte un ticket **à usage
  unique** valable 60 s, que la première requête échange contre un cookie limité à `/ws/<uid>/`
  (12 h au plus) avant de renvoyer (302) vers la même adresse sans le ticket — `agent` et `workspace`
  conservés : `/ws/<uid>/_chat/?agent=vibe`, `/ws/<uid>/?workspace=%2Ftmp%2Flab-ws%2Fconversation.code-workspace`. Pour rouvrir l'onglet plus tard : rappeler cette route.
- **Un seul espace par dev, partagé par les trois cibles** : même conteneur, même session. Ouvrir une
  conversation ne ferme pas l'éditeur et inversement (`reused: true`) ; le cookie obtenu par l'une
  vaut pour l'autre. Si l'espace est ouvert sur **un autre** projet, il est fermé puis rouvert sur
  celui-ci, quelle que soit la cible (rien n'est perdu, tout est sur disque) — une conversation en
  cours sur l'autre projet est donc coupée, comme l'éditeur l'était déjà.
- **Mêmes contrôles pour les trois cibles** : `target` ne change ni qui peut ouvrir, ni ce que le
  ticket permet. Le superutilisateur peut ouvrir la conversation d'un autre dev comme son éditeur.
- La réponse n'arrive qu'une fois **la cible demandée** prête : l'éditeur (≈ 20 s mesurés au premier
  démarrage) pour `editor` et `conversation`, ou le service de conversation (`/healthz`) pour `chat-vibe`. 25 s au plus d'attente dans les deux cas ;
  passé ce délai l'URL est rendue quand même (`200`) et peut donner un `502` bref. **Cas à connaître :**
  un espace dont l'image n'a pas le service de conversation (ouvert avant la mise à jour de l'image)
  répond à `chat-vibe` au bout de 25 s, et son URL donne `502` — fermer l'espace
  (`DELETE …/workspace`) puis le rouvrir. Prévoir côté client un délai d'au moins 60 s, comme pour
  l'éditeur.
- `workspace.github_token: false` : espace ouvert par le superutilisateur sur le projet d'un autre —
  aucun jeton GitHub n'y est injecté (`git push` n'y est pas préconfiguré).
- `workspace.git_identity` : l'auteur des commits est préréglé (nom du compte GitHub du propriétaire,
  adresse `<id>+<login>@users.noreply.github.com`). `false` quand il n'y a pas de jeton GitHub du
  propriétaire à l'ouverture (cas ci-dessus) : `git commit` demandera alors une identité.

Erreurs — **les mêmes pour les trois cibles** : `400 invalid` (`field: "target"`, ou corps JSON
illisible), `404 not_found` (projet inconnu ou d'un autre), `403 forbidden`, `409 not_initialized`,
`429 workspace_limit` `{"open": 3, "max": 3}`, `409 github_not_linked` (le propriétaire doit avoir
relié GitHub pour ouvrir son espace), `423 busy`, `503 unavailable` (image ou passerelle absente),
`502 upstream`, `500 failed`.

Pas d'outil MCP correspondant (ni pour l'éditeur, ni pour la conversation).

**Ouvert par un délégué (chantier « relais », I4)** ✅ (moteur seul, Docker remplacé par un double) —
l'espace est indexé par **celui qui travaille** : un délégué ouvre **`ws-<délégué>`**, jamais l'espace
du propriétaire (qui n'est pas touché, même s'il est ouvert). Clone : `work-clone.sh <délégué> <app>` →
`<LAB_WORK_DIR>/<délégué>/<app>` ; maison `<LAB_WORK_DIR>/<délégué>/.home` ; `GH_TOKEN` = le jeton
GitHub **du délégué** (oauth-hub, avec son jeton Keycloak) ; identité git de **son** compte GitHub ;
`LAB_UID=<délégué>` ; étiquette Docker supplémentaire `lab.ws.delegated=1`. Réponse : la forme
ci-dessus, `uid` = le délégué (le champ `uid` est **l'uid de l'espace**, pour tous). Propriétaire et
superutilisateur : inchangés (`uid` = le propriétaire). L'espace d'un délégué est fermé dès que sa
délégation est retirée par `DELETE /delegations/…` ou que le relais est suspendu (§3.11) ; et, même
retirée à la main, la passerelle n'y laisse plus entrer personne et son jeton d'espace est refusé
(`401`). Le moteur ne met jamais le clone à jour : c'est l'agent qui fait `git fetch` / `git switch`
dans l'espace. `DELETE /projects/<app>/workspace` par un délégué ferme **son** espace.

#### `DELETE /projects/<app>/workspace` ✅ → `{"app", "closed": true}`
`closed: false` si l'espace n'était pas ouvert sur ce projet. Fermer l'espace ferme l'éditeur **et**
les conversations (c'est le même conteneur). Un espace se ferme aussi seul après `LAB_WS_IDLE_MIN`
(30) minutes sans activité. Compte comme activité : une requête du dev passée par la passerelle,
une fenêtre de l'éditeur connectée, ou une conversation où quelque chose se passe (message, tour
d'assistant en cours — lu dans `GET /activity` du service de conversation), ou (relais, I4bis) une
session d'agent — date de modification de `<maison>/.lab/agent-activity`, touché par l'orchestrateur
du relais toutes les 60 s (vaut pour tout espace). Comme pour les autres signes, une date au-delà de
l'horloge (+ 5 s) est **ignorée**. Un onglet de conversation simplement resté ouvert ne garde pas
l'espace.

Dans `GET /me` et `GET /devs`, `workspace` est `{"open": false}` ou l'objet `workspace` ci-dessus ;
dans `GET /projects` et `GET /projects/<app>`, c'est `{"open": bool}` pour **ce** projet (donc `false`
quand l'espace du propriétaire est en conception). `DELETE /projects/<app>/workspace` ne ferme jamais
un espace en conception (`closed: false`).

#### L'objet `workspace` — champ `mode` (claude-code-app-builder v3) ✅
Quand `open` vaut `true`, il porte **`"mode": "projet" | "conception"`** :
```json
{"open": true, "mode": "projet", "app": "mon-app", "opened_by": "…", "opened_at": "…", "last_activity": "…",
 "github_token": true, "git_identity": true}
{"open": true, "mode": "conception", "app": null, "spec_id": 12, "opened_by": "…", "opened_at": "…",
 "last_activity": "…", "github_token": false, "git_identity": false}
```
En projet, pas de `spec_id`. `{"open": false}` est inchangé. Un `mode` absent (moteur antérieur) se lit
`projet`.

#### `POST /design/workspace` ✅ (moteur seul, et conteneur Docker réel jetable) — `{"spec_id": <entier ≥ 1>}`
Ouvre l'espace **de l'appelant** en mode conception (chantier claude-code-app-builder, I1) : un VS Code
sans projet, d'où l'on parle à Claude (extension d'Anthropic) relié à une spécification d'App Builder.
- Appelant : dev **inscrit** ; le superutilisateur aussi, **pour lui-même seulement** (aucun `as`, les
  champs inconnus du corps sont ignorés).
- `spec_id` n'est qu'une **étiquette** : le moteur ne l'a jamais vérifié auprès d'App Builder (il ne
  l'appelle jamais). L'accès à la spec est porté par le jeton `abt_` que le navigateur du titulaire
  remet ensuite à l'espace — ni lab-admin ni le moteur ne le voient.
- Espace ouvert sur un projet, ou en conception sur une autre spec : **fermé puis rouvert** (ce qui
  n'est pas enregistré dans l'éditeur est perdu). Déjà en conception sur la **même** spec : réutilisé,
  avec un nouveau ticket.
- Aucun jeton GitHub ni jeton du moteur n'y est remis : jamais `github_not_linked`, jamais d'appel à
  oauth-hub, ni à `work-clone.sh`.

Réponse **200** :
```json
{"url": "https://<DOMAIN>/ws/<uid>/?workspace=/tmp/lab-ws/conversation.code-workspace&ticket=…",
 "target": "conversation",
 "workspace": {"open": true, "mode": "conception", "app": null, "spec_id": 12, "opened_by": "<uid>",
               "opened_at": "…", "last_activity": "…", "github_token": false, "git_identity": false}}
```
`url` s'utilise comme celle du §3.6 (ticket à usage unique, 60 s ; `workspace` conservé à l'échange).
La réponse n'arrive qu'une fois **l'éditeur puis le service `:8090`** prêts (`/healthz` ; le second est
le récepteur du jeton d'App Builder), dans **une** limite commune de 25 s ; passé ce délai l'URL est
rendue quand même. Prévoir côté client au moins 90 s.

Erreurs : `400 invalid` avec `"field": "spec_id"` (absent, `null`, non entier — chaîne, flottant, même
`12.0` —, booléen, < 1, ou > 2^63−1, plus grand qu'un identifiant PostgreSQL) ; `400 invalid` sans
`field` pour un corps JSON illisible ; `401` ; `403 forbidden` (hors `developers`, ou jeton d'espace) ;
`409 not_initialized` ; `429 workspace_limit` `{"open", "max"}` ; `503 unavailable` (passerelle
absente) ; `500 failed` (réseau ou conteneur impossible à créer). `423 busy` et `502 upstream` font
partie de la liste commune mais ne se produisent pas ici (ni verrou de déploiement, ni service amont).

Le **conteneur** (même nom `ws-<uid>`, même réseau, même enfermement, mêmes limites, même pare-feu,
même `--add-host` qu'en projet) :
- étiquettes `lab.ws=<préfixe>`, `lab.ws.mode=conception`, `lab.ws.spec=<id>` — pas de `lab.ws.app` ;
- montages, **exactement** : la maison → `/home/coder` ; `--tmpfs /work/conception`
  (`uid=1000,gid=1000,mode=0755`, 64 Mo, exécution permise) ; `--tmpfs /run/lab-conception`
  (`uid=1000,gid=1000,mode=0700`, 1 Mo, `noexec`) ; `--tmpfs /run/lab-modal` (0700, 64 ko, `noexec` —
  clé Modal remise par le navigateur, posé aussi en mode projet, chantier modal-ia) — 1000:1000 est
  `coder` (`workspace/Dockerfile`) ;
- environnement, **exactement** : `LAB_UID`, `LAB_WS_MODE=conception`, `LAB_DESIGN_SPEC_ID=<id>`,
  `LAB_APP_BUILDER_MCP_URL=https://<DOMAIN>/app-builder-api/api/mcp/`. Ni `LAB_MCP_TOKEN`, ni
  `LAB_MCP_URL`, ni `GH_TOKEN`, ni `LAB_APP`, ni identité git.
Inactivité : règle des espaces (ci-dessus).

Pas d'outil MCP correspondant ; un jeton d'espace est refusé (`403`).

#### `DELETE /design/workspace` ✅ → `{"closed": true}` | `{"closed": false}`
`true` si l'espace de l'appelant était en conception (il est fermé) ; `false` sinon. **Ne ferme jamais
un espace ouvert sur un projet.**

#### Redémarrage du moteur et conception (question ouverte du contrat, tranchée)
Au démarrage, `reconcile()` **ferme** tout espace d'une vie précédente du moteur, en conception comme
en projet (filtre `lab.ws=<préfixe>`, qui porte les deux modes). Il aurait pu être repris d'après ses
étiquettes — il n'a pas de jeton du moteur — mais ses sessions (cookies) et la sonde de santé sont en
mémoire, donc mortes : il faut de toute façon repasser par lab-admin. Fermer tient aussi la règle « un
jeton `abt_` par vie de conteneur » sans exception (le jeton, en tmpfs, part avec le conteneur) et ne
laisse aucun conteneur tourner hors de la surveillance d'inactivité.

#### `GET /ws-auth` ✅ — appelée par la passerelle (espaces **et** pgAdmin), pas par lab-admin
`200` (laisser passer), `302` + `Set-Cookie` (ticket échangé), `401` (refus, avec `reason`).
Sans jeton Keycloak, et joignable aussi depuis Internet par le Caddy du lab (`/mcp/*`) : en-têtes
`X-Lab-Ws-Kind`, `X-Lab-Ws-Uid`, `X-Forwarded-Uri` et `Cookie` fournis par l'appelant. Rien n'y entre
sans ticket ni cookie valides, mais `reason` distingue « espace fermé » de « session absente ».
La décision ne dépend pas du chemin demandé : l'éditeur (`/ws/<uid>/…`) et la conversation
(`/ws/<uid>/_chat/…`) posent la même question (sorte `ws`, même cookie `lab_ws_<uid>`,
`Path=/ws/<uid>/`). Le chemin ne sert qu'à choisir le retour après l'échange d'un ticket, entre deux
adresses fixes : `/ws/<uid>/` ou `/ws/<uid>/_chat/`, paramètres autres que `ticket` conservés.

#### Ce que la passerelle sert sous `/ws/<uid>/` (chantier espace-chat) ✅ (passerelle jetable, faux service)
| Chemin | Destination dans `ws-<uid>` | Préfixe retiré |
|---|---|---|
| `/ws/<uid>/_chat/…` | service de conversation, `:8090` | `/ws/<uid>/_chat` |
| `/ws/<uid>/_chat` (sans barre) | — `308` vers `/ws/<uid>/_chat/`, paramètres conservés | |
| `/ws/<uid>/…` (tout le reste) | éditeur, `:8080` | `/ws/<uid>` |

HTTP et WebSocket, hôte public transmis inchangé, contrôle d'accès sur chaque requête. Sans session :
`401`. Service de conversation absent ou arrêté : `502`.

### 3.7 Ma base : mot de passe et pgAdmin (I9, v7)

Trois routes « soi-même » : jamais de `?as=`, y compris pour le superutilisateur ; pas d'outil MCP
correspondant. Appelant non initialisé (ou non éligible, dont un inscrit retiré de `developers`) :
`403 not_initialized`.

#### `GET /me/database-password` ✅
```json
{"database": {"host": "postgres", "name": "dev_hassan", "user": "dev_hassan"},
 "gis": {"host": "postgis", "name": "gis_hassan", "user": "dev_hassan"},      // null si pas de base SIG
 "password": "…",
 "gis_password": "…"}                                                          // null si pas de base SIG
```
En-têtes de réponse : `Cache-Control: no-store` (et `Pragma: no-cache`), succès comme erreur. L'appel
est journalisé (qui, quand, résultat) **sans la valeur**. Erreurs : `403 forbidden` si `?as=` est
présent, `403 not_initialized`, `503 unavailable` (aucun mot de passe enregistré pour ce rôle).
À afficher à la demande, sans le garder dans l'état de l'application.

#### `POST /me/pgadmin` ✅ (contre une instance PostgreSQL jetable ; en service : `409` tant que le garde-fou tient) — sans corps
```json
{"url": "https://<DOMAIN>/pg/hassan/?ticket=…",
 "servers": [{"name": "Ma base (hassan)", "host": "postgres", "database": "dev_hassan", "user": "dev_hassan"},
             {"name": "Ma base SIG (hassan)", "host": "postgis", "database": "gis_hassan", "user": "dev_hassan"}]}
```
- `url` : à ouvrir dans un nouvel onglet dans la minute (ticket à usage unique, 60 s, échangé contre
  un cookie limité à `/pg/<uid>/`). Rappeler la route pour rouvrir l'onglet : si le pgAdmin tourne
  déjà, elle rend simplement un nouveau ticket.
- `servers` : ce qui est préenregistré dans pgAdmin (le second seulement si la base SIG existe). **Le
  mot de passe n'y est pas** : le dev le saisit à la connexion au serveur, et pgAdmin ne
  l'enregistre pas (réglage imposé).
- **La réponse met 35 à 55 s** au premier appel (démarrage de pgAdmin, mesuré) : prévoir une attente
  visible et un délai client d'au moins 3 minutes.

Erreurs : `409 pg_trust_enabled`, `429 pgadmin_limit` `{"open": 3, "max": 3}`, `403 not_initialized`,
`503 unavailable` (relais ou passerelle absents, pare-feu non posé), `500 failed`.

#### `DELETE /me/pgadmin` ✅ → `{"closed": true}`
`closed: false` s'il n'était pas ouvert. Un pgAdmin se ferme aussi seul après `LAB_WS_IDLE_MIN` (30)
minutes sans requête (un onglet pgAdmin ouvert interroge son serveur en continu : il compte comme
actif). Rien n'est conservé d'une ouverture à l'autre (préférences comprises).

### 3.8 Profils SMTP (I10, v9)

Un dev définit ses comptes SMTP, en rattache un à un projet ; le lab pose alors dans l'app les
variables standard de Django (`EMAIL_HOST`…), et le backend envoie par `send_mail(...)` sans rien
régler. Le moteur n'envoie rien pour le compte d'une app.

**Profil** — la forme rendue par toutes les routes ci-dessous :
```json
{"id": "8cafc7c2", "label": "Gmail perso", "host": "smtp.gmail.com", "port": 587,
 "security": "starttls", "username": "moi@exemple.fr", "from_email": "moi@exemple.fr",
 "has_password": true, "projects": ["mon-app"]}
```
`id` : 8 caractères hexadécimaux, généré. `security` : `"starttls"` | `"ssl"` | `"none"`. `projects` :
projets du dev auxquels ce profil est rattaché. **Le mot de passe n'est rendu par aucune route**
(`has_password` dit seulement s'il y en a un).

Règles de validation (`400 invalid`, le message nomme le champ, jamais sa valeur) : `label` 1 à 60
caractères ; `host` nom d'hôte ou IPv4 ; `port` entier 1 à 65535 ; `from_email` une adresse ;
`username` (≤ 254) et `password` (≤ 1024) en **ASCII imprimable** ; `security: "none"` seulement sans
identifiant ni mot de passe ; un mot de passe exige un `username` ; champ inconnu refusé ; 10 profils
au plus par dev.

Appelant non initialisé : `409 not_initialized` (statut habituel — I10 n'en fixe pas d'autre).

#### `GET /me/smtp` ✅ — `?as=<uid>` (superutilisateur, lecture) → `{"profiles": [<profil>…]}`
#### `POST /me/smtp` ✅ — `{label, host, port, security, username, password, from_email}` → **`201`** `<profil>`
`username` et `password` facultatifs (vides par défaut). Seule route du moteur à rendre `201`.
#### `PUT /me/smtp/<id>` ✅ — mêmes champs, tous facultatifs → `200` `<profil>` + `"stale_projects": ["mon-app"]`
`password` absent = inchangé ; `"password": ""` l'efface. `stale_projects` : projets rattachés qui
tournent encore avec l'ancienne version (même calcul que `smtp.stale` ci-dessous) ; `[]` sinon.
#### `DELETE /me/smtp/<id>` ✅ → `{"deleted": true}` · `409 smtp_in_use` `{"projects": ["mon-app"]}` s'il est rattaché
#### `POST /me/smtp/<id>/test` ✅ (serveur SMTP jetable) — sans corps → `{"sent": true, "to": "moi@exemple.fr"}`
- Le message part **uniquement** vers l'adresse du compte de l'appelant (claim `email` de son jeton),
  jamais ailleurs ; `400 invalid` si le compte n'en a pas.
- `502 smtp_error` : `detail` dit l'étape et ce que le serveur a répondu (« authentification refusée
  par le serveur : 535 … », « délai dépassé (connexion) », « certificat du serveur refusé : … »).
- `429 rate_limited` `{"retry_after": 29}` : un essai toutes les 30 s par dev, réussi ou non.
- `400 invalid` si l'hôte désigne une adresse interne (réseau privé, boucle locale) : l'essai ne part
  que vers un serveur joignable par Internet.
- Durée : 1 à 3 s en général, **20 s au plus**.
`404 not_found` sur ces quatre routes pour un profil inconnu — ou celui d'un autre.

#### `PUT /projects/<app>/smtp` ✅ — `{"profile": "<id>" | null, "apply": "now" | "next_deploy"}` → `{"app", "profile", "applied": bool}`
- **Propriétaire du projet seulement** (`403 forbidden` pour le superutilisateur sur le projet d'un
  autre), avec un profil **à lui** (`404 not_found` sinon). `profile: null` détache. `apply` : défaut
  `"next_deploy"`.
- Les variables sont écrites dans le projet dans tous les cas. `"apply": "now"` redémarre ensuite ses
  conteneurs **sans reconstruire** (≈ 20 s) : `applied: true`. `applied: false` = elles entreront en
  service au prochain déploiement — c'est aussi la réponse à `"now"` quand rien n'est en service.
- `500 failed` quand `"now"` est demandé mais que le redémarrage est refusé : `detail` dit pourquoi et
  ce qu'il faut faire. Cas attendu : un déploiement vient d'être refusé par ses tests — redéployer
  d'abord. Les variables sont posées quand même.
- `423 busy` si un déploiement est en cours.
- Tant qu'un profil est rattaché, les sept variables SMTP du projet sont `managed` dans `GET …/env`.

**`smtp.stale`** (dans `GET /projects/<app>`) : `true` quand quelque chose est en service **et** que
le profil rattaché a été modifié depuis qu'il a été écrit dans le projet, ou qu'il y a été écrit sans
être encore entré en service. Il repasse à `false` après `"apply": "now"`, ou après le premier
déploiement réussi postérieur à l'écriture. Toujours `false` si rien ne tourne ou si aucun profil
n'est rattaché. Modifier un profil ne met **pas** à jour les projets : refaire `PUT …/smtp`.

Outil MCP : **`smtp_status(app)`** → `{"profile": "<id>" | null, "label": "…" | null}` — rien d'autre
par MCP (un mot de passe SMTP ne se confie pas à une IA). Autorisé au jeton d'espace sur le projet ouvert.

### 3.9 Adresse d'essai (chantier « essai-dev », I2)

Chaque développeur a **une** adresse d'essai, `https://<DOMAIN>/dev-<uid>/` (API :
`https://<DOMAIN>/dev-<uid>-api/`), qui sert **un** de ses projets à la fois, construit depuis son
**dossier de travail tel qu'il est** (non commité compris), **sans tests**, dans un schéma à part
(`<projet>__essai`) et derrière un client Keycloak à elle (`dev-<uid>`, groupes requis du projet).
Construire l'essai d'un autre projet remplace le précédent. L'essai ne remplace pas le déploiement
(§3.3) et n'y écrit rien.

**L'adresse est celle du propriétaire du projet** (`.owners`), quel que soit l'appelant : le
superutilisateur qui construit, lit ou arrête l'essai du projet d'un autre agit sur l'adresse de ce
propriétaire. Le moteur ne fait que lancer `scripts/app-preview.sh` et tenir le terme : aucune
logique de réécriture, de base ni de Keycloak dans `labmcp/`.

**Exception : un délégué (chantier « relais », I5)** ✅ (moteur contre le double du script ; refus du
script réel : `scripts/tests/preview/run.sh` §11) — les trois routes appelées par un délégué agissent
sur **son** adresse, `/dev-<délégué>/`, construite depuis **son** dossier de travail
(`<LAB_WORK_DIR>/<délégué>/<app>` ; `409 no_workspace` s'il n'existe pas, même si celui du
propriétaire existe), schéma **`<slug>__<délégué>`** dans la base du propriétaire (créé
`AUTHORIZATION dev_<propriétaire>`, gardé d'un essai à l'autre — le `<slug>__essai` du propriétaire
n'est jamais touché), client Keycloak `dev-<délégué>` aux groupes **exacts** du projet. Mêmes
réponses. `app-preview.sh up <uid> <app>` accepte le propriétaire ou un délégué **non suspendu** ; un
essai de délégué est démonté par la veille dès que la délégation ne tient plus, et arrêté par
`DELETE /delegations/…` et `POST /relais/stop`.

Objet **essai**, le même partout (clés dans cet ordre) :
```json
{"state": "running", "current": true, "app": "mon-app",
 "url": "https://<DOMAIN>/dev-hassan/", "api_url": "https://<DOMAIN>/dev-hassan-api/",
 "groups": ["developers"], "built_at": "2026-10-13T15:02:11+02:00",
 "expires_at": "2026-10-14T03:02:11+02:00",
 "services": [{"service": "backend", "state": "running"}, {"service": "frontend", "state": "running"}]}
```
- `state` : `absent` (jamais construit, ou démonté) · `running` (tous les services tournent) ·
  `degraded` (au moins un ne tourne pas) · `stopped` (conteneurs présents, tous arrêtés) ;
- `current` : l'adresse du propriétaire montre **ce** projet. `false` quand elle montre un autre de
  ses projets (`app` le nomme, et tous les autres champs décrivent cet autre essai) ou rien ;
- `url` / `api_url` : `null` pour un projet sans interface / sans API ; `groups` : groupes admis ;
- `services[].state` : `running` | `starting` | `exited` | `unhealthy` ;
- `built_at` : tel que le script le rend (ISO 8601 avec décalage horaire) ;
- `expires_at` : `built_at` + `LAB_PREVIEW_TTL_H` heures (défaut 12), même décalage horaire. `null`
  si `state` vaut `absent`, **ou si `built_at` est illisible** (absent, sans décalage horaire).

Adresse vide (`state: "absent"`) : `{"state": "absent", "current": false, "app": null, "url": null,
"api_url": null, "groups": [], "built_at": null, "expires_at": null, "services": []}`.

#### `POST /projects/<app>/preview` ✅ (contre un double du script) — **sans corps** → ticket de job
`{"job_id", "kind": "preview", "app", "state": "queued", "jobs_ahead": 0}`. À suivre par
`GET /jobs/<id>` (§4, genre `preview`). Erreurs immédiates — rien n'est alors lancé :

| Erreur | Quand |
|---|---|
| `404 not_found` | projet inconnu, ou d'un autre développeur |
| `403 forbidden` / `409 not_initialized` | compte hors `developers` / pas encore initialisé |
| `409 no_workspace` | `{"error": "no_workspace", "detail": "…"}` — aucun dossier de travail pour ce projet (`<LAB_WORK_DIR>/<propriétaire>/<app>`) : ouvrir d'abord son espace (§3.6) |
| `409 job_exists` | un job d'**essai** est déjà en file ou en cours pour ce projet ; `job_id` le nomme |
| `429 queue_full` | 8 jobs en attente sur le lab |
| `503 unavailable` | lab sans domaine (pas d'essai en HTTP local), ou `scripts/app-preview.sh` absent |

Deux projets du même développeur peuvent avoir chacun un job d'essai en file : ils se jouent l'un
après l'autre, et l'adresse montre le dernier construit.

#### `GET /projects/<app>/preview` ✅ → l'objet essai
Lecture seule : ne prend **aucun verrou** (répond pendant un déploiement) et ne lance rien d'autre
que `app-preview.sh status <propriétaire>`. Erreurs : `404 not_found`, `403`/`409 not_initialized`,
`503 unavailable` (script absent), `500 failed` (sortie du script inexploitable : le moteur n'invente
pas un état).

#### `DELETE /projects/<app>/preview` ✅ → `{"app", "stopped": true}`
`stopped: false` si l'adresse ne montrait pas ce projet (elle est vide, ou montre un autre projet) :
**rien n'est arrêté**. Le schéma d'essai et le client Keycloak sont gardés. Synchrone, sous le verrou
du lab. Erreurs : `404 not_found`, `403`/`409 not_initialized`, **`423 busy`** (un déploiement tient
le verrou, ou un essai est en cours de construction — réessayer ; pendant un build l'arrêt n'est pas
mis en attente, il serait joué après lui), `503 unavailable`, `500 failed`.

#### `POST /projects/<app>/preview/e2e` 🟡 (chantier « essai-infra » ; banc `scripts/tests/essai-infra/run.sh`) — **sans corps** → ticket de job
Joue les **parcours** du projet (`frontend/e2e/parcours/*.spec.ts` de son dossier de travail, non commités
compris) sur son adresse d'essai, connecté avec un compte jetable membre des groupes requis. Sans ce
dossier, le parcours d'accueil du gabarit est joué (`accueil-du-gabarit.spec.ts`).
`{"job_id", "kind": "preview_e2e", "app", "state": "queued", "jobs_ahead": 0}` ; résultat : §4. Mêmes
droits que `POST …/preview`. Erreurs : celles de `POST …/preview`, plus **`409 no_preview`** (l'adresse ne
montre pas ce projet, ou l'essai ne tourne pas). `409 job_exists` : un essai se construit ou des parcours
se jouent déjà pour ce projet. Verdict **indicatif** : le code jugé et le code qui juge viennent du même
dossier ; aucun déploiement n'en dépend.

#### Terme d'un essai
Le moteur démonte seul (`app-preview.sh down`) :
- un essai **échu** : `LAB_PREVIEW_TTL_H` heures après `built_at` ;
- un essai dont le **projet a été retiré** du lab, ou n'appartient plus à ce développeur (ni ne lui
  est délégué : délégation retirée ou suspendue) ;
- un essai dont la date de construction est **illisible ou dans le futur** (plus de 5 min) : on ne
  sait pas son âge, il ne doit pas vivre indéfiniment.

Le terme n'est gardé nulle part dans le moteur : il se **relit** (`status`) à chaque passage de la
veille (toutes les 5 minutes) et **au démarrage du moteur**, qui démonte alors ce qui est échu
depuis son arrêt. Reconstruire un essai repousse son terme. Un essai n'est **jamais** démonté tant
qu'un job d'essai du même développeur est en file ou en cours, ni pendant que le verrou du lab est
tenu (la veille n'attend pas : elle repasse). Chaque démontage laisse une ligne d'audit
(`op: "preview_expire"`, `user: "(moteur)"`).

Rien de ce que rend le script ne décide d'un droit : qui peut agir sur un projet est décidé avant,
par le registre. Un résultat qui ne nomme pas le développeur et le projet demandés est un échec.

### 3.10 Modules du lab (chantier « modules », contrat v1, I4)

Un **module** est une unité du lab (service du cadriciel ou app) avec sa description (dépendances,
réglages à demander, ressources…). Le moteur ne lit **aucune** description lui-même : chaque route
lance `scripts/lab-modules.sh` (interface I2 du contrat) et en rend la sortie **telle quelle**. Les
formes de `list`, `show` et `plan` sont donc celles d'I2 (`chantiers/modules/CONTRAT.md` §4) ; elles
sont rappelées ici dans leurs grandes lignes seulement.

**Accès** : les quatre routes sont **réservées au superutilisateur** (`LAB_SUPERUSER`) —
`403 forbidden`, `detail` « Réservé au superutilisateur. » pour tout autre développeur ; compte hors
`developers` : `403 forbidden` ; pas encore initialisé : `409 not_initialized`. Un jeton d'espace de
travail est refusé (`403 forbidden` : l'entrée web ne l'accepte pas, et ces opérations sont hors de ce
qu'il peut appeler). Aucun outil MCP ne les expose.

#### `GET /modules` ✅ → `list --json` d'I2, plus `job`
```json
{"schema": 1,
 "selection": {"memorized": true, "modules": ["alpha"], "updated_at": "2026-11-14T10:02:11+0100", "by": "sacha"},
 "modules": [{"name": "peripheriques", "label": "Périphériques", "category": "application", "required": false,
              "state": "installed", "requires": {"modules": [{"name": "lab-media", "interface": "1"}], "…": "…"},
              "settings": [{"key": "PERIPHERIQUES_BRIDGE_KEY", "question": "…", "required": false, "secret": true, "set": true}],
              "…": "autres champs de l'Item d'I2"}],
 "job": "3f0c9a1b2d4e5f60"}
```
`job` : identifiant du job `modules` **en file ou en cours** (à suivre par `GET /jobs/<id>`), sinon
`null`. Aucune valeur de `.env` n'est jamais rendue (`set` dit seulement qu'un réglage est posé).

#### `GET /modules/<nom>` ✅ → `show --json` d'I2 · `?check=1` → avec `--check`
Sans `check` : l'Item du module. Avec `?check=1` (ou `?check=true`) : l'Item plus `checks`
(`[{what, ok: true|false|null, detail, output}]`) et `ok` — prérequis système, domaine, réglages,
dépendances, groupes, script `install.sh --check` du module. Délai : 120 s. Module inconnu, ou nom
hors `^[a-z0-9][a-z0-9_-]{0,62}$` : `404 not_found`.

#### `POST /modules/plan` ✅ — `{"modules": ["nom", …], "reinstall": false, "with_deps": false}` → `plan --json --for-engine` d'I2
Rendu **tel quel**, y compris un plan **non réalisable** (`200`, `"ok": false`, `blocked` dit pourquoi :
`unknown`, `inaccessible`, `absent`, `invalid`, `cycle`, `no_autodeploy`, `system`, `domain`,
`interface`, `socle`, `engine_self`, `dependency`). `--for-engine` : `lab-mcp` n'est jamais qu'un
`keep` (le moteur ne se redéploie pas lui-même, `engine_self`).
```json
{"ok": true, "requested": ["peripheriques"], "reinstall": false, "with_deps": false,
 "steps": [{"module": "lab-media", "action": "install", "reason": "dépendance de peripheriques", "hook": false,
            "resources": {"build_ram_mb": 1500, "disk_mb": null, "build_minutes": null, "heavy_build": false},
            "settings": []},
           {"module": "peripheriques", "action": "install", "reason": "demandé", "hook": false, "resources": {"…": "…"},
            "settings": [{"key": "PERIPHERIQUES_BRIDGE_KEY", "question": "…", "required": false, "secret": true, "set": false}]}],
 "blocked": [], "settings_missing": [{"module": "peripheriques", "key": "PERIPHERIQUES_BRIDGE_KEY", "question": "…",
                                      "required": false, "secret": true}], "warnings": []}
```

**Corps** (plan et install) — refusé en `400 invalid` sinon, rien n'est lancé :
- `modules` : **obligatoire**, liste de 1 à 20 noms `^[a-z0-9][a-z0-9_-]{0,62}$` ;
- `reinstall`, `with_deps` : facultatifs (défaut `false`), **booléens JSON stricts** (`"true"`, `1`,
  `null` refusés) ;
- tout autre champ est refusé (`reasons: ["champ inconnu : …"]`) — `settings` n'est admis que par
  `install`.

#### `POST /modules/install` ✅ — même corps, plus `"settings": {"<module>": {"<CLÉ>": "<valeur>"}}` (facultatif)
```json
{"job_id": "3f0c9a1b2d4e5f60", "kind": "modules", "app": "", "state": "queued", "jobs_ahead": 0,
 "plan": {"ok": true, "…": "le plan recalculé par le moteur, forme de POST /modules/plan"}}
```
Le moteur **recalcule le plan** (le même que `POST /modules/plan`), puis refuse en `400 invalid`, rien
n'étant lancé :

| Cas | `reasons` |
|---|---|
| plan non réalisable (`ok: false`) | le `reason` de chaque module de `blocked` |
| `settings` qui n'est pas un objet `{module: {CLÉ: valeur}}`, nom de module ou clé mal formés | une raison par entrée, **sans la valeur** |
| valeur qui n'est pas une chaîne, ou de plus de 4096 caractères, ou avec `\n`, `\r` ou un octet nul | `"<module> : <CLÉ> — valeur : …"` |
| clé qui n'est pas déclarée par un pas `install`/`reinstall` du plan (module absent du plan, ou seulement `keep`) | `"<module> : <CLÉ> non déclaré par un module à installer"` |
| réglage **requis** du plan (`settings_missing`, `required: true`) ni réglé ni fourni | `"<module> : <CLÉ> requis"` |

Une valeur **vide** vaut « non fournie » : rien n'est écrit, le réglage reste à faire (et s'il est
requis, c'est un refus). Un réglage déjà posé dans le `.env` du module n'est **jamais réécrit**
(`lab-modules.sh settings` le dit « déjà réglé »). Autres erreurs : `409 job_exists` (`job_id`) si un job
`modules` est déjà en file ou en cours — **seul un autre job `modules` bloque** ; `429 queue_full`.

**Les valeurs de réglage ne sont jamais rendues, journalisées ni auditées** : du serveur à la chaîne,
elles passent par un fichier `0600` dont seul le chemin transite (`LAB_MCP_SETTINGS_FILE`, retiré de
l'environnement de la chaîne dès son démarrage, supprimé dès qu'il est lu, et par le serveur à la fin du
job), puis par l'entrée standard de `lab-modules.sh settings`. Jamais un argument de processus.

#### Le job `modules`
`GET /jobs/<id>` (forme du §4) : `kind: "modules"`, `app: ""`, `launched_by` = le superutilisateur.
Sous le verrou du lab (`lab-lock.sh python -m labmcp.chain modules …`), délai total 6 h :
1. le plan est **recalculé** (`lab-modules.sh plan --json --for-engine …`) ; s'il n'est plus réalisable,
   rien n'est lancé (`step: "plan"`) ;
2. pour chaque pas, dans l'ordre du plan, une **étape** de journal
   `══ [lab-mcp] étape « module_<nom, - → _> » — <action> de <nom>` (le `step` du job en cours nomme
   donc le module) ;
3. `keep` : une ligne, rien d'autre ; `install` / `reinstall` : `lab-modules.sh prepare <nom>` →
   `lab-modules.sh settings <nom>` (seulement si des valeurs sont fournies pour ce module ; le journal
   ne montre que `CLÉ: écrit | déjà réglé | refusé`) → **le même enchaînement qu'un déploiement**
   (`app-sync.sh` — seul un commit présent sur GitHub —, `validate-app.sh` selon les portes,
   `setup2.sh <nom> --yes`, relecture d'`app-status.sh`), annoncé en sous-étapes `   ── sync — …`,
   `   ── validate — …`, `   ── setup — …` → `storage-shares.sh` **si `storage` est en service**
   (état relu par `lab-modules.sh show storage --json` après chaque module : un échec des partages est
   signalé `⚠`, il ne fait pas échouer le module) → `lab-modules.sh selection add <nom> --by <uid>` ;
4. un pas en échec n'arrête pas les autres : seuls ceux qui **en dépendent** (directement ou par un
   module sauté) sont sautés, `⤼ sauté : dépend de <x>, en échec`.

`result` (rien d'autre, pas d'`exit_code`) :
```json
{"ok": false, "step": "gamma",
 "results": [{"module": "epsilon", "action": "install", "ok": true, "step": "done", "sha": "<40 hex>"},
             {"module": "gamma", "action": "install", "ok": false, "step": "build", "sha": "<40 hex>",
              "error": "build en échec — rien n'a été mis en service. La version précédente reste en service."}],
 "skipped": [{"module": "delta", "reason": "dépend de gamma, en échec"}],
 "error": "1 module(s) en échec : gamma ; 1 sauté(s) : delta"}
```
- `ok` : tous les pas `install`/`reinstall` réussis (aucun en échec, aucun sauté) ; `step` : `"done"`, ou
  le premier module en échec (à défaut le premier sauté) ;
- `results` : un objet par pas `install`/`reinstall` joué (les `keep` n'y figurent pas). `step` d'un
  module : `prepare` · `settings` · `sync` · `validate` · `build` · `tests_backend` · `setup` (sens du
  tableau `deploy` du §4) · `done` ; `sha` : `null` tant que le commit n'est pas résolu ;
- échecs du job entier, `results` et `skipped` vides : `step: "lock"` (verrou du lab occupé trop
  longtemps — rien n'a été lancé), `"plan"` (plan devenu non réalisable, ou illisible), `"arguments"`
  (arguments ou réglages refusés par la chaîne elle-même), `"interne"`.

### 3.11 Délégations et relais (chantier « relais », contrat v1, I2) ✅ (moteur seul, `tests/relais/run.sh`)

**Accès** : les sept routes (neuf avec la campagne, plus bas) sont **réservées au superutilisateur** (`LAB_SUPERUSER`) — pour tout autre
appelant, relais compris : `403 forbidden`, `detail` « Réservé au superutilisateur. ». Entrée **web
seulement**, aucun outil MCP ; un jeton d'espace est refusé. Chaque écriture (PUT, DELETE, stop,
resume) et chaque refus laisse une ligne d'audit (`op` : `delegation_put`, `delegation_delete`,
`relais_stop`, `relais_resume`…).

**Registre** — `.delegations` à la racine du dépôt (gitignoré), une ligne `<app>:<uid>` par délégation,
`#` = commentaire ; écrit **par le moteur seul**, d'un bloc (fichier temporaire puis `rename`, mode
0644) ; lu à chaque appel par `labmcp/registry.py` (`delegates(app)`) et `scripts/lib/registry.sh`
(`registry_app_delegates <app>`, `registry_is_delegate <app> <uid>`). Une ligne qui ne respecte pas les
règles du délégué (§3) reste écrite mais n'a aucun effet.

**Suspension** — fichier `<LAB_STATE_DIR>/relais/suspendu`, JSON `{"by": uid, "at": iso, "reason": str}`.
C'est son **existence** qui suspend : tant qu'il existe (même illisible), **toute** délégation est sans
effet — moteur, `work-clone.sh` et `app-preview.sh` compris. Écrit et supprimé par le moteur seul
(l'orchestrateur du relais ne fait que le lire, I7). Un fichier illisible est rendu
`{"by": "", "at": <sa date de modification>, "reason": ""}`.

#### `GET /delegations` → `{"delegations": [...], "suspended": null | {"by", "at", "reason"}}`
```json
{"delegations": [{"app": "carto-lab", "delegate": "relais", "owner": "sacha"}],
 "suspended": null}
```
Les lignes **écrites** (formes valides), triées par `app` puis `delegate` — une suspension ne les
efface pas, elle les rend sans effet (`suspended` le dit). `[]` si aucune.

#### `PUT /delegations/<app>/<uid>` — corps vide (ignoré) → `{"app", "delegate", "created": true | false}`
`created: false` : la ligne existait déjà (rien n'est réécrit). Refus — rien n'est écrit :

| Erreur | `detail` |
|---|---|
| `404 not_found` | « Le projet « X » est inconnu. » |
| `400 invalid`, `field: "app"` | « Les services du cadriciel ne se délèguent pas. » (projet hors `deploiement/`) |
| `400 invalid`, `field: "delegate"` | « « essai » est réservé. » · « Le propriétaire n'a pas à être délégué. » · « Le superutilisateur n'a pas à être délégué. » · « « X » n'est pas un développeur inscrit. » (contrôlés dans cet ordre ; un uid mal formé reçoit le dernier) |

Une délégation posée pendant une suspension est écrite, et prend effet à la reprise.

#### `DELETE /delegations/<app>/<uid>` → `{"app", "delegate", "removed": bool, "workspace_closed": bool}`
Retire la ligne (`removed: false` si elle n'existait pas — pas d'erreur). Si `ws-<uid>` est ouvert sur
ce projet, il est fermé (son jeton `labws_` meurt avec lui) : `workspace_closed: true`. L'essai
`/dev-<uid>/` de ce projet, s'il existe, est arrêté (au mieux : jamais d'erreur, `423`/échec du script
seulement journalisés). L'espace et l'essai du **propriétaire** ne sont jamais touchés, même pour une
ligne `<app>:<propriétaire>` écrite à la main.

#### `POST /relais/stop` — corps `{"reason": "…"}` facultatif → `{"suspended", "workspaces_closed", "previews_stopped"}`
```json
{"suspended": {"by": "sacha", "at": "2026-12-05T22:10:00Z", "reason": "…"},
 "workspaces_closed": ["relais"], "previews_stopped": ["relais"]}
```
Écrit le fichier de suspension **d'abord** (dès cet instant toute délégation est sans effet), puis ferme
l'espace de **chaque délégué** — tout uid présent dans `.delegations` (lignes écrites) ou dans
`LAB_RELAIS_UIDS`, sauf le superutilisateur ; quel que soit le projet ou le mode de cet espace — et
arrête son essai. **Idempotent** : déjà suspendu ⇒ `200`, la suspension **d'origine** (non réécrite),
listes vides si plus rien n'était ouvert. `reason` : chaîne de 200 caractères au plus (les caractères de
contrôle deviennent des espaces) — sinon `400 invalid`, `field: "reason"`, rien n'est écrit ; absente ou
`null` ⇒ `""`.

#### `POST /relais/resume` — sans corps → `{"suspended": null}`
Supprime le fichier de suspension ; idempotent. Rien n'est rouvert : les délégations reprennent effet.

#### `GET /relais` → l'état du relais
```json
{"suspended": null,
 "workspace": {"uid": "relais", "open": true, "app": "carto-lab"},
 "orchestrator": {"version": 1, "mode": "actif", "…": "…"},
 "state_age_s": 12,
 "campaign_request": null}
```
- `workspace` : l'espace du **premier** uid de `LAB_RELAIS_UIDS` (`open` vaut `true` quel que soit son
  mode ; `app` est `null` hors projet). `uid` vaut `null` si `LAB_RELAIS_UIDS` est vide.
- `orchestrator` : `<LAB_STATE_DIR>/relais/etat.json` (I6), **relayé tel quel**, jamais interprété ;
  `null` s'il est absent, illisible, n'est pas un objet JSON, ou dépasse 256 Kio.
- `state_age_s` : âge de ce fichier en secondes (date de modification) ; `null` s'il est absent.
- `campaign_request` (relais-campagne v1) : `null`, ou la demande de campagne **en attente** (`demande.json`,
  pas encore prise par l'orchestrateur) **sans les textes de la spec** :
  `{"app": "carto-lab", "budget": 15, "by": "sacha", "at": "2026-12-06T18:00:00Z", "spec": true | false}`.
  Illisible, ou l'un de ces quatre champs absent ou du mauvais type ⇒ `null`. La campagne **en cours**, elle,
  est dans `orchestrator.campagne` (I2 du contrat relais-campagne, relayé tel quel).

#### `POST /relais/observe` — sans corps → `{"url", "app"}`
```json
{"url": "https://<DOMAIN>/ws/relais/?ticket=…", "app": "carto-lab"}
```
Ticket d'**observateur** (usage unique, 60 s) pour entrer dans l'espace du relais (premier uid de
`LAB_RELAIS_UIDS`) avec la session du superutilisateur — rien d'autre n'est ouvert ni remis.
`409 no_workspace` « Le relais n'a pas d'espace ouvert. » s'il n'a pas d'espace ouvert sur un projet.

#### Campagne du relais (chantier « relais-campagne », contrat v1, I1 et I3) ✅ (moteur seul, `tests/relais/run.sh`, classe `T9_Campagne`)

Une **campagne** : le relais absorbe les PR ouvertes d'une app en une seule branche, fait tout ce qui
reste (feuille de route, `to_do*.md`, cahier des charges, spec App Builder), teste, et ouvre **une** PR.
Tout le travail est celui de l'orchestrateur (`automatisation/relais/`) ; le moteur ne fait que déposer la
demande et l'arrêt, sous `<LAB_STATE_DIR>/relais/campagne/` (0700, créé s'il manque ; fichiers 0600,
écrits d'un bloc : temporaire du même dossier puis `rename`). Mêmes accès que les autres routes de cette
section (superutilisateur seul, entrée web seule, audit de chaque appel et de chaque refus — un corps
illisible compris — `op` : `relais_campaign`, `relais_campaign_stop`).

##### `POST /relais/campaign` — lancer → **`202`**
```json
{"app": "carto-lab", "budget": 15, "spec": null}
```
ou, avec la spécification App Builder liée (remise par le navigateur du superutilisateur) :
```json
{"app": "carto-lab", "budget": 15,
 "spec": {"spec_id": "42", "fingerprint": "sha256:…", "title": "Carto Lab",
          "cahier_des_charges_md": "…", "lots_md": "…"}}
```
- `budget` : entier de 1 à 40 (un booléen n'est pas un entier, `15.0` non plus) ; **absent** ⇒ 15 ;
  `null` ⇒ refusé.
- `spec` : absente ou `null` ; sinon un objet avec **exactement** ces cinq clés, toutes chaînes ;
  `spec_id` ≤ 64 caractères, `fingerprint` ≤ 128, `title` ≤ 200 ; `cahier_des_charges_md` + `lots_md`
  ≤ 512 Kio **en octets UTF-8** (une demi-paire de substitution isolée n'est pas de l'UTF-8 : refusée).
- corps ≤ 4 Mio (512 Kio de texte échappé en JSON tiennent au pire en 3 Mio) ; les autres clés du corps
  sont ignorées.

Succès :
```json
{"app": "carto-lab", "budget": 15, "requested_at": "2026-12-06T18:00:00Z", "spec": true}
```
Effet : écrit `demande.json` = `{"v": 1, "app", "budget", "by": "<uid>", "at": "<requested_at>",
"spec": null | {les cinq clés}}`. Rien d'autre : ni espace, ni GitHub.

Refus, contrôlés **dans cet ordre** — rien n'est écrit :

| Cas | Réponse |
|---|---|
| appelant non superutilisateur | `403 forbidden` « Réservé au superutilisateur. » (avant même la lecture du corps) |
| `app` absente ou mal formée | `400 invalid`, `field: "app"`, « Nom d'app invalide. » |
| `budget` hors 1..40 ou non entier | `400 invalid`, `field: "budget"`, « budget : un entier de 1 à 40. » |
| `spec` mal formée ou trop grande | `400 invalid`, `field: "spec"`, « Spécification invalide ou trop grande (512 Kio au plus). » |
| app inconnue, ou sans ligne `<app>:<relais>` dans `.delegations` (`<relais>` = premier uid de `LAB_RELAIS_UIDS`) respectant les règles du délégué | `404 not_found` « Projet inconnu ou non délégué au relais. » |
| relais suspendu | `409 conflict`, `field: "suspended"`, « Le relais est suspendu. » |
| `demande.json` présent (même illisible), ou `orchestrator.campagne` est un objet avec `terminal` **`false`** | `409 conflict`, `field: "campaign"`, « Une campagne est déjà demandée ou en cours. » |

La délégation est lue dans le registre **tel qu'écrit** (une suspension ne la fait pas disparaître : elle
a son propre refus, juste après). Une `campagne` absente, `null`, ou dont `terminal` n'est pas
exactement `false` ne bloque pas. Corps illisible, non objet ou trop gros : `400 invalid` (format du §2).

##### `POST /relais/campaign/stop` — `{"mode": "annuler" | "terminer"}` → `200`
```json
{"app": "carto-lab", "mode": "terminer", "requested_at": "2026-12-06T19:00:00Z", "removed_request": false}
```
- `annuler` : la session en cours est tuée, rien n'est poussé, aucune PR ; `terminer` : la session en
  cours va à son terme, puis phase finale (tests, essai, PR unique avec ce qui est fait). Effet : écrit
  `arret.json` = `{"v": 1, "mode", "by", "at": "<requested_at>"}` ; `app` = `orchestrator.campagne.app`.
- Campagne seulement **demandée** (`demande.json` présent) : le fichier est supprimé, quel que soit
  `mode`, et la réponse porte `"mode": "annuler", "removed_request": true` (`app` lue dans la demande,
  `null` si elle était illisible). **Aucun `arret.json` n'est écrit** dans ce cas : il n'y a rien à
  arrêter, et un arrêt laissé là s'appliquerait à la campagne suivante.

Refus, dans cet ordre : `403` comme ci-dessus ; `400 invalid`, `field: "mode"`, « mode : annuler ou
terminer. » ; `409 conflict`, `field: "campaign"`, « Aucune campagne en cours. » (ni demande, ni campagne
non terminale dans `etat.json`).

#### Configuration
`LAB_RELAIS_UIDS` (environnement du moteur, `docker-compose.yml`) : CSV, défaut `relais`. Les uid mal
formés, les doublons et `essai` sont ignorés ; l'ordre est gardé (le premier est « le » relais de
`GET /relais` et `/relais/observe`).

---

### 3.12 Tâches de nuit (chantier « automatisation-ui », contrat v3, I5) ✅ (moteur seul, faux `auto.sh`, `tests/auto/run.sh`)

**Accès** : les treize routes sont **réservées au superutilisateur** — pour tout autre appelant, relais
compris : `403 forbidden`, `detail` « Réservé au superutilisateur. » (contrôlé avant toute lecture
d'état ou appel d'`auto.sh`). Entrée **web seulement**, aucun outil MCP. Chaque appel et chaque refus
laisse une ligne d'audit (`op` : `auto`, `auto_journal`, `auto_pause_put`, `auto_pause_delete`,
`auto_calendrier_put`, `auto_calendrier_delete`, `auto_exclus_put`, `auto_rotation_put`,
`auto_token_put`, `auto_demande_post`, `auto_prompts`, `auto_prompt_put`, `auto_prompt_delete`) — **jamais un jeton**, ni une sortie d'`auto.sh`.

**Ce que le moteur fait et ne fait pas** — il ne lance jamais un passage ni Claude. Il lit et règle par
`<racine>/automatisation/bin/auto.sh` (I2), écrit les fichiers d'I1 dans `A = <LAB_STATE_DIR>/auto`
(pause, demande) et les jetons Claude, et c'est l'hôte (unité systemd utilisateur `lab-auto-demande`,
I3) qui traite une demande.

**Appel d'auto.sh** (`labmcp/auto.py`) : par argv fixe (`bash <racine>/automatisation/bin/auto.sh …`,
liste fermée `AUTO_COMMANDS`, distincte de `procs.ALLOWED_SCRIPTS`), jamais de shell ; une valeur de
l'appelant n'entre dans l'argv qu'à sa position et après validation (passage, `n`, tâche, app, nom de prompt).
Environnement : `procs.base_env` (reparti de zéro) **plus `LAB_STATE_DIR` toujours posé** (celui du
registre du moteur) ; stdin fermé ; délai **30 s**. Fichiers d'entrée de `calendrier ecrire` /
`exclus ecrire` / `prompts ecrire` : `tempfile.mkstemp` dans `A/` (0600, `.entree-*.json`), supprimés par auto.sh et, s'il
en reste, par le moteur. Écritures du moteur : 0600, fichier temporaire du même dossier puis
`os.replace` ; dossier créé 0700 s'il manque. Les écritures passent sous un verrou du moteur (une à la fois).

**Erreurs** : format habituel (§2), `{"error", "detail", "field"?}`. Codes propres à ces routes :

| `error` | HTTP | Quand | `detail` |
|---|---|---|---|
| `auto_unavailable` | 503 | `auto.sh` absent, code ≠ 0 (hors refus), délai dépassé ou sortie qui n'est pas le JSON attendu | **fixe** : « État des nuits illisible. » (lectures) · « Les réglages des nuits n'ont pas pu être appliqués (auto.sh en erreur). » (écritures) — jamais le stderr d'auto.sh |
| `paused` | 409 | demande `lancer`/`rattraper` alors que `A/pause` existe | « Les nuits sont en pause. » |
| `demande_en_cours` | 409 | `A/demande.json` ou `A/demande.en-cours.json` existe | « Une demande est déjà en attente ou en cours. » |

Un **refus** d'auto.sh (code 2) sur une écriture donne `400 invalid` avec `field` et, en `detail`, la
**première ligne** de son stderr (200 caractères au plus, caractères de contrôle remplacés). `busy`
(423) garde son seul sens : le verrou de déploiement — il n'est jamais rendu ici.

#### `GET /auto` → l'état des nuits
```json
{"pause": null,
 "passages": [{"tache": "securite", "date": "2026-12-05", "phase": "relecture", "statut": "fini",
               "session_id": "…", "debut": "…", "fin": "…", "pr": ["https://github.com/…/pull/12"],
               "detail": "", "passage": "2026-12-05-securite", "issues": []}],
 "reglages": {"calendrier": {"source": "depot", "jours": [{"jour": 1, "tache": "securite", "cibles": "rotation:2"}, "… ×7"],
                             "taches": ["interface", "metier-ux", "securite", "services"]},
              "apps": ["analyse-lora", "…"], "cibles_fixes": ["_racine", "lab-admin", "…"], "exclus": [],
              "rotations": [{"tache": "securite", "n": 2, "position": 3, "total": 12, "prochaines": ["…", "…"]}],
              "planification": {"lancer": "0 0 * * *", "rattraper": "10 5 * * *", "fin": "05:00",
                                "fin_rattrapage": "08:00", "duree_manuelle_min": 300, "unite_demande": true,
                                "at": "2026-12-06T10:00:00+01:00"},
              "relais": {"plage": "09:00-23:00", "limite_jour": 6, "session_min": 45, "scrutation_s": 300,
                         "essai": true, "propose_jours": 14, "propose_couts": ["S"], "label_decide": "décidé",
                         "sources": ["decision", "pr_nuit", "propose", "feuille"]}},
 "pause_journal": [],
 "jetons": {"nuits": {"present": true, "depose_le": "2026-12-06T14:03:00+01:00"},
            "relais": {"present": false, "depose_le": null}},
 "demande": null,
 "derniere_demande": null,
 "consommateur": "inconnu"}
```
- `passages` : `auto.sh etat --json 14` tel quel (`[]` si aucun) ; (v3, I8) `issues` (issues ouvertes sur
  le dépôt racine) rendu tel quel, `[]` posé par le moteur s'il est absent (anciens passages).
- `reglages` : `auto.sh reglages --json` **sans** `pause` ni `pause_journal` ; (v3, I10) `planification`
  (`null` tant que `auto.sh planifier` n'a pas tourné) et `relais` y sont relayés **tels quels**, en
  lecture seule ; `pause_journal` (20
  dernières lignes de `A/pause.journal`) est remonté au premier niveau.
- `pause` : relue par le moteur dans `A/pause` — `{"by", "at", "reason"}` ; un fichier illisible est
  rendu `{"by": "", "at": <sa date de modification>, "reason": ""}` (c'est son existence qui met en pause).
- `jetons.*.depose_le` : date de modification du fichier (`A/claude-token`, `<LAB_STATE_DIR>/relais/claude-token`) ;
  le contenu n'est **jamais** lu.
- `demande` : `A/demande.json` ⇒ `etat: "en_attente"`, sinon `A/demande.en-cours.json` ⇒ `"en_cours"` ;
  champs `id, type, tache, by, at` recopiés (`null` si le fichier est illisible), plus `etat`.
- `derniere_demande` : `A/demande-resultat.json` **tel quel** (objet JSON de 64 Kio au plus, sinon `null`).
- `consommateur` : toujours `"inconnu"` (le moteur ne voit pas systemd).
- `503 auto_unavailable` si l'un des deux appels à auto.sh échoue.

#### `GET /auto/passages/<passage>/journal?n=<1..2000>` → `auto.sh journal <passage> [n]` tel quel
```json
{"passage": "2026-12-05-securite", "lignes": ["…"], "tronque": true}
```
`n` absent ⇒ non transmis (défaut d'auto.sh : 400). `<passage>` hors
`^[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z][a-z0-9-]{0,40}$` ⇒ `404 not_found` « Passage inconnu. » **sans
appel** ; passage inexistant (code 2 d'auto.sh) ⇒ même `404`. `n` invalide ⇒ `400 invalid`, `field: "n"`.

#### `PUT /auto/pause` — corps `{"reason": "…"}` facultatif → `{"pause": {"by", "at", "reason"}}`
Écrit `A/pause` (I1). `at` : ISO 8601 avec fuseau. `reason` : chaîne de 200 caractères au plus (contrôles
→ espaces, bords retirés) ; absente ou `null` ⇒ `""` ; sinon `400 invalid`, `field: "reason"`, rien
n'est écrit. **Déjà en pause** ⇒ `200` avec la pause existante, non réécrite. La pause n'interrompt pas un
passage en cours.

#### `DELETE /auto/pause` → `{"pause": null}` — idempotent.

#### `PUT /auto/calendrier` — `{"jours": [7 × {"jour", "tache", "cibles"}]}` → `<reglages>` (sortie complète d'I2)
Le moteur vérifie la **forme** (7 objets, clés parmi `jour`/`tache`/`cibles`, valeurs chaîne, entier ou
`null`) — sinon `400 invalid`, `field: "jours"`, sans appel — puis écrit le fichier d'entrée
`{"jours": …, "by": <uid>, "at": <iso>}` et appelle `auto.sh calendrier ecrire <fichier>`, qui juge le
fond. Refus d'auto.sh ⇒ `400 invalid`, `field: "jours"`, `detail` = sa première ligne de stderr.

#### `DELETE /auto/calendrier` → `<reglages>` — `auto.sh calendrier depot` (retour au calendrier du dépôt).

#### `PUT /auto/exclus` — `{"apps": ["…"]}` → `<reglages>`
Forme : liste (200 au plus) de noms `^[a-z_][a-z0-9_-]{0,62}$`, sinon `400`, `field: "apps"`, sans appel ;
puis `auto.sh exclus ecrire <fichier>` ; refus ⇒ `400`, `field: "apps"`, `detail` d'auto.sh.

#### `PUT /auto/rotation/<tache>` — `{"app": "…"}` → `<reglages>`
Le moteur relit `reglages --json` : `<tache>` absente de `reglages.rotations[].tache` (ou mal formée) ⇒
`400 invalid`, `field: "tache"`, **sans** appeler `auto.sh rotation`. `app` mal formée ⇒ `400`,
`field: "app"`, sans appel. Puis `auto.sh rotation <tache> <app> --json` ; refus (app inconnue,
« app exclue ») ⇒ `400 invalid`, `field: "app"`, `detail` d'auto.sh.

#### `GET /auto/prompts` (v3) → `auto.sh prompts --json` (I7) tel quel
```json
{"marqueurs": {"nuits": [{"nom": "tache", "sens": "nom de la tâche"}, "…"],
               "relais": [{"nom": "app", "sens": "projet délégué"}, "…"]},
 "prompts": [{"nom": "securite.md", "famille": "nuits", "role": "tache", "tache": "securite",
              "source_relais": null, "origine": "reglage", "texte": "…", "texte_depot": "…",
              "marqueurs": ["cibles", "fin"], "modifie_le": "2026-12-06T14:03:00+01:00", "par": "sacha"}]}
```
`503 auto_unavailable` « État des nuits illisible. » si auto.sh échoue.

#### `PUT /auto/prompts/<nom>` (v3) — `{"texte": "…"}` → `prompts --json` après écriture
`<nom>` hors `^[a-z0-9_][a-z0-9_-]{0,40}\.md$` ⇒ `404 not_found` « Prompt inconnu. » **sans appel**.
`texte` qui n'est pas une chaîne (ou dépasse 200 000 caractères, simple garde de forme ; la vraie borne,
60 000, est jugée par auto.sh) ⇒ `400 invalid`, `field: "texte"`, sans appel. Corps admis jusqu'à 1 Mio
sur cette route. Puis fichier d'entrée `{"nom", "texte", "by": <uid>, "at": <iso>}` et
`auto.sh prompts ecrire <fichier>`. Code 2 : première ligne de stderr commençant par « prompt inconnu »
(nom absent du dépôt — pas de création de tâche par l'interface) ⇒ `404 not_found` « Prompt inconnu. » ;
autre refus (marqueur inconnu, texte vide, trop long…) ⇒ `400 invalid`, `field: "texte"`, `detail` = cette
première ligne. Autre échec ⇒ `503 auto_unavailable` (texte fixe des écritures). Un texte identique au
dépôt supprime la surcharge (I7, côté auto.sh).

#### `DELETE /auto/prompts/<nom>` (v3) → `prompts --json` — revenir au texte du dépôt
`auto.sh prompts depot <nom>`. Nom mal formé (sans appel) ou inconnu (code 2) ⇒ `404 not_found`
« Prompt inconnu. ». Autre échec ⇒ `503`.

#### `PUT /auto/jetons/<nuits|relais>` — `{"token": "…"}` → `{"cible", "present": true, "depose_le"}`
```json
{"cible": "nuits", "present": true, "depose_le": "2026-12-06T14:03:00+01:00"}
```
Accepté : `^sk-ant-[a-z0-9]{2,10}-[A-Za-z0-9_-]{20,400}$` après retrait des blancs de bord. Écrit
`A/claude-token` (`nuits`) ou `<LAB_STATE_DIR>/relais/claude-token` (`relais`) : le jeton suivi d'un
retour à la ligne, 0600, atomique. **Écriture seule** : le jeton n'est jamais rendu, journalisé (ni par
l'audit ni par une trace d'exception), ni passé en argument d'une commande. Refus :
`400 {"error": "invalid", "field": "token", "detail": "Jeton Claude attendu (claude setup-token)."}`
(sans écho de la valeur) ; `<cible>` autre ⇒ `404 not_found` « Cible inconnue. ».

#### `POST /auto/demandes` — `{"type": "lancer"|"rattraper"|"verifier"|"verifier-relais", "tache"?: "<t>"}` → **`202`**
```json
{"demande": {"id": "3f2a…(32 hex)", "type": "lancer", "tache": "securite", "by": "sacha",
             "at": "2026-12-06T14:03:00+01:00", "etat": "en_attente"}}
```
Écrit `A/demande.json` (I1, 0600, atomique, sans `etat`). Contrôles, dans cet ordre :
1. `type` hors liste ⇒ `400`, `field: "type"` ;
2. `tache` (non `null`) pour un autre type que `lancer`, mal formée, ou absente de
   `reglages.calendrier.taches` ⇒ `400`, `field: "tache"` ; absente ou `null` ⇒ `"tache": null` ;
3. sous le verrou du moteur (deux POST simultanés : une seule demande) — demande en attente ou en cours
   ⇒ `409 demande_en_cours` ;
4. `lancer`/`rattraper` alors que `A/pause` existe ⇒ `409 paused` (`verifier*` restent possibles).

Le traitement (I3) est fait par l'hôte ; son résultat apparaît dans `GET /auto` (`derniere_demande`).

---

## 4. Jobs (G1, G10)

#### `GET /jobs/<id>?tail=200` ✅ — `tail` : 0 à 1000 dernières lignes du journal
```json
{
  "job_id": "d359abbb4186de01",
  "kind": "deploy",                 // "create" | "deploy" | "tests" | "tests_all" | "preview" | "preview_e2e"
  "app": "mon-app",
  "state": "running",               // "queued" | "running" | "succeeded" | "failed"
  "terminal": false,                // true pour "succeeded" et "failed" : arrêter d'interroger
  "step": "setup",                  // étape en cours, ou étape finale ; null avant le début
  "launched_by": "hassan",          // un uid, ou "auto-deploy"
  "created_at": "…", "started_at": "…", "ended_at": null,
  "jobs_ahead": 0,                  // jobs devant celui-ci, quand state = "queued"
  "log_lines_total": 284,           // le journal garde les 3000 dernières lignes
  "log": ["══ [lab-mcp] étape « sync » — …", "…"],     // lignes de texte, sans couleur
  "result": null                    // objet dès que terminal = true
}
```
Visible par celui qui l'a lancé, par le propriétaire du projet et par le superutilisateur ; sinon
`404 not_found`. **Un job ne survit pas à un redémarrage du moteur** (`404` ensuite) : l'état réel
d'un projet se lit toujours par `GET /projects/<app>`. Rythme d'interrogation conseillé : 2 s.

`state = "succeeded"` ⇔ `result.ok = true`. `result` selon `kind` :

**`deploy`** — étapes : `sync` → `validate` → `setup` → `done`
```json
{"ok": true, "step": "done", "sha": "6d7b9d5d…", "at": "2026-10-10T16:40:12+02:00",
 "tests": {"backend": "ok", "cloisonnement": "non-lancé"}, "exit_code": 0}
```
Un déploiement réussi avec `tests.cloisonnement = "ko"` reste un succès (I4) : à afficher.
Échec : `{"ok": false, "step": …, "error": "<phrase>", "sha"?, "reasons"?, "tests"?, "exit_code"}` avec

| `step` | Sens | En plus |
|---|---|---|
| `lock` | verrou du lab occupé trop longtemps — rien n'a été lancé | — |
| `sync` | commit absent de GitHub, dépôt illisible, fichier réservé suivi par git | — |
| `validate` | dépôt refusé par `validate-app.sh` — rien n'a été lancé | `reasons: ["[privileged] …", "[feuille-de-route] …"]` |
| `build` | build en échec — la version précédente reste en service | — |
| `tests_backend` | tests backend rouges — la version précédente reste en service | `tests: {"backend": "ko", "cloisonnement": "non-lancé"}` |
| `setup` | autre échec du déploiement (voir `log`) | — |

**`create`** — étapes : `check_name` → `repo_check` → `repo_create` → `scaffold` → [`seed`, seulement
si la création porte une graine — §3.2] → `register` → `deploy_key` → `webhook` → `done`
```json
{"ok": true, "step": "done", "app": "mon-app", "repo_url": "https://github.com/hassan-gh/mon-app.git",
 "sha": "…", "ports": {"backend": "8102", "frontend": "4216"}, "auto_deploy_available": true, "exit_code": 0}
```
Échec : `{"ok": false, "step", "error", "reasons"? (check_name), "rollback_complete": bool,
"rollback": ["dossier, lignes de registre et schéma retirés", "…"], "exit_code"}`.
`rollback_complete: false` = il reste quelque chose à faire à la main, dit dans `rollback` (cas
attendu : le dépôt GitHub vide n'a pas pu être supprimé — le lab n'a pas la portée `delete_repo`).

**`preview`** (essai-dev, §3.9) — le journal est fait des lignes d'`app-preview.sh up` (précédées
d'une ligne du moteur, `étape « preview »`) ; `step` vaut `preview` tant que le job tourne.
```json
{"ok": true, "step": "done", "preview": {"state": "running", "current": true, "app": "mon-app", "…": "objet essai, §3.9"}}
```
Échec : `{"ok": false, "step": "<étape>", "error": "<phrase>", "reasons": ["…"]}` — `reasons` toujours
présent, éventuellement vide. Aucun autre champ (pas d'`exit_code`).

| `step` | Sens |
|---|---|
| `arguments` · `source` · `rewrite` · `validate` · `env` · `schema` · `build` · `client` · `up` | étape d'`app-preview.sh` en échec, relayée telle quelle avec son `error` et ses `reasons` (`validate` : les raisons du contrôle de sûreté). Un échec avant `client` laisse l'essai précédent en service |
| `lock` | verrou du lab occupé trop longtemps — rien n'a été lancé |
| `interne` | le script s'est arrêté sans dernière ligne `RESULTAT=`, ou elle est illisible, ou incohérente (autre développeur ou autre projet que ceux demandés, succès annoncé avec un code d'échec, état illisible ou adresse vide après un succès annoncé). **Jamais un succès** |

**`preview_e2e`** (essai-infra, §3.9) — `step` vaut `parcours` tant que le job tourne.
```json
{"ok": false, "step": "parcours", "verdict": "ko", "summary": "1/2 parcours réussi(s)", "error": "1/2 parcours réussi(s)",
 "tests": [{"title": "ajouter une note", "status": "FAILED", "message": "…", "page": "- heading \"Mes notes\"…", "duration_ms": 5100}]}
```
`ok: true` seulement si **tous** les scénarios ont réussi (`status` : `"PASSED" | "FAILED" | "SKIPPED"` ; un
scénario sauté n'est pas réussi). `page` : contenu de la page à l'instant de l'échec, sinon vide. Rien n'a pu être
joué : même forme d'échec que `preview` (`source` : aucun scénario, ou fichier refusé), sans `verdict`.

**`tests_all`** (v11) — voir `POST /tests/run-all`, §3.5.

**`tests`** — étape : `cloisonnement`
```json
{"ok": true, "step": "cloisonnement", "found": true, "all_passed": true, "verdict": "ok", "summary": "3/3 test(s) réussi(s)",
 "tests": [{"title": "un membre du groupe accède à l'app", "status": "PASSED", "message": "", "duration_ms": 4100}]}
```
`tests[].status` : `"PASSED" | "FAILED" | "ERROR"`. **`found: false` = aucun test trouvé** : le job
est alors `failed`, `ok: false`, `summary` le dit en toutes lettres — ce n'est jamais un succès.
Autre échec (runner injoignable…) : `{"ok": false, "step": "cloisonnement", "error": "…"}`.

---

## 5. Entrée MCP — ce qui lui est propre

- Jeton Keycloak `azp = lab-mcp` : le compte doit être **initialisé** (sinon `403 forbidden` dès la
  connexion). L'initialisation ne se fait que par lab-admin.
- **Jeton d'espace de travail** (`labws_…`, variable `LAB_MCP_TOKEN` dans l'espace) : vaut son dev,
  **limité au projet ouvert**, et aux outils `whoami`, `status`, `logs`, `env_list`, `env_set`,
  `env_unset`, `deploy`, `run_tests`, `job_status`, (v8) **`sql`**, (v9) `smtp_status`, (v11) `env_get` et (essai-dev) `preview_deploy`, `preview_status`, `preview_stop`, `preview_e2e` — même exécution que pour le dev :
  rôle `dev_<uid>` du propriétaire, schéma du projet. `tools/list` n'annonce à ce jeton **que ces seize
  outils** ; un autre outil appelé quand même : `forbidden` ; tout autre projet : `not_found`. Il
  meurt à la fermeture de l'espace et au redémarrage du moteur.
- (relais, I3) **Jeton d'espace d'un délégué** (`ws-<délégué>`) : `whoami`, `status`, `logs`,
  `env_list`, `run_tests`, `job_status`, `preview_deploy`, `preview_status`, `preview_stop`, `preview_e2e` **seulement**
  (dix outils, et `tools/list` n'annonce que ceux-là) ; tout autre outil : `403 forbidden` (même
  `detail` que ci-dessus). La délégation est **revérifiée à chaque appel** : retirée ou suspendue ⇒
  `401 unauthorized` « Jeton d'espace de travail inconnu ou révoqué (espace fermé ?). », même si le
  conteneur n'est pas encore fermé.
- (relais, I1) Jeton Keycloak `azp = lab-relais` : accepté ici comme à l'entrée web (§1).
- Les outils rendent exactement les objets des routes correspondantes (§1).
