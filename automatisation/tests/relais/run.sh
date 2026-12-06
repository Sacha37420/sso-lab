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
  # {{phase}} {{app}} : marqueurs dans une sortie de tests (donnée) — ne doivent jamais être substitués
  echo "MARQUEUR-ROUGE {{phase}} {{app}} : test_relais échoue" > "$td/backend.txt"; echo "backend=ko frontend=absent" > "$td/resultat.txt"; exit 1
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
    if d[:7] != ["exec", "-u", "coder", "-w", "/work/zzrelaisa", "-e", "CLAUDE_CODE_OAUTH_TOKEN"] or d[-1] != "ws-relais": print("docker", d); ok = False
    if d[7:-1] != ["-e", "GIT_AUTHOR_NAME", "-e", "GIT_AUTHOR_EMAIL", "-e", "GIT_COMMITTER_NAME", "-e", "GIT_COMMITTER_EMAIL", "-e", "PYTHONPYCACHEPREFIX"]:
        print("identité git", d); ok = False
    if not a.get("git_email", "").endswith("@users.noreply.github.com"): print("identité git absente de l'environnement", a.get("git_email")); ok = False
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
section "prompts (automatisation-ui v3, I7) : surcharges, marqueurs, données jamais substituées"
mkdir -p "$T/prompts-explicites"
for f in "$AUTO"/prompts/relais-*.md; do cp "$f" "$T/prompts-explicites/"; done
echo "EXPLICITE {{app}}" > "$T/prompts-explicites/relais-propose.md"
python3 - "$RELAIS/relais.py" "$ST" "$T/prompts-explicites" > "$T/unit-prompts.txt" 2>&1 <<'EOF'
import importlib.util, os, sys
relais, st, explicites = sys.argv[1:]
spec = importlib.util.spec_from_file_location("r", relais); r = importlib.util.module_from_spec(spec); spec.loader.exec_module(r)
ok = True
def attendre(nom, cond):
    global ok
    print(("OK " if cond else "KO ") + nom)
    ok = ok and bool(cond)
depot = open(os.path.join(os.path.dirname(relais), "..", "prompts", "relais-propose.md")).read()
sur = os.path.join(st, "auto", "prompts")
os.makedirs(sur, exist_ok=True)
for f in os.listdir(sur): os.unlink(os.path.join(sur, f))
attendre("sans surcharge : texte du dépôt", r.prompt_lire("relais-propose.md") == depot)
open(os.path.join(sur, "relais-propose.md"), "w").write("SURCHARGE {{app}}\n")
attendre("surcharge présente : elle est lue", r.prompt_lire("relais-propose.md") == "SURCHARGE {{app}}\n")
os.environ["RELAIS_DIR_PROMPTS"] = explicites
attendre("RELAIS_DIR_PROMPTS explicite garde la priorité", r.prompt_lire("relais-propose.md") == "EXPLICITE {{app}}\n")
del os.environ["RELAIS_DIR_PROMPTS"]
open(os.path.join(sur, "relais-propose.md"), "w").write("  \n")
attendre("surcharge vide : texte du dépôt", r.prompt_lire("relais-propose.md") == depot)
os.unlink(os.path.join(sur, "relais-propose.md"))
os.symlink("/etc/hostname", os.path.join(sur, "relais-propose.md"))
attendre("surcharge en lien symbolique : ignorée, texte du dépôt", r.prompt_lire("relais-propose.md") == depot)
os.unlink(os.path.join(sur, "relais-propose.md"))
open(os.path.join(sur, "relais-inexistant.md"), "w").write("X")
try:
    r.prompt_lire("relais-inexistant.md"); attendre("nom absent du dépôt : refusé même avec une surcharge", False)
except OSError:
    attendre("nom absent du dépôt : refusé même avec une surcharge", True)
os.unlink(os.path.join(sur, "relais-inexistant.md"))
for mauvais in ("../relais-propose.md", "securite.md", "relais-propose.txt"):
    try:
        r.prompt_lire(mauvais); attendre(f"nom refusé : {mauvais}", False)
    except r.Echec:
        attendre(f"nom refusé : {mauvais}", True)
v = {"app": "zzA", "depot": "O/r", "element": "feuille-zzA-3", "source": "feuille", "phase": "principale", "fin": "12:34"}
attendre("les six marqueurs substitués",
         r.substituer("{{app}} {{depot}} {{element}} {{source}} {{phase}} {{fin}}", v) == "zzA O/r feuille-zzA-3 feuille principale 12:34")
