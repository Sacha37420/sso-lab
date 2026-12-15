"""File de tâches de fond — convention `django-angular@3`, contrat socle-v3 I4.

File en base (modèle `api.models.TacheFond`), sans Redis ni Celery : la requête écrit une ligne,
le worker (`python manage.py worker`, lancé par le `CMD` du Dockerfile, dans le conteneur
backend) l'exécute hors de la requête. Les tâches se déclarent dans `api/taches/definitions.py` :

    from . import ErreurLisible, tache

    @tache('recalculer', one_per='Facture')
    def recalculer(t):                 # t : TacheFond
        ...

    # dans une vue :
    taches.lancer('recalculer', objet_id=facture.pk, owner_sub=request.user.claims['sub'])

- `one_per` (nom du modèle visé, pour la lecture) : une seule tâche de ce nom en attente ou en
  cours pour un même `objet_id` ; un second `lancer` lève `TacheDejaEnCours`, rendue en 409
  `deja_en_cours` par api/erreurs.py. `lancer_si_libre` rend `None` au lieu de lever.
- `every` (secondes) : tâche planifiée, mise en file par `planifier()` quand son dernier
  lancement sans objet date de plus de `every` secondes.
- `owner_sub` : le `sub` Keycloak de l'utilisateur, **jamais son email** ; `parametres` : jamais
  de jeton ni de secret (la ligne reste en base).
- Un échec est enregistré (`echouee`) avec un message fixe : celui d'une `ErreurLisible` (écrit
  pour être montré), sinon `MSG_ECHEC`. Jamais le texte d'une autre exception (il peut porter une
  URL ou une clé), ni dans la ligne ni dans le journal.
- Dans les tests, aucune file réelle : le test appelle `executer_en_attente()` lui-même.
"""
import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Callable

from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

MSG_ECHEC = 'La tâche a échoué (erreur interne).'
MSG_INCONNUE = 'Tâche inconnue.'
ACTIFS = ('en_attente', 'en_cours')


class TacheDejaEnCours(Exception):
    """Une tâche `one_per` du même nom attend ou tourne déjà pour cet objet."""


class ErreurLisible(Exception):
    """Échec attendu dont le message, fixe et sans donnée sensible, va dans `t.message`."""


@dataclass
class Definition:
    nom: str
    fonction: Callable
    one_per: str | None = None
    every: int | None = None


REGISTRE: dict[str, Definition] = {}


def tache(nom: str, one_per: str | None = None, every: int | None = None):
    """Décorateur : déclare `fn(t: TacheFond) -> None` sous le nom `nom`."""
    def deco(fn):
        REGISTRE[nom] = Definition(nom, fn, one_per, every)
        return fn
    return deco


def lancer(nom: str, objet_id: int | None = None, owner_sub: str = '', **parametres):
    """Met une tâche en file et la rend. `TacheDejaEnCours` si `one_per` est occupé."""
    from ..models import TacheFond

    definition = REGISTRE[nom]
    if definition.one_per and objet_id is not None:
        if TacheFond.objects.filter(nom=nom, objet_id=objet_id, statut__in=ACTIFS).exists():
            raise TacheDejaEnCours(nom)
    return TacheFond.objects.create(nom=nom, objet_id=objet_id, owner_sub=owner_sub,
                                    parametres=parametres)


def lancer_si_libre(nom: str, objet_id: int | None = None, owner_sub: str = '', **parametres):
    """Comme `lancer`, mais rend `None` si la même tâche attend déjà : elle fera le travail."""
    try:
        return lancer(nom, objet_id, owner_sub, **parametres)
    except TacheDejaEnCours:
        return None


def _executer(t) -> None:
    definition = REGISTRE.get(t.nom)
    try:
        if definition is None:
            raise ErreurLisible(MSG_INCONNUE)
        definition.fonction(t)
    except ErreurLisible as exc:
        t.statut, t.message = 'echouee', str(exc)[:255]
    except Exception as exc:  # noqa: BLE001 — l'échec est enregistré, jamais silencieux
        logger.error('Tâche %s n° %s échouée (%s).', t.nom, t.pk, type(exc).__name__)
        t.statut, t.message = 'echouee', MSG_ECHEC
    else:
        t.statut = 'reussie'
    t.fin = timezone.now()
    t.save(update_fields=['statut', 'message', 'fin'])


def _prendre_suivante():
    """Réserve la plus ancienne tâche en attente ; deux workers ne prennent jamais la même."""
    from ..models import TacheFond

    with transaction.atomic():
        t = (TacheFond.objects.select_for_update(skip_locked=True)
             .filter(statut='en_attente').order_by('cree_le', 'id').first())
        if t is None:
            return None
        t.statut, t.debut = 'en_cours', timezone.now()
        t.save(update_fields=['statut', 'debut'])
    return t


def executer_en_attente(limite: int | None = None) -> int:
    """Exécute les tâches en attente (au plus `limite`) ; rend leur nombre. Worker et tests."""
    n = 0
    while limite is None or n < limite:
        t = _prendre_suivante()
        if t is None:
            break
        _executer(t)
        n += 1
    return n


def planifier(maintenant=None) -> list[str]:
    """Met en file les tâches `every` dont le dernier lancement sans objet est trop ancien ;
    rend leurs noms."""
    from ..models import TacheFond

    maintenant = maintenant or timezone.now()
    lancees = []
    for d in REGISTRE.values():
        if not d.every:
            continue
        derniere = (TacheFond.objects.filter(nom=d.nom, objet_id__isnull=True)
                    .order_by('-cree_le', '-id').first())
        if derniere is None or derniere.cree_le <= maintenant - timedelta(seconds=d.every):
            TacheFond.objects.create(nom=d.nom)
            lancees.append(d.nom)
    return lancees


def charger() -> None:
    """Importe `api.taches.definitions` (appelé par `ApiConfig.ready` et par le worker)."""
    from . import definitions  # noqa: F401
