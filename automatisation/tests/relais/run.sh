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
  rm -rf -- "${ST:?}/relais/campagne"                      # campagne (I3)
  rm -f -- "${SVC:?}/git-ws.jsonl" "${SVC:?}/ws-sh.jsonl" "${SVC:?}/scenario-campagne.json"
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

section "PR du relais pas encore en service : clé prs de etat.json (à fusionner, puis à déployer à la main)"
reinit
PA_MAN='{"name":"zzrelaisa","owner":"sacha","kind":"application","access":"delegate","repo_url":"https://github.com/Sacha37420/zzrelaisa.git","auto_deploy":{"enabled":false},"deployed":{"sha":"'"$MAIN_A"'","tests":{"backend":"ok"}},"tests":{"cloisonnement":{"verdict":"ok"}}}'
projets "[$PA_MAN,$PB]"
rapport 2026-12-04-securite zzrelaisa "- **Filtre M** : 400. Coût S." "- **Filtre N** : 400 aussi. Coût S."
une_fois
PRM="$(J "$SVC/pr-crees.json" "d['Sacha37420/zzrelaisa'][-1]['number']")"
check "prs : la PR testée est listée « a_fusionner » avec son app, son numéro et son lien" test "$(etat "(d['prs'][0]['app'], d['prs'][0]['numero'], d['prs'][0]['etat'], d['prs'][0]['pr_url'].endswith('/'+str(d['prs'][0]['numero'])))")" = "('zzrelaisa', $PRM, 'a_fusionner', True)"
python3 - "$SVC" "$PRM" <<'EOF2'
import json, sys
d, n = sys.argv[1:]
e = json.load(open(f"{d}/pr-etat.json")); e[f"Sacha37420/zzrelaisa#{n}"] = {"state": "closed", "merged": True, "merge_commit_sha": "f" * 40, "merged_at": "2026-12-05T10:00:00Z"}
json.dump(e, open(f"{d}/pr-etat.json", "w"))
EOF2
N0="$(lignes "$SVC/claude-appels.jsonl")"
RELAIS_SUIVI_DELAI_MIN=0 une_fois
check "fusionnée, déploiement automatique coupé : listée « a_deployer » avec sa date de fusion" test "$(etat "[(p['numero'], p['etat'], p['fusionnee_le']) for p in d['prs'] if p['etat'] != 'a_fusionner']")" = "[($PRM, 'a_deployer', '2026-12-05T10:00:00Z')]"
check "commentaire « à déployer » sur la PR, aucun ticket, aucun deploy" bash -c 'grep -q "listée « à déployer »" "$1" && ! grep -q "/deploy" "$2"' _ "$SVC/commentaires.jsonl" "$SVC/appels.jsonl"
check "une PR « à déployer » ne bloque pas l'app : le second élément est lancé" test "$(lignes "$SVC/claude-appels.jsonl")" -gt "$N0"
check "a-deployer.json dans le dossier interne, 0600" bash -c '[[ $(stat -c %a "$1") == 600 ]]' _ "$ST/relais/orchestre/a-deployer.json"
projets "[${PA_MAN/$MAIN_A/ffffffffffffffffffffffffffffffffffffffff},$PB]"
une_fois
check "déployée à la main (version en service = fusion) : retirée de prs" test "$(etat "[p['numero'] for p in d['prs'] if p['etat'] == 'a_deployer']")" = "[]"
check "journal : « déployée à la main »" grep -q "déployée à la main" "$ST/relais/orchestre/journal.txt"
projets "[$PA,$PB]"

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

# ═════════════════════════════════════════════════════════════════════════════
# Campagne (contrat chantiers/relais-campagne v1 : I2, I3, D2–D7)
# ═════════════════════════════════════════════════════════════════════════════
RA="$SVC/remotes/Sacha37420/zzrelaisa.git"
# Branches de PR sur zzrelaisa (en plus de la nuit, #7) : un conflit avec #7, une branche rouge.
G -C "$T/src-zzrelaisa" switch -qC auto/2026-12-05-conflit main
echo "# autre correction, incompatible" >> "$T/src-zzrelaisa/backend/views.py"
G -C "$T/src-zzrelaisa" commit -qam "conflit"; CONFLIT_SHA="$(G -C "$T/src-zzrelaisa" rev-parse HEAD)"
G -C "$T/src-zzrelaisa" switch -qC auto/2026-12-05-rouge main
echo "ROUGE" > "$T/src-zzrelaisa/backend/relais.txt"; G -C "$T/src-zzrelaisa" add -A
G -C "$T/src-zzrelaisa" commit -qm "rouge"; ROUGE_SHA="$(G -C "$T/src-zzrelaisa" rev-parse HEAD)"
G -C "$T/src-zzrelaisa" push -q "$RA" auto/2026-12-05-conflit auto/2026-12-05-rouge
G -C "$T/src-zzrelaisa" switch -q main

