#!/usr/bin/env bash
# Banc du runner, avec SON docker-compose.yml, sous d'autres noms (zz-runner-essai*) :
# ne touche ni lab-runner en service, ni sso-net, ni une app. ~1 min une fois l'image construite.
#
#   bash runner/tests/run.sh                          faux lab (tests/faux-lab.js)
#   LAB_ROOT=/home/sacha/dev bash runner/tests/run.sh --reel app1 app2…
#       le même runner contre les vraies apps : il se branche sur sso-net (sous son nom d'essai),
#       lit les mots de passe des comptes e2e dans LAB_ROOT, et ne fait que s'y connecter.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
export RUNNER_PREFIX=zz-runner-essai RUNNER_SSO_NET=zz-runner-essai-sso RUNNER_BANC=1 HOST_DEV_ROOT="$ROOT"
REEL=false; [[ "${1:-}" == --reel ]] && { REEL=true; shift; RUNNER_SSO_NET=sso-lab_sso-net; RUNNER_BANC=""; : "${LAB_ROOT:?LAB_ROOT requis avec --reel}"; }
C=(docker compose -p "$RUNNER_PREFIX" -f "$ROOT/runner/docker-compose.yml")
R="$RUNNER_PREFIX"; TMP="$(mktemp -d)"; ECHECS=0
fin() {
  "${C[@]}" down -t 1 > /dev/null 2>&1
  $REEL || { docker rm -f "$R-faux" > /dev/null 2>&1; docker network rm "$RUNNER_SSO_NET" > /dev/null 2>&1; }
  rm -rf "$TMP"
}
trap fin EXIT
ok() { echo "  ✓ $1"; }
ko() { echo "  ✗ $1"; ECHECS=$((ECHECS + 1)); }
egal() { [[ "$2" == "$3" ]] && ok "$1" || ko "$1 — attendu « $3 », obtenu « ${2:0:300} »"; }
refuse() { local t="$1"; shift; if "$@" > /dev/null 2>&1; then ko "$t"; else ok "$t"; fi; }
dans() { docker exec "$R" "$@"; }
# Depuis le conteneur du navigateur : 0 si la connexion TCP s'ouvre.
joint() { dans timeout 4 node -e 'const s=require("net").connect(+process.argv[2],process.argv[1]);s.on("connect",()=>process.exit(0));s.on("error",()=>process.exit(1))' "$1" "$2"; }
# Comme le moteur : par sso-net, donc par le relais.
appel() {
  if $REEL; then docker exec -i "$R-relay" curl -s --max-time 170 -w '\n%{http_code}' "$@"
  else docker exec -i "$R-faux" curl -s --max-time 170 -w '\n%{http_code}' "$@"; fi
}
demande() { printf '{"app":"%s","path":"/%s","domain":"faux.lab.test","member_password":"mdp-membre","outsider_password":"mdp-dehors"}' "$1" "$1"; }

if ! $REEL; then
  docker network create "$RUNNER_SSO_NET" > /dev/null || exit 2