autres = "{{x}} {{ app }} {{APP}} {app} {{{app}}} {{tache}} {{cibles}}"
attendre("aucun autre motif touché", r.substituer(autres, v) == "{{x}} {{ app }} {{APP}} {app} {zzA} {{tache}} {{cibles}}")
attendre("un seul passage (une valeur n'est jamais relue)", r.substituer("{{app}}", {**v, "app": "{{fin}}"}) == "{{fin}}")
el = {"id": "propose-zzA-0123456789", "source": "propose", "app": "zzA",
      "contexte": "donnée {{app}} {{element}} {{fin}}", "url": ""}
ctx = {"repo": "O/r", "depart_ref": "origin/main", "depart_sha": "a" * 40, "branche": "main", "base": "a" * 40}
open(os.path.join(sur, "relais-propose.md"), "w").write("CONSIGNE app={{app}} ph={{phase}} autre={{x}}\n")
p = r.construire_prompt(el, ctx, "principale", "sortie {{phase}} {{app}}")
consignes, _, mission = p.rpartition("\n---\n")
attendre("consigne surchargée substituée", "CONSIGNE app=zzA ph=principale autre={{x}}" in consignes)
attendre("préambule du dépôt substitué", "/work/zzA" in consignes and "{{app}}" not in consignes and "{{element}}" not in consignes)
attendre("données NON substituées", "donnée {{app}} {{element}} {{fin}}" in mission)
attendre("sorties de tests NON substituées", "sortie {{phase}} {{app}}" in mission)
os.unlink(os.path.join(sur, "relais-propose.md"))
print("FIN-OK" if ok else "FIN-KO")
EOF
check "prompt_lire / substituer / construire_prompt (unitaires)" grep -qx FIN-OK "$T/unit-prompts.txt"
grep '^KO' "$T/unit-prompts.txt" | sed 's/^/      /'; grep -q '^FIN-' "$T/unit-prompts.txt" || sed 's/^/      /' "$T/unit-prompts.txt"

reinit; echo rouge > "$SVC/scenario"
mkdir -p "$ST/auto/prompts"
printf 'SURCHARGE-PROPOSE app={{app}} depot={{depot}} el={{element}} src={{source}} ph={{phase}} fin={{fin}} autre={{x}}\n' > "$ST/auto/prompts/relais-propose.md"
printf 'SURCHARGE-CORRECTION ph={{phase}}\n' > "$ST/auto/prompts/relais-correction.md"
rapport 2026-12-04-securite zzrelaisb "- **Filtre {{app}} {{element}}** : 400. Coût S."
une_fois
PP="$(ls "$T"/travail/propose-zzrelaisb-*/prompt-principale.txt 2>/dev/null | head -1)"; PC="${PP%principale.txt}correction.txt"
check "surcharge relais-propose.md lue, ses marqueurs substitués" grep -qE '^SURCHARGE-PROPOSE app=zzrelaisb depot=Sacha37420/zzrelaisb el=propose-zzrelaisb-[0-9a-f]{10} src=propose ph=principale fin=[0-2][0-9]:[0-5][0-9] autre=\{\{x\}\}$' "$PP"
check "préambule du dépôt substitué (/work/zzrelaisb, relais/<id>)" bash -c 'grep -q "^- Dossier courant : \`/work/zzrelaisb\`" "$1" && grep -qE "git switch -C relais/propose-zzrelaisb-[0-9a-f]{10} " "$1"' _ "$PP"
check "données de l'élément NON substituées ({{app}} {{element}} gardés)" grep -qF 'Filtre {{app}} {{element}}' "$PP"
check "correction : surcharge lue, phase = correction" grep -qx 'SURCHARGE-CORRECTION ph=correction' "$PC"
check "correction : sortie des tests NON substituée" grep -qF 'MARQUEUR-ROUGE {{phase}} {{app}}' "$PC"
check "PR ouverte malgré tout (chemin inchangé)" test "$(J "$SVC/pr-crees.json" "len(d['Sacha37420/zzrelaisb'])" 2>/dev/null)" = 1

# ─────────────────────────────────────────────────────────────────────────────
section "source feuille (automatisation-ui v3, I9) : règle « à faire », identifiants"
python3 - "$RELAIS/relais.py" > "$T/unit-feuille.txt" 2>&1 <<'EOF'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("r", sys.argv[1]); r = importlib.util.module_from_spec(spec); spec.loader.exec_module(r)
ok = True
def attendre(nom, cond):
    global ok
    print(("OK " if cond else "KO ") + nom); ok = ok and bool(cond)
