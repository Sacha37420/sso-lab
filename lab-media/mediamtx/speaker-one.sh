#!/bin/sh
# Lecteur d'UN haut-parleur (chantier haut-parleur, contrat v1 ; état de la sortie : v2 ; boucle
# imposée : v3) — lancé et arrêté par capture.sh.
#
#   speaker-one.sh <id> <pcm ALSA> <carte du mixeur|-> <contrôle|-> <volume|->
#
# Ce que dit une personne autorisée (publication WHIP sur speaker/<id>, décidée par le hook de
# l'app) est lu ici en RTSP — ce lecteur est le SEUL à pouvoir lire ce chemin, avec les
# identifiants de la source capture — et joué sur la sortie ALSA déclarée au registre :
#
#   ffmpeg (RTSP → PCM s16le 48 kHz stéréo, sans tampon)  ─fifo─▶  aplay (tampon ALSA borné)
#
# Déroulé :
#   1. au démarrage (et après toute erreur de sortie) : réglage du mixeur — `<contrôle>` mis à
#      `<volume>` % et réactivé (unmute) ; rien d'autre n'est touché, ni les entrées (micros), ni
#      « Auto-Mute Mode » — puis essai d'ouverture de la sortie (0,1 s de silence) ;
#   2. statut écrit dans <MEDIA_SPEAKER_STATUS_DIR>/<id> : `idle`, `error mixer` ou
#      `error output`, rafraîchi toutes les 2 s (lab-media-auth le lit ; trop vieux = capture absente) ;
#      à côté, <id>.mixer : la sortie brute de `amixer -c <carte> contents`, relue au même rythme
#      (contrat v2 : prise branchée, volume, coupure — LECTURE seule ; seul mixer() écrit) ;
#   3. attente d'un déclencheur dans /state/talk (écrit par lab-media-auth) : ligne
#      `<id> <génération> <prêt>`. Génération plus récente (une publication vient d'être autorisée) :
#      connexion tentée toutes les 0,3 s pendant 15 s au plus ; « prêt » à 1 : connexion tentée.
#      Sinon, AUCUNE connexion : ni appel au hook, ni ouverture de la carte son ;
#   4. la carte son n'est ouverte qu'au premier échantillon reçu (porte `dd` : 4 octets = une
#      trame, écartée) — une tentative sans publieur ne l'ouvre jamais.
#
#   5. BOUCLE IMPOSÉE (contrat v3, §10.4) — seulement quand personne ne parle (ni parole en cours,
#      ni génération récente en attente) : /state/loops (écrit par lab-media-auth) porte
#      `<id> <génération> <répétitions|-> <webm|ogg|mp4> <début>` et le message est /loops/<id>
#      (volume `loops`, lu seulement ici). Nouvelle génération ⇒ message mesuré une fois (ffprobe :
#      une piste audio ; décodage complet compté : > 120,5 s ou illisible ⇒ `error`), puis joué
#      en boucle sur la MÊME sortie (ffmpeg -re → fifo → aplay, mêmes réglages de tampon), un
#      silence de MEDIA_SPEAKER_LOOP_PAUSE_MS entre deux lectures. Pendant la lecture et le
#      silence, /state/talk et /state/loops sont relus toutes les 0,1 s : une génération de parole
#      plus récente (ou « prêt ») tue ffmpeg et aplay ET les attend avant d'ouvrir la parole
#      (la boucle se tait avant que la parole commence) ; la lecture interrompue n'est pas comptée,
#      la boucle reprend AU DÉBUT après la parole. Progression dans <statut>/<id>.loop :
#      `<génération> <pending|playing|suspended|finished|error> <lectures complètes> <durée s|->
#      <erreur|->` (lab-media-auth la recopie et efface le message dès que la boucle n'est plus
#      active). Lecteur relancé : la génération du plan est reprise, le compteur aussi (lu dans
#      <id>.loop), la lecture repart au début. Le message n'est décodé que depuis /loops, jamais
#      recopié ailleurs ; ffmpeg n'y accepte que le démultiplexeur du type déclaré et les
#      décodeurs opus, vorbis, aac (donnée venue d'Internet, et ce conteneur a le matériel).
#
# Un échec ALSA (carte absente, contrôle inconnu, sortie occupée) passe le statut à `error` et
# fait réessayer toutes les 5 s : jamais d'arrêt du conteneur ni de la capture vidéo (ce
# travailleur est un processus à part, relancé par le superviseur s'il meurt).
# SIGTERM : ffmpeg et aplay sont tués ET attendus, le statut est retiré.
set -u