# Feuille de zzrelaisb entièrement livrée : aucun élément « feuille » ordinaire ne vient brouiller les essais.
feuille_b "$(printf '# Feuille de route\n\n## Commande de test\n\n`python manage.py test --essai-relais`\n\n## Lot 1 — socle   ·   statut : livré\n')" > /dev/null
CD="$ST/relais/campagne"
camp_demande() { mkdir -p "$CD"; printf '%s' "$1" > "$CD/demande.json"; chmod 600 "$CD/demande.json"; }
camp_simple() {  # camp_simple <budget> [spec json|null]
  camp_demande "{\"v\":1,\"app\":\"zzrelaisa\",\"budget\":$1,\"by\":\"sacha\",\"at\":\"2026-12-06T18:00:00Z\",\"spec\":${2:-null}}"
}
camp_arret() { mkdir -p "$CD"; printf '{"v":1,"mode":"%s","by":"sacha","at":"2026-12-06T18:30:00Z"}' "$1" > "$CD/arret.json"; }
camp_scen() { printf '%s' "$1" > "$SVC/scenario-campagne.json"; }
camp() { J "$ST/relais/etat.json" "d['campagne']$1"; }
camp_term() { [[ "$(J "$ST/relais/etat.json" "(d.get('campagne') or {}).get('terminal')" 2>/dev/null)" == True ]]; }
jusqu_au_bout() { local i; for i in $(seq 1 "${1:-30}"); do une_fois; camp_term && return 0; done; return 1; }
pulls_a() {  # pulls_a <numéros…> : PR ouvertes de zzrelaisa (7 nuit, 8 conflit, 12 rouge, 9 brouillon, 10 autre base, 11 fork)
  python3 - "$SVC/gh-pulls.json" "$NUIT_SHA" "$CONFLIT_SHA" "$ROUGE_SHA" "$@" <<'EOF'
import json, sys
f, nuit, conflit, rouge, *nums = sys.argv[1:]
R = "Sacha37420/zzrelaisa"
def pr(n, ref, sha, titre, base="main", repo=R, draft=False):
    return {"number": n, "title": titre, "body": f"corps de la PR {n}", "draft": draft, "created_at": "2026-12-05T03:00:00Z",
            "html_url": f"https://github.example/{R}/pull/{n}", "base": {"ref": base},
            "head": {"ref": ref, "sha": sha, "repo": {"full_name": repo}}}
tout = {7: pr(7, "auto/2026-12-04-securite", nuit, "Relecture de nuit (sécurité)"),
        8: pr(8, "auto/2026-12-05-conflit", conflit, "Autre correction de views.py"),
        12: pr(12, "auto/2026-12-05-rouge", rouge, "Branche aux tests rouges"),
        9: pr(9, "auto/2026-12-04-securite", nuit, "Brouillon", draft=True),
        10: pr(10, "auto/2026-12-04-securite", nuit, "Vers une autre base", base="dev"),
        11: pr(11, "auto/2026-12-04-securite", nuit, "Depuis un fork", repo="pirate/zzrelaisa")}
json.dump({R: [tout[int(n)] for n in nums]}, open(f, "w"), ensure_ascii=False)
EOF
}
I2_PY='
import json, sys
d = json.load(open(sys.argv[1])); c = d["campagne"]
cles = ["id","app","budget","sessions","statut","terminal","depuis","maj","branche","spec","arret_demande","absorbees","taches","tests","essai_url","pr_url","raison"]
assert list(c) == cles, list(c)
assert c["statut"] in ("preparation","fusion","inventaire","travail","finale","pr","finie","rien_a_faire","annulee","echec")
assert c["terminal"] == (c["statut"] in ("finie","rien_a_faire","annulee","echec"))
assert type(c["budget"]) is int and type(c["sessions"]) is int and type(c["spec"]) is bool and type(c["terminal"]) is bool
assert c["branche"] == "relais/" + c["id"] and c["id"].startswith("campagne-" + c["app"] + "-") and len(c["id"].rsplit("-",1)[1]) == 12
assert c["arret_demande"] in (None, "annuler", "terminer")
assert len(c["taches"]) <= 40 and len(c["absorbees"]) <= 30
for t in c["taches"]:
    assert list(t) == ["n","titre","origine","statut"] and len(t["titre"]) <= 160, t
    assert t["statut"] in ("a_faire","en_cours","faite","echec","non_commencee"), t
for a in c["absorbees"]:
    assert list(a) == ["numero","titre","url","statut"] and a["statut"] in ("absorbee","conflit","ecartee") and len(a["titre"]) <= 160, a
assert c["raison"] is None or len(c["raison"]) <= 200
assert c["depuis"].endswith("Z") and c["maj"].endswith("Z")
assert len(open(sys.argv[1], "rb").read()) < 256 * 1024
print("I2-OK")
'
i2() { python3 -c "$I2_PY" "$ST/relais/etat.json" 2>&1 | tail -1 | grep -qx I2-OK; }
camp_appels() { python3 -c "import json,sys; print(sum(1 for l in open(sys.argv[1]) if json.loads(l).get('campagne')))" "$SVC/claude-appels.jsonl" 2>/dev/null || echo 0; }
journal() { grep -q "$1" "$ST/relais/orchestre/journal.txt"; }
SPEC='{"spec_id":"42","fingerprint":"sha256:abc","title":"Carto ZZ","cahier_des_charges_md":"MARQUEUR-CAHIER","lots_md":"## Lot 9 — MARQUEUR-LOTS"}'
GQ() { GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 git "$@"; }
export -f GQ

