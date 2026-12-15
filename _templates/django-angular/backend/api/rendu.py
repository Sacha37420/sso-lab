"""Rendu JSON de l'API — convention `django-angular@3`, contrat socle-v3 I2.

`RenduJSON` est le seul rendu en service (`REST_FRAMEWORK['DEFAULT_RENDERER_CLASSES']`,
config/settings.py ; pas de rendu navigable de DRF, même en DEBUG). Son encodeur rend
**tout** `decimal.Decimal`, où qu'il soit (sérialiseur, dict brut d'une route `custom`, liste),
en chaîne décimale sans exposant, avec au moins deux chiffres après la virgule et jamais moins
que n'en porte la valeur :

    Decimal("40")     → "40.00"        Decimal("12.345") → "12.345"
    Decimal("12.5")   → "12.50"        Decimal("-0.1")   → "-0.10"
    Decimal("1E+3")   → "1000.00"      Decimal("NaN"), Decimal("Infinity") → ValueError

Le JSON de DRF rendait un `Decimal` hors sérialiseur en `float` (perte de précision, `40` au lieu
de `"40.00"`) : un montant n'est jamais un nombre flottant côté frontend (`Decimal = string`).
Les `float` ne sont pas touchés (un `float` non fini est refusé par le rendu strict de DRF).
"""
from decimal import Decimal

from rest_framework.renderers import JSONRenderer
from rest_framework.utils.encoders import JSONEncoder


def decimal_en_chaine(valeur: Decimal) -> str:
    """Chaîne décimale sans exposant, au moins deux chiffres après la virgule (table I2)."""
    if not valeur.is_finite():
        raise ValueError('Décimal non fini (NaN ou infini) : jamais rendu.')
    exposant = valeur.as_tuple().exponent
    chiffres = max(2, -exposant)
    return f'{valeur:.{chiffres}f}'


class Encodeur(JSONEncoder):
    """Encodeur JSON de DRF, sauf pour `Decimal` : chaîne (voir `decimal_en_chaine`)."""

    def default(self, obj):
        if isinstance(obj, Decimal):
            return decimal_en_chaine(obj)
        return super().default(obj)


class RenduJSON(JSONRenderer):
    """`JSONRenderer` de DRF avec `Encodeur`."""

    encoder_class = Encodeur
