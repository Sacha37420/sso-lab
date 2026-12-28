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
        # gunicorn sert huit fils : attendre le verrou d'écriture plutôt que d'échouer.
        'OPTIONS': {'timeout': 20},
    }
}
MEDIA_ROOT = '/essai/media'
