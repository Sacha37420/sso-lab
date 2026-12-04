# shellcheck shell=bash
# ─────────────────────────────────────────────────────────────────────────────
# Section 11 de verify.sh — espace en CONCEPTION et disposition « conversation » (chantier
# « claude-code-app-builder », contrat v3, I2).
# Lu par `source` depuis verify.sh (mêmes fonctions ok/ko/verifie/refuse, mêmes $P, $TMP,
# $IMAGE, $ENFERME…) ; seul : `bash workspace/verify.sh --conception`.
#
# Joue le rôle du moteur : conteneur lancé avec l'environnement et les montages EXACTS d'I1
# (maison + deux tmpfs, quatre variables), sous les options d'enfermement du moteur, SANS
# étiquette `lab.ws` (le vrai moteur le supprimerait) ni `caddy`. Puis chaque ligne du tableau
# d'I2 au travers d'une passerelle jetable portant le Caddyfile RÉEL du lab
# (lab-mcp/gateway/Caddyfile), avec un faux forward_auth (cookie `lab_ws_<uid>=bon`).
# Jetons : chaînes factices de la bonne forme (aucun vrai `abt_`). Claude : faux binaire dans
# le PATH d'essai pour `lab-conception` ; le vrai seulement pour `--version` et `mcp list`/`get`.
# Disposition « conversation » : navigateur réel (image du runner) dans l'espace réseau de la
# passerelle, qu'il appelle par http://localhost:8080 — origine sûre, sans quoi les webviews de
# VS Code (donc la conversation Claude) ne s'affichent pas (crypto.subtle absent en http).
# L'extension d'Anthropic n'est connectée à aucun compte : son panneau de connexion suffit.
# ─────────────────────────────────────────────────────────────────────────────

titre "11. Espace en conception et disposition « conversation » (I2, contrat v3)"

GW_CADDYFILE="$ICI/../lab-mcp/gateway/Caddyfile"
[[ -f "$GW_CADDYFILE" ]] || { ko "Caddyfile de la passerelle introuvable ($GW_CADDYFILE)"; return 0; }
docker network create "$P-net3" >/dev/null || { ko "création du réseau jetable $P-net3"; return 0; }

faux_jeton() { printf 'abt_%s' "$(head -c 32 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n' | head -c 43)"; }
J1="$(faux_jeton)"; J2="$(faux_jeton)"; J3="$(faux_jeton)"
[[ "$J1" =~ ^abt_[A-Za-z0-9_-]{43}$ && "$J2" =~ ^abt_[A-Za-z0-9_-]{43}$ ]] || { ko "jetons factices mal formés"; return 0; }
SPEC=12
URL_AB="https://lab.exemple.test/app-builder-api/api/mcp/"
HE="$TMP/maison-erin"; HF="$TMP/maison-frank"; mkdir -p "$HE/.claude" "$HF" "$TMP/work/frank-app"
# La maison d'un dev qui a déjà ouvert des projets : déclaration `lab` (jeton en variable) et ses
# identifiants. Le mode conception ne doit RIEN y changer.
echo '{"oauthAccount":{"emailAddress":"factice@example.org"},"mcpServers":{"lab":{"type":"http","url":"https://lab.exemple.test/mcp","headers":{"Authorization":"Bearer ${LAB_MCP_TOKEN}"}}}}' > "$HE/.claude.json"
echo '{"claudeAiOauth":{"accessToken":"identifiant-factice-claude"}}' > "$HE/.claude/.credentials.json"
echo 'Mes consignes.' > "$HE/.claude/CLAUDE.md"
mkdir -p "$HE/.local/share/code-server/User" "$HF/.local/share/code-server/User"
echo '{"editor.fontSize": 17, "workbench.activityBar.location": "default"}' > "$HE/.local/share/code-server/User/settings.json"
echo '{"editor.fontSize": 15}' > "$HF/.local/share/code-server/User/settings.json"
SOMMES_E() { (cd "$HE" && sha256sum .claude.json .claude/.credentials.json .claude/CLAUDE.md .local/share/code-server/User/settings.json); }
AVANT_E="$(SOMMES_E)"
REGLAGES_F() { sha256sum "$HF/.local/share/code-server/User/settings.json" | cut -d' ' -f1; }
AVANT_F="$(REGLAGES_F)"

# Options du moteur (lab-mcp/labmcp/workspaces.py) : enfermement, mémoire sans échange.
MOTEUR=(--restart no --cap-drop ALL --security-opt no-new-privileges --memory "$MEM" --memory-swap "$MEM" --cpus "$CPUS" --pids-limit "$PIDS")
TMPFS_W=(--tmpfs /work/conception:uid=1000,gid=1000,mode=0755)
TMPFS_R=(--tmpfs /run/lab-conception:uid=1000,gid=1000,mode=0700)
ENV_I1=(-e LAB_UID=erin -e LAB_WS_MODE=conception -e "LAB_DESIGN_SPEC_ID=$SPEC" -e "LAB_APP_BUILDER_MCP_URL=$URL_AB")

# ── 11a. L'entrée refuse un mode conception incomplet (code 64), sans rien écrire ──
mkdir -p "$TMP/vide-c" "$TMP/pas-tmpfs"
essai_c() { # essai_c "<libellé>" <options docker run…> → attend le code 64
  local l="$1"; shift
  timeout 60 docker run --rm --name "$P-refus" --network none "${MOTEUR[@]}" -v "$TMP/vide-c:/home/coder" "$@" "$IMAGE" >/dev/null 2>&1
  local rc=$?; docker rm -f "$P-refus" >/dev/null 2>&1; [[ $rc -eq 64 ]] && ok "conception — refus : $l (code 64)" || ko "conception — $l (code $rc au lieu de 64)"
}
essai_c "LAB_WS_MODE inconnu (« autre »)"           -e LAB_UID=erin -e LAB_WS_MODE=autre -e LAB_APP=x "${TMPFS_W[@]}" "${TMPFS_R[@]}"
essai_c "LAB_DESIGN_SPEC_ID absent"                -e LAB_UID=erin -e LAB_WS_MODE=conception -e "LAB_APP_BUILDER_MCP_URL=$URL_AB" "${TMPFS_W[@]}" "${TMPFS_R[@]}"
essai_c "LAB_DESIGN_SPEC_ID = 0"                    -e LAB_UID=erin -e LAB_WS_MODE=conception -e LAB_DESIGN_SPEC_ID=0 -e "LAB_APP_BUILDER_MCP_URL=$URL_AB" "${TMPFS_W[@]}" "${TMPFS_R[@]}"
essai_c "LAB_DESIGN_SPEC_ID non entier (« 12a »)"    -e LAB_UID=erin -e LAB_WS_MODE=conception -e LAB_DESIGN_SPEC_ID=12a -e "LAB_APP_BUILDER_MCP_URL=$URL_AB" "${TMPFS_W[@]}" "${TMPFS_R[@]}"
essai_c "LAB_APP_BUILDER_MCP_URL absente"          -e LAB_UID=erin -e LAB_WS_MODE=conception -e LAB_DESIGN_SPEC_ID=12 "${TMPFS_W[@]}" "${TMPFS_R[@]}"
essai_c "LAB_APP_BUILDER_MCP_URL en http hors boucle locale" -e LAB_UID=erin -e LAB_WS_MODE=conception -e LAB_DESIGN_SPEC_ID=12 -e LAB_APP_BUILDER_MCP_URL=http://exemple.test/mcp/ "${TMPFS_W[@]}" "${TMPFS_R[@]}"
essai_c "LAB_UID invalide"                          -e LAB_UID=e2e_member -e LAB_WS_MODE=conception -e LAB_DESIGN_SPEC_ID=12 -e "LAB_APP_BUILDER_MCP_URL=$URL_AB" "${TMPFS_W[@]}" "${TMPFS_R[@]}"
essai_c "/work/conception = dossier de l'hôte monté en bind (même pris sur le /tmp en tmpfs de l'hôte)" "${ENV_I1[@]}" -v "$TMP/pas-tmpfs:/work/conception" "${TMPFS_R[@]}"
essai_c "/run/lab-conception absent"               "${ENV_I1[@]}" "${TMPFS_W[@]}"
essai_c "/run/lab-conception en 0755"               "${ENV_I1[@]}" "${TMPFS_W[@]}" --tmpfs /run/lab-conception:uid=1000,gid=1000,mode=0755
[[ -z "$(find "$TMP/vide-c" "$TMP/pas-tmpfs" -mindepth 1 2>/dev/null)" ]] && ok "conception — un refus n'écrit rien (ni dans la maison, ni dans le dossier)" || ko "un refus a écrit : $(find "$TMP/vide-c" "$TMP/pas-tmpfs" -mindepth 1 | tr '\n' ' ')"

