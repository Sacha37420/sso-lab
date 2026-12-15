"""Corps d'erreur de l'API — convention `django-angular@3`, contrat socle-v3 I1.

Un seul gestionnaire, `gestionnaire`, branché par `REST_FRAMEWORK['EXCEPTION_HANDLER']`
(config/settings.py). Trois formes, et seulement trois :

- **400 — saisie refusée** : toujours un objet `{champ: [messages]}` ; une erreur qui ne vise
  aucun champ va sous `non_field_errors`. Jamais une liste nue, jamais de clé `code` ajoutée.
- **409 — refus métier ou conflit d'état** : `{"detail": <message fixe>, "code": <code>, ...}`,
  `code` pris dans `CODES_409` (liste fermée).
- **autres erreurs DRF (401, 403, 404, 405…)** : `{"detail": <message>, "code": <code DRF>}`.

Une écriture refusée à cause de l'état de l'objet (gelé, clos, payé…) est un 409 `etat`
(`raise Conflit(message, code='etat')`), jamais un 400 : un 400 dit « ta saisie est fausse »,
un 409 dit « ta saisie est juste mais l'état l'interdit ».

Aucun texte d'exception n'est jamais rendu : une `IntegrityError` porte les valeurs en cause,
on rend un message fixe. Une exception inconnue reste un 500 (comportement Django).
"""
import logging

from django.core.exceptions import NON_FIELD_ERRORS
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from django.db.models import ProtectedError, RestrictedError
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.settings import api_settings
from rest_framework.views import exception_handler

logger = logging.getLogger(__name__)

# Codes des 409, liste fermée (contrat I1). Un nouveau code passe par le contrat, jamais par une app.
CODES_409 = ('conflit', 'etat', 'deja_en_cours', 'utilise', 'doublon')

MSG_DEJA_EN_COURS = 'Ce traitement est déjà en cours pour cet élément : réessayez quand il sera terminé.'
MSG_UTILISE = 'Suppression impossible : cet élément est encore utilisé ailleurs.'
MSG_DOUBLON = ('Enregistrement refusé : il entre en conflit avec une donnée existante '
               '(doublon ou valeur incohérente).')


class Conflit(Exception):
    """Refus métier, rendu en 409 `{"detail": message, "code": code, **details}`.

    `code` est pris dans `CODES_409` (défaut `conflit`, `etat` pour un objet dans un état qui
    interdit l'écriture). `details` (facultatifs, sérialisables en JSON) sont fusionnés au corps ;
    `detail` et `code` y sont réservés. Toute erreur de construction lève `ValueError`.
    """

    def __init__(self, message: str, code: str = 'conflit', **details):
        if code not in CODES_409:
            raise ValueError(f'Code de conflit inconnu : {code!r} (attendu : {", ".join(CODES_409)}).')
        if 'detail' in details:
            raise ValueError('« detail » est réservé au message du conflit.')
        super().__init__(message)
        self.message, self.code, self.details = str(message), code, details


def _corps_409(message: str, code: str, **details) -> Response:
    return Response({**details, 'detail': message, 'code': code}, status=status.HTTP_409_CONFLICT)


def _normaliser_400(donnees):
    """Forme I1 d'un 400 : objet `{champ: [messages]}`, imbrication standard de DRF."""
    if isinstance(donnees, dict):
        resultat = {}
        for cle, valeur in donnees.items():
            if cle == NON_FIELD_ERRORS:   # « __all__ » de Django ⇒ clé de DRF
                cle = api_settings.NON_FIELD_ERRORS_KEY
            valeur = _valeur_400(valeur)
            if cle in resultat and isinstance(resultat[cle], list) and isinstance(valeur, list):
                resultat[cle] = resultat[cle] + valeur
            else:
                resultat[cle] = valeur
        return resultat
    if isinstance(donnees, (list, tuple)):
        return {api_settings.NON_FIELD_ERRORS_KEY: [str(m) for m in donnees]}
    return {api_settings.NON_FIELD_ERRORS_KEY: [str(donnees)]}


def _valeur_400(valeur):
    """Valeur d'un champ : liste de messages, objet imbriqué ou liste d'objets imbriqués."""
    if isinstance(valeur, dict):
        return _normaliser_400(valeur)
    if isinstance(valeur, (list, tuple)):
        if any(isinstance(v, dict) for v in valeur):
            return [_normaliser_400(v) if isinstance(v, dict) else v for v in valeur]
        return [str(v) for v in valeur]
    return [str(valeur)]


def _code_drf(exc: exceptions.APIException) -> str:
    codes = exc.get_codes()
    return codes if isinstance(codes, str) else exc.default_code


def gestionnaire(exc, context):
    """Gestionnaire d'exceptions de l'API (contrat I1). `None` ⇒ 500 de Django."""
    from . import lab_ai
    from .taches import TacheDejaEnCours

    if isinstance(exc, lab_ai.LabAIError):
        return Response(exc.as_dict(), status=exc.status)
    if isinstance(exc, Conflit):
        return _corps_409(exc.message, exc.code, **exc.details)
    if isinstance(exc, TacheDejaEnCours):
        return _corps_409(MSG_DEJA_EN_COURS, 'deja_en_cours')
    if isinstance(exc, (ProtectedError, RestrictedError)):
        return _corps_409(MSG_UTILISE, 'utilise')
    if isinstance(exc, IntegrityError):
        # Le texte de l'exception porte les valeurs en cause : jamais rendu ni journalisé.
        logger.warning('Contrainte de base refusée (%s).', type(exc).__name__)
        return _corps_409(MSG_DOUBLON, 'doublon')
    if isinstance(exc, DjangoValidationError):
        donnees = exc.message_dict if hasattr(exc, 'error_dict') else exc.messages
        return Response(_normaliser_400(donnees), status=status.HTTP_400_BAD_REQUEST)

    # Mêmes conversions que DRF, faites ici pour connaître le code de l'exception rendue.
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    reponse = exception_handler(exc, context)
    if reponse is None:
        return None
    if reponse.status_code == status.HTTP_400_BAD_REQUEST:
        if isinstance(exc, exceptions.ValidationError):
            reponse.data = _normaliser_400(reponse.data)
        else:
            # Autre 400 de DRF (JSON illisible…) : il ne vise aucun champ.
            donnees = reponse.data
            message = donnees.get('detail') if isinstance(donnees, dict) else None
            reponse.data = {api_settings.NON_FIELD_ERRORS_KEY: [str(message or exc)]}
        return reponse
    if isinstance(exc, exceptions.APIException):
        donnees = reponse.data
        if isinstance(donnees, dict) and isinstance(donnees.get('detail'), str):
            message = donnees['detail']
        else:
            message = str(exc.default_detail)
        reponse.data = {'detail': message, 'code': _code_drf(exc)}
    return reponse