F = """# Feuille de route — x

## Commande de test
python manage.py test

## Lot 1 — Socle   ·   statut : livré
**Vérifié le :** 2026-10-01 — ok

## Lot 2 — Sans statut mais vérifié
**Vérifié le :** 2026-11-02 — lancé

## Lot 3 — En cours   ·   statut : en cours
**Vérifié le :**

## Lot 4 — Partiel   ·   statut : à faire
**Vérifié le :** 2026-11-03 — une case seulement
TEXTE-DU-LOT-4

## Lot 5 — Suivant   ·   statut : à faire
TEXTE-DU-LOT-5
"""
entete, lots = r.lots_feuille(F)
attendre("en-tête = tout ce qui précède le premier lot, commande de test comprise", "## Commande de test" in entete and "Lot" not in entete)
attendre("lots lus", [l["n"] for l in lots] == [1, 2, 3, 4, 5])
attendre("livré / vérifié sans statut / en cours : pas à faire", [l["a_faire"] for l in lots[:3]] == [False, False, False])
_, l = r.premier_lot_a_faire(F)
attendre("premier à faire = lot 4 (date partielle dans un lot « à faire » ne le clôt pas)", l and l["n"] == 4)
attendre("texte du lot 4 seul", l and "TEXTE-DU-LOT-4" in l["texte"] and "TEXTE-DU-LOT-5" not in l["texte"])
_, l = r.premier_lot_a_faire("## Lot 7 — Sans statut\n**Vérifié le :** <date + ce qui a été réellement lancé>\n")
attendre("sans statut, « Vérifié le » du gabarit non renseigné : à faire", l and l["n"] == 7)
_, l = r.premier_lot_a_faire("## Lot 7 — Sans statut\n**Vérifié le :** —\n")
attendre("sans statut, « Vérifié le : — » : à faire", l and l["n"] == 7)
_, l = r.premier_lot_a_faire("## Lot 7 — Sans statut\nrien\n")
attendre("sans statut, ligne absente : à faire", l and l["n"] == 7)
_, l = r.premier_lot_a_faire("## Lot 1 — a   ·   statut : livré\n## Lot 2 — b   ·   statut : livré\n")
attendre("tout livré : aucun lot", l is None)
_, l = r.premier_lot_a_faire("## Lot 2 — a   ·   statut : à faire\nA\n---\nhors lot\n## Lot 2 — doublon   ·   statut : à faire\n")
attendre("« --- » ferme un lot ; numéro répété : première occurrence", l and l["titre"] == "a" and "hors lot" not in l["texte"])
_, l = r.premier_lot_a_faire("## Lot 2b — a   ·   statut : à faire\n## Lot 12345 — b   ·   statut : à faire\n")
attendre("titre hors forme (2b, > 4 chiffres) : ignoré", l is None)
bons = ["feuille-carto-lab-12", "feuille-zzrelaisb-4", "feuille-a-1", "feuille-x_y-9999"]
mauvais = ["feuille-carto-lab-12345", "feuille--x-1", "feuille-x-a1", "feuille-X-1", "feuille-x-", "feuilles-x-1", "feuille-x-1 "]
attendre("ID_RE : identifiants feuille valides acceptés", all(r.ID_RE.match(i) for i in bons))
attendre("ID_RE : identifiants feuille invalides refusés", not any(r.ID_RE.match(i) for i in mauvais))
attendre("ID_RE : anciens identifiants toujours acceptés", all(r.ID_RE.match(i) for i in ["pr-zz-7", "decision-zz-5", "propose-zz-0123456789"]))
attendre("ordre des sources : feuille en dernier", r.SOURCES_ORDRE == {"decision": 0, "pr_nuit": 1, "propose": 2, "feuille": 3})
print("FIN-OK" if ok else "FIN-KO")
EOF
check "lots_feuille / premier_lot_a_faire / ID_RE (unitaires)" grep -qx FIN-OK "$T/unit-feuille.txt"
grep '^KO' "$T/unit-feuille.txt" | sed 's/^/      /'; grep -q '^FIN-' "$T/unit-feuille.txt" || sed 's/^/      /' "$T/unit-feuille.txt"