# ── 11b. L'espace en conception, lancé comme le ferait le moteur (I1) ──
docker run -d --name "$P-erin" --hostname "$P-erin" --network "$P-net3" "${MOTEUR[@]}" \
  -v "$HE:/home/coder" "${TMPFS_W[@]}" "${TMPFS_R[@]}" "${ENV_I1[@]}" "$IMAGE" >/dev/null
# Un espace PROJET à côté (LAB_WS_MODE=projet, posé par le moteur v2 à tout espace projet).
docker run -d --name "$P-frank" --hostname "$P-frank" --network "$P-net3" "${MOTEUR[@]}" \
  -v "$HF:/home/coder" -v "$TMP/work/frank-app:/work/frank-app" \
  -e LAB_UID=frank -e LAB_WS_MODE=projet -e LAB_APP=frank-app "$IMAGE" >/dev/null
if DE=$(attend_sante "$P-erin" 90) && attend_sante "$P-erin" 30 8090 >/dev/null; then
  ok "conception : éditeur (:8080) et service (:8090) répondent sous les options du moteur"; mesure "démarrage d'un espace en conception : $(dixiemes "$DE")"
else
  ko "l'espace en conception ne démarre pas"; docker logs "$P-erin" 2>&1 | tail -15; return 0
fi
attend_sante "$P-frank" 90 >/dev/null && attend_sante "$P-frank" 30 8090 >/dev/null \
  && ok "projet avec LAB_WS_MODE=projet : éditeur et service répondent" || ko "l'espace projet (LAB_WS_MODE=projet) ne démarre pas"

INSPECT="$(docker inspect "$P-erin")"
ENVC="$(jq -r '.[0].Config.Env[]' <<<"$INSPECT" | grep -E '^(LAB_|GH_|APP_BUILDER)' | grep -v '^LAB_WORKSPACE_VERSIONS=' | sort | tr '\n' ' ')"
[[ "$ENVC" == "LAB_APP_BUILDER_MCP_URL=$URL_AB LAB_DESIGN_SPEC_ID=$SPEC LAB_UID=erin LAB_WS_MODE=conception " ]] \
  && ok "environnement d'I1 exactement (ni LAB_MCP_TOKEN, ni LAB_MCP_URL, ni GH_TOKEN, ni LAB_APP)" || ko "environnement inattendu : $ENVC"
MONT="$(jq -r '.[0].Mounts[] | "\(.Type):\(.Destination)"' <<<"$INSPECT" | sort | tr '\n' ' ')$(jq -r '.[0].HostConfig.Tmpfs | keys | map("tmpfs:" + .) | join(" ")' <<<"$INSPECT")"
[[ "$MONT" == "bind:/home/coder tmpfs:/run/lab-conception tmpfs:/work/conception" ]] && ok "montages exactement : maison + deux tmpfs" || ko "montages inattendus : $MONT"
JE="$(docker logs "$P-erin" 2>&1)"
refuse "conception : aucune ligne ERROR dans le journal de l'entrée" grep -q 'ERROR' <<<"$JE"
contient "$JE" "mode conception : spec $SPEC" && contient "$JE" "écran de conversation désactivé" \
  && ok "journal : mode conception annoncé par l'entrée et par le service" || ko "journal sans mention du mode conception"
dx "$P-erin" sh -c 'pgrep -af "code-server --config" | grep -q " /tmp/lab-ws/conversation.code-workspace$"' && ok "conception : code-server lancé sur CONV par défaut" || ko "conception : code-server n'est pas lancé sur CONV"
dx "$P-frank" sh -c 'pgrep -af "code-server --config" | grep -q " /work/frank-app$"' && ok "projet : code-server toujours lancé sur le dossier du projet" || ko "projet : code-server n'est plus lancé sur le dossier"
CONV=/tmp/lab-ws/conversation.code-workspace
for c in erin:/work/conception frank:/work/frank-app; do
  CV="$(dx "$P-${c%%:*}" cat "$CONV" 2>/dev/null)"
  if [[ "$(jq -r '.folders | map(.path) | join(",")' <<<"$CV")" == "${c#*:}" ]] && jq -e '.settings | ."workbench.activityBar.location" == "hidden" and ."workbench.statusBar.visible" == false and ."editor.minimap.enabled" == false and ."breadcrumbs.enabled" == false and ."workbench.startupEditor" == "none"' <<<"$CV" >/dev/null; then
    ok "CONV écrit par l'entrée (${c%%:*}) : dossier ${c#*:}, barre d'activité, barre d'état, minicarte, fil d'Ariane masqués, aucun éditeur au démarrage"
  else ko "CONV inattendu (${c%%:*}) : $CV"; fi
done
[[ -z "$(find "$HE" "$HF" "$TMP/work/frank-app" -name '*.code-workspace' 2>/dev/null)" ]] && ok "CONV n'est ni dans la maison ni dans le dépôt du projet" || ko "un .code-workspace a été écrit dans la maison ou le projet"
for c in erin frank; do
  EXT="$(dx "$P-$c" sh -c 'jq -r ".publisher + \".\" + .name + \"@\" + .version" /usr/lib/code-server/lib/vscode/extensions/anthropic.claude-code/package.json; jq -r ".publisher + \".\" + .name" /usr/lib/code-server/lib/vscode/extensions/lab-conversation/package.json' 2>&1 | tr '\n' ' ')"
  [[ "$EXT" == "Anthropic.claude-code@2.1.296 lab.lab-conversation " ]] || { ko "extensions intégrées inattendues ($c) : $EXT"; continue; }
