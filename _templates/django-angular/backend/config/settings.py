"""
Settings pour __APP_TITLE__.
Les variables sensibles sont lues depuis le fichier .env via python-decouple.
"""
from decouple import config

# ── Sécurité ──────────────────────────────────────────────────────────────────
DEBUG = config('DEBUG', default=False, cast=bool)
# Aucun défaut ouvert : SECRET_KEY et ALLOWED_HOSTS viennent du .env écrit par
# new-app.sh. Sans SECRET_KEY, l'app refuse de démarrer hors DEBUG (une clé
# d'exemple connue de tous signerait sessions et jetons) ; en DEBUG, une clé
# aléatoire par processus. Sans ALLOWED_HOSTS : localhost seulement hors DEBUG.
SECRET_KEY = config('SECRET_KEY', default='')
if not SECRET_KEY:
    if not DEBUG:
        from django.core.exceptions import ImproperlyConfigured
        raise ImproperlyConfigured('SECRET_KEY absente du .env.')
    import secrets as _secrets
    SECRET_KEY = _secrets.token_hex(32)
ALLOWED_HOSTS = [
    h.strip()
    for h in config('ALLOWED_HOSTS', default='*' if DEBUG else 'localhost,127.0.0.1').split(',')
    if h.strip()
]

# ── Reverse proxy (Caddy) ──────────────────────────────────────────────────────
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
USE_X_FORWARDED_HOST = True
FORCE_SCRIPT_NAME = config('SCRIPT_NAME', default='')

import os
# ── Applications ──────────────────────────────────────────────────────────────
# ── Répertoires de templates ──────────────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALLED_APPS = [
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'rest_framework',
    'corsheaders',
    'drf_spectacular_sidecar',
    'drf_spectacular',
    'api',
]

# ── Middleware ─────────────────────────────────────────────────────────────────
MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
]

ROOT_URLCONF = 'config.urls'
WSGI_APPLICATION = 'config.wsgi.application'

# ── Base de données ────────────────────────────────────────────────────────────
_DB_SCHEMA = config('DB_SCHEMA', default='__APP_SLUG__')

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'HOST':     config('DB_HOST',     default='postgres'),
        'PORT':     config('DB_PORT',     default=5432, cast=int),
        'NAME':     config('DB_NAME',     default='devdb'),
        'USER':     config('DB_USER',     default='devuser'),
        'PASSWORD': config('DB_PASSWORD', default='devpassword'),
        'OPTIONS': {
            # Isole les tables dans le schéma dédié à cette application.
            'options': f'-c search_path={_DB_SCHEMA},public',
        },
    }
}

DB_SCHEMA = _DB_SCHEMA
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
USE_TZ = True

# ── Django REST Framework ──────────────────────────────────────────────────────
REST_FRAMEWORK = {
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'api.authentication.KeycloakJWTAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    # Convention `django-angular@3` (contrat socle-v3 I1, I2) — ne pas changer dans une app :
    # erreurs 400/409 normalisées (api/erreurs.py), décimaux rendus en chaîne (api/rendu.py),
    # listes paginées `{count, next, previous, results}` (api/pagination.py).
    'EXCEPTION_HANDLER': 'api.erreurs.gestionnaire',
    # JSON seulement, DEBUG compris : pas de rendu navigable de DRF (ses fichiers statiques ne
    # sont pas servis par le gabarit ; la documentation de l'API est /api/docs/, en DEBUG).
    'DEFAULT_RENDERER_CLASSES': ['api.rendu.RenduJSON'],
    'DEFAULT_PAGINATION_CLASS': 'api.pagination.Pagination',
}

# ── Keycloak ───────────────────────────────────────────────────────────────────
KEYCLOAK_ISSUER_URI = config(
    'KEYCLOAK_ISSUER_URI',
    default='http://keycloak:8080/realms/ssolab',
)
# Client dont les jetons sont acceptés (contrôle `azp`, api/authentication.py).
# Sans valeur dans .env, aucun jeton ne passe : jamais un client par défaut.
KEYCLOAK_CLIENT_ID = config('KEYCLOAK_CLIENT_ID', default='')
# Groupes autorisés à utiliser l'API, séparés par des virgules. Vide ⇒ toute
# personne authentifiée sur ce client passe. Renseigné par create-app-client.sh
# à partir de --require-group.
KEYCLOAK_REQUIRED_GROUPS = config('KEYCLOAK_REQUIRED_GROUPS', default='')

