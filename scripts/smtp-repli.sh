#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# smtp-repli.sh — recopie le compte de REPLI d'oauth-hub (page « Mon email », `admins`) là où le
# lab envoie sans passer par oauth-hub : le realm Keycloak (« mot de passe oublié ») et les clés
# SMTP_* de sso-lab/.env (sauvegarde, relectures de nuit, add-user.sh, rotations).
#
#   bash scripts/smtp-repli.sh              .env, puis Keycloak
#   bash scripts/smtp-repli.sh --env-only   .env seulement (create-app-client.sh écrit le realm ensuite)
#   bash scripts/smtp-repli.sh --check      n'écrit rien ; dit si le .env suit le repli
#
# Joué à chaque déploiement (create-app-client.sh) et chaque nuit (backup.sh). La copie est voulue :
# une alerte de sauvegarde doit partir même quand oauth-hub est arrêté. La source, elle, est unique :
# NE PAS éditer SMTP_* à la main, sauf SMTP_FROM_DISPLAY, ou tant qu'aucun repli n'est enregistré.
#
# Code : 0 = à jour ; 1 = échec, ou --check et écart ; 3 = pas de repli lisible, rien changé.
# Aucun secret affiché ni passé en argument.
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/registry.sh
source "$SCRIPT_DIR/lib/registry.sh"
# shellcheck source=lib/kcadmin.sh
source "$SCRIPT_DIR/lib/kcadmin.sh"
ROOT="$(registry_root)"; SSO_ENV="$ROOT/sso-lab/.env"; HUB=oauth-hub-backend

MODE="${1:-all}"
case "$MODE" in all|--env-only|--check) ;; *) echo "Usage : bash scripts/smtp-repli.sh [--env-only|--check]" >&2; exit 2 ;; esac
[[ -f "$SSO_ENV" ]] || { echo "✗ $SSO_ENV introuvable" >&2; exit 1; }

# L'oauth-hub de CETTE racine : lancé depuis un worktree ou la racine jetable d'un banc, le script
# y recopierait sinon le vrai mot de passe.
dir="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$HUB" 2> /dev/null)"
[[ "$dir" == "$ROOT/oauth-hub" ]] || { echo "  repli SMTP : pas d'oauth-hub démarré pour $ROOT — SMTP_* inchangées"; exit 3; }

repli="$(timeout 30 docker exec "$HUB" python -c '
import os, json
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
import django; django.setup()
from api.models import SmtpAccount
a = SmtpAccount.objects.filter(kind=SmtpAccount.FALLBACK).first()
print(json.dumps(a.as_dict() if a else None))' 2> /dev/null)" \
  || { echo "✗ repli SMTP illisible dans oauth-hub — SMTP_* inchangées" >&2; exit 1; }
[[ "$repli" != null ]] || { echo "  repli SMTP : aucun dans oauth-hub (« Mon email ») — SMTP_* inchangées"; exit 3; }

# Écrit le .env s'il diffère ; rend sur stdout le corps à envoyer à Keycloak.
corps="$(printf '%s' "$repli" | python3 -I -c '
import json, os, re, sys, tempfile
path, check = sys.argv[1], sys.argv[2] == "--check"
def stop(msg): sys.exit("✗ repli SMTP : " + msg)
try:
    a = json.load(sys.stdin)
    new = {"SMTP_HOST": a["host"], "SMTP_PORT": str(a["port"]),
           "SMTP_STARTTLS": str(a["security"] == "starttls").lower(), "SMTP_SSL": str(a["security"] == "ssl").lower(),
           "SMTP_FROM": a["from_email"], "SMTP_USER": a["username"], "SMTP_PASSWORD": a["password"]}
except (ValueError, KeyError, TypeError):
    stop("réponse d’oauth-hub inattendue — SMTP_* inchangées")
# Les lecteurs du .env (grep, sed) coupent au « # » et retirent les guillemets : mieux vaut
# refuser que d’écrire un mot de passe qui sera relu faux.
for key, value in new.items():
    if re.search(r"[#\x27\"\\$`\x00-\x1f\x7f]", value) or value != value.strip():
        stop(f"{key} porte un caractère que sso-lab/.env ne sait pas garder (# $ \\ ` ou guillemet) — SMTP_* inchangées")
lines = open(path, encoding="utf-8").read().splitlines()
def read(key): return next((l.split("=", 1)[1] for l in lines if l.startswith(key + "=")), None)
gap = [k for k, v in new.items() if read(k) != v]
if check:
    print("sso-lab/.env : " + ("écart sur " + ", ".join(gap) if gap else "suit le repli"), file=sys.stderr)
    sys.exit(bool(gap))
if gap:
    out = [f"{l.split(chr(61), 1)[0]}={new[l.split(chr(61), 1)[0]]}" if l.split("=", 1)[0] in new and "=" in l else l for l in lines]
    out += [f"{k}={v}" for k, v in new.items() if read(k) is None]
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".env.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f: f.write("\n".join(out) + "\n")
        os.chmod(tmp, os.stat(path).st_mode & 0o777); os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp); raise
print("✓ repli SMTP : " + (", ".join(gap) + " mis à jour dans sso-lab/.env" if gap else "sso-lab/.env déjà à jour"), file=sys.stderr)
name = (read("SMTP_FROM_DISPLAY") or "SSO Lab").strip().strip("\x27\"")
print(json.dumps({"smtpServer": {
    "host": a["host"], "port": str(a["port"]), "from": a["from_email"], "fromDisplayName": name,
    "starttls": new["SMTP_STARTTLS"], "ssl": new["SMTP_SSL"],
    "auth": str(bool(a["username"])).lower(), "user": a["username"], "password": a["password"]}}))
' "$SSO_ENV" "$MODE")" || exit 1
[[ "$MODE" == all ]] || exit 0

kc_admin_login || exit 1
code="$(printf '%s' "$corps" | curl -s -o /dev/null -w '%{http_code}' --max-time 20 -K /dev/fd/3 -X PUT \
  -H 'Content-Type: application/json' --data-binary @- "${_KC_URL}/admin/realms/${_KC_REALM}" \
  3< <(printf 'header = "Authorization: Bearer %s"\n' "$_KC_TOKEN"))"
[[ "$code" == 204 ]] || { echo "✗ repli SMTP : Keycloak a répondu HTTP $code" >&2; exit 1; }
echo "✓ repli SMTP : Keycloak envoie avec ce compte"
