#!/usr/bin/env python3
"""preview_kc.py — ce qu'un essai demande à Keycloak EN PLUS de son client dev-<uid>
(chantier « essai-infra »). Appelé par app-preview.sh et app-preview-e2e.sh, jamais à la main.

  service-put <uid>            Recrée le client confidentiel dev-<uid>-admin (compte de service de l'essai).
                               Secret lu sur l'entrée standard. AUCUN rôle : il n'administre rien.
  service-del <uid>            Le supprime (sans effet s'il n'existe pas).
  parcours-open <uid> <groupes,…>
                               Compte jetable d'un parcours. Mot de passe sur l'entrée standard ;
                               imprime le nom du compte. Retire d'abord les restes d'un passage interrompu.
  parcours-close <uid>         Supprime les comptes jetables et ce qui a été posé sur le client.

LE COMPTE JETABLE EST IMPORTÉ (`partialImport`), JAMAIS CRÉÉ PAR `POST /users` : la fédération LDAP
du realm porte `syncRegistrations=true`, un compte créé par la voie normale serait ÉCRIT DANS
L'ANNUAIRE. L'import l'enregistre dans Keycloak seul ; c'est relu, et un compte rattaché à
l'annuaire fait échouer la commande.

SES GROUPES NE SONT PAS CEUX DU REALM : un attribut du compte, recopié dans le claim `groups` par un
mapper posé sur le seul client dev-<uid>. Dans tout autre jeton il n'a aucun groupe, et il ne porte
que le rôle dev-<uid>-access : ni les autres apps, ni /code (groupe `admins`) ne lui sont ouverts.

Rien n'est journalisé d'un secret. Codes : 0 réussi · 1 échec (raison sur stderr) · 2 usage.
"""
import json
import os
import re
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REALM = "ssolab"
UID_RE = re.compile(r"^[a-z][a-z0-9]{1,30}$")
GROUPS_RE = re.compile(r"^[A-Za-z0-9_-]+(,[A-Za-z0-9_-]+)*$")
ATTRIBUTE = "lab_essai_groupes"
MAPPER = "lab-essai-groupes"


class Echec(Exception):
    pass


def env_file(path):
    out = {}
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            key, sep, value = line.rstrip("\r\n").partition("=")
            if sep and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
                value = re.sub(r"\s+#.*$", "", value.strip())
                out[key] = value[1:-1] if len(value) > 1 and value[0] == value[-1] and value[0] in "'\"" else value
    return out


class Keycloak:
    def __init__(self):
        conf = env_file(os.path.join(ROOT, "sso-lab", ".env"))
        password = conf.get("KEYCLOAK_ADMIN_PASSWORD")
        if not password:
            raise Echec("KEYCLOAK_ADMIN_PASSWORD absent de sso-lab/.env")
        # Adresse interne, jamais publique (même règle que lib/kcprobe.sh). La variable ne sert qu'aux bancs.
        host = "keycloak" if os.path.exists("/.dockerenv") else "localhost"
        self.base = os.environ.get("LAB_PREVIEW_KC_URL") or f"http://{host}:{conf.get('PORT_KEYCLOAK') or '8080'}"
        self.headers = {}
        body = urllib.parse.urlencode({"grant_type": "password", "client_id": "admin-cli",
                                       "username": conf.get("KEYCLOAK_ADMIN") or "admin", "password": password})
        status, data = self._send("POST", "/realms/master/protocol/openid-connect/token", body.encode(),
                                  {"Content-Type": "application/x-www-form-urlencoded"})
        if status != 200 or not isinstance(data, dict) or not data.get("access_token"):
            raise Echec(f"authentification d'administration refusée (HTTP {status})")
        self.headers = {"Authorization": "Bearer " + data["access_token"]}

    def _send(self, method, path, body=None, headers=None):
        request = urllib.request.Request(self.base + path, data=body, method=method,
                                         headers={**self.headers, **(headers or {})})
        try:
            with urllib.request.urlopen(request, timeout=30) as resp:
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            status, raw = exc.code, b""       # le corps d'une erreur n'est jamais repris
        except (OSError, urllib.error.URLError) as exc:
            raise Echec(f"Keycloak injoignable ({type(exc).__name__})") from None
        try:
            return status, json.loads(raw) if raw else None
        except ValueError:
            return status, None

    def call(self, method, path, body=None, ok=(200, 201, 204), what="appel"):
        status, data = self._send(method, f"/admin/realms/{REALM}{path}",
                                  None if body is None else json.dumps(body).encode(),
                                  {"Content-Type": "application/json"})
        if status not in ok:
            raise Echec(f"{what} : HTTP {status}")
        return data

    def client(self, client_id):
        found = self.call("GET", "/clients?clientId=" + urllib.parse.quote(client_id), what="lecture du client")
        return next((c for c in found or [] if c.get("clientId") == client_id), None)


def service_del(kc, uid):
    client = kc.client(f"dev-{uid}-admin")
    if client:
        kc.call("DELETE", f"/clients/{client['id']}", ok=(204, 404), what="suppression du compte de service")


