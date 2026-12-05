#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# automatisation/tests/relais/essai-keycloak.sh — essai de automatisation/relais/keycloak-client.sh
# contre un double de kcadm (faux-kcadm.py). Contrat « relais », I8.
#
#   bash automatisation/tests/relais/essai-keycloak.sh      code 0 = vert
#   RELAIS_ESSAI_GARDER=1 …                                  garde le dossier d'essai
#
# Rien de réel : un faux `docker` en tête du PATH ne sait faire que
# `docker exec [-i] [-e VAR]… keycloak /opt/keycloak/bin/kcadm.sh …` et appelle le double ;
# un faux lab (RELAIS_LAB_ROOT) porte un sso-lab/.env factice. Dépendances : bash, python3, jq.
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail
ICI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RACINE="$(cd "$ICI/../../.." && pwd)"
SCRIPT="$RACINE/automatisation/relais/keycloak-client.sh"
FAUX="$ICI/faux-kcadm.py"

T="$(mktemp -d "${TMPDIR:-/tmp}/essai-relais-kc.XXXXXX")"
[[ "${RELAIS_ESSAI_GARDER:-}" == "1" ]] || trap 'rm -rf "$T"' EXIT

PASS=0; FAIL=0
ok() { PASS=$((PASS + 1)); echo "  ✔ $*"; }
ko() { FAIL=$((FAIL + 1)); echo "  ✘ $*"; }
verif() { local m="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$m"; else ko "$m"; fi; }

MDP='Mdp-Factice_9fK2#zz'
mkdir -p "$T/lab/sso-lab" "$T/bin"
cat > "$T/lab/sso-lab/.env" <<EOF
KEYCLOAK_ADMIN=ancien
KEYCLOAK_ADMIN_PASSWORD=pas-celui-ci
KEYCLOAK_ADMIN=admin
KEYCLOAK_ADMIN_PASSWORD="$MDP"
EOF

# Faux docker : uniquement docker exec … keycloak /opt/keycloak/bin/kcadm.sh …
cat > "$T/bin/docker" <<'EOF'
#!/usr/bin/env bash
[[ "${1:-}" == "exec" ]] || { echo "faux docker : seule « docker exec » est permise ($*)" >&2; exit 97; }
shift
envs=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    -i) shift ;;
    -e) [[ "$2" == *=* ]] && { echo "faux docker : -e VAR=valeur refusé (valeur en argument)" >&2; exit 97; }
        [[ -n "${!2+x}" ]] && envs+=("$2=${!2}"); shift 2 ;;
    -*) echo "faux docker : option $1 non permise" >&2; exit 97 ;;
    *) break ;;
  esac
done
[[ "${1:-}" == "keycloak" && "${2:-}" == "/opt/keycloak/bin/kcadm.sh" ]] \
  || { echo "faux docker : cible non permise ($1 $2)" >&2; exit 97; }
shift 2
exec env -i PATH="/usr/bin:/bin" FAUX_KC_ETAT="$FAUX_KC_ETAT" FAUX_KC_JOURNAL="$FAUX_KC_JOURNAL" \
  FAUX_KC_MDP_ATTENDU="$FAUX_KC_MDP_ATTENDU" "${envs[@]}" python3 "$FAUX_KCADM" "$@"
EOF
chmod +x "$T/bin/docker"

export PATH="$T/bin:$PATH" RELAIS_LAB_ROOT="$T/lab" FAUX_KCADM="$FAUX" FAUX_KC_MDP_ATTENDU="$MDP"
export FAUX_KC_ETAT="$T/etat.json" FAUX_KC_JOURNAL="$T/journal.jsonl"

SORTIE="$T/sortie.txt"; TOUTES="$T/toutes-sorties.txt"; JOURNAL_TOTAL="$T/journal-total.jsonl"; : > "$TOUTES"; : > "$JOURNAL_TOTAL"
lancer() {  # lancer [--check] → CODE, sortie dans $SORTIE ; remet le journal à zéro avant
  : > "$FAUX_KC_JOURNAL"
  bash "$SCRIPT" "$@" > "$SORTIE" 2>&1 </dev/null; CODE=$?
  cat "$SORTIE" >> "$TOUTES"; cat "$FAUX_KC_JOURNAL" >> "$JOURNAL_TOTAL"
}
ecritures() {  # nombre d'appels d'écriture dans le journal du dernier lancement
  jq -s '[.[] | select(.argv[0] | IN("create","update","delete","add-roles","remove-roles"))] | length' "$FAUX_KC_JOURNAL"
}
init() { python3 "$FAUX" --initialiser "$FAUX_KC_ETAT" "$@"; }
etat() { jq "$@" "$FAUX_KC_ETAT"; }
empreinte() { sha256sum "$FAUX_KC_ETAT" | cut -d' ' -f1; }

