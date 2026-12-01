# Convertir une application du cadriciel Cerema pour le sso-lab

> **Objet.** Expliquer ce qui distingue le cadriciel Cerema (« cadriciel Python/Django »,
> `.cadriciel/version.json` → `"name": "python"`, plateforme `cerema.dev`) du cadriciel libre de ce
> dépôt (le sso-lab), puis donner **l'ensemble des modifications** à appliquer à une application
> web du Cerema (Django + Angular) pour qu'elle se déploie ici par `setup2.sh` / `lab-admin`.
>
> Rédigé à partir d'une application Cerema réelle (`pyabcd`, cadriciel `0.7.991`), de **sa
> documentation de déploiement** (`.doc/documentation_technique/` du dépôt `gpi` : 01 « Cadriciel
> du CEREMA », 02 « serveur Debian », 03 « cloud », 09 « référence de configuration », 10
> « release ») et du gabarit `_templates/django-angular/` de ce dépôt. Les noms de fichiers cités côté Cerema sont ceux de ce
> cadriciel ; une autre application Cerema peut en différer à la marge — **vérifier chaque étape
> sur l'application convertie**, ne pas recopier à l'aveugle.
>
> Ce document ne remplace ni `README.md` (procédures du lab) ni `CLAUDE.md` (règles détaillées) :
> il s'y réfère. En cas de contradiction, ce sont eux qui font foi.
>
> **Avant de convertir une app, lire sa propre documentation de déploiement hors plateforme**
> (pour `pyabcd` : le document 02, « serveur Debian »). Elle liste ce que la plateforme Cerema
> fait à la place de l'app — Dockerfile frontend, entrypoint de configuration, service des
> statiques, réglages du reverse proxy, SQL hors migrations — c'est-à-dire exactement ce que la
> conversion doit fournir. Le lab joue ici le rôle de ce « serveur nu ».

---

## 0. Placeholders

Tous les blocs ci-dessous utilisent ces marqueurs. Les remplacer avant usage.

| Placeholder | Signification | Exemple |
|---|---|---|
| `<APP>` | Nom de l'app dans le lab : dossier `deploiement/<APP>`, client Keycloak, chemin Caddy `/<APP>/`, préfixe des conteneurs. Minuscules + tirets (`check-app-name.sh`). | `pyabcd` |
| `<APP_TITLE>` | Libellé lisible (vitrine, `lab-module.json`) | `PyABCD — patrimoine bâti` |
| `<DJANGO_PROJECT>` | Paquet Django de l'app Cerema (`DJANGO_SETTINGS_MODULE=<DJANGO_PROJECT>.settings`) | `pyabcd` |
| `<ANGULAR_PROJECT>` | Nom du projet dans `frontend/angular.json` (sortie `dist/<ANGULAR_PROJECT>/browser`) | `front2` |
| `<SCHEMA>` | Schéma PostgreSQL de l'app. **Doit valoir le schéma que le code Cerema écrit en dur dans son SQL** (voir §3.3). | `pyabcd` |
| `<UID>` | Identifiant du développeur propriétaire (`.devs`, `--owner`) | `sacha` |
| `<INSTANCE>` | `postgres` (défaut) ou `postgis` si l'app utilise GDAL / PostGIS / GeoDjango | `postgis` |
| `<DB_NAME>` | `dev_<UID>` (instance `postgres`) ou `gis_<UID>` (instance `postgis`) | `gis_sacha` |
| `<DB_USER>` | `dev_<UID>` dans les deux cas | `dev_sacha` |
| `<PORT_BACK>` / `<PORT_FRONT>` | Ports attribués par `new-app.sh` (lus dans `.ports`) | `8103` / `4218` |
| `<GROUPES>` | Groupe(s) LDAP autorisés, CSV (`--require-group`) | `developers,admins` |
| `<DOMAIN>` | Domaine du lab (`.env` racine) | `lab.example.org` |
| `<ADMIN_EMAIL>` | Email du compte du lab qui doit être administrateur **dans l'app** | `moi@example.org` |
| `<GITHUB_OWNER>` | Compte GitHub qui héberge le dépôt de l'app | `Sacha37420` |
| `<SOURCE_CEREMA>` | Chemin de la copie de travail de l'app Cerema à convertir | `~/src/pyabcd-main` |

---

## 1. Les deux cadriciels côte à côte

### 1.1 Vue d'ensemble

