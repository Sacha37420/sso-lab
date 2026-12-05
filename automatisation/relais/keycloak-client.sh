#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# automatisation/relais/keycloak-client.sh — identité Keycloak du relais.
# Contrat « relais », interface I8 (lot 2).
#
# Usage :
#   bash automatisation/relais/keycloak-client.sh            applique, puis vérifie tout
#   bash automatisation/relais/keycloak-client.sh --check    ne modifie rien, dit ce qui manque
#
# Code : 0 = tout est conforme (après application, sans --check) ;
#        1 = quelque chose manque, diffère ou a échoué (le message dit quoi) ;
#        2 = erreur d'usage.
#
# Ce qu'il pose dans le realm `ssolab`, chaque étape idempotente (constater, créer si
# absent, corriger si différent ; rejouer sur un état conforme n'écrit rien) :
#   1. client `lab-relais` : public, seul le flux « device » (RFC 8628) est ouvert —
#      ni flux standard, ni mot de passe direct, ni implicite, ni compte de service,
#      aucune URI de retour ni origine web ;
#   2. scope `offline_access` rattaché au client en scope OPTIONNEL : l'orchestrateur
#      demande `scope=openid offline_access` et obtient un jeton hors-ligne, qui survit
#      au plafond de session SSO (un jeton de rafraîchissement ordinaire meurt avec la
#      session). Les scopes par défaut posés par Keycloak à la création ne sont pas
#      touchés ;
#   3. mapper `groups` (même configuration que scripts/create-app-client.sh) ;
#   4. rôle realm `lab-relais-access` ;
#   5. ce rôle donné DIRECTEMENT à l'utilisateur `relais` (compte LDAP créé par
#      add-user.sh, groupe `developers` seul). Pas à un groupe : le contrat (§7) exclut
#      tout nouveau groupe LDAP, et donner le rôle à `developers` ouvrirait le client à
#      tous les développeurs. L'utilisateur absent est une erreur (rien n'est créé ici) ;
#   6. flow navigateur `require-lab-relais`, à la structure EXACTE du Verrou 1 de
#      CLAUDE.md (authentification encapsulée dans un sous-flow REQUIRED, barrière
#      frère CONDITIONAL). Un flow existant est VÉRIFIÉ, jamais « réparé » : recréer un
#      flow lié à un client actif est un geste humain ;
#   7. liaison `authenticationFlowBindingOverrides.browser` du client vers ce flow,
#      relue après coup.
#
# Pourquoi kcadm par `docker exec keycloak` et l'adresse interne : les appels
# d'administration ne passent jamais par l'URL publique (pas toujours de hairpin NAT,
# et le jeton admin reste dans le conteneur). Le mot de passe admin n'est jamais sur
# une ligne de commande ni dans un fichier : il passe par la variable KC_CLI_PASSWORD,
# posée dans l'environnement de la seule commande `docker exec` (kcadm 26 la lit).
# `--no-config` : kcadm n'écrit aucun fichier de session.
#
# Racine du lab : deux niveaux au-dessus de ce dossier, ou RELAIS_LAB_ROOT (essais).
# Uid du relais : RELAIS_UID (défaut `relais`).
# Essai rejouable (faux kcadm) : bash automatisation/tests/relais/essai-keycloak.sh
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAB_ROOT="${RELAIS_LAB_ROOT:-$(cd "$SCRIPT_DIR/../.." && pwd)}"
SSO_ENV="$LAB_ROOT/sso-lab/.env"

REALM="ssolab"
RELAIS_UID="${RELAIS_UID:-relais}"
CLIENT_ID="lab-relais"
ROLE="lab-relais-access"
FLOW="require-lab-relais"
F_AUTH="$FLOW-auth"; F_FORMS="$FLOW-forms"; F_OTP="$FLOW-otp"; F_GATE="$FLOW-gate"

MODE="apply"
case "${1:-}" in
  "") ;;
  --check) MODE="check" ;;
  -h|--help) sed -n '2,12p' "${BASH_SOURCE[0]}"; exit 0 ;;
  *) echo "usage : $0 [--check]" >&2; exit 2 ;;
