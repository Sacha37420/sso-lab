# shellcheck shell=bash
# Section 12 de verify.sh — clé Modal remise à l'espace (chantier « modal-ia », contrat v2, I6).
# Sourcé par verify.sh (fonctions ok/ko/info/dx/attend_sante/chat, variables P/IMAGE/TMP/ICI/MEM/
# CPUS/PIDS/PROXY_IMAGE). Aucun appel à Modal : jetons factices, faux serveur compatible OpenAI.
#
#   12a  récepteur POST/GET /ws/<uid>/_chat/api/modal-key à travers la passerelle RÉELLE du lab
#        (lab-mcp/gateway/Caddyfile, faux forward_auth) : 201, 403 origin, 400 par champ, 409
#        already_set, GET sans secret ; fichier 0600 dans le tmpfs 0700 ;
#   12b  Vibe (faux agent) relancé avec la configuration Modal dans son environnement ;
#   12c  aucune trace de la clé : journaux (espace, passerelle, faux moteur), maison, projet ;
#   12d  espace en conception : même remise ; espace sans tmpfs : refus, rien écrit ;
#   12e  VRAI Vibe 2.26.1 (lab-modal) contre le faux serveur : Bearer <id>.<secret>, modèle remis,
#        aucune trace de la clé dans ~/.vibe (journaux et sessions compris).

titre "12. Clé Modal remise à l'espace (chantier « modal-ia », I6)"

GW_CADDYFILE="$ICI/../lab-mcp/gateway/Caddyfile"
[[ -f "$GW_CADDYFILE" ]] || { ko "Caddyfile de la passerelle introuvable ($GW_CADDYFILE)"; return 0; }
docker network create "$P-net4" >/dev/null || { ko "création du réseau jetable $P-net4"; return 0; }

alnum() { head -c 64 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c "$1"; }
MID="wk-$(alnum 22)"; MSEC="ws-$(alnum 22)"; MID2="wk-$(alnum 22)"; MSEC2="ws-$(alnum 22)"
MURL="https://exemple--lab-workspace-chat.modal.run"; MMOD="qwen2.5-coder-7b-instruct"
MOTEUR4=(--restart no --cap-drop ALL --security-opt no-new-privileges --memory "$MEM" --memory-swap "$MEM" --cpus "$CPUS" --pids-limit "$PIDS")
# Le tmpfs que le moteur doit poser (ligne demandée à lab-mcp/labmcp/workspaces.py, rapport E).
TMPFS_M=(--tmpfs /run/lab-modal:rw,nosuid,nodev,noexec,size=64k,uid=1000,gid=1000,mode=0700)
HK="$TMP/maison-kai"; WK="$TMP/work/kai-app"; mkdir -p "$HK" "$WK" "$TMP/maison-lea" "$TMP/maison-max" "$TMP/work/max-app"
echo 'projet de kai' > "$WK/LISEZMOI.md"

docker run -d --name "$P-kai" --network "$P-net4" "${MOTEUR4[@]}" -v "$HK:/home/coder" -v "$WK:/work/kai-app" -v "$ICI/tests:/t:ro" "${TMPFS_M[@]}" \
  -e LAB_UID=kai -e LAB_WS_MODE=projet -e LAB_APP=kai-app -e FAUX_AGENT_DIR=/tmp/faux-agent \
  -e 'LAB_CHAT_CMD_VIBE=["node","/t/faux_agent_acp.js","vibe"]' "$IMAGE" >/dev/null
docker run -d --name "$P-lea" --network "$P-net4" "${MOTEUR4[@]}" -v "$TMP/maison-lea:/home/coder" "${TMPFS_M[@]}" \
  --tmpfs /work/conception:uid=1000,gid=1000,mode=0755 --tmpfs /run/lab-conception:uid=1000,gid=1000,mode=0700 \
  -e LAB_UID=lea -e LAB_WS_MODE=conception -e LAB_DESIGN_SPEC_ID=3 -e LAB_APP_BUILDER_MCP_URL=https://lab.exemple.test/app-builder-api/api/mcp/ "$IMAGE" >/dev/null
