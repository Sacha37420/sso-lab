"""Déclaration des tâches de fond de l'app (api/taches/__init__.py). Aucune dans le gabarit.

Chaque lot ajoute les siennes ici, par exemple :

    from . import ErreurLisible, tache

    @tache('recalculer', one_per='Facture')
    def recalculer(t):
        from ..models import Facture
        facture = Facture.objects.filter(pk=t.objet_id).first()
        if facture is None:
            raise ErreurLisible('Facture introuvable.')
        facture.recalculer()

    @tache('purger', every=86400)      # planifiée : une fois par jour, sans objet
    def purger(t):
        ...
"""