done
[[ "$EXT" == "Anthropic.claude-code@2.1.296 lab.lab-conversation " ]] && ok "extensions intégrées à code-server (hors maison) : Anthropic.claude-code@2.1.296 et lab.lab-conversation"
B="$(dx "$P-erin" /usr/lib/code-server/lib/vscode/extensions/anthropic.claude-code/resources/native-binary/claude --version 2>&1)"
[[ "$B" == "2.1.296 (Claude Code)" && "$B" == "$(dx "$P-erin" claude --version 2>&1)" ]] && ok "binaire de l'extension : « $B », même version que le claude de l'image (aucun des deux modifié)" || ko "binaire de l'extension : $B"
dx "$P-erin" sh -c 'awk "\$5==\"/work/conception\"||\$5==\"/run/lab-conception\"" /proc/self/mountinfo | grep -c " - tmpfs "' | grep -qx 2 \
  && [[ "$(dx "$P-erin" stat -c '%U %a' /work/conception /run/lab-conception | tr '\n' ' ')" == "coder 755 coder 700 " ]] \
  && ok "les deux tmpfs appartiennent à coder (0755 et 0700)" || ko "tmpfs : propriétaire ou mode inattendus"
[[ "$(dx "$P-erin" ls -A /work/conception)" == "LISEZMOI.md" && "$(dx "$P-erin" ls -A /run/lab-conception)" == "" ]] \
  && ok "avant la remise : /work/conception ne contient que LISEZMOI.md (aucune configuration MCP), /run/lab-conception est vide" || ko "avant la remise : /work/conception = $(dx "$P-erin" ls -A /work/conception | tr '\n' ' ') ; /run = $(dx "$P-erin" ls -A /run/lab-conception | tr '\n' ' ')"
dx "$P-erin" grep -q "/mcp__app-builder__concevoir $SPEC" /work/conception/LISEZMOI.md && ! dx "$P-erin" grep -q abt_ /work/conception/LISEZMOI.md \
  && ok "LISEZMOI.md : la commande de la spec $SPEC, sans secret" || ko "LISEZMOI.md absent ou incomplet"
[[ "$(SOMMES_E)" == "$AVANT_E" ]] && ok "maison : ~/.claude.json, identifiants et ~/.claude/CLAUDE.md inchangés (sha256)" || ko "le mode conception a modifié la maison"
[[ ! -e "$HE/.vibe" ]] && ! grep -q 'LAB:REGLES' "$HE/.claude/CLAUDE.md" && [[ -z "$(find "$HE" -name '.mcp.json')" ]] && ok "maison : ni règles du lab, ni configuration Vibe posées en conception" || ko "le mode conception a posé règles ou configuration Vibe"
info "maison après démarrage : $(cd "$HE" && find . -maxdepth 3 -not -path './.local/share/code-server/*' | sort | tr '\n' ' ')"
grep -q 'LAB:REGLES' "$HF/.claude/CLAUDE.md" 2>/dev/null && ok "projet (LAB_WS_MODE=projet) : préparation habituelle faite (règles du lab posées)" || ko "projet : règles du lab absentes"

# ── 11c. La passerelle du lab (Caddyfile réel) et un faux forward_auth ──
# Faux moteur : /mcp/api/ws-auth accepte le cookie lab_ws_<uid>=bon pour CET uid seulement, sinon
# 401 avec le corps d'erreur du moteur.
{
  printf '{\n\tauto_https off\n\tadmin off\n}\n:8000 {\n'
  for u in erin frank jade kim; do
    printf '\t@%s {\n\t\theader X-Lab-Ws-Uid %s\n\t\theader_regexp c%s Cookie (^|;\\s*)lab_ws_%s=bon(;|$)\n\t}\n\thandle @%s {\n\t\trespond 200\n\t}\n' "$u" "$u" "$u" "$u" "$u"
  done
  printf '\thandle {\n\t\theader Content-Type application/json\n\t\trespond `{"error": "unauthorized", "detail": "Pas de session valide pour cet espace.", "reason": "faux forward_auth"}` 401\n\t}\n}\n'
} > "$TMP/Caddyfile.auth"
chmod 644 "$TMP/Caddyfile.auth"
docker run -d --name "$P-auth" --network "$P-net3" --memory 128m --cpus 0.5 -v "$TMP/Caddyfile.auth:/Caddyfile:ro" \
  --entrypoint caddy "$PROXY_IMAGE" run --config /Caddyfile --adapter caddyfile >/dev/null
docker run -d --name "$P-gw" --network "$P-net3" --memory 128m --cpus 0.5 -v "$GW_CADDYFILE:/Caddyfile:ro" \
  -e LAB_ENGINE_ADDR="$P-auth:8000" -e LAB_WS_PREFIX="$P-" \
  --entrypoint caddy "$PROXY_IMAGE" run --config /Caddyfile --adapter caddyfile >/dev/null
GW="http://$P-gw:8080"; ORIG="Origin: $GW"
# Le « navigateur » est l'espace frank : aucune requête d'essai ne part de l'espace d'erin.
cu() { dx "$P-frank" curl -s -m 8 "$@"; }
for _ in $(seq 1 30); do [[ "$(cu -o /dev/null -w '%{http_code}' "$GW/ws/erin")" == 308 ]] && break; sleep 1; done
# tok <uid> <méthode> <corps|-> [options curl…]  → « <code>|<corps de réponse> »
tok() {
  local uid="$1" meth="$2" corps="$3"; shift 3
  local args=(-X "$meth" -w '|%{http_code}' -H "Cookie: lab_ws_$uid=bon")
  [[ "$corps" != - ]] && args+=(--data-binary "$corps")
  local r; r="$(cu "${args[@]}" "$@" "$GW/ws/$uid/_chat/api/app-builder-token")"
  printf '%s|%s' "${r##*|}" "${r%|*}"
}
JSON=(-H 'Content-Type: application/json')
corps() { jq -cn --arg t "$1" --argjson s "$2" '{token: $t, spec_id: $s}'; }
ligne() { # ligne "<libellé>" "<attendu code|corps>" <obtenu>
  if [[ "$3" == "$2" ]]; then ok "I2 — $1 → $2"; else ko "I2 — $1 : attendu $2, obtenu $3"; fi
}

R="$(cu -o /dev/null -w '%{http_code}' "$GW/ws/erin/_chat/api/app-builder-token")"
[[ "$R" == 401 ]] && ok "passerelle : sans cookie d'espace, 401 (le récepteur n'est jamais joint sans le contrôle du moteur)" || ko "passerelle sans cookie : $R"
R="$(cu -w '|%{http_code}' -H "Cookie: lab_ws_frank=bon" "$GW/ws/erin/_chat/api/app-builder-token")"
[[ "${R##*|}" == 401 ]] && ok "passerelle : le cookie d'un autre espace ne donne pas accès (401)" || ko "cookie d'un autre espace accepté : $R"
ligne "GET en conception, jeton pas encore reçu" "200|{\"mode\":\"conception\",\"spec_id\":$SPEC,\"set\":false}" "$(tok erin GET -)"
ligne "GET dans un espace projet" '200|{"mode":"projet","spec_id":null,"set":false}' "$(tok frank GET -)"