ID="$1"; PCM="$2"; MCARD="$3"; MCTL="$4"; MVOL="$5"
STATUS_DIR="${MEDIA_SPEAKER_STATUS_DIR:-/speakers}"
TALK="${MEDIA_SPEAKER_TALK:-/state/talk}"
RUN="${MEDIA_CAPTURE_RUN:-/tmp/lab-capture}/spk"
PW="$LAB_MEDIA_SOURCE_CAPTURE_PUBLISH_PASSWORD"     # [A-Za-z0-9_-] : contrôlé par capture.sh
URL="rtsp://${LAB_MEDIA_SOURCE_CAPTURE_PUBLISH_USER}:${PW}@${MEDIA_CAPTURE_RTSP_HOST:-lab-media-rtsp}:8554/speaker/${ID}"
# Tampon ALSA : la latence ajoutée par la carte est au plus ce tampon ; la lecture démarre à sa
# moitié (marge contre la gigue du réseau). 40 à 1000 ms, défaut 160.
BUF_MS="${MEDIA_SPEAKER_BUFFER_MS:-160}"
case "$BUF_MS" in ''|*[!0-9]*) BUF_MS=160;; esac
if [ "$BUF_MS" -lt 40 ] || [ "$BUF_MS" -gt 1000 ]; then BUF_MS=160; fi
ST="$STATUS_DIR/$ID"
FIFO="$RUN/$ID.pcm"
ff=""; ap=""
# Boucle imposée (contrat v3)
LOOPS="${MEDIA_SPEAKER_LOOPS:-/state/loops}"
LDIR="${MEDIA_SPEAKER_LOOP_DIR:-/loops}"
LMSG="$LDIR/$ID"
LST="$ST.loop"
LPAUSE="${MEDIA_SPEAKER_LOOP_PAUSE_MS:-1000}"
case "$LPAUSE" in ''|*[!0-9]*) LPAUSE=1000;; esac
if [ "$LPAUSE" -gt 10000 ]; then LPAUSE=1000; fi
LOOP_MAX_BYTES=23136000      # 120,5 s de PCM s16le 48 kHz stéréo (192 000 octets/s)
LG=""; LREP=0; LKIND=""; LIN=""; LCOUNT=0; LSTATE=""; LDUR=-; LDETAIL=-
PG=""; PREP=0; PKIND=""

log() { echo "[speaker] $ID : $*" >&2; }
# Une panne qui dure ne remplit pas le journal : un message d'échec n'est répété que s'il change.
last_fail=""
fail() { [ "$1" = "$last_fail" ] || log "$1"; last_fail="$1"; }
status() { printf '%s\n' "$1" > "$ST.tmp" 2>/dev/null && mv -f "$ST.tmp" "$ST"; }

stop() {
  [ -n "$ff" ] && kill -TERM "$ff" 2>/dev/null
  [ -n "$ap" ] && kill -TERM "$ap" 2>/dev/null
  [ -n "$ff" ] && wait "$ff" 2>/dev/null
  [ -n "$ap" ] && wait "$ap" 2>/dev/null
  # <id>.mixer est GARDÉ : dernière valeur connue, que lab-media-auth rend avec sa date (offline).
  # <id>.loop est GARDÉ aussi : un lecteur relancé reprend le compteur de la même génération.
  rm -f "$ST" "$ST.tmp" "$ST.mixer.tmp" "$LST.tmp" "$FIFO" "$RUN/$ID.ff" "$RUN/$ID.ap"
  exit 0
}
trap stop TERM INT

