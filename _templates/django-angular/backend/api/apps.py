from django.apps import AppConfig


class ApiConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'api'
    verbose_name = '__APP_TITLE__ API'

    def ready(self):
        # Les tâches de fond s'inscrivent au registre à l'import (api/taches/definitions.py).
        from . import taches
        taches.charger()