# ─────────────────────────────────────────────────────────────────────────────
section "campagne : demande, fusion (conflit résolu), inventaire, travail, finale, PR unique"
reinit
une_fois
check "etat.json : clé campagne présente et null avant toute campagne" test "$(etat "'campagne' in d and d['campagne'] is None")" = True
pulls_a 7 8 9 10 11
rapport 2026-12-04-securite zzrelaisb "- **Filtre B** : 400. Coût S."      # élément ordinaire, doit attendre (D4)
camp_scen '{"fusion":"resout","inventaire_salit":true,"plan":[{"titre":"Lot 2 — export CSV","origine":"feuille:2","critere":"test_export"},{"titre":"Corriger la liste","origine":"todo:to_do_ui.md","critere":"liste triée"},{"titre":"Tâche qui reste rouge","origine":"../../etc","critere":"x"}],"taches":{"1":"ok","2":"rouge","3":"rouge2"}}'
camp_simple 15 "$SPEC"
une_fois
check "demande.json pris et supprimé" test ! -e "$CD/demande.json"
check "après le premier pas : mode campagne, statut fusion, spec true, budget 15, 0 session" test "$(etat "(d['mode'], d['campagne']['statut'], d['campagne']['spec'], d['campagne']['budget'], d['campagne']['sessions'], d['campagne']['terminal'])")" = "('campagne', 'fusion', True, 15, 0, False)"
check "etat.json conforme à I2 (forme exacte) pendant la campagne" i2
CID="$(camp "['id']")"
check "spécification écrite dans la maison de l'espace (0600), hors du clone" bash -c 'grep -q MARQUEUR-CAHIER "$1" && grep -q MARQUEUR-LOTS "$1" && [[ $(stat -c %a "$1") == 600 ]] && ! grep -rqs MARQUEUR-CAHIER "$2"' _ "$WORK/relais/.home/.lab/campagne/spec.md" "$WORK/relais/zzrelaisa"
check "branche de campagne créée depuis la tête de main (git dans le conteneur)" test "$(GQ -C "$WORK/relais/zzrelaisa" rev-parse "relais/$CID")" = "$MAIN_A"
jusqu_au_bout; rc=$?
check "campagne menée à son terme (statut finie)" bash -c '[[ $1 == 0 && $2 == finie ]]' _ "$rc" "$(camp "['statut']")"
check "etat.json conforme à I2 une fois finie" i2
check "absorbées : #7 et #8 (conflit résolu) ; brouillon, autre base et fork ignorés" test "$(etat "[(a['numero'], a['statut']) for a in d['campagne']['absorbees']]")" = "[(7, 'absorbee'), (8, 'absorbee')]"
check "tâches : faite, faite (après correction), echec (rouge après correction)" test "$(etat "[t['statut'] for t in d['campagne']['taches']]")" = "['faite', 'faite', 'echec']"
check "origine hors liste ramenée à « autre », origines feuille/todo gardées" test "$(etat "[t['origine'] for t in d['campagne']['taches']]")" = "['feuille:2', 'todo:to_do_ui.md', 'autre']"
check "budget : 7 sessions (fusion 1, inventaire 1, tâches 1+2+2)" test "$(camp "['sessions']")" = 7
check "toute session de la campagne est tracée (7)" test "$(camp_appels)" = 7
check "une seule PR, depuis relais/<campagne>, vers main" bash -c 'python3 -c "import json,sys; l=json.load(open(sys.argv[1]))[\"Sacha37420/zzrelaisa\"]; assert len(l)==1 and l[0][\"head\"][\"ref\"]==\"relais/\"+sys.argv[2] and l[0][\"base\"]==\"main\"" "$1" "$2"' _ "$SVC/pr-crees.json" "$CID"
check "un seul push, du dernier vert, vers relais/<campagne>" bash -c '[[ $(wc -l < "$1") == 1 ]] && grep -qF ":refs/heads/relais/$2\"" "$1"' _ "$SVC/pushes.jsonl" "$CID"
TETE="$(GQ --git-dir="$RA" rev-parse "relais/$CID")"
check "branche poussée : PR #7 et #8 fusionnées, tâches 1 et 2, pas la 3 (remise au dernier vert)" bash -c '
GQ --git-dir="$1" merge-base --is-ancestor "$2" "$4" && GQ --git-dir="$1" merge-base --is-ancestor "$3" "$4" &&
f=$(GQ --git-dir="$1" ls-tree -r --name-only "$4") && grep -qx backend/tache-1.txt <<< "$f" && grep -qx backend/tache-2.txt <<< "$f" && ! grep -qx backend/tache-3.txt <<< "$f"' _ "$RA" "$NUIT_SHA" "$CONFLIT_SHA" "$TETE"
check "l'inventaire n'a rien laissé (commit défait), la spec n'est pas dans la branche" bash -c 'f=$(GQ --git-dir="$1" ls-tree -r --name-only "$2"); ! grep -q salete <<< "$f" && ! grep -q spec <<< "$f"' _ "$RA" "$TETE"
check "branche poussée verte : relais.txt ne dit pas ROUGE" bash -c '! GQ --git-dir="$1" show "$2:backend/relais.txt" | grep -q ROUGE' _ "$RA" "$TETE"
BODY="$(J "$SVC/pr-crees.json" "d['Sacha37420/zzrelaisa'][0]['body']")"
check "corps de PR (D3.6) : tâches faites / en échec / non commencées" bash -c 'grep -q "## Tâches faites" <<< "$1" && grep -q "Corriger la liste" <<< "$1" && grep -q "## Tâches en échec" <<< "$1" && grep -q "Tâche qui reste rouge" <<< "$1" && grep -q "## Tâches non commencées" <<< "$1"' _ "$BODY"
check "corps de PR : PR absorbées et consigne « merge commit (pas squash) »" bash -c 'grep -q "#7 Relecture" <<< "$1" && grep -q "#8 Autre" <<< "$1" && grep -qi "merge commit" <<< "$1" && grep -qi "pas _squash_" <<< "$1"' _ "$BODY"
check "corps de PR : tests, essai, déploiement automatique, marqueur relais" bash -c 'grep -q "backend=ok" <<< "$1" && grep -q "dev-relais" <<< "$1" && grep -q "déploiement automatique : activé" <<< "$1" && grep -qF "<!-- relais:$2 -->" <<< "$1"' _ "$BODY" "$CID"
check "titre : « [relais] Campagne zzrelaisa : 2 tâche(s), 2 PR absorbée(s) »" test "$(J "$SVC/pr-crees.json" "d['Sacha37420/zzrelaisa'][0]['title']")" = "[relais] Campagne zzrelaisa : 2 tâche(s), 2 PR absorbée(s)"
check "commentaire « Absorbée dans #N » sur #7 et #8, et sur elles seules" bash -c 'python3 -c "
import json,sys; l=[json.loads(x) for x in open(sys.argv[1])]; n=int(sys.argv[2])
a=[c[\"n\"] for c in l if c[\"body\"].startswith(\"Absorbée dans #%d\" % n)]
assert sorted(a)==[7,8] and len(l)==2, l" "$1" "$2"' _ "$SVC/commentaires.jsonl" "$(J "$SVC/pr-crees.json" "d['Sacha37420/zzrelaisa'][0]['number']")"
check "etat : pr_url, essai_url, tests renseignés ; mode n'est plus campagne" bash -c 'python3 -c "
import json,sys; d=json.load(open(sys.argv[1])); c=d[\"campagne\"]
assert c[\"pr_url\"].startswith(\"https://github.example/\") and c[\"essai_url\"] and c[\"tests\"] and d[\"mode\"]!=\"campagne\", (c, d[\"mode\"])" "$1"' _ "$ST/relais/etat.json"
check "suivi : la PR de campagne attend sa fusion (en_cours attente_fusion)" test "$(etat "(d['en_cours']['id'], d['en_cours']['etape'])")" = "('$CID', 'attente_fusion')"
check "D4 : PR de nuit #7/#8 et lot 2 marqués faits par la campagne" bash -c 'python3 -c "
import json,sys; f=json.load(open(sys.argv[1]))
assert all(f[k][\"statut\"]==\"campagne\" for k in (\"pr-zzrelaisa-7\",\"pr-zzrelaisa-8\",\"feuille-zzrelaisa-2\")), f" "$1"' _ "$ST/relais/orchestre/faits.json"
check "D4 : aucun élément ordinaire lancé pendant la campagne (zzrelaisb attend)" bash -c '! grep -q "zzrelaisb/workspace" "$1" && ! grep -q "/work/zzrelaisb" "$2"' _ "$SVC/appels.jsonl" "$SVC/claude-appels.jsonl"
python3 - "$SVC/claude-appels.jsonl" "$RELAIS/relais.py" > "$T/outils-camp.txt" 2>&1 <<'EOF'
import json, sys, importlib.util
spec = importlib.util.spec_from_file_location("r", sys.argv[2]); r = importlib.util.module_from_spec(spec); spec.loader.exec_module(r)
n = 0
for l in open(sys.argv[1]):
    a = json.loads(l)
    if not a.get("campagne"):
        continue
    n += 1
    c = a["claude"]; i, j = c.index("--allowedTools"), c.index("--disallowedTools")
    assert c[i + 1:j] == r.ALLOWED_TOOLS + ["Bash(git merge:*)"], c[i + 1:j]
    assert c[j + 1:] == r.DISALLOWED_TOOLS and not any("dangerously" in x for x in c + a["argv_docker"])
    assert a["argv_docker"][-1] == "ws-relais" and a["spec"] and a["prompt_donnees"], a
assert n == 7 and "Bash(git merge:*)" not in r.ALLOWED_TOOLS
print("OK")
EOF
check "D6 : sessions de campagne = ALLOWED_TOOLS + Bash(git merge:*), interdits inchangés, jamais dangerously" grep -qx OK "$T/outils-camp.txt"
[[ "$(tail -1 "$T/outils-camp.txt")" == OK ]] || sed 's/^/      /' "$T/outils-camp.txt"
check "git de la campagne dans le conteneur (coder, /work/zzrelaisa) : fetch, merge --no-ff, checkout -B, hooks neutralisés" bash -c 'python3 -c "
import json,sys; l=[json.loads(x) for x in open(sys.argv[1])]
assert all(x[\"u\"]==\"coder\" and x[\"w\"]==\"/work/zzrelaisa\" for x in l)
s=[\" \".join(x[\"cmd\"]) for x in l]
assert any(\"fetch -q origin\" in x for x in s) and any(\"merge --no-ff --no-edit\" in x for x in s) and any(\"checkout -q -f -B relais/campagne-\" in x for x in s)
assert all(\"core.hooksPath=/dev/null\" in x for x in s)" "$1"' _ "$SVC/git-ws.jsonl"
check "spécification effacée de la maison à la fin, espace fermé" bash -c '[[ ! -e "$1" ]] && grep -q "\"m\": \"DELETE\", \"p\": \"/moteur/projects/zzrelaisa/workspace\"" "$2"' _ "$WORK/relais/.home/.lab/campagne/spec.md" "$SVC/appels.jsonl"
check "relais.sh etat affiche la campagne" bash -c 'bash "$1" etat | grep -qF "campagne : $2 — finie"' _ "$RELAIS/relais.sh" "$CID"
check "journal sans jeton ni secret" bash -c '! grep -qE "$1|ghtok-relais|valeur-secrete-de-l-app" "$2"' _ "$CLAUDE_TOK" "$ST/relais/orchestre/journal.txt"
check "aucune commande docker imprévue" test ! -s "$SVC/inconnus.jsonl"
une_fois
check "après la campagne, l'élément ordinaire de zzrelaisb est traité" test "$(J "$SVC/pr-crees.json" "len(d.get('Sacha37420/zzrelaisb', []))" 2>/dev/null)" = 1

# ─────────────────────────────────────────────────────────────────────────────
section "campagne : conflit non résolu, plan vide"
reinit
pulls_a 7 8
camp_scen '{"fusion":"echoue","plan":[]}'
camp_simple 15
jusqu_au_bout
check "#7 absorbée, #8 en conflit (laissée ouverte), statut finie" test "$(etat "([(a['numero'], a['statut']) for a in d['campagne']['absorbees']], d['campagne']['statut'], d['campagne']['taches'])")" = "([(7, 'absorbee'), (8, 'conflit')], 'finie', [])"
check "aucune fusion laissée en cours dans le clone" test ! -e "$WORK/relais/zzrelaisa/.git/MERGE_HEAD"
check "2 sessions (fusion ratée, inventaire)" test "$(camp "['sessions']")" = 2
check "commentaire sur #7 seulement ; #8 citée « conflit non résolu » dans la PR" bash -c 'python3 -c "
import json,sys; l=[json.loads(x) for x in open(sys.argv[1])]; assert [c[\"n\"] for c in l]==[7], l
b=json.load(open(sys.argv[2]))[\"Sacha37420/zzrelaisa\"][0][\"body\"]; assert \"#8 Autre correction de views.py — conflit non résolu\" in b" "$1" "$2"' _ "$SVC/commentaires.jsonl" "$SVC/pr-crees.json"
check "branche poussée : #7 incluse, #8 non" bash -c 't=$(GQ --git-dir="$1" rev-parse "relais/$4"); GQ --git-dir="$1" merge-base --is-ancestor "$2" "$t" && ! GQ --git-dir="$1" merge-base --is-ancestor "$3" "$t"' _ "$RA" "$NUIT_SHA" "$CONFLIT_SHA" "$(camp "['id']")"

section "campagne : fusion rouge, correction rouge ⇒ PR écartées ; plan vide ⇒ rien_a_faire"
reinit
pulls_a 7 12
camp_scen '{"correction_fusion":"rouge","plan":[]}'
camp_simple 15
jusqu_au_bout
check "#7 et #12 écartées, statut rien_a_faire" test "$(etat "([(a['numero'], a['statut']) for a in d['campagne']['absorbees']], d['campagne']['statut'])")" = "([(7, 'ecartee'), (12, 'ecartee')], 'rien_a_faire')"
check "correction de fusion jouée (phase correction, sortie des tests fournie) : 2 sessions" bash -c '[[ $2 == 2 ]] && grep -q "\"phase\": \"correction\".*\"prompt_tests\": true" "$1"' _ "$SVC/claude-appels.jsonl" "$(camp "['sessions']")"
check "rien poussé, aucune PR, aucun commentaire" bash -c '[[ ! -f "$1" && ! -f "$2" && ! -f "$3" ]]' _ "$SVC/pushes.jsonl" "$SVC/pr-crees.json" "$SVC/commentaires.jsonl"
check "espace fermé" grep -q '"m": "DELETE", "p": "/moteur/projects/zzrelaisa/workspace"' "$SVC/appels.jsonl"

section "campagne : fusion rouge, correction verte ⇒ PR absorbées"
reinit
pulls_a 7 12
camp_scen '{"correction_fusion":"vert","plan":[]}'
camp_simple 15
jusqu_au_bout
check "#7 et #12 absorbées, PR ouverte" test "$(etat "([a['statut'] for a in d['campagne']['absorbees']], d['campagne']['statut'])")" = "(['absorbee', 'absorbee'], 'finie')"

# ─────────────────────────────────────────────────────────────────────────────
section "campagne : budget épuisé ⇒ finale avec ce qui est fait ; hors limite du jour et hors plage"
reinit
camp_scen '{"plan":[{"titre":"T1","origine":"autre","critere":"c"},{"titre":"T2","origine":"cahier","critere":"c"},{"titre":"T3","origine":"spec","critere":"c"},{"titre":"T4","origine":"pr:7","critere":"c"}]}'
camp_simple 3
export RELAIS_LIMITE_JOUR=0 RELAIS_PLAGE=00:00-00:00
jusqu_au_bout; rc=$?
export RELAIS_LIMITE_JOUR=50 RELAIS_PLAGE=00:00-24:00
check "limite du jour à 0 et hors plage : la campagne tourne quand même jusqu'au bout" test "$rc" = 0
check "3 sessions sur 3 : inventaire, T1, T2 ; T3 et T4 non commencées" test "$(etat "(d['campagne']['sessions'], [t['statut'] for t in d['campagne']['taches']], d['campagne']['statut'])")" = "(3, ['faite', 'faite', 'non_commencee', 'non_commencee'], 'finie')"
check "origine « spec » sans spécification ramenée à « autre » ; pr:7 et cahier gardés" test "$(etat "[t['origine'] for t in d['campagne']['taches']]")" = "['autre', 'cahier', 'autre', 'pr:7']"
check "les sessions de campagne ne comptent pas dans la limite du jour" test "$(etat "d['faits_aujourdhui']")" = 0
check "PR : T3 et T4 dans « non commencées », note « budget épuisé »" bash -c 'python3 -c "import json,sys; b=json.load(open(sys.argv[1]))[\"Sacha37420/zzrelaisa\"][0][\"body\"]; n=b.split(\"## Tâches non commencées\")[1].split(\"##\")[0]; assert \"T3\" in n and \"T4\" in n and \"budget épuisé\" in b" "$1"' _ "$SVC/pr-crees.json"

section "campagne : plan vide et aucune PR ⇒ rien_a_faire"
reinit
camp_scen '{"plan":[]}'
camp_simple 5
jusqu_au_bout
check "rien_a_faire, 1 session (inventaire), rien poussé, aucune PR" bash -c '[[ $1 == "(%rien_a_faire%, 1)" && ! -f "$2" && ! -f "$3" ]]' _ "$(etat "(d['campagne']['statut'], d['campagne']['sessions'])" | tr "'" %)" "$SVC/pushes.jsonl" "$SVC/pr-crees.json"

section "campagne : inventaire illisible ⇒ finale (ce qui est fusionné part quand même)"
reinit
pulls_a 7
camp_scen '{"inventaire":"illisible"}'
camp_simple 5
jusqu_au_bout
check "PR ouverte avec #7, note « inventaire sans plan lisible »" bash -c '[[ $1 == finie ]] && python3 -c "import json,sys; b=json.load(open(sys.argv[1]))[\"Sacha37420/zzrelaisa\"][0][\"body\"]; assert \"inventaire sans plan lisible\" in b" "$2"' _ "$(camp "['statut']")" "$SVC/pr-crees.json"

section "campagne : tâches « déjà faite », « impossible », « aucun commit »"
reinit
camp_scen '{"plan":[{"titre":"A","origine":"autre","critere":"c"},{"titre":"B","origine":"autre","critere":"c"},{"titre":"C","origine":"autre","critere":"c"},{"titre":"D","origine":"autre","critere":"c"}],"taches":{"1":"rien","2":"impossible","3":"aucun","4":"ok"}}'
camp_simple 10
jusqu_au_bout
check "faite (déjà faite), echec, echec, faite ; 5 sessions" test "$(etat "(d['campagne']['sessions'], [t['statut'] for t in d['campagne']['taches']])")" = "(5, ['faite', 'echec', 'echec', 'faite'])"

# ─────────────────────────────────────────────────────────────────────────────
section "campagne : « terminer » entre deux tâches"
reinit
camp_scen '{"plan":[{"titre":"A","origine":"autre","critere":"c"},{"titre":"B","origine":"autre","critere":"c"},{"titre":"C","origine":"autre","critere":"c"}]}'
camp_simple 10
une_fois; une_fois; une_fois; une_fois        # préparation, fusion, inventaire, tâche 1
check "après 4 pas : tâche 1 faite, statut travail" test "$(etat "(d['campagne']['statut'], [t['statut'] for t in d['campagne']['taches']])")" = "('travail', ['faite', 'a_faire', 'a_faire'])"
camp_arret terminer
une_fois
check "arret.json lu et supprimé ; arret_demande terminer ; tâches 2 et 3 non commencées ; phase finale" bash -c '[[ ! -e "$1" && $2 == "(%terminer%, %finale%, [%faite%, %non_commencee%, %non_commencee%])" ]]' _ "$CD/arret.json" "$(etat "(d['campagne']['arret_demande'], d['campagne']['statut'], [t['statut'] for t in d['campagne']['taches']])" | tr "'" %)"
jusqu_au_bout
check "PR unique avec ce qui est fait (statut finie, 2 sessions, un push)" bash -c '[[ $1 == "(%finie%, 2)" && $(wc -l < "$2") == 1 && ! -e "$3" ]]' _ "$(etat "(d['campagne']['statut'], d['campagne']['sessions'])" | tr "'" %)" "$SVC/pushes.jsonl" "$CD/arret.json"

section "campagne : « terminer » pendant une session (elle va à son terme)"
reinit
camp_scen '{"plan":[{"titre":"A","origine":"autre","critere":"c"},{"titre":"B","origine":"autre","critere":"c"}],"taches":{"1":"lent3"}}'
camp_simple 10
bash "$RELAIS/relais.sh" tourner > "$T/demon.txt" 2>&1 & DPID=$!
for _ in $(seq 1 100); do grep -q '"tache": "1"' "$SVC/claude-appels.jsonl" 2>/dev/null && break; sleep 0.2; done
camp_arret terminer
VU=""
for _ in $(seq 1 30); do VU="$(etat "(d['campagne']['arret_demande'], d['campagne']['taches'][0]['statut'])" 2>/dev/null)"; [[ "$VU" == "('terminer', 'en_cours')" ]] && break; sleep 0.2; done
check "arrêt « terminer » pris en compte pendant la session (tâche 1 encore en cours)" test "$VU" = "('terminer', 'en_cours')"
for _ in $(seq 1 150); do camp_term && break; sleep 0.2; done
kill "$DPID"; wait "$DPID" 2>/dev/null; DPID=""
check "la session est allée à son terme : tâche 1 faite, tâche 2 non commencée, PR" test "$(etat "(d['campagne']['statut'], [t['statut'] for t in d['campagne']['taches']])")" = "('finie', ['faite', 'non_commencee'])"

section "campagne : « annuler » pendant une session — tuée en moins de 10 s, rien poussé"
reinit
camp_scen '{"plan":[{"titre":"A","origine":"autre","critere":"c"}],"taches":{"1":"lent"}}'
camp_simple 10 "$SPEC"
bash "$RELAIS/relais.sh" tourner > "$T/demon.txt" 2>&1 & DPID=$!
for _ in $(seq 1 100); do [[ -s "$SVC/claude-pid" ]] && break; sleep 0.2; done
CPID="$(cut -d' ' -f1 "$SVC/claude-pid" 2>/dev/null)"
check "session lancée" kill -0 "${CPID:-999999}"
T0="$(date +%s.%N)"; camp_arret annuler
for _ in $(seq 1 100); do kill -0 "${CPID:-999999}" 2>/dev/null || break; sleep 0.1; done
DT="$(python3 -c "import time,sys; print(round(time.time()-float(sys.argv[1]),1))" "$T0")"
check "processus de la session tué en ${DT} s (< 10 s)" bash -c '! kill -0 "$1" 2>/dev/null && python3 -c "import sys; assert float(sys.argv[1]) < 10" "$2"' _ "${CPID:-999999}" "$DT"
for _ in $(seq 1 50); do camp_term && break; sleep 0.2; done
kill "$DPID"; wait "$DPID" 2>/dev/null; DPID=""; rm -f -- "${SVC:?}/claude-pid"
check "statut annulee, arret_demande annuler, tâche non commencée" test "$(etat "(d['campagne']['statut'], d['campagne']['arret_demande'], d['campagne']['taches'][0]['statut'])")" = "('annulee', 'annuler', 'non_commencee')"
check "rien poussé, aucune PR, arret.json supprimé" bash -c '[[ ! -f "$1" && ! -f "$2" && ! -e "$3" ]]' _ "$SVC/pushes.jsonl" "$SVC/pr-crees.json" "$CD/arret.json"
check "espace fermé, spécification effacée" bash -c 'grep -q "\"m\": \"DELETE\", \"p\": \"/moteur/projects/zzrelaisa/workspace\"" "$1" && [[ ! -e "$2" ]]' _ "$SVC/appels.jsonl" "$WORK/relais/.home/.lab/campagne/spec.md"
check "etat.json conforme à I2 après annulation" i2

section "campagne : suspension du relais pendant une session"
reinit
camp_scen '{"plan":[{"titre":"A","origine":"autre","critere":"c"}],"taches":{"1":"lent"}}'
camp_simple 10
bash "$RELAIS/relais.sh" tourner > "$T/demon.txt" 2>&1 & DPID=$!
for _ in $(seq 1 100); do [[ -s "$SVC/claude-pid" ]] && break; sleep 0.2; done
CPID="$(cut -d' ' -f1 "$SVC/claude-pid" 2>/dev/null)"
T0="$(date +%s.%N)"
printf '{"by": "sacha", "at": "2026-12-06T12:00:00Z", "reason": "essai campagne"}\n' > "$ST/relais/suspendu"
for _ in $(seq 1 100); do kill -0 "${CPID:-999999}" 2>/dev/null || break; sleep 0.1; done
check "session tuée" bash -c '! kill -0 "$1" 2>/dev/null' _ "${CPID:-999999}"
for _ in $(seq 1 50); do camp_term && break; sleep 0.2; done
sleep 2
kill "$DPID"; wait "$DPID" 2>/dev/null; DPID=""; rm -f -- "${SVC:?}/claude-pid"
check "statut annulee, raison « suspension »" test "$(etat "(d['campagne']['statut'], 'suspension' in d['campagne']['raison'])")" = "('annulee', True)"
check "rien poussé, aucune PR, aucun appel au moteur après la suspension" bash -c '[[ ! -f "$1" && ! -f "$2" ]] && python3 -c "
import json,sys; t0=float(sys.argv[2]); l=[json.loads(x) for x in open(sys.argv[1])]
assert not [x for x in l if x[\"p\"].startswith(\"/moteur\") and x[\"t\"] > t0 + 0.5]" "$3" "$4"' _ "$SVC/pushes.jsonl" "$SVC/pr-crees.json" "$SVC/appels.jsonl" "$T0"
rm -f -- "${ST:?}/relais/suspendu"

# ─────────────────────────────────────────────────────────────────────────────
section "campagne : interruptions (limite d'usage, session du propriétaire) puis reprise au même point"
reinit
camp_scen '{"plan":[{"titre":"A","origine":"autre","critere":"c"}],"taches":{"1":"limite"}}'
camp_simple 10
une_fois; une_fois; une_fois; une_fois        # préparation, fusion, inventaire, tâche 1 (limite)
check "limite d'usage : tâche 1 remise à faire, campagne non terminale, session comptée (2)" test "$(etat "(d['campagne']['statut'], d['campagne']['terminal'], d['campagne']['taches'][0]['statut'], d['campagne']['sessions'])")" = "('travail', False, 'a_faire', 2)"
check "journal : campagne interrompue (limite d'usage)" journal "interrompue : limite d'usage"
mkdir -p "$T/claude-sacha/-home-sacha-dev"; echo '{}' > "$T/claude-sacha/-home-sacha-dev/s.jsonl"
N1="$(camp_appels)"
une_fois
check "session du propriétaire active : mode pause, aucun pas (aucune session)" bash -c '[[ $1 == "(%pause%, True)" && $2 == $3 ]]' _ "$(etat "(d['mode'], 'propriétaire' in d['raison_mode'])" | tr "'" %)" "$N1" "$(camp_appels)"
touch -d '-20 min' "$T/claude-sacha/-home-sacha-dev/s.jsonl"
camp_scen '{"plan":[{"titre":"A","origine":"autre","critere":"c"}],"taches":{"1":"ok"}}'
jusqu_au_bout
check "reprise : tâche 1 faite, PR ouverte, 3 sessions" test "$(etat "(d['campagne']['statut'], d['campagne']['taches'][0]['statut'], d['campagne']['sessions'])")" = "('finie', 'faite', 3)"

section "campagne : délégation retirée, jeton Claude refusé ⇒ echec"
reinit
camp_scen '{"plan":[]}'
camp_simple 10
une_fois
projets "[$PB]"
une_fois
check "délégation retirée : statut echec, raison « délégation retirée »" test "$(etat "(d['campagne']['statut'], d['campagne']['raison'])")" = "('echec', 'délégation retirée')"
reinit
camp_scen '{"plan":[{"titre":"A","origine":"autre","critere":"c"}],"taches":{"1":"authko"}}'
camp_simple 10
jusqu_au_bout
check "jeton Claude refusé : statut echec, mode auth, rien poussé" bash -c '[[ $1 == "(%echec%, %auth%)" && ! -f "$2" ]]' _ "$(etat "(d['campagne']['statut'], d['mode'])" | tr "'" %)" "$SVC/pushes.jsonl"

# ─────────────────────────────────────────────────────────────────────────────
section "campagne : demandes et arrêts invalides (I3 revalidé)"
reinit
refuse_demande() {  # refuse_demande <libellé> <json> <motif du journal>
  camp_demande "$2"; une_fois
  if [[ ! -e "$CD/demande.json" ]] && [[ "$(etat "d['campagne']")" == None ]] && grep -qF "$3" "$ST/relais/orchestre/journal.txt" \
     && ! grep -q workspace "$SVC/appels.jsonl" 2>/dev/null; then ok "demande refusée et supprimée, journal : $1"; else ko "demande refusée et supprimée, journal : $1"; fi
}
D0='"v":1,"by":"sacha","at":"2026-12-06T18:00:00Z"'
refuse_demande "app non déléguée" "{$D0,\"app\":\"zzautre\",\"budget\":5,\"spec\":null}" "n'est pas délégué au relais"
refuse_demande "budget 0" "{$D0,\"app\":\"zzrelaisa\",\"budget\":0,\"spec\":null}" "budget hors de 1..40"
refuse_demande "budget 41" "{$D0,\"app\":\"zzrelaisa\",\"budget\":41,\"spec\":null}" "budget hors de 1..40"
refuse_demande "budget chaîne" "{$D0,\"app\":\"zzrelaisa\",\"budget\":\"5\",\"spec\":null}" "budget hors de 1..40"
refuse_demande "budget booléen" "{$D0,\"app\":\"zzrelaisa\",\"budget\":true,\"spec\":null}" "budget hors de 1..40"
refuse_demande "clé en trop" "{$D0,\"app\":\"zzrelaisa\",\"budget\":5,\"spec\":null,\"x\":1}" "clés manquantes ou inattendues"
refuse_demande "app mal formée" "{$D0,\"app\":\"../x\",\"budget\":5,\"spec\":null}" "nom d'app invalide"
refuse_demande "spécification sans lots_md" "{$D0,\"app\":\"zzrelaisa\",\"budget\":5,\"spec\":{\"spec_id\":\"1\",\"fingerprint\":\"f\",\"title\":\"t\",\"cahier_des_charges_md\":\"c\"}}" "spécification mal formée"
refuse_demande "spécification trop grande (> 512 Kio)" "$(python3 -c 'import json; print(json.dumps({"v":1,"by":"sacha","at":"2026-12-06T18:00:00Z","app":"zzrelaisa","budget":5,"spec":{"spec_id":"1","fingerprint":"f","title":"t","cahier_des_charges_md":"é"*200000,"lots_md":"x"*200000}}))')" "trop grande"
refuse_demande "JSON illisible" '{"v":1,' "objet JSON attendu"
camp_arret annuler; une_fois
check "arret.json sans campagne : supprimé, journal" bash -c '[[ ! -e "$1" ]] && grep -q "aucune campagne en cours" "$2"' _ "$CD/arret.json" "$ST/relais/orchestre/journal.txt"
camp_scen '{"plan":[]}'; camp_simple 5; une_fois
printf '{"v":1,"mode":"tout-casser","by":"sacha","at":"x"}' > "$CD/arret.json"; une_fois
check "arret.json invalide pendant une campagne : supprimé, journal, campagne poursuivie" bash -c '[[ ! -e "$1" && $3 == None ]] && grep -q "arret.json invalide" "$2"' _ "$CD/arret.json" "$ST/relais/orchestre/journal.txt" "$(camp "['arret_demande']")"
camp_simple 5; une_fois
check "seconde demande pendant une campagne : laissée en attente (pas prise)" test -e "$CD/demande.json"
jusqu_au_bout; une_fois
check "… puis prise une fois la première terminée" bash -c '[[ ! -e "$1" && $2 == False ]]' _ "$CD/demande.json" "$(camp "['terminal']")"

section "campagne : tailles bornées dans etat.json (I2)"
reinit
python3 - "$SVC/scenario-campagne.json" <<'EOF'
import json, sys
json.dump({"plan": [{"titre": f"Tâche {i} " + "x" * 300, "origine": "autre", "critere": "c"} for i in range(45)]}, open(sys.argv[1], "w"))
EOF
camp_simple 1
jusqu_au_bout
check "plan de 45 tâches ⇒ 40 publiées, titres ≤ 160, toutes non commencées (budget 1)" test "$(etat "(len(d['campagne']['taches']), max(len(t['titre']) for t in d['campagne']['taches']), sorted({t['statut'] for t in d['campagne']['taches']}), d['campagne']['statut'])")" = "(40, 160, ['non_commencee'], 'rien_a_faire')"
check "etat.json conforme à I2 (tailles)" i2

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
