#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# tests/auto/run.sh — chantier « automatisation-ui » (contrat v2 : I1, I2 consommée, I5) : essais du moteur.
#
#   bash lab-mcp/tests/auto/run.sh            tests/test_auto.py (≈ 30 s)
#
# NE TOUCHE À RIEN DU LAB : ni `lab-mcp` en service, ni `.lab-state` réel, ni `automatisation/`, ni
# Docker au-delà d'un conteneur jetable. Aucune image construite : l'image du moteur déjà présente
# (LAB_MCP_IMAGE, défaut « lab-mcp-lab-mcp:latest ») avec labmcp/ et tests/ du DOSSIER DE TRAVAIL
# montés en lecture seule. Conteneur `zz-auto-mcp`, `--network none`, sans socket Docker, sans port
# publié. Du dépôt, seul `scripts/` est monté (lecture seule) ; la racine du lab vue par le moteur est un
# dossier factice dans le conteneur, avec un FAUX auto.sh (tests/auto/faux_auto.py, sorties d'I2).
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MCP="$(cd "$HERE/../.." && pwd)"
DEV="$(cd "$MCP/.." && pwd)"
ENGINE_IMAGE="${LAB_MCP_IMAGE:-lab-mcp-lab-mcp:latest}"
P="zz-auto-mcp"

docker image inspect "$ENGINE_IMAGE" > /dev/null 2>&1 || { echo "image absente : $ENGINE_IMAGE (cet essai n'en construit aucune)" >&2; exit 2; }
trap 'docker rm -f "$P" > /dev/null 2>&1' EXIT
echo "════ Automatisation — tests/test_auto.py ════"
docker run --rm --name "$P" --network none --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$MCP/labmcp:/app/labmcp:ro" -v "$MCP/tests:/tests:ro" -v "$DEV/scripts:/lab-scripts:ro" \
  "$ENGINE_IMAGE" python -u /tests/test_auto.py "$@"
