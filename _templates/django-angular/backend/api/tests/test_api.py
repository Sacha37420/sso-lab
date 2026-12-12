"""Tests backend du gabarit — lancés par le lab avant chaque mise en service.

Le déploiement s'arrête si l'un d'eux échoue : l'ancienne version reste en
service. Ajoute ici les tests de chaque lot (voir FEUILLE_DE_ROUTE.md).
"""
import json
import time
from unittest import mock

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from django.test import TestCase, override_settings
from jwt import PyJWKClient
from jwt.algorithms import RSAAlgorithm

from api.authentication import KeycloakJWTAuthentication


class CloisonnementApiTests(TestCase):
    """Verrou 2 : l'API ne répond à personne sans jeton valide."""

    def test_api_refuse_sans_jeton(self):
        for path in ('/api/me/', '/api/ai-status/'):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertIn(response.status_code, (401, 403))

    def test_api_refuse_un_jeton_fantaisiste(self):
        response = self.client.get('/api/me/', HTTP_AUTHORIZATION='Bearer pas-un-jeton')
        self.assertIn(response.status_code, (401, 403))


# Clé RS256 locale : les jetons des tests passent par la vraie classe
# d'authentification ; seul le téléchargement du JWKS est remplacé.
_CLE = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_KID = 'cle-de-test'
_JWK = json.loads(RSAAlgorithm.to_jwk(_CLE.public_key()))
_JWK.update({'kid': _KID, 'use': 'sig', 'alg': 'RS256'})
_JWKS = {'keys': [_JWK]}


@override_settings(KEYCLOAK_CLIENT_ID='app-de-test', KEYCLOAK_REQUIRED_GROUPS='groupe-requis')
class VerrouAzpEtGroupesTests(TestCase):
    """Verrou 2 en détail : client (`azp`), groupe, `email`, clé et expiration."""

    def setUp(self):
        # Le client JWKS est gardé au niveau de la classe : on repart d'un client neuf.
        KeycloakJWTAuthentication._jwks_client = None
        self.addCleanup(setattr, KeycloakJWTAuthentication, '_jwks_client', None)
        patcher = mock.patch.object(PyJWKClient, 'fetch_data', return_value=_JWKS)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _jeton(self, kid=_KID, **claims):
        maintenant = int(time.time())
        contenu = {
            'azp': 'app-de-test',
            'groups': ['groupe-requis'],
            'email': 'membre@example.test',
            'preferred_username': 'membre',
            'iat': maintenant,
            'exp': maintenant + 300,
        }
        contenu.update(claims)
        contenu = {k: v for k, v in contenu.items() if v is not None}
        return jwt.encode(contenu, _CLE, algorithm='RS256', headers={'kid': kid})

    def _get_me(self, jeton):
        return self.client.get('/api/me/', HTTP_AUTHORIZATION=f'Bearer {jeton}')

    def test_jeton_du_client_et_du_groupe_accepte(self):
        response = self._get_me(self._jeton())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['email'], 'membre@example.test')

    def test_jeton_d_un_autre_client_refuse(self):
        for azp in ('admin-cli', 'autre-app', None):
            with self.subTest(azp=azp):
                self.assertIn(self._get_me(self._jeton(azp=azp)).status_code, (401, 403))

    def test_client_non_configure_refuse_tout_jeton(self):
        # KEYCLOAK_CLIENT_ID absent du .env : jamais de client par défaut, aucun jeton ne passe.
        with self.settings(KEYCLOAK_CLIENT_ID=''):
            for azp in ('', 'app-de-test', 'swagger-ui', None):
                with self.subTest(azp=azp):
                    self.assertIn(self._get_me(self._jeton(azp=azp)).status_code, (401, 403))

    def test_jeton_hors_du_groupe_requis_refuse(self):
        for groups in (['autre-groupe'], [], None):
            with self.subTest(groups=groups):
                self.assertIn(self._get_me(self._jeton(groups=groups)).status_code, (401, 403))

    def test_jeton_sans_email_refuse(self):
        self.assertIn(self._get_me(self._jeton(email=None)).status_code, (401, 403))

    def test_jeton_expire_refuse(self):
        jeton = self._jeton(iat=int(time.time()) - 600, exp=int(time.time()) - 60)
        self.assertIn(self._get_me(jeton).status_code, (401, 403))

    def test_kid_inconnu_refuse_sans_erreur_500(self):
        self.assertIn(self._get_me(self._jeton(kid='kid-inconnu')).status_code, (401, 403))

    def test_jeton_signe_hors_rs256_refuse(self):
        jeton = jwt.encode(
            {'azp': 'app-de-test', 'groups': ['groupe-requis'], 'email': 'membre@example.test',
             'exp': int(time.time()) + 300},
            'secret-partage-de-test-assez-long-pour-hs256',
            algorithm='HS256',
            headers={'kid': _KID},
        )
        self.assertIn(self._get_me(jeton).status_code, (401, 403))
