#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# automatisation/tests/relais/run.sh — essais du chef d'orchestre du relais (contrat relais v1).
#
#   bash automatisation/tests/relais/run.sh        (≈ 1 min, sans Docker, sans réseau)
#   RELAIS_ESSAIS_GARDER=1 …                       garde le dossier d'essai
#
# Tout est faux : Keycloak, oauth-hub, moteur et GitHub (faux-services.py sur 127.0.0.1), `docker`
# (faux-docker en tête du PATH : session de l'agent simulée, push, extraction hors conteneur),
# validate-app.sh et tester.sh (RELAIS_CMD_VALIDER / RELAIS_CMD_TESTER), les dépôts (dépôts nus
# locaux), le lab (faux lab dont scripts/ est un lien vers le vrai). Rien n'appelle Claude,
# GitHub, Keycloak ni le moteur réels ; rien n'est poussé ailleurs que dans le dossier d'essai.
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail
export PYTHONDONTWRITEBYTECODE=1   # aucun __pycache__ laissé dans le dépôt
TESTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AUTO="$(cd "$TESTS/../.." && pwd)"
REAL="$(cd "$AUTO/.." && pwd)"
RELAIS="$AUTO/relais"

T="$(mktemp -d "${TMPDIR:-/tmp}/relais-essais.XXXXXX")"
PASS=0; FAIL=0; FAILS=()
ok() { PASS=$((PASS + 1)); echo "  ✔ $*"; }
ko() { FAIL=$((FAIL + 1)); FAILS+=("$*"); echo "  ✘ $*"; }
check() { local m="$1"; shift; if "$@" > /dev/null 2>&1; then ok "$m"; else ko "$m"; fi; }
section() { echo; echo "── $* ──"; }
SVCPID=""; DPID=""
nettoyer() {
  [[ -n "$DPID" ]] && kill "$DPID" 2>/dev/null
  [[ -n "$SVCPID" ]] && kill "$SVCPID" 2>/dev/null
  [[ -f "$T/svc/claude-pid" ]] && kill "$(cut -d' ' -f1 "$T/svc/claude-pid")" 2>/dev/null
  if [[ "${RELAIS_ESSAIS_GARDER:-0}" == 1 ]]; then echo "dossier gardé : $T"; else chmod -R u+rwX "$T" 2>/dev/null; rm -rf -- "$T"; fi
}
trap nettoyer EXIT
G() { GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 git -c user.name=essai -c user.email=essai@example.org -c init.defaultBranch=main "$@"; }
J() { python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2], {'d': d}))" "$@"; }
lignes() { [[ -f "$1" ]] && wc -l < "$1" || echo 0; }

# ── Faux lab, faux dépôts, faux services ──────────────────────────────────────
L="$T/lab"; SVC="$T/svc"; WORK="$T/work"; ST="$T/state"
mkdir -p "$L/deploiement/zzrelaisa" "$L/deploiement/zzrelaisb" "$L/deploiement/zzautre" "$SVC/remotes/Sacha37420" "$WORK" "$ST/relais" "$T/bin" "$T/claude-sacha"
ln -s "$REAL/scripts" "$L/scripts"
cat > "$L/.env" <<EOF
DOMAIN=lab.example
LAB_SUPERUSER=sacha
LAB_STATE_DIR=$ST
LAB_WORK_DIR=$WORK
EOF
printf 'zzrelaisa:sacha\nzzrelaisb:hassan\nzzautre:sacha\n' > "$L/.owners"
mkdir -p "$L/sso-lab"; echo "KEYCLOAK_ADMIN_PASSWORD=motdepasse-admin-essai" > "$L/sso-lab/.env"
echo "SECRET_KEY=valeur-secrete-de-l-app-zz" > "$L/deploiement/zzrelaisa/.env"

for app in zzrelaisa zzrelaisb; do
  src="$T/src-$app"; mkdir -p "$src/backend"
  cat > "$src/FEUILLE_DE_ROUTE.md" <<'EOF'
# Feuille de route

## Commande de test

`python manage.py test --essai-relais`

## Lot 1 — socle   ·   statut : livré
EOF
  echo "print('vue')" > "$src/backend/views.py"
  G -C "$src" init -q && G -C "$src" add -A && G -C "$src" commit -qm "initial"
  G clone -q --bare "$src" "$SVC/remotes/Sacha37420/$app.git"