# Le tableau d'I2, dans l'ordre des contrôles. Chaque cas négatif est construit pour échouer
# AUSSI aux contrôles suivants : c'est bien le premier contrôle qui doit répondre.
ligne "POST sans Origin (jeton et spec_id faux aussi)"            '403|{"error":"origin"}'   "$(tok erin POST "$(corps abt_court 99)" "${JSON[@]}")"
ligne "POST Origin étrangère"                                     '403|{"error":"origin"}'   "$(tok erin POST "$(corps "$J1" $SPEC)" "${JSON[@]}" -H 'Origin: https://ailleurs.example')"
ligne "POST Origin = adresse interne du service (X-Forwarded-Host fait foi)" '403|{"error":"origin"}' "$(tok erin POST "$(corps "$J1" $SPEC)" "${JSON[@]}" -H "Origin: http://$P-erin:8090")"
ligne "POST dans un espace projet (jeton faux aussi)"            '404|{"error":"not_conception"}' "$(tok frank POST "$(corps abt_court 99)" "${JSON[@]}" -H "$ORIG")"
ligne "POST dans un espace projet, corps valide"                 '404|{"error":"not_conception"}' "$(tok frank POST "$(corps "$J3" $SPEC)" "${JSON[@]}" -H "$ORIG")"
ligne "POST jeton trop court (spec_id faux aussi)"                '400|{"error":"invalid","field":"token"}' "$(tok erin POST "$(corps abt_court 99)" "${JSON[@]}" -H "$ORIG")"
ligne "POST jeton sans préfixe abt_"                              '400|{"error":"invalid","field":"token"}' "$(tok erin POST "$(corps "xyz_${J1#abt_}" $SPEC)" "${JSON[@]}" -H "$ORIG")"
ligne "POST jeton avec un caractère interdit"                     '400|{"error":"invalid","field":"token"}' "$(tok erin POST "$(corps "${J1%?}." $SPEC)" "${JSON[@]}" -H "$ORIG")"
ligne "POST jeton + retour à la ligne"                            '400|{"error":"invalid","field":"token"}' "$(tok erin POST "{\"token\":\"$J1\\n\",\"spec_id\":$SPEC}" "${JSON[@]}" -H "$ORIG")"
ligne "POST jeton absent du corps"                               '400|{"error":"invalid","field":"token"}' "$(tok erin POST "{\"spec_id\":$SPEC}" "${JSON[@]}" -H "$ORIG")"
ligne "POST corps qui n'est pas du JSON"                         '400|{"error":"invalid","field":"token"}' "$(tok erin POST "token=$J1" "${JSON[@]}" -H "$ORIG")"
ligne "POST Content-Type autre que application/json"            '400|{"error":"invalid","field":"token"}' "$(tok erin POST "$(corps "$J1" $SPEC)" -H 'Content-Type: text/plain' -H "$ORIG")"
ligne "POST spec_id d'une autre spec"                             '400|{"error":"invalid","field":"spec_id"}' "$(tok erin POST "$(corps "$J1" 13)" "${JSON[@]}" -H "$ORIG")"
ligne "POST spec_id en chaîne (« 12 »)"                           '400|{"error":"invalid","field":"spec_id"}' "$(tok erin POST "$(jq -cn --arg t "$J1" '{token:$t,spec_id:"12"}')" "${JSON[@]}" -H "$ORIG")"
ligne "POST spec_id absent"                                       '400|{"error":"invalid","field":"spec_id"}' "$(tok erin POST "$(jq -cn --arg t "$J1" '{token:$t}')" "${JSON[@]}" -H "$ORIG")"
[[ "$(dx "$P-erin" ls -A /run/lab-conception)" == "" ]] && ok "après tous les refus : /run/lab-conception est vide" || ko "un refus a écrit dans /run/lab-conception"
# Écriture impossible (dossier rendu non inscriptible par son propriétaire, le temps de l'essai).
dx "$P-erin" chmod 0500 /run/lab-conception
ligne "POST valide, écriture impossible"                          '500|{"error":"failed"}'   "$(tok erin POST "$(corps "$J1" $SPEC)" "${JSON[@]}" -H "$ORIG")"
dx "$P-erin" chmod 0700 /run/lab-conception
[[ -z "$(dx "$P-erin" ls -A /run/lab-conception)" && "$(dx "$P-erin" ls -A /work/conception)" == "LISEZMOI.md" ]] && ok "après l'échec d'écriture : rien de posé (ni jeton, ni configuration MCP)" || ko "restes après l'échec d'écriture"
# Écriture de la configuration impossible après celle du jeton : tout est retiré (retour arrière).
dx "$P-erin" chmod 0555 /work/conception
ligne "POST valide, configuration MCP impossible à poser"         '500|{"error":"failed"}'   "$(tok erin POST "$(corps "$J1" $SPEC)" "${JSON[@]}" -H "$ORIG")"
dx "$P-erin" chmod 0755 /work/conception
[[ -z "$(dx "$P-erin" ls -A /run/lab-conception)" ]] && ok "retour arrière : jeton et mcp.json retirés, l'espace reste « pas encore relié »" || ko "retour arrière incomplet : $(dx "$P-erin" ls -A /run/lab-conception | tr '\n' ' ')"
ligne "GET après l'échec d'écriture : toujours pas relié"        "200|{\"mode\":\"conception\",\"spec_id\":$SPEC,\"set\":false}" "$(tok erin GET -)"
ligne "POST valide"                                               '204|'                     "$(tok erin POST "$(corps "$J1" $SPEC)" "${JSON[@]}" -H "$ORIG")"
ligne "GET après acceptation"                                    "200|{\"mode\":\"conception\",\"spec_id\":$SPEC,\"set\":true}" "$(tok erin GET -)"
ligne "second POST, autre jeton"                                  '409|{"error":"already_set"}' "$(tok erin POST "$(corps "$J2" $SPEC)" "${JSON[@]}" -H "$ORIG")"
ligne "second POST, même jeton"                                   '409|{"error":"already_set"}' "$(tok erin POST "$(corps "$J1" $SPEC)" "${JSON[@]}" -H "$ORIG")"
ligne "POST après acceptation, mauvaise spec : le contrôle spec_id passe avant « déjà accepté »" '400|{"error":"invalid","field":"spec_id"}' "$(tok erin POST "$(corps "$J2" 13)" "${JSON[@]}" -H "$ORIG")"
ligne "PUT sur la route"                                          '405|'                     "$(tok erin PUT "$(corps "$J2" $SPEC)" "${JSON[@]}" -H "$ORIG")"
[[ "$(dx "$P-erin" stat -c '%U %a' /run/lab-conception/app-builder-token)" == "coder 600" ]] && ok "jeton rangé dans /run/lab-conception/app-builder-token, coder, 0600" || ko "fichier du jeton : $(dx "$P-erin" stat -c '%U %a' /run/lab-conception/app-builder-token 2>&1)"
[[ "$(dx "$P-erin" sha256sum /run/lab-conception/app-builder-token | cut -d' ' -f1)" == "$(printf '%s\n' "$J1" | sha256sum | cut -d' ' -f1)" ]] \
  && ok "c'est le PREMIER jeton qui est gardé (le 409 n'a rien écrasé)" || ko "le contenu du fichier n'est pas le premier jeton"