| Sujet | Cadriciel Cerema | sso-lab (ce dépôt) |
|---|---|---|
| **Hébergement** | Kubernetes, chart Helm dans `kubernetes/` (`Chart.yaml`, `config/values.yaml`, `templates/api.yaml`, `postgres.yaml`, `pgadmin.yaml`), images poussées par la CI GitLab (`${CI_REGISTRY_URI}`), un namespace par environnement | Un hôte Docker unique ; une app = un projet **Docker Compose** dans `deploiement/<APP>/`, déployé par `scripts/setup2.sh <APP>` (ou le bouton « Déployer » de `lab-admin`, via le moteur `lab-mcp`) |
| **Exposition** | Un sous-domaine par composant : `app-<projet>-<env>.<domaine>` (frontend), `<projet>-api-<env>.<domaine>` (API), `pgadmin-…` | **Un seul domaine**, un **chemin** par composant, routé par Caddy (labels Docker) : `https://<DOMAIN>/<APP>/` (frontend), `https://<DOMAIN>/<APP>-api/` (API, préfixe retiré par `handle_path`) |
| **Identité** | Keycloak « Orion » du Cerema (image `cerema/orion-cadriciel` en local), realm et client fournis par la plateforme (`CI_ORION_URL`, `CI_ORION_REALM`, `CI_KEYCLOAK_CLIENT_ID`) | Keycloak 26 + OpenLDAP du lab, realm **`ssolab`**, servi sous `https://<DOMAIN>/auth/` ; client **public** `<APP>` créé par `create-app-client.sh` |
| **Autorisation** | Rôles applicatifs **en base de l'app** (`roles`, `profil`, `users.orion_id`), premiers administrateurs seedés par la migration `0001_initial` ; aucun contrôle du client émetteur du jeton | **Deux verrous obligatoires** (README §2.2) : flow Keycloak `require-<APP>` (groupe LDAP) **et** contrôle backend `azp == KEYCLOAK_CLIENT_ID` + claim `groups` ∩ `KEYCLOAK_REQUIRED_GROUPS`. Les rôles internes de l'app restent possibles **en plus** |
| **Base de données** | Un PostgreSQL/PostGIS **par app** (pod `db`, ou conteneur `docker/docker-compose.yml` en local), identifiants injectés par la plateforme | Deux instances **partagées** (`postgres`, `postgis`) dans `infra/` ; une base **par développeur** (`dev_<UID>` / `gis_<UID>`), **un schéma par app** ; rôle non superutilisateur, `NOCREATEDB` |
| **Fichiers** | `MEDIA_ROOT` local au pod, ou MinIO (S3) provisionné par environnement ; `pyabcd` n'écrit que des temporaires dans `/tmp` | Tout fichier **utilisateur durable** passe par l'API **`storage`** ; volumes privés réservés au transitoire (README §3) |
| **Configuration** | Variables injectées par la plateforme : `CADRICIEL_PG_DB`, `CADRICIEL_PG_DB_SCHEMA`, `CADRICIEL_CLIENT_ORION_URL`, `CADRICIEL_API_URL`, `CADRICIEL_APP_URL`, `JWT_ISSUER_URI`, `KEYCLOAK_CLIENT_ID`… ; en local `.cadriciel/.store/.env` et `.env.system` | Un `.env` par app, **jamais commité**, écrit par `new-app.sh`, `create-app-client.sh`, `reset_url.sh`, `app-env.sh` (clés libres) ; noms imposés (`DB_*`, `POSTGIS_PASSWORD`, `KEYCLOAK_*`, `SCRIPT_NAME`, `DOMAIN`…) |
| **Frontend : config** | `scripts/processor.ts` génère `src/environments/environment.ts` et `assets/config.json` depuis les variables `CADRICIEL_CLIENT_*` ; en déploiement, l'entrypoint nginx de la plateforme écrit `assets/config/environment.json` | `nginx-entrypoint.sh` de l'app écrit au démarrage du conteneur un fichier lu par le navigateur (`assets/env.js` dans le gabarit) à partir de variables **non secrètes** |
| **Frontend : OIDC** | `angular-oauth2-oidc` (`AuthService`), `@cadriciel/core` (`ApplicationConfigService`, `UserService`, layout « cerema ») | `keycloak-js` dans le gabarit — mais **rien n'impose de changer de bibliothèque** : `angular-oauth2-oidc` fonctionne contre le Keycloak du lab |
| **Build & outillage** | Studio `studio.cerema.dev` (build **Kaniko** dans le cluster, registre OVH, déploiement par le studio ou le MCP Cadriciel `build_and_deploy`) ; CLI `.cadriciel/cli.js` (Node/**Bun**) et `start-*.sh` pour le devbox Cloudrun ; le **frontend n'a pas de Dockerfile** dans le dépôt (image générée par la plateforme) | `docker compose build` ; Dockerfiles **dans** le dépôt de l'app (`backend/Dockerfile`, `frontend/Dockerfile` multi-étapes Node → nginx) |
| **Statiques de l'API** | Servis par la plateforme ; Django ne les sert que si `DEBUG=True` | Rien ne les sert à la place de l'app : `whitenoise` dans l'image (§4.4) |
| **Traitements longs** | Ingress de la plateforme, `gunicorn --timeout 600` | Caddy sans délai de réponse par défaut, répartiteur `~/edge-router/` en `stream` (TLS passant) : seul le délai de gunicorn compte |
| **Contrôles avant déploiement** | CI GitLab de la plateforme | `validate-app.sh` (sûreté du Compose en liste blanche + portes de qualité), `app-test.sh` (tests backend dans un conteneur jetable), test E2E de cloisonnement (`runner/`) |
| **Règles de projet** | `.cadriciel/CONVENTIONS.md`, `frontend/CONVENTIONS.md` | `FEUILLE_DE_ROUTE.md` (format machine), `CLAUDE.md`, `AGENTS.md` (`_templates/regles/`), `lab-module.json` |
| **Interface** | Layout « cerema » (PrimeNG, logos Cerema) | Identité **Foyer** (README §2.4) pour les apps nées du gabarit |

### 1.2 Ce qui ne change pas

- Django + DRF + drf-spectacular, Angular standalone : le code métier se garde tel quel.
- Keycloak/OIDC dans les deux cas : jeton Bearer RS256, claims `email`, `sub`, `preferred_username`.
- Migrations Django jouées au démarrage du conteneur (`migrate --noinput`).
- PostgreSQL 16 / PostGIS 3 (le Cerema est en PostGIS 15-3.3 en local : compatible).

### 1.3 Ce qui disparaît côté lab

`kubernetes/`, `docker/docker-compose.yml` (son propre PostgreSQL, Keycloak Orion et pgAdmin),
la CI GitLab, `.cadriciel/` (CLI et `.store`), `start-backend.sh`, `start-frontend.sh`, la
dépendance à Bun. Ils peuvent rester dans le dépôt pour un aller-retour avec le Cerema, mais
**rien dans le lab ne doit les lire** (et `docker/docker-compose.yml` ne doit jamais être lancé
sur l'hôte du lab : il publierait un PostgreSQL et un Keycloak supplémentaires).

---

## 2. Démarche d'ensemble

Principe : **laisser le lab générer tout ce qui lui appartient** (ports, propriétaire, schéma,
client Keycloak, `.env`, `docker-compose.yml`, règles), puis **y verser le code Cerema** et
l'adapter. Ne jamais écrire à la main `.ports`, `.owners` ni le client Keycloak.

1. Scaffold de l'app dans le lab (§3.1) — `new-app.sh`, type **4 (Django + Angular)**.
2. Dépôt GitHub + sous-module (§3.2).
3. Copie du code Cerema dans le scaffold, en gardant les fichiers du lab (§3.3).
4. Adaptations backend (§4).
5. Adaptations frontend (§5).
6. Docker / Compose (§6).
7. Données, fichiers, rôles internes (§7).
8. Portes de qualité du lab (§8).
9. Déploiement et vérifications (§9).

La conversion touche une seule app (le dépôt de `<APP>`) : régime **linéaire** au sens de
`CLAUDE.md`, sauf si elle oblige à modifier `storage`, `infra/` ou `sso-lab/` (régime chantier).

---

## 3. Créer l'enveloppe de l'app dans le lab

### 3.1 Scaffold

Voie normale : `lab-admin` → Projets → « Nouveau projet » (type Django + Angular). Voie manuelle,
équivalente (README §2.1) :

```bash
# nom, type 4, ports auto (Entrée ×2), PAS de scaffold (n), groupes, instance (1=postgres, 2=postgis)
printf '<APP>\n4\n\n\nn\n<GROUPES>\n<1=postgres_2=postgis>\n' | bash scripts/new-app.sh --owner <UID>
```

Répondre **« n » à « Scaffolder le projet »** : le code Django/Angular généré serait aussitôt
remplacé par celui du Cerema, et le scaffold télécharge Django, Angular et leurs dépendances pour
rien. En contrepartie, `new-app.sh` ne pose alors **pas** `frontend/e2e/cloisonnement.spec.ts` :
le copier depuis le gabarit (§3.3). `--owner <UID>`, même pour le superutilisateur, inscrit l'app
dans `.owners` : c'est ce qui lui fait suivre le chemin « à portes » (validation, tests backend,
test de cloisonnement) au lieu du chemin historique sans test.

`new-app.sh` écrit `deploiement/<APP>/` (`docker-compose.yml`, `backend/Dockerfile`,
`backend/requirements.txt`, `frontend/Dockerfile`, `nginx.conf`, `nginx-entrypoint.sh`, `.env`,
`.keycloak-client-opts`, `FEUILLE_DE_ROUTE.md`, `CLAUDE.md`, `AGENTS.md`, `lab-module.json`,
`install.sh`, `install.bat`), une ligne dans `.owners` et `.ports`, et le schéma `<APP>` dans
`<DB_NAME>`, possédé par `<DB_USER>`.

> **Schéma.** Le schéma créé porte le nom de l'app. Si le code Cerema écrit son schéma **en dur**
> dans du SQL brut (cas de `pyabcd` : `pyabcd.kind`, `pyabcd.inputs`… et `CREATE SCHEMA pyabcd`
> dans `0001_initial`), le plus simple est de **nommer l'app comme ce schéma** (`<APP>` =
> `<SCHEMA>`). Sinon, voir §7.1.

### 3.2 Dépôt GitHub et sous-module

```bash
gh repo create <GITHUB_OWNER>/<APP> --private
LAB_GIT_AUTHOR_NAME="Prénom Nom" LAB_GIT_AUTHOR_EMAIL=<ADMIN_EMAIL> \
  bash scripts/app-register.sh <APP> https://github.com/<GITHUB_OWNER>/<APP>.git
```

(Fait d'un seul geste par `lab-admin` / le moteur.) `app-register.sh` n'accepte qu'une URL
`https://hôte/chemin`, sans identifiants. Si le dépôt Cerema doit garder son
historique, pousser plutôt l'historique Cerema dans ce dépôt **avant** la copie du §3.3, puis
committer la conversion par-dessus.

### 3.3 Verser le code Cerema dans le scaffold

**À garder du scaffold** (ils appartiennent au lab) :

```
deploiement/<APP>/
├── .env                          ← jamais commité, écrit par le cadriciel
├── .keycloak-client-opts         ← jamais commité
├── docker-compose.yml            ← à adapter (§6), pas à remplacer par celui du Cerema
├── FEUILLE_DE_ROUTE.md  CLAUDE.md  AGENTS.md  lab-module.json
├── frontend/e2e/cloisonnement.spec.ts
├── frontend/nginx.conf           ← à adapter (§5.4)
└── frontend/nginx-entrypoint.sh  ← à réécrire (§5.3)
```

**À remplacer par le code Cerema** : le contenu de `backend/` (y compris `manage.py`,
`requirements.txt`, `Dockerfile`, `entrypoint.sh`, `<DJANGO_PROJECT>/`) et le contenu de
`frontend/` hors fichiers ci-dessus.

```bash
cd deploiement/<APP>
rm -rf backend && cp -a <SOURCE_CEREMA>/backend ./backend
# frontend : copier sans écraser les fichiers du lab
rsync -a --exclude node_modules --exclude dist --exclude .angular \
      --exclude nginx.conf --exclude nginx-entrypoint.sh \
      <SOURCE_CEREMA>/frontend/ ./frontend/
# test de cloisonnement : copie inchangée du gabarit (absent sans scaffold)
mkdir -p frontend/e2e && cp ../../_templates/django-angular/frontend/e2e/cloisonnement.spec.ts frontend/e2e/
# install.sh / install.bat : à supprimer si lab-module.json passe à "install": null (§8.3)
# Hors build, à titre documentaire seulement (facultatif) :
#   <SOURCE_CEREMA>/{.cadriciel,kubernetes,docker,start-*.sh,nginx.conf}
```

Vérifier ensuite qu'**aucun** `.env`, `.env.*`, `.cadriciel/.store/` ni secret n'a été copié
(`git status --ignored`).

---

## 4. Backend Django

### 4.1 Variables d'environnement : lire les clés du lab

Le `settings.py` Cerema lit `CADRICIEL_PG_DB` (URI), `DB_PGPORT`, `CADRICIEL_PG_DB_SCHEMA`,
`JWT_ISSUER_URI` (URL de *discovery*), et charge `.cadriciel/.store/.env*`. Le lab fournit
`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` **ou** `POSTGIS_PASSWORD`, `DB_SCHEMA`,
`KEYCLOAK_ISSUER_URI`, `KEYCLOAK_CLIENT_ID`, `KEYCLOAK_REQUIRED_GROUPS`, `SCRIPT_NAME`.

Ajouter **en tête** de `<DJANGO_PROJECT>/settings.py`, juste après le chargement des `.env`
Cerema (qui sont absents dans le lab, donc sans effet), un bloc de correspondance. Il n'écrase
jamais une variable déjà posée : le même code reste déployable chez le Cerema.

```python
# ── Correspondance sso-lab → variables du cadriciel Cerema ──────────────────
# Dans le lab, le .env de l'app porte les clés du sso-lab (README §2.3). On les
# traduit dans les noms que lit la suite de ce fichier. Aucune n'écrase une
# variable déjà définie : déployé chez le Cerema, ce bloc ne fait rien.
def _lab_alias(cible, *sources):
    if os.getenv(cible):
        return
    for source in sources:
        if os.getenv(source):
            os.environ[cible] = os.environ[source]
            return

_lab_alias('DB_PGPORT', 'DB_PORT')
_lab_alias('CADRICIEL_PG_DB_SCHEMA', 'DB_SCHEMA')
# Instance postgis : le lab écrit POSTGIS_PASSWORD, jamais DB_PASSWORD.
_lab_alias('DB_PASSWORD', 'POSTGIS_PASSWORD')
# Préfixe Caddy de l'API (/<APP>-api), retiré par handle_path avant Django.
_lab_alias('FORCE_SCRIPT_NAME', 'SCRIPT_NAME')
```

Puis, plus bas :

```python
FORCE_SCRIPT_NAME = os.getenv('FORCE_SCRIPT_NAME') or None
STATIC_URL = f"{FORCE_SCRIPT_NAME or ''}/static/"
```

Et dans `.env` de l'app (clés libres : `bash scripts/app-env.sh set <APP> <CLÉ> <VALEUR>` ;
`app-env.sh` refuse les clés gérées par le cadriciel — `DB_*`, `KEYCLOAK_*`, `SECRET_KEY`,
`SCRIPT_NAME`…) :

```dotenv
CADRICIEL_AUTH_STRATEGY=keycloak     # jamais « guest » dans le lab : AllowAny partout
DEBUG=False                          # le défaut Cerema est True !
```

> ⚠️ Le `settings.py` Cerema met `DEBUG=True` par défaut, et `SECRET_KEY` a une valeur par défaut
> publique (doc Cerema 09 § 3.2) : une app qui ne les reçoit pas démarre sans erreur, en mode
> développement. Le `.env` du scaffold pose déjà `DEBUG=False` et une `SECRET_KEY` aléatoire :
> ne pas les retirer.
>
> ⚠️ `settings.py` charge `backend/.env.local` et `.cadriciel/.store/.env*` **en priorité** sur les
> variables du conteneur. Aucun de ces fichiers ne doit entrer dans l'image : vérifier
> `backend/.dockerignore` (`.env*`, `.cadriciel/`).

### 4.2 Authentification : ajouter les deux contrôles du lab

`<DJANGO_PROJECT>/cadriciel/auth/custom_jwt_auth.py` (classe `CustomJWTAuthentication`) décode
le jeton avec des clés chargées **à l'import de `settings.py`** (requête HTTP vers la *discovery*
au démarrage) et **n'impose ni `azp` ni groupe**. Dans le lab, c'est un trou : tout compte du
realm obtient un jeton via `admin-cli` (README §2.2, « Pourquoi `azp` et pas `aud` »).

Remplacer le corps de la classe en **gardant son contrat** (le code Cerema lit
`request.user.get('email')`, `request.user.get('sub')`, `request.user.email` :
l'objet utilisateur doit continuer d'exposer `.get()` et les attributs) :

```python
import logging
from types import SimpleNamespace

import jwt
from django.conf import settings
from jwt import PyJWKClient, PyJWKClientError, InvalidTokenError
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

logger = logging.getLogger(__name__)


class _Utilisateur(SimpleNamespace):
    """Objet utilisateur attendu par le code Cerema : claims accessibles par
    .get('email') et par attribut (request.user.email)."""
    is_authenticated = True
    is_active = True

    def __init__(self, claims):
        super().__init__(**claims)
        self._jwt_data = claims
        self.pk = claims.get('email')

    def get(self, cle, defaut=None):
        return self._jwt_data.get(cle, defaut)

    def __getattr__(self, nom):          # claim absent → None, comme avant
        return None


class CustomJWTAuthentication(BaseAuthentication):
    """Jeton Keycloak du realm ssolab : signature (JWKS du realm), puis les deux
    contrôles imposés par le lab — client émetteur (azp) et groupe LDAP."""

    _jwks = None

    @classmethod
    def _client_jwks(cls):
        if cls._jwks is None:
            # KEYCLOAK_ISSUER_URI : l'issuer PUBLIC (https://<DOMAIN>/auth/realms/ssolab),
            # que reset_url.sh écrit dans le .env de chaque app. Clés chargées à la
            # première requête, pas à l'import de settings.py.
            issuer = settings.KEYCLOAK_ISSUER_URI.rstrip('/')
            cls._jwks = PyJWKClient(f'{issuer}/protocol/openid-connect/certs', cache_keys=True)
        return cls._jwks

    def authenticate(self, request):
        entete = get_authorization_header(request).decode('utf-8')
        if not entete.lower().startswith('bearer '):
            return None
        jeton = entete.split(None, 1)[1]
        try:
            cle = self._client_jwks().get_signing_key_from_jwt(jeton)
            claims = jwt.decode(jeton, cle.key, algorithms=['RS256'],
                                options={'verify_exp': True, 'verify_aud': False})
        except (InvalidTokenError, PyJWKClientError) as exc:
            raise AuthenticationFailed(f'Jeton invalide : {exc}') from exc

        if claims.get('azp') != settings.KEYCLOAK_CLIENT_ID:
            raise AuthenticationFailed(
                f"Jeton émis pour un autre client que '{settings.KEYCLOAK_CLIENT_ID}'.")
        requis = {g.strip() for g in settings.KEYCLOAK_REQUIRED_GROUPS.split(',') if g.strip()}
        if requis and not requis & set(claims.get('groups') or []):
            raise AuthenticationFailed(
                f"Accès réservé aux membres de : {', '.join(sorted(requis))}.")
        if not claims.get('email'):
            raise AuthenticationFailed("Jeton sans claim 'email'.")
        return _Utilisateur(claims), jeton

    def authenticate_header(self, request):
        return 'Bearer'
```

Dans `settings.py` :

```python
KEYCLOAK_ISSUER_URI = os.getenv('KEYCLOAK_ISSUER_URI', '')   # écrit par reset_url.sh
KEYCLOAK_CLIENT_ID = os.getenv('KEYCLOAK_CLIENT_ID', '<APP>')
KEYCLOAK_REQUIRED_GROUPS = os.getenv('KEYCLOAK_REQUIRED_GROUPS', '')
```

et **supprimer** (ou neutraliser derrière `if os.getenv('JWT_ISSUER_URI'):`) le bloc qui interroge
la *discovery* et `load_keycloak_keys()` à l'import. La doc Cerema le constate elle-même (02
§ 5.3) : « les clés sont lues au démarrage de chaque worker » — un Keycloak indisponible au
démarrage du conteneur (cas courant quand tout le lab redémarre) laisse l'API refuser tous les
jetons jusqu'au redémarrage suivant, et une rotation de clé du realm fait de même.

> **`KEYCLOAK_ISSUER_URI` est l'issuer public**, pas `http://keycloak:8080/…` (valeur du
> `.env` scaffoldé, que `reset_url.sh` remplace par `https://<DOMAIN>/auth/realms/ssolab`, comme pour
> toutes les apps du lab). Le backend joint donc Keycloak **par le domaine** : il faut que le
> conteneur résolve `<DOMAIN>` et lui fasse confiance — vrai dans le lab réel (DNS public,
> certificat Let's Encrypt), comme pour `storage` ou `carto-lab`.

Le backend Cerema lit aussi `realm_access.roles` : **ces rôles n'autorisent rien** dans l'app
(ses rôles sont en base, doc 02 § 4.9). Rien à créer dans le realm `ssolab`.

Différences de comportement à connaître :

- l'ancienne classe rendait `None` sur un jeton invalide (requête anonyme, puis 401/403 selon la
  vue) ; celle-ci lève `AuthenticationFailed` (401 explicite). Vérifier les vues en `AllowAny`.
- `requirements.txt` : ajouter `PyJWT>=2.8` s'il n'y est pas (il y est via
  `djangorestframework-simplejwt`) ; `djangorestframework-simplejwt` n'est plus nécessaire si plus
  rien ne l'importe.
- Swagger : la config OAuth2 de drf-spectacular doit pointer vers
  `https://<DOMAIN>/auth/realms/ssolab/protocol/openid-connect/{auth,token}` (clés
  `KEYCLOAK_PUBLIC_URL` + `KEYCLOAK_REALM` du `.env`, comme `_templates/django-angular/backend/config/settings.py`).

### 4.3 Hôtes, CORS, proxy

Tout passe par le même domaine (`https://<DOMAIN>/<APP>/` appelle `https://<DOMAIN>/<APP>-api/`) :
**pas de CORS** à ouvrir.

```python
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
USE_X_FORWARDED_HOST = True
```

`ALLOWED_HOSTS=*` est posé par le scaffold ; la logique Cerema dérivée de `CADRICIEL_API_URL` /
`CADRICIEL_APP_URL` reste inactive (variables absentes).

### 4.4 Fichiers statiques

Le `urls.py` Cerema ne sert `/static/` (assets du Swagger, admin Django) **que si
`DEBUG=True`** ; hors plateforme, la doc Cerema confie ce rôle au reverse proxy (02 § 4.8). Caddy
ne voit pas le système de fichiers du conteneur : dans le lab, c'est `whitenoise` qui les sert.

```python
MIDDLEWARE.insert(1, 'whitenoise.middleware.WhiteNoiseMiddleware')   # après SecurityMiddleware
```

```text
# requirements.txt
whitenoise>=6.7
```

Garder `RUN python manage.py collectstatic --noinput` dans le Dockerfile. Contrôle :
`https://<DOMAIN>/<APP>-api/static/drf_spectacular_sidecar/swagger-ui-dist/swagger-ui.css` → 200.

### 4.5 Tâches asynchrones en *loopback*

Les apps Cerema qui relancent leur propre API en HTTP (ex. `pyabcd`, `ASYNC_LOOPBACK_URL`, défaut
`http://127.0.0.1:8000`) le font avec le jeton de l'utilisateur (donc le même `azp`) — mais **avec
le chemin que le navigateur a envoyé**, qui porte le préfixe public `/<APP>-api`. Le rappel part
directement sur gunicorn : Django répond 404 (`Not Found: /<APP>-api/<APP>-api/api/v1/…` dans les
journaux, constaté à l'essai). Retirer le préfixe avant l'appel, là où l'URL est construite (pour
`pyabcd` : `api/v1/tasks/async_*_task.py`, `url = f"{base_url}{path}"`) :

```python
# api/v1/tasks/chemin_local.py
from django.conf import settings

def chemin_local(path: str) -> str:
    """Chemin public (/<APP>-api/api/v1/…) → chemin local (/api/v1/…) ; inchangé sans préfixe."""
    prefixe = (getattr(settings, 'FORCE_SCRIPT_NAME', None) or '').rstrip('/')
    if prefixe and (path == prefixe or path.startswith(prefixe + '/')):
        return path[len(prefixe):] or '/'
    return path
```

et `url = f"{base_url}{chemin_local(path)}"` dans chaque tâche. Sans préfixe (plateforme Cerema),
rien ne change.

Garder le réglage gunicorn du Dockerfile Cerema (`--worker-class gthread --workers 2 --threads 4
--timeout 600`, doc 01 § 7.4) : le thread de calcul occupe un worker plusieurs minutes. Ne pas lui
substituer les valeurs du `gunicorn.conf.py` du gabarit — mais lui **ajouter** sa parade
`SCRIPT_NAME` (§4.6).

Deux limites du modèle Cerema restent vraies dans le lab : **une seule instance d'API** (les
tâches vivent dans le processus), et les tâches en cours sont **perdues au redémarrage du
conteneur** — or `setup2.sh <APP>` et `app-restart.sh <APP>` le redémarrent. Ne pas redéployer
pendant une campagne de calcul.

---

### 4.6 gunicorn et `SCRIPT_NAME` (sinon : 500 sur tout)

Le `.env` du lab porte `SCRIPT_NAME=/<APP>-api`. **gunicorn lit lui-même cette variable** et
rejette toute requête dont le chemin ne commence pas par elle — or Caddy retire ce préfixe avant
de transmettre. Résultat constaté à l'essai : **500 sur chaque appel**, et dans les journaux
`Request path '/api/…' does not start with SCRIPT_NAME '/<APP>-api'`. Le gabarit du lab règle ce
cas dans son `gunicorn.conf.py` ; l'app convertie doit en faire autant :

```python
# backend/gunicorn.conf.py
import os

def post_worker_init(worker):
    # Django a déjà lu SCRIPT_NAME (FORCE_SCRIPT_NAME) : on la retire pour gunicorn seul.
    os.environ.pop('SCRIPT_NAME', None)
```

```dockerfile
CMD ["gunicorn", "-c", "gunicorn.conf.py", "--bind", "0.0.0.0:8000", "--worker-class", "gthread", \
     "--workers", "2", "--threads", "4", "--timeout", "600", "<DJANGO_PROJECT>.wsgi:application"]
```

---

## 5. Frontend Angular

### 5.1 Où l'app Cerema lit sa configuration

`src/main.ts` fusionne au démarrage `assets/config.json` (produit par `processor.ts`) puis
**`assets/config/environment.json`** (écrit en déploiement par l'entrypoint nginx de la
plateforme, depuis les `CADRICIEL_CLIENT_*`). Clés lues par le code : `orionUrl`, `clientId`,
`redirectUri`, `deconnexionUri`, `serverApiUrl`, `homePath`, `redirectPage`.

On garde ce mécanisme : **c'est le `nginx-entrypoint.sh` du lab qui écrit
`assets/config/environment.json`**, à la place de l'entrypoint de la plateforme. Aucun code Angular
de configuration n'est à réécrire.

### 5.2 Valeurs dans le lab

| Clé | Valeur dans le lab |
|---|---|
| `orionUrl` | `https://<DOMAIN>/auth/realms/ssolab` (issuer public) |
| `clientId` | `<APP>` |
| `redirectUri` | `https://<DOMAIN>/<APP>/login` (la route `login` de l'app Cerema ; chez le Cerema : `CADRICIEL_CLIENT_REDIRECT_URI`) |
| `deconnexionUri` | `https://<DOMAIN>/<APP>/logout` (jamais la racine du domaine, qui n'est pas une URI de retour du client) |
| `serverApiUrl` | `https://<DOMAIN>/<APP>-api` (`main.ts` y ajoute `/api`) |
| `homePath`, `redirectPage` | inchangés (`/`, `/app`…) |

Côté Keycloak, rien à ajouter : `create-app-client.sh` autorise `https://<DOMAIN>/<APP>/*` (donc
`/login` et `/logout`) et l'origine `https://<DOMAIN>`. **Exception — le bouton « Authorize » du
Swagger** revient sur `https://<DOMAIN>/<APP>-api/swagger/oauth2-redirect.html`, hors de ce motif ;
pour l'app d'un développeur, `--redirect-path` n'est pas une option autorisée dans
`.keycloak-client-opts` (`validate-app.sh`). Utiliser le Swagger en collant un jeton, ou faire
ajouter l'URI par le superutilisateur.

### 5.3 `frontend/nginx-entrypoint.sh` (remplace celui du scaffold)

```sh
#!/bin/sh
# Écrit la configuration runtime lue par src/main.ts (assets/config/environment.json),
# comme le faisait l'entrypoint nginx de la plateforme Cerema. Aucune valeur secrète :
# ce fichier est servi au navigateur.
set -e
DIR=/usr/share/nginx/html/assets/config
mkdir -p "$DIR"
cat > "$DIR/environment.json" << JSON
{
  "runtime":        true,
  "orionUrl":       "${KEYCLOAK_PUBLIC_URL}/realms/${KEYCLOAK_REALM:-ssolab}",
  "clientId":       "${KEYCLOAK_CLIENT_ID}",
  "redirectUri":    "https://${DOMAIN}/<APP>/login",
  "deconnexionUri": "https://${DOMAIN}/<APP>/logout",
  "serverApiUrl":   "https://${DOMAIN}/<APP>-api"
}
JSON
chmod 644 "$DIR/environment.json"
# main.ts lit d'abord assets/config.json : garantir son existence (doc Cerema 02 § 4.5).
[ -f /usr/share/nginx/html/assets/config.json ] || echo '{"runtime": true}' > /usr/share/nginx/html/assets/config.json
echo "[nginx] environment.json généré."
```

Clés en **camelCase**, exactement celles-ci : une clé mal nommée ou vide donne la « navigation
morte » décrite par la doc Cerema (01 § 7.1) — la page d'accueil s'affiche, les clics ne font rien,
une URL profonde retombe à la racine.

(`KEYCLOAK_PUBLIC_URL` vaut déjà `https://<DOMAIN>/auth` : `reset_url.sh` le tient à jour.
`KEYCLOAK_REALM` n'est **pas** dans le `.env` d'une app : le défaut `ssolab` du script s'applique.)

### 5.4 `frontend/nginx.conf` : servir sous `/<APP>/`

Caddy retire le préfixe (`handle_path`) : nginx sert à la racine, mais le navigateur doit
résoudre les ressources sous `/<APP>/`. Partir du `nginx.conf` du scaffold et ajouter la
compression du Cerema si souhaité :

```nginx
server {
    listen 80;
    root /usr/share/nginx/html;
    index index.html;

    location / {
        try_files $uri $uri/ /index.html;
        sub_filter '<base href="/">' '<base href="/<APP>/">';
        sub_filter_once on;
    }
    location = /assets/config/environment.json {
        expires 0;
        add_header Cache-Control "no-cache, no-store, must-revalidate";
    }
    location ~* \.(js|css|woff2?|ttf|eot|svg|png|ico)$ {
        expires 7d;
        add_header Cache-Control "public, no-transform";
    }
    gzip on;
    gzip_types text/plain text/css application/json application/javascript image/svg+xml;
    add_header X-Frame-Options SAMEORIGIN;
    add_header X-Content-Type-Options nosniff;
    add_header Referrer-Policy strict-origin-when-cross-origin;
}
```

À vérifier dans le code Angular, parce que la réécriture de `<base href>` ne les couvre pas :

- chemins **absolus** vers les ressources (`'/assets/…'`, `url(/assets/…)` en SCSS) → les rendre
  relatifs (`'assets/…'`) ;
- `window.location.origin` utilisé comme URL de l'app (ex. défaut de `redirectUri` dans
  `AuthService`) → utiliser `document.baseURI` ;
- navigations `window.location.href = '/…'` → passer par le `Router` ;
- URL **fabriquées pour être partagées ou envoyées au serveur** à partir de
  `window.location.origin` : elles perdent le préfixe `/<APP>/`. Cas réels dans `pyabcd` : le lien
  « copier l'URL avec les filtres » (`filter_service.ts`) et le `base_url` envoyé à
  `/v1/batgenerateaccesskeys` pour les clés d'accès public (`group-kind-selector.component.ts`).
  Remplacer par `new URL(chemin_relatif, document.baseURI)` et
  `document.baseURI.replace(/\/$/, '')`.

- `window.location.pathname` repris comme **route Angular** (`router.navigateByUrl(pathname)`) :
  sous `/<APP>/`, ce chemin porte déjà le préfixe et le routeur l'ajoute une seconde fois. Cas réel
  dans `pyabcd` (`AuthService.consumeRedirectUrl`) : retour de déconnexion sur
  `/<APP>/<APP>/logout`, et même défaut sur un lien profond ouvert avec une session active.
  Retirer le préfixe du `<base href>` :
  ```ts
  const cheminSousLaBase = (pathname: string): string => {
      const base = new URL(document.baseURI).pathname.replace(/\/+$/, '');
      return base && (pathname === base || pathname.startsWith(base + '/'))
          ? pathname.slice(base.length) || '/' : pathname;
  };
  ```

Recherche utile : `grep -rnE "['\"(]/assets/|url\(/|location\.(origin|pathname)|location\.href\s*=\s*['\"]/" frontend/src`.

### 5.4 bis L'entrée de l'app doit lancer la connexion

Le test de cloisonnement du lab (§8.2) ouvre `https://<DOMAIN>/<APP>/` et y attend **le formulaire
Keycloak** (le gabarit du lab démarre en `login-required`). Une app Cerema ouvre souvent sur une
page d'accueil **publique** : le formulaire n'apparaît jamais, et les trois cas du test échouent
(constaté à l'essai : dépassement de délai, puis « non-membre » en échec). Faire pointer la racine
vers une route protégée, la page publique restant servie à son adresse :

```ts
// app.routes.ts — avant : { path: '', redirectTo: 'home', pathMatch: 'full' }
{ path: '', redirectTo: 'app', pathMatch: 'full' },   // route protégée par l'AuthGuard
```

### 5.5 Contournements propres à la plateforme Cerema

Supprimer les contournements qui supposent les sous-domaines `app-…` / `api-…`. Exemple dans
`pyabcd` : `PyabcdApplicationConfigService` remplace `app-` par `api-` dans l'URL de l'API. Dans le
lab l'URL est déjà absolue et correcte ; la substitution deviendrait fausse dès qu'un chemin
contient « app- ». Revenir au `ApplicationConfigService` de `@cadriciel/core` (retirer le
`{ provide: ApplicationConfigService, useClass: … }` de `app.config.ts`).

### 5.6 Bibliothèques

- `@cadriciel/core` est publié sur npmjs.org : il s'installe sans registre privé. À garder.
- `angular-oauth2-oidc` fonctionne contre le Keycloak du lab (code + PKCE, client public). Passer à
  `keycloak-js` (gabarit du lab) **n'est pas nécessaire**.
- `scope: 'openid profile email'` : le claim `groups` est ajouté par le mapper du realm `ssolab`,
  rien à demander de plus.

### 5.7 `frontend/Dockerfile` (le Cerema n'en a pas)

Le build Cerema passe par `bunx` et `processor.ts`, qui demande `--experimental-strip-types`
(Node ≥ 22.6). Sans Bun :

```dockerfile
# ── Étape 1 : compilation ──────────────────────────────────
FROM node:22-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# processor.ts génère app.routes.gen.ts et environment.ts (sans .env : {"runtime": true}).
# `npm run build` appelle `bunx ng build` : les deux étapes sont lancées sans Bun.
RUN npm run generate && npx ng build

# ── Étape 2 : nginx ─────────────────────────────────────────
FROM nginx:alpine
COPY --from=build /app/dist/<ANGULAR_PROJECT>/browser /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY nginx-entrypoint.sh /docker-entrypoint.d/40-env-config.sh
RUN chmod +x /docker-entrypoint.d/40-env-config.sh
EXPOSE 80
```

`frontend/.dockerignore` : au minimum `node_modules`, `dist`, `.angular`, `**/.env*` (un
`node_modules` de poste écraserait celui de `npm ci`, un `.env` serait recopié par `processor.ts`
dans `assets/config.json`). C'est la recette de la doc Cerema (02 § 4.5), au contexte de build
près : `./frontend` ici, la racine du dépôt là-bas.

Le build échoue sans erreur de code si le bundle dépasse les `budgets` de `angular.json` (doc 01
§ 8) : c'est un réglage de l'app, pas du lab.

> **RAM.** Un build Angular de cette taille dépasse souvent 1,5 Go : renseigner
> `resources.build_ram_mb` dans `lab-module.json` (§8.3) et, si besoin,
> `ENV NODE_OPTIONS=--max-old-space-size=3072` dans l'étape de build.

---

## 6. Docker et Compose

### 6.1 `backend/Dockerfile`

Le Dockerfile Cerema convient presque tel quel (Python 3.12, GDAL, `collectstatic`, `entrypoint.sh`
qui joue `migrate`, gunicorn). Deux points :

- il installe `libgdal-dev gcc g++` : **garder** si l'app utilise GDAL (et alors `<INSTANCE>` =
  `postgis`) ;
- `ENV DJANGO_SETTINGS_MODULE=<DJANGO_PROJECT>.settings` et
  `CMD [... "<DJANGO_PROJECT>.wsgi:application"]` : vérifier le nom du paquet ;
- `CMD` : ajouter `-c gunicorn.conf.py` (§4.6) ;
- `psql` n'est pas dans `python:3.12-slim` : ajouter `postgresql-client` à l'`apt-get install` si
  l'on veut jouer le SQL hors migrations depuis le conteneur (§7.1 bis).

### 6.2 `docker-compose.yml`

Garder celui du scaffold (il respecte déjà la liste blanche de `scripts/lib/validate_compose.py`).
N'y toucher que pour ce que l'app exige vraiment. Forme attendue :

```yaml
networks:
  sso-net: { external: true, name: sso-lab_sso-net }
  dev-net: { external: true, name: dev-net }

services:
  backend:
    build: ./backend
    container_name: <APP>-backend
    restart: unless-stopped
    env_file: .env
    ports:
      - "${LAB_BIND_ADDR:-127.0.0.1}:<PORT_BACK>:8000"
    networks: [sso-net, dev-net]
    labels:
      caddy: "${DOMAIN}"
      caddy.handle_path: "/<APP>-api/*"
      caddy.handle_path.reverse_proxy: "{{upstreams 8000}}"

  frontend:
    build: ./frontend
    container_name: <APP>-frontend
    restart: unless-stopped
    environment:          # variables NON secrètes lues par nginx-entrypoint.sh — jamais env_file ici
      DOMAIN: ${DOMAIN:-}
      KEYCLOAK_CLIENT_ID: ${KEYCLOAK_CLIENT_ID:-}
      KEYCLOAK_PUBLIC_URL: ${KEYCLOAK_PUBLIC_URL:-}
      KEYCLOAK_REALM: ${KEYCLOAK_REALM:-}
    ports:
      - "${LAB_BIND_ADDR:-127.0.0.1}:<PORT_FRONT>:80"
    networks: [sso-net]
    labels:
      caddy: "${DOMAIN}"
      caddy.handle_path: "/<APP>/*"
      caddy.handle_path.reverse_proxy: "{{upstreams 80}}"
```

Interdits par `validate-app.sh` (refus, pas avertissement) : `privileged`, `cap_add`, `devices`,
`network_mode`, montage de `docker.sock`, *bind mount* hors du dossier de l'app, réseau externe
autre que `dev-net` / `sso-net`, port absent de la ligne `.ports` ou lié à `0.0.0.0` en dur,
`container_name` qui ne commence pas par `<APP>-`, second site Caddy, chemin Caddy autre que
`/<APP>` ou `/<APP>-api`. **Ne pas** reprendre les services `postgres`, `keycloak`, `pgadmin` du
`docker/docker-compose.yml` Cerema.

Un worker séparé (Celery…) est un service supplémentaire sans port ni label Caddy, sur `dev-net`
seulement, `container_name: <APP>-worker`, image construite depuis `./backend`.

---

## 7. Données, fichiers, rôles

### 7.1 Schéma PostgreSQL

Le lab règle `search_path=<SCHEMA>,public` par l'option de connexion. Deux cas :

- **ORM Django seul** : rien à faire, les tables vont dans le schéma de l'app.
- **SQL brut qualifié** (`pyabcd.kind`, `CREATE SCHEMA pyabcd` dans une migration…) : le rôle
  `<DB_USER>` n'a pas le droit `CREATE` sur la base ; `CREATE SCHEMA IF NOT EXISTS <SCHEMA>` ne
  passe que si le schéma existe déjà (le lab l'a créé au scaffold). D'où la règle du §3.1 : **app
  nommée comme le schéma**. À défaut, remplacer le nom en dur par `settings.DB_SCHEMA` dans le SQL
  (migrations comprises), et faire créer le schéma voulu par `ensure-schemas.sh`
  (`infra/init*/00_schemas.sql`, fichier partagé : architecte seul).

Extensions : `postgis`, `pg_trgm`… ne peuvent pas être créées par un rôle non superutilisateur.
Sur l'instance `postgis`, `postgis` est présente ; toute autre extension (`CREATE EXTENSION` dans
une migration ou un `.sql` du code, ex. `pg_trgm` exigé par un `excel_sql_functions.sql`) doit être
**posée par l'administrateur de l'instance** et la migration rendue tolérante
(`CREATE EXTENSION IF NOT EXISTS` qui n'échoue pas si l'extension existe).

### 7.1 bis SQL d'installation hors migrations

Certaines apps Cerema exigent du SQL qu'**aucune migration** ne pose : la doc de déploiement de
l'app le dit (pour `pyabcd`, doc 01 étape 2 bis et 09 § 2.1 : l'extension `pg_trgm` et la
bibliothèque `excel_sql_functions.sql` du moteur de calcul ; sans elles, les calculs retombent
**sans le dire** sur le moteur Python, plus lent). Dans le lab :

```bash
# 1. Premier déploiement : migrate crée le schéma <SCHEMA>.
bash scripts/setup2.sh <APP> --yes

# 2. Extension : par le superutilisateur de l'instance (le rôle de l'app ne le peut pas).
#    Instance postgis → conteneur dev-postgis, rôle gisuser ; postgres → dev-postgres, devuser.
docker exec dev-postgis psql -U gisuser -d <DB_NAME> -v ON_ERROR_STOP=1 \
  -c "CREATE EXTENSION IF NOT EXISTS pg_trgm;"

# 3. Bibliothèque SQL : avec le rôle de l'app, pour que ses objets lui appartiennent.
docker exec -i <APP>-backend sh -c 'PGPASSWORD="${DB_PASSWORD:-$POSTGIS_PASSWORD}" \
  psql -h "$DB_HOST" -U "$DB_USER" -d "$DB_NAME" -v ON_ERROR_STOP=1' \
  < deploiement/<APP>/backend/<CHEMIN_DU_FICHIER_SQL>
```

(`psql` doit exister dans l'image backend : sinon ajouter `postgresql-client` au Dockerfile, ou
jouer le fichier depuis l'hôte avec les identifiants de `infra/dev-roles.env`.) À rejouer à chaque
release qui modifie le fichier. Vérification : `\dx pg_trgm`, `\df <SCHEMA>.excel_*`.

### 7.1 ter Migrations irréversibles

Le conteneur joue `migrate` à chaque démarrage, et une app Cerema peut porter des migrations
**irréversibles** (`pyabcd` : `0015`, `0031` qui supprime toutes les cartes chargées — doc 01
§ 7.6). Avant tout déploiement qui en apporte, sauvegarder : `bash scripts/backup.sh --local`
(toutes les bases, format `pg_dump -Fc`, restaurables une à une).

### 7.2 Données initiales

`migrate` joue les migrations Cerema telles quelles. Les exports SQL de reprise (s'il y en a,
ex. `migrations/data/*.sql`) se rejouent **à la main** dans `<DB_NAME>` avec le rôle de l'app,
jamais par une migration (règle du cadriciel Cerema, et du lab).

### 7.3 Rôles internes et premier administrateur

Les rôles applicatifs Cerema (`GUEST`…`ADMIN`, tables `roles` / `profil` / `users`) **restent** :
ils s'ajoutent aux deux verrous du lab. Deux réglages :

- la liste des comptes administrateurs seedés par `0001_initial` (`ADMINS = [...]` dans `pyabcd`)
  → `ADMINS = ["<ADMIN_EMAIL>"]`, l'email **du compte LDAP du lab** ;
- `users.orion_id` reçoit le `sub` du realm `ssolab` à la première connexion : une base reprise du
  Cerema garde les anciens `sub` — les recréer par email, pas par `orion_id`.

### 7.4 Fichiers utilisateurs

Règle du lab (README §3) : **tout fichier utilisateur durable passe par `storage`**. Commencer par
lire ce que l'app écrit réellement (doc Cerema 09 § 6) : `pyabcd`, par exemple, n'écrit rien dans
`MEDIA_ROOT` et n'emploie pas MinIO — seulement des temporaires dans `/tmp`, **rien à faire**. Une
app Cerema qui écrit dans `MEDIA_ROOT` ou dans le MinIO de la plateforme :

- contenu **transitoire** (exports, fichiers de calcul supprimés ensuite) : volume nommé du projet,
  non `external`, monté sur `MEDIA_ROOT` — accepté ;
- contenu **durable** (photos, pièces jointes, imports conservés) : à migrer vers l'API `storage`
  (compte de service `<APP>-admin` via `.keycloak-service-account-roles` vide, ou forward du jeton
  avec `KEYCLOAK_TRUSTED_CLIENTS` côté `storage`). C'est le poste le plus long de la conversion ;
  le traiter comme un lot à part de `FEUILLE_DE_ROUTE.md`.

### 7.5 Flux sortants

Les appels de l'app vers des services publics (Albert, référentiels IGN, BAN, BDNB, DPE…) partent
des conteneurs du lab sans filtrage propre à l'app ; la doc Cerema en donne la liste (09 § 7) et,
pour `pyabcd`, un contrôle (`docker exec -w /app <APP>-backend python pyabcd/thermal_balance/check_outbound.py`).

### 7.6 Groupes LDAP

`<GROUPES>` doit exister dans `sso-lab/ldap/init.ldif` (avec `e2e_member` membre, sinon le test
de cloisonnement casse en silence). Un nouveau groupe est aussi à ajouter aux apps ouvertes à
« tous les groupes » (`storage`, `code-route`, `oauth-hub` — README §2.5).

---

## 8. Portes de qualité du lab

`validate-app.sh --quality-only <APP>` doit passer avant tout déploiement.

### 8.1 `FEUILLE_DE_ROUTE.md`

Garder le fichier du scaffold et y décrire la conversion, au format machine :

```markdown
## Commande de test
python manage.py test

## Lot 1 — Socle livré par le gabarit   ·   statut : livré
...

## Lot 2 — Conversion depuis le cadriciel Cerema   ·   statut : en cours
**Objectif :** <APP_TITLE> démarre dans le lab, authentifié par le realm ssolab et réservé à <GROUPES>.
**Tâches :**
- [ ] settings : correspondance des variables, FORCE_SCRIPT_NAME, whitenoise, DEBUG=False
- [ ] CustomJWTAuthentication : JWKS lu à la première requête, contrôles azp et groupes
- [ ] gunicorn.conf.py (SCRIPT_NAME), préfixe retiré des rappels internes
- [ ] racine de l'app vers une route protégée (test de cloisonnement)
- [ ] frontend : nginx-entrypoint (environment.json), base href /<APP>/, Dockerfile
- [ ] ADMINS = ["<ADMIN_EMAIL>"]
- [ ] fichiers durables : <transitoires | migrés vers storage | lot suivant>
**Tests à passer avant de clore le lot :**
- [ ] `python manage.py test` passe (app-test.sh)
- [ ] un compte hors <GROUPES> reçoit 401 sur /<APP>-api/api/v1/… et est refusé à la connexion
- [ ] test de cloisonnement vert
**Vérifié le :** <date + ce qui a été lancé>
```

**Commande de test** : `app-test.sh` la lance dans un conteneur jetable sur `dev-net`, avec un rôle
transitoire `CREATEDB`. Si les tests Cerema exigent une base ou un réseau qui n'existent pas dans
le lab (le lanceur sans base de `pyabcd`, par exemple), mettre ici la commande qui passe
réellement (`python run_pure_tests.py -q`), ou `aucune` en le justifiant — jamais une commande
rouge en sachant qu'elle l'est. Si la suite d'origine porte déjà des tests rouges (à l'essai, 4
tests de `pyabcd` sur 1 589 l'étaient avant toute conversion, dont un qui lit `.doc/`, hors du
contexte de build), `app-test.sh` arrête le déploiement : mettre une sélection verte, et
**nommer** dans la feuille de route les tests rouges hérités, à corriger dans un lot dédié.

### 8.2 Test de cloisonnement

`frontend/e2e/cloisonnement.spec.ts` est la copie du gabarit, **inchangée** (le runner joue
toujours le gabarit). Il vérifie qu'un compte membre entre et qu'un compte hors groupe est refusé,
au premier login comme avec une session SSO déjà active. Il suppose que l'entrée de l'app lance la
connexion (§5.4 bis).

### 8.3 `lab-module.json`

```json
{
  "schema": 1,
  "name": "<APP>",
  "label": "<APP_TITLE>",
  "description": "Application convertie depuis le cadriciel Cerema.",
  "category": "application",
  "required": false,
  "requires": {
    "modules": [ { "name": "storage", "interface": "1" } ],
    "system": [],
    "domain": false
  },
  "resources": { "build_ram_mb": 3000, "heavy_build": true },
  "settings": [],
  "groups": ["<GROUPE_1>", "<GROUPE_2>"],
  "install": null
}
```

(`requires.modules` : retirer `storage` si l'app n'y écrit pas. `install: null` sauf script
d'installation hôte, qui n'est de toute façon pas joué pour l'app d'un développeur — et alors
**supprimer** les `install.sh` / `install.bat` posés par `new-app.sh`.)

### 8.4 `CLAUDE.md` / `AGENTS.md`

Ceux du scaffold (règles imposées du lab). Les `CLAUDE.md` / `AGENTS.md` / `.github/` venus du
Cerema (ex. passerelle `ai_wrapper` qui interdit le terminal) ne s'appliquent pas dans un espace de
travail du lab : les déplacer sous `docs/cerema/` ou les fusionner à la main, sans écraser les
règles du lab.

---

## 9. Déployer et vérifier

```bash
# 1. Pousser le dépôt de l'app, puis aligner le sous-module (déploiement = commit présent sur origin)
git -C deploiement/<APP> push
bash scripts/app-sync.sh <APP>

# 2. Contrôles
bash scripts/validate-app.sh <APP>          # sûreté (app d'un dev) + portes de qualité
bash scripts/lab-modules.sh show <APP>      # description du module valide

# 3. Déploiement complet : build pendant que l'ancienne version tourne, app-test.sh,
#    client Keycloak (flow require-<APP>, KEYCLOAK_REQUIRED_GROUPS), schéma, démarrage,
#    test de cloisonnement
bash scripts/setup2.sh <APP> --yes

# 4. État et journaux
bash scripts/app-status.sh <APP>
bash scripts/app-logs.sh <APP>
```

Contrôles en ligne de commande (adaptés de la doc Cerema 01 § 6 et 02 § 5) :

```bash
curl -s  https://<DOMAIN>/<APP>-api/api-open/alive                    # le processus répond
curl -s  https://<DOMAIN>/<APP>-api/swagger.json | head -c 200        # Django démarre proprement
curl -sI https://<DOMAIN>/<APP>-api/static/drf_spectacular_sidecar/swagger-ui-dist/swagger-ui.css  # 200 (whitenoise)
curl -s  https://<DOMAIN>/<APP>/assets/config/environment.json        # valeurs NON vides
docker exec <APP>-backend python -c "import os,requests;print(requests.get(os.environ['KEYCLOAK_ISSUER_URI']+'/protocol/openid-connect/certs',timeout=5).status_code)"   # 200
```

(Chemins `api-open/alive`, `swagger.json` : ceux de `pyabcd`, à adapter.)

Vérifications manuelles, dans cet ordre :

1. `https://<DOMAIN>/<APP>/` → page de connexion Keycloak `ssolab`, retour sur `/<APP>/login` sans
   boucle, puis l'app ; F5 sur une route profonde (`/<APP>/app/...`) recharge la bonne page ; dans
   l'onglet *Réseau*, les appels partent vers `https://<DOMAIN>/<APP>-api/api/v1/…`, **pas** vers
   `https://<DOMAIN>/<APP>/api/…` (symptôme d'un `serverApiUrl` vide).
2. Un compte **hors** `<GROUPES>` : refus au login (verrou 1) — c'est ce que vérifie le test de
   cloisonnement. Verrou 2 : un jeton `admin-cli` est refusé (401) **même pour un membre** du
   groupe, puisqu'il n'est pas émis pour le client `<APP>` :
   ```bash
   TOKEN=$(curl -s -d grant_type=password -d client_id=admin-cli \
     -d username=<COMPTE_MEMBRE> -d password='<MOT_DE_PASSE>' \
     https://<DOMAIN>/auth/realms/ssolab/protocol/openid-connect/token | jq -r .access_token)
   curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $TOKEN" \
     https://<DOMAIN>/<APP>-api/api/v1/<ENDPOINT_PROTEGE>
   # attendu : 401 {"detail":"Jeton émis pour un autre client que '<APP>'."}
   ```
3. Swagger : `https://<DOMAIN>/<APP>-api/<CHEMIN_SWAGGER>` s'affiche avec ses ressources statiques
   (sinon : `FORCE_SCRIPT_NAME` / `STATIC_URL` / whitenoise, §4.1 et §4.4).
4. `<ADMIN_EMAIL>` voit les écrans d'administration de l'app (rôles internes, §7.3).
5. Déconnexion : retour sur `https://<DOMAIN>/<APP>/logout`, sans `invalid_redirect_uri`.
6. Une tâche longue réellement lancée va au bout (pour `pyabcd` : un calcul de groupe suivi dans
   **Admin → Dev → Tâches asynchrones**, `PENDING` → `SUCCESS` ; `/monitor/queues` est un bouchon
   qui répond toujours `ok`).

Changement de configuration seule (une clé du `.env`) : `bash scripts/app-restart.sh <APP>`, pas
`setup2.sh`.

---

## 10. Récapitulatif — liste de contrôle

| # | Fichier | Modification |
|---|---|---|
| 1 | — | `new-app.sh` (type 4, `<GROUPES>`, `<INSTANCE>`), app nommée comme le schéma SQL |
| 2 | — | Dépôt GitHub + `app-register.sh` |
| 3 | `backend/`, `frontend/` | Code Cerema versé, fichiers du lab conservés (§3.3) |
| 4 | `backend/<DJANGO_PROJECT>/settings.py` | Bloc de correspondance des variables ; `FORCE_SCRIPT_NAME`/`STATIC_URL` ; `KEYCLOAK_*` ; suppression de la *discovery* à l'import ; proxy SSL ; whitenoise |
| 5 | `backend/<DJANGO_PROJECT>/cadriciel/auth/custom_jwt_auth.py` | JWKS lu à la première requête + contrôles `azp` et `groups` (contrat `.get()` conservé) |
| 5 bis | `backend/gunicorn.conf.py`, `backend/Dockerfile` | `post_worker_init` qui retire `SCRIPT_NAME` ; `CMD` avec `-c gunicorn.conf.py` (§4.6) |
| 5 ter | Tâches de rappel interne | Préfixe public retiré du chemin (`chemin_local`, §4.5) |
| 6 | `backend/requirements.txt` | `whitenoise`, `PyJWT` |
| 7 | `backend/<DJANGO_PROJECT>/migrations/0001_initial.py` | `ADMINS = ["<ADMIN_EMAIL>"]` ; schéma/extension compatibles §7.1 |
| 7 bis | Base `<DB_NAME>` | SQL hors migrations (extension par le superutilisateur, bibliothèque par le rôle de l'app) §7.1 bis ; sauvegarde avant migration irréversible §7.1 ter |
| 8 | `.env` (clés libres) | `CADRICIEL_AUTH_STRATEGY=keycloak`, `DEBUG=False` conservé |
| 9 | `frontend/nginx-entrypoint.sh` | Écrit `assets/config/environment.json` (§5.3) : `redirectUri` en `/login`, `deconnexionUri` en `/logout` |
| 10 | `frontend/nginx.conf` | `sub_filter` du `<base href>` vers `/<APP>/` |
| 11 | `frontend/Dockerfile`, `.dockerignore` | Build Node 22 sans Bun + nginx (§5.7) |
| 12 | `frontend/src/**` | Chemins absolus, `window.location.origin` / `pathname`, contournement `app-`→`api-` retiré ; racine vers une route protégée (§5.4 bis) |
| 13 | `docker-compose.yml` | Celui du scaffold ; services Cerema `postgres`/`keycloak`/`pgadmin` exclus |
| 14 | Fichiers durables | Transitoire en volume du projet, durable vers `storage` |
| 15 | `FEUILLE_DE_ROUTE.md`, `lab-module.json`, `cloisonnement.spec.ts` | Portes de qualité (§8) |
| 16 | `sso-lab/ldap/init.ldif` | Groupes existants, `e2e_member` membre |
| 17 | — | `validate-app.sh`, `setup2.sh <APP> --yes`, vérifications du §9 |

---

## 11. Ce que ce document ne couvre pas

- Une app Cerema **Spring** ou **Angular seul** : même démarche (`new-app.sh` types 1, 2, 5), mais
  les §4 et §5.7 sont à transposer.
- Le retour vers le Cerema : les modifications ci-dessus sont écrites pour rester inertes chez le
  Cerema (alias non écrasants, `.env` du lab jamais commité), à l'exception de
  `custom_jwt_auth.py` qui impose `azp` — à garder derrière une option si le même code doit
  repartir sur la plateforme Cerema.
- L'identité visuelle : l'app garde le layout « cerema ». La migration vers l'identité **Foyer**
  (README §2.4) est un lot séparé, facultatif pour une app convertie ; retirer en revanche les
  logos et la marque Cerema si l'app est exposée publiquement hors du Cerema.

---

## 12. Essai du 2026-12-01

Ce guide a été déroulé de bout en bout sur `pyabcd`, dans un sso-lab réduit monté pour l'occasion
(`install.sh --until 9` : `infra`, `sso-lab`, runner), avec le faux domaine `lab.test`. Les
corrections apportées par l'essai sont intégrées aux sections ci-dessus (§3.1, §3.3, §4.2, §4.5,
§4.6, §5.4, §5.4 bis, §6.1, §8.1, §9).

**Vérifié** :

| Étape | Résultat |
|---|---|
| `new-app.sh` (type 4, sans scaffold, postgis, `--owner`) puis code versé | schéma `pyabcd` dans `gis_<UID>`, possédé par `dev_<UID>` |
| `validate-app.sh` | accepté (sûreté du Compose et portes de qualité) |
| Build backend (GDAL, `collectstatic`) et frontend (Node 22 sans Bun) | images construites |
| `app-test.sh` | vert après sélection (§8.1) ; rouge — et déploiement arrêté — avec la suite complète |
| `setup2.sh <APP> --yes` | client Keycloak, flow `require-<APP>`, `KEYCLOAK_REQUIRED_GROUPS`, migrations, démarrage |
| Test de cloisonnement (runner) | **3/3** : membre accepté, non-membre refusé au premier login et avec session SSO |
| Verrou 2 | 401 sans jeton ; 401 « émis pour un autre client » avec un jeton `admin-cli` d'un membre |
| Connexion navigateur | retour sur `/<APP>/login`, `<ADMIN_EMAIL>` reconnu `ADMIN`, appels API en 200, tâche asynchrone en 202 puis suivie |
| Lien profond avec session, déconnexion | bonnes adresses (après la correction du §5.4) |
| Swagger, statiques (`whitenoise`), `environment.json` | 200, valeurs non vides |
| SQL hors migrations (§7.1 bis) | `pg_trgm` posé, 11 fonctions `excel_*` chargées par le rôle de l'app |

**Propre au bac à sable de l'essai, à ne pas reproduire** : certificat du proxy injecté dans les
builds et base Ubuntu pour le backend (miroirs Debian et `quay.io` inaccessibles), images Keycloak
et `oauth2-proxy` récupérées autrement, `local_certs` dans le Caddyfile et `ignoreHTTPSErrors` dans
le runner (faux domaine sans certificat public), résolution de `lab.test` ajoutée à la main dans
les conteneurs, dépôt de l'app sur un `origin` local (`LAB_GIT_ALLOW_FILE=1`) faute de dépôt
GitHub.

**Non vérifié** : le domaine réel et Let's Encrypt, `lab-admin` / le moteur (`--until 9`),
`storage` (l'app n'y écrit pas), un calcul complet sur des données réelles.

**Défauts du lab trouvés au passage**, corrigés dans la même branche que cette mise à jour :
`reset_url.sh` s'arrêtait sous `set -e` quand Keycloak ne répondait pas encore (première
installation) ; `install.sh` démarrait `infra` avant que le réseau `sso-lab_sso-net`, déclaré
externe par `infra`, n'existe (machine neuve).