# Espace lancé par un moteur PAS ENCORE mis à jour : pas de /run/lab-modal.
docker run -d --name "$P-max" --network "$P-net4" "${MOTEUR4[@]}" -v "$TMP/maison-max:/home/coder" -v "$TMP/work/max-app:/work/max-app" \
  -e LAB_UID=max -e LAB_WS_MODE=projet -e LAB_APP=max-app "$IMAGE" >/dev/null
for c in kai lea max; do attend_sante "$P-$c" 90 8090 >/dev/null || { ko "espace $c : le service :8090 ne répond pas"; docker logs "$P-$c" 2>&1 | tail -5; }; done

# Passerelle réelle + faux forward_auth (cookie lab_ws_<uid>=bon pour CET uid seulement).
{
  printf '{\n\tauto_https off\n\tadmin off\n}\n:8000 {\n'
  for u in kai lea max; do
    printf '\t@%s {\n\t\theader X-Lab-Ws-Uid %s\n\t\theader_regexp c%s Cookie (^|;\\s*)lab_ws_%s=bon(;|$)\n\t}\n\thandle @%s {\n\t\trespond 200\n\t}\n' "$u" "$u" "$u" "$u" "$u"
  done
  printf '\thandle {\n\t\trespond 401\n\t}\n}\n'
} > "$TMP/Caddyfile.auth4"
chmod 644 "$TMP/Caddyfile.auth4"
docker run -d --name "$P-auth4" --network "$P-net4" --memory 128m --cpus 0.5 -v "$TMP/Caddyfile.auth4:/Caddyfile:ro" \
  --entrypoint caddy "$PROXY_IMAGE" run --config /Caddyfile --adapter caddyfile >/dev/null
docker run -d --name "$P-gw4" --network "$P-net4" --memory 128m --cpus 0.5 -v "$GW_CADDYFILE:/Caddyfile:ro" \
  -e LAB_ENGINE_ADDR="$P-auth4:8000" -e LAB_WS_PREFIX="$P-" \
  --entrypoint caddy "$PROXY_IMAGE" run --config /Caddyfile --adapter caddyfile >/dev/null
GW4="http://$P-gw4:8080"; ORIG4="Origin: $GW4"
# Le « navigateur » est l'espace max : aucune requête d'essai ne part de l'espace visé.
cu4() { dx "$P-max" curl -s -m 8 "$@"; }
for _ in $(seq 1 30); do [[ "$(cu4 -o /dev/null -w '%{http_code}' "$GW4/ws/kai")" == 308 ]] && break; sleep 1; done
# mk <uid> <méthode> <corps|-> [options curl…] → « <code>|<corps> »
mk() {
  local uid="$1" meth="$2" corps="$3"; shift 3
  local args=(-X "$meth" -w '|%{http_code}' -H "Cookie: lab_ws_$uid=bon")
  [[ "$corps" != - ]] && args+=(--data-binary "$corps")
  local r; r="$(cu4 "${args[@]}" "$@" "$GW4/ws/$uid/_chat/api/modal-key")"
  printf '%s|%s' "${r##*|}" "${r%|*}"
}
JS4=(-H 'Content-Type: application/json')
mcorps() { jq -cn --arg u "$1" --arg i "$2" --arg s "$3" --arg m "$4" '{endpoint_url: $u, key_id: $i, key_secret: $s, model: $m}'; }
mligne() { if [[ "$3" == "$2" ]]; then ok "I6 — $1 → $2"; else ko "I6 — $1 : attendu $2, obtenu $3"; fi; }

