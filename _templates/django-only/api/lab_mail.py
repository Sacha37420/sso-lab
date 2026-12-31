"""Envoi d'emails du lab, par oauth-hub — fichier IDENTIQUE dans toutes les apps du lab.

Ne pas l'adapter à une app : une évolution passe par le gabarit (`_templates/`).

L'app n'a aucun compte SMTP ni mot de passe. Elle écrit du Django ordinaire (`send_mail`,
`EmailMessage`) ; ce backend remet le message à oauth-hub (`POST /api/mail/send`) avec le compte
de service de l'app. oauth-hub choisit le compte d'envoi : celui de la personne connectée, sinon
celui du propriétaire de l'app, sinon le compte de repli du lab. Chacun règle le sien dans
oauth-hub, « Mon email » ; l'app y est autorisée une fois par un administrateur.

Dans une vue, pour envoyer avec le compte de la personne connectée :

    with lab_mail.au_nom_de(request):
        send_mail(sujet, texte, None, [destinataire])

Sans `au_nom_de` (tâche de fond, page publique) : compte du propriétaire de l'app.

- `from_email` : seul le nom affiché sert (« Mon App <…> ») ; l'adresse est celle du compte ;
- une adresse `reply_to` au plus ; `cc`/`bcc` refusés (un email par destinataire à la place) ;
- 20 destinataires, 5 pièces jointes et 5 Mo au plus par message.

Un échec lève `LabMailError` : non rattrapée dans une vue DRF, elle rend `{"detail": …}` en
502/504, jamais un 500. `as_dict()` y ajoute `manage_url` et `manage_label`, le lien vers la page
où corriger. Aucun jeton, aucune URL et aucun contenu d'email n'est journalisé ni rendu.
"""
from __future__ import annotations

import base64
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from email.mime.base import MIMEBase
from email.utils import parseaddr

import requests
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend
from django.utils.html import strip_tags
from rest_framework.exceptions import APIException

logger = logging.getLogger(__name__)

MANAGE_URL = '/oauth-hub/email'
MANAGE_LABEL = "Régler l'envoi d'emails"

_KEYCLOAK_TIMEOUT = (5, 10)
# oauth-hub se donne 60 s pour envoyer ; le tout reste sous le `timeout = 120` de gunicorn.
_HUB_TIMEOUT = (5, 70)

# Jeton Keycloak de la personne au nom de qui on envoie : le temps du bloc `au_nom_de`, jamais
# gardé ailleurs (ni base, ni réglage, ni journal).
_user_token: ContextVar[str] = ContextVar('lab_mail_user_token', default='')


class LabMailError(APIException):
    """Email non envoyé. `str(exc)` est une phrase fixe, affichable telle quelle."""

    status_code = 502
    default_detail = "L'email n'a pas été envoyé."
    default_code = 'mail_error'

    def __init__(self, detail: str, manage: bool = False, status_code: int = 502):
        super().__init__(detail)
        self.status_code = status_code
        self.manage_url = MANAGE_URL if manage else None

    def __str__(self) -> str:
        return str(self.detail)

    def as_dict(self) -> dict:
        """`{"code": "mail_error", "detail", "manage_url"?, "manage_label"?}`"""
        body = {'code': self.default_code, 'detail': str(self.detail)}
        if self.manage_url:
            body.update(manage_url=self.manage_url, manage_label=MANAGE_LABEL)
        return body


@contextmanager
def au_nom_de(request):
    """Les emails envoyés dans ce bloc partent avec le compte de la personne connectée."""
    token = getattr(request, 'auth', None)   # posé par KeycloakJWTAuthentication, donc vérifié
    reset = _user_token.set(token if isinstance(token, str) else '')
    try:
        yield
    finally:
        _user_token.reset(reset)


def _setting(name: str, default: str = '') -> str:
    return str(getattr(settings, name, None) or default)


