#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# auto.sh — relectures de nuit du lab par Claude Code, sans intervention humaine.
# Contrat chantiers/nuit-auto/CONTRAT.md v1 (I7). Mode d'emploi : automatisation/README.md.
#
#   bash automatisation/bin/auto.sh lancer [--date AAAA-MM-JJ] [--tache T] [--essai]
#   bash automatisation/bin/auto.sh rattraper       # 5 h 10 : reprend si statut ≠ fini,
#                                                   # lance la tâche de la nuit si aucun passage
#   bash automatisation/bin/auto.sh verifier        # 0 = rien ne peut attendre l'utilisateur
#   bash automatisation/bin/auto.sh etat [--json]
#   bash automatisation/bin/auto.sh planifier [--retirer] [--check]
#   bash automatisation/bin/auto.sh rotation [<tache> <app>] [--json]   # position de chaque
#                                                   # rotation ; la placer sur <app> (prochaine relue)
#   Réglages depuis lab-admin (contrat chantiers/automatisation-ui v1, I1–I3) :
#   bash automatisation/bin/auto.sh reglages --json
#   bash automatisation/bin/auto.sh journal <passage> [n]
#   bash automatisation/bin/auto.sh calendrier ecrire <fichier> | calendrier depot
#   bash automatisation/bin/auto.sh exclus ecrire <fichier>
#   bash automatisation/bin/auto.sh demande          # traite <état>/demande.json (unité systemd)
#   bash automatisation/bin/auto.sh prompts --json | prompts ecrire <fichier> | prompts depot <nom>
#
# Codes : 0 = passage fini (ou rien à faire) ; 1 = passage non fini / point bloquant ;
#         2 = usage ; 75 = un autre passage tient le verrou du moteur au-delà du délai.
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail
# shellcheck source=../lib/commun.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../lib" && pwd)/commun.sh"
# shellcheck source=../lib/passage.sh
source "$AUTO_LIB/passage.sh"

