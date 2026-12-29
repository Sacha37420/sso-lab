#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# scripts/tests/essai-infra/run.sh — l'essai AVEC son infra, monté pour de vrai (chantier « essai-infra ») :
# compte de service, storage jetable, parcours connectés, cloisonnement du navigateur, nettoyage.
#
#   bash scripts/tests/essai-infra/run.sh            tout, puis tout retirer (≈ 4 min : Keycloak met ≈ 2 min)
#   bash scripts/tests/essai-infra/run.sh --garder   garde Keycloak, l'annuaire, Caddy et la base pour rejouer
#   bash scripts/tests/essai-infra/run.sh --reel <dossier d'une app> [script.py]
#                  une VRAIE app (son HEAD) sur la même infra, `.env` factice : essai, scénario du gabarit (ou
#                  les siens), puis script.py joué dans son backend par `manage.py shell` ; garde l'infra
#   bash scripts/tests/essai-infra/run.sh --retirer  ne fait que retirer ce qui reste
#
# NE TOUCHE À RIEN DU LAB : racine jetable ; Keycloak, OpenLDAP, PostgreSQL et Caddy à lui (zz-ei-*) ; uid
# zzinfra ; `docker` doublé (./docker) pour que rien ne rejoigne les réseaux ni le Caddy en service.
# Images attendues : keycloak 26.8.1, openldap, caddy-docker-proxy, postgres, storage-backend. L'image du
# navigateur est construite sous un autre nom (zz-ei-runner). Code : 0 = tout passe ; 1 = un échec.
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; REAL="$(cd "$HERE/../../.." && pwd)"
U=zzinfra; N="dev-$U"
infra_rm() { docker rm -fv zz-ei-kc zz-ei-ldap zz-ei-caddy zz-ei-pg > /dev/null 2>&1; docker network rm zz-ei-dev zz-ei-sso > /dev/null 2>&1; }
essai_rm() { local x
  x="$(docker ps -aq --filter "label=com.docker.compose.project=$N")"; [[ -z "$x" ]] || docker rm -fv $x > /dev/null 2>&1
  x="$(docker volume ls -q --filter "label=com.docker.compose.project=$N")"; [[ -z "$x" ]] || docker volume rm $x > /dev/null 2>&1
  docker rm -f "$N-parcours" "$N-parcours-relais" > /dev/null 2>&1; docker network rm "$N-parcours" > /dev/null 2>&1
  docker image rm "$N-backend" "$N-frontend" > /dev/null 2>&1; }
[[ "${1:-}" == --retirer ]] && { essai_rm; infra_rm; exit 0; }
KEEP=0; [[ "${1:-}" == --garder || "${1:-}" == --reel ]] && KEEP=1
APP=mon-app; REEL=""; REELPY="${3:-}"; PREFIXE=mon-app-bien-; [[ "${1:-}" == --reel ]] && { REEL="$(cd "$2" && pwd)" || exit 1; APP="$(basename "$REEL")"; PREFIXE="$APP-"; }
T="$(mktemp -d)"
trap 'essai_rm; [[ $KEEP == 1 ]] || infra_rm; chmod -R u+rwX "$T"; rm -rf "$T"' EXIT
PASS=0; FAIL=0
check() { if eval "$2"; then PASS=$((PASS + 1)); echo "  ok   $1"; else FAIL=$((FAIL + 1)); echo "  ÉCHEC $1${3:+ — $3}"; fi; }

