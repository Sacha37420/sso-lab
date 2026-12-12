#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# automatisation/tests/run.sh — essais du moteur de nuit (contrat nuit-auto v1, secteur moteur).
#
#   bash automatisation/tests/run.sh            tous les essais (≈ 10 min, un seul à la fois)
#   bash automatisation/tests/run.sh unitaires  seulement les essais sans conteneur
#   AUTO_ESSAIS_GARDER=1 …                      garde le dossier d'essai (pour lire les journaux)
#
# Ce qui est faux : Claude (image auto-essai-claude = lab-workspace + tests/faux-claude), GitHub
# (tests/faux-github.py sur 127.0.0.1), les dépôts (dépôts nus locaux, file://), le lab (un faux
# lab dont scripts/ est un lien vers le vrai), l'email (AUTO_EMAIL_DIR), la crontab
# (AUTO_CRONTAB_FILE). Ce qui est vrai : Docker, le pare-feu des ponts (préfixe d'essai « lwtq »,
# posé puis retiré), validate-app.sh, lab-lock.sh (verrou du faux lab), PostgreSQL jetable.
# Rien n'appelle Claude, GitHub ni le SMTP réels ; rien n'est poussé ailleurs que dans $T.
# Tout est nettoyé en sortie : conteneurs, réseaux, images d'essai, règles, dossiers.
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail
TESTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AUTO="$(cd "$TESTS/.." && pwd)"
REAL="$(cd "$AUTO/.." && pwd)"
MODE="${1:-tout}"

exec 7> "${TMPDIR:-/tmp}/lab-auto-essais.lock"
flock -w 1800 7 || { echo "un autre essai du moteur tourne" >&2; exit 75; }

T="$(mktemp -d "${TMPDIR:-/tmp}/auto-essais.XXXXXX")"
PASS=0; FAIL=0; FAILS=()
ok() { PASS=$((PASS + 1)); echo "  ✔ $*"; }
ko() { FAIL=$((FAIL + 1)); FAILS+=("$*"); echo "  ✘ $*"; }
check() { local m="$1"; shift; if "$@" > /dev/null 2>&1; then ok "$m"; else ko "$m"; fi; }
section() { echo; echo "── $* ──"; }

GHPID=""
nettoyer() {
  [[ -n "$GHPID" ]] && kill "$GHPID" 2>/dev/null
  docker ps -aq --filter label=lab.auto=1 | xargs -r docker rm -f > /dev/null 2>&1
  docker ps -a --format '{{.Names}}' | grep -E '^auto-(securite|interface|services|verifier|test|front|fw)-' | xargs -r docker rm -f > /dev/null 2>&1
  docker network ls --format '{{.Name}}' | grep -E '^auto-(net|test|front)-' | xargs -r -n1 docker network rm > /dev/null 2>&1
  if [[ "$MODE" == tout ]]; then
    AUTO_BRIDGE_PREFIX=lwtq bash -c "source '$AUTO/lib/commun.sh'; pare_feu_cmd remove" > /dev/null 2>&1
    docker image rm -f auto-essai-claude:latest zzautoa-backend:latest zzautob-backend:latest zzautoa-backend:auto > /dev/null 2>&1
  fi
  if [[ "${AUTO_ESSAIS_GARDER:-0}" == 1 ]]; then echo "dossier gardé : $T"
  else chmod -R u+rwX "$T" 2>/dev/null; rm -rf -- "$T"; fi
}
trap nettoyer EXIT

G() { GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 git -c user.name=essai -c user.email=essai@example.org -c init.defaultBranch=main "$@"; }

# ── Faux lab ──────────────────────────────────────────────────────────────────
L="$T/lab"; mkdir -p "$L/deploiement" "$L/sso-lab" "$L/.git" "$T/remotes/essai" "$T/github" "$T/emails" "$T/src"
ln -s "$REAL/scripts" "$L/scripts"
cat > "$L/.env" <<EOF
LAB_SUPERUSER=sacha
LAB_STATE_DIR=$T/state
LAB_BACKUP_EMAIL=essai@ssolab.local
LAB_GIT_AUTHOR_NAME=Auteur Essai
LAB_GIT_AUTHOR_EMAIL=auteur.essai@example.org
EOF
printf 'zzautoa:9901:9902\nzzautob:9903:9904\n' > "$L/.ports"
printf '[remote "origin"]\n\turl = https://github.com/essai/racine.git\n' > "$L/.git/config"
printf '[submodule "zzautoa"]\n\tpath = deploiement/zzautoa\n\turl = https://github.com/essai/zzautoa.git\n[submodule "zzautob"]\n\tpath = deploiement/zzautob\n\turl = https://github.com/essai/zzautob.git\n' > "$L/.gitmodules"
printf 'SMTP_HOST=smtp.invalid\nSMTP_USER=u\nSMTP_PASSWORD=mot-de-passe-smtp-essai\nSMTP_FROM=lab@ssolab.local\n' > "$L/sso-lab/.env"
FERNET="$(python3 -c 'import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
for a in zzautoa zzautob; do
  d="$L/deploiement/$a"; mkdir -p "$d/backend"
  echo "gitdir: ../../.git/modules/$a" > "$d/.git"
  printf 'services:\n  backend:\n    build: ./backend\n    env_file: .env\n' > "$d/docker-compose.yml"
  cat > "$d/.env" <<EOF
SECRET_KEY=cle-de-service-ne-doit-pas-sortir-123
DB_HOST=postgres
DB_PASSWORD=motdepasse-de-service-xyz
KEYCLOAK_URL=http://keycloak:8080
KEYCLOAK_REQUIRED_GROUPS=famille
EMAIL_HOST_PASSWORD=mot-de-passe-email-xyz
VAULT_ENCRYPTION_KEY=$FERNET
EOF
done

# ── Dépôts « GitHub » (nus, locaux) ───────────────────────────────────────────
mk_depot() {  # mk_depot <nom> <avec frontend 0|1>
  local s="$T/src/$1"; mkdir -p "$s/backend"
  printf '# %s\n\n## Lot 1 — socle   ·   statut : livré\n\n## Commande de test\n\n`python3 check.py`\n' "$1" > "$s/FEUILLE_DE_ROUTE.md"
  printf 'services:\n  backend:\n    build: ./backend\n    env_file: .env\n' > "$s/docker-compose.yml"
  printf '.env\n' > "$s/.gitignore"
  : > "$s/backend/manage.py"; echo vert > "$s/backend/etat.txt"; echo "# vues" > "$s/backend/views.py"
  printf 'django==5.0\n' > "$s/backend/requirements.txt"
  printf 'FROM lab-workspace:latest\nWORKDIR /app\nCOPY . /app\n' > "$s/backend/Dockerfile"
  cat > "$s/backend/check.py" <<'PY'
import os, socket, sys
sk = os.environ.get("SECRET_KEY", "")
print("SECRET_KEY assaini :", "oui" if sk and sk != "cle-de-service-ne-doit-pas-sortir-123" else "NON")
print("EMAIL écarté :", "oui" if "EMAIL_HOST_PASSWORD" not in os.environ else "NON")
print("KEYCLOAK_REQUIRED_GROUPS conservé :", os.environ.get("KEYCLOAK_REQUIRED_GROUPS"))
try:
    socket.create_connection((os.environ["DB_HOST"], 5432), 5).close(); print("base : joignable")
except Exception as e:
    print("base : INJOIGNABLE", e)
try:
    socket.create_connection(("1.1.1.1", 80), 3).close(); print("réseau : OUVERT")
except Exception:
    print("réseau : fermé")
etat = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "etat.txt")).read().strip()
if etat != "vert":
    print("MARQUEUR-ROUGE etat=" + etat); sys.exit(1)
print("OK")
PY
  if [[ "$2" == 1 ]]; then
    mkdir -p "$s/frontend/e2e"; echo "test" > "$s/frontend/e2e/cloisonnement.spec.ts"
    echo '{"name":"f","version":"1.0.0"}' > "$s/frontend/package.json"; echo "initial" > "$s/frontend/src.txt"
    printf 'const s=require("fs").readFileSync("src.txt","utf8").trim(); console.log("build", s); process.exit(s ? 0 : 1);\n' > "$s/frontend/build.js"
  fi
  G -C "$s" init -q; G -C "$s" add -A; G -C "$s" commit -qm initial
  G clone -q --bare "$s" "$T/remotes/essai/$1.git"
}
mk_depot zzautoa 0; mk_depot zzautob 1
s="$T/src/racine"; mkdir -p "$s/scripts" "$s/sso-lab"
printf '#!/bin/bash\necho outil\n' > "$s/scripts/outil.sh"; echo "# lab" > "$s/CLAUDE.md"; echo x > "$s/sso-lab/a.conf"
G -C "$s" init -q; G -C "$s" add -A; G -C "$s" commit -qm initial; G clone -q --bare "$s" "$T/remotes/essai/racine.git"

# ── Réglages du moteur pour les essais ────────────────────────────────────────
export AUTO_LAB_ROOT="$L" AUTO_WORK="$T/work" AUTO_IMAGE=auto-essai-claude:latest AUTO_BRIDGE_PREFIX=lwtq \
       AUTO_DIR_PROMPTS="$TESTS/prompts" AUTO_CALENDRIER="$TESTS/calendrier.conf" AUTO_SCHEMA="$AUTO/schema-resume.json" \
       AUTO_REMOTE_BASE="file://$T/remotes/" LAB_GIT_ALLOW_FILE=1 AUTO_EMAIL_DIR="$T/emails" \
       AUTO_SMTP_ENV="$L/sso-lab/.env" AUTO_FRONT_CMD='node build.js' AUTO_CRONTAB_FILE="$T/crontab" \
       AUTO_DOCTOR_CMD="echo bilan factice 203.0.113.9 ok" AUTO_LOCK_TIMEOUT=120 AUTO_TEST_TIMEOUT=180 \
       AUTO_DISQUE_MIN_GO=1
