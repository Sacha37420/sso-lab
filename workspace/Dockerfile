# ─────────────────────────────────────────────────────────────────────────────
# lab-workspace — image d'espace de travail par projet (contrat multi-dev, I7).
#
# Un conteneur `ws-<uid>` par dev, ouvert sur UN projet, lancé par le moteur
# (lab-mcp) avec les options d'enfermement d'I3. Voir README.md.
#
# Contexte de build = ce dossier seul : l'image ne lit rien du dépôt, ne
# contient aucun secret du lab ni aucun identifiant.
#
# TOUT ce qui doit survivre vit HORS de /home/coder : la maison du dev est
# montée par-dessus à l'exécution et masque ce que l'image y aurait posé.
#
# Versions : toutes épinglées ici, nulle part ailleurs. Pour monter une
# version, changer l'ARG (et son sha256 quand il y en a un), reconstruire,
# puis rejouer `bash workspace/verify.sh`.
# ─────────────────────────────────────────────────────────────────────────────

ARG PYTHON_IMAGE=python:3.12.15-slim-bookworm
ARG NODE_IMAGE=node:22.23.4-bookworm-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.0

FROM ${NODE_IMAGE} AS node
FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE}

ARG CODE_SERVER_VERSION=4.141.0
ARG CODE_SERVER_SHA256=f384beb4f3ba207e0bca27d0dbd36dd825d5aa909d78c6d4baa8703eaf6b77ba
ARG GH_VERSION=2.102.0
ARG GH_SHA256=7e54a307f90afdc59796c325ec0c49fb09e6c18537727207a8ac7513584ea5b0
ARG CLAUDE_CODE_VERSION=2.1.296
ARG MISTRAL_VIBE_VERSION=2.26.1
ARG EXT_PYTHON_VERSION=2026.4.0
# Service de conversation (chat/) : version exacte dans chat/package.json et verrou
# chat/package-lock.json (somme d'intégrité). L'ARG ci-dessous la RÉPÈTE pour que ce fichier
# reste la liste des versions : le build échoue s'il diverge du verrou.
ARG WS_VERSION=8.23.0
# Extension officielle d'Anthropic pour VS Code (contrat « claude-code-app-builder » v3, I2) :
# paquet linux-x64 d'Open VSX, publié le 2026-10-09 (même version que le CLI ci-dessus ; son
# binaire embarqué annonce « 2.1.296 (Claude Code) »). Somme = celle publiée par Open VSX
# (…@linux-x64.sha256), revérifiée au téléchargement le 2026-12-04.
ARG CLAUDE_CODE_EXT_VERSION=2.1.296
ARG CLAUDE_CODE_EXT_SHA256=31176c4a2a29144673170dfb9affc2589af997d01532f1f7f97f8b93999a3d11

ENV LANG=C.UTF-8 \
    DEBIAN_FRONTEND=noninteractive