usage() { sed -n '2,25p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2; exit 2; }

verrou_moteur() {
  mkdir -p "$AUTO_STATE"; chmod 700 "$AUTO_STATE"
  exec 8>> "$AUTO_STATE/auto.lock"
  # AUTO_VERROU_ATTENTE : posé par « auto.sh demande » (une demande n'attend pas 30 min).
  local w="${AUTO_VERROU_ATTENTE:-$AUTO_LOCK_TIMEOUT}"
  flock -w "$w" 8 || { echo "✗ un autre passage tient le verrou du moteur depuis plus de ${w} s" >&2; exit 75; }
}

tache_du_jour() {  # tache_du_jour <date> → « tache<TAB>spec » ; code 3 = aucune tâche ce jour
  py calendrier "$AUTO_CALENDRIER" "$(date -d "$1" +%u)"
}

fin_epoch() {
  if [[ -n "${AUTO_FIN_EPOCH:-}" ]]; then echo "$AUTO_FIN_EPOCH"; else py fin "$1"; fi
}

# Dossiers de travail des passages finis, ou de plus de 7 jours : supprimés.
purger_travail() {
  local d id s
  [[ -d "$AUTO_WORK/travail" ]] || return 0
  for d in "$AUTO_WORK/travail"/*/; do
    [[ -d "$d" ]] || continue; id="$(basename "$d")"
    s="$(py etat-get "$AUTO_RUNS/$id/etat.json" statut 2>/dev/null)"
    if [[ "$s" == fini || -n "$(find "$d" -maxdepth 0 -mtime +7 2>/dev/null)" ]]; then supprimer_travail "$d"; fi
  done
}

finir() {  # écrit l'état final ; code de sortie du passage
  [[ "$STATUT_FINAL" == fini || "$STATUT_FINAL" == refuse ]] && racine_issue
  local s="$STATUT_FINAL" d="$DETAIL_FINAL"
  if [[ "$s" == fini ]]; then
    local npr=0; [[ -s "$RUN_DIR/pr-faites" ]] && npr="$(wc -l < "$RUN_DIR/pr-faites")"
    d="passage fini : $npr PR$( [[ -s "$RUN_DIR/sans-pr" ]] && echo ", $(wc -l < "$RUN_DIR/sans-pr") cible(s) en rapport seul")${d:+ — $d}"
    [[ "$ESSAI" == 1 ]] && d="essai fini (ni push, ni PR, ni email)"
  fi
  etat statut="$s" fin=maintenant detail="$d"
  rotation_valider
  log "■ passage $RUN_ID : $s — $d"
  [[ "$s" == fini ]]
}

# Enchaînement complet ou repris d'un passage (le dossier est ouvert, les cibles connues).
derouler() {  # derouler principale|reprise|apres
  local depart="$1"
  if [[ "$depart" != apres ]] && ! temoin claude-fini; then
    if ! claude_phases "$depart"; then
      noter "$(case "$CLAUDE_STATUT" in limite|auth) echo "$CLAUDE_STATUT" ;; *) echo echec ;; esac)" "$CLAUDE_DETAIL"
      return 1
    fi
  fi
  apres_claude
}

# Toutes les cibles examinées ont une PR de nuit ouverte : rien à relire, passage fini sans
# Claude ; la rotation avance (les apps sautées reviendront à leur tour, PR fusionnée ou non).
toutes_sautees() {
  if grep -q $'\texclue$' "$RUN_DIR/cibles-sautees" 2>/dev/null; then
    DETAIL_FINAL="rien à relire : toutes les cibles examinées sont exclues ou ont une PR de nuit ouverte ($(cut -f1 "$RUN_DIR/cibles-sautees" | paste -sd, -))"
  else
    DETAIL_FINAL="rien à relire : toutes les cibles ont une PR de nuit ouverte ($(cut -f1 "$RUN_DIR/cibles-sautees" | paste -sd, -))"
  fi
  rotation_valider sans-relecture
}

preparer_secrets_et_garde() {
  secrets_preparer
  trap 'secrets_nettoyer; x 30 docker rm -f "${CNAME:-auto-none}" > /dev/null 2>&1; x 30 docker network rm "${NET:-auto-none}" > /dev/null 2>&1' EXIT
}

# ── lancer ────────────────────────────────────────────────────────────────────
cmd_lancer() {
  local date="" tache="" essai=0 spec ligne
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --date)  [[ "${2:-}" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] && date -d "$2" > /dev/null 2>&1 || usage; date="$2"; shift ;;
      --tache) [[ "${2:-}" =~ ^[a-z][a-z0-9-]{0,30}$ ]] || usage; tache="$2"; shift ;;
      --essai) essai=1 ;;
      --rattrapage) RATTRAPAGE=1 ;;
      *) usage ;;
    esac
    shift
  done
  [[ -n "$date" ]] || date="$(date +%F)"
  nuits_en_pause && pause_refuser
  if [[ -n "$tache" ]]; then
    spec="$(py tache-cibles "$AUTO_CALENDRIER" "$tache")" || { echo "✗ tâche « $tache » absente du calendrier" >&2; exit 2; }
  else
    ligne="$(tache_du_jour "$date")"; case $? in 0) ;; 3) echo "aucune tâche le $date"; exit 0 ;; *) exit 2 ;; esac
    tache="${ligne%%$'\t'*}"; spec="${ligne#*$'\t'}"
  fi
  verrou_moteur
  preparer_secrets_et_garde
  [[ "$essai" == 1 ]] || purger_travail
  local id="$date-$tache"; [[ "$essai" == 1 ]] && id+="-essai"
  if [[ "$essai" == 1 ]]; then
    rm -rf -- "$AUTO_RUNS/$id"; supprimer_travail "$AUTO_WORK/travail/$id"
  elif [[ -f "$AUTO_RUNS/$id/etat.json" && "${RATTRAPAGE:-0}" != 1 ]]; then
    echo "✗ le passage $id existe déjà (statut $(py etat-get "$AUTO_RUNS/$id/etat.json" statut)) — « auto.sh rattraper » le reprend" >&2
    exit 1
  fi
  passage_ouvrir "$date" "$tache" "$essai"
  FIN_EPOCH="$(fin_epoch "$([[ "${RATTRAPAGE:-0}" == 1 ]] && echo "$AUTO_FIN_RATTRAPAGE" || echo "$AUTO_FIN")")"
  etat tache="$tache" date="$date" phase=principale statut=en_cours debut=maintenant fin= session_id= \
       detail="$([[ "${RATTRAPAGE:-0}" == 1 ]] && echo 'rattrapage d'"'"'un passage manquant' || echo 'passage lancé')"
  log "▶ passage $RUN_ID — cibles « $spec » — fin à $(date -d "@$FIN_EPOCH" '+%F %H:%M')$([[ "$essai" == 1 ]] && echo ' — ESSAI')"
  cibles_choisir "$spec" > "$RUN_DIR/cibles.demandees"
  case $? in
    0) ;;
    4) toutes_sautees; finir; publier_fin 0 "${RATTRAPAGE:-0}"; exit 0 ;;
    *) noter echec "aucune app dans la rotation"; finir; publier_fin "${RATTRAPAGE:-0}" "${RATTRAPAGE:-0}"; exit 1 ;;
  esac
  if ! cibles_preparer < "$RUN_DIR/cibles.demandees"; then
    noter echec "aucune cible n'a pu être clonée"; finir; publier_fin "${RATTRAPAGE:-0}" "${RATTRAPAGE:-0}"; exit 1
  fi
  contexte_preparer
  derouler principale
  finir; local rc=$?
  # Email : passage fini, ou fin de nuit (rattrapage). À 0 h, un échec attend le rattrapage — sauf
  # un jeton refusé, signalé tout de suite par l'alerte (publier_fin).
  publier_fin "$([[ "$STATUT_FINAL" == fini || "${RATTRAPAGE:-0}" == 1 ]] && echo 1 || echo 0)" "${RATTRAPAGE:-0}"
  exit $rc
}

# ── rattraper ─────────────────────────────────────────────────────────────────
cmd_rattraper() {
  [[ $# -eq 0 ]] || usage
  nuits_en_pause && pause_refuser
  local date ligne tache id statut
  date="${AUTO_DATE:-$(date +%F)}"    # AUTO_DATE : essais seulement
  ligne="$(tache_du_jour "$date")"; case $? in 0) ;; 3) echo "aucune tâche le $date"; exit 0 ;; *) exit 2 ;; esac
  tache="${ligne%%$'\t'*}"; id="$date-$tache"
  if [[ ! -f "$AUTO_RUNS/$id/etat.json" ]]; then
    mkdir -p "$AUTO_RUNS/$id"
    py etat "$AUTO_RUNS/$id/etat.json" tache="$tache" date="$date" statut=manque detail="aucun passage à 0 h : rattrapage"
    RATTRAPAGE=1 cmd_lancer --date "$date" --rattrapage
  fi
  verrou_moteur
  statut="$(py etat-get "$AUTO_RUNS/$id/etat.json" statut)"
  if [[ "$statut" == manque && ! -f "$AUTO_RUNS/$id/cibles" ]]; then
    RATTRAPAGE=1 cmd_lancer --date "$date" --rattrapage
  fi
  if [[ "$statut" == fini ]]; then echo "passage $id déjà fini — rien à rattraper"; exit 0; fi
  preparer_secrets_et_garde
  passage_ouvrir "$date" "$tache" 0
  FIN_EPOCH="$(fin_epoch "$AUTO_FIN_RATTRAPAGE")"
  log "▶ rattrapage de $RUN_ID (statut $statut) — fin à $(date -d "@$FIN_EPOCH" '+%F %H:%M')"
  if [[ "$statut" == auth ]]; then
    # Jeton refusé à 0 h : on ne relance la nuit que si l'utilisateur l'a renouvelé entre-temps.
    local res; res="$(claude_minimal "$AUTO_PRIV")"
    if [[ "${res%%$'\t'*}" != ok ]]; then
      noter auth "jeton Claude toujours refusé au rattrapage : $(cut -f3 <<< "$res" | head -c 160)"
      finir; publier_fin 1 1; exit 1
    fi
    # Aucune session n'a démarré : la relecture repart du début (pas de --resume).
    log "jeton Claude de nouveau accepté : la relecture repart du début"
    etat session_id= ; rm -f "$RUN_DIR/phase-interrompue" "$RUN_DIR/claude-fini"
  fi
  if [[ ! -s "$RUN_DIR/cibles" ]]; then
    # Rien n'avait pu être préparé : on reprend du début, avec les cibles déjà choisies si on les a.
    local spec="${ligne#*$'\t'}"
    if [[ -s "$RUN_DIR/cibles.demandees" ]]; then cp "$RUN_DIR/cibles.demandees" "$AUTO_PRIV/dem"
    else
      cibles_choisir "$spec" > "$AUTO_PRIV/dem"
      case $? in
        0) ;;
        4) toutes_sautees; finir; publier_fin 0 1; exit 0 ;;
        *) noter echec "aucune app dans la rotation"; finir; publier_fin 1 1; exit 1 ;;
      esac
    fi
    cp "$AUTO_PRIV/dem" "$RUN_DIR/cibles.demandees"
    cibles_preparer < "$RUN_DIR/cibles.demandees" || { noter echec "aucune cible n'a pu être clonée"; finir; publier_fin 1 1; exit 1; }
    etat statut=en_cours detail="rattrapage : passage repris du début"
    contexte_preparer
    derouler principale
  else
    local c manque=0
    for c in $(cibles_noms); do [[ -d "$TRAVAIL/work/$c/.git" && -d "$TRAVAIL/propre/$c/.git" ]] || manque=1; done
    if (( manque )); then
      noter echec "dossiers de travail du passage disparus — rattrapage impossible"
    elif [[ "$statut" == refuse ]] || ! temoin claude-fini; then
      # Correctif rejeté par le moteur : la session reprend pour le corriger (sans rejouer la suite).
      if [[ "$statut" == refuse ]]; then rm -f "$RUN_DIR/claude-fini"; echo refus > "$RUN_DIR/phase-interrompue"; fi
      etat statut=en_cours phase=reprise detail="rattrapage : reprise de la session"
      derouler reprise
    else
      etat statut=en_cours detail="rattrapage : contrôles et publication"
      derouler apres
    fi
  fi
  finir; local rc=$?
  publier_fin 1 1
  exit $rc
}

# ── rotation ──────────────────────────────────────────────────────────────────
# Sans argument : pour chaque tâche en rotation:N, la position et les N prochaines apps (non
# exclues). <tache> <app> : place la position sur <app> (la prochaine nuit de cette tâche la relit
# en premier). --json en fin : rend « reglages --json » (I2), messages d'erreur sans « ✗ ».
cmd_rotation() {
  local liste=() t spec idx i k n app json=0 pre="✗ "
  if [[ $# -gt 0 && "${!#}" == --json ]]; then json=1; pre=""; set -- "${@:1:$(($# - 1))}"; fi
  mapfile -t liste < <(rotation_liste)
  (( ${#liste[@]} > 0 )) || { echo "${pre}rotation vide" >&2; exit 1; }
  if [[ $# -eq 0 ]]; then
    (( json )) && { reglages_json; return; }
    while IFS=$'\t' read -r _ t spec; do
      [[ "$spec" =~ ^rotation:([0-9]+)$ ]] || continue
      n="${BASH_REMATCH[1]}"
      idx="$(cat "$AUTO_STATE/rotation-$t" 2>/dev/null)"; [[ "$idx" =~ ^[0-9]+$ ]] || idx=0
      printf '%-10s position %2d/%d — prochaines :' "$t" "$(( idx % ${#liste[@]} ))" "${#liste[@]}"
      for (( i = 0, k = 0; i < ${#liste[@]} && k < n; i++ )); do
        app="${liste[$(( (idx + i) % ${#liste[@]} ))]}"
        app_exclue "$app" && continue
        printf ' %s' "$app"; k=$((k + 1))
      done; echo
    done < <(py calendrier-taches "$AUTO_CALENDRIER" | sort -u -k2,2)
    return 0
  fi
  if [[ $# -ne 2 || ! "$1" =~ ^[a-z][a-z0-9-]{0,30}$ ]]; then
    (( json )) && { echo "Usage : auto.sh rotation <tache> <app> --json" >&2; exit 2; }
    usage
  fi
  t="$1"; app="$2"
  py calendrier-taches "$AUTO_CALENDRIER" | awk -F'\t' -v t="$t" '$2 == t && $3 ~ /^rotation:/ { f = 1 } END { exit !f }' \
    || { echo "${pre}« $t » n'est pas une tâche en rotation" >&2; exit 2; }
  for (( i = 0; i < ${#liste[@]}; i++ )); do
    if [[ "${liste[$i]}" == "$app" ]]; then
      app_exclue "$app" && { echo "${pre}app exclue : « $app » est exclue des relectures" >&2; exit 2; }
      mkdir -p "$AUTO_STATE"; chmod 700 "$AUTO_STATE"
      printf '%s\n' "$i" > "$AUTO_STATE/rotation-$t"; chmod 600 "$AUTO_STATE/rotation-$t"
      if (( json )); then reglages_json; else echo "rotation $t : prochaine app relue = $app (position $i)"; fi
      return 0
    fi
  done
  echo "${pre}« $app » n'est pas dans la rotation (apps du superutilisateur avec un dépôt GitHub)" >&2; exit 2
}

# ── réglages (contrat automatisation-ui v1, I2) ───────────────────────────────
# Sorties JSON lues par le moteur lab-mcp, dans son conteneur : ni verrou, ni entrée standard ;
# erreur ⇒ code ≠ 0 et une première ligne de stderr lisible, sans chemin ni secret.
erreur_json() { echo "$2" >&2; exit "$1"; }   # erreur_json <code> <message>
reglages_json() {
  local apps=()
  mapfile -t apps < <(rotation_liste)
  calendrier_effectif
  py reglages "$AUTO_CALENDRIER" "$AUTO_DIR_PROMPTS" "$AUTO_STATE" --apps "${apps[@]}" --fixes _racine "${apps[@]}" \
     --relais "$AUTO_DIR/relais/relais.conf"
}
cmd_reglages() {
  [[ $# -eq 1 && "$1" == --json ]] || erreur_json 2 "Usage : auto.sh reglages --json"
  reglages_json
}
cmd_journal() {
  [[ $# -ge 1 && $# -le 2 ]] || erreur_json 2 "Usage : auto.sh journal <passage> [n]"
  py journal "$AUTO_RUNS" "$@"
}
# Fichier d'entrée posé par le moteur dans <état>/ : supprimé dans tous les cas (outils.py le fait ;
# ceci rattrape un outils.py interrompu). Jamais un fichier hors de ce dossier.
entree_supprimer() {
  [[ -f "$1" && ! -L "$1" && "$(realpath -m -- "$(dirname -- "$1")")" == "$(realpath -m -- "$AUTO_STATE")" ]] && rm -f -- "$1"
  return 0
}
cmd_calendrier() {
  local apps=() rc
  case "${1:-}" in
    ecrire)
      [[ $# -eq 2 ]] || erreur_json 2 "Usage : auto.sh calendrier ecrire <fichier>"
      mapfile -t apps < <(rotation_liste)
      py calendrier-ecrire "$2" "$AUTO_STATE" "$AUTO_DIR_PROMPTS" --fixes _racine "${apps[@]}"; rc=$?
      entree_supprimer "$2"
      (( rc == 0 )) || exit "$rc"
      reglages_json ;;
    depot)
      [[ $# -eq 1 ]] || erreur_json 2 "Usage : auto.sh calendrier depot"
      rm -f -- "$AUTO_STATE/calendrier.conf"
      reglages_json ;;
    *) erreur_json 2 "Usage : auto.sh calendrier ecrire <fichier> | calendrier depot" ;;
  esac
}
cmd_exclus() {
  local apps=() rc
  [[ $# -eq 2 && "$1" == ecrire ]] || erreur_json 2 "Usage : auto.sh exclus ecrire <fichier>"
  mapfile -t apps < <(rotation_liste)
  py exclus-ecrire "$2" "$AUTO_STATE" --apps "${apps[@]}"; rc=$?
  entree_supprimer "$2"
  (( rc == 0 )) || exit "$rc"
  reglages_json
}

# ── prompts (contrat automatisation-ui v3, I7) ────────────────────────────────
# Surcharges dans <état>/prompts/ (jamais d'écriture dans automatisation/prompts/) ; relais-*.md
# validés avec les marqueurs du relais, que relais.py substitue.
prompts_json() { py prompts "$AUTO_DIR_PROMPTS" "$AUTO_STATE/prompts"; }
cmd_prompts() {
  local rc
  case "${1:-}" in
    --json) [[ $# -eq 1 ]] || erreur_json 2 "Usage : auto.sh prompts --json"; prompts_json ;;
    ecrire)
      [[ $# -eq 2 ]] || erreur_json 2 "Usage : auto.sh prompts ecrire <fichier>"
      py prompts-ecrire "$2" "$AUTO_STATE" "$AUTO_DIR_PROMPTS"; rc=$?
      entree_supprimer "$2"
      (( rc == 0 )) || exit "$rc"
      prompts_json ;;
    depot)
      [[ $# -eq 2 ]] || erreur_json 2 "Usage : auto.sh prompts depot <nom>"
      py prompts-depot "$AUTO_STATE" "$AUTO_DIR_PROMPTS" "$2" || exit $?
      prompts_json ;;
    *) erreur_json 2 "Usage : auto.sh prompts --json | ecrire <fichier> | depot <nom>" ;;
  esac
}

# ── demande (contrat automatisation-ui v1, I3) ────────────────────────────────
# Lancé par l'unité systemd utilisateur lab-auto-demande.service quand le moteur a déposé
# <état>/demande.json. Une demande à la fois (flock sur demande.lock) ; pendant le traitement,
# demande.en-cours.json existe ; le résultat est demande-resultat.json (sortie filtrée, ≤ 8 Kio).
: "${AUTO_DUREE_MANUELLE:=300}"        # minutes : fin d'un passage lancé à la main
: "${AUTO_DEMANDE_ATTENTE:=10}"        # secondes d'attente du verrou du moteur (puis code 75)
: "${AUTO_RELAIS_SH:=$AUTO_DIR/relais/relais.sh}"
demande_executer() {  # demande_executer <type> <tache> <sortie> → code de la commande
  local type="$1" tache="$2" out="$3" args=() fin
  [[ "$AUTO_DUREE_MANUELLE" =~ ^[0-9]{1,4}$ ]] && (( AUTO_DUREE_MANUELLE > 0 )) || AUTO_DUREE_MANUELLE=300
  fin=$(( $(date +%s) + AUTO_DUREE_MANUELLE * 60 ))
  case "$type" in
    lancer|rattraper)
      args=("$type"); [[ "$type" == lancer && -n "$tache" ]] && args+=(--tache "$tache")
      x $(( AUTO_DUREE_MANUELLE * 60 + 10800 )) env -u AUTO_PRIV -u AUTO_SECRETS -u JOURNAL \
        AUTO_FIN_EPOCH="$fin" AUTO_VERROU_ATTENTE="$AUTO_DEMANDE_ATTENTE" \
        bash "$AUTO_DIR/bin/auto.sh" "${args[@]}" > "$out" 2>&1 ;;
    verifier)
      x 900 env -u AUTO_PRIV -u AUTO_SECRETS -u JOURNAL bash "$AUTO_DIR/bin/auto.sh" verifier > "$out" 2>&1 ;;
    verifier-relais)
      x 300 env -u AUTO_PRIV -u AUTO_SECRETS -u JOURNAL bash "$AUTO_RELAIS_SH" verifier > "$out" 2>&1 ;;
    *) echo "demande invalide" > "$out"; return 2 ;;
  esac
}
cmd_demande() {
  [[ $# -eq 0 ]] || usage
  local dem="$AUTO_STATE/demande.json" enc="$AUTO_STATE/demande.en-cours.json" res="$AUTO_STATE/demande-resultat.json"
  local out ligne type tache debut code
  [[ -d "$AUTO_STATE" ]] || exit 0
  exec 9>> "$AUTO_STATE/demande.lock"
  flock -n 9 || { echo "une demande est déjà en traitement"; exit 0; }
  secrets_preparer "$(registry_state_dir)/relais/claude-token"
  trap secrets_nettoyer EXIT
  out="$AUTO_PRIV/demande.out"
  # Traitement interrompu (arrêt de la machine, unité tuée) : rendu comme tel, puis on continue.
  if [[ -e "$enc" || -L "$enc" ]]; then
    echo "traitement interrompu avant sa fin (arrêt de la machine ou de l'unité) : rien n'a été rendu" > "$out"
    py demande-resultat "$enc" "$out" "$AUTO_SECRETS" "$res" "$(py maintenant)" 1
    rm -f -- "$enc"
  fi
  [[ -e "$dem" || -L "$dem" ]] || exit 0
  mv -fT -- "$dem" "$enc" || { echo "✗ demande non prise en charge" >&2; exit 1; }
  debut="$(py maintenant)"
  if ligne="$(py demande-lire "$enc")"; then
    type="${ligne%%$'\t'*}"; tache="${ligne#*$'\t'}"
    demande_executer "$type" "$tache" "$out"; code=$?
  else
    echo "demande invalide" > "$out"; code=2
  fi
  py demande-resultat "$enc" "$out" "$AUTO_SECRETS" "$res" "$debut" "$code"
  rm -f -- "$enc"
  echo "demande traitée : ${type:-invalide} — code $code"
}

# ── etat ──────────────────────────────────────────────────────────────────────
cmd_etat() {
  case "${1:-}" in
    "") py etat-liste "$AUTO_RUNS" ;;
    --json)
      # I2 : etat --json [n], n de 1 à 60 (14 par défaut).
      if [[ $# -eq 2 ]]; then
        [[ "$2" =~ ^[0-9]{1,2}$ ]] && (( $2 >= 1 && $2 <= 60 )) || erreur_json 2 "Nombre de passages attendu entre 1 et 60."
        py etat-liste "$AUTO_RUNS" --json "$((10#$2))"
      else
        [[ $# -eq 1 ]] || erreur_json 2 "Usage : auto.sh etat --json [n]"
        py etat-liste "$AUTO_RUNS" --json
      fi ;;
    *) usage ;;
  esac
}

case "${1:-}" in
  lancer)    shift; cmd_lancer "$@" ;;
  rattraper) shift; cmd_rattraper "$@" ;;
  verifier)  shift; source "$AUTO_LIB/verifier.sh"; cmd_verifier "$@" ;;
  etat)      shift; cmd_etat "$@" ;;
  planifier) shift; source "$AUTO_LIB/planifier.sh"; cmd_planifier "$@" ;;
  rotation)  shift; cmd_rotation "$@" ;;
  reglages)  shift; cmd_reglages "$@" ;;
  journal)   shift; cmd_journal "$@" ;;
  calendrier) shift; cmd_calendrier "$@" ;;
  exclus)    shift; cmd_exclus "$@" ;;
  demande)   shift; cmd_demande "$@" ;;
  prompts)   shift; cmd_prompts "$@" ;;
  -h|--help) usage ;;
  *) usage ;;
esac
