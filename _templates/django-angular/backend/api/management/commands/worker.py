"""Worker des tâches de fond (contrat socle-v3 I4) : `python manage.py worker [--une-fois] [--pause 3]`.

Lancé dans le conteneur backend par le `CMD` du Dockerfile (boucle shell qui le relance), jamais
par un service compose de plus. Chaque passage : `planifier()` puis `executer_en_attente(50)`.
Registre vide (aucune tâche déclarée dans api/taches/definitions.py) ⇒ un passage toutes les
60 s au lieu de `--pause` : aucune requête inutile toutes les 3 s.
"""
import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from api import taches

logger = logging.getLogger(__name__)

PAUSE_REGISTRE_VIDE = 60.0


class Command(BaseCommand):
    help = 'Exécute les tâches de fond en attente et met en file les tâches planifiées.'

    def add_arguments(self, parser):
        parser.add_argument('--une-fois', action='store_true', help='Un seul passage, puis sortie.')
        parser.add_argument('--pause', type=float, default=3.0,
                            help='Secondes entre deux passages (60 si aucune tâche n\'est déclarée).')

    def handle(self, *args, **opts):
        taches.charger()
        while True:
            close_old_connections()
            try:
                taches.planifier()
                taches.executer_en_attente(limite=50)
            except Exception as exc:  # noqa: BLE001 — le worker ne meurt pas sur une erreur passagère
                logger.error('Passage du worker interrompu (%s).', type(exc).__name__)
            if opts['une_fois']:
                return
            time.sleep(opts['pause'] if taches.REGISTRE else PAUSE_REGISTRE_VIDE)