# Vérifie l'état final complet (contrôles nommés)
verifier_etat() {
  local c; c="$(etat -c '.clients[] | select(.clientId == "lab-relais")')"
  verif "client lab-relais présent" test -n "$c"
  verif "client public, seul le flux device" jq -e '.publicClient == true and .standardFlowEnabled == false
      and .directAccessGrantsEnabled == false and .implicitFlowEnabled == false
      and .serviceAccountsEnabled == false and .protocol == "openid-connect"' <<<"$c"
  verif "attribut oauth2.device.authorization.grant.enabled=true" \
    jq -e '.attributes["oauth2.device.authorization.grant.enabled"] == "true"' <<<"$c"
  verif "redirectUris et webOrigins vides" jq -e '.redirectUris == [] and .webOrigins == []' <<<"$c"
  local cid; cid="$(jq -r .id <<<"$c")"
  verif "offline_access en scope optionnel du client" etat -e --arg c "$cid" \
    '(.client_scopes[] | select(.name == "offline_access") | .id) as $s | (.optional_scopes[$c] | index($s)) != null'
  verif "offline_access absent des scopes par défaut du client" etat -e --arg c "$cid" \
    '(.client_scopes[] | select(.name == "offline_access") | .id) as $s | (.default_scopes[$c] | index($s)) == null'
  verif "scopes par défaut posés à la création intacts" etat -e --arg c "$cid" \
    '[.default_scopes[$c][] as $i | .client_scopes[] | select(.id == $i) | .name] | sort == ["acr","basic","email","profile","roles","web-origins"]'
  verif "mapper groups (oidc-group-membership-mapper, config identique)" etat -e --arg c "$cid" '
    [.mappers[$c][] | select(.name == "groups")] | length == 1 and (.[0] | .protocolMapper == "oidc-group-membership-mapper"
     and .config["full.path"] == "false" and .config["id.token.claim"] == "true"
     and .config["access.token.claim"] == "true" and .config["claim.name"] == "groups"
     and .config["userinfo.token.claim"] == "true")'
  verif "rôle realm lab-relais-access présent" etat -e 'any(.roles[]; .name == "lab-relais-access")'
  verif "rôle donné directement à relais" etat -e '.users[] | select(.username == "relais") | .realmRoles | index("lab-relais-access") != null'
  verif "rôle donné à aucun groupe" etat -e '[.groups[] | select(.realmRoles | index("lab-relais-access"))] | length == 0'
  verif "rôle donné à aucun autre utilisateur" etat -e '[.users[] | select(.username != "relais") | select(.realmRoles | index("lab-relais-access"))] | length == 0'
  local f; f="$(etat -c '.flows[] | select(.alias == "require-lab-relais")')"
  verif "flow require-lab-relais : basic-flow de tête, non intégré" jq -e '.providerId == "basic-flow" and .topLevel == true and .builtIn == false' <<<"$f"
  # Structure exacte : reconstruite depuis l'état (parent, ordre, sorte, nom, exigence, niveau)
  local struct attendu
  struct="$(etat -c --arg r "$(jq -r .id <<<"$f")" '
    . as $e
    | def kids($p): [$e.executions[] | select(.parentFlow == $p)] | sort_by(.index);
      def walk_($p; $l): kids($p)[] as $x
        | if $x.authenticatorFlow then
            ($e.flows[] | select(.id == $x.flowId)) as $sf
            | ("\($l) flow \($sf.alias) \($x.requirement) \($sf.providerId)"), walk_($sf.id; $l + 1)
          else "\($l) exec \($x.authenticator) \($x.requirement)" end;
    [walk_($r; 0)]')"
  attendu='["0 flow require-lab-relais-auth REQUIRED basic-flow","1 exec auth-cookie ALTERNATIVE","1 exec identity-provider-redirector ALTERNATIVE","1 flow require-lab-relais-forms ALTERNATIVE basic-flow","2 exec auth-username-password-form REQUIRED","2 flow require-lab-relais-otp CONDITIONAL basic-flow","3 exec conditional-user-configured REQUIRED","3 exec auth-otp-form REQUIRED","0 flow require-lab-relais-gate CONDITIONAL basic-flow","1 exec conditional-user-role REQUIRED","1 exec deny-access-authenticator REQUIRED"]'
  verif "flow : structure exacte du Verrou 1 (alias, providers, exigences, niveaux)" \
    jq -e --argjson a "$attendu" '. == $a' <<<"$struct"
  verif "condition : condUserRole=lab-relais-access, negate=\"true\"" etat -e '
    (.executions[] | select(.authenticator == "conditional-user-role") | .authenticatorConfig) as $k
    | .configs[] | select(.id == $k) | .config.condUserRole == "lab-relais-access" and .config.negate == "true"'
  verif "liaison authenticationFlowBindingOverrides.browser = id du flow" \
    jq -e --arg f "$(jq -r .id <<<"$f")" '.authenticationFlowBindingOverrides.browser == $f' <<<"$c"
}