[[ "$(dx "$P-erin" ls -A /run/lab-conception | tr '\n' ' ')" == "app-builder-token mcp.json " ]] && ok "/run/lab-conception : le jeton et mcp.json, aucun fichier temporaire" || ko "restes dans /run/lab-conception : $(dx "$P-erin" ls -A /run/lab-conception | tr '\n' ' ')"
[[ "$(dx "$P-erin" stat -c '%U %a' /run/lab-conception/mcp.json)" == "coder 600" && "$(dx "$P-erin" readlink /work/conception/.mcp.json)" == "/run/lab-conception/mcp.json" ]] \
  && ok "configuration MCP de conception : /run/lab-conception/mcp.json (0600) et /work/conception/.mcp.json en LIEN vers lui (le jeton n'est pas dans /work)" || ko "configuration MCP inattendue"
MJ="$(dx "$P-erin" cat /work/conception/.mcp.json)"
[[ "$(jq -r '.mcpServers | keys | join(",")' <<<"$MJ") $(jq -r '.mcpServers["app-builder"] | "\(.type) \(.url)"' <<<"$MJ")" == "app-builder http $URL_AB" && "$(jq -r '.mcpServers["app-builder"].headers.Authorization' <<<"$MJ")" == "Bearer $J1" ]] \
  && ok "mcp.json : serveur app-builder seul, http, URL d'App Builder, en-tête avec le jeton reçu" || ko "mcp.json inattendu"
unset MJ
# Le service redémarre seul : « déjà accepté » tient (présence du fichier).
dx "$P-erin" pkill -f 'chat/server.js'
sleep 1; attend_sante "$P-erin" 30 8090 >/dev/null || true
ligne "après redémarrage du service seul, GET"                   "200|{\"mode\":\"conception\",\"spec_id\":$SPEC,\"set\":true}" "$(tok erin GET -)"
ligne "après redémarrage du service seul, POST"                  '409|{"error":"already_set"}' "$(tok erin POST "$(corps "$J2" $SPEC)" "${JSON[@]}" -H "$ORIG")"

# ── 11d. Écran de conversation désactivé en conception ──
PAGE="$(cu -H "Cookie: lab_ws_erin=bon" "$GW/ws/erin/_chat/")"
contient "$PAGE" "En conception, Claude Code se lance dans le terminal de VS Code" && ! contient "$PAGE" "app.js" && ! contient "$PAGE" "<script" \
  && ok "conception : GET / affiche « En conception, Claude Code se lance dans le terminal de VS Code », sans script" || ko "page de conception inattendue"
[[ "$(cu -o /dev/null -w '%{http_code}' -H "Cookie: lab_ws_erin=bon" "$GW/ws/erin/_chat/app.js")" == 404 ]] && ok "conception : le script de conversation n'est pas servi (404)" || ko "app.js servi en conception"
WSC="$(cu -o /dev/null -w '%{http_code}' -H "Cookie: lab_ws_erin=bon" -H 'Connection: Upgrade' -H 'Upgrade: websocket' -H 'Sec-WebSocket-Version: 13' \
  -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==' -H "$ORIG" "$GW/ws/erin/_chat/ws")"
[[ "$WSC" == 404 ]] && ok "conception : aucun WebSocket d'agent (404, Origin pourtant admise)" || ko "WebSocket d'agent en conception : $WSC"
[[ "$(cu -o /dev/null -w '%{http_code}' -H "Cookie: lab_ws_erin=bon" "$GW/ws/erin/_chat/healthz")$(cu -o /dev/null -w '%{http_code}' -H "Cookie: lab_ws_erin=bon" "$GW/ws/erin/_chat/activity")" == 200200 ]] \
  && ok "conception : /healthz et /activity restent servis" || ko "conception : /healthz ou /activity KO"
dx "$P-erin" pgrep -f claude-agent-acp >/dev/null && ko "un agent ACP tourne en conception" || ok "aucun agent ACP lancé en conception"
PAGEF="$(cu -H "Cookie: lab_ws_frank=bon" "$GW/ws/frank/_chat/")"
contient "$PAGEF" "app.js" && ! contient "$PAGEF" "En conception" && ok "projet : l'écran de conversation reste servi tel quel" || ko "projet : écran de conversation modifié"
LOC="$(cu -o /dev/null -D - -H "Cookie: lab_ws_erin=bon" "$GW/ws/erin/" | tr -d '\r' | awk 'tolower($1)=="location:"{print $2}')"
[[ "$LOC" == "./?workspace=$CONV" ]] && ok "par la passerelle, conception : /ws/erin/ s'ouvre sur CONV (Location: $LOC)" || ko "conception : l'éditeur ne s'ouvre pas sur CONV : $LOC"
LOC="$(cu -o /dev/null -D - -H "Cookie: lab_ws_frank=bon" "$GW/ws/frank/" | tr -d '\r' | awk 'tolower($1)=="location:"{print $2}')"
[[ "$LOC" == "./?folder=/work/frank-app" ]] && ok "par la passerelle, projet : /ws/frank/ s'ouvre toujours sur le dossier (VS Code complet)" || ko "projet : redirection inattendue : $LOC"
[[ "$(cu -o /dev/null -w '%{http_code}' -H "Cookie: lab_ws_frank=bon" "$GW/ws/frank/?workspace=$CONV")" == 200 ]] && ok "par la passerelle : ?workspace=CONV répond 200 (paramètre conservé par la passerelle)" || ko "?workspace=CONV KO par la passerelle"