done
# Branche de nuit sur zzrelaisa (PR #7)
G -C "$T/src-zzrelaisa" switch -qc auto/2026-12-04-securite
echo "# corrigé par la nuit" >> "$T/src-zzrelaisa/backend/views.py"
G -C "$T/src-zzrelaisa" commit -qam "nuit"; NUIT_SHA="$(G -C "$T/src-zzrelaisa" rev-parse HEAD)"
G -C "$T/src-zzrelaisa" push -q "$SVC/remotes/Sacha37420/zzrelaisa.git" auto/2026-12-04-securite
MAIN_A="$(G --git-dir="$SVC/remotes/Sacha37420/zzrelaisa.git" rev-parse main)"

cp "$TESTS/faux-docker" "$T/bin/docker"; chmod +x "$T/bin/docker"
cat > "$T/bin/faux-tester" <<'EOF'
#!/usr/bin/env bash
# faux tester.sh : <app> <arbre> <dossier tests> <req> <front> — rouge si backend/relais.txt dit ROUGE
app="$1"; arbre="$2"; td="$3"
echo "$app $(cat "$td/commande.txt")" >> "$FAUX_DIR/tests.log"
if grep -q ROUGE "$arbre/backend/relais.txt" 2>/dev/null; then
  echo "MARQUEUR-ROUGE : test_relais échoue" > "$td/backend.txt"; echo "backend=ko frontend=absent" > "$td/resultat.txt"; exit 1
fi
echo "backend=ok frontend=absent" > "$td/resultat.txt"; exit 0
EOF
printf '#!/usr/bin/env bash\necho "$1" >> "$FAUX_DIR/valider.log"; test -f "$2/FEUILLE_DE_ROUTE.md"\n' > "$T/bin/faux-valider"
chmod +x "$T/bin/faux-tester" "$T/bin/faux-valider"

export FAUX_DIR="$SVC" FAUX_WORK="$WORK"
python3 "$TESTS/faux-services.py" "$SVC" & SVCPID=$!
for _ in $(seq 1 50); do [[ -s "$SVC/port" ]] && break; sleep 0.1; done
P="$(cat "$SVC/port")"; B="http://127.0.0.1:$P"

export RELAIS_LAB_ROOT="$L" PATH="$T/bin:$PATH" \
  RELAIS_MOTEUR_URL="$B/moteur" RELAIS_HUB_URL="$B/hub" RELAIS_KC_URL="$B/kc" RELAIS_GITHUB_API="$B/gh" \
  RELAIS_CONNECT_LOCAL=0 RELAIS_TRAVAIL="$T/travail" RELAIS_CMD_TESTER="$T/bin/faux-tester" RELAIS_CMD_VALIDER="$T/bin/faux-valider" \
  RELAIS_PLAGE=00:00-24:00 RELAIS_PAUSE_DIRS="$T/claude-sacha" RELAIS_TICK_S=1 RELAIS_SUIVI_DELAI_MIN=60 RELAIS_LIMITE_JOUR=50
unset LAB_STATE_DIR LAB_WORK_DIR DOMAIN

CLAUDE_TOK="faux-claude-token-0123456789abcdef"
( umask 077; echo "$CLAUDE_TOK" > "$ST/relais/claude-token"; echo "rt-initial-0123456789" > "$ST/relais/refresh-token" )
echo "rt-initial-0123456789" > "$SVC/kc-refresh"

projets() {  # projets <json des apps déléguées>
  printf '%s' "$1" > "$SVC/projets.json"
}
PA='{"name":"zzrelaisa","owner":"sacha","kind":"application","access":"delegate","repo_url":"https://github.com/Sacha37420/zzrelaisa.git","auto_deploy":{"enabled":true},"deployed":{"sha":"'"$MAIN_A"'","tests":{"backend":"ok"}},"tests":{"cloisonnement":{"verdict":"ok"}}}'
PB='{"name":"zzrelaisb","owner":"hassan","kind":"application","access":"delegate","repo_url":"https://github.com/Sacha37420/zzrelaisb.git","auto_deploy":{"enabled":true},"deployed":null}'
projets "[$PA,$PB]"