# ── IA de l'app (client commun api/lab_ai.py, contrat modal-ia I3) ─────────────
# Tout vide par défaut : l'app fonctionne sans IA ; un appel rend alors une
# erreur ai_<code> (jamais 500). Clé de chaque utilisateur remise par oauth-hub
# (son propre compte Modal) — aucune clé de fournisseur d'IA dans l'app.
LAB_AI_APP = config('LAB_AI_APP', default='') or KEYCLOAK_CLIENT_ID
# Une clé présente mais vide dans .env vaut « défaut » (d'où les `or`).
LAB_AI_OAUTH_HUB_URL = config('LAB_AI_OAUTH_HUB_URL', default='') or 'http://oauth-hub-backend:8000'
LAB_AI_SERVICE_CLIENT_ID = config('LAB_AI_SERVICE_CLIENT_ID', default='')
LAB_AI_SERVICE_CLIENT_SECRET = config('LAB_AI_SERVICE_CLIENT_SECRET', default='')
LAB_AI_KEYCLOAK_TOKEN_URL = (
    config('LAB_AI_KEYCLOAK_TOKEN_URL', default='')
    or f"{KEYCLOAK_ISSUER_URI.rstrip('/')}/protocol/openid-connect/token"  # adresse interne
)
# Attente du démarrage à froid + délai d'un appel : 55 + 55 s, sous le `timeout = 120` de
# gunicorn (gunicorn.conf.py). Ne pas les monter sans monter celui-ci.
LAB_AI_WAIT_S = int(str(config('LAB_AI_WAIT_S', default='')).strip() or 55)
LAB_AI_TIMEOUT_S = int(str(config('LAB_AI_TIMEOUT_S', default='')).strip() or 55)
# Prefer building the public issuer from KEYCLOAK_PUBLIC_URL + KEYCLOAK_REALM
# (so we don't introduce a separate KEYCLOAK_PUBLIC_ISSUER_URI variable).
KEYCLOAK_PUBLIC_URL = config('KEYCLOAK_PUBLIC_URL', default=None)
KEYCLOAK_REALM = config('KEYCLOAK_REALM', default=None)

# Construct the issuer URL for the Swagger UI. If both public URL and realm are
# provided, use them to form the WAN-facing issuer (e.g. https://host:port/realms/realm).
# Otherwise fall back to the internal KEYCLOAK_ISSUER_URI value.
if KEYCLOAK_PUBLIC_URL and KEYCLOAK_REALM:
    _KEYCLOAK_ISSUER_FOR_UI = f"{KEYCLOAK_PUBLIC_URL.rstrip('/')}/realms/{KEYCLOAK_REALM}"
else:
    _KEYCLOAK_ISSUER_FOR_UI = KEYCLOAK_ISSUER_URI