def service_put(kc, uid, secret):
    if len(secret) < 32:
        raise Echec("secret du compte de service trop court")
    # Recréé, jamais mis à jour : quoi qu'on ait pu lui accorder entre-temps, il repart sans rien.
    service_del(kc, uid)
    name = f"dev-{uid}-admin"
    kc.call("POST", "/clients", {
        "clientId": name, "name": f"{name} (essai)", "enabled": True, "protocol": "openid-connect",
        "publicClient": False, "clientAuthenticatorType": "client-secret", "secret": secret,
        "standardFlowEnabled": False, "implicitFlowEnabled": False, "directAccessGrantsEnabled": False,
        "serviceAccountsEnabled": True, "redirectUris": [], "webOrigins": []}, what="création du compte de service")
    client = kc.client(name)
    if not client:
        raise Echec("compte de service introuvable après sa création")
    user = kc.call("GET", f"/clients/{client['id']}/service-account-user", what="lecture du compte de service")
    roles = kc.call("GET", f"/users/{user['id']}/role-mappings", what="relecture des rôles") or {}
    extra = [r["name"] for r in roles.get("realmMappings") or [] if r["name"] != f"default-roles-{REALM}"]
    if extra or roles.get("clientMappings"):
        service_del(kc, uid)
        raise Echec("le compte de service naît avec des rôles inattendus — supprimé")


def parcours_close(kc, uid):
    prefix = f"essai-{uid}-"
    users = kc.call("GET", "/users?max=200&briefRepresentation=false&search=" + urllib.parse.quote(prefix),
                    what="recherche des comptes jetables")
    for user in users or []:
        # Un compte de l'annuaire (inscription libre) qui porterait ce nom n'est pas à nous.
        if str(user.get("username", "")).startswith(prefix) and not user.get("federationLink"):
            kc.call("DELETE", f"/users/{user['id']}", ok=(204, 404), what="suppression du compte jetable")
    client = kc.client(f"dev-{uid}")
    for mapper in (client or {}).get("protocolMappers") or []:
        if mapper.get("name") == MAPPER:
            kc.call("DELETE", f"/clients/{client['id']}/protocol-mappers/models/{mapper['id']}", ok=(204, 404),
                    what="retrait des groupes d'essai")


def parcours_open(kc, uid, groups, password):
    if len(password) < 20:
        raise Echec("mot de passe du compte jetable trop court")
    parcours_close(kc, uid)
    client = kc.client(f"dev-{uid}")
    if not client:
        raise Echec(f"client dev-{uid} absent — construire d'abord l'essai")
    name = f"essai-{uid}-{secrets.token_hex(4)}"
    user = {"username": name, "email": f"{name}@ssolab.local", "firstName": "Essai", "lastName": "Parcours",
            "enabled": True, "emailVerified": True,
            "credentials": [{"type": "password", "value": password, "temporary": False}]}
    if groups:
        user["attributes"] = {ATTRIBUTE: groups}
        user["realmRoles"] = [f"dev-{uid}-access"]
        kc.call("POST", f"/clients/{client['id']}/protocol-mappers/models", {
            "name": MAPPER, "protocol": "openid-connect", "protocolMapper": "oidc-usermodel-attribute-mapper",
            "config": {"user.attribute": ATTRIBUTE, "claim.name": "groups", "multivalued": "true",
                       "jsonType.label": "String", "id.token.claim": "true", "access.token.claim": "true",
                       "userinfo.token.claim": "true"}}, what="pose des groupes d'essai")
    try:
        done = kc.call("POST", "/partialImport", {"ifResourceExists": "FAIL", "users": [user]},
                       what="import du compte jetable")
        if not isinstance(done, dict) or done.get("added") != 1:
            raise Echec("import du compte jetable sans effet")
        found = kc.call("GET", f"/users?exact=true&briefRepresentation=false&username={name}",
                        what="relecture du compte jetable") or []
        if len(found) != 1 or found[0].get("federationLink"):
            raise Echec("le compte jetable est rattaché à l'annuaire — refusé")
    except Echec:
        parcours_close(kc, uid)
        raise
    return name


def main(argv):
    usage = {"service-put": 2, "service-del": 2, "parcours-open": 3, "parcours-close": 2}
    if len(argv) < 2 or usage.get(argv[0]) != len(argv) or not UID_RE.match(argv[1]):
        print("usage : preview_kc.py service-put|service-del|parcours-close <uid> | parcours-open <uid> <groupes>",
              file=sys.stderr)
        return 2
    command, uid = argv[0], argv[1]
    try:
        if command == "service-put":
            service_put(Keycloak(), uid, sys.stdin.readline().strip())
        elif command == "service-del":
            service_del(Keycloak(), uid)
        elif command == "parcours-close":
            parcours_close(Keycloak(), uid)
        else:
            if argv[2] and not GROUPS_RE.match(argv[2]):
                raise Echec("groupes illisibles")
            print(parcours_open(Keycloak(), uid, [g for g in argv[2].split(",") if g], sys.stdin.readline().strip()))
    except Echec as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, KeyError, TypeError) as exc:
        print(f"réponse inattendue ({type(exc).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