rapport() {  # rapport <passage> <cibles> <puces…>
  local d="$ST/auto/runs/$1"; mkdir -p "$d"
  { echo "# Sécurité — ${1:0:10} — $2"; echo; echo "## En bref"; echo "x"; echo; echo "## Non corrigé — proposé"
    shift 2; for p in "$@"; do echo "$p"; done; echo; echo "## Comment vérifier"; echo "- rien"; } > "$d/rapport-publie.md"
}
reinit() {  # état de l'orchestrateur et traces remis à zéro (dépôts gardés)
  rm -rf "$ST/relais/orchestre" "$ST/relais/etat.json" "$ST/auto" "$T/travail" "$WORK/relais"
  rm -f "$SVC"/{appels,claude-appels,pushes,activite,runs,commentaires,inconnus}.jsonl "$SVC"/{pr-crees,pr-etat,gh-pulls,gh-issues,compare}.json \
        "$SVC"/{kc-refus,moteur-refus,claude-pid,tests.log,valider.log} "$ST/relais/suspendu" "$T/claude-sacha"/*.jsonl
  echo ok > "$SVC/scenario"; projets "[$PA,$PB]"
}
une_fois() { bash "$RELAIS/relais.sh" une-fois > "$T/sortie.txt" 2>&1; }
etat() { J "$ST/relais/etat.json" "$1"; }
appels() { grep -c "$1" "$SVC/appels.jsonl" 2>/dev/null || echo 0; }

section "syntaxe"
check "relais.py compile" python3 -c "import sys; [compile(open(f).read(), f, \"exec\") for f in sys.argv[1:]]" "$RELAIS/relais.py"
check "faux-services.py et faux-docker compilent" python3 -c "import sys; [compile(open(f).read(), f, \"exec\") for f in sys.argv[1:]]" "$TESTS/faux-services.py" "$TESTS/faux-docker"
check "bash -n des scripts" bash -n "$RELAIS/relais.sh" "$RELAIS/connexion.sh" "$RELAIS/keycloak-client.sh" "$TESTS/run.sh"
check "unité systemd : ExecStart relais.sh tourner, pas installée par l'essai" grep -q 'relais.sh tourner' "$RELAIS/lab-relais.service"

# ─────────────────────────────────────────────────────────────────────────────
section "chemin heureux (constat proposé → PR)"
reinit
rapport 2026-12-04-securite zzrelaisa "- **Filtre** (\`views.py\`) : retourner 400. Coût S." "- **Gros chantier** : tout refaire. Coût L." "- **Décision** Ⓟ : à trancher. Coût S."
une_fois; rc=$?
check "une-fois rend 0" test "$rc" = 0
NPR="$(J "$SVC/pr-crees.json" "len(d['Sacha37420/zzrelaisa'])" 2>/dev/null)"
check "une PR ouverte (et une seule : Coût L et Ⓟ écartés)" test "${NPR:-0}" = 1
ID="$(J "$SVC/pr-crees.json" "d['Sacha37420/zzrelaisa'][0]['head']['ref']")"; ID="${ID#relais/}"
check "identifiant propose-zzrelaisa-<hash>" grep -qE '^propose-zzrelaisa-[0-9a-f]{10}$' <<< "$ID"
BODY="$(J "$SVC/pr-crees.json" "d['Sacha37420/zzrelaisa'][0]['body']")"
check "corps de PR : marqueur <!-- relais:<id> -->" grep -qF "<!-- relais:$ID -->" <<< "$BODY"
check "corps de PR : résumé de l'agent et contrôles" bash -c 'grep -q "Résumé\|Fait (vert)" <<< "$1" && grep -q "validate-app.sh" <<< "$1"' _ "$BODY"
check "corps de PR : adresse d'essai" grep -q "dev-relais" <<< "$BODY"
check "PR vers main, depuis relais/<id>" test "$(J "$SVC/pr-crees.json" "d['Sacha37420/zzrelaisa'][0]['base']")" = main
TIP="$(G -C "$WORK/relais/zzrelaisa" rev-parse "relais/$ID")"
check "push dans le conteneur, du commit testé, vers relais/<id>" grep -qF "\"$TIP:refs/heads/relais/$ID\"" "$SVC/pushes.jsonl"
check "push en coder, dans /work/zzrelaisa, hooks neutralisés" bash -c 'grep -q "\"u\": \"coder\"" "$1" && grep -q "/work/zzrelaisa" "$1" && grep -q "core.hooksPath=/dev/null" "$1"' _ "$SVC/pushes.jsonl"
check "la branche est sur le dépôt distant" G --git-dir="$SVC/remotes/Sacha37420/zzrelaisa.git" rev-parse --verify -q "relais/$ID"
check "extraction : conteneur sans réseau, clone en lecture seule" test "$(lignes "$SVC/runs.jsonl")" -ge 1
check "tests lancés avec la commande de la feuille de route du commit de base" grep -q "zzrelaisa python manage.py test --essai-relais" "$SVC/tests.log"
check "validate-app (faux) joué" grep -q zzrelaisa "$SVC/valider.log"
check "espace ouvert puis fermé par le moteur" bash -c '[[ $(grep -c "\"m\": \"POST\", \"p\": \"/moteur/projects/zzrelaisa/workspace\"" "$1") == 1 && $(grep -c "\"m\": \"DELETE\", \"p\": \"/moteur/projects/zzrelaisa/workspace\"" "$1") == 1 ]]' _ "$SVC/appels.jsonl"
check "signe d'activité touché (I4bis)" test -f "$WORK/relais/.home/.lab/agent-activity"
check "jamais deploy/env/sql au moteur" bash -c '! grep -qE "/(deploy|env|sql)\"" "$1"' _ "$SVC/appels.jsonl"
check "aucune commande docker imprévue" test ! -s "$SVC/inconnus.jsonl"

# Listes d'outils EXACTES (I9)
python3 - "$SVC/claude-appels.jsonl" "$RELAIS/relais.py" "$CLAUDE_TOK" > "$T/outils.txt" 2>&1 <<'EOF'
import json, sys, importlib.util
spec = importlib.util.spec_from_file_location("r", sys.argv[2])
attendu_a = ['Read', 'Edit', 'Write', 'Glob', 'Grep', 'TodoWrite', 'Bash(git status:*)', 'Bash(git diff:*)', 'Bash(git log:*)', 'Bash(git show:*)', 'Bash(git add:*)', 'Bash(git commit:*)', 'Bash(git switch:*)', 'Bash(git checkout:*)', 'Bash(git fetch:*)', 'Bash(git restore:*)', 'Bash(git stash:*)', 'Bash(ls:*)', 'Bash(cat:*)', 'Bash(head:*)', 'Bash(tail:*)', 'Bash(wc:*)', 'Bash(find:*)', 'Bash(grep:*)', 'Bash(rg:*)', 'Bash(mkdir:*)', 'Bash(python3:*)', 'Bash(python:*)', 'Bash(node:*)', 'Bash(npm ci:*)', 'Bash(npm run:*)', 'Bash(npx ng:*)', 'Bash(lab-essai:*)', 'mcp__lab__*']
attendu_d = ['Bash(git push:*)', 'Bash(git remote:*)', 'Bash(git config:*)', 'Bash(gh:*)', 'Bash(curl:*)', 'Bash(wget:*)', 'Bash(ssh:*)', 'Bash(sudo:*)', 'WebFetch', 'WebSearch', 'mcp__lab__deploy', 'mcp__lab__env_set', 'mcp__lab__env_unset', 'mcp__lab__sql']
ok = True
for l in open(sys.argv[1]):
    a = json.loads(l)
    c, d = a["claude"], a["argv_docker"]
    i, j = c.index("--allowedTools"), c.index("--disallowedTools")
    if c[i + 1:j] != attendu_a: print("allowedTools différents", c[i + 1:j]); ok = False
    if c[j + 1:] != attendu_d: print("disallowedTools différents", c[j + 1:]); ok = False
    if c[:3] != ["claude", "-p", "<prompt>"] or c[3:5] != ["--output-format", "json"] or "--max-turns" not in c: print("forme", c[:8]); ok = False
    if any("dangerously" in x for x in c + d): print("dangerously"); ok = False
    if d != ["exec", "-u", "coder", "-w", "/work/zzrelaisa", "-e", "CLAUDE_CODE_OAUTH_TOKEN", "ws-relais"]: print("docker", d); ok = False
    if a["jeton"] != sys.argv[3]: print("jeton absent de l'environnement"); ok = False
    if any(sys.argv[3] in x for x in c + d): print("jeton en argument"); ok = False
print("OK" if ok else "KO")
EOF
check "listes --allowedTools / --disallowedTools EXACTES, forme I9, jeton par l'environnement seulement" grep -qx OK "$T/outils.txt"
[[ "$(tail -1 "$T/outils.txt")" == OK ]] || sed 's/^/      /' "$T/outils.txt"
check "etat.json : 0644, version 1, mode actif, 1 session aujourd'hui" bash -c '[[ $(stat -c %a "$1") == 644 ]] && python3 -c "import json,sys; d=json.load(open(sys.argv[1])); assert d[\"version\"]==1 and d[\"mode\"]==\"actif\" and d[\"faits_aujourdhui\"]==1 and d[\"limite_jour\"]==50 and d[\"updated_at\"].endswith(\"Z\")" "$1"' _ "$ST/relais/etat.json"
check "etat.json : en_cours = la PR en attente de fusion" test "$(etat "d['en_cours']['etape']")" = attente_fusion
check "journal sans jeton Claude ni jeton GitHub ni secret d'app" bash -c '! grep -qE "$1|ghtok-relais|valeur-secrete-de-l-app" "$2"' _ "$CLAUDE_TOK" "$ST/relais/orchestre/journal.txt"
check "aucun secret dans le corps de la PR" bash -c '! grep -qE "ghtok|valeur-secrete" <<< "$1"' _ "$BODY"
check "dossier interne 0700, jeton lab-relais toujours 0600" bash -c '[[ $(stat -c %a "$1") == 700 && $(stat -c %a "$2") == 600 ]]' _ "$ST/relais/orchestre" "$ST/relais/refresh-token"

# ─────────────────────────────────────────────────────────────────────────────
section "deux éléments sur la même app : sérialisés, puis suivi du déploiement"
reinit
rapport 2026-12-04-securite zzrelaisa "- **Filtre A** : 400. Coût S." "- **Filtre B** : 400 aussi. Coût S."
une_fois
check "premier élément : une PR" test "$(J "$SVC/pr-crees.json" "len(d['Sacha37420/zzrelaisa'])")" = 1
N1="$(lignes "$SVC/claude-appels.jsonl")"
une_fois
check "second élément NON lancé tant que la PR attend sa fusion" test "$(lignes "$SVC/claude-appels.jsonl")" = "$N1"
check "il reste dans la file (etat.json)" test "$(etat "len(d['file'])")" = 1
PRN="$(J "$SVC/pr-crees.json" "d['Sacha37420/zzrelaisa'][0]['number']")"
python3 - "$SVC" "$PRN" "$MAIN_A" <<'EOF'
import json, sys
d, n, sha = sys.argv[1:]
e = json.load(open(f"{d}/pr-etat.json")); e[f"Sacha37420/zzrelaisa#{n}"] = {"state": "closed", "merged": True, "merge_commit_sha": sha, "merged_at": "2026-12-05T10:00:00Z"}
json.dump(e, open(f"{d}/pr-etat.json", "w"))
EOF
une_fois
check "fusion + version en service = fusion : commentaire « Déployée »" grep -q "Déployée par le moteur" "$SVC/commentaires.jsonl"
check "puis le second élément est traité : seconde PR" test "$(J "$SVC/pr-crees.json" "len(d['Sacha37420/zzrelaisa'])")" = 2
check "jamais deux sessions en même temps (une session par une-fois)" test "$(lignes "$SVC/claude-appels.jsonl")" = $((N1 + 1))

section "suivi : fusionnée mais pas en service ⇒ commentaire + ticket, rien redéployé"
PRN2="$(J "$SVC/pr-crees.json" "d['Sacha37420/zzrelaisa'][1]['number']")"
python3 - "$SVC" "$PRN2" <<'EOF'
import json, sys
d, n = sys.argv[1:]
e = json.load(open(f"{d}/pr-etat.json")); e[f"Sacha37420/zzrelaisa#{n}"] = {"state": "closed", "merged": True, "merge_commit_sha": "e" * 40, "merged_at": "2026-12-05T10:00:00Z"}
json.dump(e, open(f"{d}/pr-etat.json", "w"))
EOF
RELAIS_SUIVI_DELAI_MIN=0 une_fois
check "ticket ouvert par le moteur (open_ticket)" grep -q '"p": "/moteur/projects/zzrelaisa/tickets"' "$SVC/appels.jsonl"
check "commentaire d'échec sur la PR" grep -q "Rien n'a été redéployé" "$SVC/commentaires.jsonl"
check "aucun deploy demandé" bash -c '! grep -q "/deploy" "$1"' _ "$SVC/appels.jsonl"
check "dernier_echec à l'étape suivi" test "$(etat "d['dernier_echec']['etape']")" = suivi

# ─────────────────────────────────────────────────────────────────────────────
section "test rouge puis correction"
reinit; echo rouge > "$SVC/scenario"
rapport 2026-12-04-securite zzrelaisb "- **Filtre** : 400. Coût S."
une_fois
check "deux sessions : principale puis correction (--resume, même session)" python3 -c '
import json,sys; l=[json.loads(x) for x in open(sys.argv[1])]
assert len(l)==2 and not l[0]["reprise"] and l[1]["reprise"]
s=l[0]["claude"][l[0]["claude"].index("--session-id")+1]; assert l[1]["claude"][l[1]["claude"].index("--resume")+1]==s
assert l[1]["prompt_tests"] and not l[0]["prompt_tests"]' "$SVC/claude-appels.jsonl"
check "la sortie des tests rouges est donnée à la correction" bash -c 'grep -q MARQUEUR-ROUGE "$1"/*/prompt-correction.txt && ! grep -q MARQUEUR-ROUGE "$1"/*/prompt-principale.txt' _ "$T/travail"
check "PR ouverte après correction, le dit" bash -c 'python3 -c "import json,sys; d=json.load(open(sys.argv[1])); b=d[\"Sacha37420/zzrelaisb\"][0][\"body\"]; assert \"après une correction\" in b" "$1"' _ "$SVC/pr-crees.json"

section "test rouge deux fois : pas de PR"
reinit; echo rouge2 > "$SVC/scenario"
rapport 2026-12-04-securite zzrelaisb "- **Filtre** : 400. Coût S."
une_fois
check "deux sessions, pas trois" test "$(lignes "$SVC/claude-appels.jsonl")" = 2
check "aucune PR, aucun push" bash -c '[[ ! -f "$1" && ! -f "$2" ]]' _ "$SVC/pr-crees.json" "$SVC/pushes.jsonl"
check "dernier_echec : encore rouge après la correction" grep -q "encore rouge" <<< "$(etat "d['dernier_echec']['raison']")"
check "espace fermé quand même" grep -q '"m": "DELETE", "p": "/moteur/projects/zzrelaisb/workspace"' "$SVC/appels.jsonl"
une_fois
check "élément en échec non repris au passage suivant" test "$(lignes "$SVC/claude-appels.jsonl")" = 2

section "chemin refusé : correction demandée, retiré, PR"
reinit; echo interdit > "$SVC/scenario"
rapport 2026-12-04-securite zzrelaisb "- **Filtre** : 400. Coût S."
une_fois
check "refus du Dockerfile donné à la correction, puis PR sans lui" bash -c '[[ $(wc -l < "$1") == 2 ]] && grep -q "Dockerfile" "$3"/*/prompt-correction.txt && python3 -c "import json,sys; d=json.load(open(sys.argv[1])); assert len(d[\"Sacha37420/zzrelaisb\"])==1" "$2"' _ "$SVC/claude-appels.jsonl" "$SVC/pr-crees.json" "$T/travail"

# ─────────────────────────────────────────────────────────────────────────────
section "suspension pendant une session (I7) : tuée en moins de 10 s, aucun push"
reinit; echo lent > "$SVC/scenario"
rapport 2026-12-04-securite zzrelaisa "- **Filtre** : 400. Coût S."
bash "$RELAIS/relais.sh" tourner > "$T/demon.txt" 2>&1 & DPID=$!
for _ in $(seq 1 100); do [[ -s "$SVC/claude-pid" ]] && break; sleep 0.2; done
CPID="$(cut -d' ' -f1 "$SVC/claude-pid" 2>/dev/null)"
check "session lancée (processus « du conteneur »)" kill -0 "${CPID:-999999}"
T0="$(date +%s.%N)"
printf '{"by": "sacha", "at": "2026-12-05T12:00:00Z", "reason": "essai"}\n' > "$ST/relais/suspendu"
for _ in $(seq 1 100); do kill -0 "$CPID" 2>/dev/null || break; sleep 0.1; done
DT="$(python3 -c "import time,sys; print(round(time.time()-float(sys.argv[1]),1))" "$T0")"
check "processus de la session tué en ${DT} s (< 10 s)" bash -c '! kill -0 "$1" 2>/dev/null && python3 -c "import sys; assert float(sys.argv[1]) < 10" "$2"' _ "$CPID" "$DT"
for _ in $(seq 1 30); do [[ "$(etat "d['mode']" 2>/dev/null)" == arrete ]] && break; sleep 0.3; done
check "etat.json : mode arrete, raison citant la suspension" bash -c '[[ $(python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(d[\"mode\"], \"essai\" in d[\"raison_mode\"])" "$1") == "arrete True" ]]' _ "$ST/relais/etat.json"
sleep 3
check "aucun push, aucune PR" bash -c '[[ ! -f "$1" && ! -f "$2" ]]' _ "$SVC/pushes.jsonl" "$SVC/pr-crees.json"
check "le fichier de suspension n'est ni modifié ni supprimé" grep -q '"reason": "essai"' "$ST/relais/suspendu"
check "aucun appel au moteur pendant la suspension (pas même la fermeture)" bash -c 'python3 -c "
import json,sys; t0=float(sys.argv[2]); l=[json.loads(x) for x in open(sys.argv[1])]
assert not [x for x in l if x[\"p\"].startswith(\"/moteur\") and x[\"t\"] > t0 + 0.5]" "$1" "$2"' _ "$SVC/appels.jsonl" "$T0"
kill "$DPID"; wait "$DPID" 2>/dev/null; DPID=""
check "arrêt du service : etat « arrete »" test "$(etat "d['mode']")" = arrete
rm -f "$ST/relais/suspendu"; echo ok > "$SVC/scenario"
une_fois
check "après reprise, l'élément interrompu est traité (en tête de file)" test "$(J "$SVC/pr-crees.json" "len(d['Sacha37420/zzrelaisa'])" 2>/dev/null)" = 1

# ─────────────────────────────────────────────────────────────────────────────
section "jeton refusé : mode auth"
reinit
rapport 2026-12-04-securite zzrelaisa "- **Filtre** : 400. Coût S."
touch "$SVC/kc-refus"
une_fois
check "jeton lab-relais refusé par Keycloak ⇒ mode auth" test "$(etat "d['mode']")" = auth
check "aucun espace ouvert, aucune session" bash -c '! grep -q workspace "$1" && [[ ! -f "$2" ]]' _ "$SVC/appels.jsonl" "$SVC/claude-appels.jsonl"
rm -f "$SVC/kc-refus"; touch "$SVC/moteur-refus"
une_fois
check "moteur : client lab-relais refusé (403) ⇒ mode auth" bash -c '[[ $(python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(d[\"mode\"], \"relais\" in d[\"raison_mode\"])" "$1") == "auth True" ]]' _ "$ST/relais/etat.json"
rm -f "$SVC/moteur-refus"; echo authko > "$SVC/scenario"
une_fois
check "jeton Claude refusé ⇒ mode auth, élément gardé dans la file" bash -c '[[ $(python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(d[\"mode\"], len(d[\"file\"]))" "$1") == "auth 1" ]]' _ "$ST/relais/etat.json"
check "… et aucune PR" test ! -f "$SVC/pr-crees.json"

# ─────────────────────────────────────────────────────────────────────────────
section "app non déléguée : élément écarté"
reinit
rapport 2026-12-04-securite zzautre "- **Filtre** : 400. Coût S."
rapport 2026-12-03-securite zzrelaisb "- **Autre** : 400. Coût S."
RELAIS_LIMITE_JOUR=0 une_fois     # garde-fou : sources lues, rien lancé
check "constat d'une app non déléguée absent de la file" test "$(etat "','.join(sorted({e['app'] for e in d['file']}))")" = zzrelaisb
check "limite du jour atteinte ⇒ pause, aucune session" bash -c '[[ $(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))[\"mode\"])" "$1") == pause && ! -f "$2" ]]' _ "$ST/relais/etat.json" "$SVC/claude-appels.jsonl"
projets "[$PA]"                   # délégation de zzrelaisb retirée
une_fois
check "délégation retirée : élément écarté, ni espace ni session" bash -c '! grep -q "zzrelaisb/workspace" "$1" && [[ ! -f "$2" ]] && grep -q "écarté" "$3"' _ "$SVC/appels.jsonl" "$SVC/claude-appels.jsonl" "$ST/relais/orchestre/journal.txt"

# ─────────────────────────────────────────────────────────────────────────────
section "décision Ⓟ tranchée, PR de nuit"
reinit
cat > "$SVC/gh-issues.json" <<'EOF'
{"Sacha37420/zzrelaisa": [
 {"number": 5, "title": "Ⓟ Limite de débit ?", "body": "Faut-il limiter ?", "labels": ["décidé"],
  "comments": [{"user": {"login": "relais-bot"}, "author_association": "COLLABORATOR", "body": "question", "created_at": "2026-12-01T00:00:00Z"},
               {"user": {"login": "Sacha37420"}, "author_association": "OWNER", "body": "Oui : 10 par minute.", "created_at": "2026-12-02T00:00:00Z"}]},
 {"number": 6, "title": "Ⓟ Sans réponse", "body": "?", "labels": ["décidé"], "comments": []},
 {"number": 8, "title": "Bug ordinaire", "body": "?", "labels": ["décidé"], "comments": [{"user": {"login": "Sacha37420"}, "author_association": "OWNER", "body": "x", "created_at": "2026-12-02T00:00:00Z"}]}]}
EOF
RELAIS_LIMITE_JOUR=0 une_fois
check "file : seule l'issue Ⓟ « décidé » avec une réponse du propriétaire" test "$(etat "[e['id'] for e in d['file']]")" = "['decision-zzrelaisa-5']"
une_fois
check "PR « Closes #5 », commentaire sur l'issue" bash -c 'python3 -c "import json,sys; b=json.load(open(sys.argv[1]))[\"Sacha37420/zzrelaisa\"][0][\"body\"]; assert \"Closes #5\" in b and \"relais:decision-zzrelaisa-5\" in b" "$1" && grep -q "\"n\": 5" "$2"' _ "$SVC/pr-crees.json" "$SVC/commentaires.jsonl"
check "la réponse du propriétaire est dans les données de la session" bash -c 'grep -q "\"prompt_donnees\": true" "$1" && grep -q "Oui : 10 par minute." "$2"/decision-zzrelaisa-5/prompt-principale.txt' _ "$SVC/claude-appels.jsonl" "$T/travail"

reinit
printf '{"Sacha37420/zzrelaisa": [{"number": 7, "title": "Relecture de nuit", "body": "## Non corrigé — proposé\\n- **x** : y. Coût S.", "created_at": "2026-12-04T03:00:00Z", "html_url": "https://github.example/Sacha37420/zzrelaisa/pull/7", "head": {"ref": "auto/2026-12-04-securite", "sha": "%s", "repo": {"full_name": "Sacha37420/zzrelaisa"}}}]}' "$NUIT_SHA" > "$SVC/gh-pulls.json"
rapport 2026-12-04-securite zzrelaisa "- **Filtre** : 400. Coût S."
printf 'zzrelaisa\thttps://github.com/Sacha37420/zzrelaisa/pull/7\n' > "$ST/auto/runs/2026-12-04-securite/pr-faites"
RELAIS_LIMITE_JOUR=0 une_fois
check "PR de nuit ouverte en file ; ses constats « proposé » non doublés" test "$(etat "[e['id'] for e in d['file']]")" = "['pr-zzrelaisa-7']"
une_fois
check "la branche du relais contient les commits de la nuit" G --git-dir="$SVC/remotes/Sacha37420/zzrelaisa.git" merge-base --is-ancestor "$NUIT_SHA" "relais/pr-zzrelaisa-7"
check "PR qui remplace la #7, commentaire sur la #7" bash -c 'python3 -c "import json,sys; b=json.load(open(sys.argv[1]))[\"Sacha37420/zzrelaisa\"][0][\"body\"]; assert \"PR de nuit #7\" in b" "$1" && grep -q "\"n\": 7" "$2"' _ "$SVC/pr-crees.json" "$SVC/commentaires.jsonl"

# ─────────────────────────────────────────────────────────────────────────────
section "garde-fous : session active du propriétaire, plage horaire"
reinit
rapport 2026-12-04-securite zzrelaisa "- **Filtre** : 400. Coût S."
mkdir -p "$T/claude-sacha/-home-sacha-dev"; echo '{}' > "$T/claude-sacha/-home-sacha-dev/s.jsonl"
une_fois
check "transcript récent ⇒ pause, aucune session" bash -c '[[ $(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))[\"mode\"])" "$1") == pause && ! -f "$2" ]]' _ "$ST/relais/etat.json" "$SVC/claude-appels.jsonl"
touch -d '-20 min' "$T/claude-sacha/-home-sacha-dev/s.jsonl"
RELAIS_PLAGE=00:00-00:00 une_fois
check "hors plage ⇒ hors_plage, aucune session" bash -c '[[ $(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))[\"mode\"])" "$1") == hors_plage && ! -f "$2" ]]' _ "$ST/relais/etat.json" "$SVC/claude-appels.jsonl"
une_fois
check "transcript vieux de 20 min, dans la plage ⇒ actif, élément traité" test -f "$SVC/pr-crees.json"

# ─────────────────────────────────────────────────────────────────────────────
section "connexion.sh (flux device, I8)"
rm -f "$ST/relais/refresh-token" "$SVC/kc-device-n"
bash "$RELAIS/connexion.sh" > "$T/cx.txt" 2>&1; rc=$?
check "device : code affiché, jeton écrit en 0600" bash -c '[[ $1 == 0 ]] && grep -q "ABCD-EFGH" "$2" && [[ $(stat -c %a "$3") == 600 ]]' _ "$rc" "$T/cx.txt" "$ST/relais/refresh-token"
check "--check : le jeton se rafraîchit" bash "$RELAIS/connexion.sh" --check
echo autre > "$SVC/kc-uid"; rm -f "$ST/relais/refresh-token" "$SVC/kc-device-n"
bash "$RELAIS/connexion.sh" > "$T/cx2.txt" 2>&1; rc=$?
check "jeton d'un autre compte : refusé, rien n'est écrit" bash -c '[[ $1 == 1 && ! -f "$2" ]]' _ "$rc" "$ST/relais/refresh-token"
rm -f "$SVC/kc-uid"
check "--check sans jeton : code 1" bash -c '! bash "$1" --check' _ "$RELAIS/connexion.sh"

# ─────────────────────────────────────────────────────────────────────────────
section "keycloak-client.sh (faux kcadm)"
if bash "$TESTS/essai-keycloak.sh" > "$T/kc.txt" 2>&1; then ok "essai-keycloak.sh vert ($(grep -c '✔' "$T/kc.txt") contrôles)"; else ko "essai-keycloak.sh"; tail -20 "$T/kc.txt"; fi

echo
echo "── $PASS réussi(s), $FAIL en échec ──"
for f in "${FAILS[@]}"; do echo "  ✘ $f"; done
[[ "$FAIL" == 0 ]]