# ── 12a. Récepteur ──
R="$(cu4 -o /dev/null -w '%{http_code}' "$GW4/ws/kai/_chat/api/modal-key")"
[[ "$R" == 401 ]] && ok "passerelle : sans cookie d'espace, 401 (le récepteur n'est jamais joint sans le contrôle du moteur)" || ko "passerelle sans cookie : $R"
R="$(cu4 -o /dev/null -w '%{http_code}' -H "Cookie: lab_ws_max=bon" "$GW4/ws/kai/_chat/api/modal-key")"
[[ "$R" == 401 ]] && ok "passerelle : cookie de l'espace d'un AUTRE uid, 401" || ko "passerelle, cookie d'un autre uid : $R"
mligne "GET avant toute remise" '200|{"set":false,"key_id":null}' "$(mk kai GET -)"
B="$(mcorps "$MURL" "$MID" "$MSEC" "$MMOD")"
mligne "POST sans Origin" '403|{"error":"origin"}' "$(mk kai POST "$B" "${JS4[@]}")"
mligne "POST, Origin d'un autre site" '403|{"error":"origin"}' "$(mk kai POST "$B" "${JS4[@]}" -H 'Origin: https://ailleurs.example')"
for cas in "http://exemple.modal.run|endpoint_url|en http" "https://exemple.com|endpoint_url|hors modal.run" \
           "https://exemple.modal.run.ailleurs.example|endpoint_url|suffixe détourné" "https://modal.run|endpoint_url|domaine nu" \
           "https://exemple.modal.run/v1|endpoint_url|avec chemin" "https://u:p@exemple.modal.run|endpoint_url|avec identifiants" \
           "https://exemple.modal.run:8443|endpoint_url|avec port"; do
  IFS='|' read -r u f l <<<"$cas"
  mligne "POST, endpoint_url $l" "400|{\"error\":\"invalid\",\"field\":\"$f\"}" "$(mk kai POST "$(mcorps "$u" "$MID" "$MSEC" "$MMOD")" "${JS4[@]}" -H "$ORIG4")"
done
mligne "POST, key_id d'une clé d'API (ak-)" '400|{"error":"invalid","field":"key_id"}' "$(mk kai POST "$(mcorps "$MURL" "ak-$(alnum 22)" "$MSEC" "$MMOD")" "${JS4[@]}" -H "$ORIG4")"
mligne "POST, key_secret avec un point" '400|{"error":"invalid","field":"key_secret"}' "$(mk kai POST "$(mcorps "$MURL" "$MID" "ws-abc.defghijk" "$MMOD")" "${JS4[@]}" -H "$ORIG4")"
mligne "POST, key_secret = identifiant (wk-)" '400|{"error":"invalid","field":"key_secret"}' "$(mk kai POST "$(mcorps "$MURL" "$MID" "$MID2" "$MMOD")" "${JS4[@]}" -H "$ORIG4")"
mligne "POST, model avec espace" '400|{"error":"invalid","field":"model"}' "$(mk kai POST "$(mcorps "$MURL" "$MID" "$MSEC" "un modele")" "${JS4[@]}" -H "$ORIG4")"
mligne "POST, champ inconnu" '400|{"error":"invalid","field":"body"}' "$(mk kai POST "$(jq -c '. + {gpu: "H100"}' <<<"$B")" "${JS4[@]}" -H "$ORIG4")"
mligne "POST, corps pas en JSON" '400|{"error":"invalid","field":"body"}' "$(mk kai POST "$B" -H 'Content-Type: text/plain' -H "$ORIG4")"
[[ "$(dx "$P-kai" ls -A /run/lab-modal)" == "" ]] && ok "après les refus : /run/lab-modal vide" || ko "refus : /run/lab-modal contient $(dx "$P-kai" ls -A /run/lab-modal)"

# Un agent tourne déjà (ouvert puis laissé sans page) : la remise doit le relancer avec Modal.
chat "$P-kai" ouvre vibe >/dev/null
mligne "POST valide" "201|{\"ok\":true,\"key_id\":\"$MID\"}" "$(mk kai POST "$B" "${JS4[@]}" -H "$ORIG4")"
mligne "seconde remise (autre clé)" "409|{\"error\":\"already_set\",\"key_id\":\"$MID\"}" "$(mk kai POST "$(mcorps "$MURL" "$MID2" "$MSEC2" "$MMOD")" "${JS4[@]}" -H "$ORIG4")"
mligne "GET après remise" "200|{\"set\":true,\"key_id\":\"$MID\"}" "$(mk kai GET -)"
R="$(mk kai GET - -i)"; contient "$R" "$MSEC" && ko "GET rend le secret" || ok "GET (en-têtes compris) ne rend jamais le secret"
contient "$R" "no-store" && ok "GET : Cache-Control: no-store" || ko "GET sans no-store"
[[ "$(dx "$P-kai" stat -c '%U %a' /run/lab-modal/key.json 2>&1)" == "coder 600" ]] && ok "clé rangée dans /run/lab-modal/key.json, coder, 0600" || ko "fichier de la clé : $(dx "$P-kai" stat -c '%U %a' /run/lab-modal/key.json 2>&1)"
[[ "$(dx "$P-kai" ls -A /run/lab-modal | tr '\n' ' ')" == "key.json " ]] && ok "/run/lab-modal : la clé seule, aucun fichier temporaire" || ko "restes dans /run/lab-modal : $(dx "$P-kai" ls -A /run/lab-modal | tr '\n' ' ')"
[[ "$(dx "$P-kai" awk '$5 == "/run/lab-modal" { for (i = 7; i <= NF; i++) if ($i == "-") print $(i + 1) }' /proc/self/mountinfo)" == tmpfs && "$(dx "$P-kai" stat -c %a /run/lab-modal)" == 700 ]] \
  && ok "/run/lab-modal est un tmpfs 0700" || ko "/run/lab-modal n'est pas un tmpfs 0700"
