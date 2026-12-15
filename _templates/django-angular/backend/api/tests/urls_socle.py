"""Routes de test du socle (api/tests/test_socle.py) : de vraies vues DRF, sans authentification,
qui lèvent chaque erreur de la table I1 ou rendent chaque forme de I2. Jamais branchées en service."""
from decimal import Decimal

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import ProtectedError, RestrictedError
from django.http import Http404
from django.urls import path
from rest_framework import exceptions, generics, serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from api import lab_ai, taches
from api.erreurs import Conflit
from api.models import Department
from api.reponses import donnees


def vue(methodes=('GET',)):
    def deco(fn):
        return api_view(list(methodes))(authentication_classes([])(permission_classes([AllowAny])(fn)))
    return deco


class Ligne(serializers.Serializer):
    prix = serializers.DecimalField(max_digits=8, decimal_places=2)


class Saisie(serializers.Serializer):
    quantite = serializers.IntegerField(min_value=1)
    debut = serializers.IntegerField(required=False)
    fin = serializers.IntegerField(required=False)
    lignes = Ligne(many=True, required=False)

    def validate(self, attrs):
        if 'debut' in attrs and 'fin' in attrs and attrs['fin'] < attrs['debut']:
            raise serializers.ValidationError('Période incohérente.')
        return attrs


class DepartementSerialiseur(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = ['id', 'name']


class Departements(generics.ListAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    queryset = Department.objects.order_by('id')
    serializer_class = DepartementSerialiseur


@vue(['POST'])
def saisie(request):
    s = Saisie(data=request.data)
    s.is_valid(raise_exception=True)
    return Response({'ok': True})


@vue()
def erreur(request, cas):
    if cas == 'liste':
        raise serializers.ValidationError('Refus hors champ.')
    if cas == 'liste2':
        raise serializers.ValidationError(['Premier.', 'Second.'])
    if cas == 'dict-chaine':
        raise serializers.ValidationError({'champ': 'Message seul.'})
    if cas == 'django-modele':
        Department(name='').full_clean()
    if cas == 'django-simple':
        raise DjangoValidationError('Refus du modèle.')
    if cas == 'django-all':
        raise DjangoValidationError({'__all__': ['Ensemble incohérent.'], 'name': ['Nom requis.']})
    if cas == 'conflit':
        raise Conflit('Refus métier.')
    if cas == 'etat':
        raise Conflit('Facture close : modification impossible.', code='etat', statut='close')
    if cas == 'utilise':
        raise ProtectedError('texte-secret-protected', set())
    if cas == 'utilise-restricted':
        raise RestrictedError('texte-secret-restricted', set())
    if cas == 'http404':
        raise Http404('texte-secret-404')
    if cas == 'notfound':
        raise exceptions.NotFound('Élément absent.')
    if cas == 'interdit':
        raise DjangoPermissionDenied('texte-secret-403')
    if cas == 'ia':
        raise lab_ai.LabAIError('budget')
    if cas == 'ia-not-ready':
        raise lab_ai.LabAIError('not_ready', state='building')
    if cas == 'panne':
        raise RuntimeError('texte-secret-500 https://exemple.test/?key=abc')
    return Response({'cas': cas})


@vue(['POST'])
def doublon(request):
    with transaction.atomic():
        Department.objects.create(name=request.data['name'])
    return Response({'ok': True}, status=201)


@vue(['POST'])
def lancer(request, objet_id):
    t = taches.lancer('_socle_one_per', objet_id=objet_id, owner_sub='sub-de-test')
    return donnees({'id': t.pk}, status=202)


@vue()
def decimaux(request):
    return donnees({
        'montant': Decimal('40'),
        'taux': Decimal('12.345'),
        'liste': [Decimal('1E+3'), Decimal('-0.1')],
        'imbrique': {'reste': Decimal('12.5')},
        'flottant': 1.5,
        'serialiseur': Ligne({'prix': Decimal('12.5')}).data,
    })


urlpatterns = [
    path('saisie/', saisie),
    path('erreur/<str:cas>/', erreur),
    path('doublon/', doublon),
    path('lancer/<int:objet_id>/', lancer),
    path('decimaux/', decimaux),
    path('departements/', Departements.as_view()),
]
