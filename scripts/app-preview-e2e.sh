#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# app-preview-e2e.sh — joue les PARCOURS d'un projet sur son adresse d'essai, connecté, dans un
# navigateur isolé (chantier « essai-infra », I2).
#
# Usage :
#   bash scripts/lab-lock.sh bash scripts/app-preview-e2e.sh <uid> <app>
#
# Les scénarios sont ceux du dossier de travail (frontend/e2e/parcours/*.spec.ts, non commités
# compris) ; l'essai dev-<uid> doit déjà tourner et montrer ce projet.
#
# Codes : 0 = joué, verdict ok · 1 = verdict ko, ou non joué · 2 = usage, ou lancé sans le verrou.
# stdout : lignes de journal, puis une DERNIÈRE ligne `RESULTAT=<JSON>` :
#   {"ok": true, "uid", "app", "verdict": "ok"|"ko", "cases": [{"title","status","message","page","duration_ms"}]}
#   {"ok": false, "step", "error", "reasons": []}                          (rien n'a pu être jugé)
#
# LE CODE DES SCÉNARIOS N'EST PAS DE CONFIANCE (lab-runner, lui, ne joue que le gabarit). D'où :
#   • un conteneur jetable à lui, jamais lab-runner : ni montage, ni variable secrète, lecture
#     seule, sans capacité, bac à sable de Chromium actif ;
#   • un réseau fermé à lui, dont la seule sortie est un relais vers caddy:443 — les adresses que
#     tout Internet joint déjà, rien de sso-net ni de dev-net ;
#   • un compte Keycloak jetable qui n'ouvre QUE dev-<uid> (lib/preview_kc.py), supprimé en sortie.
# Le verdict est produit par ce même code : INDICATIF, jamais une porte de déploiement.
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/registry.sh
source "$SCRIPT_DIR/lib/registry.sh"
ROOT="$(registry_root)"
PY=(python3 -B "$SCRIPT_DIR/lib/preview.py")
KC=(python3 -B -I "$SCRIPT_DIR/lib/preview_kc.py")
IMAGE="${LAB_PREVIEW_RUNNER_IMAGE:-lab-runner:local}"
SSO_NET="${LAB_PREVIEW_SSO_NET:-sso-lab_sso-net}"
LIMIT=330    # secondes ; les scénarios s'arrêtent d'eux-mêmes à 240 (runner/parcours.config.ts)

say() { printf '%s\n' "$*"; }
fail() {   # fail <step> <message> [fichier de raisons]
  local reasons='[]'
  if [[ -n "${3:-}" && -s "$3" ]]; then
    reasons="$(jq -Rcn '[inputs | select(length > 0)] | .[:60]' < "$3")"; sed 's/^/    /' "$3" | head -60
  fi
  say "✗ parcours — étape « $1 » : $2"
  jq -cn --arg s "$1" --arg e "$2" --argjson r "$reasons" '"RESULTAT=" + ({ok: false, step: $s, error: $e, reasons: $r} | tojson)' -r
  exit "${4:-1}"
}

