"""Migration vide, gardée pour l'historique des migrations.

Elle créait des comptes et des départements fictifs dans chaque nouvelle app
(restes de l'ancien annuaire, retiré du gabarit) : plus aucune donnée d'exemple.
"""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [('api', '0001_initial')]

    operations = []
