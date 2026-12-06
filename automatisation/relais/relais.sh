#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# automatisation/relais/relais.sh — chef d'orchestre du relais (contrat chantiers/relais v1).
#
#   bash automatisation/relais/relais.sh tourner          boucle permanente (lab-relais.service)
#   bash automatisation/relais/relais.sh une-fois         sources, suivis, au plus un élément
#   bash automatisation/relais/relais.sh etat [--json]    état courant (<LAB_STATE_DIR>/relais/etat.json)
#   bash automatisation/relais/relais.sh verifier         ce qui manque pour tourner ; 0 = rien
#   bash automatisation/relais/relais.sh oublier <id>     un élément fait pourra revenir dans la file
#   bash automatisation/relais/relais.sh connexion [--check]   = connexion.sh
#
# Campagne (une app, un budget de sessions, une PR unique) : lancée et arrêtée depuis lab-admin
# (moteur → <état>/relais/campagne/{demande,arret}.json), menée par « tourner » ; « etat » l'affiche.
#
# Mode d'emploi : automatisation/README.md, section « Relais ». Réglages : relais.conf (surchargés par
# l'environnement). Aucune IA dans les décisions : tout est dans relais.py.
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail
ICI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec < /dev/null
umask 077
exec python3 -I "$ICI/relais.py" "$@"