def _service_token() -> str:
    client_id = _setting('LAB_AI_SERVICE_CLIENT_ID')
    secret = _setting('LAB_AI_SERVICE_CLIENT_SECRET')
    url = _setting('LAB_AI_KEYCLOAK_TOKEN_URL')
    if not (client_id and secret and url):
        raise LabMailError("Email non envoyé : le compte de service de l'application n'est pas configuré.")
    try:
        resp = requests.post(
            url, data={'grant_type': 'client_credentials', 'client_id': client_id, 'client_secret': secret},
            timeout=_KEYCLOAK_TIMEOUT, allow_redirects=False)
        token = resp.json().get('access_token') if resp.status_code == 200 else None
    except (requests.RequestException, ValueError, AttributeError) as exc:
        # Le type seulement : le texte d'une exception `requests` porte l'URL demandée.
        logger.warning('lab_mail : jeton de service non obtenu (%s)', type(exc).__name__)
        token = None
    if not isinstance(token, str) or not token:
        raise LabMailError("Email non envoyé : Keycloak a refusé l'application ou ne répond pas.")
    return token


def _attachment(item) -> dict:
    if isinstance(item, MIMEBase):
        name, content, mime = item.get_filename(), item.get_payload(decode=True), item.get_content_type()
    else:
        name, content, mime = item
    if isinstance(content, str):
        content = content.encode('utf-8')
    return {'name': name or 'piece-jointe', 'type': mime or 'application/octet-stream',
            'content': base64.b64encode(content or b'').decode('ascii')}


def _payload(message) -> dict:
    if message.cc or message.bcc:
        # Les joindre à `to` montrerait les adresses en copie cachée à tous.
        raise LabMailError('Email non envoyé : cc et bcc ne sont pas pris en charge.')
    if len(message.reply_to) > 1:
        raise LabMailError('Email non envoyé : une seule adresse de réponse est possible.')
    text, html = str(message.body or ''), ''
    if message.content_subtype == 'html':
        text, html = strip_tags(text), text
    for alternative in getattr(message, 'alternatives', None) or []:
        content, mime = alternative
        if mime == 'text/html':
            html = str(content)
    body = {'to': [str(a) for a in message.to], 'subject': str(message.subject), 'text': text}
    if html:
        body['html'] = html
    name = ' '.join(parseaddr(str(message.from_email or ''))[0].split())[:80]
    if name:
        body['from_name'] = name
    if message.reply_to:
        body['reply_to'] = str(message.reply_to[0])
    if message.attachments:
        body['attachments'] = [_attachment(a) for a in message.attachments]
    return body


def _send(message) -> None:
    payload = _payload(message)
    headers = {'Authorization': f'Bearer {_service_token()}'}
    token = _user_token.get()
    if token:
        headers['X-Lab-User-Token'] = token
    hub = _setting('LAB_AI_OAUTH_HUB_URL', 'http://oauth-hub-backend:8000').rstrip('/')
    try:
        resp = requests.post(f'{hub}/api/mail/send', json=payload, headers=headers,
                             timeout=_HUB_TIMEOUT, allow_redirects=False)
    except requests.ReadTimeout:
        raise LabMailError("oauth-hub n'a pas répondu à temps : l'email est peut-être parti.",
                           status_code=504) from None
    except requests.RequestException as exc:
        logger.warning('lab_mail : oauth-hub injoignable (%s)', type(exc).__name__)
        raise LabMailError('Email non envoyé : oauth-hub est injoignable.') from None
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    if resp.status_code == 200 and body.get('sent') is True:
        refused = body.get('refused')
        if refused:
            raise LabMailError('Email refusé pour : ' + ', '.join(map(str, refused)) + '.')
        return
    logger.warning('lab_mail : envoi refusé (HTTP %s)', resp.status_code)
    if resp.status_code in (401, 403) and not body.get('code'):
        raise LabMailError("Email non envoyé : cette application n'est pas autorisée à envoyer des emails. "
                           "Un administrateur l'autorise dans oauth-hub, « Mon email ».", manage=True)
    detail = body.get('detail')
    raise LabMailError(detail if isinstance(detail, str) and detail.strip()
                       else f"Email non envoyé : réponse inattendue d'oauth-hub (HTTP {resp.status_code}).",
                       manage=body.get('manage_url') == MANAGE_URL)


class LabMailBackend(BaseEmailBackend):
    """`EMAIL_BACKEND` des apps du lab (config/settings.py)."""

    def send_messages(self, email_messages) -> int:
        sent = 0
        for message in email_messages or []:
            if not message.recipients():
                continue
            try:
                _send(message)
            except LabMailError:
                if not self.fail_silently:
                    raise
            else:
                sent += 1
        return sent