[[ "$(dx "$P-kai" jq -r '.key_secret' /run/lab-modal/key.json)" == "$MSEC" && "$(dx "$P-kai" jq -r '.endpoint_url + " " + .model' /run/lab-modal/key.json)" == "$MURL $MMOD" ]] \
  && ok "contenu : la clé remise (la seconde n'a rien écrasé)" || ko "contenu de key.json inattendu"

# ── 12b. Vibe reçoit la configuration Modal par son environnement ──
RO="$(chat "$P-kai" ouvre vibe)"
[[ "$(jq -r '.session.mode.current' <<<"$RO")" == ask ]] && ok "conversation ouverte après la remise, en mode « ask »" || { ko "ouverture après remise"; info "$RO"; }
JK="$(dx "$P-kai" cat /tmp/faux-agent/journal.log 2>/dev/null)"
[[ "$(grep -c '^vibe env ' <<<"$JK")" == 2 ]] && grep '^vibe env ' <<<"$JK" | head -1 | grep -q 'modal_cle=absente' \
  && ok "l'agent qui tournait sans personne a été arrêté à la remise, puis relancé (2 démarrages, le premier sans Modal)" || { ko "relance de l'agent à la remise"; info "$(grep '^vibe env ' <<<"$JK" | sed 's/.*modal_cle/modal_cle/')"; }
grep '^vibe env ' <<<"$JK" | tail -1 | grep -qF "modal_cle=forme_ok modal_conf=lab-modal,$MURL/v1,LAB_MODAL_API_KEY,$MMOD,lab-modal,lab-modal" \
  && ok "vu par l'agent : LAB_MODAL_API_KEY = <id>.<secret>, fournisseur lab-modal ($MURL/v1, clé par NOM de variable), modèle $MMOD actif" \
  || { ko "configuration Modal de l'agent inattendue"; info "$(grep '^vibe env ' <<<"$JK" | tail -1 | sed 's/.*modal_cle/modal_cle/')"; }
S="$(dx "$P-kai" lab-modal statut 2>&1)"
contient "$S" "$MID" && ! contient "$S" "$MSEC" && ok "terminal : « lab-modal statut » donne l'identifiant, jamais le secret" || { ko "lab-modal statut"; info "$S"; }

# ── 12d. Conception, et espace sans tmpfs ──
mligne "espace en conception : POST valide" "201|{\"ok\":true,\"key_id\":\"$MID2\"}" "$(mk lea POST "$(mcorps "$MURL" "$MID2" "$MSEC2" "$MMOD")" "${JS4[@]}" -H "$ORIG4")"
[[ "$(dx "$P-lea" stat -c '%U %a' /run/lab-modal/key.json 2>&1)" == "coder 600" ]] && ok "conception : clé dans /run/lab-modal/key.json, 0600" || ko "conception : fichier de la clé absent"
mligne "espace SANS /run/lab-modal (moteur pas à jour) : POST valide refusé" '500|{"error":"failed"}' "$(mk max POST "$B" "${JS4[@]}" -H "$ORIG4")"
mligne "… et rien n'est posé" '200|{"set":false,"key_id":null}' "$(mk max GET -)"
dx "$P-max" sh -c "grep -rlF -- '$MSEC' /home /work /tmp /run 2>/dev/null" | grep -q . && ko "espace sans tmpfs : la clé a été écrite quelque part" || ok "espace sans tmpfs : la clé n'est écrite nulle part dans le conteneur"
grep -q "/run/lab-modal absent" <<<"$(docker logs "$P-max" 2>&1)" && ok "entrée : l'absence du tmpfs est signalée au journal (l'espace démarre quand même)" || ko "absence du tmpfs non signalée"
grep -q "/run/lab-modal prêt" <<<"$(docker logs "$P-kai" 2>&1)" && ok "entrée : tmpfs /run/lab-modal vérifié au démarrage" || ko "tmpfs non vérifié par l'entrée"