feuille_b() {  # feuille_b <contenu> : nouveau commit sur main de zzrelaisb (dépôt « GitHub »)
  local w="$T/maj-zzrelaisb"; rm -rf "$w"; G clone -q "$SVC/remotes/Sacha37420/zzrelaisb.git" "$w"
  printf '%s' "$1" > "$w/FEUILLE_DE_ROUTE.md"; G -C "$w" commit -qam "feuille"; G -C "$w" push -q origin main
  G -C "$w" rev-parse HEAD
}
FEUILLE_B='# Feuille de route

## Commande de test

`python manage.py test --essai-relais`

## Lot 1 — socle   ·   statut : livré
**Vérifié le :** 2026-10-01 — ok

## Lot 2 — vérifié sans statut
**Vérifié le :** 2026-11-02 — lancé

## Lot 3 — en cours   ·   statut : en cours
**Vérifié le :**

## Lot 4 — Ajouter le filtre   ·   statut : à faire
**Objectif :** filtre {{app}} {{element}} pour MARQUEUR-LOT-4.
**Vérifié le :** 2026-11-03 — une case seulement

## Lot 5 — Suivant   ·   statut : à faire
MARQUEUR-LOT-5
'
section "source feuille : choisie seulement en dernier, une app jamais deux éléments ouverts"
reinit
B_MAIN="$(feuille_b "$FEUILLE_B")"
cat > "$SVC/gh-issues.json" <<'EOF'
{"Sacha37420/zzrelaisa": [
 {"number": 5, "title": "Ⓟ Limite de débit ?", "body": "Faut-il limiter ?", "labels": ["décidé"],
  "comments": [{"user": {"login": "Sacha37420"}, "author_association": "OWNER", "body": "Oui : 10 par minute.", "created_at": "2026-12-02T00:00:00Z"}]}]}
EOF
rapport 2026-12-04-securite zzrelaisb "- **Filtre** : 400. Coût S."
RELAIS_LIMITE_JOUR=0 une_fois
check "file : décision, proposé, puis le lot 4 (lots livré/vérifié/en cours sautés), feuille en dernier" \
  bash -c '[[ $(python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(\" \".join(e[\"id\"].rsplit(\"-\",1)[0] if e[\"source\"]==\"propose\" else e[\"id\"] for e in d[\"file\"]))" "$1") == "decision-zzrelaisa-5 propose-zzrelaisb feuille-zzrelaisb-4" ]]' _ "$ST/relais/etat.json"
check "etat.json : source « feuille » exposée dans la file" test "$(etat "d['file'][-1]['source']")" = feuille
check "zzrelaisa (seul lot livré) : aucun élément feuille" test "$(etat "len([e for e in d['file'] if e['id'].startswith('feuille-zzrelaisa')])")" = 0
une_fois; une_fois
check "décision puis proposé traités (deux PR)" bash -c 'python3 -c "import json,sys; d=json.load(open(sys.argv[1])); assert len(d[\"Sacha37420/zzrelaisa\"])==1 and len(d[\"Sacha37420/zzrelaisb\"])==1" "$1"' _ "$SVC/pr-crees.json"
N1="$(lignes "$SVC/claude-appels.jsonl")"
une_fois
check "PR du relais en attente sur zzrelaisb : lot 4 ni proposé ni lancé" bash -c '[[ $(wc -l < "$1") == "$2" ]] && python3 -c "import json,sys; d=json.load(open(sys.argv[1])); assert not [e for e in d[\"file\"] if e[\"source\"]==\"feuille\"]" "$3"' _ "$SVC/claude-appels.jsonl" "$N1" "$ST/relais/etat.json"

reinit
feuille_b "$FEUILLE_B" > /dev/null
printf '{"Sacha37420/zzrelaisb": [{"number": 40, "title": "[relais] x", "body": "", "created_at": "2026-12-04T03:00:00Z", "html_url": "https://github.example/Sacha37420/zzrelaisb/pull/40", "head": {"ref": "relais/propose-zzrelaisb-0123456789", "sha": "%s", "repo": {"full_name": "Sacha37420/zzrelaisb"}}}]}' "$(printf 'b%.0s' {1..40})" > "$SVC/gh-pulls.json"
RELAIS_LIMITE_JOUR=0 une_fois
check "PR relais/… ouverte sur GitHub (hors suivi) : aucun lot proposé" test "$(etat "len(d['file'])")" = 0