if [[ $NAVIGATEUR -eq 1 ]] && docker image inspect "$NAV_IMAGE" >/dev/null 2>&1; then
  if runner_libre; then
    mkdir -p "$TMP/captures"; chmod 777 "$TMP/captures"
    docker rm -f "$P-nav" >/dev/null 2>&1
    RN="$(docker run --rm --name "$P-nav" --network "$P-net3" --memory 1500m --cpus 1 --user "$(id -u):$(id -g)" -e HOME=/tmp \
      -v "$ICI/tests:/t:ro" -v "$TMP/captures:/captures" -e CAPTURES=/captures -e NODE_PATH=/app/node_modules \
      -e PAGE_URL="$GW/ws/erin/_chat/" -e COOKIE=lab_ws_erin=bon -e LARGEUR=390 "$NAV_IMAGE" node /t/conception_capture.js 2>&1 | grep '^RESULTAT ' | tail -1 | cut -d' ' -f2-)"
    if [[ -z "$RN" || "$(jq -r 'has("fatal")' <<<"$RN")" == true ]]; then ko "navigateur : aucun résultat ($(jq -r '.fatal // ""' <<<"$RN" 2>/dev/null))"
    else
      [[ "$(jq -r .statut <<<"$RN")" == 200 ]] && contient "$(jq -r .texte <<<"$RN")" "En conception, Claude Code se lance dans le terminal de VS Code" \
        && ok "navigateur (390 px) : le message de conception est affiché" || ko "navigateur : message absent ($(jq -r .texte <<<"$RN"))"
      [[ "$(jq -r '.scripts | length' <<<"$RN")" == 0 && "$(jq -r .sockets <<<"$RN")" == 0 ]] && ok "navigateur : aucun script chargé, aucun WebSocket ouvert" || ko "navigateur : scripts $(jq -c .scripts <<<"$RN"), sockets $(jq -r .sockets <<<"$RN")"
      [[ "$(jq -r '.horsPrefixe | length' <<<"$RN")" == 0 && "$(jq -r '.erreurs | length' <<<"$RN")" == 0 ]] && ok "navigateur : aucune requête hors de /ws/erin/, aucune erreur de page" || ko "navigateur : $(jq -c '{horsPrefixe, erreurs}' <<<"$RN")"
      [[ "$(jq -r .debordement <<<"$RN")" == false && "$(jq -r '.cibles | length' <<<"$RN")" == 0 && "$(jq -r .lienEditeur <<<"$RN")" == "../" ]] \
        && ok "navigateur : pas de défilement horizontal à 390 px, lien « Ouvrir l'éditeur » (../) d'au moins 44 px" || ko "navigateur : mise en page $(jq -c '{debordement, cibles, lienEditeur}' <<<"$RN")"
      if [[ -n "$CAPTURES" ]]; then mkdir -p "$CAPTURES" && cp "$TMP/captures/ecran-chat-conception-390.png" "$CAPTURES/" && info "capture : $CAPTURES/ecran-chat-conception-390.png"; fi
    fi
  else
    ko "le runner du lab est occupé depuis 5 min : capture de l'écran de conception non faite"
  fi
else
  info "capture de l'écran de conception non faite (--sans-navigateur, ou image $NAV_IMAGE absente)"
fi

# ── 11d bis. Disposition « conversation » en navigateur réel (1280 et 390 px, captures) ──
# nav <nom> <largeur> <url relative à la passerelle> <cookie> [VAR=valeur…] → RESULTAT json
nav() {
  local nom="$1" larg="$2" url="$3" cookie="$4"; shift 4
  local ev=(); for v in "$@"; do ev+=(-e "$v"); done
  runner_libre || { echo '{"fatal":"runner occupé"}'; return; }
  docker rm -f "$P-nav" >/dev/null 2>&1
  docker run -d --name "$P-nav" --network "container:$P-gw" --memory 1500m --cpus 1 --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$ICI/tests:/t:ro" -v "$TMP/captures:/captures" -v "$TMP/signal:/signal:ro" -e CAPTURES=/captures -e NODE_PATH=/app/node_modules \
    -e "PAGE_URL=http://localhost:8080$url" -e "COOKIE=$cookie" -e "LARGEUR=$larg" -e "NOM=$nom" "${ev[@]}" "$NAV_IMAGE" node /t/conversation_navigateur.js >/dev/null
}
nav_resultat() { # attend la fin du navigateur (6 min au plus) et rend son RESULTAT
  local i; for i in $(seq 1 360); do docker logs "$P-nav" 2>&1 | grep -q '^RESULTAT ' && break; docker ps -q --filter "name=^$P-nav$" | grep -q . || break; sleep 1; done
  docker logs "$P-nav" 2>&1 | grep '^RESULTAT ' | tail -1 | cut -d' ' -f2-; docker rm -f "$P-nav" >/dev/null 2>&1
}
seule_conversation() { # seule_conversation "<libellé>" <json de releve>
  local l="$1" e="$2"
  if jq -e '.activitybar == false and .sidebar == false and .panel == false and .auxiliarybar == false and .statusbar == false
            and .onglets == ["Claude Code"] and .claude and .boutonComplet and (.debordement | not) and .largeurEditeur >= .largeurFenetre - 16' <<<"$e" >/dev/null; then
    ok "$l : seule la conversation Claude Code est affichée, en pleine largeur ($(jq -r '"\(.largeurEditeur)/\(.largeurFenetre) px"' <<<"$e")), bouton « Ouvrir VS Code complet », sans défilement horizontal"
  else ko "$l : disposition inattendue"; info "$(jq -c 'del(.textesWebviews)' <<<"$e")"; fi
}
if [[ $NAVIGATEUR -eq 1 ]] && docker image inspect "$NAV_IMAGE" >/dev/null 2>&1; then
  mkdir -p "$TMP/captures" "$TMP/signal"; chmod 777 "$TMP/captures" "$TMP/signal"
  # Projet : CONV à 1280 px, puis « Ouvrir VS Code complet » ; CONV à 390 px ; ?folder= (VS Code complet) direct.
  nav projet-conversation-1280 1280 "/ws/frank/?workspace=$CONV" lab_ws_frank=bon CLIC_COMPLET=1; RN="$(nav_resultat)"
  if [[ -z "$RN" || "$(jq -r 'has("fatal")' <<<"$RN")" == true ]]; then ko "projet 1280 px : navigateur sans résultat ($(jq -r '.fatal // ""' <<<"$RN" 2>/dev/null))"
  else
    seule_conversation "projet, ?workspace=CONV, 1280 px" "$(jq -c .avant <<<"$RN")"
    jq -e '.complet.url | test("[?&]folder=/work/frank-app")' <<<"$RN" >/dev/null && jq -e '.complet.activitybar and .complet.statusbar' <<<"$RN" >/dev/null \
      && ok "« Ouvrir VS Code complet » : la même fenêtre passe à ?folder=/work/frank-app, barre d'activité et barre d'état revenues" || { ko "« Ouvrir VS Code complet » inattendu"; info "$(jq -c '.complet | del(.textesWebviews)' <<<"$RN")"; }
    [[ "$(jq -r '.erreurs | length' <<<"$RN")" == 0 ]] && ok "projet 1280 px : aucune erreur de page" || ko "projet 1280 px : erreurs $(jq -c .erreurs <<<"$RN")"
  fi
  nav projet-conversation-390 390 "/ws/frank/?workspace=$CONV" lab_ws_frank=bon; RN="$(nav_resultat)"
  [[ -n "$RN" ]] && seule_conversation "projet, ?workspace=CONV, 390 px" "$(jq -c .avant <<<"$RN")" || ko "projet 390 px : navigateur sans résultat"
  nav projet-complet-1280 1280 "/ws/frank/?folder=/work/frank-app" lab_ws_frank=bon; RN="$(nav_resultat)"
  jq -e '.avant.activitybar and .avant.statusbar and (.avant.onglets | index("Claude Code") | not)' <<<"$RN" >/dev/null 2>&1 \
    && ok "projet, ?folder= (VS Code complet) : disposition habituelle, barre d'activité et barre d'état visibles, aucune conversation imposée" || { ko "VS Code complet modifié"; info "$(jq -c '.avant | del(.textesWebviews)' <<<"$RN" 2>/dev/null)"; }
  [[ "$(REGLAGES_F)" == "$AVANT_F" ]] && ok "réglages utilisateur de la maison (settings.json) inchangés après CONV et VS Code complet (sha256)" || ko "les réglages utilisateur de la maison ont changé"
  # Conception : « En attente d'App Builder… », puis la conversation dès la remise du jeton.
  for EL in jade:1280 kim:390; do
    U="${EL%%:*}"; L="${EL#*:}"; JX="$(faux_jeton)"; rm -f "$TMP/signal/jeton"
    mkdir -p "$TMP/maison-$U"
    docker run -d --name "$P-$U" --network "$P-net3" "${MOTEUR[@]}" -v "$TMP/maison-$U:/home/coder" "${TMPFS_W[@]}" "${TMPFS_R[@]}" \
      -e "LAB_UID=$U" -e LAB_WS_MODE=conception -e "LAB_DESIGN_SPEC_ID=$SPEC" -e "LAB_APP_BUILDER_MCP_URL=$URL_AB" "$IMAGE" >/dev/null
    attend_sante "$P-$U" 90 >/dev/null; attend_sante "$P-$U" 30 8090 >/dev/null
    nav "conception-$L" "$L" "/ws/$U/" "lab_ws_$U=bon" SIGNAL=jeton
    for _ in $(seq 1 240); do docker logs "$P-nav" 2>&1 | grep -q '^ACTION jeton' && break; docker ps -q --filter "name=^$P-nav$" | grep -q . || break; sleep 1; done
    R="$(cu -w '|%{http_code}' -X POST -H "Cookie: lab_ws_$U=bon" -H "$ORIG" "${JSON[@]}" --data-binary "$(corps "$JX" $SPEC)" "$GW/ws/$U/_chat/api/app-builder-token")"
    touch "$TMP/signal/jeton"
    RN="$(nav_resultat)"
    if [[ -z "$RN" || "$(jq -r 'has("fatal")' <<<"$RN")" == true ]]; then ko "conception $L px : navigateur sans résultat ($(jq -r '.fatal // ""' <<<"$RN" 2>/dev/null))"
    else
      jq -e '.avant.attente and (.avant.claude | not) and .avant.activitybar == false and .avant.sidebar == false and .avant.statusbar == false and (.avant.debordement | not)' <<<"$RN" >/dev/null \
        && ok "conception $L px, avant la remise : « En attente d'App Builder… », aucune conversation, rien d'autre à l'écran" || { ko "conception $L px : attente inattendue"; info "$(jq -c '.avant | del(.textesWebviews)' <<<"$RN")"; }
      [[ "${R##*|}" == 204 ]] && ok "conception $L px : jeton remis pendant l'attente (204)" || ko "conception $L px : remise du jeton ${R##*|}"
      seule_conversation "conception $L px, après la remise (sans recharger la page)" "$(jq -c .apres <<<"$RN")"
    fi
    docker rm -f "$P-$U" >/dev/null 2>&1
  done
  if [[ -n "$CAPTURES" ]]; then mkdir -p "$CAPTURES" && cp "$TMP/captures/"*.png "$CAPTURES/" 2>/dev/null; info "captures : $CAPTURES ($(ls "$TMP/captures" | tr '\n' ' '))"; fi