[[ $# -eq 2 ]] || fail arguments "usage : app-preview-e2e.sh <uid> <app>" "" 2
DEV_UID="$1"; APP="$2"
registry_valid_uid "$DEV_UID" || fail arguments "uid invalide" "" 2
[[ "$APP" =~ ^[a-z][a-z0-9-]{1,38}[a-z0-9]$ ]] || fail arguments "nom d'app invalide" "" 2

# Même lecture du verrou qu'app-preview.sh : s'il se laisse prendre, personne ne le tenait. Sous le
# verrou, ni l'essai ni son client Keycloak ne peuvent être remplacés pendant les scénarios.
_lock="$(registry_state_dir)/deploy.lock"
if [[ ! -e "$_lock" ]] || ( exec 9>>"$_lock"; flock -n 9 ); then
  fail arguments "à lancer sous le verrou : bash scripts/lab-lock.sh bash scripts/app-preview-e2e.sh …" "" 2
fi

if [[ "$(registry_app_owner "$APP")" != "$DEV_UID" ]]; then
  registry_is_delegate "$APP" "$DEV_UID" || fail arguments "« $APP » n'appartient pas à « $DEV_UID » (ni ne lui est délégué)"
fi
NAME="dev-${DEV_UID}"; BOX="${NAME}-parcours"
STATE="$(registry_state_dir)/preview/${DEV_UID}/state.json"
DOMAIN_VAL="$(registry_root_env DOMAIN)"
[[ "$DOMAIN_VAL" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ && "$DOMAIN_VAL" != "CHANGE_ME" ]] || fail arguments "le lab n'a pas de domaine"

say "▶ parcours de « $APP » sur l'essai $NAME"
[[ -s "$STATE" && "$(jq -r '.app // empty' "$STATE" 2>/dev/null)" == "$APP" ]] \
  || fail essai "l'adresse d'essai ne montre pas « $APP » — construire d'abord l'essai"
[[ "$(jq -r '.url // empty' "$STATE")" != "" ]] || fail essai "ce projet n'a pas d'interface à parcourir"
[[ -n "$(docker ps -q --filter "label=com.docker.compose.project=${NAME}" 2>/dev/null)" ]] \
  || fail essai "l'essai est arrêté — le construire à nouveau"
docker image inspect "$IMAGE" > /dev/null 2>&1 || fail essai "image $IMAGE absente (runner non construit)"
GROUPS_CSV="$(jq -r '.groups | join(",")' "$STATE")"

WORK_ROOT="${LAB_WORK_DIR:-}"
[[ -n "$WORK_ROOT" ]] || WORK_ROOT="$(registry_root_env LAB_WORK_DIR)"
[[ -n "$WORK_ROOT" ]] || WORK_ROOT="$(dirname "$ROOT")/lab-work"
WORK="$WORK_ROOT/$DEV_UID/$APP"
[[ -d "$WORK" && ! -L "$WORK" && ! -L "$WORK_ROOT/$DEV_UID" ]] || fail source "aucun dossier de travail pour « $APP »"

TMP="$(umask 077; mktemp -d)" || fail source "dossier temporaire impossible"
OPENED=0
drop_box() {
  docker rm -f "$BOX" "$BOX-relais" > /dev/null 2>&1 || true
  docker network rm "$BOX" > /dev/null 2>&1 || true
}
cleanup() {
  drop_box
  if [[ $OPENED == 1 ]] && ! "${KC[@]}" parcours-close "$DEV_UID" 2> "$TMP/kc.err"; then
    # Avant la ligne RESULTAT, déjà imprimée : stderr. Le prochain passage ou `down` le retire.
    echo "⚠ compte jetable non supprimé : $(head -1 "$TMP/kc.err" | cut -c1-200)" >&2
  fi
  rm -rf -- "$TMP"
}
trap cleanup EXIT
trap 'exit 1' INT TERM HUP

"${PY[@]}" parcours "$WORK" > "$TMP/files" 2> "$TMP/err" || fail source "scénarios absents ou refusés" "$TMP/files"
say "  scénarios : $(jq -r '[.[].name | select(endswith(".spec.ts"))] | join(", ")' "$TMP/files")"
jq -e 'any(.name == "accueil-du-gabarit.spec.ts")' "$TMP/files" > /dev/null \
  && say "  (le projet n'a pas de dossier frontend/e2e/parcours : seul l'accueil est vérifié)"

drop_box
PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
OPENED=1
ACCOUNT="$(printf '%s\n' "$PASSWORD" | "${KC[@]}" parcours-open "$DEV_UID" "$GROUPS_CSV" 2> "$TMP/kc.err")" \
  || fail compte "compte jetable impossible : $(head -1 "$TMP/kc.err" | cut -c1-200)"
say "  compte jetable, groupes : ${GROUPS_CSV:-aucun}"

# `isolated` : sans adresse de l'hôte sur ce pont (même réglage que lab-runner-net).
docker network create --internal -o com.docker.network.bridge.gateway_mode_ipv4=isolated "$BOX" > /dev/null \
  || fail navigateur "réseau du parcours impossible"
LOCKED=(--read-only --cap-drop ALL --security-opt no-new-privileges --pull never --init)
docker run -d --name "$BOX-relais" "${LOCKED[@]}" --pids-limit 64 -m 128m --network "$BOX" --network-alias relais \
    -e RELAIS_WEB_SEUL=1 "$IMAGE" node relay.js > /dev/null \
  && docker network connect "$SSO_NET" "$BOX-relais" || fail navigateur "relais du parcours impossible"

# Un backend tout juste construit crée ses tables avant d'écouter (plus d'une minute pour certaines
# apps) : jouer trop tôt donnerait des 502 qui ne disent rien de l'app. Sans réponse, on n'a rien jugé.
if [[ -n "$(docker ps -aq --filter "name=^${NAME}-backend$" 2>/dev/null)" ]]; then
  _end=$((SECONDS + ${LAB_PREVIEW_API_WAIT:-240}))
  until docker exec "$BOX-relais" node -e \
      'require("net").connect(8000, process.argv[1]).on("connect", () => process.exit(0)).on("error", () => process.exit(1))' \
      "$NAME-backend" > /dev/null 2>&1; do
    [[ -n "$(docker ps -q --filter "name=^${NAME}-backend$" 2>/dev/null)" ]] || fail essai "le backend de l'essai s'est arrêté — voir le journal de sa construction"
    (( SECONDS < _end )) || fail essai "le backend de l'essai ne répond toujours pas (migrations en cours, ou bloqué)"
    sleep 2
  done
fi

# Tout passe par l'entrée standard : ni montage, ni secret dans les arguments ou `docker inspect`.
printf '%s' "$PASSWORD" > "$TMP/pw"
jq -c --arg d "$DOMAIN_VAL" --arg n "$NAME" --arg u "$ACCOUNT" --rawfile p "$TMP/pw" \
   '{domain: $d, name: $n, user: $u, password: $p, files: .}' "$TMP/files" > "$TMP/demande"
timeout --kill-after=10 "$LIMIT" docker run -i --name "$BOX" "${LOCKED[@]}" --tmpfs /tmp:size=1g,mode=1777 \
    --security-opt "seccomp=$ROOT/runner/seccomp.json" --pids-limit 512 -m 2g --network "$BOX" \
    -e HOME=/tmp ${LAB_PREVIEW_BANC:+-e RUNNER_BANC=1} "$IMAGE" node parcours.js \
    < "$TMP/demande" 2> "$TMP/err" | head -c 5000000 > "$TMP/out"
_rc=${PIPESTATUS[0]}
[[ $_rc -ne 124 && $_rc -ne 137 ]] || fail navigateur "parcours interrompu après ${LIMIT} s"

# Sortie d'un conteneur qui a exécuté du code non relu : relue champ par champ.
if ! tail -n 1 "$TMP/out" | python3 -I -c '
import json, sys
line = sys.stdin.read().strip()
if not line.startswith("PARCOURS="): sys.exit(1)
data = json.loads(line[9:])
def text(v, n): return "".join(c for c in str(v or "") if c.isprintable() or c in "\n\t")[:n]
cases = [{"title": text(c.get("title"), 300).replace("\n", " "),
          "status": c.get("status") if c.get("status") in ("PASSED", "FAILED", "SKIPPED") else "FAILED",
          "message": text(c.get("message"), 3000), "page": text(c.get("page"), 4000),
          "duration_ms": c.get("duration_ms") if isinstance(c.get("duration_ms"), (int, float)) else None}
         for c in (data.get("cases") or [])[:200]]
json.dump({"cases": cases, "error": text(data.get("error"), 3000)}, sys.stdout)' > "$TMP/result" 2>/dev/null; then
  fail navigateur "le navigateur n'a rendu aucun résultat (code $_rc)"
fi
if [[ "$(jq '.cases | length' "$TMP/result")" == 0 ]]; then
  jq -r '.error' "$TMP/result" | head -20 > "$TMP/reasons"
  fail scenarios "aucun scénario n'a pu être joué" "$TMP/reasons"
fi

jq -r '.cases[] | (if .status == "PASSED" then "  ✓ " elif .status == "SKIPPED" then "  · " else "  ✗ " end) + .title
       + (if .status == "FAILED" then "\n" + (.message | split("\n") | .[:12] | map("      " + .) | join("\n")) else "" end)' "$TMP/result"
# Un scénario sauté, ou un arrêt en cours de route, n'est pas un succès.
VERDICT="$(jq -r 'if (.error == "") and all(.cases[]; .status == "PASSED") then "ok" else "ko" end' "$TMP/result")"
jq -r 'select(.error != "") | "  ✗ " + (.error | split("\n")[0])' "$TMP/result"
say "$([[ $VERDICT == ok ]] && echo ✓ || echo ✗) parcours : $(jq -r '"\([.cases[] | select(.status == "PASSED")] | length)/\(.cases | length) réussi(s)"' "$TMP/result")"
jq -c --arg u "$DEV_UID" --arg a "$APP" --arg v "$VERDICT" '"RESULTAT=" + ({ok: true, uid: $u, app: $a, verdict: $v, cases} | tojson)' -r "$TMP/result"
[[ $VERDICT == ok ]]
