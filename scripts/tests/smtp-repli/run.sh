#!/usr/bin/env bash
# scripts/tests/smtp-repli/run.sh — scripts/smtp-repli.sh sur une racine jetable, `docker` et `curl`
# doublés : ne joint ni oauth-hub ni Keycloak. Quelques secondes. Code : 0 = tout passe.
set -uo pipefail
REAL="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
R="$T/lab"; mkdir -p "$R/scripts/lib" "$R/sso-lab" "$T/bin"; E="$R/sso-lab/.env"
cp "$REAL/scripts/smtp-repli.sh" "$R/scripts/"; cp "$REAL"/scripts/lib/{registry,kcadmin}.sh "$R/scripts/lib/"
cat > "$T/bin/docker" <<'D'
#!/bin/bash
echo "docker $*" >> "$T/argv"
case "$1" in inspect) cat "$T/dir" ;; exec) [[ -f "$T/repli" ]] && cat "$T/repli" ;; esac
D
cat > "$T/bin/curl" <<'D'
#!/bin/bash
echo "curl $*" >> "$T/argv"
case "$*" in
  *openid-connect/token*) echo '{"access_token":"jeton"}' ;;
  *PUT*) cat > "$T/put"; printf '%s' "$(cat "$T/code")" ;;
esac
D
chmod +x "$T/bin/"*; export T PATH="$T/bin:$PATH"
PASS=0; FAIL=0
check() { if eval "$2"; then PASS=$((PASS + 1)); echo "  ok   $1"; else FAIL=$((FAIL + 1)); echo "  ÉCHEC $1"; fi; }
init() { printf 'LDAP_ADMIN_PASSWORD=ldap # note\nKEYCLOAK_ADMIN_PASSWORD=adm\nSMTP_HOST=vieux.fr\nSMTP_PORT=25\nSMTP_FROM=faute@x.fr\nSMTP_FROM_DISPLAY=Mon Lab\nSMTP_PASSWORD=ancien\nAUTRE=a=b\n' > "$E"
  chmod 640 "$E"; echo "$R/oauth-hub" > "$T/dir"; echo 204 > "$T/code"; rm -f "$T/put" "$T/argv"; cp "$E" "$T/avant"; repli "${1:-SECRET abcd=1}"; }
repli() { jq -n --arg p "$1" --arg s "${2:-starttls}" '{host:"smtp.y.fr",port:587,security:$s,username:"u@y.fr",from_email:"lab@y.fr",password:$p}' > "$T/repli"; }
run() { bash "$R/scripts/smtp-repli.sh" "$@" > "$T/out" 2>&1; rc=$?; }
v() { grep -E "^$1=" "$E" | cut -d= -f2-; }
intact='cmp -s "$E" "$T/avant" && [[ ! -e "$T/put" ]]'

echo "── recopie"
init; run --check; check "--check : écart signalé, rien écrit" '[[ $rc == 1 ]] && grep -q SMTP_FROM "$T/out" && eval "$intact"'
run; check "code 0" '[[ $rc == 0 ]]'
check ".env : valeurs du repli, clés absentes ajoutées" '[[ "$(v SMTP_HOST) $(v SMTP_PORT) $(v SMTP_FROM) $(v SMTP_USER) $(v SMTP_STARTTLS) $(v SMTP_SSL)" == "smtp.y.fr 587 lab@y.fr u@y.fr true false" && "$(v SMTP_PASSWORD)" == "SECRET abcd=1" ]]'
check ".env : le reste intact, droits gardés" 'diff <(grep -v "^SMTP_[HPFUS]" "$E") <(grep -v "^SMTP_[HPFUS]" "$T/avant") > /dev/null && [[ "$(v SMTP_FROM_DISPLAY)" == "Mon Lab" && "$(stat -c %a "$E")" == 640 ]]'
check "Keycloak : smtpServer seul, complet" '[[ "$(jq -c . "$T/put")" == "{\"smtpServer\":{\"host\":\"smtp.y.fr\",\"port\":\"587\",\"from\":\"lab@y.fr\",\"fromDisplayName\":\"Mon Lab\",\"starttls\":\"true\",\"ssl\":\"false\",\"auth\":\"true\",\"user\":\"u@y.fr\",\"password\":\"SECRET abcd=1\"}}" ]]'
check "secrets : ni affichés, ni en argument" '! grep -qE "SECRET|jeton|adm$" "$T/out" "$T/argv"'
run --check; check "--check après recopie : code 0" '[[ $rc == 0 ]]'
i="$(stat -c %i "$E")"; run; check "rejoué : .env non réécrit" '[[ $rc == 0 && "$(stat -c %i "$E")" == "$i" ]]'
init; repli x ssl; run --env-only; check "--env-only, SSL : Keycloak non appelé" '[[ $rc == 0 && "$(v SMTP_SSL) $(v SMTP_STARTTLS)" == "true false" && ! -e "$T/put" ]]'
echo "── rien ne change quand…"
init; echo null > "$T/repli"; run; check "aucun repli : code 3" '[[ $rc == 3 ]] && eval "$intact"'
init; rm "$T/repli"; run; check "oauth-hub illisible : code 1" '[[ $rc == 1 ]] && eval "$intact"'
init; echo '{"host":1' > "$T/repli"; run; check "réponse inattendue : code 1" '[[ $rc == 1 ]] && eval "$intact"'
init; echo /ailleurs/oauth-hub > "$T/dir"; run; check "oauth-hub d'une autre racine : code 3, rien lu" '[[ $rc == 3 ]] && eval "$intact" && ! grep -q "docker exec" "$T/argv"'
for p in 'a#b' 'a"b' "a'b" 'a$b' 'a\b' ' ab' $'a\nSMTP_HOST=z'; do init "$p"; run; check "mot de passe que le .env ne garde pas (${p@Q}) : refusé" '[[ $rc == 1 ]] && eval "$intact"'; done
init; echo 500 > "$T/code"; run; check "Keycloak en erreur : code 1" '[[ $rc == 1 ]] && grep -q "HTTP 500" "$T/out"'
init; run --autre; check "argument inconnu : code 2" '[[ $rc == 2 ]] && eval "$intact"'
echo "── client d'envoi des apps"
G="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)/_templates"
check "lab_mail.py identique dans les deux gabarits, et au sha256 de son test" 'cmp -s "$G/django-angular/backend/api/lab_mail.py" "$G/django-only/api/lab_mail.py" && grep -q "$(sha256sum "$G/django-only/api/lab_mail.py" | cut -d" " -f1)" "$G/django-angular/backend/api/tests/test_lab_mail.py"'
echo "$PASS ok, $FAIL échec(s)"; [[ $FAIL == 0 ]]
