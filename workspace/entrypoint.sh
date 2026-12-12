#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# lab-entrypoint — entrée de l'image lab-workspace (contrat multi-dev, I7).
#
# Sans argument : prépare la maison du dev puis lance code-server (:8080) et le
#                 service de conversation (:8090), indépendants l'un de l'autre.
# Avec arguments : exécute la commande telle quelle, SANS rien préparer
#                  (diagnostic : `docker run --rm lab-workspace claude --version`).
#
# Variables lues (I3) — voir README.md pour le détail :
#   LAB_UID        obligatoire   identifiant du dev, sert au préfixe /ws/<uid>/
#   LAB_APP        obligatoire   projet ouvert, monté sur /work/<app>
#   LAB_MCP_URL    attendue      adresse du MCP du lab (https://<DOMAIN>/mcp)
#   LAB_MCP_TOKEN  attendue      jeton d'espace — JAMAIS lu ni écrit ici : seul son
#                                NOM est posé dans les configurations des outils
#   GH_TOKEN       attendue      jeton GitHub du dev — idem, jamais écrit
#   LAB_GIT_AUTHOR_NAME / LAB_GIT_AUTHOR_EMAIL   facultatives, auteur des commits
#
# Ce que l'entrée écrit dans /home/coder, et rien d'autre :
#   ~/.claude/CLAUDE.md   bloc balisé des règles du lab (le reste du fichier est au dev)
#   ~/.vibe/AGENTS.md     idem
#   ~/.claude.json        clé mcpServers.lab uniquement, par `claude mcp add`
#   ~/.vibe/config.toml   entrée [[mcp_servers]] « lab » uniquement, par `vibe mcp add`
#   ~/.local/share/code-server/extensions   au PREMIER démarrage seulement
#
#   (rien pour Modal : /run/lab-modal, tmpfs du moteur, est seulement vérifié — section « Clé Modal »)
#
# Ce qu'elle ne touche jamais : ~/.claude/.credentials.json, le reste de
# ~/.claude.json, ~/.vibe/.env, ~/.gitconfig, ~/.config/gh, ~/.ssh, les
# réglages de l'éditeur (~/.local/share/code-server/User).
#
# Mode de l'espace (chantier « claude-code-app-builder », I2) — LAB_WS_MODE :
#   projet (ou absente)  tout ce qui précède, inchangé.
#   conception           espace relié à une spec d'App Builder, sans projet. Variables lues :
#     LAB_UID, LAB_DESIGN_SPEC_ID (entier ≥ 1), LAB_APP_BUILDER_MCP_URL (https://…/api/mcp/).
#     Exige deux tmpfs posés par le moteur : /work/conception (dossier ouvert dans l'éditeur)
#     et /run/lab-conception (0700, reçoit le jeton App Builder par le service :8090).
#     L'entrée écrit /work/conception/LISEZMOI.md (sans secret) et RIEN de propre à la
#     conception dans la maison : ni règles, ni déclaration MCP (~/.claude.json n'est pas
#     touché). Le serveur MCP `app-builder` n'apparaît qu'à la remise du jeton : c'est le
#     service :8090 qui pose alors /run/lab-conception/mcp.json (0600) et le lien
#     /work/conception/.mcp.json vers lui. code-server s'ouvre sur CONV (ci-dessous). Seule la
#     copie des extensions au premier démarrage est commune aux deux modes (sinon code-server
#     créerait le dossier vide et l'espace projet ne les recopierait jamais).
#
# Disposition « conversation » (contrat v3, I2), dans les deux modes et à CHAQUE démarrage :
#   /tmp/lab-ws/conversation.code-workspace (CONV) — dossier = dossier de travail, réglages
#   d'espace qui ne laissent que la conversation Claude Code ; ouvert par `?workspace=CONV`.
#   Hors de la maison et du dépôt ; l'extension intégrée lab-conversation fait le reste.
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail

if [[ $# -gt 0 ]]; then
  exec "$@"
fi

LAB_DIR=/opt/lab
MCP_NAME=lab                      # nom du serveur MCP dans les deux outils
TOKEN_VAR=LAB_MCP_TOKEN           # NOM de la variable ; sa valeur n'est jamais manipulée ici

log()  { printf '[lab-workspace] %s\n' "$*"; }
warn() { printf '[lab-workspace] ATTENTION : %s\n' "$*" >&2; }
err()  { printf '[lab-workspace] ERROR : %s\n' "$*" >&2; }
die()  { err "$*"; exit 64; }

MODE="${LAB_WS_MODE:-projet}"
[[ "$MODE" == projet || "$MODE" == conception ]] \
  || die "LAB_WS_MODE invalide (attendu : projet ou conception)"

# ── Mode conception (I2) ─────────────────────────────────────────────────────
# Vrai si <chemin> est le point de montage d'un tmpfs PROPRE (champ 4 = racine dans le système de
# fichiers source, « / » pour un --tmpfs ; un dossier de l'hôte monté en bind aurait sa propre
# racine, même si l'hôte l'a sur un tmpfs comme /tmp ; champ 5 = point de montage ; le type suit
# le séparateur « - » dans /proc/self/mountinfo).
est_tmpfs() {
  [[ "$(awk -v m="$1" '$5 == m && $4 == "/" { for (i = 7; i <= NF; i++) if ($i == "-") { print $(i + 1); exit } }' /proc/self/mountinfo)" == tmpfs ]]
}
prepare_conception() {
  [[ "${LAB_UID:-}" =~ ^[a-z][a-z0-9]{1,30}$ ]] \
    || die "LAB_UID absent ou invalide (attendu : ^[a-z][a-z0-9]{1,30}\$)"
  [[ "${LAB_DESIGN_SPEC_ID:-}" =~ ^[1-9][0-9]{0,14}$ ]] \
    || die "LAB_DESIGN_SPEC_ID absent ou invalide (entier ≥ 1 attendu)"
  local url="${LAB_APP_BUILDER_MCP_URL:-}"
  # https obligatoire hors boucle locale : le jeton voyagera dans un en-tête.
  [[ "$url" =~ ^https://[A-Za-z0-9.-]+(:[0-9]+)?(/[A-Za-z0-9._~/-]*)?$ \
     || "$url" =~ ^http://(127\.0\.0\.1|localhost)(:[0-9]+)?(/[A-Za-z0-9._~/-]*)?$ ]] \
    || die "LAB_APP_BUILDER_MCP_URL absente ou invalide (https://… attendu ; http:// admis seulement en boucle locale)"
  WORK=/work/conception
  # Les deux dossiers DOIVENT être des tmpfs : rien de la conception ne doit toucher un disque.
  est_tmpfs "$WORK" || die "$WORK n'est pas un tmpfs (le moteur doit le monter en --tmpfs)"
  est_tmpfs /run/lab-conception || die "/run/lab-conception n'est pas un tmpfs (le moteur doit le monter en --tmpfs)"
  [[ -w "$WORK" ]] || die "$WORK n'est pas inscriptible par l'uid $(id -u)"
  [[ -w /run/lab-conception && "$(stat -c %a /run/lab-conception)" == 700 ]] \
    || die "/run/lab-conception doit appartenir à l'uid $(id -u), mode 0700"
  [[ -w "$HOME" ]] || die "$HOME n'est pas inscriptible par l'uid $(id -u) : la maison doit appartenir à l'uid 1000"

  cat > "$WORK/LISEZMOI.md" <<EOF || die "écriture de $WORK/LISEZMOI.md impossible"
# Conception avec Claude Code — spec n° $LAB_DESIGN_SPEC_ID

Cet espace est relié à votre spécification App Builder n° $LAB_DESIGN_SPEC_ID par le bouton
« Concevoir avec Claude Code » d'App Builder. La conversation avec Claude s'ouvre d'elle-même
quand App Builder a remis l'accès à la spec.

1. Si Claude Code demande d'approuver le serveur MCP « app-builder » de ce dossier, acceptez-le.
2. Pour commencer, tapez \`/mcp__app-builder__concevoir $LAB_DESIGN_SPEC_ID\`.

Claude Code demande votre accord avant de modifier la spec. Dans le terminal, \`lab-conception\`
lance la même chose. Ce dossier est temporaire : il disparaît à la fermeture de l'espace (la spec,
elle, est dans App Builder).
EOF
  log "mode conception : spec $LAB_DESIGN_SPEC_ID, dossier $WORK"
}

# CONV : disposition « conversation » (contrat v3, I2). Réécrit à chaque démarrage (dans /tmp
# du conteneur : ni la maison, ni le dépôt). VS Code complet (?folder=…) n'en est pas affecté.
CONV=/tmp/lab-ws/conversation.code-workspace
ecrit_conv() {
  mkdir -p "${CONV%/*}" && jq -n --arg d "$WORK" '{
    folders: [{path: $d}],
    settings: {
      "workbench.activityBar.location": "hidden",
      "workbench.statusBar.visible": false,
      "editor.minimap.enabled": false,
      "breadcrumbs.enabled": false,
      "workbench.startupEditor": "none",
      "workbench.editor.showTabs": "single",
      "workbench.editor.empty.hint": "hidden",
      "workbench.layoutControl.enabled": false,
      "workbench.tips.enabled": false,
      "workbench.welcomePage.walkthroughs.openOnInstall": false,
      "window.commandCenter": false,
      "chat.commandCenter.enabled": false,
      "claudeCode.preferredLocation": "panel",
      "claudeCode.hideOnboarding": true
    }
  }' > "$CONV.tmp" && mv -f "$CONV.tmp" "$CONV"
}

echec=0
if [[ "$MODE" == conception ]]; then
  prepare_conception
else
# ── Mode projet : sections 1 à 4, inchangées ─────────────────────────────────
# ── 1. Variables d'I3 ────────────────────────────────────────────────────────
# Validées strictement : elles finissent dans un chemin et dans une ligne de
# commande. Mêmes formes que le registre du lab (contrat I1).
[[ "${LAB_UID:-}" =~ ^[a-z][a-z0-9]{1,30}$ ]] \
  || die "LAB_UID absent ou invalide (attendu : ^[a-z][a-z0-9]{1,30}\$)"
[[ "${LAB_APP:-}" =~ ^[a-z][a-z0-9-]{1,38}[a-z0-9]$ && "$LAB_APP" != *--* ]] \
  || die "LAB_APP absent ou invalide (attendu : ^[a-z][a-z0-9-]{1,38}[a-z0-9]\$, sans « -- »)"
WORK="/work/$LAB_APP"
[[ -d "$WORK" ]] || die "$WORK n'existe pas : le projet doit être monté sur /work/$LAB_APP"
[[ -w "$HOME" ]] || die "$HOME n'est pas inscriptible par l'uid $(id -u) : la maison doit appartenir à l'uid 1000"

MCP_URL="${LAB_MCP_URL:-}"
if [[ -n "$MCP_URL" ]]; then
  # https obligatoire hors boucle locale : le jeton voyage dans un en-tête.
  [[ "$MCP_URL" =~ ^https://[A-Za-z0-9.-]+(:[0-9]+)?(/[A-Za-z0-9._~/-]*)?$ \
     || "$MCP_URL" =~ ^http://(127\.0\.0\.1|localhost)(:[0-9]+)?(/[A-Za-z0-9._~/-]*)?$ ]] \
    || die "LAB_MCP_URL invalide (https://… attendu ; http:// admis seulement en boucle locale)"
else
  warn "LAB_MCP_URL absente : le MCP du lab ne sera pas déclaré."
fi
[[ -n "${!TOKEN_VAR:+x}" ]] || warn "$TOKEN_VAR absente : le MCP du lab refusera les appels."
[[ -n "${GH_TOKEN:+x}" ]]   || warn "GH_TOKEN absente : git push et gh demanderont une authentification."


# ── 2. Règles du lab (I8) ────────────────────────────────────────────────────
for cible in "$HOME/.claude/CLAUDE.md" "$HOME/.vibe/AGENTS.md"; do
  if etat="$(python3 "$LAB_DIR/lib/bloc_regles.py" "$cible" "$LAB_DIR/regles-lab.md" 2>&1)"; then
    log "règles : $cible ($etat)"
  else
    err "règles non posées dans $cible : $etat"; echec=1
  fi
done

# ── 3. Déclaration du MCP du lab ─────────────────────────────────────────────
# Les deux outils savent référencer une variable d'environnement (vérifié sur
# les versions épinglées, voir README) : le fichier ne porte que le NOM
# LAB_MCP_TOKEN, la valeur est lue dans l'environnement à chaque appel.
# On passe par la commande de chaque outil — c'est lui qui fusionne dans SON
# fichier — et seulement si la déclaration diffère de celle voulue.

mcp_claude() {
  local fichier="$HOME/.claude.json" voulu actuel
  # shellcheck disable=SC2016  # ${LAB_MCP_TOKEN} doit rester littéral : c'est Claude Code qui le développe
  local entete='Bearer ${'"$TOKEN_VAR"'}'
  actuel="$(jq -r --arg n "$MCP_NAME" \
      '.mcpServers[$n] // empty | "\(.type)|\(.url)|\(.headers.Authorization)|\(.headers|length)"' \
      "$fichier" 2>/dev/null || true)"
  if [[ -z "$MCP_URL" ]]; then
    [[ -z "$actuel" ]] || claude mcp remove "$MCP_NAME" -s user >/dev/null 2>&1 || true
    return 0
  fi
  voulu="http|$MCP_URL|$entete|1"
  if [[ "$actuel" == "$voulu" ]]; then log "MCP Claude Code : inchangé"; return 0; fi
  [[ -z "$actuel" ]] || claude mcp remove "$MCP_NAME" -s user >/dev/null 2>&1 || true
  claude mcp add --scope user --transport http "$MCP_NAME" "$MCP_URL" \
      --header "Authorization: $entete" >/dev/null || return 1
  log "MCP Claude Code : déclaré ($MCP_URL)"
}

mcp_vibe() {
  local fichier="$HOME/.vibe/config.toml" actuel voulu
  actuel="$(python3 - "$fichier" "$MCP_NAME" <<'PY' 2>/dev/null || true
import sys, tomllib
try:
    with open(sys.argv[1], "rb") as f:
        serveurs = tomllib.load(f).get("mcp_servers", [])
except FileNotFoundError:
    serveurs = []
for s in serveurs:
    if isinstance(s, dict) and s.get("name") == sys.argv[2]:
        a = s.get("auth", {})
        print("|".join(str(x) for x in (
            s.get("transport"), s.get("url"), a.get("type"), a.get("api_key_env"),
            a.get("api_key_header", "Authorization"), a.get("api_key_format", "Bearer {token}"),
            len(a.get("headers", {})) + len(s.get("headers", {})))))
        break
PY
)"
  # VIBE_CLI=python : la commande `mcp add` à en-tête statique n'existe que dans ce client.
  if [[ -z "$MCP_URL" ]]; then
    [[ -z "$actuel" ]] || VIBE_CLI=python vibe mcp remove "$MCP_NAME" >/dev/null 2>&1 || true
    return 0
  fi
  voulu="streamable-http|$MCP_URL|static|$TOKEN_VAR|Authorization|Bearer {token}|0"
  if [[ "$actuel" == "$voulu" ]]; then log "MCP Vibe : inchangé"; return 0; fi
  [[ -z "$actuel" ]] || VIBE_CLI=python vibe mcp remove "$MCP_NAME" >/dev/null 2>&1 || true
  VIBE_CLI=python vibe mcp add "$MCP_NAME" --url "$MCP_URL" --transport streamable-http \
      --api-key-env "$TOKEN_VAR" --api-key-header Authorization \
      --api-key-format 'Bearer {token}' >/dev/null || return 1
  log "MCP Vibe : déclaré ($MCP_URL)"
}

# Un échec ici n'empêche pas l'éditeur de démarrer (le dev garde son espace),
# mais il est écrit en ERROR dans le journal du conteneur.
mcp_claude || { err "déclaration du MCP pour Claude Code impossible"; echec=1; }
mcp_vibe   || { err "déclaration du MCP pour Mistral Vibe impossible"; echec=1; }

# ── 4. Auteur git ────────────────────────────────────────────────────────────
# Par l'environnement, rien sur disque. Le ~/.gitconfig du dev garde la main :
# s'il y a mis un nom ou un email, on n'impose rien.
if [[ -n "${LAB_GIT_AUTHOR_NAME:-}" && -z "$(git config --global user.name 2>/dev/null)" ]]; then
  export GIT_AUTHOR_NAME="$LAB_GIT_AUTHOR_NAME" GIT_COMMITTER_NAME="$LAB_GIT_AUTHOR_NAME"
fi
if [[ -n "${LAB_GIT_AUTHOR_EMAIL:-}" && -z "$(git config --global user.email 2>/dev/null)" ]]; then
  export GIT_AUTHOR_EMAIL="$LAB_GIT_AUTHOR_EMAIL" GIT_COMMITTER_EMAIL="$LAB_GIT_AUTHOR_EMAIL"
fi

fi   # fin du mode projet (sections 1 à 4)

# ── Clé Modal (chantier « modal-ia », contrat v2, I6) — les deux modes ───────
# /run/lab-modal : tmpfs 0700 posé par le moteur, qui reçoit la clé remise par le navigateur
# (service :8090, POST /api/modal-key). Ici, seulement vérifié : sans lui, l'espace démarre
# normalement et le service refuse toute remise (il revérifie à chaque écriture — la clé ne
# touche jamais un disque). Rien n'est écrit dans ~/.vibe : Vibe reçoit la configuration par
# l'environnement de son processus (service :8090, ou commande `lab-modal` dans le terminal).
MODAL_RUN=/run/lab-modal
if [[ ! -e "$MODAL_RUN" ]]; then
  warn "$MODAL_RUN absent : la remise de la clé Modal sera refusée (le moteur doit le monter en --tmpfs)"
elif ! est_tmpfs "$MODAL_RUN" || [[ ! -w "$MODAL_RUN" || "$(stat -c %a "$MODAL_RUN")" != 700 ]]; then
  warn "$MODAL_RUN n'est pas un tmpfs 0700 à l'uid $(id -u) : la remise de la clé Modal sera refusée"
else
  log "clé Modal : $MODAL_RUN prêt (tmpfs 0700)"
fi

if ecrit_conv; then log "disposition « conversation » : $CONV (dossier $WORK)"
else err "disposition « conversation » non écrite ($CONV)"; echec=1; fi

# ── 5. Extensions fournies par l'image ───────────────────────────────────────
# Au premier démarrage seulement : ensuite le dossier appartient au dev
# (il installe, retire et met à jour ses extensions comme il veut).
EXT_DIR="$HOME/.local/share/code-server/extensions"
if [[ ! -e "$EXT_DIR" ]]; then
  if mkdir -p "$EXT_DIR" && cp -a "$LAB_DIR/extensions/." "$EXT_DIR/"; then
    log "extensions de l'image recopiées dans la maison (premier démarrage)"
  else
    err "extensions de l'image non recopiées"; echec=1
  fi
fi

[[ $echec -eq 0 ]] || err "préparation incomplète (voir ci-dessus) — l'éditeur et la conversation démarrent quand même"

# ── 6. Éditeur et service de conversation ────────────────────────────────────
# Deux services, côte à côte, sous le même utilisateur et avec le même
# environnement (celui que voit le terminal de l'éditeur) :
#   :8080  code-server              à servir sous /ws/<uid>/
#   :8090  service de conversation  à servir sous /ws/<uid>/_chat/   (chat/server.js)
# Ils sont indépendants : si l'un ne démarre pas ou tombe, l'autre continue, et
# celui qui est tombé est relancé (avec un délai croissant s'il retombe aussitôt).
# Le conteneur ne s'arrête que sur SIGTERM/SIGINT (c'est le moteur qui ferme un espace).
#
# code-server n'a pas d'option de préfixe : toutes ses URL sont RELATIVES. Il
# est donc servi à la racine, et c'est le proxy qui RETIRE /ws/<uid> (voir
# README, « Ce que le proxy doit faire »). --abs-proxy-base-path ne concerne
# que la redirection de ports /absproxy/<port>/. Le service de conversation suit
# la même règle : il sert à la racine et n'émet que des URL relatives.
cd "$WORK" || die "impossible d'entrer dans $WORK"

lance_editeur() {
  # --ignore-last-opened : la maison du dev (~/.local/share/code-server) est
  # commune à tous ses projets, et code-server y retient le dernier dossier
  # ouvert — qu'il préfère au dossier donné ici. Or l'espace ne monte que le
  # projet en cours : sans cette option, ouvrir un second projet affichait
  # « Workspace does not exist » sur le dossier du précédent.
  # En conception, code-server s'ouvre sur CONV par défaut (I2) ; en projet, sur le dossier.
  local cible="$WORK"; [[ "$MODE" == conception ]] && cible="$CONV"
  code-server \
    --config "$LAB_DIR/code-server.yaml" \
    --abs-proxy-base-path "/ws/$LAB_UID" \
    --ignore-last-opened \
    "$cible" &
  PID_EDITEUR=$!; DEBUT_EDITEUR=$SECONDS
}
lance_chat() {
  node "$LAB_DIR/chat/server.js" &
  PID_CHAT=$!; DEBUT_CHAT=$SECONDS
}

ARRET=0; PID_EDITEUR=; PID_CHAT=; DELAI_EDITEUR=2; DELAI_CHAT=2; A_EDITEUR=0; A_CHAT=0
arrete() {
  ARRET=1
  # Tous les enfants : les deux services, et le `sleep` de la boucle de surveillance.
  # shellcheck disable=SC2046
  kill -TERM $(jobs -p) 2>/dev/null
}
trap arrete TERM INT

log "code-server sur :8080, dossier $WORK, à servir sous /ws/$LAB_UID/"
lance_editeur
log "service de conversation sur :8090, à servir sous /ws/$LAB_UID/_chat/"
lance_chat

# delai <secondes de vie> <délai courant> → délai à attendre avant de relancer
# (doublé jusqu'à 60 s tant que le service retombe en moins de 30 s, 2 s sinon).
delai() { if (( $1 >= 30 )); then echo 2; else echo $(( $2 < 60 ? $2 * 2 : 60 )); fi; }

# Surveillance par scrutation (une fois par seconde), et non par `wait -n` : un service qui
# tombe pendant qu'on attend l'autre serait récolté par bash sans que `wait -n` le rende
# ensuite — il ne serait jamais relancé (constaté). `kill -0` ne se trompe pas : bash récolte
# ses enfants dès leur fin, le PID disparaît.
while (( ! ARRET )); do
  if [[ -n "$PID_EDITEUR" ]] && ! kill -0 "$PID_EDITEUR" 2>/dev/null; then
    wait "$PID_EDITEUR" 2>/dev/null; rc=$?
    DELAI_EDITEUR=$(delai $(( SECONDS - DEBUT_EDITEUR )) "$DELAI_EDITEUR"); A_EDITEUR=$(( SECONDS + DELAI_EDITEUR )); PID_EDITEUR=
    (( ARRET )) || warn "code-server s'est arrêté (code $rc) — relance dans ${DELAI_EDITEUR} s ; le service de conversation continue"
  fi
  if [[ -n "$PID_CHAT" ]] && ! kill -0 "$PID_CHAT" 2>/dev/null; then
    wait "$PID_CHAT" 2>/dev/null; rc=$?
    DELAI_CHAT=$(delai $(( SECONDS - DEBUT_CHAT )) "$DELAI_CHAT"); A_CHAT=$(( SECONDS + DELAI_CHAT )); PID_CHAT=
    (( ARRET )) || warn "le service de conversation s'est arrêté (code $rc) — relance dans ${DELAI_CHAT} s ; l'éditeur continue"
  fi
  (( ARRET )) && break
  [[ -z "$PID_EDITEUR" ]] && (( SECONDS >= A_EDITEUR )) && lance_editeur
  [[ -z "$PID_CHAT" ]] && (( SECONDS >= A_CHAT )) && lance_chat
  sleep 1 & wait $! 2>/dev/null
done
wait
exit 0
