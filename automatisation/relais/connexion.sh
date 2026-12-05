#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# automatisation/relais/connexion.sh [--check] — identité du relais, contrat relais v1, I8.
#
# Sans option : flux « device » (RFC 8628) du client Keycloak `lab-relais`. Affiche une adresse
# et un code ; on se connecte dans un navigateur EN TANT QUE `relais` (le mot de passe ne passe
# jamais par ce script), puis le jeton de rafraîchissement HORS-LIGNE (scope offline_access) est
# écrit dans <LAB_STATE_DIR>/relais/refresh-token (0600). Le jeton obtenu doit porter
# azp=lab-relais et preferred_username=relais, sinon rien n'est écrit.
# --check : dit si le jeton se rafraîchit encore (code 0) ; le jeton renouvelé remplace l'ancien.
#
# Keycloak est joint par l'adresse interne (RELAIS_KC_URL, défaut http://localhost:8080).
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail
ICI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
umask 077
case "${1:-}" in
  ""|--check) ;;
  *) sed -n '2,13p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2; exit 2 ;;
esac
exec python3 -I "$ICI/relais.py" connexion "$@" < /dev/null
