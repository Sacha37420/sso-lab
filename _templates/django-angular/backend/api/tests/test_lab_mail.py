"""Tests du client commun `api/lab_mail.py` — sans réseau, fichier IDENTIQUE dans toutes les apps."""
import base64
import hashlib
import types
from email.mime.application import MIMEApplication
from pathlib import Path
from unittest import mock

import requests
from django.core.mail import EmailMessage, EmailMultiAlternatives, send_mail
from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView

from api import lab_mail

LAB_MAIL_SHA256 = '2732a846b617651fcc6739c4b76db9986577f79cce6a6f55f6161e441acc1fe9'
HUB = 'http://faux-hub:8000/api/mail/send'
KC = 'http://faux-keycloak/token'


def reponse(status, body):
    return mock.Mock(status_code=status, json=mock.Mock(
        side_effect=body if isinstance(body, Exception) else None, return_value=body))


@override_settings(EMAIL_BACKEND='api.lab_mail.LabMailBackend', LAB_AI_OAUTH_HUB_URL='http://faux-hub:8000',
                   LAB_AI_SERVICE_CLIENT_ID='essai-admin', LAB_AI_SERVICE_CLIENT_SECRET='svc-secret',
                   LAB_AI_KEYCLOAK_TOKEN_URL=KC, DEFAULT_FROM_EMAIL='Mon App <rien@localhost>')
