"""File des tâches de fond (contrat socle-v3 I4)."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('api', '0002_example_data')]

    operations = [
        migrations.CreateModel(
            name='TacheFond',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nom', models.CharField(db_index=True, max_length=60)),
                ('objet_id', models.BigIntegerField(blank=True, null=True)),
                ('owner_sub', models.CharField(blank=True, max_length=255)),
                ('parametres', models.JSONField(default=dict)),
                ('statut', models.CharField(
                    choices=[('en_attente', 'En attente'), ('en_cours', 'En cours'),
                             ('reussie', 'Réussie'), ('echouee', 'Échouée')],
                    default='en_attente', max_length=12)),
                ('cree_le', models.DateTimeField(auto_now_add=True)),
                ('debut', models.DateTimeField(blank=True, null=True)),
                ('fin', models.DateTimeField(blank=True, null=True)),
                ('message', models.CharField(blank=True, max_length=255)),
            ],
            options={
                'ordering': ['cree_le', 'id'],
                'indexes': [models.Index(fields=['nom', 'objet_id', 'statut'], name='tachefond_nom_objet_statut')],
            },
        ),
    ]
