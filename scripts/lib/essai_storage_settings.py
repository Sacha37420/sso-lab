"""Réglages du `storage` JETABLE d'un essai (scripts/app-preview.sh, service `lab-storage`).

Monté en lecture seule sur config/settings_essai.py dans l'image de storage en service : même code,
même authentification, mêmes droits — seules la base et le dossier des fichiers changent. Tout tient
dans le volume de l'essai (/essai), supprimé avec lui : ni la base ni les fichiers du lab ne sont joints.
"""
from .settings import *  # noqa: F401,F403

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': '/essai/storage.sqlite3',
        # gunicorn sert huit fils, et chaque requête note l'utilisateur : attendre le verrou d'écriture
        # plutôt que d'échouer. Le délai seul ne suffit pas — une transaction qui lit puis écrit échoue
        # aussitôt (« database is locked », une vignette sur cinq en 500, atelier-3d) : la prendre en écriture d'emblée.
        'OPTIONS': {
            'timeout': 20,
            'transaction_mode': 'IMMEDIATE',
            'init_command': 'PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;',
        },
    }
}
MEDIA_ROOT = '/essai/media'