section "source feuille : session, PR, suivi après fusion, lot suivant"
reinit
B_MAIN="$(feuille_b "$FEUILLE_B")"
une_fois
check "une PR pour feuille-zzrelaisb-4" test "$(J "$SVC/pr-crees.json" "d['Sacha37420/zzrelaisb'][0]['head']['ref']" 2>/dev/null)" = relais/feuille-zzrelaisb-4
PF="$T/travail/feuille-zzrelaisb-4/prompt-principale.txt"
check "prompt : consigne relais-feuille.md (marqueurs substitués)" bash -c 'grep -q "^# Source : le prochain lot" "$1" && grep -q "du projet \`zzrelaisb\`" "$1" && grep -q "élément \`feuille-zzrelaisb-4\`" "$1"' _ "$PF"
check "données : en-tête (commande de test) + texte du lot 4, pas le lot 5" bash -c 'grep -q "python manage.py test --essai-relais" "$1" && grep -q MARQUEUR-LOT-4 "$1" && ! grep -q MARQUEUR-LOT-5 "$1"' _ "$PF"
check "données du lot NON substituées" grep -qF 'filtre {{app}} {{element}} pour MARQUEUR-LOT-4' "$PF"
check "point de départ = tête de la branche par défaut" grep -qF "point de départ : origin/main ($B_MAIN)" "$PF"
check "corps de PR : lot 4, marqueur relais" bash -c 'python3 -c "import json,sys; b=json.load(open(sys.argv[1]))[\"Sacha37420/zzrelaisb\"][0][\"body\"]; assert \"lot 4\" in b and \"<!-- relais:feuille-zzrelaisb-4 -->\" in b" "$1"' _ "$SVC/pr-crees.json"
N1="$(lignes "$SVC/claude-appels.jsonl")"
une_fois
check "PR en attente : rien de plus sur zzrelaisb" test "$(lignes "$SVC/claude-appels.jsonl")" = "$N1"
PRN="$(J "$SVC/pr-crees.json" "d['Sacha37420/zzrelaisb'][0]['number']")"
python3 - "$SVC" "$PRN" <<'EOF'
import json, sys
d, n = sys.argv[1:]
e = json.load(open(f"{d}/pr-etat.json")); e[f"Sacha37420/zzrelaisb#{n}"] = {"state": "closed", "merged": False}
json.dump(e, open(f"{d}/pr-etat.json", "w"))
EOF
une_fois; une_fois
check "PR fermée sans fusion : le lot 4 n'est pas repris, le lot 5 n'est PAS proposé à sa place" \
  bash -c '[[ $(wc -l < "$1") == "$2" ]] && python3 -c "import json,sys; d=json.load(open(sys.argv[1])); assert not d[\"file\"]" "$3"' _ "$SVC/claude-appels.jsonl" "$N1" "$ST/relais/etat.json"
bash "$RELAIS/relais.sh" oublier feuille-zzrelaisb-4 > /dev/null 2>&1
RELAIS_LIMITE_JOUR=0 une_fois
check "relais.sh oublier : le lot 4 revient en file" test "$(etat "[e['id'] for e in d['file']]")" = "['feuille-zzrelaisb-4']"
une_fois
PRN="$(J "$SVC/pr-crees.json" "d['Sacha37420/zzrelaisb'][-1]['number']")"
B_MAIN2="$(feuille_b "${FEUILLE_B/Ajouter le filtre   ·   statut : à faire/Ajouter le filtre   ·   statut : livré}")"
python3 - "$SVC" "$PRN" "$B_MAIN2" <<'EOF'
import json, sys
d, n, sha = sys.argv[1:]
e = json.load(open(f"{d}/pr-etat.json")); e[f"Sacha37420/zzrelaisb#{n}"] = {"state": "closed", "merged": True, "merge_commit_sha": sha, "merged_at": "2026-12-05T10:00:00Z"}
json.dump(e, open(f"{d}/pr-etat.json", "w"))
EOF
PB2='{"name":"zzrelaisb","owner":"hassan","kind":"application","access":"delegate","repo_url":"https://github.com/Sacha37420/zzrelaisb.git","auto_deploy":{"enabled":true},"deployed":{"sha":"'"$B_MAIN2"'","tests":{"backend":"ok"}},"tests":{"cloisonnement":{"verdict":"ok"}}}'
projets "[$PA,$PB2]"
une_fois
check "fusion + mise en service suivies comme pour les autres sources (« Déployée »)" grep -q '"n": '"$PRN"', "body": "Déployée par le moteur' "$SVC/commentaires.jsonl"
une_fois
check "lot 4 marqué livré sur main : le lot 5 est traité ensuite" test "$(J "$SVC/pr-crees.json" "d['Sacha37420/zzrelaisb'][-1]['head']['ref']")" = relais/feuille-zzrelaisb-5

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