esac
[[ $# -le 1 ]] || { echo "usage : $0 [--check]" >&2; exit 2; }

command -v jq >/dev/null 2>&1 || { echo "✘ jq est requis" >&2; exit 1; }

# Lecture d'une clé du .env : dernière ligne ^CLÉ=, guillemets retirés. Jamais `source`.
_env_val() {
  local file="$1" key="$2" default="${3:-}" val=""
  if [[ -f "$file" ]]; then
    val=$(grep -E "^${key}=" "$file" 2>/dev/null </dev/null | tail -n 1 | cut -d= -f2- \
          | sed "s/^[[:space:]]*//; s/[[:space:]]*$//; s/^['\"]//; s/['\"]$//")
  fi
  printf '%s' "${val:-$default}"
}

[[ -f "$SSO_ENV" ]] || { echo "✘ $SSO_ENV introuvable" >&2; exit 1; }
ADMIN_USER="$(_env_val "$SSO_ENV" KEYCLOAK_ADMIN admin)"
ADMIN_PASS="$(_env_val "$SSO_ENV" KEYCLOAK_ADMIN_PASSWORD "")"
[[ -n "$ADMIN_PASS" ]] || { echo "✘ KEYCLOAK_ADMIN_PASSWORD vide dans sso-lab/.env" >&2; exit 1; }

ERRF="$(mktemp)" || exit 1
trap 'rm -f "$ERRF"' EXIT

# ── kcadm ────────────────────────────────────────────────────────────────────
# _kc <commande> [args…] : stdin est transmis (corps JSON pour -f -).
_kc() {
  local cmd="$1"; shift
  KC_CLI_PASSWORD="$ADMIN_PASS" timeout 60 \
    docker exec -i -e KC_CLI_PASSWORD keycloak /opt/keycloak/bin/kcadm.sh "$cmd" \
      --no-config --server http://localhost:8080 --realm master --user "$ADMIN_USER" "$@" \
      2>"$ERRF"
}
_kc_err() {  # dernière ligne d'erreur de kcadm, sans rien qui ressemble à un secret
  tail -n 1 "$ERRF" 2>/dev/null | cut -c1-200
}
# lecture : kget <uri> [args…] → JSON sur stdout ; code ≠ 0 en cas d'échec
kget() { _kc get "$@" -r "$REALM" </dev/null; }
# écriture : kput <commande> <uri> <corps|-> [args…]
kwrite() {
  local cmd="$1" uri="$2" body="$3"; shift 3
  if [[ "$body" == "-" ]]; then
    _kc "$cmd" "$uri" -r "$REALM" "$@" </dev/null
  else
    printf '%s' "$body" | _kc "$cmd" "$uri" -r "$REALM" -f - "$@"
  fi
}

ECHEC=0
ok()   { echo "  ✓ $*"; }
ko()   { echo "  ✘ $*"; ECHEC=1; }
act()  { echo "  → $*"; }
warn() { echo "  ⚠ $*"; }
fail_kc() { ko "$1 : $(_kc_err)"; }

# ── État lu ──────────────────────────────────────────────────────────────────
CLIENT_JSON=""; CLIENT_UUID=""
load_client() {
  local all
  CLIENT_JSON=""; CLIENT_UUID=""
  all="$(kget clients -q "clientId=$CLIENT_ID")" || { fail_kc "lecture des clients"; return 1; }
  CLIENT_JSON="$(jq -c --arg c "$CLIENT_ID" '[.[] | select(.clientId == $c)] | .[0] // empty' <<<"$all")"
  CLIENT_UUID="$(jq -r '.id // empty' <<<"${CLIENT_JSON:-null}")"
  return 0
}

# Champs attendus du client (comparés un par un ; le reste n'est pas touché).
CLIENT_ATTENDU="$(jq -cn --arg c "$CLIENT_ID" '{
  clientId: $c, protocol: "openid-connect", publicClient: true,
  standardFlowEnabled: false, directAccessGrantsEnabled: false,
  implicitFlowEnabled: false, serviceAccountsEnabled: false,
  redirectUris: [], webOrigins: [],
  attributes: {"oauth2.device.authorization.grant.enabled": "true"} }')"

client_ecarts() {  # liste des champs qui diffèrent (vide = conforme)
  jq -r --argjson a "$CLIENT_ATTENDU" '
    . as $c
    | ([$a | to_entries[] | select(.key != "attributes") | .key
        | select($c[.] != $a[.])]
       + (if ($c.attributes["oauth2.device.authorization.grant.enabled"] // "") != "true"
          then ["attributes.oauth2.device.authorization.grant.enabled"] else [] end))
    | join(", ")' <<<"$CLIENT_JSON"
}

# ── 1. Client ────────────────────────────────────────────────────────────────
etape_client() {
  load_client || return 1
  if [[ -z "$CLIENT_UUID" ]]; then
    if [[ "$MODE" == "check" ]]; then ko "client $CLIENT_ID absent"; return 1; fi
    local id
    id="$(kwrite create clients "$CLIENT_ATTENDU" -i)" || { fail_kc "création du client"; return 1; }
    act "client $CLIENT_ID créé"
    load_client || return 1
    [[ -n "$CLIENT_UUID" ]] || { ko "client $CLIENT_ID introuvable après création"; return 1; }
  fi
  local ecarts; ecarts="$(client_ecarts)"
  if [[ -z "$ecarts" ]]; then
    [[ "$MODE" == "check" ]] && ok "client $CLIENT_ID conforme"
    return 0
  fi
  if [[ "$MODE" == "check" ]]; then ko "client $CLIENT_ID : diffère sur $ecarts"; return 1; fi
  local corps
  corps="$(jq -c --argjson a "$CLIENT_ATTENDU" '
    . * ($a | del(.attributes))
    | .attributes = ((.attributes // {}) + $a.attributes)' <<<"$CLIENT_JSON")"
  kwrite update "clients/$CLIENT_UUID" "$corps" -n >/dev/null || { fail_kc "correction du client"; return 1; }
  act "client $CLIENT_ID corrigé ($ecarts)"
  load_client
}

# ── 2. Scope optionnel offline_access ────────────────────────────────────────
etape_scope() {
  [[ -n "$CLIENT_UUID" ]] || { ko "scope offline_access : client absent"; return 1; }
  local scopes sid opt def
  scopes="$(kget client-scopes)" || { fail_kc "lecture des scopes"; return 1; }
  sid="$(jq -r '[.[] | select(.name == "offline_access")] | .[0].id // empty' <<<"$scopes")"
  [[ -n "$sid" ]] || { ko "scope offline_access absent du realm"; return 1; }
  def="$(kget "clients/$CLIENT_UUID/default-client-scopes")" || { fail_kc "lecture des scopes par défaut du client"; return 1; }
  if jq -e --arg s "$sid" 'any(.[]; .id == $s)' <<<"$def" >/dev/null; then
    ko "offline_access est un scope PAR DÉFAUT du client (attendu : optionnel) — à corriger à la main"
    return 1
  fi
  opt="$(kget "clients/$CLIENT_UUID/optional-client-scopes")" || { fail_kc "lecture des scopes optionnels"; return 1; }
  if jq -e --arg s "$sid" 'any(.[]; .id == $s)' <<<"$opt" >/dev/null; then
    [[ "$MODE" == "check" ]] && ok "scope offline_access optionnel sur le client"
    return 0
  fi
  if [[ "$MODE" == "check" ]]; then ko "scope offline_access non rattaché au client"; return 1; fi
  kwrite update "clients/$CLIENT_UUID/optional-client-scopes/$sid" '{}' -n >/dev/null \
    || { fail_kc "rattachement de offline_access"; return 1; }
  act "scope offline_access rattaché (optionnel)"
}

# ── 3. Mapper groups ─────────────────────────────────────────────────────────
MAPPER_ATTENDU='{"name":"groups","protocol":"openid-connect","protocolMapper":"oidc-group-membership-mapper","consentRequired":false,"config":{"full.path":"false","id.token.claim":"true","access.token.claim":"true","claim.name":"groups","userinfo.token.claim":"true"}}'
etape_mapper() {
  [[ -n "$CLIENT_UUID" ]] || { ko "mapper groups : client absent"; return 1; }
  local maps m mid
  maps="$(kget "clients/$CLIENT_UUID/protocol-mappers/models")" || { fail_kc "lecture des mappers"; return 1; }
  m="$(jq -c '[.[] | select(.name == "groups")] | .[0] // empty' <<<"$maps")"
  if [[ -z "$m" ]]; then
    if [[ "$MODE" == "check" ]]; then ko "mapper groups absent"; return 1; fi
    kwrite create "clients/$CLIENT_UUID/protocol-mappers/models" "$MAPPER_ATTENDU" >/dev/null \
      || { fail_kc "création du mapper groups"; return 1; }
    act "mapper groups créé"; return 0
  fi
  if jq -e --argjson a "$MAPPER_ATTENDU" '
       . as $m | .protocolMapper == $a.protocolMapper
       and all($a.config | to_entries[]; ($m.config // {})[.key] == .value)' <<<"$m" >/dev/null; then
    [[ "$MODE" == "check" ]] && ok "mapper groups conforme"
    return 0
  fi
  if [[ "$MODE" == "check" ]]; then ko "mapper groups : configuration différente"; return 1; fi
  mid="$(jq -r '.id' <<<"$m")"
  kwrite update "clients/$CLIENT_UUID/protocol-mappers/models/$mid" \
    "$(jq -c --argjson a "$MAPPER_ATTENDU" '. + ($a | del(.config)) | .config = ((.config // {}) + $a.config)' <<<"$m")" -n \
    >/dev/null || { fail_kc "correction du mapper groups"; return 1; }
  act "mapper groups corrigé"
}

# ── 4. Rôle realm ────────────────────────────────────────────────────────────
etape_role() {
  local roles
  roles="$(kget roles)" || { fail_kc "lecture des rôles"; return 1; }
  if jq -e --arg r "$ROLE" 'any(.[]; .name == $r)' <<<"$roles" >/dev/null; then
    [[ "$MODE" == "check" ]] && ok "rôle $ROLE présent"
    return 0
  fi
  if [[ "$MODE" == "check" ]]; then ko "rôle $ROLE absent"; return 1; fi
  kwrite create roles "$(jq -cn --arg r "$ROLE" '{name: $r, description: "Accès au client lab-relais (utilisateur relais seul)"}')" \
    >/dev/null || { fail_kc "création du rôle $ROLE"; return 1; }
  act "rôle $ROLE créé"
}

# ── 5. Utilisateur relais ────────────────────────────────────────────────────
etape_utilisateur() {
  local users n roles groupes eff
  users="$(kget users -q "username=$RELAIS_UID" -q exact=true)" || { fail_kc "lecture des utilisateurs"; return 1; }
  n="$(jq --arg u "$RELAIS_UID" '[.[] | select(.username == $u)] | length' <<<"$users")"
  if [[ "$n" != "1" ]]; then
    ko "compte LDAP $RELAIS_UID absent : add-user.sh $RELAIS_UID, groupe developers seul"
    return 2
  fi
  # Le rôle ne doit être porté par aucun groupe (contrat §7).
  if groupes="$(kget "roles/$ROLE/groups")"; then
    if [[ "$(jq 'length' <<<"$groupes")" != "0" ]]; then
      ko "rôle $ROLE porté par un groupe ($(jq -r '[.[].name] | join(", ")' <<<"$groupes")) — à retirer à la main"
    fi
  elif [[ "$MODE" == "check" ]]; then
    ko "rôle $ROLE absent (groupes non vérifiables)"
  fi
  roles="$(kget_roles)" || { fail_kc "lecture des rôles de $RELAIS_UID"; return 1; }
  if jq -e --arg r "$ROLE" 'any(.[]; .name == $r)' <<<"$roles" >/dev/null; then
    [[ "$MODE" == "check" ]] && ok "rôle $ROLE donné directement à $RELAIS_UID"
  elif [[ "$MODE" == "check" ]]; then
    ko "rôle $ROLE non donné à $RELAIS_UID"
  else
    _kc add-roles -r "$REALM" --uusername "$RELAIS_UID" --rolename "$ROLE" </dev/null >/dev/null \
      || { fail_kc "attribution de $ROLE à $RELAIS_UID"; return 1; }
    act "rôle $ROLE donné à $RELAIS_UID"
  fi
  # offline_access effectif : avertissement seulement (lecture seule).
  if eff="$(_kc get-roles -r "$REALM" --uusername "$RELAIS_UID" --effective </dev/null)"; then
    if jq -e 'any(.[]; .name == "offline_access")' <<<"$eff" >/dev/null; then
      [[ "$MODE" == "check" ]] && ok "$RELAIS_UID a le rôle effectif offline_access"
    else
      warn "$RELAIS_UID n'a pas le rôle effectif offline_access : pas de jeton hors-ligne possible"
    fi
  else
    warn "rôles effectifs de $RELAIS_UID illisibles : $(_kc_err)"
  fi
  return 0
}
kget_roles() { _kc get-roles -r "$REALM" --uusername "$RELAIS_UID" </dev/null; }

# ── 6. Flow navigateur ───────────────────────────────────────────────────────
# Séquence attendue (ordre de Keycloak : profondeur d'abord) : niveau, sorte, nom, exigence.
FLOW_ATTENDU="$(jq -cn --arg a "$F_AUTH" --arg f "$F_FORMS" --arg o "$F_OTP" --arg g "$F_GATE" '[
  {l:0,k:"flow",n:$a,r:"REQUIRED"},
  {l:1,k:"exec",n:"auth-cookie",r:"ALTERNATIVE"},
  {l:1,k:"exec",n:"identity-provider-redirector",r:"ALTERNATIVE"},
  {l:1,k:"flow",n:$f,r:"ALTERNATIVE"},
  {l:2,k:"exec",n:"auth-username-password-form",r:"REQUIRED"},
  {l:2,k:"flow",n:$o,r:"CONDITIONAL"},
  {l:3,k:"exec",n:"conditional-user-configured",r:"REQUIRED"},
  {l:3,k:"exec",n:"auth-otp-form",r:"REQUIRED"},
  {l:0,k:"flow",n:$g,r:"CONDITIONAL"},
  {l:1,k:"exec",n:"conditional-user-role",r:"REQUIRED"},
  {l:1,k:"exec",n:"deny-access-authenticator",r:"REQUIRED"}]')"
FLOW_UUID=""

flow_lire() {  # → FLOW_UUID, FLOW_TOP (JSON du flow de tête) ; 0 si lu
  local flows
  FLOW_UUID=""; FLOW_TOP=""
  flows="$(kget authentication/flows)" || { fail_kc "lecture des flows"; return 1; }
  FLOW_TOP="$(jq -c --arg a "$FLOW" '[.[] | select(.alias == $a)] | .[0] // empty' <<<"$flows")"
  FLOW_UUID="$(jq -r '.id // empty' <<<"${FLOW_TOP:-null}")"
}

flow_verifier() {  # 0 = conforme ; sinon affiche l'écart
  local execs obtenu cfgid cfg
  if ! jq -e '.providerId == "basic-flow" and .topLevel == true and (.builtIn // false) == false' \
       <<<"$FLOW_TOP" >/dev/null; then
    ko "flow $FLOW non conforme : pas un flow « basic-flow » de tête"; return 1
  fi
  execs="$(kget "authentication/flows/$FLOW/executions")" || { fail_kc "lecture des exécutions"; return 1; }
  obtenu="$(jq -c '[.[] | {l: .level, k: (if .authenticationFlow then "flow" else "exec" end),
                n: (if .authenticationFlow then .displayName else .providerId end), r: .requirement}]' <<<"$execs")"
  if [[ "$(jq -c --argjson e "$FLOW_ATTENDU" '. == $e' <<<"$obtenu")" != "true" ]]; then
    local ecart
    ecart="$(jq -r --argjson e "$FLOW_ATTENDU" '
      def s: if . == null then "(rien)" else "\(.l) \(.k) \(.n) \(.r)" end;
      . as $o | [range(0; ([($o|length), ($e|length)] | max))]
      | map(select($o[.] != $e[.])) | .[0] as $i
      | "position \($i) : obtenu « \($o[$i] | s) », attendu « \($e[$i] | s) »"' <<<"$obtenu")"
    ko "flow $FLOW non conforme au Verrou 1 — $ecart"
    return 1
  fi
  cfgid="$(jq -r '[.[] | select(.providerId == "conditional-user-role")] | .[0].authenticationConfig // empty' <<<"$execs")"
  [[ -n "$cfgid" ]] || { ko "flow $FLOW non conforme : condition de rôle sans configuration"; return 1; }
  cfg="$(kget "authentication/config/$cfgid")" || { fail_kc "lecture de la configuration de la condition"; return 1; }
  if ! jq -e --arg r "$ROLE" '.config.condUserRole == $r and .config.negate == "true"' <<<"$cfg" >/dev/null; then
    ko "flow $FLOW non conforme : condition attendue « pas le rôle $ROLE » (condUserRole=$ROLE, negate=true), obtenu $(jq -c '.config' <<<"$cfg")"
    return 1
  fi
  return 0
}

flow_creer() {
  _sub()  { kwrite create "authentication/flows/$1/executions/flow" \
              "$(jq -cn --arg a "$2" '{alias: $a, type: "basic-flow", provider: "registration-page-form", description: ""}')" >/dev/null \
              || { fail_kc "création du sous-flow $2"; return 1; }; }
  _exec() { kwrite create "authentication/flows/$1/executions/execution" \
              "$(jq -cn --arg p "$2" '{provider: $p}')" >/dev/null \
              || { fail_kc "ajout de l'exécution $2 dans $1"; return 1; }; }
  kwrite create authentication/flows "$(jq -cn --arg a "$FLOW" \
      '{alias: $a, providerId: "basic-flow", topLevel: true, builtIn: false, description: "Accès réservé — client lab-relais"}')" \
      >/dev/null || { fail_kc "création du flow $FLOW"; return 1; }
  _sub "$FLOW" "$F_AUTH"                                   || return 1
  _exec "$F_AUTH" auth-cookie                              || return 1
  _exec "$F_AUTH" identity-provider-redirector             || return 1
  _sub "$F_AUTH" "$F_FORMS"                                || return 1
  _exec "$F_FORMS" auth-username-password-form             || return 1
  _sub "$F_FORMS" "$F_OTP"                                 || return 1
  _exec "$F_OTP" conditional-user-configured               || return 1
  _exec "$F_OTP" auth-otp-form                             || return 1
  _sub "$FLOW" "$F_GATE"                                   || return 1
  _exec "$F_GATE" conditional-user-role                    || return 1
  _exec "$F_GATE" deny-access-authenticator                || return 1

  local execs pair nom req obj
  execs="$(kget "authentication/flows/$FLOW/executions")" || { fail_kc "lecture des exécutions"; return 1; }
  while read -r pair; do
    nom="$(jq -r '.n' <<<"$pair")"; req="$(jq -r '.r' <<<"$pair")"
    obj="$(jq -c --arg m "$nom" '[.[] | select((.authenticationFlow and .displayName == $m)
              or ((.authenticationFlow | not) and .providerId == $m))] | .[0] // empty' <<<"$execs")"
    [[ -n "$obj" ]] || { ko "exécution $nom introuvable après création"; return 1; }
    kwrite update "authentication/flows/$FLOW/executions" "$(jq -c --arg r "$req" '.requirement = $r' <<<"$obj")" -n \
      >/dev/null || { fail_kc "exigence $req sur $nom"; return 1; }
  done < <(jq -c '.[]' <<<"$FLOW_ATTENDU")

  # negate=true : la condition est vraie quand l'utilisateur N'A PAS le rôle → Deny access.
  local cid
  cid="$(jq -r '[.[] | select(.providerId == "conditional-user-role")] | .[0].id // empty' <<<"$execs")"
  [[ -n "$cid" ]] || { ko "exécution conditional-user-role introuvable"; return 1; }
  kwrite create "authentication/executions/$cid/config" \
    "$(jq -cn --arg r "$ROLE" --arg a "cfg-$FLOW" '{alias: $a, config: {condUserRole: $r, negate: "true"}}')" \
    >/dev/null || { fail_kc "configuration de la condition"; return 1; }
  act "flow $FLOW créé (structure du Verrou 1)"
}

etape_flow() {
  flow_lire || return 1
  if [[ -z "$FLOW_UUID" ]]; then
    if [[ "$MODE" == "check" ]]; then ko "flow $FLOW absent"; return 1; fi
    flow_creer || return 1
    flow_lire || return 1
    [[ -n "$FLOW_UUID" ]] || { ko "flow $FLOW introuvable après création"; return 1; }
  fi
  if flow_verifier; then
    [[ "$MODE" == "check" ]] && ok "flow $FLOW conforme au Verrou 1"
    return 0
  fi
  [[ "$MODE" == "apply" ]] && echo "    (non modifié : recréer un flow lié à un client actif est un geste humain)"
  return 1
}

# ── 7. Liaison du flow au client ─────────────────────────────────────────────
etape_liaison() {
  [[ -n "$CLIENT_UUID" && -n "$FLOW_UUID" ]] || { ko "liaison du flow : client ou flow absent"; return 1; }
  load_client || return 1
  local lie; lie="$(jq -r '.authenticationFlowBindingOverrides.browser // empty' <<<"$CLIENT_JSON")"
  if [[ "$lie" == "$FLOW_UUID" ]]; then
    [[ "$MODE" == "check" ]] && ok "flow $FLOW lié au client (navigateur)"
    return 0
  fi
  if [[ "$MODE" == "check" ]]; then ko "flow $FLOW non lié au client (navigateur : ${lie:-aucun})"; return 1; fi
  kwrite update "clients/$CLIENT_UUID" \
    "$(jq -c --arg f "$FLOW_UUID" '.authenticationFlowBindingOverrides = ((.authenticationFlowBindingOverrides // {}) + {browser: $f})' <<<"$CLIENT_JSON")" -n \
    >/dev/null || { fail_kc "liaison du flow au client"; return 1; }
  load_client || return 1
  if [[ "$(jq -r '.authenticationFlowBindingOverrides.browser // empty' <<<"$CLIENT_JSON")" == "$FLOW_UUID" ]]; then
    act "flow $FLOW lié au client"
  else
    ko "liaison du flow non relue sur le client"; return 1
  fi
}

# ── Déroulé ──────────────────────────────────────────────────────────────────
tout() {
  echo "1. client $CLIENT_ID";              etape_client
  echo "2. scope optionnel offline_access"; etape_scope
  echo "3. mapper groups";                  etape_mapper
  echo "4. rôle realm $ROLE";               etape_role
  echo "5. utilisateur $RELAIS_UID";        etape_utilisateur; local u=$?
  if [[ $u -eq 2 ]]; then
    echo "6-7. flow et liaison : non traités (utilisateur absent)"; ECHEC=1; return
  fi
  echo "6. flow $FLOW";                     etape_flow; local f=$?
  if [[ $f -ne 0 && "$MODE" == "apply" ]]; then
    echo "7. liaison navigateur : non traitée (on ne lie pas un flow non conforme)"; ECHEC=1; return
  fi
  echo "7. liaison navigateur";             etape_liaison
}

if [[ "$MODE" == "check" ]]; then
  echo "Vérification (rien n'est modifié) — realm $REALM"
  tout
else
  echo "Application — realm $REALM"
  tout
  if [[ $ECHEC -ne 0 ]]; then
    echo "✘ application incomplète"; exit 1
  fi
  echo "Vérification après application"
  MODE="check"; tout
fi

if [[ $ECHEC -eq 0 ]]; then echo "✓ tout est conforme"; exit 0; fi
echo "✘ non conforme"; exit 1
