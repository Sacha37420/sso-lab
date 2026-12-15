"""Réponses des routes `custom` — convention `django-angular@3`, contrat socle-v3 I2.

Une route qui ne rend pas un sérialiseur rend `donnees(objet)` : le corps est passé tel quel au
rendu (`api.rendu.RenduJSON`), donc tout `Decimal` y devient une chaîne (`"12.50"`). Un `float`
non fini (NaN, infini) est refusé avant le rendu : il n'a pas de forme JSON.
"""
import math

from rest_framework.response import Response


def _verifier(valeur) -> None:
    if isinstance(valeur, float) and not math.isfinite(valeur):
        raise ValueError('Nombre flottant non fini (NaN ou infini) : jamais rendu.')
    if isinstance(valeur, dict):
        for v in valeur.values():
            _verifier(v)
    elif isinstance(valeur, (list, tuple)):
        for v in valeur:
            _verifier(v)


def donnees(objet, status: int = 200) -> Response:
    """`Response` dont le corps est `objet` tel quel (dict, liste, valeur simple)."""
    _verifier(objet)
    return Response(objet, status=status)
