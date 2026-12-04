#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# tests/design/run.sh — espace « conception » (chantier claude-code-app-builder, I1).
#
#   bash lab-mcp/tests/design/run.sh          tests du moteur seul, puis essai Docker réel
#   bash lab-mcp/tests/design/run.sh unit     tests du moteur seul (≈ 10 s, sans réseau, sans Docker)
#   bash lab-mcp/tests/design/run.sh real     essai Docker réel (≈ 30 s)
#
# NE TOUCHE À RIEN DU LAB EN SERVICE : ni `lab-mcp`, ni `lab-ws-gateway`, ni un espace réel, ni le
# pare-feu (le pont d'essai est préfixé « zzc », hors des règles `lws+`), ni une base. Ne construit
# aucune image : l'image du moteur déjà présente (LAB_MCP_IMAGE) avec labmcp/ et tests/ du DOSSIER DE
# TRAVAIL montés par-dessus ; l'espace d'essai est `python:3.12-slim`.
#
# L'essai réel monte le socket Docker dans un conteneur jetable (comme le moteur en service) : tout ce
# qu'il crée est nommé `zz-conc-*`, sans port publié ni label `caddy`, et retiré en sortie.
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MCP="$(cd "$HERE/../.." && pwd)"
ENGINE_IMAGE="${LAB_MCP_IMAGE:-lab-mcp-lab-mcp:latest}"
FAKE_IMAGE="python:3.12-slim"
P="zz-conc"
WHAT="${1:-all}"

for image in "$ENGINE_IMAGE" "$FAKE_IMAGE"; do
  docker image inspect "$image" > /dev/null 2>&1 || { echo "image absente : $image (cet essai n'en construit ni n'en tire aucune)" >&2; exit 2; }
done

# L'uid/gid de `coder` que le moteur suppose (labmcp/workspaces.py) doit être celui de l'image.
DOCKERFILE="$MCP/../workspace/Dockerfile"
if [[ -f "$DOCKERFILE" ]]; then
  if ! grep -q 'groupadd -g 1000 coder' "$DOCKERFILE" || ! grep -q 'useradd -u 1000 -g 1000' "$DOCKERFILE"; then
    echo "workspace/Dockerfile : coder n'est plus 1000:1000 — mettre à jour CODER_UID/CODER_GID (labmcp/workspaces.py)" >&2
    exit 1
  fi
  echo "workspace/Dockerfile : coder = 1000:1000, comme CODER_UID/CODER_GID"
fi

WORK=""
cleanup() {
  docker rm -f "$P-mcp-unit" "$P-mcp-real" "$P-mcpws-alice" "$P-mcpgw" > /dev/null 2>&1
  docker network rm "$P-mcpws-net-alice" "$P-mcpgwnet" > /dev/null 2>&1
  [[ -n "$WORK" ]] && rm -rf "$WORK"
}
trap cleanup EXIT
cleanup
status=0

if [[ "$WHAT" == all || "$WHAT" == unit ]]; then
  echo "════ Tests du moteur seul (tests/test_design.py) ════"
  docker run --rm --name "$P-mcp-unit" --network none --cap-drop ALL --security-opt no-new-privileges \
    -v "$MCP/labmcp:/app/labmcp:ro" -v "$MCP/tests:/tests:ro" \
    "$ENGINE_IMAGE" python /tests/test_design.py || status=1
fi

if [[ "$WHAT" == all || "$WHAT" == real ]]; then
  echo "════ Essai Docker réel (tests/design/real.py) ════"
  WORK="$(mktemp -d "${TMPDIR:-/tmp}/zz-conc-work-XXXXXX")"
  mkdir -p "$WORK/alice/.home"
  docker network create --internal "$P-mcpgwnet" > /dev/null || exit 2
  docker run -d --name "$P-mcpgw" --network "$P-mcpgwnet" --cap-drop ALL "$FAKE_IMAGE" sleep infinity > /dev/null || exit 2
  docker run --rm --name "$P-mcp-real" --network none -e "ZZ_WORK=$WORK" \
    -v /var/run/docker.sock:/var/run/docker.sock -v "$WORK:$WORK" \
    -v "$MCP/labmcp:/app/labmcp:ro" -v "$MCP/tests:/tests:ro" \
    "$ENGINE_IMAGE" python -u /tests/design/real.py || status=1
  # La maison et le clone sont écrits par le conteneur d'essai (uid du moteur) : rien d'autre à retirer.
fi
exit "$status"