class LabMailTests(SimpleTestCase):
    def setUp(self):
        self.hub = reponse(200, {'sent': True, 'source': 'owner', 'refused': []})
        self.kc = reponse(200, {'access_token': 'jeton-service'})
        self.appels = []

        def post(url, **kwargs):
            self.appels.append((url, kwargs))
            rep = self.kc if url == KC else self.hub
            if isinstance(rep, Exception):
                raise rep
            return rep
        patch = mock.patch('api.lab_mail.requests.post', side_effect=post)
        patch.start()
        self.addCleanup(patch.stop)

    def envoyer(self):
        return send_mail('Sujet', 'Texte', None, ['a@exemple.org'])

    def echec(self):
        with self.assertRaises(lab_mail.LabMailError) as ctx:
            self.envoyer()
        for secret in ('svc-secret', 'jeton-service', 'faux-hub', 'faux-keycloak'):
            self.assertNotIn(secret, str(ctx.exception))
        return ctx.exception

    def test_fichier_identique_au_gabarit(self):
        self.assertEqual(hashlib.sha256(Path(lab_mail.__file__).read_bytes()).hexdigest(), LAB_MAIL_SHA256,
                         'lab_mail.py diffère du gabarit du lab : le recopier, jamais le modifier dans une app.')

    def test_envoi_simple(self):
        self.assertEqual(self.envoyer(), 1)
        url, kw = self.appels[-1]
        self.assertEqual(url, HUB)
        self.assertEqual(kw['json'], {'to': ['a@exemple.org'], 'subject': 'Sujet', 'text': 'Texte',
                                      'from_name': 'Mon App'})
        self.assertEqual(kw['headers'], {'Authorization': 'Bearer jeton-service'})
        self.assertTrue(all(k['allow_redirects'] is False for _, k in self.appels))

    def test_piece_jointe_html_et_reponse(self):
        m = EmailMultiAlternatives('S', 'T', None, ['a@exemple.org'], reply_to=['b@exemple.org'])
        m.attach_alternative('<p>T</p>', 'text/html')
        m.attach('f.pdf', b'%PDF', 'application/pdf')
        part = MIMEApplication(b'zip', 'zip')
        part.add_header('Content-Disposition', 'attachment', filename='g.zip')
        m.attach(part)
        m.send()
        corps = self.appels[-1][1]['json']
        self.assertEqual((corps['html'], corps['reply_to']), ('<p>T</p>', 'b@exemple.org'))
        self.assertEqual([(a['name'], a['type'], base64.b64decode(a['content'])) for a in corps['attachments']],
                         [('f.pdf', 'application/pdf', b'%PDF'), ('g.zip', 'application/zip', b'zip')])

    def test_corps_html_seul(self):
        m = EmailMessage('S', '<p>Bonjour</p>', None, ['a@exemple.org'])
        m.content_subtype = 'html'
        m.send()
        corps = self.appels[-1][1]['json']
        self.assertEqual((corps['text'], corps['html']), ('Bonjour', '<p>Bonjour</p>'))

    def test_au_nom_de_ne_vaut_que_dans_le_bloc(self):
        with lab_mail.au_nom_de(types.SimpleNamespace(auth='jeton-personne')):
            self.envoyer()
        self.assertEqual(self.appels[-1][1]['headers']['X-Lab-User-Token'], 'jeton-personne')
        with self.assertRaises(ZeroDivisionError), lab_mail.au_nom_de(types.SimpleNamespace(auth='jeton-personne')):
            1 / 0
        self.envoyer()
        self.assertNotIn('X-Lab-User-Token', self.appels[-1][1]['headers'])

    def test_requete_anonyme(self):
        with lab_mail.au_nom_de(types.SimpleNamespace(auth=None)):
            self.envoyer()
        self.assertNotIn('X-Lab-User-Token', self.appels[-1][1]['headers'])

    def test_copies_refusees_sans_rien_envoyer(self):
        for champ in ('cc', 'bcc'):
            with self.subTest(champ), self.assertRaises(lab_mail.LabMailError):
                EmailMessage('S', 'T', None, ['a@exemple.org'], **{champ: ['b@exemple.org']}).send()
        self.assertEqual(self.appels, [])

    def test_aucun_compte(self):
        self.hub = reponse(409, {'code': 'no_smtp', 'detail': "Aucun compte d'envoi.",
                                 'manage_url': '/oauth-hub/email'})
        exc = self.echec()
        self.assertEqual(exc.as_dict(), {'code': 'mail_error', 'detail': "Aucun compte d'envoi.",
                                         'manage_url': '/oauth-hub/email', 'manage_label': "Régler l'envoi d'emails"})

    def test_lien_etranger_ignore(self):
        self.hub = reponse(502, {'code': 'smtp_error', 'detail': 'Non.', 'manage_url': 'https://ailleurs.example/'})
        self.assertNotIn('manage_url', self.echec().as_dict())

    def test_app_non_autorisee(self):
        self.hub = reponse(403, {'detail': 'x'})
        exc = self.echec()
        self.assertIn("n'est pas autorisée", str(exc))
        self.assertEqual(exc.manage_url, '/oauth-hub/email')

    def test_reponses_illisibles(self):
        for rep in (reponse(200, {}), reponse(200, []), reponse(302, ValueError()), reponse(500, ValueError())):
            with self.subTest(rep.status_code):
                self.hub = rep
                self.assertIn('inattendue', str(self.echec()))

    def test_adresse_refusee(self):
        self.hub = reponse(200, {'sent': True, 'source': 'user', 'refused': ['a@exemple.org']})
        self.assertIn('a@exemple.org', str(self.echec()))

    def test_pannes(self):
        self.hub = requests.ReadTimeout(HUB)
        self.assertEqual(self.echec().status_code, 504)
        self.hub = requests.ConnectionError(HUB)
        self.assertEqual(self.echec().status_code, 502)
        self.kc = requests.ConnectionError(KC)
        self.echec()
        self.kc = reponse(401, {'error': 'x'})
        self.echec()

    def test_compte_de_service_absent(self):
        with override_settings(LAB_AI_SERVICE_CLIENT_ID=''):
            self.echec()
        self.assertEqual(self.appels, [])

    def test_fail_silently(self):
        self.hub = requests.ConnectionError(HUB)
        self.assertEqual(send_mail('S', 'T', None, ['a@exemple.org'], fail_silently=True), 0)

    def test_erreur_non_rattrapee_dans_une_vue(self):
        self.hub = requests.ConnectionError(HUB)
        envoyer = self.envoyer

        class Vue(APIView):
            authentication_classes = permission_classes = []

            def post(self, request):
                envoyer()

        rep = Vue.as_view()(APIRequestFactory().post('/'))
        self.assertEqual((rep.status_code, str(rep.data['detail'])),
                         (502, 'Email non envoyé : oauth-hub est injoignable.'))