pause() { sleep "$1" & wait $!; }

# Erreurs d'ffmpeg (elles citent l'URL, donc le mot de passe) : masquées avant le journal.
show_errors() {   # show_errors <fichier> <étiquette>
  [ -s "$1" ] || return 0
  sed "s#$PW#***#g; s#^#[$2 $ID] #" "$1" | head -20 >&2
}

mixer() {
  [ "$MCARD" = - ] && return 0
  out="$(amixer -q -c "$MCARD" sset "$MCTL" "${MVOL}%" unmute 2>&1)" && return 0
  fail "réglage du mixeur (carte $MCARD, $MCTL ${MVOL} %) en échec : $(printf '%s' "$out" | head -1) — nouvel essai toutes les 5 s"
  return 1
}

probe() {
  out="$(head -c 19200 /dev/zero | aplay -q -D "$PCM" -t raw -f S16_LE -c 2 -r 48000 2>&1)" && return 0
  fail "sortie $PCM impossible à ouvrir : $(printf '%s' "$out" | head -1) — nouvel essai toutes les 5 s"
  return 1
}

read_talk() {   # pose GEN et READY ; builtins seulement (lu toutes les 0,2 s)
  GEN=0; READY=0
  [ -r "$TALK" ] || return 0
  while read -r i g r _; do
    [ "$i" = "$ID" ] || continue
    case "$g" in ''|*[!0-9]*) g=0;; esac
    [ "$r" = 1 ] || r=0
    GEN="$g"; READY="$r"
    break
  done < "$TALK"
}

# ── boucle imposée (contrat v3) ──
running() {   # running <pid> : vivant et pas zombie (builtins seulement : appelé toutes les 0,1 s)
  [ -n "$1" ] && [ -r "/proc/$1/stat" ] || return 1
  read -r _st < "/proc/$1/stat" 2>/dev/null || return 1
  _st="${_st##*) }"
  [ "${_st%% *}" != Z ]
}

read_loop() {   # pose PG (génération, vide = aucune boucle), PREP (0 = sans fin), PKIND ; builtins seulement
  PG=""; PREP=0; PKIND=""
  [ -r "$LOOPS" ] || return 0
  while read -r i g r k _; do
    [ "$i" = "$ID" ] || continue
    case "$g" in ''|*[!0-9]*) return 0;; esac
    case "$r" in -) r=0;; ''|*[!0-9]*) return 0;; esac
    case "$k" in webm|ogg|mp4) ;; *) return 0;; esac
    [ "${#g}" -le 18 ] && [ "${#r}" -le 4 ] && [ "$r" -le 1000 ] || return 0
    PG="$g"; PREP="$r"; PKIND="$k"
    return 0
  done < "$LOOPS"
}

loop_status() {   # progression, lue par lab-media-auth
  if [ "$LDUR" = - ]; then d=-; else d="$((LDUR / 10)).$((LDUR % 10))"; fi
  printf '%s %s %s %s %s\n' "$LG" "$LSTATE" "$LCOUNT" "$d" "$LDETAIL" > "$LST.tmp" 2>/dev/null && mv -f "$LST.tmp" "$LST"
}

talk_wanted() {   # une parole vient d'être autorisée, ou est en cours ?
  read_talk
  [ "$GEN" -gt "$last" ] || [ "$READY" = 1 ]
}

# Le seul démultiplexeur du type déclaré, les seuls décodeurs attendus, aucun protocole hors fichier.
loop_input() {
  case "$1" in webm) f=matroska;; ogg) f=ogg;; *) f=mov;; esac
  LIN="-protocol_whitelist file -f $f -codec_whitelist opus,vorbis,aac"
}