SPECTACULAR_SETTINGS = {
    'TITLE': '__APP_TITLE__ API',
    'DESCRIPTION': 'Documentation interactive OpenAPI/Swagger',
    'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False,
    'SECURITY': [{'BearerAuth': []}],
    'COMPONENTS': {
        'securitySchemes': {
            'BearerAuth': {
                'type': 'oauth2',
                'flows': {
                    'authorizationCode': {
                        'authorizationUrl': f'{_KEYCLOAK_ISSUER_FOR_UI}/protocol/openid-connect/auth',
                        'tokenUrl': f'{_KEYCLOAK_ISSUER_FOR_UI}/protocol/openid-connect/token',
                        'scopes': {
                            'openid': 'OpenID Connect scope',
                            'profile': 'Profile scope',
                            'email': 'Email scope',
                        },
                    }
                }
            }
        }
    },
    # Swagger UI servi localement (paquet drf-spectacular-sidecar, route
    # api/docs/sidecar/ de config/urls.py) — jamais un CDN en `@latest`.
    'SWAGGER_UI_DIST': f'{FORCE_SCRIPT_NAME}/api/docs/sidecar',
    'SWAGGER_UI_FAVICON_HREF': f'{FORCE_SCRIPT_NAME}/api/docs/sidecar/favicon-32x32.png',
    'SWAGGER_UI_OAUTH2_CONFIG': {
        'clientId': KEYCLOAK_CLIENT_ID,
        'usePkceWithAuthorizationCodeGrant': True,
        'scope': 'openid profile email',
        'authorizationUrl': f'{_KEYCLOAK_ISSUER_FOR_UI}/protocol/openid-connect/auth',
        'tokenUrl': f'{_KEYCLOAK_ISSUER_FOR_UI}/protocol/openid-connect/token',
        'oauth2RedirectUrl': f'{FORCE_SCRIPT_NAME}/api/docs/oauth2-redirect.html',
    },
    'POSTPROCESSING_HOOKS': [
        'config.spectacular_hooks.add_bearer_security',
    ],
}

# ── CORS ───────────────────────────────────────────────────────────────────────
# En développement (DEBUG=True), toutes les origines sont autorisées.
# En production, les origines sont dérivées automatiquement depuis SERVER_URL_WAN/LAN + PORT_FRONTEND,
# ou surchargées via CORS_ALLOWED_ORIGINS (comma-separated).
CORS_ALLOW_ALL_ORIGINS = DEBUG

if not DEBUG:
    _cors_explicit = config('CORS_ALLOWED_ORIGINS', default='')
    _cors_list = [s for s in _cors_explicit.split(',') if s]
    if not _cors_list:
        _fport = config('PORT_FRONTEND', default='')
        _wan = config('SERVER_URL_WAN', default='')
        _lan = config('SERVER_URL_LAN', default='')
        _local = config('FRONTEND_URL', default='')
        for _o in [_local,
                   f"{_wan}:{_fport}" if _wan and _fport else '',
                   f"{_lan}:{_fport}" if _lan and _fport else '']:
            if _o and _o not in _cors_list:
                _cors_list.append(_o)
    CORS_ALLOWED_ORIGINS = _cors_list
else:
    CORS_ALLOWED_ORIGINS = []

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [os.path.join(BASE_DIR, 'templates')],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]


# ── Email ──────────────────────────────────────────────────────────────────────
# Pour envoyer un email : `from django.core.mail import send_mail`, rien d'autre.
# Le compte SMTP se choisit dans lab-admin (carte « Email » du projet) : le lab
# pose alors EMAIL_* et DEFAULT_FROM_EMAIL dans l'environnement de l'app. Ne
# jamais écrire d'hôte, d'identifiant ni de mot de passe SMTP dans le dépôt.
# Tant qu'aucun compte n'est rattaché (EMAIL_HOST vide), les emails sont
# affichés dans le journal du conteneur au lieu d'être envoyés.
def _env_flag(name):
    return str(config(name, default='')).strip().lower() in ('1', 'true', 'yes', 'on', 'oui')


def _env_int(name, fallback):
    try:
        return int(str(config(name, default='')).strip() or fallback)
    except ValueError:
        return fallback


EMAIL_HOST = config('EMAIL_HOST', default='')
EMAIL_PORT = _env_int('EMAIL_PORT', 587)
EMAIL_HOST_USER = config('EMAIL_HOST_USER', default='')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD', default='')
EMAIL_USE_TLS = _env_flag('EMAIL_USE_TLS')
EMAIL_USE_SSL = _env_flag('EMAIL_USE_SSL')
DEFAULT_FROM_EMAIL = config('DEFAULT_FROM_EMAIL', default='') or 'webmaster@localhost'
SERVER_EMAIL = DEFAULT_FROM_EMAIL
# Borné : un serveur SMTP muet ne doit pas bloquer une requête (ni un worker).
EMAIL_TIMEOUT = 15
EMAIL_BACKEND = (
    'django.core.mail.backends.smtp.EmailBackend' if EMAIL_HOST
    else 'django.core.mail.backends.console.EmailBackend'
)