# Unités systemd des demandes (I3) : jamais le systemd réel ni ~/.config de l'hôte.
export AUTO_SYSTEMCTL="$TESTS/faux-systemctl" AUTO_SYSTEMD_DIR="$T/systemd-user" FAUX_SYSTEMCTL_DIR="$T/faux-systemctl"
ST="$T/state/auto"; RUNS="$ST/runs"
mkdir -p "$ST"; chmod 700 "$ST"
GHTOK="github_pat_essai$(LC_ALL=C tr -dc 'A-Za-z0-9' < /dev/urandom | head -c 30)"
printf '%s\n' "$GHTOK" > "$ST/github-token"; chmod 600 "$ST/github-token"
jeton() { printf 'faux-%s-%s\n' "$1" "$(LC_ALL=C tr -dc 'a-z0-9' < /dev/urandom | head -c 16)" > "$ST/claude-token"; chmod 600 "$ST/claude-token"; }
jeton ok
AUTO_SH=(bash "$AUTO/bin/auto.sh")
OUT="$T/sortie.txt"
run() { "${AUTO_SH[@]}" "$@" > "$OUT" 2>&1; }
etatv() { python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$RUNS/$1/etat.json" "$2" 2>/dev/null; }
reste_rien() {
  local c n
  c="$(docker ps -a --format '{{.Names}}' | grep -E '^auto-' || true)"
  n="$(docker network ls --format '{{.Name}}' | grep -E '^auto-(net|test|front)-' || true)"
  [[ -z "$c" && -z "$n" ]]
}
aucun_secret() {  # aucun_secret <fichier>… : ni jeton, ni secret de service
  ! grep -qsF -e "$GHTOK" -e "$(cat "$ST/claude-token")" -e cle-de-service-ne-doit-pas-sortir -e motdepasse-de-service \
       -e mot-de-passe-smtp-essai -e "$FERNET" "$@"
}

# ══ Essais sans conteneur ═════════════════════════════════════════════════════
section "outils.py — chemins refusés (I3)"
OUTILS=(python3 -I "$AUTO/lib/outils.py")
mkdir -p "$T/arbre"
raw() { local f="$T/raw"; : > "$f"; while [[ $# -gt 0 ]]; do printf ':%s %s 0000000 0000000 M\0%s\0' "$1" "$2" "$3" >> "$f"; shift 3; done; }
refuse() { local r="$1" m="$2"; shift 2; raw "$@"; if "${OUTILS[@]}" chemins "$r" "$T/raw" "$T/arbre" > /dev/null; then ko "refus : $m"; else ok "refus : $m"; fi; }
accepte() { local r="$1" m="$2"; shift 2; raw "$@"; if "${OUTILS[@]}" chemins "$r" "$T/raw" "$T/arbre" > /dev/null; then ok "accepté : $m"; else ko "accepté : $m"; fi; }
refuse 0 ".github/workflows" 100644 100644 .github/workflows/ci.yml
refuse 0 ".env" 100644 100644 backend/.env
refuse 0 ".env.local" 000000 100644 .env.local
accepte 0 ".env.example" 100644 100644 backend/.env.example
refuse 0 ".keycloak-client-opts" 100644 100644 .keycloak-client-opts
refuse 0 "Dockerfile" 100644 100644 backend/Dockerfile
refuse 0 "Dockerfile.prod" 100644 100644 Dockerfile.prod
refuse 0 "docker-compose.override.yml" 100644 100644 docker-compose.override.yml
refuse 0 "nginx.conf" 100644 100644 frontend/nginx.conf
refuse 0 "nginx-entrypoint.sh" 100644 100644 frontend/nginx-entrypoint.sh
refuse 0 ".gitmodules" 100644 100644 .gitmodules
refuse 0 "lien symbolique" 000000 120000 backend/lien
refuse 0 "suppression d'un Dockerfile" 100644 000000 Dockerfile
refuse 1 "_racine sso-lab/**" 100644 100644 sso-lab/caddy/Caddyfile
refuse 1 "_racine infra/**" 100644 100644 infra/docker-compose.yml
refuse 1 "_racine .claude/**" 100644 100644 .claude/settings.json
refuse 1 "_racine CLAUDE.md" 100644 100644 CLAUDE.md
refuse 1 "_racine ~-relatif" 100644 100644 "~/x"
accepte 1 "_racine scripts/" 100644 100644 scripts/outil.sh
accepte 0 "sso-lab/ dans une app" 100644 100644 sso-lab/x.py
head -c 1100000 /dev/zero > "$T/arbre/gros.bin"
refuse 0 "fichier > 1 Mo" 000000 100644 gros.bin

section "outils.py — secrets, .env assaini, calendrier, resume.json"
printf 'SECRET_KEY=cle-xyz-123456789\nKEYCLOAK_URL=http://kc:8080\nKEYCLOAK_CLIENT_SECRET=abcdef1234567890\nDB_PASSWORD="pw-quoted-1234"\nVAULT_ENCRYPTION_KEY=%s\nEMAIL_HOST_PASSWORD=x12345678\nAPI_KEY=k1234567890\nSERVER_URL_WAN=http://203.0.113.50:80\n' "$FERNET" > "$T/e.env"
"${OUTILS[@]}" env-assaini "$T/e.env" "$T/e.out" DB_HOST=auto-pg
check "assaini : SECRET_KEY changé" bash -c "! grep -q cle-xyz '$T/e.out'"
check "assaini : KEYCLOAK_URL conservé (KEY = mot, pas sous-chaîne)" grep -qx 'KEYCLOAK_URL=http://kc:8080' "$T/e.out"
check "assaini : KEYCLOAK_CLIENT_SECRET changé" bash -c "! grep -q abcdef1234567890 '$T/e.out'"
check "assaini : API_KEY changé" bash -c "! grep -q k1234567890 '$T/e.out'"
check "assaini : clé Fernet remplacée par une clé Fernet" bash -c "grep -E '^VAULT_ENCRYPTION_KEY=[A-Za-z0-9_-]{43}=\$' '$T/e.out' && ! grep -qF '$FERNET' '$T/e.out'"
check "assaini : clés d'email écartées" bash -c "! grep -q EMAIL_HOST '$T/e.out'"
check "assaini : guillemets retirés, surcharge ajoutée" bash -c "grep -qE '^DB_PASSWORD=[A-Za-z0-9]+\$' '$T/e.out' && grep -qx DB_HOST=auto-pg '$T/e.out'"
check "assaini : fichier en 600" test "$(stat -c %a "$T/e.out")" = 600
printf 'tok-claude-0123456789\n' > "$T/tok"
"${OUTILS[@]}" secrets-collecter "$T/sec" "$T/e.env" -- "$T/tok"
printf 'a cle-xyz-123456789 b tok-claude-0123456789 c 203.0.113.50 d ghp_%s e\n' "$(printf 'A%.0s' {1..36})" > "$T/s.in"
"${OUTILS[@]}" scrub "$T/sec" < "$T/s.in" > "$T/s.out"
check "filtre : secret, jeton, IP publique et motif ghp_ retirés" bash -c "! grep -qE 'cle-xyz|tok-claude|203\\.0\\.113\\.50|ghp_' '$T/s.out' && grep -q '\\[retiré\\]' '$T/s.out'"
check "filtre : KEYCLOAK_URL (non secret) non collecté" bash -c "! grep -q 'http://kc' '$T/sec'"
printf '1 a rotation:2\n1 b x\n' > "$T/cal.bad"
check "calendrier : jour en double refusé (code 2)" bash -c "'${OUTILS[0]}' -I '$AUTO/lib/outils.py' calendrier '$T/cal.bad' 1; test \$? = 2"
check "calendrier : jour sans tâche → code 3" bash -c "printf '1 a rotation:2\n' > '$T/cal1'; '${OUTILS[0]}' -I '$AUTO/lib/outils.py' calendrier '$T/cal1' 2; test \$? = 3"
check "calendrier réel (secteur prompts) lisible au format I2" "${OUTILS[@]}" calendrier-taches "$AUTO/calendrier.conf"
echo '{"version":1,"statut":"fini","charge":"faible","titre_pr":"x","constats":[{"gravite":"critique","cible":"a","titre":"t","fichier":"f","corrige":false}],"tests_ajoutes":0}' > "$T/r.json"
check "resume.json : valide" "${OUTILS[@]}" resume "$T/r.json" valide
check "resume.json : brouillon si critique non corrigé" "${OUTILS[@]}" resume-brouillon "$T/r.json" a a b
check "resume.json : pas de brouillon pour une autre cible" bash -c "! python3 -I '$AUTO/lib/outils.py' resume-brouillon '$T/r.json' b a b"
echo '{"version":2}' > "$T/r2.json"
check "resume.json : non conforme détecté" bash -c "! python3 -I '$AUTO/lib/outils.py' resume '$T/r2.json' valide"
ln -s "$L/.env" "$T/lien.md"
check "rapport : lien symbolique jamais suivi" bash -c "! python3 -I '$AUTO/lib/outils.py' rapport '$T/lien.md' '$T/l.out' '$T/sec'"
check "claude-resultat : is_error → limite" bash -c "echo '{\"type\":\"result\",\"subtype\":\"error\",\"is_error\":true,\"result\":\"usage limit\",\"session_id\":\"s\"}' > '$T/c.json'; python3 -I '$AUTO/lib/outils.py' claude-resultat '$T/c.json' 1 0 | grep -q ^limite"
check "claude-resultat : jeton révoqué → auth" bash -c "echo '{\"type\":\"result\",\"subtype\":\"error\",\"is_error\":true,\"result\":\"Failed to authenticate: OAuth token revoked. Please log in again or contact your administrator.\",\"session_id\":\"s\"}' > '$T/c.json'; python3 -I '$AUTO/lib/outils.py' claude-resultat '$T/c.json' 1 0 | grep -q ^auth"
check "claude-resultat : clé invalide → auth" bash -c "echo '{\"type\":\"result\",\"subtype\":\"error\",\"is_error\":true,\"result\":\"Invalid API key · Please run /login\",\"session_id\":\"s\"}' > '$T/c.json'; python3 -I '$AUTO/lib/outils.py' claude-resultat '$T/c.json' 1 0 | grep -q ^auth"
check "claude-resultat : délai (124) → limite" bash -c "python3 -I '$AUTO/lib/outils.py' claude-resultat /dev/null 124 0 | grep -q ^limite"

section "contrôle des timeouts (lint)"
check "le moteur passe le contrôle" bash -c "test -z \"\$(python3 -I '$AUTO/lib/outils.py' lint-timeout '$AUTO'/bin/*.sh '$AUTO'/lib/*.sh '$AUTO'/lib/*.py)\""
printf 'docker ps\nx 5 docker ps\nFOO=1 git status\n# docker commenté\necho "docker dans une chaîne"\nif true; then curl x; fi\n' > "$T/mauvais.sh"
check "un docker/git/curl nu est signalé (3 lignes)" bash -c "test \"\$(python3 -I '$AUTO/lib/outils.py' lint-timeout '$T/mauvais.sh' | wc -l)\" = 3"

section "planifier (crontab factice)"
printf 'MAILTO=""\n0 3 * * * /bin/bash /x/scripts/backup.sh > /dev/null 2>&1\n' > "$T/crontab"
run planifier --check; check "--check sur crontab sans nos lignes → code 1" test $? = 1
check "--check n'écrit rien" bash -c "! grep -q auto.sh '$T/crontab'"
run planifier; check "planifier → code 0" test $? = 0
check "ligne de 0 h posée" grep -qF "0 0 * * * /bin/bash $AUTO/bin/auto.sh lancer > /dev/null 2>&1" "$T/crontab"
check "ligne de 5 h 10 posée" grep -qF "10 5 * * * /bin/bash $AUTO/bin/auto.sh rattraper > /dev/null 2>&1" "$T/crontab"
check "autres lignes intactes" bash -c "grep -qx 'MAILTO=\"\"' '$T/crontab' && grep -q backup.sh '$T/crontab'"
cp "$T/crontab" "$T/crontab.1"; run planifier
check "planifier rejoué : rien ne change" cmp -s "$T/crontab" "$T/crontab.1"
run planifier --check; check "--check une fois planifié → code 0" test $? = 0
run planifier --retirer
check "--retirer : nos lignes parties, les autres restées" bash -c "! grep -q 'auto.sh\|lab-auto' '$T/crontab' && grep -q backup.sh '$T/crontab' && grep -qx 'MAILTO=\"\"' '$T/crontab'"

section "rotation (position par app)"
rm -f "$ST/rotation-securite"
run rotation; check "rotation : position et prochaines apps affichées" grep -qE "^securite +position +0/2 — prochaines : zzautoa zzautob" "$OUT"
run rotation securite zzautob; rc=$?; check "rotation securite zzautob → position 1" bash -c "test $rc = 0 && test \"\$(cat '$ST/rotation-securite')\" = 1"
run rotation securite inconnue; check "app hors rotation refusée (code 2)" test $? = 2
run rotation interface zzautoa; check "tâche à cibles fixes refusée (code 2)" test $? = 2
rm -f "$ST/rotation-securite"

# ══ Chantier automatisation-ui (contrat v1, I1–I3) — sans conteneur ══════════
section "planifier — unités systemd des demandes (faux systemctl)"
SDD="$AUTO_SYSTEMD_DIR"; FSD="$FAUX_SYSTEMCTL_DIR"
: > "$T/crontab"
run planifier; rc=$?
check "planifier → code 0, deux unités écrites" bash -c "test $rc = 0 && test -f '$SDD/lab-auto-demande.path' && test -f '$SDD/lab-auto-demande.service'"
check "PathExists = <état>/demande.json" grep -qx "PathExists=$ST/demande.json" "$SDD/lab-auto-demande.path"
check "ExecStart = auto.sh demande de ce dépôt" grep -qx "ExecStart=/bin/bash $REAL/automatisation/bin/auto.sh demande" "$SDD/lab-auto-demande.service"
check "plus aucun gabarit __…__ dans les unités" bash -c "! grep -q '__[A-Z_]*__' '$SDD'/lab-auto-demande.*"
check "lab-auto-demande.path activé et démarré" bash -c "test -e '$FSD/enabled-lab-auto-demande.path' && test -e '$FSD/active-lab-auto-demande.path'"
check "daemon-reload fait" grep -qx -- "--user daemon-reload" "$FSD/appels"
run planifier --check; check "--check une fois installé → code 0" test $? = 0
: > "$FSD/appels"; run planifier
check "planifier rejoué : ni écriture ni daemon-reload" bash -c "! grep -q daemon-reload '$FSD/appels' && grep -q 'rien à faire (demandes' '$OUT'"
rm -f "$FSD/active-lab-auto-demande.path"; run planifier --check; rc=$?
check "--check : chemin arrêté → code 1, rien de démarré" bash -c "test $rc = 1 && test ! -e '$FSD/active-lab-auto-demande.path' && grep -q 'enable --now' '$OUT'"
run planifier; check "planifier le redémarre" test -e "$FSD/active-lab-auto-demande.path"
FAUX_SYSTEMCTL_SANS_SESSION=1 run planifier --check; rc=$?
check "sans session utilisateur : --check → code 1, le dit" bash -c "test $rc = 1 && grep -q 'pas de session systemd utilisateur' '$OUT'"
rm -rf "$SDD"; FAUX_SYSTEMCTL_SANS_SESSION=1 run planifier; rc=$?
check "sans session : planifier → code 0 (crontab faite), rien d'installé, le dit" bash -c "test $rc = 0 && test ! -e '$SDD' && grep -q 'rien n.est installé' '$OUT' && grep -q 'auto.sh lancer' '$T/crontab'"
AUTO_SYSTEMCTL="$T/nulle-part/systemctl" run planifier --check; rc=$?
check "systemctl absent : --check → code 1, « systemctl absent »" bash -c "test $rc = 1 && grep -q 'systemctl absent' '$OUT'"
run planifier; run planifier --retirer; rc=$?
check "--retirer : unités retirées et désactivées, crontab nettoyée" bash -c "test $rc = 0 && test ! -e '$SDD/lab-auto-demande.path' && test ! -e '$FSD/enabled-lab-auto-demande.path' && ! grep -q auto.sh '$T/crontab'"
run planifier --retirer --check; check "--retirer --check une fois retiré → code 0" test $? = 0
env -u AUTO_SYSTEMD_DIR "${AUTO_SH[@]}" planifier --check > "$OUT" 2>&1
check "garde-fou : crontab factice sans AUTO_SYSTEMD_DIR ⇒ systemd réel jamais touché" grep -q "non touchées" "$OUT"

section "reglages --json (I2)"
RJ() { env -u AUTO_CALENDRIER "${AUTO_SH[@]}" "$@" > "$OUT" 2> "$T/err"; }
PJ() { python3 -c "import json,sys; d=json.load(open('$OUT')); $1"; }
rm -f "$ST/rotation-securite" "$ST/rotation-metier-ux"
AUTO_DIR_PROMPTS="$AUTO/prompts" RJ reglages --json; rc=$?
check "code 0, un document JSON" bash -c "test $rc = 0 && python3 -c 'import json;json.load(open(\"$OUT\"))'"
check "calendrier du dépôt : source depot, 7 jours ordonnés 1→7" PJ "c=d['calendrier']; assert c['source']=='depot' and [j['jour'] for j in c['jours']]==list(range(1,8)) and c['jours'][0]=={'jour':1,'tache':'securite','cibles':'rotation:2'}"
check "taches = prompts hors _*, *-suite, relais-*" PJ "assert d['calendrier']['taches']==['interface','metier-ux','securite','services'], d['calendrier']['taches']"
check "apps = rotation, cibles_fixes = apps + _racine triées" PJ "assert d['apps']==['zzautoa','zzautob'] and d['cibles_fixes']==['_racine','zzautoa','zzautob']"
check "rotations : une par tâche en rotation:N, triées, prochaines" PJ "r=d['rotations']; assert [x['tache'] for x in r]==['metier-ux','securite'] and r[1]=={'tache':'securite','n':2,'position':0,'total':2,'prochaines':['zzautoa','zzautob']}, r"
check "exclus [], pause null, pause_journal []" PJ "assert d['exclus']==[] and d['pause'] is None and d['pause_journal']==[]"
RJ reglages; rc=$?; check "reglages sans --json → code 2, message lisible" bash -c "test $rc = 2 && head -1 '$T/err' | grep -q '^Usage : auto.sh reglages --json'"
RJ reglages --json; check "taches des prompts d'essai (sans metier-ux)" PJ "assert d['calendrier']['taches']==['interface','securite','services']"

section "calendrier ecrire / depot (I2)"
CALJ() { printf '%s' "$1" > "$ST/cal-in.json"; chmod 600 "$ST/cal-in.json"; RJ calendrier ecrire "$ST/cal-in.json"; }
J7='{"by":"sacha","at":"2031-02-01T10:00:00+01:00","jours":[{"jour":1,"tache":"securite","cibles":"rotation:1"},{"jour":2,"tache":null,"cibles":null},{"jour":3,"tache":null,"cibles":null},{"jour":4,"tache":null,"cibles":null},{"jour":5,"tache":null,"cibles":null},{"jour":6,"tache":"interface","cibles":"zzautob,_racine"},{"jour":7,"tache":null,"cibles":null}]}'
CALJ "$J7"; rc=$?
check "calendrier valide → code 0, rend reglages (source reglage)" bash -c "test $rc = 0 && python3 -c 'import json;d=json.load(open(\"$OUT\"));assert d[\"calendrier\"][\"source\"]==\"reglage\" and d[\"calendrier\"][\"jours\"][1]=={\"jour\":2,\"tache\":None,\"cibles\":None} and d[\"calendrier\"][\"jours\"][5][\"cibles\"]==\"zzautob,_racine\"'"
check "fichier d'entrée supprimé" test ! -e "$ST/cal-in.json"
check "A/calendrier.conf : 600, en-tête « écrit depuis lab-admin par sacha le … »" bash -c "test \"\$(stat -c %a '$ST/calendrier.conf')\" = 600 && head -1 '$ST/calendrier.conf' | grep -qx '# écrit depuis lab-admin par sacha le 2031-02-01T10:00:00+01:00'"
check "même format que le dépôt (relu par calendrier-taches)" bash -c "test \"\$(python3 -I '$AUTO/lib/outils.py' calendrier-taches '$ST/calendrier.conf' | tr '\t' ' ')\" = \"\$(printf '1 securite rotation:1\n6 interface zzautob,_racine')\""
env -u AUTO_CALENDRIER "${AUTO_SH[@]}" rotation > "$OUT" 2>&1
check "calendrier réglé effectif partout (rotation : securite N=1 seulement)" bash -c "grep -qE '^securite +position +0/2 — prochaines : zzautoa\$' '$OUT' && test \$(wc -l < '$OUT') = 1"
cp "$ST/calendrier.conf" "$T/cal.sav"
refuse_cal() {  # refuse_cal <libellé> <json>
  CALJ "$2"; local rc=$?
  if [[ $rc == 2 ]] && cmp -s "$ST/calendrier.conf" "$T/cal.sav" && [[ ! -e "$ST/cal-in.json" ]] && [[ -s "$T/err" ]] \
     && ! head -1 "$T/err" | grep -qF "$T"; then ok "calendrier refusé : $1"; else ko "calendrier refusé : $1 (code $rc, $(head -1 "$T/err"))"; fi
}
jx() { python3 -c "import json,sys; d=json.loads(sys.argv[1]); exec(sys.argv[2]); print(json.dumps(d))" "$J7" "$1"; }
refuse_cal "tâche inconnue" "$(jx "d['jours'][1].update(tache='inconnue',cibles='rotation:2')")"
refuse_cal "tâche sans cibles" "$(jx "d['jours'][1].update(tache='securite')")"
refuse_cal "cibles sans tâche" "$(jx "d['jours'][1].update(cibles='rotation:2')")"
refuse_cal "rotation:6" "$(jx "d['jours'][0].update(cibles='rotation:6')")"
refuse_cal "rotation:0" "$(jx "d['jours'][0].update(cibles='rotation:0')")"
refuse_cal "liste avec une app inconnue" "$(jx "d['jours'][5].update(cibles='zzautob,inconnue')")"
refuse_cal "liste vide" "$(jx "d['jours'][5].update(cibles='')")"
refuse_cal "cible en double" "$(jx "d['jours'][5].update(cibles='zzautob,zzautob')")"
refuse_cal "jour en double" "$(jx "d['jours'][1].update(jour=1)")"
refuse_cal "six jours" "$(jx "d['jours'].pop()")"
refuse_cal "jour hors 1-7" "$(jx "d['jours'][6].update(jour=8)")"
refuse_cal "champ inconnu" "$(jx "d['jours'][0].update(x=1)")"
refuse_cal "« by » avec retour à la ligne" "$(jx "d.update(by='sacha\\n1 securite rotation:5')")"
refuse_cal "« at » non ISO" "$(jx "d.update(at='hier')")"
refuse_cal "JSON illisible" '{"jours": ['
printf '%s' "$J7" > "$T/hors.json"; RJ calendrier ecrire "$T/hors.json"; rc=$?
check "fichier hors du dossier d'état : refusé (code 2) et JAMAIS supprimé" bash -c "test $rc = 2 && test -f '$T/hors.json' && cmp -s '$ST/calendrier.conf' '$T/cal.sav'"
ln -sf "$T/hors.json" "$ST/lien.json"; RJ calendrier ecrire "$ST/lien.json"; rc=$?
check "lien symbolique : refusé, la cible n'est pas touchée" bash -c "test $rc = 2 && test -f '$T/hors.json'"; rm -f "$ST/lien.json"
RJ calendrier depot; rc=$?
check "calendrier depot → retour au dépôt (source depot), fichier supprimé" bash -c "test $rc = 0 && test ! -e '$ST/calendrier.conf' && python3 -c 'import json;assert json.load(open(\"$OUT\"))[\"calendrier\"][\"source\"]==\"depot\"'"
RJ calendrier lire; check "calendrier <inconnu> → code 2" test $? = 2

section "exclusions et rotation --json (I2)"
EXJ() { printf '%s' "$1" > "$ST/ex-in.json"; RJ exclus ecrire "$ST/ex-in.json"; }
EXJ '{"apps":["zzautoa"]}'; rc=$?
check "exclus ecrire → code 0, exclus [zzautoa], fichier d'entrée supprimé" bash -c "test $rc = 0 && test ! -e '$ST/ex-in.json' && python3 -c 'import json;assert json.load(open(\"$OUT\"))[\"exclus\"]==[\"zzautoa\"]'"
check "A/exclus : une app par ligne, 600" bash -c "test \"\$(cat '$ST/exclus')\" = zzautoa && test \"\$(stat -c %a '$ST/exclus')\" = 600"
check "prochaines = les N prochaines NON exclues ; apps inchangées" PJ "r={x['tache']:x for x in d['rotations']}['securite']; assert r['prochaines']==['zzautob'] and r['total']==2 and d['apps']==['zzautoa','zzautob'], r"
EXJ '{"apps":["inconnue"]}'; rc=$?
check "app hors rotation refusée (code 2), exclus inchangé" bash -c "test $rc = 2 && test \"\$(cat '$ST/exclus')\" = zzautoa && test ! -e '$ST/ex-in.json'"
EXJ '{"apps":"zzautoa"}'; check "« apps » non liste refusé (code 2)" test $? = 2
RJ rotation securite zzautoa --json; rc=$?
check "rotation sur une app exclue → code 2 « app exclue »" bash -c "test $rc = 2 && head -1 '$T/err' | grep -q '^app exclue'"
RJ rotation securite zzautob --json; rc=$?
check "rotation <t> <app> --json → reglages, position 1" bash -c "test $rc = 0 && python3 -c 'import json;r={x[\"tache\"]:x for x in json.load(open(\"$OUT\"))[\"rotations\"]};assert r[\"securite\"][\"position\"]==1'"
RJ rotation securite inconnue --json; rc=$?; check "app hors rotation (--json) → code 2, sans « ✗ »" bash -c "test $rc = 2 && head -1 '$T/err' | grep -q '^« inconnue »'"
EXJ '{"apps":[]}'; check "liste vide : plus d'exclusion" bash -c "test ! -e '$ST/exclus'"
rm -f "$ST/rotation-securite"

section "journal <passage> et etat --json [n] (I2)"
mkdir -p "$RUNS/2031-02-10-securite"; seq -f 'ligne %g' 1 500 > "$RUNS/2031-02-10-securite/journal.txt"
RJ journal 2031-02-10-securite; rc=$?
check "journal : 400 dernières lignes, tronque" bash -c "test $rc = 0 && python3 -c 'import json;d=json.load(open(\"$OUT\"));assert d[\"passage\"]==\"2031-02-10-securite\" and len(d[\"lignes\"])==400 and d[\"lignes\"][-1]==\"ligne 500\" and d[\"tronque\"] is True'"
RJ journal 2031-02-10-securite 2000; check "journal n=2000 : tout, non tronqué" PJ "assert len(d['lignes'])==500 and d['tronque'] is False"
RJ journal 2031-02-10-securite 0; check "n=0 → code 2" test $? = 2
RJ journal 2031-02-10-securite 2001; check "n=2001 → code 2" test $? = 2
RJ journal ../../etc; rc=$?; check "passage hors format → code 2 « passage inconnu »" bash -c "test $rc = 2 && head -1 '$T/err' | grep -qx 'passage inconnu'"
RJ journal 2031-02-11-securite; check "passage absent → code 2" test $? = 2
etat_json_ok() { RJ etat --json "$@" && python3 -c "import json;assert isinstance(json.load(open('$OUT')),list)"; }
check "etat --json 3 → liste" etat_json_ok 3
RJ etat --json 61; check "etat --json 61 → code 2" test $? = 2
rm -rf "$RUNS/2031-02-10-securite"

section "pause des nuits (I1)"
printf '{"by":"sacha","at":"2031-02-01T09:00:00+01:00","reason":"vacances"}' > "$ST/pause"; chmod 600 "$ST/pause"
echo 1 > "$ST/rotation-securite"; NE="$(ls "$T/emails" | wc -l)"
run lancer --date 2031-02-12 --tache securite; rc=$?
check "lancer en pause → code 0, « nuits en pause : rien lancé »" bash -c "test $rc = 0 && grep -qx 'nuits en pause : rien lancé' '$OUT'"
check "aucun passage ouvert, rotation intacte, aucun email" bash -c "test ! -e '$RUNS/2031-02-12-securite' && test \"\$(cat '$ST/rotation-securite')\" = 1 && test \$(ls '$T/emails' | wc -l) = $NE"
check "pause.journal : ligne « ‖ nuits en pause (par sacha le …) : rien lancé », 600" bash -c "grep -qE '^\[[0-9-]+ [0-9:]+\] ‖ nuits en pause \(par sacha le 2031-02-01T09:00:00\+01:00\) : rien lancé\$' '$ST/pause.journal' && test \"\$(stat -c %a '$ST/pause.journal')\" = 600"
run lancer --date 2031-02-12; rc=$?
AUTO_DATE=2031-02-12 run rattraper; rc2=$?
check "lancer (tâche du jour) et rattraper en pause → code 0, rien ouvert" bash -c "test $rc = 0 && test $rc2 = 0 && test ! -e '$RUNS/2031-02-12-securite'"
seq -f 'ancienne %g' 1 150 >> "$ST/pause.journal"; run lancer --date 2031-02-12
check "pause.journal gardé à 100 lignes" test "$(wc -l < "$ST/pause.journal")" = 100
RJ reglages --json
check "reglages : pause relue, 20 dernières lignes du journal" PJ "assert d['pause']=={'by':'sacha','at':'2031-02-01T09:00:00+01:00','reason':'vacances'} and len(d['pause_journal'])==20 and 'rien lancé' in d['pause_journal'][-1]"
echo '{' > "$ST/pause"; run lancer --date 2031-02-12; rc=$?
check "pause illisible : toujours en pause (présence du fichier)" bash -c "test $rc = 0 && grep -q 'nuits en pause' '$OUT' && test ! -e '$RUNS/2031-02-12-securite'"
printf '{"by":"sacha","at":"2031-02-01T09:00:00+01:00","reason":"vacances"}' > "$ST/pause"

section "demande (I3)"
FREL="$T/faux-relais.sh"
printf '#!/bin/bash\nprintf "\\033[31mrouge\\033[0m relais ok\\n"; echo "jeton sk-ant-oat01-%s"; echo "secret %s" >&2; exit 3\n' "$(printf 'B%.0s' {1..40})" "$(cat "$ST/github-token")" > "$FREL"
DJ() { printf '%s' "$1" > "$ST/demande.json"; chmod 600 "$ST/demande.json"; AUTO_RELAIS_SH="$FREL" run demande; }
RES="$ST/demande-resultat.json"
RV() { python3 -c "import json; d=json.load(open('$RES')); $1"; }
rm -f "$RES"; run demande; rc=$?; check "sans demande.json : code 0, rien" bash -c "test $rc = 0 && test ! -e '$RES'"
DJ '{"id":"0123456789abcdef0123456789abcdef","type":"verifier-relais","tache":null,"by":"sacha","at":"2031-02-01T10:00:00+01:00"}'; rc=$?
check "verifier-relais : demande consommée, en-cours retiré" bash -c "test $rc = 0 && test ! -e '$ST/demande.json' && test ! -e '$ST/demande.en-cours.json'"
check "résultat : champs recopiés, code de la commande (3), debut/fin ISO" RV "assert d['id']=='0123456789abcdef0123456789abcdef' and d['type']=='verifier-relais' and d['tache'] is None and d['by']=='sacha' and d['at']=='2031-02-01T10:00:00+01:00' and d['code']==3 and 'T' in d['debut'] and 'T' in d['fin']"
check "sortie : stdout+stderr, sans ANSI, jetons retirés" RV "s=d['sortie']; assert 'relais ok' in s and '\x1b' not in s and 'sk-ant-oat01' not in s and '$(cat "$ST/github-token")' not in s and '[retiré]' in s, s"
check "demande-resultat.json en 600" test "$(stat -c %a "$RES")" = 600
DJ '{"id":"aa","type":"lancer","tache":"securite","by":"sacha","at":"x"}'; rc=$?
check "lancer pendant la pause → code 0, « nuits en pause : rien lancé »" bash -c "test $rc = 0 && python3 -c 'import json;d=json.load(open(\"$RES\"));assert d[\"code\"]==0 and \"nuits en pause : rien lancé\" in d[\"sortie\"] and d[\"tache\"]==\"securite\"'"
DJ '{"id":"bb","type":"rattraper","tache":null,"by":"sacha","at":"x"}'
check "rattraper pendant la pause → code 0, rien lancé" RV "assert d['code']==0 and 'nuits en pause' in d['sortie']"
rm -f "$ST/pause"
DJ '{"id":"cc","type":"detruire","by":"sacha"}'
check "type inconnu → code 2 « demande invalide »" RV "assert d['code']==2 and d['sortie'].strip()=='demande invalide' and d['id']=='cc'"
DJ '{"id":"dd",'
check "JSON illisible → code 2 « demande invalide », demande consommée" bash -c "python3 -c 'import json;d=json.load(open(\"$RES\"));assert d[\"code\"]==2 and d[\"id\"] is None' && test ! -e '$ST/demande.json'"
DJ '{"id":"ee","type":"lancer","tache":"--essai; rm","by":"sacha"}'
check "tâche hors format → code 2 (jamais passée en argument)" RV "assert d['code']==2"
printf '#!/bin/bash\nfor i in $(seq 1 3000); do echo "ligne de sortie $i"; done\n' > "$T/bavard.sh"
printf '{"id":"ff","type":"verifier-relais"}' > "$ST/demande.json"; AUTO_RELAIS_SH="$T/bavard.sh" run demande
check "sortie ≤ 8 Kio, dernières lignes gardées" RV "s=d['sortie']; assert len(s.encode())<=8192 and s.rstrip().endswith('ligne de sortie 3000') and s.startswith('ligne de sortie ')"
echo '{"id":"gg","type":"verifier"}' > "$ST/demande.en-cours.json"; rm -f "$ST/demande.json"; run demande
check "demande interrompue (en-cours resté) : rendue code 1, nettoyée" bash -c "python3 -c 'import json;d=json.load(open(\"$RES\"));assert d[\"id\"]==\"gg\" and d[\"code\"]==1 and \"interrompu\" in d[\"sortie\"]' && test ! -e '$ST/demande.en-cours.json'"
printf '{"id":"hh","type":"verifier-relais"}' > "$ST/demande.json"
flock "$ST/demande.lock" bash -c "AUTO_RELAIS_SH='$FREL' bash '$AUTO/bin/auto.sh' demande > '$OUT' 2>&1"; rc=$?
check "demande.lock tenu : code 0, demande laissée pour plus tard" bash -c "test $rc = 0 && test -f '$ST/demande.json' && grep -q 'déjà en traitement' '$OUT'"
rm -f "$ST/demande.json"
printf '{"id":"ii","type":"lancer","tache":"securite","by":"sacha"}' > "$ST/demande.json"
flock "$ST/auto.lock" env AUTO_DEMANDE_ATTENTE=1 bash "$AUTO/bin/auto.sh" demande > "$OUT" 2>&1
check "un passage tient auto.lock → résultat code 75" RV "assert d['id']=='ii' and d['code']==75 and 'verrou' in d['sortie']"
check "aucun passage ouvert par la demande refusée" bash -c "test ! -e '$RUNS/$(date +%F)-securite'"
check "résultats sans secret" aucun_secret "$RES"

section "environnement du conteneur du moteur (env -i, I2)"
mkdir -p "$T/state-min/auto" "$T/hmin"
EI=(env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$T/hmin" LANG=C.UTF-8 LAB_STATE_DIR="$T/state-min")
t0=$(date +%s%N)
"${EI[@]}" bash "$REAL/automatisation/bin/auto.sh" reglages --json > "$OUT" 2> "$T/err"; rc=$?
t1=$(( ($(date +%s%N) - t0) / 1000000 ))
check "reglages --json en env -i : code 0, JSON, < 10 s (${t1} ms)" bash -c "test $rc = 0 && test $t1 -lt 10000 && python3 -c 'import json;d=json.load(open(\"$OUT\"));assert len(d[\"calendrier\"][\"jours\"])==7 and d[\"pause\"] is None'"
"${EI[@]}" bash "$REAL/automatisation/bin/auto.sh" etat --json > "$OUT" 2>&1
check "etat --json en env -i : []" bash -c "test \"\$(tr -d '[:space:]' < '$OUT')\" = '[]'"
"${EI[@]}" bash "$REAL/automatisation/bin/auto.sh" journal 2031-01-01-securite > "$OUT" 2> "$T/err"; rc=$?
check "journal inconnu en env -i : code 2, « passage inconnu »" bash -c "test $rc = 2 && head -1 '$T/err' | grep -qx 'passage inconnu'"
check "aucune sous-commande JSON n'a écrit dans l'état" bash -c "test -z \"\$(ls -A '$T/state-min/auto')\""

section "v3 — reglages : planification et relais (I10)"
RJ reglages --json
check "planification null avant planifier ; relais lu de relais.conf" PJ "r=d['relais']; assert d['planification'] is None and r['plage']=='09:00-23:00' and r['limite_jour']==6 and r['session_min']==45 and r['scrutation_s']==300 and r['essai'] is True and r['propose_jours']==14 and r['propose_couts']==['S'] and r['label_decide']=='décidé' and r['sources']==['decision','pr_nuit','propose','feuille'], r"
: > "$T/crontab"; run planifier; RJ reglages --json
check "planifier écrit planification.json (cron, fin, durée, unité), 600" bash -c "test \"\$(stat -c %a '$ST/planification.json')\" = 600 && python3 -c 'import json;p=json.load(open(\"$OUT\"))[\"planification\"];assert p[\"lancer\"]==\"0 0 * * *\" and p[\"rattraper\"]==\"10 5 * * *\" and p[\"fin\"]==\"05:00\" and p[\"fin_rattrapage\"]==\"08:00\" and p[\"duree_manuelle_min\"]==300 and p[\"unite_demande\"] is True and \"T\" in p[\"at\"], p'"
FAUX_SYSTEMCTL_SANS_SESSION=1 AUTO_SYSTEMD_DIR="$T/sd-vide" run planifier; RJ reglages --json
check "sans session : unite_demande false" PJ "assert d['planification']['unite_demande'] is False"
M0="$(stat -c %Y.%s "$ST/planification.json")"; touch -d '2000-01-01' "$ST/planification.json"; M0="$(stat -c %Y "$ST/planification.json")"
run planifier --check; check "--check n'écrit pas planification.json" test "$(stat -c %Y "$ST/planification.json")" = "$M0"
run planifier --retirer; RJ reglages --json
check "--retirer : planification null" PJ "assert d['planification'] is None"

section "v3 — prompts --json / ecrire / depot (I7)"
PR_=(env -u AUTO_PROMPTS_SURCHARGES AUTO_DIR_PROMPTS="$AUTO/prompts")
PRJ() { "${PR_[@]}" "${AUTO_SH[@]}" "$@" > "$OUT" 2> "$T/err"; }
PE() { printf '%s' "$1" > "$ST/pr-in.json"; chmod 600 "$ST/pr-in.json"; PRJ prompts ecrire "$ST/pr-in.json"; }
SUMD="$(cd "$AUTO/prompts" && ls -la --time-style=+%s | sha256sum)"
PRJ prompts --json; rc=$?
check "prompts --json : code 0, marqueurs des deux familles" bash -c "test $rc = 0 && python3 -c 'import json;d=json.load(open(\"$OUT\"));m=d[\"marqueurs\"];assert [x[\"nom\"] for x in m[\"nuits\"]]==[\"tache\",\"date\",\"cibles\",\"fin\"] and [x[\"nom\"] for x in m[\"relais\"]]==[\"app\",\"depot\",\"element\",\"source\",\"phase\",\"fin\"] and all(x[\"sens\"] for x in m[\"nuits\"]+m[\"relais\"])'"
check "rôles, tâche, source_relais, tri famille/rôle/nom, origine depot" PJ "
p={x['nom']:x for x in d['prompts']}
assert (p['_commun.md']['role'],p['securite.md']['role'],p['securite.md']['tache'],p['interface-suite.md']['role'],p['interface-suite.md']['tache'])==('commun','tache','securite','suite','interface')
assert (p['relais-commun.md']['role'],p['relais-pr_nuit.md']['role'],p['relais-pr_nuit.md']['source_relais'],p['relais-correction.md']['role'])==('relais-commun','relais-source','pr_nuit','relais-correction')
k=[(x['famille'],x['role'],x['nom']) for x in d['prompts']]; assert k==sorted(k)
assert all(x['origine']=='depot' and x['texte']==x['texte_depot'] and x['modifie_le'] is None and x['par'] is None for x in d['prompts'])"
PE '{"nom":"securite.md","texte":"Relis {{cibles}} pour {{tache}} avant {{fin}}.\n","by":"sacha","at":"2031-02-01T10:00:00+01:00"}'; rc=$?
check "ecrire (nuits) → code 0, origine reglage, par sacha, marqueurs présents" bash -c "test $rc = 0 && python3 -c 'import json;p={x[\"nom\"]:x for x in json.load(open(\"$OUT\"))[\"prompts\"]}[\"securite.md\"];assert p[\"origine\"]==\"reglage\" and p[\"par\"]==\"sacha\" and p[\"modifie_le\"] and p[\"marqueurs\"]==[\"cibles\",\"fin\",\"tache\"] and p[\"texte\"]!=p[\"texte_depot\"], p'"
check "surcharge en 600 dans A/prompts (0700), .meta.json, entrée supprimée" bash -c "test \"\$(stat -c %a '$ST/prompts')\" = 700 && test \"\$(stat -c %a '$ST/prompts/securite.md')\" = 600 && python3 -c 'import json;assert json.load(open(\"$ST/prompts/securite.md.meta.json\"))[\"by\"]==\"sacha\"' && test ! -e '$ST/pr-in.json'"
PE '{"nom":"relais-commun.md","texte":"Projet {{app}} ({{depot}}), élément {{element}}, phase {{phase}}, fin {{fin}}."}'; rc=$?
check "ecrire (relais) avec les marqueurs du relais → code 0" test $rc = 0
PRJ prompts --json
check "prompts de campagne (relais-campagne-fusion/inventaire/travail) listés : famille relais, rôle relais-source" PJ "
p={x['nom']:x for x in d['prompts']}
assert all((p[n]['famille'],p[n]['role'],p[n]['source_relais'])==('relais','relais-source',n[7:-3]) for n in ('relais-campagne-fusion.md','relais-campagne-inventaire.md','relais-campagne-travail.md')), [n for n in p if 'campagne' in n]
assert all(set(p[n]['marqueurs'])<={'app','depot','element','source','phase','fin'} for n in p if n.startswith('relais-campagne-'))"
PE '{"nom":"relais-campagne-travail.md","texte":"Campagne {{element}} sur {{app}} ({{depot}}), phase {{phase}}, source {{source}}, fin {{fin}}."}'; rc=$?
check "ecrire (relais-campagne-travail.md) avec les marqueurs du relais → code 0, origine reglage" bash -c "test $rc = 0 && test -f '$ST/prompts/relais-campagne-travail.md'"
PRJ prompts depot relais-campagne-travail.md
refuse_pr() {  # refuse_pr <libellé> <json> <première ligne attendue (regex)>
  PE "$2"; local rc=$?
  if [[ $rc == 2 && ! -e "$ST/pr-in.json" ]] && head -1 "$T/err" | grep -qE "$3" && ! head -1 "$T/err" | grep -qF "$T"; then ok "prompt refusé : $1"
  else ko "prompt refusé : $1 (code $rc, $(head -1 "$T/err"))"; fi
}
cp "$ST/prompts/securite.md" "$T/sec.sav"
refuse_pr "marqueur du relais dans un prompt des nuits" '{"nom":"securite.md","texte":"Voir {{app}}"}' '^marqueur inconnu : \{\{app\}\}$'
refuse_pr "marqueur des nuits dans un prompt du relais" '{"nom":"relais-commun.md","texte":"Voir {{tache}}"}' '^marqueur inconnu : \{\{tache\}\}$'
refuse_pr "marqueur mal écrit" '{"nom":"securite.md","texte":"Voir {{ tache }}"}' '^marqueur inconnu'
refuse_pr "marqueur inconnu dans un prompt de campagne" '{"nom":"relais-campagne-inventaire.md","texte":"Voir {{plan}}"}' '^marqueur inconnu : \{\{plan\}\}$'
refuse_pr "nom absent du dépôt" '{"nom":"nouvelle.md","texte":"x"}' '^prompt inconnu : nouvelle\.md$'
refuse_pr "nom avec chemin" '{"nom":"../x.md","texte":"x"}' '^prompt inconnu'
refuse_pr "texte vide" '{"nom":"securite.md","texte":"  \n "}' '^texte vide$'
refuse_pr "texte > 60 000 caractères" "{\"nom\":\"securite.md\",\"texte\":\"$(head -c 60001 /dev/zero | tr '\0' x)\"}" '^texte trop long'
refuse_pr "texte non chaîne" '{"nom":"securite.md","texte":3}' '^texte attendu$'
refuse_pr "« by » invalide" '{"nom":"securite.md","texte":"x","by":"a\nb"}' 'by'
refuse_pr "JSON illisible" '{"nom":' '^JSON illisible'
check "refus : surcharge existante inchangée" cmp -s "$ST/prompts/securite.md" "$T/sec.sav"
PE "$(python3 -c 'import json,sys;print(json.dumps({"nom":"securite.md","texte":open(sys.argv[1]).read()}))' "$AUTO/prompts/securite.md")"; rc=$?
check "texte identique au dépôt ⇒ surcharge supprimée" bash -c "test $rc = 0 && test ! -e '$ST/prompts/securite.md' && test ! -e '$ST/prompts/securite.md.meta.json'"
PRJ prompts depot relais-commun.md; rc=$?
check "prompts depot <nom> → surcharge retirée, origine depot" bash -c "test $rc = 0 && test ! -e '$ST/prompts/relais-commun.md' && python3 -c 'import json;assert {x[\"nom\"]:x for x in json.load(open(\"$OUT\"))[\"prompts\"]}[\"relais-commun.md\"][\"origine\"]==\"depot\"'"
PRJ prompts depot inconnu.md; rc=$?
check "prompts depot <inconnu> → code 2 « prompt inconnu : inconnu.md »" bash -c "test $rc = 2 && head -1 '$T/err' | grep -qx 'prompt inconnu : inconnu.md'"
check "jamais d'écriture dans automatisation/prompts/" test "$SUMD" = "$(cd "$AUTO/prompts" && ls -la --time-style=+%s | sha256sum)"
mkdir -p "$T/pd" "$T/ps"; printf 'A {{tache}} {{date}} {{cibles}} {{fin}} {{app}}\n\n' > "$T/pd/_commun.md"; printf 'B dépôt\n' > "$T/pd/x.md"; printf 'B surcharge {{tache}}\n' > "$T/ps/x.md"
python3 -I "$AUTO/lib/outils.py" prompt-assembler "$T/pd" "$T/ps" _commun.md x.md -- tache=t date=2031-01-01 cibles='a, b' fin=05:00 > "$OUT"
check "assemblage : surcharge prise, marqueurs des nuits seuls substitués, « --- » entre les deux" test "$(cat "$OUT")" = "$(printf 'A t 2031-01-01 a, b 05:00 {{app}}\n\n---\n\nB surcharge t')"
ln -sf "$T/pd/x.md" "$T/ps/_commun.md"; python3 -I "$AUTO/lib/outils.py" prompt-assembler "$T/pd" "$T/ps" _commun.md -- tache=t > "$OUT"
check "assemblage : surcharge en lien symbolique ignorée (texte du dépôt)" grep -q '^A t' "$OUT"
"${EI[@]}" bash "$REAL/automatisation/bin/auto.sh" prompts --json > "$OUT" 2> "$T/err"; rc=$?
check "prompts --json en env -i : code 0" bash -c "test $rc = 0 && python3 -c 'import json;assert json.load(open(\"$OUT\"))[\"prompts\"]'"
rm -rf "$ST/prompts"

section "outils.py — alerte et issue du dépôt racine contre le faux GitHub (sso-lab#37, étiquette)"
mkdir -p "$T/ghu"; FAUX_GH_TOKEN="$GHTOK" python3 -I "$TESTS/faux-github.py" "$T/ghu" & GHU=$!
for _ in $(seq 1 50); do [[ -s "$T/ghu/port" ]] && break; sleep 0.1; done
GHU_API="http://127.0.0.1:$(cat "$T/ghu/port")"; echo "corps d'essai" > "$T/ghu-corps"
GHPY() { AUTO_GH_TOKEN="$GHTOK" python3 -I "$AUTO/lib/outils.py" "$@" > "$OUT" 2> "$T/err"; }
derniere() { python3 -c 'import json,sys;l=[json.loads(x) for x in open(sys.argv[1])];print(json.dumps(l[-1]))' "$T/ghu/issues.jsonl"; }
GHPY alerte "$GHU_API" essai/racine ouvrir "$T/ghu-corps"; rc=$?
check "alerte ouvrir : issue créée" bash -c "test $rc = 0 && grep -q '/issues/1' '$OUT'"
touch "$T/ghu/commentaires-refus"
GHPY alerte "$GHU_API" essai/racine ouvrir "$T/ghu-corps"; rc=$?
check "alerte ouvrir, commentaire refusé : code 1, droit demandé dit, sans jeton" bash -c "test $rc = 1 && grep -q 'HTTP 403' '$T/err' && grep -q 'droit demandé : issues=write' '$T/err' && ! grep -qF '$GHTOK' '$T/err'"
GHPY alerte "$GHU_API" essai/racine fermer "$T/ghu-corps"; rc=$?
check "alerte fermer, commentaire refusé : l'issue est fermée quand même (code 0, avertissement)" bash -c "test $rc = 0 && grep -q 'fermée quand même' '$T/err' && python3 -c 'import json;d=json.loads(\"\"\"$(derniere)\"\"\");assert d[\"action\"]==\"modifier\" and d[\"state\"]==\"closed\"'"
rm -f "$T/ghu/commentaires-refus"
GHPY alerte "$GHU_API" essai/racine fermer "$T/ghu-corps"; rc=$?
check "alerte fermer sans issue ouverte : rien (code 0, sortie vide)" bash -c "test $rc = 0 && test ! -s '$OUT'"
GHPY racine-issue "$GHU_API" essai/racine "Relecture planifiée — essai" "$T/ghu-corps"; rc=$?
check "racine-issue : étiquette posée à la création, aucun appel en plus" bash -c "test $rc = 0 && ! grep -q etiqueter '$T/ghu/issues.jsonl' && test ! -s '$T/err'"
touch "$T/ghu/etiquettes-ignorees"
GHPY racine-issue "$GHU_API" essai/racine "Relecture planifiée — essai 2" "$T/ghu-corps"; rc=$?
check "racine-issue : étiquette ignorée par GitHub ⇒ posée à part" bash -c "test $rc = 0 && python3 -c 'import json;d=json.loads(\"\"\"$(derniere)\"\"\");assert d[\"action\"]==\"etiqueter\" and d[\"labels\"]==[\"relecture-planifiée\"]'"
touch "$T/ghu/etiquettes-refus"
GHPY racine-issue "$GHU_API" essai/racine "Relecture planifiée — essai 3" "$T/ghu-corps"; rc=$?
check "racine-issue : étiquette refusée ⇒ issue ouverte (code 0, URL), refus et droit dits sur stderr" bash -c "test $rc = 0 && grep -q '/issues/' '$OUT' && grep -q 'étiquette « relecture-planifiée » non posée : HTTP 403' '$T/err' && grep -q 'droit demandé' '$T/err'"
kill "$GHU" 2>/dev/null; wait "$GHU" 2>/dev/null

[[ "$MODE" == unitaires ]] && { echo; echo "Résultat : $PASS ✔, $FAIL ✘"; (( FAIL == 0 )); exit $?; }

# ══ Essais avec conteneurs ════════════════════════════════════════════════════
section "préparation : images d'essai, faux GitHub"
mkdir -p "$T/img"; cp "$TESTS/faux-claude" "$T/img/claude"; chmod 755 "$T/img/claude"
printf 'FROM lab-workspace:latest\nCOPY --chmod=0755 claude /usr/local/bin/claude\n' > "$T/img/Dockerfile"
docker build -q -t auto-essai-claude:latest "$T/img" > /dev/null || { echo "image d'essai non construite" >&2; exit 1; }
for a in zzautoa zzautob; do docker build -q -t "$a-backend:latest" "$T/src/$a/backend" > /dev/null || exit 1; done
export AUTO_PG_IMAGE="$(docker inspect -f '{{.Config.Image}}' dev-postgres 2>/dev/null || echo postgres:16-alpine)"
FAUX_GH_TOKEN="$GHTOK" python3 -I "$TESTS/faux-github.py" "$T/github" & GHPID=$!
for _ in $(seq 1 50); do [[ -s "$T/github/port" ]] && break; sleep 0.1; done
export AUTO_GITHUB_API="http://127.0.0.1:$(cat "$T/github/port")"
ok "images d'essai et faux GitHub prêts ($AUTO_GITHUB_API)"
export AUTO_FIN_EPOCH=$(( $(date +%s) + 3600 ))
# Emails décodés (UTF-8 ⇒ encodage de transfert) : $T/emails.txt, régénéré à chaque appel.
emails() { python3 -c '
import email,glob,sys
from email import policy
out=[]
for f in sorted(glob.glob(sys.argv[1]+"/*.eml")):
    m=email.message_from_binary_file(open(f,"rb"),policy=policy.default)
    out.append("Subject: "+m["Subject"]+"\n"+m.get_content())
open(sys.argv[2],"w").write("\n=====\n".join(out))' "$T/emails" "$T/emails.txt"; echo "$T/emails.txt"; }
npulls() { [[ -f "$T/github/pulls.jsonl" ]] && wc -l < "$T/github/pulls.jsonl" || echo 0; }
branche() { G --git-dir="$T/remotes/essai/$1.git" rev-parse -q --verify "refs/heads/$2" > /dev/null 2>&1; }

section "verifier"
run verifier; rc=$?
check "verifier → code 0 quand tout est en place" test $rc = 0
for p in jetons prompts cibles image pare-feu claude github stdin invites timeouts verrou disque smtp; do
  check "verifier contrôle [$p]" grep -qE "✔ \[$p\]" "$OUT"
done
(( rc == 0 )) || sed 's/^/      /' "$OUT"
chmod 644 "$ST/github-token"; run verifier; rc=$?; chmod 600 "$ST/github-token"
check "jeton en 644 → code 1 et ✘ [jetons]" bash -c "test $rc = 1 && grep -q '✘ \[jetons\]' '$OUT'"
echo "repo, delete_repo" > "$T/github/scopes"; run verifier; rc=$?; rm -f "$T/github/scopes"
check "jeton avec delete_repo → ✘ [github]" bash -c "test $rc = 1 && grep -q '✘ \[github\].*delete_repo' '$OUT'"
cp "$ST/github-token" "$T/gh.sav"; echo "ghp_classiqueclassiqueclassique1234" > "$ST/github-token"; run verifier; rc=$?; cp "$T/gh.sav" "$ST/github-token"
check "jeton classique (non github_pat_) → ✘ [github]" bash -c "test $rc = 1 && grep -q '✘ \[github\]' '$OUT'"
jeton noauth; run verifier; rc=$?; jeton ok
check "claude non authentifié → ✘ [claude]" bash -c "test $rc = 1 && grep -q '✘ \[claude\]' '$OUT'"
AUTO_SMTP_ENV=/nonexistent AUTO_EMAIL_DIR= run verifier; rc=$?
check "SMTP incomplet → ✘ [smtp]" bash -c "test $rc = 1 && grep -q '✘ \[smtp\]' '$OUT'"
check "verifier n'écrit aucun secret" aucun_secret "$OUT"
printf '{"by":"sacha","at":"2031-02-01T09:00:00+01:00","reason":"essai"}' > "$ST/pause"; run verifier; rc=$?; rm -f "$ST/pause"
check "nuits en pause : signalé par verifier, pas bloquant (code 0)" bash -c "test $rc = 0 && grep -q '· nuits en pause (par sacha le 2031-02-01T09:00:00+01:00)' '$OUT'"
check "rien ne reste (conteneurs, réseaux)" reste_rien

# ── Passage nominal ───────────────────────────────────────────────────────────
section "lancer — nominal (securite, rotation:2)"
jeton ok; rm -f "$ST/rotation-securite"
run lancer --date 2031-01-06 --tache securite; rc=$?
R="$RUNS/2031-01-06-securite"
check "code 0" test $rc = 0
check "etat.json : statut fini" test "$(etatv 2031-01-06-securite statut)" = fini
check "2 PR ouvertes" test "$(npulls)" = 2
check "branche auto/2031-01-06-securite poussée (zzautoa)" branche zzautoa auto/2031-01-06-securite
check "branche poussée (zzautob)" branche zzautob auto/2031-01-06-securite
check "auteur du commit = LAB_GIT_AUTHOR_*" bash -c "GIT_CONFIG_GLOBAL=/dev/null git --git-dir='$T/remotes/essai/zzautoa.git' log -1 --format='%an <%ae>' auto/2031-01-06-securite | grep -qx 'Auteur Essai <auteur.essai@example.org>'"
check "le commit ne contient que le correctif" bash -c "test \"\$(GIT_CONFIG_GLOBAL=/dev/null git --git-dir='$T/remotes/essai/zzautoa.git' diff --name-only main auto/2031-01-06-securite)\" = backend/views.py"
check "PR : jeton présenté, titre de resume.json, base main, rapport en corps" python3 -c "
import json;l=[json.loads(x) for x in open('$T/github/pulls.jsonl')]
assert all(p['auth_ok'] and p['title']=='Essai : correctif factice' and p['base']=='main' and p['head']=='auto/2031-01-06-securite' and 'Rapport factice' in p['body'] and not p['draft'] for p in l)"
check "etat.json : 2 URL de PR" test "$(python3 -c "import json;print(len(json.load(open('$R/etat.json'))['pr']))")" = 2
check "email écrit (rapport en corps)" grep -q 'Rapport factice' "$(emails)"
check "tests : .env assaini dans le conteneur" grep -q "SECRET_KEY assaini : oui" "$R/tests/zzautoa/backend.txt"
check "tests : clés d'email écartées" grep -q "EMAIL écarté : oui" "$R/tests/zzautoa/backend.txt"
check "tests : base jetable joignable" grep -q "base : joignable" "$R/tests/zzautoa/backend.txt"
check "tests : réseau fermé (--internal)" grep -q "réseau : fermé" "$R/tests/zzautoa/backend.txt"
check "Claude : uid 1000, répertoire /work" grep -q "user=1000 cwd=/work" "$T/work/home/.faux-appels"
check "Claude : session neuve (--session-id), pas de --max-turns" bash -c "grep 'phase=principale' '$T/work/home/.faux-appels' | tail -1 | grep -qE 'sid=[0-9a-f-]{36} resume= maxt= '"
check "rotation avancée (index 0 après 2 apps sur 2)" test "$(cat "$ST/rotation-securite")" = 0
check "journal, etat, rapport, email sans secret" aucun_secret "$R/journal.txt" "$R/etat.json" "$R/rapport-publie.md" "$(emails)" "$T/emails"/*.eml "$T/github/pulls.jsonl"
check "aucun jeton sur la ligne de commande du conteneur" bash -c "! grep -rqsF '$GHTOK' '$T/work/home/.faux-appels'"
check "rien ne reste (conteneurs, réseaux)" reste_rien
run lancer --date 2031-01-06 --tache securite; rc=$?
check "relancer un passage existant est refusé (code 1)" test $rc = 1

section "lancer — fichiers parasites ignorés"
jeton parasite; run lancer --date 2031-01-07 --tache securite
check "PR faites" test "$(etatv 2031-01-07-securite statut)" = fini
check "ni __pycache__, ni *.pyc, ni node_modules dans le commit" bash -c "test \"\$(GIT_CONFIG_GLOBAL=/dev/null git --git-dir='$T/remotes/essai/zzautoa.git' diff --name-only main auto/2031-01-07-securite)\" = backend/views.py"

section "lancer — chemin refusé, puis rattrapage qui reprend la session"
jeton interdit; P0="$(npulls)"
run lancer --date 2031-01-08 --tache securite; rc=$?
R="$RUNS/2031-01-08-securite"
check "code 1, statut refuse" bash -c "test $rc = 1 && test '$(etatv 2031-01-08-securite statut)' = refuse"
check "refus motivé (Dockerfile)" grep -q "backend/Dockerfile — \*\*/Dockerfile\*" "$R/tests/zzautoa/refus.txt"
check "aucune branche pour la cible refusée" bash -c "! GIT_CONFIG_GLOBAL=/dev/null git --git-dir='$T/remotes/essai/zzautoa.git' rev-parse -q --verify refs/heads/auto/2031-01-08-securite"
check "l'autre cible a sa PR" test "$(npulls)" = $((P0 + 1))
check ".git du clone de travail en lecture seule pour Claude" bash -c "! grep -q GIT-INSCRIPTIBLE '$R/sortie/rapport.md'"
SID="$(etatv 2031-01-08-securite session_id)"
AUTO_DATE=2031-01-08 run rattraper; rc=$?
check "rattraper → code 0, statut fini" bash -c "test $rc = 0 && test '$(etatv 2031-01-08-securite statut)' = fini"
check "rattraper a repris LA session (--resume $SID)" bash -c "grep -q 'phase=reprise sid=$SID resume=$SID' '$T/work/home/.faux-appels'"
check "mission de reprise : refus listés" grep -q "Correctifs rejetés par le moteur" "$R/entree/mission.md"
check "PR de la cible corrigée" test "$(npulls)" = $((P0 + 2))
check "rien ne reste" reste_rien

section "lancer — limite d'usage, puis rattrapage"
jeton limite; P0="$(npulls)"; echo 3 > "$ST/rotation-securite"
run lancer --date 2031-01-09 --tache securite; rc=$?
check "code 1, statut limite" bash -c "test $rc = 1 && test '$(etatv 2031-01-09-securite statut)' = limite"
check "rotation inchangée tant que les cibles ne sont pas relues" test "$(cat "$ST/rotation-securite")" = 3
check "aucune PR pendant la limite" test "$(npulls)" = "$P0"
check "pas d'email avant le rattrapage" bash -c "! grep -q 'Nuit du 2031-01-09' '$(emails)'"
SID="$(etatv 2031-01-09-securite session_id)"
AUTO_DATE=2031-01-09 run rattraper; rc=$?
check "rattraper → fini, 2 PR" bash -c "test $rc = 0 && test '$(etatv 2031-01-09-securite statut)' = fini && test $(npulls) = $((P0 + 2))"
check "reprise avec la même session" grep -q "phase=reprise sid=$SID resume=$SID" "$T/work/home/.faux-appels"
check "rotation avancée après la relecture (3 → 1)" test "$(cat "$ST/rotation-securite")" = 1
check "email envoyé après le rattrapage" grep -q 'Nuit du 2031-01-09' "$(emails)"
AUTO_DATE=2031-01-09 run rattraper; rc=$?
check "rattraper un passage fini : rien à faire (code 0)" bash -c "test $rc = 0 && grep -q 'déjà fini' '$OUT'"

section "lancer — délai dépassé (5 h 00)"
jeton delai; t0=$(date +%s)
AUTO_FIN_EPOCH=$(( $(date +%s) + 140 )) run lancer --date 2031-01-10 --tache securite; rc=$?
check "code 1, statut limite" bash -c "test $rc = 1 && test '$(etatv 2031-01-10-securite statut)' = limite"
check "arrêté au délai (< 260 s)" test $(( $(date +%s) - t0 )) -lt 260
check "conteneur de Claude supprimé" reste_rien

section "lancer — tests rouges, correction, puis vert"
jeton rouge; P0="$(npulls)"
run lancer --date 2031-01-13 --tache securite; rc=$?
R="$RUNS/2031-01-13-securite"
check "code 0, statut fini" bash -c "test $rc = 0 && test '$(etatv 2031-01-13-securite statut)' = fini"
check "phase correction jouée, tests.txt fourni" bash -c "grep -q 'phase=correction' '$T/work/home/.faux-appels' && grep -q MARQUEUR-ROUGE '$R/entree/tests.txt' && ! grep -q TESTS-TXT-ABSENT '$R/sortie/rapport.md'"
check "rapport : « ## Correction après tests » ajouté" grep -q "Correction après tests" "$R/rapport-publie.md"
check "2 PR (zzautoa corrigée)" test "$(npulls)" = $((P0 + 2))
jeton rouge2; P0="$(npulls)"
run lancer --date 2031-01-14 --tache securite; rc=$?
check "encore rouge après correction : rapport seul pour zzautoa" bash -c "grep -q '^zzautoa' '$RUNS/2031-01-14-securite/sans-pr' && test $(npulls) = $((P0 + 1))"
check "une seule correction" test "$(grep -c 'phase=correction.*scen=rouge2' "$T/work/home/.faux-appels")" = 1
check "rien ne reste" reste_rien

section "lancer — secret dans le rapport"
jeton fuite; run lancer --date 2031-01-15 --tache securite
R="$RUNS/2031-01-15-securite"
check "jeton retiré du rapport publié et des PR" aucun_secret "$R/rapport-publie.md" "$T/github/pulls.jsonl" "$(emails)" "$R/journal.txt"
check "adresse IP publique masquée, boucle locale gardée" bash -c "! grep -q 198.51.100.7 '$R/rapport-publie.md' && grep -q 127.0.0.1 '$R/rapport-publie.md'"

section "lancer — rapport.md en lien symbolique"
jeton lien; P0="$(npulls)"; run lancer --date 2031-01-16 --tache securite
check "lien non suivi : statut echec, aucune PR" bash -c "test '$(etatv 2031-01-16-securite statut)' = echec && test $(npulls) = $P0"

section "lancer — dépendances modifiées (image reconstruite), puis app .heavy-build"
jeton deps; P0="$(npulls)"; run lancer --date 2031-01-17 --tache securite
check "image <app>-backend:auto reconstruite puis tests verts" bash -c "grep -q 'reconstruction de zzautoa-backend:auto' '$RUNS/2031-01-17-securite/tests/zzautoa/tester.txt' && test $(npulls) = $((P0 + 2))"
check "image :auto supprimée après" bash -c "! docker image inspect zzautoa-backend:auto"
jeton lourd; P0="$(npulls)"; run lancer --date 2031-01-20 --tache securite
check ".heavy-build : dépendances non testées, pas de PR pour zzautoa" bash -c "grep -q 'dépendances non testées' '$RUNS/2031-01-20-securite/sans-pr' && test $(npulls) = $((P0 + 1))"

section "lancer — interface : charge faible ⇒ phase 2, frontend, dépôt racine"
jeton faible; P0="$(npulls)"; run lancer --date 2031-01-18 --tache interface; rc=$?
R="$RUNS/2031-01-18-interface"
check "code 0, 1 PR (zzautob) — jamais de PR sur le dépôt racine (I8)" bash -c "test $rc = 0 && test $(npulls) = $((P0 + 1)) && ! grep -q '/racine/pulls' '$T/github/pulls.jsonl'"
check "racine : aucune branche poussée" bash -c "! GIT_CONFIG_GLOBAL=/dev/null git --git-dir='$T/remotes/essai/racine.git' rev-parse -q --verify refs/heads/auto/2031-01-18-interface"
check "racine : issue ouverte (titre, étiquette, diff, mention hors de portée)" python3 -c "
import json;l=[json.loads(x) for x in open('$T/github/issues.jsonl')]
i=[x for x in l if x['action']=='creer' and x['title']=='Relecture planifiée 2031-01-18 — interface : constats sur le dépôt racine'][-1]
assert i['repo']=='essai/racine' and i['labels']==['relecture-planifiée'], i
assert '\`\`\`diff' in i['body'] and 'Hors de portée de l' in i['body'], i['body']"
check "racine : URL de l'issue dans etat.json « issues », « pr » sans racine" python3 -c "
import json;e=json.load(open('$R/etat.json'));assert len(e['issues'])==1 and 'racine/issues/' in e['issues'][0] and not any('racine' in u for u in e['pr']), e"
check "racine : rapport seul noté (sans-pr)" grep -q $'^_racine\trapport et issue seulement' "$R/sans-pr"
check "issue sans secret" aucun_secret "$T/github/issues.jsonl"
check "phase suite jouée, « Pour aller plus loin » ajouté" bash -c "grep -q 'phase=suite' '$T/work/home/.faux-appels' && grep -q 'Pour aller plus loin' '$R/rapport-publie.md'"
check "frontend construit (réseau lwtq)" grep -q "frontend=ok" "$R/tests/zzautob/resultat.txt"
check "racine : contrôles de syntaxe" grep -q "syntaxe des fichiers modifiés" "$R/tests/_racine/syntaxe.txt"
check "racine montée en /work/dev" grep -q "| _racine | /work/dev |" "$R/entree/mission.md"

section "lancer — services : contexte fourni par l'hôte"
jeton services; run lancer --date 2031-01-19 --tache services
R="$RUNS/2031-01-19-services"
check "contexte/lab-doctor.txt et conteneurs.txt fournis" bash -c "test -s '$R/entree/contexte/lab-doctor.txt' && test -s '$R/entree/contexte/conteneurs.txt'"
check "adresse IP masquée dans le contexte" bash -c "grep -q 'bilan factice' '$R/entree/contexte/lab-doctor.txt' && ! grep -q 203.0.113.9 '$R/entree/contexte/lab-doctor.txt'"

section "lancer --essai"
jeton essai; echo 1 > "$ST/rotation-securite"; P0="$(npulls)"; NE="$(ls "$T/emails" | wc -l)"
run lancer --date 2031-01-21 --tache securite --essai; rc=$?
check "code 0, statut fini" bash -c "test $rc = 0 && test '$(etatv 2031-01-21-securite-essai statut)' = fini"
check "--max-turns 6 transmis" grep -q "maxt=6 scen=essai" "$T/work/home/.faux-appels"
check "ni push, ni PR, ni email" bash -c "test $(npulls) = $P0 && ! GIT_CONFIG_GLOBAL=/dev/null git --git-dir='$T/remotes/essai/zzautoa.git' rev-parse -q --verify refs/heads/auto/2031-01-21-securite && test \$(ls '$T/emails' | wc -l) = $NE"
check "tests joués quand même" grep -q "OK" "$RUNS/2031-01-21-securite-essai/tests/zzautoa/backend.txt"
check "la rotation n'avance pas pour un essai" test "$(cat "$ST/rotation-securite")" = 1

section "rattraper — passage manquant"
jeton ok; P0="$(npulls)"
AUTO_DATE=2031-01-22 run rattraper; rc=$?
check "aucun passage à 0 h : la tâche de la nuit est lancée" bash -c "test $rc = 0 && test '$(etatv 2031-01-22-securite statut)' = fini && test $(npulls) = $((P0 + 2))"
check "rien ne reste" reste_rien

section "lancer — jeton révoqué : statut auth, alerte, rattrapage"
jeton revoque; P0="$(npulls)"; echo 3 > "$ST/rotation-securite"; rm -f "$T/github/issues.json" "$T/github/issues.jsonl"
NE="$(ls "$T/emails" | wc -l)"
run lancer --date 2031-01-23 --tache securite; rc=$?
R="$RUNS/2031-01-23-securite"
check "code 1, statut auth (pas « limite »)" bash -c "test $rc = 1 && test '$(etatv 2031-01-23-securite statut)' = auth"
check "détail : jeton refusé" bash -c "grep -q 'jeton Claude refusé' '$R/etat.json'"
check "rotation inchangée" test "$(cat "$ST/rotation-securite")" = 3
check "aucune PR" test "$(npulls)" = "$P0"
check "alerte tout de suite : issue créée sur le dépôt racine" python3 -c "
import json;l=[json.loads(x) for x in open('$T/github/issues.jsonl')]
assert l[-1]['action']=='creer' and l[-1]['repo']=='essai/racine' and l[-1]['title']=='Relectures de nuit : panne'
assert 'claude setup-token' in l[-1]['body'] and '2031-01-23-securite' in l[-1]['body']"
check "pas d'email à 0 h (le rattrapage s'en charge)" test "$(ls "$T/emails" | wc -l)" = "$NE"
NM="$(grep -c 'scen=revoque' "$T/work/home/.faux-appels")"
AUTO_DATE=2031-01-23 run rattraper; rc=$?
check "rattrapage, jeton toujours refusé : code 1, statut auth" bash -c "test $rc = 1 && test '$(etatv 2031-01-23-securite statut)' = auth"
check "aucune session de mission relancée avec un jeton refusé" test "$(grep -c 'scen=revoque' "$T/work/home/.faux-appels")" = "$NM"
check "alerte : commentaire sur la même issue" python3 -c "
import json;l=[json.loads(x) for x in open('$T/github/issues.jsonl')]
assert l[-1]['action']=='commenter' and l[-1]['number']==1 and sum(1 for x in l if x['action']=='creer')==1"
check "email de fin de nuit tenté (statut auth)" grep -q 'Nuit du 2031-01-23 — securite : auth' "$(emails)"
check "ni rapport ni témoin d'email pour un échec" test ! -e "$R/email-envoye"
jeton ok
AUTO_DATE=2031-01-23 run rattraper; rc=$?
check "jeton renouvelé : rattrapage fini, 2 PR" bash -c "test $rc = 0 && test '$(etatv 2031-01-23-securite statut)' = fini && test $(npulls) = $((P0 + 2))"
check "relecture repartie du début (session neuve, sans --resume)" bash -c "grep 'scen=ok' '$T/work/home/.faux-appels' | tail -1 | grep -qE 'phase=principale sid=[0-9a-f-]{36} resume= '"
check "rotation avancée après la relecture (3 → 1)" test "$(cat "$ST/rotation-securite")" = 1
check "issue d'alerte fermée avec un commentaire" python3 -c "
import json;l=[json.loads(x) for x in open('$T/github/issues.jsonl')]
assert [x['action'] for x in l[-2:]]==['commenter','modifier'] and l[-1]['state']=='closed'"
check "rapport envoyé par email après le rattrapage réussi" grep -q 'Nuit du 2031-01-23 — securite : fini' "$(emails)"
check "alerte et journal sans secret" aucun_secret "$T/github/issues.jsonl" "$R/journal.txt"
check "rien ne reste" reste_rien

section "lancer — cibles qui ont déjà une PR de nuit ouverte"
jeton ok; P0="$(npulls)"; echo 4 > "$ST/rotation-securite"
echo '{"essai/zzautoa": ["auto/2031-01-06-securite"]}' > "$T/github/ouvertes.json"
run lancer --date 2031-01-24 --tache securite; rc=$?
R="$RUNS/2031-01-24-securite"
check "code 0, statut fini" bash -c "test $rc = 0 && test '$(etatv 2031-01-24-securite statut)' = fini"
check "zzautoa sautée (PR ouverte), zzautob relue" bash -c "test \"\$(cut -f1 '$R/cibles')\" = zzautob && grep -q '^zzautoa' '$R/cibles-sautees'"
check "une seule PR" test "$(npulls)" = $((P0 + 1))
check "rotation passée au-delà des deux apps examinées (4 → 0)" test "$(cat "$ST/rotation-securite")" = 0
echo '{"essai/zzautoa": ["auto/x"], "essai/zzautob": ["auto/y", "fix/autre"]}' > "$T/github/ouvertes.json"
NM="$(wc -l < "$T/work/home/.faux-appels")"; P0="$(npulls)"; echo 5 > "$ST/rotation-securite"
run lancer --date 2031-01-27 --tache securite; rc=$?
check "toutes sautées : code 0, fini, « rien à relire »" bash -c "test $rc = 0 && test '$(etatv 2031-01-27-securite statut)' = fini && grep -q 'rien à relire' '$RUNS/2031-01-27-securite/etat.json'"
check "ni Claude ni PR" bash -c "test \$(wc -l < '$T/work/home/.faux-appels') = $NM && test $(npulls) = $P0"
check "rotation avancée quand même (5 → 1)" test "$(cat "$ST/rotation-securite")" = 1
echo '{"essai/zzautob": ["auto/z"]}' > "$T/github/ouvertes.json"; P0="$(npulls)"
run lancer --date 2031-01-25 --tache interface; rc=$?
check "cibles fixes : zzautob sautée, _racine relue (issue, pas de PR)" bash -c "test $rc = 0 && test \"\$(cut -f1 '$RUNS/2031-01-25-interface/cibles')\" = _racine && test $(npulls) = $P0 && python3 -c 'import json;assert json.load(open(\"$RUNS/2031-01-25-interface/etat.json\"))[\"issues\"]'"
echo '{' > "$T/github/ouvertes.json"; P0="$(npulls)"
run lancer --date 2031-01-28 --tache securite; rc=$?
check "liste des PR illisible : aucune cible sautée (2 PR)" bash -c "test $rc = 0 && test $(npulls) = $((P0 + 2)) && grep -q 'PR ouvertes illisibles' '$RUNS/2031-01-28-securite/journal.txt'"
rm -f "$T/github/ouvertes.json"
check "rien ne reste" reste_rien

section "automatisation-ui — exclusions, calendrier réglé, demande de lancement (I1–I3)"
jeton ok; P0="$(npulls)"; echo 0 > "$ST/rotation-securite"; printf 'zzautoa\n' > "$ST/exclus"; chmod 600 "$ST/exclus"
run lancer --date 2031-02-04 --tache securite; rc=$?
R="$RUNS/2031-02-04-securite"
check "app exclue sautée : seule zzautob relue, une PR" bash -c "test $rc = 0 && test \"\$(cut -f1 '$R/cibles')\" = zzautob && grep -qx \$'zzautoa\texclue' '$R/cibles-sautees' && test $(npulls) = $((P0 + 1))"
check "la position passe par-dessus l'app exclue (0 → 0 après 2 apps examinées)" test "$(cat "$ST/rotation-securite")" = 0
printf 'zzautoa\nzzautob\n' > "$ST/exclus"; NM="$(wc -l < "$T/work/home/.faux-appels")"; P0="$(npulls)"
run lancer --date 2031-02-05 --tache securite; rc=$?
check "toutes exclues : fini sans Claude, « rien à relire »" bash -c "test $rc = 0 && test '$(etatv 2031-02-05-securite statut)' = fini && grep -q 'exclues' '$RUNS/2031-02-05-securite/etat.json' && test \$(wc -l < '$T/work/home/.faux-appels') = $NM && test $(npulls) = $P0"
P0="$(npulls)"; run lancer --date 2031-02-06 --tache interface; rc=$?
check "liste fixe non filtrée par les exclusions (zzautob relue)" bash -c "test $rc = 0 && cut -f1 '$RUNS/2031-02-06-interface/cibles' | grep -qx zzautob"
rm -f "$ST/exclus"
# Calendrier réglé depuis lab-admin (sans AUTO_CALENDRIER explicite) : c'est lui que lancer suit.
printf '1 services zzautob\n2 services zzautob\n3 services zzautob\n4 services zzautob\n5 services zzautob\n6 services zzautob\n7 services zzautob\n' > "$ST/calendrier.conf"
P0="$(npulls)"; env -u AUTO_CALENDRIER "${AUTO_SH[@]}" lancer --date 2031-02-07 > "$OUT" 2>&1; rc=$?
check "calendrier réglé : lancer sans --tache joue sa tâche (services sur zzautob)" bash -c "test $rc = 0 && test '$(etatv 2031-02-07-services statut)' = fini && test \"\$(cut -f1 '$RUNS/2031-02-07-services/cibles')\" = zzautob"
rm -f "$ST/calendrier.conf"
# I7 : surcharge d'un prompt (texte effectif) et marqueurs substitués dans le prompt envoyé.
mkdir -p "$ST/prompts"; printf 'SURCHARGE tache={{tache}} date={{date}} cibles={{cibles}} fin={{fin}} reste={{inconnu}}\n' > "$ST/prompts/securite.md"
printf 'COMMUN {{tache}}\n' > "$ST/prompts/_commun.md"
echo 0 > "$ST/rotation-securite"
AUTO_PROMPTS_SURCHARGES="$ST/prompts" run lancer --date 2031-02-10 --tache securite; rc=$?
check "surcharge utilisée, marqueurs substitués (tache, date, cibles, fin)" bash -c "test $rc = 0 && grep -qx 'COMMUN securite' '$T/work/home/.prompt-principale' && grep -qE '^SURCHARGE tache=securite date=2031-02-10 cibles=zzautoa, zzautob fin=[0-9]{2}:[0-9]{2} reste=\{\{inconnu\}\}\$' '$T/work/home/.prompt-principale'"
run lancer --date 2031-02-11 --tache securite
check "AUTO_DIR_PROMPTS explicite (essais) : surcharges ignorées" bash -c "grep -q 'prompt factice : securite' '$T/work/home/.prompt-principale' && ! grep -q SURCHARGE '$T/work/home/.prompt-principale'"
rm -rf "$ST/prompts"
# I8 : issue refusée par GitHub ⇒ noté, passage fini quand même ; essai ⇒ ni issue ni PR.
touch "$T/github/issues-refus"
run lancer --date 2031-02-12 --tache interface; rc=$?
check "issue du dépôt racine refusée : passage fini, noté dans le détail" bash -c "test $rc = 0 && test '$(etatv 2031-02-12-interface statut)' = fini && grep -q 'issue du dépôt racine non ouverte' '$RUNS/2031-02-12-interface/etat.json'"
rm -f "$T/github/issues-refus"; NI="$(wc -l < "$T/github/issues.jsonl")"; P0="$(npulls)"
run lancer --date 2031-02-13 --tache interface --essai
check "essai : ni issue ni PR pour le dépôt racine" bash -c "test \$(wc -l < '$T/github/issues.jsonl') = $NI && test $(npulls) = $P0"
# Demande « lancer » déposée comme le ferait le moteur, traitée comme par l'unité systemd.
P0="$(npulls)"; D="$(date +%F)"; rm -rf "$RUNS/$D-securite"; echo 0 > "$ST/rotation-securite"
printf '{"id":"%s","type":"lancer","tache":"securite","by":"sacha","at":"%s"}' "$(python3 -c 'import uuid;print(uuid.uuid4().hex)')" "$(date -Iseconds)" > "$ST/demande.json"
chmod 600 "$ST/demande.json"
env -u AUTO_FIN_EPOCH "${AUTO_SH[@]}" demande > "$OUT" 2>&1; rc=$?
check "demande lancer : passage du jour fini, 2 PR, résultat code 0" bash -c "test $rc = 0 && test '$(etatv "$D-securite" statut)' = fini && test $(npulls) = $((P0 + 2)) && python3 -c 'import json;d=json.load(open(\"$ST/demande-resultat.json\"));assert d[\"code\"]==0 and d[\"type\"]==\"lancer\" and d[\"sortie\"]'"
check "demande lancer : fin bornée à AUTO_DUREE_MANUELLE (≈ 300 min), pas 5 h demain" bash -c "grep -q \"fin à \$(date -d '+300 min' '+%F %H')\" '$RUNS/$D-securite/journal.txt' || grep -q \"fin à \$(date -d '+299 min' '+%F %H')\" '$RUNS/$D-securite/journal.txt'"
check "résultat de la demande et journal sans secret" aucun_secret "$ST/demande-resultat.json" "$RUNS/$D-securite/journal.txt"
rm -rf "$RUNS/$D-securite"
check "rien ne reste" reste_rien

section "alerte — email en échec, puis rétabli ; droit « Issues » absent"
jeton ok; rm -f "$T/github/issues.json" "$T/github/issues.jsonl"
AUTO_EMAIL_DIR= run lancer --date 2031-01-29 --tache securite; rc=$?
check "passage fini malgré le SMTP en panne" bash -c "test $rc = 0 && test '$(etatv 2031-01-29-securite statut)' = fini && grep -q 'email non envoyé' '$RUNS/2031-01-29-securite/journal.txt'"
check "alerte : issue ouverte (rapport non parti)" python3 -c "
import json;l=[json.loads(x) for x in open('$T/github/issues.jsonl')]
assert l[-1]['action']=='creer' and 'email' in l[-1]['body']"
run lancer --date 2031-01-30 --tache securite; rc=$?
check "passage suivant fini, email parti : issue fermée" python3 -c "
import json;l=[json.loads(x) for x in open('$T/github/issues.jsonl')]
assert l[-1]['action']=='modifier' and l[-1]['state']=='closed'"
touch "$T/github/issues-refus"; jeton revoque
run lancer --date 2031-02-03 --tache securite; rc=$?
check "alerte refusée par GitHub : noté au journal, statut auth gardé" bash -c "test $rc = 1 && test '$(etatv 2031-02-03-securite statut)' = auth && grep -q 'alerte (ouvrir) non publiée' '$RUNS/2031-02-03-securite/journal.txt'"
rm -f "$T/github/issues-refus"; jeton ok
check "rien ne reste" reste_rien

echo
echo "Résultat : $PASS ✔, $FAIL ✘"
(( FAIL == 0 )) || printf '  ✘ %s\n' "${FAILS[@]}"
(( FAIL == 0 ))
