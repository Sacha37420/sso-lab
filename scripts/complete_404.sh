#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# complete_404.sh — régénère la page 404 du lab (vitrine publique des applications)
#
#   sso-lab/fallback/404.template.html   le design, à éditer à la main
#   sso-lab/fallback/html/404.html       la page servie, GÉNÉRÉE (hors git)
#
# Qui y figure :
#   • toute app DÉPLOYÉE (<LAB_STATE_DIR>/deployed/<app>.json) qui a un front, d'elle-même, avec
#     le nom et la description de son module (lab-module.json, sinon modules/<app>.json) ;
#   • SAUF un projet privé (« update = none » dans .gitmodules), la page étant servie sans
#     authentification, et toute app masquée par une ligne « !<app> » de .app-descriptions ;
#   • une ligne « app|Nom|Description|[lien] » de .app-descriptions fixe le texte, et publie
#     aussi un projet privé.
#
# Joué après chaque déploiement (setup_unit.sh), chaque retrait (app-remove.sh) et chaque nuit
# (backup.sh). Le dossier est monté dans le conteneur `fallback` : effet immédiat.
#
# Usage : bash scripts/complete_404.sh [--dry-run|--check]
#           --dry-run   liste les apps retenues sans rien écrire
#           --check     code 1 si la page servie n'est pas à jour
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/registry.sh
source "$SCRIPT_DIR/lib/registry.sh"

MODE="${1:-ecrire}"
case "$MODE" in ecrire|--dry-run|--check) ;; *) echo "Usage : bash scripts/complete_404.sh [--dry-run|--check]" >&2; exit 2 ;; esac

exec python3 -I "$SCRIPT_DIR/lib/vitrine.py" "$(registry_root)" "$(registry_state_dir)" "$MODE"
