from django.db import models


class Department(models.Model):
    """Département ou équipe de l'organisation."""

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        db_table = 'departments'
        ordering = ['name']

    def __str__(self) -> str:
        return self.name


class UserRecord(models.Model):
    """Enregistrement d'un utilisateur Keycloak, créé automatiquement à la première connexion."""

    email = models.EmailField(primary_key=True, max_length=255)
    display_name = models.CharField(max_length=200, blank=True)
    department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='members',
    )
    registered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'user_records'
        ordering = ['email']

    def __str__(self) -> str:
        return self.display_name or self.email


class TacheFond(models.Model):
    """File des tâches de fond (contrat socle-v3 I4, api/taches/) : écrite par la requête, lue
    par le worker. `owner_sub` est le `sub` Keycloak, jamais l'email ; `parametres` ne porte
    jamais de jeton ni de secret ; `message` est fixe, jamais le texte d'une exception."""

    STATUTS = [
        ('en_attente', 'En attente'),
        ('en_cours', 'En cours'),
        ('reussie', 'Réussie'),
        ('echouee', 'Échouée'),
    ]

    nom = models.CharField(max_length=60, db_index=True)
    objet_id = models.BigIntegerField(null=True, blank=True)
    owner_sub = models.CharField(max_length=255, blank=True)
    parametres = models.JSONField(default=dict)
    statut = models.CharField(max_length=12, choices=STATUTS, default='en_attente')
    cree_le = models.DateTimeField(auto_now_add=True)
    debut = models.DateTimeField(null=True, blank=True)
    fin = models.DateTimeField(null=True, blank=True)
    message = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ['cree_le', 'id']
        indexes = [models.Index(fields=['nom', 'objet_id', 'statut'], name='tachefond_nom_objet_statut')]

    def __str__(self) -> str:
        return f'{self.nom} #{self.pk} ({self.statut})'