# measure : 0 = lisible, durée dans LDUR (dixièmes de s) ; 1 = illisible ; 2 = plus de 120,5 s ;
# 3 = message absent. Décodage complet (borné à 121 s de signal et 30 s de calcul) : il prouve que
# tout le fichier se lit, et donne la durée même quand le conteneur ne la porte pas (WebM d'un
# navigateur). Le PCM décodé n'est que compté (wc), jamais écrit.
measure() {
  [ -r "$LMSG" ] || return 3
  # shellcheck disable=SC2086
  timeout 15 ffprobe -v error $LIN -select_streams a -show_entries stream=codec_type -of csv=p=0 "$LMSG" 2>/dev/null \
    | grep -q -x audio || return 1
  # shellcheck disable=SC2086
  n="$( (set -o pipefail; timeout 30 ffmpeg -nostdin -v error $LIN -i "$LMSG" -t 121 -vn -sn -dn -ac 2 -ar 48000 \
          -f s16le pipe:1 2>/dev/null | wc -c) )" || return 1
  [ "$n" -ge 9600 ] || return 1          # 50 ms au moins
  [ "$n" -le "$LOOP_MAX_BYTES" ] || return 2
  LDUR=$(( (n * 10 + 96000) / 192000 ))
  return 0
}

loop_begin() {   # nouvelle génération au plan : reprise du compteur, mesure
  LG="$PG"; LREP="$PREP"; LKIND="$PKIND"; LCOUNT=0; LSTATE=pending; LDUR=-; LDETAIL=-
  loop_input "$LKIND"
  if [ -r "$LST" ] && read -r g s c d x < "$LST" && [ "$g" = "$LG" ]; then
    case "$c" in ''|*[!0-9]*) ;; *) LCOUNT="$c";; esac
    case "$s" in
      finished|error)        # déjà terminée avant la relance : rien à rejouer
        LSTATE="$s"; LDETAIL="${x:--}"
        case "$d" in [0-9]*.[0-9]) LDUR="${d%.*}${d#*.}";; esac
        log "boucle $LG : déjà $s (lecteur relancé)"; return 0 ;;
    esac
    log "boucle $LG : reprise après relance du lecteur ($LCOUNT lecture(s) déjà jouée(s))"
  fi
  measure; m=$?
  case "$m" in
    0) log "boucle $LG : message de $((LDUR / 10)),$((LDUR % 10)) s ($LKIND), répétitions $LREP (0 = sans fin)" ;;
    1) LSTATE=error; LDETAIL=unreadable; log "boucle $LG : message illisible" ;;
    2) LSTATE=error; LDETAIL=too_long; log "boucle $LG : message plus long que 120,5 s" ;;
    *) LSTATE=error; LDETAIL=missing; log "boucle $LG : message introuvable ($LMSG)" ;;
  esac
  loop_status
}

# play_loop : une lecture du message. 0 = complète ; 20 = interrompue par une parole ;
# 21 = boucle changée ou arrêtée ; 22 = décodage en échec ; 30 = sortie ALSA en échec.
play_loop() {
  # shellcheck disable=SC2086
  ffmpeg -nostdin -hide_banner -loglevel error $LIN -re -i "$LMSG" -vn -sn -dn -ac 2 -ar 48000 \
    -f s16le pipe:1 > "$FIFO" 2>"$RUN/$ID.lferr" &
  ff=$!; echo "$ff" > "$RUN/$ID.ff"
  aplay -q -D "$PCM" -t raw -f S16_LE -c 2 -r 48000 \
    --buffer-time=$((BUF_MS * 1000)) --period-time=$((BUF_MS * 250)) --start-delay=$((BUF_MS * 500)) \
    < "$FIFO" 2>"$RUN/$ID.aperr" &
  ap=$!; echo "$ap" > "$RUN/$ID.ap"
  why=0
  while running "$ap"; do
    if talk_wanted; then why=20; break; fi
    read_loop; if [ "$PG" != "$LG" ]; then why=21; break; fi
    pause 0.1
  done
  # Interrompue : aplay tué (la carte abandonne ce qui reste dans son tampon) et ATTENDU avant
  # toute autre ouverture de la sortie.
  [ "$why" != 0 ] && kill -TERM "$ap" "$ff" 2>/dev/null
  wait "$ap"; arc=$?
  # aplay en échec : ffmpeg (qui écrirait dans un tube sans lecteur) est arrêté aussi. Fin normale :
  # ffmpeg a déjà fini (c'est sa fin de flux qui a terminé aplay), il n'est pas touché.
  [ "$why" = 0 ] && [ "$arc" -ne 0 ] && kill -TERM "$ff" 2>/dev/null
  wait "$ff"; frc=$?
  ff=""; ap=""; rm -f "$RUN/$ID.ff" "$RUN/$ID.ap"
  [ "$why" != 0 ] && return "$why"
  if [ "$arc" -ne 0 ]; then show_errors "$RUN/$ID.aperr" aplay; return 30; fi
  if [ "$frc" -ne 0 ]; then head -3 "$RUN/$ID.lferr" | sed "s#^#[ffmpeg boucle $ID] #" >&2; return 22; fi
  return 0
}

