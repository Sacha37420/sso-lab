#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# tests/relais/run.sh — chantier « relais » (contrat v1 : I1–I5, I4bis) : essais du moteur.
#
#   bash lab-mcp/tests/relais/run.sh            tests/test_relais.py (≈ 1 min)
#
# NE TOUCHE À RIEN DU LAB : ni `lab-mcp` en service, ni un projet, ni `.owners`/`.ports`/`.devs`/
# `.delegations`, ni `.lab-state`, ni Keycloak, ni Docker. Ne construit aucune image : l'image du moteur
# déjà présente (LAB_MCP_IMAGE, défaut « lab-mcp-lab-mcp:latest ») avec labmcp/ et tests/ du DOSSIER
# DE TRAVAIL montés par-dessus, en lecture seule. Conteneur jetable `zz-relais-mcp`, `--network none`,
# sans socket Docker, sans port publié, sans label `caddy`. Du dépôt, seul `scripts/` est monté, en
# lecture seule (VRAIS lab-lock.sh et lib/registry.sh) ; la racine du lab vue par le moteur d'essai
# est un dossier factice créé DANS le conteneur.
# Les scripts réels (work-clone.sh, app-preview.sh) face à une délégation : scripts/tests/preview/run.sh, §11.
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MCP="$(cd "$HERE/../.." && pwd)"
DEV="$(cd "$MCP/.." && pwd)"
ENGINE_IMAGE="${LAB_MCP_IMAGE:-lab-mcp-lab-mcp:latest}"
P="zz-relais-mcp"

docker image inspect "$ENGINE_IMAGE" > /dev/null 2>&1 || { echo "image absente : $ENGINE_IMAGE (cet essai n'en construit aucune)" >&2; exit 2; }
trap 'docker rm -f "$P" > /dev/null 2>&1' EXIT
echo "════ Relais — tests/test_relais.py ════"
docker run --rm --name "$P" --network none --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$MCP/labmcp:/app/labmcp:ro" -v "$MCP/tests:/tests:ro" -v "$DEV/scripts:/lab-scripts:ro" \
  "$ENGINE_IMAGE" python -u /tests/test_relais.py "$@"