else
  info "disposition « conversation » non vérifiée en navigateur (--sans-navigateur, ou image $NAV_IMAGE absente)"
fi

# ── 11e. lab-conception, dans ses trois cas, avec un FAUX claude dans le PATH d'essai ──
# Le faux affiche ses arguments et la PRÉSENCE de APP_BUILDER_MCP_TOKEN (et s'il égale le
# fichier), jamais sa valeur. Il vit dans /tmp du conteneur : aucun montage en plus.
FAUX_CLAUDE='#!/bin/sh
echo "FAUX-CLAUDE args: $*"
if [ -n "${APP_BUILDER_MCP_TOKEN:-}" ]; then echo "FAUX-CLAUDE jeton: present"; else echo "FAUX-CLAUDE jeton: absent"; fi
[ "${APP_BUILDER_MCP_TOKEN:-}" = "$(cat /run/lab-conception/app-builder-token 2>/dev/null)" ] && echo "FAUX-CLAUDE jeton: egal-au-fichier"
echo "FAUX-CLAUDE pid: $$"
echo "FAUX-CLAUDE cwd: $(pwd)"'
for c in "$P-erin" "$P-frank"; do dx -i "$c" sh -c "mkdir -p /tmp/faux && cat > /tmp/faux/claude && chmod 755 /tmp/faux/claude" <<<"$FAUX_CLAUDE"; done
lc() { local c="$1"; shift; dx "$@" "$c" bash -c 'PATH=/tmp/faux:$PATH lab-conception' 2>&1; }
R="$(lc "$P-frank")"; RC=$?
[[ $RC -eq 1 ]] && contient "$R" "pas ouvert en conception" && ! contient "$R" "FAUX-CLAUDE" && ok "lab-conception hors conception : message fixe, code 1, claude non lancé" || { ko "lab-conception hors conception : code $RC"; info "$R"; }
# Jeton absent : un second espace en conception, neuf (même image, autre maison).
mkdir -p "$TMP/maison-gina"
docker run -d --name "$P-gina" --network "$P-net3" "${MOTEUR[@]}" -v "$TMP/maison-gina:/home/coder" "${TMPFS_W[@]}" "${TMPFS_R[@]}" \
  -e LAB_UID=gina -e LAB_WS_MODE=conception -e LAB_DESIGN_SPEC_ID=7 -e "LAB_APP_BUILDER_MCP_URL=$URL_AB" "$IMAGE" >/dev/null
if attend_sante "$P-gina" 90 >/dev/null; then
  dx -i "$P-gina" sh -c "mkdir -p /tmp/faux && cat > /tmp/faux/claude && chmod 755 /tmp/faux/claude" <<<"$FAUX_CLAUDE"
  R="$(lc "$P-gina")"; RC=$?
  [[ $RC -eq 1 && "$R" == "Pas encore relié : cliquez « Concevoir avec Claude Code » dans App Builder" ]] && ok "lab-conception sans jeton : « Pas encore relié… », code 1, claude non lancé" || { ko "lab-conception sans jeton : code $RC"; info "$R"; }
else ko "second espace en conception (gina) KO"; fi
docker rm -f "$P-gina" >/dev/null 2>&1
R="$(lc "$P-erin")"; RC=$?
[[ $RC -eq 0 && "$(grep '^FAUX-CLAUDE args:' <<<"$R")" == "FAUX-CLAUDE args: " ]] && contient "$R" "FAUX-CLAUDE cwd: /work/conception" \
  && ok "lab-conception relié : exec claude SANS argument dans /work/conception (configuration de projet, approuvée par l'utilisateur ; pas de --mcp-config ni de --dangerously-skip-permissions ; aucune invite envoyée)" || { ko "lab-conception relié : code $RC"; info "$R"; }