# ── 12e. Vrai Vibe 2.26.1, par lab-modal, contre un faux serveur compatible OpenAI ──
# Seule l'adresse est détournée (le faux serveur est en boucle locale, pas sur *.modal.run) : un
# `vibe` placé devant dans le PATH réécrit api_base puis lance le vrai binaire.
dx "$P-kai" sh -c 'mkdir -p /tmp/fb && printf "%s\n" "#!/bin/sh" "VIBE_PROVIDERS=\$(printf %s \"\$VIBE_PROVIDERS\" | jq -c \".[0].api_base = \\\"http://127.0.0.1:9999/v1\\\"\")" "export VIBE_PROVIDERS" "exec /usr/local/bin/vibe \"\$@\"" > /tmp/fb/vibe && chmod 755 /tmp/fb/vibe'
dx -d "$P-kai" python3 /t/faux_openai.py
sleep 1
SV="$(dx -w /tmp -e PATH=/tmp/fb:/usr/local/bin:/usr/bin:/bin "$P-kai" timeout 120 lab-modal -p "ping" --output text 2>&1)"
VU="$(dx "$P-kai" cat /tmp/vu.log 2>/dev/null | grep '"path"' | head -1)"
contient "$SV" pong && ok "vrai Vibe : réponse du faux serveur reçue (« pong »)" || { ko "vrai Vibe : pas de réponse"; info "$(tail -3 <<<"$SV" | sed "s/$MSEC/<secret>/g")"; }
[[ "$(jq -r '.path' <<<"$VU")" == /v1/chat/completions && "$(jq -r '.model' <<<"$VU")" == "$MMOD" ]] && ok "vrai Vibe : POST <api_base>/chat/completions, modèle $MMOD" || { ko "requête de Vibe inattendue"; info "$(sed "s/$MSEC/<secret>/g" <<<"$VU")"; }
[[ "$(jq -r '.auth' <<<"$VU")" == "Bearer $MID.$MSEC" ]] && ok "vrai Vibe : Authorization: Bearer <key_id>.<key_secret> (forme acceptée par le proxy Modal)" || ko "vrai Vibe : en-tête Authorization inattendu"
contient "$SV" "$MSEC" && ko "la sortie de Vibe contient le secret" || ok "la sortie de Vibe ne contient pas le secret"
dx "$P-kai" pkill -f faux_openai.py >/dev/null 2>&1

# ── 12c. Aucune trace de la clé ──
T="$(for c in "$P-kai" "$P-lea" "$P-max" "$P-gw4" "$P-auth4"; do docker logs "$c" 2>&1 | grep -qF -e "$MSEC" -e "$MSEC2" -e "$MID" -e "$MID2" && echo "$c"; done)"
[[ -z "$T" ]] && ok "ni secret ni identifiant de clé dans les journaux (espaces, passerelle, faux moteur)" || ko "clé journalisée par : $T"
grep -q "clé Modal reçue et rangée" <<<"$(docker logs "$P-kai" 2>&1)" && ok "journal : la réception est notée, sans valeur" || ko "réception non journalisée"
T="$(grep -rlF -e "$MSEC" -e "$MSEC2" "$HK" "$WK" "$TMP/maison-lea" "$TMP/maison-max" 2>/dev/null)"
[[ -z "$T" ]] && ok "le secret n'est écrit dans aucune maison ni projet (~/.vibe, sessions et journaux de Vibe compris)" || ko "secret écrit dans : $T"
[[ -d "$HK/.vibe" && ! -e "$HK/.vibe/.env" ]] && ok "~/.vibe/.env non créé (configuration par l'environnement seulement)" || info "maison de kai : $(cd "$HK" && find .vibe -maxdepth 1 2>/dev/null | tr '\n' ' ')"

docker rm -f "$P-kai" "$P-lea" "$P-max" "$P-gw4" "$P-auth4" >/dev/null 2>&1
docker network rm "$P-net4" >/dev/null 2>&1