echo "── 0. syntaxe"
verif "bash -n keycloak-client.sh" bash -n "$SCRIPT"
verif "bash -n essai-keycloak.sh" bash -n "${BASH_SOURCE[0]}"
verif "python3 -m py_compile faux-kcadm.py" python3 -c "import py_compile,sys; py_compile.compile(sys.argv[1], cfile='$T/f.pyc', doraise=True)" "$FAUX"

echo "── 1. --check sur un realm vide"
init; avant="$(empreinte)"
lancer --check
verif "code 1" test "$CODE" -eq 1
verif "aucune écriture" test "$(ecritures)" -eq 0
verif "état inchangé" test "$(empreinte)" = "$avant"
verif "dit que le client manque" grep -q "✘ client lab-relais absent" "$SORTIE"

echo "── 2. application sur realm vide (relais présent)"
lancer
verif "code 0" test "$CODE" -eq 0
verif "conclut « tout est conforme »" grep -q "✓ tout est conforme" "$SORTIE"
verif "toutes les commandes portent KC_CLI_PASSWORD et --no-config" \
  jq -se 'all(.[]; .kc_cli_password == true and (.argv | index("--no-config")) != null and .code == 0)' "$FAUX_KC_JOURNAL"
verif "toutes les commandes ciblent -r ssolab par l'adresse interne" \
  jq -se 'all(.[]; (.argv | (index("-r") as $i | .[$i+1] == "ssolab")) and (.argv | (index("--server") as $i | .[$i+1] == "http://localhost:8080")))' "$FAUX_KC_JOURNAL"
verif "aucun add-roles vers un groupe (--gname)" bash -c "! grep -q -- '--gname' '$FAUX_KC_JOURNAL'"
verifier_etat

echo "── 3. rejouer sur un état conforme"
avant="$(empreinte)"
lancer
verif "code 0" test "$CODE" -eq 0
verif "zéro écriture" test "$(ecritures)" -eq 0
verif "état inchangé" test "$(empreinte)" = "$avant"

echo "── 4. --check après application"
lancer --check
verif "code 0" test "$CODE" -eq 0
verif "zéro écriture" test "$(ecritures)" -eq 0
verif "sept étapes conformes (✓ client, scope, mapper, rôle, utilisateur, flow, liaison)" \
  test "$(grep -cE '✓ (client lab-relais conforme|scope offline_access optionnel|mapper groups conforme|rôle lab-relais-access présent|rôle lab-relais-access donné directement|flow require-lab-relais conforme|flow require-lab-relais lié)' "$SORTIE")" -eq 7
verif "aucun ✘" bash -c "! grep -q '✘' '$SORTIE'"

echo "── 4b. client existant qui diffère : corrigé, liaison gardée"
cp "$FAUX_KC_ETAT" "$T/conforme.json"
python3 - "$FAUX_KC_ETAT" <<'EOF'
import json, sys
e = json.load(open(sys.argv[1]))
c = [c for c in e["clients"] if c["clientId"] == "lab-relais"][0]
c["directAccessGrantsEnabled"] = True; c["redirectUris"] = ["/*"]
c["attributes"]["oauth2.device.authorization.grant.enabled"] = "false"
json.dump(e, open(sys.argv[1], "w"))
EOF
lancer --check
verif "--check : code 1 et écart nommé" bash -c "[[ $CODE -eq 1 ]] && grep -q 'directAccessGrantsEnabled' '$SORTIE'"
lancer
verif "application : code 0" test "$CODE" -eq 0
verif "une seule écriture (update du client)" test "$(ecritures)" -eq 1
lancer --check; verif "état de nouveau conforme (--check : code 0)" test "$CODE" -eq 0