loop_gap() {   # silence entre deux lectures, interrompu (0,1 s au plus) par une parole ou un changement
  _gap=0                        # (pas « i » : read_talk et read_loop s'en servent)
  while [ "$_gap" -lt $((LPAUSE / 100)) ]; do
    talk_wanted && return 0
    read_loop; [ "$PG" = "$LG" ] || return 0
    pause 0.1; _gap=$((_gap + 1))
  done
}

loop_suspend() {   # une parole va être jouée
  case "$LSTATE" in
    playing|pending) [ -n "$LG" ] && { LSTATE=suspended; loop_status; log "boucle $LG : suspendue (parole)"; } ;;
  esac
}

# loop_step : 0 = a joué ou attendu (pas de pause à faire) ; 1 = rien à faire.
loop_step() {
  read_loop
  if [ -z "$PG" ]; then
    [ -n "$LG" ] && { log "boucle $LG : retirée du plan"; LG=""; LSTATE=""; }
    return 1
  fi
  [ "$PG" = "$LG" ] || loop_begin
  case "$LSTATE" in finished|error) return 1;; esac
  if [ "$LREP" -gt 0 ] && [ "$LCOUNT" -ge "$LREP" ]; then
    LSTATE=finished; loop_status; log "boucle $LG : terminée ($LCOUNT lecture(s))"; return 1
  fi
  talk_wanted && return 0       # parole arrivée pendant la mesure ou le silence : elle d'abord
  if [ "$LSTATE" != playing ]; then
    [ "$LSTATE" = suspended ] && log "boucle $LG : reprise au début"
    LSTATE=playing; loop_status
  fi
  play_loop; rc=$?
  case "$rc" in
    0)  LCOUNT=$((LCOUNT + 1))
        if [ "$LREP" -gt 0 ] && [ "$LCOUNT" -ge "$LREP" ]; then
          LSTATE=finished; loop_status; log "boucle $LG : terminée ($LCOUNT lecture(s))"
        else
          loop_status; loop_gap
        fi ;;
    20) loop_suspend ;;
    21) ;;
    22) LSTATE=error; LDETAIL=unreadable; loop_status; log "boucle $LG : décodage en échec pendant la lecture" ;;
    *)  LSTATE=error; LDETAIL=output; loop_status; log "boucle $LG : sortie ALSA en échec"
        status "error output"; ready_out=0; pause 5 ;;
  esac
  return 0
}

