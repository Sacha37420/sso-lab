#!/bin/sh
# Faux amixer de verify.sh (monté en /usr/local/bin/amixer dans la capture de test SEULEMENT,
# devant le vrai /usr/bin/amixer). Pour une carte « factice » (fichier /fakemixer/<carte>, posé
# par verify/fakemixer.py dans lmt-hw) :
#   * `contents` rend ce fichier (ou échoue si /fakemixer/<carte>.fail existe : contrôle illisible) ;
#   * toute écriture (sset, cset, set, sget n'en est pas une) est NOTÉE dans /tmp/fakeamixer-writes
#     puis acceptée sans rien faire : verify.sh prouve ainsi que seul mixer() écrit, au démarrage.
# Toute autre carte : le vrai amixer (qui échoue, la pile de test n'a aucune carte son).
card=""; prev=""
for a in "$@"; do [ "$prev" = -c ] && card="$a"; prev="$a"; done
dir="${FAKEMIXER_DIR:-/fakemixer}"
case "$card" in ''|*[!A-Za-z0-9_]*) exec /usr/bin/amixer "$@";; esac
[ -e "$dir/$card" ] || exec /usr/bin/amixer "$@"
for a in "$@"; do
  case "$a" in
    contents)
      if [ -e "$dir/$card.fail" ]; then echo "amixer (factice) : lecture de la carte $card en échec" >&2; exit 1; fi
      cat "$dir/$card"; exit 0 ;;
    sset|cset|set)
      echo "$*" >> /tmp/fakeamixer-writes; exit 0 ;;
    sget|cget|scontents|controls|scontrols|info)
      cat "$dir/$card" >/dev/null; exit 0 ;;
  esac
done
echo "amixer (factice) : commande non prise en charge : $*" >&2
exit 1