echo "── infra du banc"
docker build -q -t zz-ei-runner:local "$REAL/runner" > /dev/null || exit 1
if ! docker inspect zz-ei-kc > /dev/null 2>&1; then
  docker network create zz-ei-dev > /dev/null; docker network create zz-ei-sso > /dev/null
  docker run -d --name zz-ei-pg --network zz-ei-dev --network-alias postgres -e POSTGRES_USER=devuser -e POSTGRES_PASSWORD=adm -e POSTGRES_DB=postgres postgres:16-alpine > /dev/null
  docker run -d --name zz-ei-ldap --network zz-ei-sso -e LDAP_DOMAIN=ssolab.local -e LDAP_ADMIN_PASSWORD=adm -e LDAP_TLS=false osixia/openldap:1.5.0 > /dev/null
  docker run -d --name zz-ei-kc --network zz-ei-sso -m 1500m -p 127.0.0.1:18080:8080 -e KC_BOOTSTRAP_ADMIN_USERNAME=admin -e KC_BOOTSTRAP_ADMIN_PASSWORD=adm \
    -e KC_HOSTNAME=https://essai.test/auth -e KC_HOSTNAME_BACKCHANNEL_DYNAMIC=true -e KC_PROXY_HEADERS=xforwarded -e KC_HTTP_ENABLED=true quay.io/keycloak/keycloak:26.8.1 start-dev > /dev/null
  docker create --name zz-ei-caddy --network zz-ei-sso --network-alias essai.test --network-alias caddy -v /var/run/docker.sock:/var/run/docker.sock:ro \
    -e CADDY_DOCKER_LABEL_PREFIX=zzcaddy -e CADDY_INGRESS_NETWORKS=zz-ei-sso -e CADDY_DOCKER_CADDYFILE_PATH=/Caddyfile -e CADDY_DOCKER_POLLING_INTERVAL=2s \
    lucaslorentz/caddy-docker-proxy:ci-alpine > /dev/null
  printf '{\n  local_certs\n  skip_install_trust\n}\nessai.test {\n  handle_path /auth/* {\n    reverse_proxy zz-ei-kc:8080\n  }\n}\n' > "$T/Caddyfile"
  docker cp -q "$T/Caddyfile" zz-ei-caddy:/Caddyfile; docker network connect --alias essai.test zz-ei-dev zz-ei-caddy; docker start zz-ei-caddy > /dev/null
  python3 "$HERE/realm.py" || exit 1
fi
for _ in $(seq 30); do docker cp -q zz-ei-caddy:/data/caddy/pki/authorities/local/root.crt "$T/ca.crt" 2> /dev/null && break; sleep 1; done
chmod 644 "$T/ca.crt"   # lu par des conteneurs sans capacité
docker exec zz-ei-pg psql -qU devuser -d postgres -c "CREATE ROLE dev_$U LOGIN PASSWORD 'motdepasse'" -c "CREATE DATABASE dev_$U OWNER dev_$U" > /dev/null 2>&1

# ── Racine jetable ────────────────────────────────────────────────────────────
PORTS=$APP:18000:14000; [[ -z "$REEL" ]] || PORTS="$(grep -oE '127.0.0.1\}:[0-9]+' "$REEL/docker-compose.yml" | cut -d: -f2 | paste -sd: | sed "s/^/$APP:/")"
R="$T/lab"; W="$T/work/$U/$APP"; S="$R/deploiement/$APP"
mkdir -p "$S" "$W" "$R/sso-lab" "$R/infra" "$R/storage" "$R/runner" "$T/state" "$T/bin"
cp -r "$REAL/scripts" "$R/scripts"
mkdir -p "$R/_templates/django-angular/frontend/e2e"; cp -r "$REAL/_templates/django-angular/frontend/e2e/parcours" "$R/_templates/django-angular/frontend/e2e/"; cp "$REAL/runner/seccomp.json" "$R/runner/"; cp "$HERE/docker" "$T/bin/docker"
if [[ -n "$REEL" ]]; then git -C "$REEL" archive HEAD | tar -x -C "$W"
  [[ -d "$W/frontend/e2e/parcours" ]] || cp -r "$REAL/_templates/django-angular/frontend/e2e/parcours" "$W/frontend/e2e/"