contient "$R" "FAUX-CLAUDE jeton: present" && contient "$R" "FAUX-CLAUDE jeton: egal-au-fichier" && ok "APP_BUILDER_MCP_TOKEN posé pour claude, égal au jeton reçu" || ko "jeton non transmis à claude"
contient "$R" "Pour commencer, tapez :  /mcp__app-builder__concevoir $SPEC" && ok "lab-conception affiche la commande à taper (/mcp__app-builder__concevoir $SPEC)" || ko "commande de départ non affichée"
contient "$R" "$J1" && ko "lab-conception affiche le jeton" || ok "lab-conception n'affiche pas le jeton"
PIDL="$(grep '^FAUX-CLAUDE pid:' <<<"$R" | awk '{print $3}')"
contient "$(dx "$P-erin" bash -c 'echo $$; PATH=/tmp/faux:$PATH; exec lab-conception' 2>&1)" "FAUX-CLAUDE pid: " && ok "lab-conception remplace son processus par claude (exec)" || ko "exec non constaté"
info "(pid du faux claude au premier lancement : ${PIDL:-?})"
R="$(dx "$P-erin" lab-conception --en-trop 2>&1)"; [[ $? -eq 2 ]] && ok "lab-conception avec un argument : usage, code 2" || ko "lab-conception avec un argument : $R"

# ── 11f. Le jeton n'est QUE dans /run/lab-conception ──
T="$(grep -rlF -- "$J1" "$HE" "$HF" 2>/dev/null)"; [[ -z "$T" ]] && ok "jeton absent de la maison (et de celle de l'espace projet)" || ko "jeton dans : $T"
T="$(dx "$P-erin" sh -c "grep -rlF -- '$J1' /work /tmp /home/coder /opt/lab /etc 2>/dev/null")"; [[ -z "$T" ]] && ok "jeton absent de /work, /tmp, /home/coder, /opt/lab, /etc dans l'espace" || ko "jeton dans : $T"
T="$(dx "$P-erin" sh -c "for f in /proc/[0-9]*/environ; do tr '\\0' '\\n' < \$f 2>/dev/null | grep -qF -e '$J1' -e APP_BUILDER_MCP_TOKEN && echo \$f; done")"
NPROC="$(dx "$P-erin" sh -c 'ls -d /proc/[0-9]*/environ | wc -l')"
[[ -z "$T" ]] && ok "jeton (et APP_BUILDER_MCP_TOKEN) absent de /proc/*/environ de tous les processus de l'espace ($NPROC, dont code-server et le service)" || ko "jeton dans l'environnement de : $T"
dx "$P-erin" sh -c 'for p in $(pgrep -f "code-server --config") $(pgrep -f chat/server.js); do test -r /proc/$p/environ || exit 1; done' && ok "… et ces environnements étaient bien lisibles (contrôle effectif)" || ko "environnements de code-server/service illisibles : contrôle sans valeur"
T="$(for c in "$P-erin" "$P-gw" "$P-auth" "$P-frank"; do docker logs "$c" 2>&1 | grep -lF -- "$J1" >/dev/null && echo "$c"; done)"
T2="$(for c in "$P-erin" "$P-gw" "$P-auth" "$P-frank"; do docker logs "$c" 2>&1 | grep -F -- abt_ >/dev/null && echo "$c"; done)"
[[ -z "$T$T2" ]] && ok "aucun jeton, ni même le préfixe abt_, dans les journaux (espace, passerelle, faux moteur)" || ko "jeton ou préfixe journalisé par : $T $T2"
dx "$P-erin" sh -c "grep -rlF -- '$J1' /home/coder/.local/share/code-server 2>/dev/null" | grep -q . && ko "jeton dans les données de code-server" || ok "jeton absent des données de code-server"
grep -q "jeton App Builder reçu" <<<"$(docker logs "$P-erin" 2>&1)" && ok "journal : la réception est notée, sans valeur" || ko "réception non journalisée"

# ── 11g. Le vrai binaire claude : version et liste des serveurs MCP (aucun identifiant) ──
[[ "$(SOMMES_E)" == "$AVANT_E" ]] && ok "avant tout lancement de claude : maison toujours inchangée (sha256)" || ko "maison modifiée"
V="$(dx "$P-erin" claude --version 2>&1 | head -1)"; [[ -n "$V" && "$V" != *rror* ]] && ok "claude --version : $V" || ko "claude --version : $V"
# claude mcp list : app-builder en conception seulement, après la remise seulement ; « en attente
# d'approbation » — c'est l'utilisateur qui l'approuve au lancement de claude.
ML="$(dx -w /work/conception "$P-erin" timeout 90 claude mcp list 2>&1)"
contient "$ML" "app-builder: $URL_AB (HTTP)" && contient "$ML" "Pending approval" \
  && ok "claude mcp list (conception, jeton remis) : app-builder vu, « Pending approval » (approbation laissée à l'utilisateur)" || { ko "claude mcp list (conception) : app-builder absent"; info "$(sed "s/$J1/<jeton>/g" <<<"$ML" | tail -4)"; }
contient "$ML" "$J1" && ko "claude mcp list affiche le jeton" || ok "claude mcp list n'affiche pas le jeton"
contient "$ML" "lab:" && info "entrée « lab » de ~/.claude.json : $(grep '^lab:' <<<"$ML" | sed "s/$J1/<jeton>/g")"
contient "$ML" "lab: https://lab.exemple.test/mcp" && ok "l'entrée « lab » de ~/.claude.json (sans LAB_MCP_TOKEN) est listée sans bloquer claude ni app-builder" || info "l'entrée « lab » n'apparaît pas dans la liste"
mkdir -p "$TMP/maison-ines"
docker run -d --name "$P-ines" --network "$P-net3" "${MOTEUR[@]}" -v "$TMP/maison-ines:/home/coder" "${TMPFS_W[@]}" "${TMPFS_R[@]}" \
  -e LAB_UID=ines -e LAB_WS_MODE=conception -e LAB_DESIGN_SPEC_ID=8 -e "LAB_APP_BUILDER_MCP_URL=$URL_AB" "$IMAGE" >/dev/null
attend_sante "$P-ines" 90 >/dev/null
ML="$(dx -w /work/conception "$P-ines" timeout 90 claude mcp list 2>&1)"
! contient "$ML" "app-builder" && ok "claude mcp list (conception, jeton PAS encore remis) : aucun app-builder" || ko "app-builder visible avant la remise : $ML"
docker rm -f "$P-ines" >/dev/null 2>&1
ML="$(dx -w /work/frank-app "$P-frank" timeout 90 claude mcp list 2>&1)"
! contient "$ML" "app-builder" && ok "claude mcp list (projet) : aucun app-builder" || ko "app-builder visible dans un espace projet : $ML"
unset ML

docker rm -f "$P-erin" "$P-frank" "$P-gw" "$P-auth" "$P-nav" >/dev/null 2>&1
docker network rm "$P-net3" >/dev/null 2>&1