# Outils de base. Ni sudo, ni docker, ni compilateur : un besoin ponctuel de
# paquet système est un besoin d'image, pas quelque chose que le dev installe.
RUN apt-get update -q \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl git openssh-client tini \
      less nano procps jq unzip xz-utils \
 && rm -rf /var/lib/apt/lists/*

# Node 22 LTS (+ npm) : copié depuis l'image officielle, pas de `curl | bash`.
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
 && node --version && npm --version

# uv : binaire officiel, sert à installer Vibe et reste disponible au dev.
COPY --from=uv /uv /uvx /usr/local/bin/

# code-server et gh : paquets .deb des publications GitHub, somme vérifiée.
RUN set -eu; cd /tmp; \
    curl -fsSL -o cs.deb "https://github.com/coder/code-server/releases/download/v${CODE_SERVER_VERSION}/code-server_${CODE_SERVER_VERSION}_amd64.deb"; \
    curl -fsSL -o gh.deb "https://github.com/cli/cli/releases/download/v${GH_VERSION}/gh_${GH_VERSION}_linux_amd64.deb"; \
    printf '%s  cs.deb\n%s  gh.deb\n' "$CODE_SERVER_SHA256" "$GH_SHA256" | sha256sum -c -; \
    dpkg -i cs.deb gh.deb; \
    rm -f cs.deb gh.deb; \
    code-server --version; gh --version

# Claude Code : paquet npm global épinglé. La mise à jour automatique est
# coupée (ENV plus bas) — elle échouerait de toute façon, `coder` ne pouvant
# pas écrire dans /usr/local, et l'image doit rester celle qui a été vérifiée.
RUN npm install -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
 && npm cache clean --force \
 && claude --version

# Mistral Vibe : `uv tool`, environnement isolé sous /opt, commande dans le PATH.
RUN UV_TOOL_DIR=/opt/uv-tools UV_TOOL_BIN_DIR=/usr/local/bin UV_NO_CACHE=1 \
      uv tool install --python /usr/local/bin/python3.12 "mistral-vibe==${MISTRAL_VIBE_VERSION}" \
 && vibe --version

# Utilisateur non-root, uid/gid 1000. Aucun groupe supplémentaire.
RUN groupadd -g 1000 coder \
 && useradd -u 1000 -g 1000 -M -d /home/coder -s /bin/bash coder \
 && mkdir -p /home/coder /work /opt/lab/extensions \
 && chown coder:coder /home/coder /work /opt/lab/extensions

# Extension Python : installée hors de la maison (elle serait masquée par le
# montage), recopiée dans la maison au premier démarrage par l'entrée.
USER coder
RUN code-server --extensions-dir /opt/lab/extensions \
      --install-extension "ms-python.python@${EXT_PYTHON_VERSION}" \
 && test -d /opt/lab/extensions/ms-python.python-*
USER root
# La maison de l'image reste VIDE : tout ce qui s'y trouverait serait masqué
# par le montage, donc trompeur.
RUN find /home/coder -mindepth 1 -delete && test -z "$(ls -A /home/coder)"

# Service de conversation (:8090, lancé par l'entrée à côté de l'éditeur) : pont entre la
# page de conversation et l'agent ACP de Mistral Vibe (vibe-acp, fourni par `mistral-vibe`).
# Une dépendance, `ws`, installée depuis le verrou (`npm ci` refuse tout écart et vérifie la
# somme). Claude n'y est plus (contrat « claude-code-app-builder » v3) : l'agent ACP de Claude
# (Agent SDK) est RETIRÉ de l'image — le garde-fou ci-dessous le vérifie.
COPY chat/package.json chat/package-lock.json /opt/lab/chat/
RUN cd /opt/lab/chat \
 && npm ci --omit=optional --omit=dev --ignore-scripts --no-audit --no-fund \
 && npm cache clean --force \
 && test "$(node -p 'require("./node_modules/ws/package.json").version')" = "${WS_VERSION}" \
 && test "$(ls node_modules)" = ws \
 && test -z "$(find / -xdev -path /proc -prune -o \( -name 'claude-agent-acp' -o -name 'claude-agent-sdk*' \) -print 2>/dev/null)" \
 && command -v vibe-acp >/dev/null
COPY chat/server.js /opt/lab/chat/server.js
COPY chat/public/ /opt/lab/chat/public/

# Configuration posée par l'image (jamais dans la maison) :
#   /etc/gitconfig        assistant d'identifiants lisant GH_TOKEN dans l'environnement
#   /opt/lab/code-server.yaml  écoute et options de l'éditeur
#   /opt/lab/regles-lab.md     règles d'I8, posées dans la maison par l'entrée
COPY config/gitconfig /etc/gitconfig
COPY config/code-server.yaml /opt/lab/code-server.yaml
COPY regles-lab.md /opt/lab/regles-lab.md
COPY entrypoint.sh /usr/local/bin/lab-entrypoint
COPY lib/ /opt/lab/lib/
RUN chmod 0755 /usr/local/bin/lab-entrypoint \
 && chmod -R a+rX,go-w /opt/lab/lib /opt/lab/chat/server.js /opt/lab/chat/public /opt/lab/regles-lab.md /opt/lab/code-server.yaml /etc/gitconfig

# Essai du développeur (contrat « essai-dev », I3) :
#   /usr/local/bin/lab-essai   la commande (Python de l'image, bibliothèque standard seule)
#   …/vscode/extensions/lab-essai   les trois tâches VS Code « Lab : … l'essai »
# Les tâches sont une extension INTÉGRÉE à code-server, pas une extension de la maison ni un
# .vscode/tasks.json : la maison du dev est montée par-dessus l'image (et ses extensions n'y
# sont recopiées qu'une fois), le dépôt du projet ne doit rien recevoir. Posée ici, elle est
# proposée dans tout espace et suit l'image à chaque mise à jour.
COPY bin/lab-essai /usr/local/bin/lab-essai
COPY vscode/lab-essai/ /usr/lib/code-server/lib/vscode/extensions/lab-essai/
RUN chmod 0755 /usr/local/bin/lab-essai \
 && chmod -R a+rX,go-w /usr/lib/code-server/lib/vscode/extensions/lab-essai \
 && lab-essai --help >/dev/null \
 && node --check /usr/lib/code-server/lib/vscode/extensions/lab-essai/extension.js \
 && test "$(jq -r '.main + " " + .contributes.taskDefinitions[0].type' /usr/lib/code-server/lib/vscode/extensions/lab-essai/package.json)" = "./extension.js lab-essai" \
 && test -z "$(ls -A /home/coder)"

# Conception avec Claude Code (chantier « claude-code-app-builder », I2) : la commande de secours
# qui lance le binaire `claude` non modifié dans /work/conception, relié à la spec.
COPY bin/lab-conception /usr/local/bin/lab-conception
RUN chmod 0755 /usr/local/bin/lab-conception \
 && bash -n /usr/local/bin/lab-conception && lab-conception --help >/dev/null \
 && test -f /opt/lab/chat/public/conception.html && test -f /opt/lab/chat/public/claude.html

# IA Modal de l'utilisateur (chantier « modal-ia », contrat v2, I6) : `lab-modal` lance Vibe dans le
# terminal sur la clé remise à l'espace (/run/lab-modal, tmpfs posé par le moteur), par
# l'environnement seulement — comme l'écran de conversation. Aucune configuration dans l'image.
COPY bin/lab-modal /usr/local/bin/lab-modal
RUN chmod 0755 /usr/local/bin/lab-modal \
 && bash -n /usr/local/bin/lab-modal && lab-modal --help >/dev/null

# Extension Claude Code d'Anthropic, INTÉGRÉE à code-server (comme lab-essai) : hors de la maison,
# non modifiée, présente dans tout espace — y compris pour un dev dont la maison a déjà ses
# extensions (celles de /opt/lab/extensions ne sont recopiées qu'au tout premier démarrage).
# Le .vsix est un zip : seul son dossier `extension/` est posé, octet pour octet.
RUN set -eu; cd /tmp; \
    curl -fsSL -o cc.vsix "https://open-vsx.org/api/Anthropic/claude-code/linux-x64/${CLAUDE_CODE_EXT_VERSION}/file/Anthropic.claude-code-${CLAUDE_CODE_EXT_VERSION}@linux-x64.vsix"; \
    echo "${CLAUDE_CODE_EXT_SHA256}  cc.vsix" | sha256sum -c -; \
    D=/usr/lib/code-server/lib/vscode/extensions/anthropic.claude-code; \
    mkdir -p "$D"; unzip -q cc.vsix 'extension/*' -d /tmp/cc; cp -a /tmp/cc/extension/. "$D/"; rm -rf cc.vsix /tmp/cc; \
    chmod -R a+rX,go-w "$D"; \
    test "$(jq -r '.publisher + "." + .name + "@" + .version' "$D/package.json")" = "Anthropic.claude-code@${CLAUDE_CODE_EXT_VERSION}"; \
    "$D/resources/native-binary/claude" --version | grep -q "^${CLAUDE_CODE_EXT_VERSION} (Claude Code)"

# Extension intégrée du lab pour la disposition « conversation » (contrat v3, I2) : n'agit que
# dans l'espace de travail CONV (/tmp/lab-ws/conversation.code-workspace, écrit par l'entrée).
COPY vscode/lab-conversation/ /usr/lib/code-server/lib/vscode/extensions/lab-conversation/
RUN chmod -R a+rX,go-w /usr/lib/code-server/lib/vscode/extensions/lab-conversation \
 && node --check /usr/lib/code-server/lib/vscode/extensions/lab-conversation/extension.js

# Garde-fous de build : ce que l'image ne doit PAS contenir.
RUN ! command -v sudo && ! command -v docker && ! getent group docker \
 && test "$(id -u coder)" = 1000 && test "$(id -Gn coder)" = coder

ENV HOME=/home/coder \
    SHELL=/bin/bash \
    DISABLE_AUTOUPDATER=1 \
    LAB_WORKSPACE_VERSIONS="code-server=${CODE_SERVER_VERSION} gh=${GH_VERSION} claude-code=${CLAUDE_CODE_VERSION} mistral-vibe=${MISTRAL_VIBE_VERSION} ms-python.python=${EXT_PYTHON_VERSION} anthropic.claude-code=${CLAUDE_CODE_EXT_VERSION} ws=${WS_VERSION}"

USER coder
WORKDIR /work
# 8080 : éditeur · 8090 : service de conversation. Aucun des deux n'est à publier.
EXPOSE 8080 8090
ENTRYPOINT ["tini", "--", "/usr/local/bin/lab-entrypoint"]