echo "── 5. utilisateur relais absent"
init --sans-utilisateur
lancer
verif "code 1" test "$CODE" -eq 1
verif "message clair (add-user.sh relais, developers seul)" grep -q "compte LDAP relais absent : add-user.sh relais, groupe developers seul" "$SORTIE"
verif "aucun add-roles tenté" test "$(jq -s '[.[] | select(.argv[0] == "add-roles")] | length' "$FAUX_KC_JOURNAL")" -eq 0
verif "rôle lab-relais-access porté par personne" etat -e '[.users[], .groups[] | select(.realmRoles | index("lab-relais-access"))] | length == 0'
verif "étape 6 non faite (aucun flow require-lab-relais)" etat -e '[.flows[] | select(.alias | startswith("require-lab-relais"))] | length == 0'

alterer() {  # alterer <code python sur e> : part de l'état conforme
  cp "$T/conforme.json" "$FAUX_KC_ETAT"
  python3 - "$FAUX_KC_ETAT" "$1" <<'EOF'
import json, sys
e = json.load(open(sys.argv[1]))
ex = {([f["alias"] for f in e["flows"] if f["id"] == x["flowId"]][0] if x["authenticatorFlow"] else x["authenticator"]): x for x in e["executions"]}
fl = {f["alias"]: f for f in e["flows"]}
exec(sys.argv[2])
json.dump(e, open(sys.argv[1], "w"))
EOF
}
cas_non_conforme() {  # <titre> <code python> <motif attendu dans la sortie>
  echo "── 6. flow existant non conforme : $1"
  alterer "$2"; local avant; avant="$(empreinte)"
  lancer
  verif "code 1" test "$CODE" -eq 1
  verif "signalé « non conforme »" grep -q "flow require-lab-relais non conforme" "$SORTIE"
  verif "écart nommé ($3)" grep -qF -- "$3" "$SORTIE"
  verif "non modifié (zéro écriture, état identique)" bash -c "[[ \$(jq -s '[.[] | select(.argv[0] | IN(\"create\",\"update\",\"delete\",\"add-roles\"))] | length' '$FAUX_KC_JOURNAL') -eq 0 && \$(sha256sum '$FAUX_KC_ETAT' | cut -d' ' -f1) == $avant ]]"
  lancer --check
  verif "--check : code 1" test "$CODE" -eq 1
}
# barrière déplacée dans -forms (contournement par le cookie SSO)
cas_non_conforme "barrière dans -forms" '
g = ex["require-lab-relais-gate"]; g["parentFlow"] = fl["require-lab-relais-forms"]["id"]; g["index"] = 9' \
  "require-lab-relais-gate"
cas_non_conforme "negate à false" '
k = ex["conditional-user-role"]["authenticatorConfig"]
[c for c in e["configs"] if c["id"] == k][0]["config"]["negate"] = "false"' \
  '"negate":"false"'
cas_non_conforme "Cookie en REQUIRED" '
ex["auth-cookie"]["requirement"] = "REQUIRED"' "1 exec auth-cookie REQUIRED"
cas_non_conforme "condition sur un autre rôle" '
k = ex["conditional-user-role"]["authenticatorConfig"]
[c for c in e["configs"] if c["id"] == k][0]["config"]["condUserRole"] = "developers-member"' \
  "developers-member"

cas_non_conforme "negate à false, flow non lié au client" '
k = ex["conditional-user-role"]["authenticatorConfig"]
[c for c in e["configs"] if c["id"] == k][0]["config"]["negate"] = "false"
[c for c in e["clients"] if c["clientId"] == "lab-relais"][0]["authenticationFlowBindingOverrides"] = {}' \
  "non traitée"
verif "flow non conforme jamais lié au client" etat -e '.clients[] | select(.clientId == "lab-relais") | .authenticationFlowBindingOverrides.browser == null'

echo "── 7. aucun secret visible"
verif "journal cumulé non vide" test -s "$JOURNAL_TOTAL"
verif "mot de passe absent de tout argv journalisé" bash -c "! grep -qF -- '$MDP' '$JOURNAL_TOTAL' && jq -se 'all(.[]; .mdp_en_argv == false and .kc_cli_password == true)' '$JOURNAL_TOTAL'"
verif "mot de passe absent de toutes les sorties du script" bash -c "! grep -qF -- '$MDP' '$TOUTES'"
verif "le script lit la DERNIÈRE ligne du .env (admin, pas « ancien »)" bash -c "jq -se 'all(.[]; (.argv | index(\"--user\") as \$i | .[\$i+1]) == \"admin\")' '$JOURNAL_TOTAL'"
verif "le script ne contient pas d'option --password" bash -c "! grep -qE -- '--password|-p \"' '$SCRIPT'"
# Le faux docker refuse toute autre commande (garde-fou de l'essai lui-même)
verif "faux docker : « docker ps » refusé" bash -c "! docker ps"

echo
echo "Total : $PASS réussis, $FAIL en échec"
[[ $FAIL -eq 0 ]]
