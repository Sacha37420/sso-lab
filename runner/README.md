# runner — tests de cloisonnement en navigateur réel

Playwright + Chromium, une seule fois pour tout le lab (jamais dans l'image d'une app). Il joue le
test de cloisonnement d'une app : un membre du groupe requis entre, un non-membre est refusé, y
compris après un premier refus dans le même navigateur. Contexte : `CLAUDE.md`, section « Tests
end-to-end (Playwright) ».

## Deux conteneurs, et pourquoi

Le navigateur ouvre des pages écrites par des développeurs. Il est donc traité comme un poste hostile.

| Conteneur | Réseaux | Ce qu'il fait |
|---|---|---|
| `lab-runner` | `lab-runner-net` (fermé) | L'API et le navigateur |
| `lab-runner-relay` | `sso-net` (alias `lab-runner`) et `lab-runner-net` | Deux passages TCP fixes : `:4300` vers l'API, `:8443` vers `caddy:443` |

- `lab-runner` ne joint **que** Caddy, par le relais : ni Internet, ni l'hôte, ni Keycloak, ni une app
  en direct.
- **Aucun dépôt monté, aucun secret.** Son seul montage est le dossier `e2e/` du gabarit. L'adresse de
  l'app et les mots de passe de `e2e_member`/`e2e_outsider` arrivent avec chaque demande et partent
  avec elle.
- Utilisateur `pwuser`, aucune capacité, `no-new-privileges`, système de fichiers en lecture seule sauf
  `/tmp` (en mémoire), nombre de processus et mémoire bornés.
- **Bac à sable de Chromium actif** : le processus qui exécute la page d'une app ne voit ni les fichiers
  ni les processus du conteneur. `seccomp.json` est le profil de Playwright 1.65.2, avec `chroot` en
  plus, que ce bac à sable utilise dans son propre espace de noms.
- Rien n'est publié sur l'hôte, aucun label Caddy.

Limite connue : le conteneur sert à toutes les apps. Une page qui percerait Chromium **et** son bac à
sable pourrait lire les deux mots de passe du test en cours et fausser les verdicts suivants, jusqu'au
redémarrage du conteneur. Elle n'aurait ni autre secret, ni autre réseau.

## Ce qui est exécuté

- **Toujours le test du gabarit**, `_templates/django-angular/frontend/e2e/cloisonnement.spec.ts`, copié
  dans un dossier temporaire à chaque run. Le fichier de l'app n'est qu'un signal de présence. Changer
  le test = changer le gabarit : il vaut au run suivant, sans reconstruire.
- Le test ne tape les mots de passe que si le formulaire a été **servi par Keycloak** : une app peut
  dessiner chez elle un faux formulaire aux mêmes identifiants.

## Qui l'appelle

- **Le moteur `lab-mcp`** : après un déploiement, à la demande, et pour « Tout tester ».
- `scripts/setup_unit.sh`, pour une app à portes déployée par `setup2.sh`.
- `storage/frontend/e2e/jouer-gestes.sh`, à la main par `docker exec` (`E2E_GESTES=1`).

Les deux premiers composent la demande avec `scripts/lib/runner_request.py <app>`, qui lit le dépôt à
leur place. **Sa sortie contient les mots de passe** : seulement dans un tube, jamais affichée.

## API

| Route | Réponse |
|---|---|
| `GET /healthz` | `{"ok": true, "busy": <bool>}` |
| `POST /run` | `[{file, title, status, message, durationMs}]`, `status` ∈ `PASSED`/`FAILED`/`ERROR` |

```json
{"app": "carto-lab", "path": "/carto-lab", "domain": "lab.example.org",
 "member_password": "…", "outsider_password": "…"}
```

- **400** : demande mal formée. **409** : un run est déjà en cours, un seul à la fois sur tout le lab.
  **500** : Playwright n'a rien joué. Les mots de passe sont retirés de tout message rendu.
- Une app sans test n'est pas envoyée : `runner_request.py` rend le code 3 et l'appelant enregistre
  `absent`, jamais « tout va bien ».

## L'autre usage de l'image : les parcours d'un essai

`scripts/app-preview-e2e.sh` lance un **autre** conteneur de la même image, jetable, pour jouer les scénarios
qu'un développeur a écrits (`parcours.js`, `parcours.config.ts`, `parcours-connexion.ts`). Il ne passe jamais par
`lab-runner` : son code n'est pas de confiance. Aucun montage, aucun secret du lab ; réseau interne à lui, dont
la seule sortie est un relais (`relay.js` avec `RELAIS_WEB_SEUL=1`) vers `caddy:443`. Reconstruire
`lab-runner:local` met donc aussi à jour les parcours. Banc : `bash scripts/tests/essai-infra/run.sh`.

## Essais

```bash
bash runner/tests/run.sh                                       # faux lab : isolation, API, verdicts, pièges
LAB_ROOT=/home/sacha/dev bash runner/tests/run.sh --reel storage carto-lab   # contre de vraies apps
```

Le banc utilise ce `docker-compose.yml` sous d'autres noms (`zz-runner-essai*`) : il peut tourner depuis un
worktree et ne touche pas au runner en service.

## Reconstruire et redémarrer

Geste de l'architecte, sans run en cours (`busy` à `false`). Le moteur et le runner se mettent à jour
**ensemble** : la forme de la demande est commune.

Changer de version de Playwright : l'image du `Dockerfile` et `package.json` + `package-lock.json` bougent
ensemble ; reprendre `utils/docker/seccomp_profile.json` de la même version, avec `chroot`.

`HOST_DEV_ROOT` (`runner/.env`, propagé par `reset_url.sh`) : un chemin faux monte un dossier vide sans
erreur ; chaque run répond alors 500, « spec du gabarit illisible ».