else cp -r "$HERE/app/." "$W/"; rm "$W/hostile.spec.ts"; fi
printf 'DOMAIN=essai.test\nLAB_SUPERUSER=zzsuper\nLAB_STATE_DIR=%s\nLAB_WORK_DIR=%s\n' "$T/state" "$T/work" > "$R/.env"
printf 'KEYCLOAK_ADMIN=admin\nKEYCLOAK_ADMIN_PASSWORD=adm\nPORT_KEYCLOAK=18080\nKEYCLOAK_HOSTNAME_URL=https://essai.test/auth\nDOMAIN=essai.test\nLDAP_ADMIN_PASSWORD=adm\nLDAP_DOMAIN=ssolab.local\n' > "$R/sso-lab/.env"
echo POSTGRES_USER=devuser > "$R/infra/.env"
echo "$APP:$(cut -d: -f2- <<< "$PORTS")" > "$R/.ports"; echo "$APP:$U" > "$R/.owners"
echo "services: {backend: {build: .}}" > "$R/storage/docker-compose.yml"
printf 'KEYCLOAK_TRUSTED_CLIENTS=storage,%s\nKEYCLOAK_SERVICE_WRITE_PREFIXES=%s-admin:%s,conciergerie-admin:conciergerie-bien-\n' $APP $APP $PREFIXE > "$R/storage/.env"
echo "$APP:developers" > "$R/scripts/storage-shares.conf"
echo "--public --port 14000 --caddy-path $APP --require-group developers,amis" > "$S/.keycloak-client-opts"
: > "$S/.keycloak-service-account-roles"; cp "$W/docker-compose.yml" "$S/"
cat > "$S/.env" <<EOF
DB_HOST=postgres
DB_NAME=dev_$U
DB_USER=dev_$U
DB_PASSWORD=motdepasse
DB_SCHEMA=${APP//-/_}
SECRET_KEY=banc-$RANDOM$RANDOM$RANDOM$RANDOM$RANDOM$RANDOM$RANDOM$RANDOM$RANDOM
VAULT_ENCRYPTION_KEY=$(head -c 32 /dev/urandom | base64 | tr "+/" "-_")
DOMAIN=essai.test
KEYCLOAK_CLIENT_ID=$APP
KEYCLOAK_ADMIN_CLIENT_ID=$APP-admin
KEYCLOAK_ADMIN_CLIENT_SECRET=SENTINELLE_COMPTE_DE_SERVICE_REEL
LAB_AI_SERVICE_CLIENT_ID=$APP-admin
LAB_AI_SERVICE_CLIENT_SECRET=SENTINELLE_COMPTE_DE_SERVICE_REEL
EOF
( cd "$W" && git init -q -b main && git add -A && git -c user.name=t -c user.email=t@t commit -qm init )
ENVV=(env -i "PATH=$T/bin:$PATH" "HOME=$T" PG_CONTAINER=zz-ei-pg LAB_LOCK_TIMEOUT=30 LAB_PREVIEW_RUNNER_IMAGE=zz-ei-runner:local LAB_PREVIEW_SSO_NET=zz-ei-sso LAB_PREVIEW_BANC=1)
lab() { OUT="$("${ENVV[@]}" bash "$R/scripts/lab-lock.sh" bash "$R/scripts/$@" 2>&1)"; RC=$?; RES="$(tail -1 <<< "$OUT" | sed -n 's/^RESULTAT=//p')"; }
kc() { python3 - "$1" <<'EOF'
import json, sys, urllib.parse, urllib.request
B = "http://localhost:18080"
t = json.load(urllib.request.urlopen(B + "/realms/master/protocol/openid-connect/token", urllib.parse.urlencode({"grant_type": "password", "client_id": "admin-cli", "username": "admin", "password": "adm"}).encode()))["access_token"]
print(json.dumps(json.load(urllib.request.urlopen(urllib.request.Request(B + "/admin/realms/ssolab" + sys.argv[1], headers={"Authorization": "Bearer " + t})))))
EOF
}
annuaire() { docker exec zz-ei-ldap ldapsearch -x -LLL -D cn=admin,dc=ssolab,dc=local -w adm -b dc=ssolab,dc=local dn | sort | sha256sum; }
# Comme le vrai realm : sans ce scope, keycloak-js 22 boucle à la connexion.
"${ENVV[@]}" bash "$R/scripts/keycloak-nonce-compat.sh" > "$T/nonce.log" 2>&1 || { tail -5 "$T/nonce.log"; exit 1; }
if [[ "$(kc "/clients?clientId=autre-app")" == "[]" ]]; then
  "${ENVV[@]}" bash "$R/scripts/create-app-client.sh" autre-app --public --no-env --no-wan --no-rotate --caddy-path autre-app --require-group developers --pkce < /dev/null > "$T/autre.log" 2>&1 || { tail -5 "$T/autre.log"; exit 1; }
fi
LDAP0="$(annuaire)"

if [[ -n "$REEL" ]]; then
  echo "── $APP, $(git -C "$REEL" log -1 --format=%h)"
  lab app-preview.sh up $U "$APP"; check "essai en service" '[[ $RC == 0 ]]' "$(tail -25 <<< "$OUT")"
  docker ps --filter "label=com.docker.compose.project=$N" --format '  {{.Names}} {{.Status}}'
  lab app-preview-e2e.sh $U "$APP"; check "parcours réussis" '[[ $RC == 0 ]]' "$OUT"; grep -E '^  [✓✗]' <<< "$OUT"
  [[ -z "$REELPY" ]] || check "script joué dans le backend" 'docker exec -i $N-backend python manage.py shell < "$REELPY"'
  lab app-preview.sh down $U; check "arrêté" '[[ $RC == 0 ]]' "$OUT"
  echo "$PASS contrôle(s) passé(s), $FAIL en échec."; [[ $FAIL == 0 ]]; exit
fi
echo "── 1. L'essai et son infra"
lab app-preview.sh up $U mon-app; UP="$OUT"
check "essai en service, storage compris" '[[ $RC == 0 ]] && jq -e ".services | map(select(.state == \"running\")) | length == 3" <<< "$RES" > /dev/null' "$(tail -15 <<< "$OUT")"
check "aucun secret dans le journal" '! grep -qE "SENTINELLE|$(docker exec $N-backend printenv KEYCLOAK_ADMIN_CLIENT_SECRET)" <<< "$UP"'
INFRA="$(docker exec $N-backend python -c 'import urllib.request;print(urllib.request.urlopen("http://127.0.0.1:8000/api/infra/").read().decode())' 2>&1)"
j() { jq -e "$1" <<< "$INFRA" > /dev/null 2>&1; }
check "compte de service propre à l'essai, jeton obtenu" 'j ".compte == \"$N-admin\" and .jeton"' "$INFRA"
check "ni le compte réel ni son double « IA » dans l'essai" 'j ".ia_reelle == false" && ! docker inspect $N-backend | grep -q SENTINELLE'
check "dépôt dans le storage de l'essai, relu" 'j ".depot == 201 and (.relu | contains(\"note.txt\"))"' "$INFRA"
check "le préfixe d'une autre app lui est refusé" 'j ".autre_app == 403 and (.autre_app_motif | contains(\"signature\") | not)"' "$INFRA"
check "aucun droit d'administration du realm" 'j ".admin_realm == 403 or .admin_realm == 404"' "$INFRA"
check "partage de groupe créé" 'docker exec $N-lab-storage python manage.py shell -c "from api.models import Share; print([(s.name, s.required_groups) for s in Share.objects.all()])" 2>/dev/null | grep -q "mon-app.*developers"'
check "le storage de l'essai ne porte ni montage ni secret du lab" '[[ "$(docker inspect -f "{{range .Mounts}}{{.Name}}:{{.Destination}} {{end}}" $N-lab-storage)" == *:/essai* && "$(docker inspect -f "{{range .Mounts}}{{.Name}} {{end}}" $N-lab-storage)" != *infra_storage-media* ]] && ! docker inspect $N-lab-storage | grep -qE "DB_PASSWORD|motdepasse"'

echo "── 2. Parcours connectés"
A="$(date +%s)"; lab app-preview-e2e.sh $U mon-app; echo "  ($(( $(date +%s) - A )) s)"
check "trois scénarios réussis" '[[ $RC == 0 ]] && jq -e ".verdict == \"ok\" and (.cases | length) == 3" <<< "$RES" > /dev/null' "$OUT"
cp "$HERE/app/hostile.spec.ts" "$W/frontend/e2e/parcours/a.spec.ts"; rm "$W/frontend/e2e/parcours/accueil.spec.ts"
lab app-preview-e2e.sh $U mon-app
check "scénario hostile : réseau, fichiers et compte fermés" '[[ $RC == 0 ]] && jq -e "(.cases | length) == 3" <<< "$RES" > /dev/null' "$OUT"
printf "import { test, expect } from '@playwright/test';\ntest('faux', async ({ page }) => { await page.goto('./'); console.log(process.env.ESSAI_PASSWORD); expect(process.env.ESSAI_PASSWORD).toBe('x'); });\ntest('saute', async () => { test.skip(); });\n" > "$W/frontend/e2e/parcours/a.spec.ts"
lab app-preview-e2e.sh $U mon-app
check "un échec donne « ko », code 1, avec le contenu de la page" '[[ $RC == 1 ]] && jq -e ".ok and .verdict == \"ko\" and (.cases[0].page | contains(\"Mon app\"))" <<< "$RES" > /dev/null' "$OUT"
check "mot de passe du compte masqué" 'grep -q "•••" <<< "$OUT"' "$OUT"
rm "$W/frontend/e2e/parcours/a.spec.ts"; ln -s /etc/hostname "$W/frontend/e2e/parcours/a.spec.ts"; lab app-preview-e2e.sh $U mon-app
check "un lien symbolique est refusé" '[[ $RC == 1 ]] && jq -e ".step == \"source\" and .ok == false" <<< "$RES" > /dev/null' "$RES"
rm "$W/frontend/e2e/parcours/a.spec.ts"; lab app-preview-e2e.sh $U mon-app
check "aucun scénario n'est pas un succès" '[[ $RC == 1 ]] && jq -e ".step == \"source\"" <<< "$RES" > /dev/null' "$RES"
rmdir "$W/frontend/e2e/parcours"; ln -s /etc "$W/frontend/e2e/parcours"; lab app-preview-e2e.sh $U mon-app
check "dossier de scénarios en lien symbolique refusé" '[[ $RC == 1 ]] && jq -e ".step == \"source\"" <<< "$RES" > /dev/null' "$RES"
rm "$W/frontend/e2e/parcours"; lab app-preview-e2e.sh $U mon-app
check "projet sans dossier de scénarios : l'accueil du gabarit est joué" 'jq -e ".cases | length == 1 and (.[0].title | startswith(\"accueil-du-gabarit\"))" <<< "$RES" > /dev/null' "$RES"
docker stop -t 1 $N-backend > /dev/null; lab app-preview-e2e.sh $U mon-app
check "backend arrêté : rien n'est jugé" '[[ $RC == 1 ]] && jq -e ".step == \"essai\" and (.error | contains(\"backend\"))" <<< "$RES" > /dev/null' "$RES"
docker start $N-backend > /dev/null; lab app-preview-e2e.sh $U mon-app
check "backend tout juste relancé : attendu, puis joué" 'jq -e ".ok and (.cases | length > 0)" <<< "$RES" > /dev/null' "$RES"
OUT="$("${ENVV[@]}" bash "$R/scripts/app-preview-e2e.sh" $U mon-app 2>&1)"; RC=$?; check "refusé sans le verrou" '[[ $RC == 2 && "$OUT" == *"sous le verrou"* ]]'
check "aucun compte jetable ni conteneur ne reste" '[[ "$(kc "/users?search=essai-$U-")" == "[]" && -z "$(docker ps -aq --filter name=$N-parcours)" && -z "$(docker network ls -q --filter name=$N-parcours)" ]]'
check "groupes d'essai retirés du client" '! kc "/clients?clientId=$N" | grep -q lab-essai-groupes'
check "annuaire inchangé" '[[ "$(annuaire)" == "$LDAP0" ]]'

echo "── 3. Arrêt"
lab app-preview.sh down $U
check "arrêté, compte de service supprimé" '[[ $RC == 0 && "$(kc "/clients?clientId=$N-admin")" == "[]" ]]' "$OUT"
check "fichiers de l'essai supprimés" '[[ -z "$(docker volume ls -q --filter label=com.docker.compose.project=$N)" ]]'
check "le client de l'essai est gardé" '[[ "$(kc "/clients?clientId=$N")" != "[]" ]]'
echo; echo "$PASS contrôle(s) passé(s), $FAIL en échec."; [[ $FAIL == 0 ]]
