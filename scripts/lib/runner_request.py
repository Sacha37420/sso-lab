#!/usr/bin/env python3
"""Compose la demande envoyée à lab-runner (POST /run) pour le test de cloisonnement d'une app.

    python3 scripts/lib/runner_request.py <app>

Le runner n'a ni le dépôt ni aucun secret : c'est l'appelant (moteur lab-mcp,
setup_unit.sh) qui les lit ici, à chaque test — une rotation des mots de passe
est donc suivie sans rien redémarrer.

Sortie standard : la demande en JSON, MOTS DE PASSE COMPRIS. Ne jamais l'afficher ni
la passer en argument : seulement par un tube.
Code 0 : demande prête · 3 : l'app n'a pas de test (« absent ») · 1 : impossible
(raison sur la sortie d'erreur, sans aucun secret) · 2 : usage.
"""
import json
import os
import re
import sys

APP_RE = re.compile(r"[a-z][a-z0-9-]{0,62}")
# Même règle que Registry._HANDLE_PATH_RE (lab-mcp/labmcp/registry.py) : le chemin réellement
# servi se lit dans les labels Caddy, il ne se déduit pas du nom (analyse-lora → /lora).
PATH_RE = re.compile(r'caddy(?:_\d+)?\.handle_path:\s*["\']?(/[A-Za-z0-9._~-]+)/\*["\']?')


def read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def env_value(path, key):
    found = re.findall(rf"^{re.escape(key)}[ \t]*=(.*)$", read(path), re.M)
    return found[-1].strip().strip("'\"") if found else ""


def main(argv):
    if len(argv) != 1:
        print("usage : runner_request.py <app>", file=sys.stderr)
        return 2
    app = argv[0]
    if not APP_RE.fullmatch(app):
        print("nom d'app invalide", file=sys.stderr)
        return 1
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    where = os.path.join(root, "deploiement", app)
    if not os.path.isdir(where):
        where = os.path.join(root, app)
    # Sa PRÉSENCE seule compte : le contenu, écrit par le développeur, n'est jamais lu ni joué.
    if not os.path.isfile(os.path.join(where, "frontend", "e2e", "cloisonnement.spec.ts")):
        return 3

    domain = re.sub(r"\s*#.*$", "", env_value(os.path.join(root, ".env"), "DOMAIN")).strip("'\" ")
    if domain in ("", "CHANGE_ME"):
        print("DOMAIN absent du .env racine", file=sys.stderr)
        return 1
    fronts = [p for p in PATH_RE.findall(read(os.path.join(where, "docker-compose.yml")))
              if not p.endswith("-api")]
    if not fronts:
        print("aucun chemin de frontend (label caddy.handle_path) dans docker-compose.yml", file=sys.stderr)
        return 1
    sso = os.path.join(root, "sso-lab", ".env")
    member, outsider = env_value(sso, "E2E_MEMBER_PASSWORD"), env_value(sso, "E2E_OUTSIDER_PASSWORD")
    if not member or not outsider:
        print("E2E_MEMBER_PASSWORD/E2E_OUTSIDER_PASSWORD absents de sso-lab/.env "
              "(rotate-ldap-user-passwords.sh les pose)", file=sys.stderr)
        return 1
    json.dump({"app": app, "path": f"/{app}" if f"/{app}" in fronts else fronts[0], "domain": domain,
               "member_password": member, "outsider_password": outsider}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