# play : 0 = parole jouée jusqu'au bout ; 10 = rien reçu (pas de publieur), carte non ouverte ;
# autre = échec de la sortie ALSA.
play() {
  ffmpeg -nostdin -hide_banner -loglevel error -fflags nobuffer -probesize 32 -analyzeduration 0 \
    -rtsp_transport tcp -timeout 5000000 -i "$URL" -vn -sn -dn -ac 2 -ar 48000 \
    -flush_packets 1 -f s16le pipe:1 > "$FIFO" 2>"$RUN/$ID.fferr" &
  ff=$!; echo "$ff" > "$RUN/$ID.ff"
  ( n="$(dd bs=4 count=1 iflag=fullblock 2>/dev/null | wc -c)"
    [ "$n" -eq 4 ] || exit 10
    exec aplay -q -D "$PCM" -t raw -f S16_LE -c 2 -r 48000 \
      --buffer-time=$((BUF_MS * 1000)) --period-time=$((BUF_MS * 250)) --start-delay=$((BUF_MS * 500))
  ) < "$FIFO" 2>"$RUN/$ID.aperr" &
  ap=$!; echo "$ap" > "$RUN/$ID.ap"
  wait "$ap"; rc=$?
  kill -TERM "$ff" 2>/dev/null; wait "$ff" 2>/dev/null
  ff=""; ap=""; rm -f "$RUN/$ID.ff" "$RUN/$ID.ap"
  if [ "$rc" -ne 10 ]; then
    show_errors "$RUN/$ID.fferr" ffmpeg
    show_errors "$RUN/$ID.aperr" aplay
  fi
  return "$rc"
}

mkdir -p "$RUN" "$STATUS_DIR" || exit 1
rm -f "$FIFO"; mkfifo -m 600 "$FIFO" || exit 1
# Battement : rafraîchit le statut tant que CE travailleur vit ($$ = lui, même dans ce sous-shell),
# et relit l'état de la sortie (contrat v2, §9.4) : un seul `amixer contents` par battement, en
# LECTURE SEULE, recopié tel quel dans <statut>/<id>.mixer (lab-media-auth l'analyse). Il tourne
# aussi pendant la parole (sous-shell à part de la boucle de lecture). amixer en échec (carte
# absente) : le fichier contient « error » (valeurs nulles côté lab-media-auth, l'état ne change
# pas). Sans mixeur déclaré : pas de lecture, et une lecture d'un lancement précédent est retirée.
MIX="$ST.mixer"
[ "$MCARD" = - ] && rm -f "$MIX" "$MIX.tmp"
read_mixer() {
  [ "$MCARD" = - ] && return 0
  timeout 2 amixer -c "$MCARD" contents > "$MIX.tmp" 2>/dev/null || echo error > "$MIX.tmp"
  mv -f "$MIX.tmp" "$MIX" 2>/dev/null
}
( while kill -0 $$ 2>/dev/null; do touch "$ST" 2>/dev/null; read_mixer; sleep 2; done ) &

read_talk; last="$GEN"          # une génération d'avant le démarrage ne déclenche rien
pending=""; until_s=0; ready_out=0
while :; do
  if [ "$ready_out" = 0 ]; then
    if ! mixer; then status "error mixer"; pause 5; continue; fi
    if ! probe; then status "error output"; pause 5; continue; fi
    ready_out=1; status idle; last_fail=""
    if [ "$MCARD" = - ]; then mix="mixeur non touché"; else mix="mixeur $MCARD $MCTL ${MVOL} % activé"; fi
    log "prêt (sortie $PCM, $mix, tampon ${BUF_MS} ms)"
  fi
  read_talk
  # Génération = instant (ms) de la dernière publication autorisée : seule une génération PLUS
  # RÉCENTE déclenche (lab-media-auth redémarré repart de 0 : rien à jouer).
  if [ "$GEN" != "$last" ]; then
    [ "$GEN" -gt "$last" ] && { pending=1; until_s=$(( $(date +%s) + 15 )); }
    last="$GEN"
  fi
  want="$READY"
  if [ -n "$pending" ]; then
    if [ "$(date +%s)" -le "$until_s" ]; then want=1; else pending=""; fi
  fi
  if [ "$want" != 1 ]; then loop_step || pause 0.2; continue; fi
  loop_suspend                  # parole prioritaire : la boucle (déjà tue par play_loop) est en pause
  play; rc=$?
  case "$rc" in
    0)  pending=""; log "fin de parole" ;;
    10) pause 0.3 ;;
    *)  log "sortie ALSA en échec (aplay, code $rc)"; status "error output"; ready_out=0; pending=""; pause 5 ;;
  esac
done