fi
"${C[@]}" up -d --build > "$TMP/up.log" 2>&1 || { tail -30 "$TMP/up.log"; exit 2; }
if ! $REEL; then
  openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=faux.lab.test -keyout "$TMP/key.pem" -out "$TMP/cert.pem" 2> /dev/null
  cp "$HERE/faux-lab.js" "$TMP/faux-lab.cjs"; chmod 755 "$TMP"; chmod 644 "$TMP"/*
  docker run -d --name "$R-faux" --network "$RUNNER_SSO_NET" --network-alias caddy --network-alias keycloak \
    -v "$TMP:/faux:ro" --entrypoint node "$R:local" /faux/faux-lab.cjs > /dev/null || exit 2
fi
for _ in $(seq 1 40); do dans curl -sf http://localhost:4300/healthz > /dev/null 2>&1 && break; sleep 0.5; done

if $REEL; then
  for app in "$@"; do
    # runner_request.py lit la racine où il se trouve : on joue sa copie depuis LAB_ROOT.
    mkdir -p "$TMP/$app/scripts/lib"; cp "$ROOT/scripts/lib/runner_request.py" "$TMP/$app/scripts/lib/"
    for d in .env sso-lab deploiement storage oauth-hub lab-admin app-builder; do ln -sfn "$LAB_ROOT/$d" "$TMP/$app/$d"; done
    t=$SECONDS
    r="$(python3 "$TMP/$app/scripts/lib/runner_request.py" "$app" | appel -X POST --data-binary @- "http://$R:4300/run")"
    egal "$app : 3 cas réussis ($((SECONDS - t)) s)" "$(head -n -1 <<< "$r" | jq -r 'if type=="array" then ([.[].status]|join(",")) else .error end' 2>&1)" "PASSED,PASSED,PASSED"
    head -n -1 <<< "$r" | jq -r '.[]? | select(.status!="PASSED") | "      " + .title + " : " + .message[:400]' 2> /dev/null
  done
  echo; [[ $ECHECS -eq 0 ]] && echo "Tout est vert." || echo "$ECHECS échec(s)."
  exit $((ECHECS > 0))
fi

echo "── Ce que voit le conteneur du navigateur"
egal "il ne tourne pas en root" "$(dans id -un)" pwuser
refuse "aucun dépôt monté (/mnt/dev)" dans test -e /mnt/dev
egal "un seul montage de l'hôte, le dossier e2e/ du gabarit" "$(docker inspect -f '{{range .Mounts}}{{.Source}} {{end}}' "$R")" "$ROOT/_templates/django-angular/frontend/e2e "
egal "aucun mot de passe dans son environnement" "$(docker inspect -f '{{json .Config.Env}}' "$R" | grep -ciE 'password|secret|token')" 0
refuse "code non modifiable" dans sh -c 'echo x >> /app/server.js'
egal "aucune capacité" "$(dans sh -c 'grep CapBnd /proc/1/status | tr -dc 0-9a-f | tail -c 16')" 0000000000000000
refuse "Internet injoignable" joint 1.1.1.1 443
refuse "Keycloak injoignable par son nom" joint keycloak 8080
refuse "voisin de sso-net injoignable par son adresse" joint "$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$R-faux")" 8080
GW="$(docker network inspect "$R-net" -f '{{range .IPAM.Config}}{{.Subnet}}{{end}}' | sed 's/\.0\/.*/.1/')"
refuse "l'hôte injoignable par le pont ($GW:22)" joint "$GW" 22
refuse "l'hôte injoignable par son adresse" joint "$(hostname -I | cut -d' ' -f1)" 22
if joint relais 8443; then ok "le relais vers Caddy répond (le contrôle sait dire oui)"; else ko "relais injoignable"; fi

echo "── L'API"
egal "healthz par le relais" "$(appel "http://$R:4300/healthz")" $'{"ok":true,"busy":false}\n200'
for cas in '{}' '[]' 'x' '{"app":"../x"}' "$(demande saine | sed 's#"/saine"#"/../auth"#')" "$(demande saine | sed 's/faux.lab.test/a.b,MAP * evil/')" "$(demande saine | sed 's/mdp-membre//')"; do
  egal "400 pour ${cas:0:60}" "$(appel -X POST -d "$cas" "http://$R:4300/run" | tail -1)" 400
done

echo "── Les verdicts (vrai navigateur)"
for app in saine laxiste piege piege-url; do demande "$app" | appel -X POST --data-binary @- "http://$R:4300/run" > "$TMP/$app.json" & 
  [[ $app == saine ]] && { sleep 1.5; egal "409 pendant un run" "$(demande saine | appel -X POST --data-binary @- "http://$R:4300/run" | tail -1)" 409; }
  wait $!; done
statuts() { head -n -1 "$TMP/$1.json" | jq -r 'if type=="array" then ([.[].status]|join(",")) else .error end' 2>&1; }
egal "app saine : trois réussites" "$(statuts saine)" PASSED,PASSED,PASSED
[[ "$(statuts laxiste)" == PASSED,FAILED,* ]] && ok "app laxiste : le refus attendu échoue" || ko "app laxiste : $(statuts laxiste)"
for p in piege piege-url; do
  [[ "$(statuts "$p")" == FAILED,* && "$(cat "$TMP/$p.json")" == *"non servi par Keycloak"* ]] && ok "$p : reconnu, test en échec" || ko "$p : $(cat "$TMP/$p.json" | head -c 400)"
done
egal "aucun mot de passe reçu par les pièges" "$(docker exec "$R-faux" curl -s http://localhost:8080/vols)" "[]"
egal "aucun mot de passe dans les réponses" "$(cat "$TMP"/*.json | grep -c 'mdp-')" 0
egal "rien ne reste après les runs" "$(dans sh -c 'ls -d /tmp/lab-runner-* 2>/dev/null | wc -l; ps -eo stat,args | grep -c "[c]hrom"' | tr '\n' ' ')" "0 0 "

echo; [[ $ECHECS -eq 0 ]] && echo "Tout est vert." || echo "$ECHECS échec(s)."
exit $((ECHECS > 0))
