# shellcheck shell=bash
# ─────────────────────────────────────────────────────────────────────────────
# automatisation/lib/planifier.sh — `auto.sh planifier [--retirer] [--check]` (I7).
# Pose (ou retire) dans la crontab de l'utilisateur courant, et RIEN D'AUTRE :
#     # lab-auto : relectures de nuit (automatisation/bin/auto.sh) …
#     0 0 * * * /bin/bash <dépôt>/automatisation/bin/auto.sh lancer > /dev/null 2>&1
#     10 5 * * * /bin/bash <dépôt>/automatisation/bin/auto.sh rattraper > /dev/null 2>&1
# Nos lignes sont reconnues au chemin de CE auto.sh ; aucune autre ligne n'est touchée.
# --check : ne fait rien, dit ce qui serait fait (code 1 s'il reste quelque chose à faire).
# Essais : AUTO_CRONTAB_FILE=<fichier> remplace la crontab (lue et écrite à sa place).
#
# Et, depuis le contrat automatisation-ui v1 (I3), les unités systemd UTILISATEUR qui traitent les
# demandes de lab-admin (automatisation/systemd/lab-auto-demande.{path,service}, gabarits) :
# copiées dans ~/.config/systemd/user/ avec __ETAT_AUTO__ et __RACINE__ remplacés, puis
# `systemctl --user enable --now lab-auto-demande.path`. systemctl absent ou sans session : dit,
# code 1 pour --check, mais jamais d'échec de la partie crontab.
# Essais : AUTO_SYSTEMD_DIR=<dossier> (au lieu de ~/.config/systemd/user), AUTO_SYSTEMCTL=<faux>.
# ─────────────────────────────────────────────────────────────────────────────

cron_lire() {
  if [[ -n "${AUTO_CRONTAB_FILE:-}" ]]; then cat "$AUTO_CRONTAB_FILE" 2>/dev/null; return 0; fi
  x 20 crontab -l 2>/dev/null; return 0
}
cron_ecrire() {  # cron_ecrire <fichier>
  if [[ -n "${AUTO_CRONTAB_FILE:-}" ]]; then cat "$1" > "$AUTO_CRONTAB_FILE"; return; fi
  x 20 crontab "$1"
}

SD_UNITES=(lab-auto-demande.path lab-auto-demande.service)
sd_dir() { echo "${AUTO_SYSTEMD_DIR:-${XDG_CONFIG_HOME:-${HOME:-/nonexistent}/.config}/systemd/user}"; }
sctl() { x 30 "${AUTO_SYSTEMCTL:-systemctl}" --user "$@"; }
sd_disponible() {  # raison sur stdout si indisponible
  command -v "${AUTO_SYSTEMCTL:-systemctl}" > /dev/null 2>&1 || { echo "systemctl absent"; return 1; }
  sctl show-environment > /dev/null 2>&1 \
    || { echo "pas de session systemd utilisateur (sudo loginctl enable-linger $(id -un))"; return 1; }
}
sd_rendre() {  # sd_rendre <unité> → contenu avec les chemins de ce lab
  local racine; racine="$(cd "$AUTO_DIR/.." && pwd)"
  sed -e "s|__ETAT_AUTO__|$AUTO_STATE|g" -e "s|__RACINE__|$racine|g" "$AUTO_DIR/systemd/$1"
}
sd_chemins_ok() {  # systemd lit « % » comme un spécificateur, une espace comme un séparateur
  local racine; racine="$(cd "$AUTO_DIR/.." && pwd)"
  [[ "$AUTO_STATE" =~ ^/[A-Za-z0-9._/+-]+$ && "$racine" =~ ^/[A-Za-z0-9._/+-]+$ ]]
}
sd_actif() {  # chemin activé ET démarré
  [[ "$(sctl is-enabled lab-auto-demande.path 2>/dev/null)" == enabled && "$(sctl is-active lab-auto-demande.path 2>/dev/null)" == active ]]
}

