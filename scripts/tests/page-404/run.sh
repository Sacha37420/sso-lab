#!/usr/bin/env bash
# scripts/tests/page-404/run.sh — scripts/complete_404.sh sur une racine jetable. Ni Docker, ni
# réseau, ni lab en service. Quelques secondes. Code : 0 = tout passe.
set -uo pipefail
REAL="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
R="$T/lab"; S="$R/.lab-state"; P="$R/sso-lab/fallback/html/404.html"
unset LAB_STATE_DIR LAB_ROOT
mkdir -p "$R"/{scripts/lib,modules,deploiement,sso-lab/fallback/html} "$S/deployed"
cp "$REAL/scripts/complete_404.sh" "$R/scripts/"; cp "$REAL"/scripts/lib/{registry.sh,vitrine.py} "$R/scripts/lib/"
cp "$REAL/sso-lab/fallback/404.template.html" "$R/sso-lab/fallback/"
app() { local d="$R/${3:-deploiement}/$1"; mkdir -p "$d"
  printf 'services:\n  b:\n    labels:\n      caddy_1.handle_path: "/%s-api/*"\n  f:\n    labels:\n      caddy.handle_path: "/%s/*"\n' "$2" "$2" > "$d/docker-compose.yml"; }
deployee() { echo '{}' > "$S/deployed/$1.json"; }
run() { bash "$R/scripts/complete_404.sh" "$@" > "$T/out" 2>&1; rc=$?; }
PASS=0; FAIL=0
check() { if eval "$2"; then PASS=$((PASS + 1)); echo "  ok   $1"; else FAIL=$((FAIL + 1)); echo "  ÉCHEC $1"; fi; }
lien() { grep -q "href=\"/$1/\"" "$P"; }

: > "$R/.app-descriptions"
run; check "lab vide : page écrite, aucune app" '[[ $rc == 0 && -s "$P" ]] && ! grep -q "class=\"app\"" "$P" && ! grep -q "<!-- APPS -->" "$P"'

app lora-x lora; app neuve neuve; app jamais jamais; app privee privee; app cachee cachee; app cadre cadre .
for a in lora-x neuve privee cachee cadre; do deployee "$a"; done
echo '{"label":"Élan <b>","description":"Dit \"oui\" & <script>alert(1)</script>"}' > "$R/deploiement/neuve/lab-module.json"
echo '{"label":"Cadre","description":"Du catalogue"}' > "$R/modules/cadre.json"
printf '[submodule "deploiement/privee"]\n\tpath = deploiement/privee\n\tupdate = none\n[submodule "deploiement/neuve"]\n\tpath = deploiement/neuve\n' > "$R/.gitmodules"
printf '# note\nlora-x|Zeta|Capteurs\nabsente|Absente|Sans dossier\n!cachee\n' > "$R/.app-descriptions"
run --check; check "--check : périmée, code 1, rien écrit" '[[ $rc == 1 ]] && ! lien neuve'
run
check "app déployée : entre d'elle-même" '[[ $rc == 0 ]] && lien neuve'
check "chemin lu dans le label Caddy, jamais l'API" 'lien lora && ! grep -q -- "-api/" "$P"'
check "service du cadriciel : texte du catalogue central" 'lien cadre && grep -q "Du catalogue" "$P"'
check "jamais déployée : absente" '! lien jamais'
check "projet privé : absent" '! lien privee'
check "ligne « ! » : absente" '! lien cachee'
check "ligne sans app : signalée, absente" 'grep -q "⚠ absente" "$T/out" && ! lien absente'
check "texte d'une app échappé" '! grep -q "<script>alert" "$P" && grep -q "&lt;script&gt;alert(1)" "$P" && grep -q "Élan &lt;b&gt;" "$P"'
check "ordre alphabétique, accents ignorés" '[[ "$(grep -o "<strong>[^<&]*" "$P" | sed "s/<strong>//;s/ *$//" | tr "\n" " ")" == "Cadre Élan Zeta " ]]'
run --check; check "--check après écriture : code 0" '[[ $rc == 0 ]]'
i="$(stat -c %i "$P")"; run; check "rejouée : fichier non réécrit" '[[ $rc == 0 && "$(stat -c %i "$P")" == "$i" ]] && grep -q inchangée "$T/out"'
check "lisible par nginx, aucun reste" '[[ "$(stat -c %a "$P")" == 644 && "$(ls -A "$(dirname "$P")")" == 404.html ]]'
echo 'privee|Privée|Publiée exprès' >> "$R/.app-descriptions"; run; check "projet privé publié par une ligne" 'lien privee'
rm -rf "$R/deploiement/neuve" "$S/deployed/neuve.json"; run; check "app retirée : disparaît" '[[ $rc == 0 ]] && ! lien neuve'
printf 'labels:\n  caddy.handle_path: "/x\\"onclick=/*"\n' > "$R/deploiement/jamais/docker-compose.yml"; deployee jamais; run; check "chemin anormal : app écartée" '! grep -q onclick "$P"'
cp "$P" "$T/avant"; echo cassé > "$R/sso-lab/fallback/404.template.html"; run; check "gabarit cassé : refus, page en service intacte" '[[ $rc == 2 ]] && cmp -s "$P" "$T/avant"'
echo; echo "$PASS réussis, $FAIL en échec"; [[ $FAIL == 0 ]]