planifier_systemd() {  # planifier_systemd <retirer 0|1> <check 0|1> → 0 = rien à faire ou fait
  local retirer="$1" check="$2" dir u raison afaire=() change=0
  # Garde-fou des essais : une crontab factice n'entraîne jamais le systemd réel de l'hôte.
  if [[ -n "${AUTO_CRONTAB_FILE:-}" && ( -z "${AUTO_SYSTEMD_DIR:-}" || -z "${AUTO_SYSTEMCTL:-}" ) ]]; then
    echo "Unités systemd : non touchées (crontab factice sans AUTO_SYSTEMD_DIR ni AUTO_SYSTEMCTL)."; return 0
  fi
  dir="$(sd_dir)"
  if (( retirer )); then
    local dispo=0
    sd_disponible > /dev/null && dispo=1
    for u in "${SD_UNITES[@]}"; do [[ -e "$dir/$u" ]] && afaire+=("retirer $dir/$u"); done
    if (( dispo )) && [[ "$(sctl is-enabled lab-auto-demande.path 2>/dev/null)" == enabled ]]; then
      afaire+=("systemctl --user disable --now lab-auto-demande.path")
    fi
    if (( ${#afaire[@]} == 0 )); then echo "Unités systemd : rien à faire (demandes de lab-admin non traitées)."; return 0; fi
    if (( check )); then echo "Unités systemd — seraient modifiées (rien n'est fait) :"; printf '  %s\n' "${afaire[@]}"; return 1; fi
    (( dispo )) && sctl disable --now lab-auto-demande.path > /dev/null 2>&1
    for u in "${SD_UNITES[@]}"; do rm -f -- "$dir/$u"; done
    (( dispo )) && sctl daemon-reload > /dev/null 2>&1
    echo "✓ unités systemd des demandes retirées$( (( dispo )) || echo " (fichiers seulement : systemctl indisponible)")"
    return 0
  fi
  if ! sd_chemins_ok; then
    echo "✗ unités systemd non installées : chemin du lab ou de l'état avec espace, « % » ou caractère spécial"
    return 1
  fi
  for u in "${SD_UNITES[@]}"; do
    [[ -f "$dir/$u" ]] && [[ "$(cat "$dir/$u")" == "$(sd_rendre "$u")" ]] || afaire+=("écrire $dir/$u")
  done
  if ! raison="$(sd_disponible)"; then
    echo "✗ unités systemd (demandes de lab-admin) : $raison — rien n'est installé"
    return 1
  fi
  sd_actif || afaire+=("systemctl --user enable --now lab-auto-demande.path")
  if (( ${#afaire[@]} == 0 )); then echo "Unités systemd : rien à faire (demandes de lab-admin traitées)."; return 0; fi
  if (( check )); then echo "Unités systemd — seraient modifiées (rien n'est fait) :"; printf '  %s\n' "${afaire[@]}"; return 1; fi
  mkdir -p -- "$dir" || { echo "✗ dossier $dir non créé"; return 1; }
  for u in "${SD_UNITES[@]}"; do
    if ! [[ -f "$dir/$u" && "$(cat "$dir/$u")" == "$(sd_rendre "$u")" ]]; then
      sd_rendre "$u" > "$dir/.$u.tmp" && chmod 644 "$dir/.$u.tmp" && mv -f -- "$dir/.$u.tmp" "$dir/$u" \
        || { rm -f -- "$dir/.$u.tmp"; echo "✗ $dir/$u non écrit"; return 1; }
      change=1
    fi
  done
  (( change )) && { sctl daemon-reload > /dev/null 2>&1 || { echo "✗ systemctl --user daemon-reload a échoué"; return 1; }; }
  if ! sd_actif; then
    sctl enable --now lab-auto-demande.path > /dev/null 2>&1 || { echo "✗ systemctl --user enable --now lab-auto-demande.path a échoué"; return 1; }
  fi
  echo "✓ unités systemd : lab-auto-demande.path activé ($dir)"
}

planifier_cron() {  # planifier_cron <retirer 0|1> <check 0|1>
  local retirer="$1" check="$2"
  [[ -n "${AUTO_CRONTAB_FILE:-}" ]] || command -v crontab > /dev/null || { echo "✗ commande crontab absente" >&2; return 1; }
  local bin="$AUTO_DIR/bin/auto.sh" cur new tmp
  local l1="0 0 * * * /bin/bash $bin lancer > /dev/null 2>&1"
  local l2="10 5 * * * /bin/bash $bin rattraper > /dev/null 2>&1"
  local com="# lab-auto : relectures de nuit (automatisation/bin/auto.sh) — lancer 0 h, rattraper 5 h 10"
  cur="$(cron_lire)"
  # Ce qui n'est pas à nous, tel quel.
  local autres; autres="$(grep -vF -- "$bin" <<< "$cur" | grep -vxF -- "$com")"
  if (( retirer )); then new="$autres"; else new="${autres:+$autres$'\n'}$com"$'\n'"$l1"$'\n'"$l2"; fi
  new="$(sed '/./,$!d' <<< "$new")"   # pas de lignes vides en tête
  if [[ "$(sed '/^$/d' <<< "$cur")" == "$(sed '/^$/d' <<< "$new")" ]]; then
    echo "Crontab : rien à faire ($( (( retirer )) && echo 'relectures non planifiées' || echo 'relectures déjà planifiées'))."
    return 0
  fi
  if (( check )); then
    echo "Crontab — serait modifiée (rien n'est écrit) :"
    diff <(printf '%s\n' "$cur") <(printf '%s\n' "$new") | grep -E '^[<>]' | sed 's/^</  retirée :/; s/^>/  ajoutée :/'
    return 1
  fi
  tmp="$(mktemp "${TMPDIR:-/tmp}/lab-auto-cron.XXXXXX")"
  printf '%s\n' "$new" > "$tmp"
  if cron_ecrire "$tmp"; then
    rm -f "$tmp"
    (( retirer )) && echo "✓ relectures de nuit retirées de la crontab" || { echo "✓ planifié :"; echo "  $l1"; echo "  $l2"; }
  else
    rm -f "$tmp"; echo "✗ écriture de la crontab refusée" >&2; return 1
  fi
}

cmd_planifier() {
  local retirer=0 check=0 rc sd
  while [[ $# -gt 0 ]]; do
    case "$1" in --retirer) retirer=1 ;; --check) check=1 ;; *) usage ;; esac; shift
  done
  planifier_cron "$retirer" "$check"; rc=$?
  planifier_systemd "$retirer" "$check"; sd=$?
  # --check : code 1 s'il reste quoi que ce soit à faire. Sinon, un échec côté systemd est dit
  # mais ne fait pas échouer la partie crontab.
  if (( check )); then (( rc == 0 && sd == 0 )); return; fi
  # I10 (contrat automatisation-ui v3) : ce qui est planifié, relu par « reglages --json ».
  if (( rc == 0 )); then
    if (( retirer )); then rm -f -- "$AUTO_STATE/planification.json"
    else
      py planification-ecrire "$AUTO_STATE" "0 0 * * *" "10 5 * * *" "$AUTO_FIN" "$AUTO_FIN_RATTRAPAGE" \
         "${AUTO_DUREE_MANUELLE:-300}" "$( (( sd == 0 )) && echo 1 || echo 0)" \
        || echo "⚠ planification.json non écrit"
    fi
  fi
  return "$rc"
}
