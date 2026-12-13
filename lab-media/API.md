# lab-media — API des apps (contrat `chantiers/lab-media`, I3 ; chantier `webcams`, I1 et I2 ; chantier `haut-parleur`, I1 à I3 et I6 ; chantier `ecran`, I1)

Ce document fait foi pour tout ce qu'une app échange avec `lab-media`. Il est écrit à partir de
ce que le code rend (`auth/labmediaauth/server.py`) ; chaque forme de réponse ci-dessous est
recopiée d'une exécution réelle de `verify.sh` (MediaMTX 1.21.1), pas d'une intention.

Une app a quatre points de contact avec la brique, et seulement ceux-là :

| # | Quoi | Où | Authentifié par |
|---|---|---|---|
| 1 | **API de contrôle** (état, sessions, expulsion, relecture, webcams, haut-parleurs, boucle imposée) | `http://lab-media-auth:9100` — `dev-net` seulement | identifiants de contrôle de l'app (HTTP Basic) |
| 2 | **Hook de l'app** : `lab-media` l'appelle à chaque demande de lecture, et à chaque demande de publication WHIP sur un haut-parleur ou un chemin `"whip": true` | URL de l'app, déclarée au registre (`read_hook`) ou dans `lab-media/.env` (`read_hook_env`) | clé de hook de l'app, en query (`?key=`) **et** en en-tête (`X-Lab-Media-Key`) |
| 3 | **Navigateur ou client WebRTC** : lecture, parole sur un haut-parleur, publication sur un chemin `"whip": true` | `https://<DOMAIN>/lab-media-webrtc/<chemin>/whep`, `/lab-media-hls/<chemin>/index.m3u8` ; `…/lab-media-webrtc/speaker/<id>/whip` ; `…/lab-media-webrtc/<chemin whip>/whip` | ce que le hook de l'app accepte (un jeton `Bearer`) |
| 4 | **RTSP** (publier un flux, ou le lire depuis un backend) | `rtsp://lab-media:8554/<chemin>` — `dev-net` | publication : identifiants de publication de l'app ; lecture : le hook de l'app |

L'API et le serveur de relecture de MediaMTX (ports 9997 et 9996) ne sont pas joignables par une
app : ils n'écoutent que sur le réseau interne de la brique, et leurs identifiants n'existent
que dans la mémoire de `lab-media-auth`.

**Règle unique de cloisonnement** : une app ne voit et n'agit que sous **ses préfixes** (registre
`lab-media/registry.json`). Tout ce qui est hors de ses préfixes répond comme ce qui n'existe
pas (`404`), sans distinction possible.

---

## 1. API de contrôle

- Base : `http://lab-media-auth:9100` (nom de conteneur, réseau `dev-net`). Jamais routée par Caddy.
- Authentification : `Authorization: Basic <utilisateur:mot de passe de contrôle>`, sur **chaque**
  requête. Sans identifiants, ou avec de mauvais : `401` (après 0,5 s), corps
  `{"error": "unauthorized", "detail": "…"}`. Les identifiants de publication n'y donnent aucun accès.
- Réponses : JSON (`Cache-Control: no-store`), sauf la lecture d'une plage (flux binaire) et
  l'expulsion réussie (`204`, sans corps).
- Erreurs : `{"error": "<code>", "detail": "<phrase>"}`. Codes : `unauthorized` (401),
  `unknown_path` (404), `unknown_session` (404), `unknown_device` (404), `no_recording` (404),
  `not_found` (404, route inconnue), `bad_request` (400), `bad_protocol` (400),
  `not_a_reader` (409), `legacy` (409), `connected` (409), `not_recordable` (409),
  `not_forgettable` (409),
  `media_unavailable` (502 : MediaMTX injoignable ou réponse inattendue) ; boucle (§1.6) :
  `bad_repetitions`, `empty_body`, `incomplete_body` (400), `length_required` (411),
  `loop_busy` (409), `too_large` (413), `unsupported_media` (415),
  `loop_storage_unavailable` (503).
- `GET /healthz` → `200 {"status": "ok"}`, sans authentification (sonde de vie du conteneur ;
  ne dit rien de MediaMTX).
- Coût mesuré : 16 à 20 ms par appel (médiane, 30 appels par route).

### 1.1 État des chemins

**`GET /v1/paths`** — tous les chemins déclarés sous les préfixes de l'app.

```json
{"items": [
  {"path": "webcam/av", "ready": true, "readyTime": "2026-10-11T01:55:44.232874881Z",
   "tracks": ["H264", "Opus"], "readers": 1, "inboundBytes": 348844,
   "source": "publisher", "recorded": true},
  {"path": "webcam/video", "ready": false, "readyTime": null, "tracks": [], "readers": 0,
   "inboundBytes": 0, "source": "publisher", "recorded": false}
]}
```

**`GET /v1/paths/<chemin>`** — un seul chemin, même objet que ci-dessus (sans enveloppe).
`404 unknown_path` si le chemin n'est pas déclaré ou n'est pas sous un préfixe de l'app.

| Champ | Sens |
|---|---|
| `path` | nom du chemin |
| `ready` | un flux est publié (ou tiré) et lisible **maintenant** |
| `readyTime` | début de la publication en cours (RFC 3339, nanosecondes) ; `null` si non prêt. Ne change pas tant que la publication n'est pas coupée |
| `tracks` | codecs des pistes, ex. `["H264", "Opus"]` ; `[]` si non prêt |
| `readers` | nombre de lecteurs branchés sur le chemin, tels que MediaMTX les compte |
| `inboundBytes` | octets reçus depuis le début de la publication |
| `source` | `"publisher"` (quelqu'un publie) ou `"pull"` (flux RTSP distant tiré par la brique) |
| `recorded` | le chemin est enregistré (registre) |

### 1.2 Sessions et expulsion

**`GET /v1/sessions`** — sessions en cours sur les chemins de l'app. Filtres facultatifs :
`?protocol=webrtc|hls|rtsp` (sinon les trois) et `?path=<chemin>` (`404 unknown_path` si ce
n'est pas un chemin de l'app ; `400 bad_protocol` si le protocole est inconnu).

```json
{"items": [
  {"protocol": "hls", "id": "26e8dca8-ef59-4cf5-adf0-10530d835c41", "path": "webcam/av",
   "state": "read", "created": "2026-10-11T01:56:48.001168818Z",
   "remoteAddr": "192.168.48.3:54626", "inboundBytes": 0, "outboundBytes": 409},
  {"protocol": "webrtc", "id": "a4484d40-ca3e-4e60-b9b1-fffc5090c9f3", "path": "webcam/av",
   "state": "read", "created": "2026-10-11T01:55:46.054426274Z",
   "remoteAddr": "192.168.48.3:36276", "inboundBytes": 8186, "outboundBytes": 1774442},
  {"protocol": "rtsp", "id": "b760835d-8f03-4257-b653-96e3999c6ac4", "path": "webcam/av",
   "state": "publish", "created": "2026-10-11T01:50:28.940536725Z",
   "remoteAddr": "172.31.0.8:51046", "inboundBytes": 3702553, "outboundBytes": 0}
]}
```

| Champ | Sens |
|---|---|
| `id` | **l'`id` que le hook de l'app a reçu** quand il a autorisé cette session. Ce n'est pas l'uuid de l'en-tête `Location` d'une réponse WHEP, ni le `?session=` des URL HLS |
| `state` | `"read"` ou `"publish"` ; toujours `"read"` en HLS |
| `remoteAddr` | adresse vue par MediaMTX : celle de Caddy pour WHEP et HLS, pas celle du navigateur |

Ni `user`, ni `query`, ni `userAgent` ne sont rendus (la query peut porter un jeton).

**`POST /v1/sessions/<protocol>/<id>/kick`** — expulse une session **de lecture**, une
**publication sur un haut-parleur** (`speaker/<id>`, chantier haut-parleur I3 : la parole
s'arrête), ou une **publication sur un chemin `"whip": true`** (chantier ecran : l'app coupe le
flux entrant qu'elle avait autorisé — fin de séance, appareil révoqué). Corps vide.

| Réponse | Cas |
|---|---|
| `204` | expulsée (lecture, ou publication sur `speaker/*` ou sur un chemin `"whip": true`) |
| `404 unknown_session` | id inconnu, session déjà terminée, **ou session d'une autre app** |
| `409 not_a_reader` | la session est une publication sur un autre chemin (webcam, publication RTSP d'une app ou d'une source) : l'API ne coupe pas un flux entrant qu'aucun hook n'a autorisé |
| `400 bad_protocol` | protocole hors `webrtc`, `hls`, `rtsp` |

Une révocation de droit **doit** expulser, dans les deux protocoles : refuser au hook ne coupe
rien de ce qui est déjà ouvert (voir §2, « quand le hook est appelé »).

### 1.3 Relecture

**`GET /v1/recordings?path=<chemin>[&start=<RFC 3339>][&end=<RFC 3339>]`** — plages enregistrées.
Les segments contigus sont fusionnés en une plage ; `start`/`end` rognent la liste.

```json
[{"start": "2026-10-11T01:54:43.036558Z", "duration": 3.001},
 {"start": "2026-10-11T01:55:44.236485Z", "duration": 73.925}]
```

`duration` en secondes. **Toujours `200`** : `[]` quand rien n'est enregistré (chemin non
enregistré, jamais publié, ou filtre hors de toute plage). `404 unknown_path` si `path` est absent
ou n'est pas un chemin de l'app, **ou est un chemin de haut-parleur** (`speaker/*`) **ou un
chemin `"whip": true`** (jamais enregistrés, pas de relecture) ; `400 bad_request` si `start`/`end` n'est pas un horodatage
RFC 3339 **avec fuseau** (`Z` ou `±hh:mm`).

**`GET /v1/recordings/get?path=<chemin>&start=<RFC 3339>&duration=<secondes>[&format=fmp4|mp4]`** —
le média de la plage, en flux (`Content-Type: video/mp4`, longueur inconnue, la connexion se ferme
à la fin). `format` vaut `fmp4` par défaut. `404 no_recording` si aucune donnée sur cette plage ;
`400 bad_request` si `start` ou `duration` est mal formé ; `404 unknown_path` hors de ses chemins,
sur `speaker/*` et sur un chemin `"whip": true`.
Le flux porte **toutes** les pistes du chemin : retirer une piste reste l'affaire de l'app.

### 1.4 Webcams de l'hôte (chantier webcams, I1)

`lab-media` découvre toute webcam USB branchée sur l'hôte, garde l'inventaire de celles qu'il a
déjà vues, et capture celles qui sont branchées, au plus `MEDIA_CAPTURE_MAX` à la fois (2 par
défaut). Un périphérique appartient à l'app qui possède le préfixe des webcams au registre
(`devices.prefix`, aujourd'hui `webcam` → `peripheriques`). Pour toute autre app : liste vide, et
`404 unknown_device` sur chaque identifiant, comme pour un identifiant inconnu.

**Identifiant** (I0) — calculé par `lab-media`, stable pour un même appareil :
`usb-<vid>-<pid>-s<série>` si l'appareil a un numéro de série (réduit à `[a-z0-9]`, tronqué à
24 ; s'il n'en reste rien, la forme « port » s'applique), sinon `usb-<vid>-<pid>-p<port USB>`
(`.` → `-`). Forme : `^usb-[0-9a-f]{4}-[0-9a-f]{4}-[sp][a-z0-9-]{1,40}$`. Une caméra sans numéro
de série rebranchée sur un autre port est un nouveau périphérique. L'entrée héritée
`webcam-ancienne` (la caméra d'avant la découverte) n'a pas cette forme.

**`GET /v1/devices`** → `200`, tableau de tous les périphériques déjà vus (branchés ou non),
`first_seen` croissant. Réponse réelle de `verify.sh` (extrait, faux matériel) :

```json
[
 {"id": "webcam-ancienne", "kind": "webcam", "model": "USB PHY 2.0",
  "vendor_id": "1224", "product_id": "2a25", "serial": "", "usb_port": "",
  "has_audio": true, "connected": false, "state": "legacy", "record": false,
  "first_seen": "2026-10-10T17:57:12+00:00", "last_seen": "2026-10-14T20:30:00+00:00",
  "paths": {"av": "webcam/av", "video": "webcam/video", "audio": "webcam/audio"}},
 {"id": "usb-1b3f-0002-p9-2", "kind": "webcam", "model": "Cam B",
  "vendor_id": "1b3f", "product_id": "0002", "serial": "", "usb_port": "9-2",
  "has_audio": false, "connected": true, "state": "live", "record": true,
  "first_seen": "2026-10-16T23:12:29+00:00", "last_seen": "2026-10-16T23:14:16+00:00",
  "paths": {"av": "webcam/usb-1b3f-0002-p9-2/av", "video": "webcam/usb-1b3f-0002-p9-2/video", "audio": null}},
 {"id": "usb-1b3f-0003-p9-3", "kind": "webcam", "model": "Cam C",
  "vendor_id": "1b3f", "product_id": "0003", "serial": "", "usb_port": "9-3",
  "has_audio": false, "connected": false, "state": "offline", "record": false,
  "first_seen": "2026-10-16T23:12:32+00:00", "last_seen": "2026-10-16T23:13:03+00:00",
  "paths": {"av": "webcam/usb-1b3f-0003-p9-3/av", "video": "webcam/usb-1b3f-0003-p9-3/video", "audio": null}}
]
```

| Champ | Sens |
|---|---|
| `id` | identifiant I0 (ou `webcam-ancienne`) |
| `kind` | `"webcam"` (les haut-parleurs, `"speaker"`, sont décrits au §1.5) |
| `model` | nom de produit USB, **texte fourni par l'appareil** : caractères de contrôle et de bidirectionnalité retirés, 100 caractères au plus, jamais interprété. À échapper à l'affichage comme toute donnée externe |
| `vendor_id`, `product_id` | 4 hexadécimaux minuscules |
| `serial` | numéro de série tel que lu (nettoyé comme `model`, 64 caractères au plus), `""` s'il n'y en a pas |
| `usb_port` | port USB tel que sysfs le nomme (`3-4`, `1-1.2`) ; `""` pour l'héritée |
| `has_audio` | un micro du **même appareil USB** a été trouvé. Une fois vrai, il le reste |
| `connected` | branché maintenant |
| `state` | `live` (publié) · `waiting` (branché, au-delà du plafond) · `starting` (capture lancée depuis moins de 20 s, pas encore publiée) · `error` (branché, mis en capture, mais aucun flux depuis plus de 20 s) · `offline` (débranché) · `legacy` (entrée héritée) |
| `error_detail` | **seulement si `state` vaut `error`** : une phrase, sans secret (« Aucun flux publié depuis plus de 20 s : capture arrêtée ou en échec (voir le journal de lab-media-capture). » ou « Serveur média injoignable. ») |
| `record` | enregistrement de `paths.av` (coupé par défaut ; toujours `false` pour l'héritée) |
| `first_seen` | première découverte (RFC 3339 à la seconde, fuseau du conteneur) |
| `last_seen` | dernier instant où il était branché ; l'instant présent s'il l'est |
| `paths` | les chemins MediaMTX du périphérique. `audio` vaut `null` sans micro (rien n'est publié côté audio, le chemin n'existe pas). `talk` vaut toujours `null` pour une webcam (chantier haut-parleur). **Toujours les prendre ici, ne jamais les recomposer** : l'héritée a `webcam/{av,video,audio}` |

**`GET /v1/devices/<id>`** → `200`, le même objet ; `404 unknown_device` sinon.

**`PATCH /v1/devices/<id>`**, corps `{"record": true}` ou `{"record": false}` (seule clé admise,
booléen JSON) → `200`, l'objet à jour. L'enregistrement de `paths.av` commence ou s'arrête sans
redémarrer MediaMTX ni la capture (prouvé : même `readyTime`, même ffmpeg) ; le réglage est
gardé dans le volume d'état de `lab-media` et survit à tout redémarrage. MediaMTX l'applique en
2 à 5 s après la réponse.

| Réponse | Cas |
|---|---|
| `400 bad_request` | corps absent, pas du JSON, autre clé, valeur non booléenne (`"oui"`, `1`) — pour un identifiant connu |
| `404 unknown_device` | identifiant inconnu, ou périphérique d'une autre app |
| `409 legacy` | `webcam-ancienne` ne s'enregistre plus |

**`DELETE /v1/devices/<id>`** → `204` sans corps : oublie un périphérique **débranché**. Il
disparaît de la liste ; ses chemins ne sont plus ni publiables ni lisibles (le hook n'est même
pas consulté) ; ses enregistrements restent sur disque jusqu'à leur expiration (7 jours), puis
MediaMTX les purge. `409 connected` s'il est branché ; `404 unknown_device` sinon.
`webcam-ancienne` peut être oubliée. Rebranché plus tard, un périphérique oublié revient comme
neuf (même identifiant, nouveau `first_seen`, enregistrement coupé).

### 1.5 Haut-parleurs (chantier haut-parleur, I1 ; état de la sortie : I1 v2, 2026-11-26 ; boucle : I1 v3, 2026-11-27)

Un haut-parleur est **déclaré** au registre (`devices.speakers`, voir `README.md`), pas découvert :
une prise jack n'a pas d'identité USB. Il appartient à la même app que les webcams (le préfixe
`speaker` est dans ses `prefixes`) ; toute autre app : absent de la liste, `404 unknown_device`.

`GET /v1/devices` et `GET /v1/devices/<id>` le rendent avec la même forme que les webcams.
Les webcams viennent d'abord (`first_seen` croissant), puis les haut-parleurs par `id`. Réponse
réelle de `verify.sh` (faux matériel ALSA) :

```json
{"id": "hp-test", "kind": "speaker", "model": "Haut-parleur de test",
 "vendor_id": "", "product_id": "", "serial": "", "usb_port": "",
 "has_audio": false, "connected": true, "state": "idle", "record": false,
 "first_seen": "2026-11-05T09:52:01+00:00", "last_seen": "2026-11-05T09:58:48+00:00",
 "paths": {"av": null, "video": null, "audio": null, "talk": "speaker/hp-test"},
 "output": {"plugged": true, "volume_pct": 80, "muted": false, "auto_muted_by": null,
            "audible": true, "min_volume_pct": 20, "checked_at": "2026-11-26T19:46:48+00:00"},
 "loop": null}
```
(`output` ci-dessus : celui de `hp-sonde`, faux mixeur de `verify.sh` ; `hp-test`, sans mixeur
déclaré, rend tous les champs nuls et `audible: false`.)

| Champ | Sens pour un haut-parleur |
|---|---|
| `id` | celui du registre : `^[a-z][a-z0-9-]{1,40}$`, jamais `usb-…` ni `webcam…` (en service : `hp-jack`) |
| `kind` | `"speaker"` |
| `model` | nom déclaré au registre |
| `vendor_id`, `product_id`, `serial`, `usb_port` | toujours `""` |
| `has_audio`, `record` | toujours `false` (rien n'est capté, rien n'est enregistré) |
| `state` | `idle` (lecteur prêt, personne ne parle) · `talking` (un publieur sur `paths.talk`) · `error` (+ `error_detail`) · `offline` (source capture absente : statut du lecteur vieux de plus de 10 s) |
| `error_detail` | seulement en `error`, phrase sans secret : « Réglage du mixeur impossible (carte son absente ou contrôle inconnu) : voir le journal de lab-media-capture. », « Sortie ALSA impossible à ouvrir ou en échec : voir le journal de lab-media-capture. » ou « Serveur média injoignable. » |
| `connected` | vrai sauf `offline` |
| `first_seen` | première fois que `lab-media-auth` l'a vu déclaré (gardé dans l'inventaire) |
| `last_seen` | l'instant présent ; en `offline`, le dernier statut écrit par le lecteur |
| `paths.talk` | le chemin où **publier** la parole (WHIP, §3). `av`, `video`, `audio` : `null` |
| `output` | **état réel de la sortie** (v2), toujours présent sur un haut-parleur (jamais sur une webcam) : voir ci-dessous. **Affichage seul** : aucune route ne le règle |
| `loop` | **boucle imposée** (v3) : l'objet `loop` du §1.6, ou `null` si aucune boucle n'a été posée sur ce haut-parleur depuis le dernier démarrage de `lab-media-auth`. Toujours présent sur un haut-parleur, jamais sur une webcam |

#### `output` — prise, volume, coupure (I1 v2)

Lu par le lecteur de la capture (seul processus ayant la carte) **en lecture seule** : un
`amixer -c <mixer.card> contents` toutes les 2 s (aussi pendant une parole), recopié brut dans
`/speakers/<id>.mixer` ; `lab-media-auth` l'analyse. Le seul à écrire sur le mixeur reste le
réglage du démarrage du lecteur (`README.md`, « Mixeur »). Ce qu'il faut lire est déclaré au
registre (`jack`, `chain`, `auto_mute_by`, `min_volume_pct` : `README.md`).

| Champ | Sens |
|---|---|
| `plugged` | valeur du contrôle de prise `jack` (iface `CARD`, booléen) ; `null` si non déclaré ou illisible |
| `volume_pct` | volume **effectif**, entier : le plus faible des contrôles de `chain` (`<nom> Playback Volume`), chacun ramené à son intervalle min–max, le plus faible canal pour un contrôle stéréo, arrondi. Ex. `Master` 70/87 et `Line Out` 87/87 ⇒ `80`. `null` si un élément de la chaîne n'a ni volume ni switch, ou si une valeur est illisible |
| `muted` | vrai si un canal d'un switch de la chaîne (`<nom> Playback Switch`) est `off` ; `null` si la chaîne est illisible, **ou** si l'auto-mute ne peut pas être établi (valeur de `Auto-Mute Mode` illisible, prise de `auto_mute_by` illisible alors que le mode est actif) |
| `auto_muted_by` | nom de la première prise de `auto_mute_by` à `on` **alors que** `Auto-Mute Mode` existe et vaut autre chose que `Disabled` ; `null` sinon (carte sans `Auto-Mute Mode` : jamais de coupure automatique) |
| `audible` | `plugged == true` **et** `muted == false` **et** `auto_muted_by == null` **et** `volume_pct >= min_volume_pct` **et** `state` ∈ {`idle`, `talking`} **et** lecture de moins de 10 s. Toute valeur `null` ⇒ `false` (échec fermé) |
| `min_volume_pct` | seuil déclaré au registre (défaut 20) — le seul endroit où il vit : peripheriques et google-agenda ne recalculent rien |
| `checked_at` | date (RFC 3339) de la dernière lecture du mixeur, réussie ou non ; `null` si jamais lue (pas de `mixer` au registre, ou lecteur antérieur à la v2) |

- **Erreur de lecture du mixeur** (carte absente, `amixer` en échec, contrôle absent) : les champs
  concernés passent à `null`, donc `audible: false` ; `state` **ne change pas** (le lecteur peut jouer).
- **`offline`** (capture arrêtée) : `output` = dernière lecture connue, `checked_at` ancien, `audible: false`.
- Lecture de plus de 10 s alors que le lecteur vit (lecture bloquée) : valeurs gardées, `audible: false`.
- **Lecteur antérieur** (statut sans fichier `.mixer`) : tout `null`, `audible: false`.
- Le hook n'utilise pas `audible` (contrat v2, §9.8) : c'est aux interfaces de désactiver « Parler ».
- Sur la carte du lab (ALC662), `Auto-Mute Mode` vaut `Line Out+Speaker` : un casque en façade
  coupe la prise arrière. La règle du contrat (« ≠ `Disabled` ») est volontairement prudente : en
  mode `Speaker Only`, un casque ne couperait pas la prise arrière, mais `hp-jack` serait annoncé
  `auto_muted_by` (non audible à tort, jamais audible à tort).

Relevé réel du 2026-11-26 (`hp-jack`, rien dans la prise arrière, casque en façade) :
`{"plugged": false, "volume_pct": 80, "muted": false, "auto_muted_by": "Front Headphone Jack", "audible": false, …}`.

| Route | Réponse pour un haut-parleur |
|---|---|
| `PATCH /v1/devices/<id>` | `409 {"error": "not_recordable", "detail": "Un haut-parleur ne s'enregistre jamais."}`, quel que soit le corps |
| `DELETE /v1/devices/<id>` | `409 {"error": "not_forgettable", "detail": "Un haut-parleur est déclaré au registre : il ne s'oublie qu'en l'en retirant."}` |
| `GET /v1/paths/speaker/<id>` | l'objet du §1.1 (`"recorded": false`, `ready` vrai pendant une parole, `tracks: ["Opus"]`) |
| `GET /v1/sessions?path=speaker/<id>` | la session du publieur : `"protocol": "webrtc"`, `"state": "publish"`, `id` = celui reçu par le hook |
| `POST /v1/sessions/webrtc/<id>/kick` | `204` : la parole est coupée (§1.2) |
| `GET /v1/recordings…?path=speaker/<id>` | `404 unknown_path` (jamais enregistré) |

Exemple réel de session de parole (`GET /v1/sessions?path=speaker/hp-test`) :

```json
{"items": [{"protocol": "webrtc", "id": "019df663-a691-4647-94f9-6bac965d46a6", "path": "speaker/hp-test",
            "state": "publish", "created": "2026-11-05T09:59:43.539451212Z",
            "remoteAddr": "192.168.80.3:42784", "inboundBytes": 12339, "outboundBytes": 431}]}
```

Les routes 1.1 à 1.3 acceptent les chemins de `paths` tels quels (`/v1/paths/webcam/<id>/av`,
`/v1/sessions?path=…`, `/v1/recordings?path=…`). Un chemin `audio` absent (`null`) n'existe pas :
`404 unknown_path`.

### 1.6 Boucle imposée sur un haut-parleur (chantier haut-parleur, I6 ; contrat v3, 2026-11-27)

Un message enregistré (par le navigateur de la personne qui l'impose) est rejoué en boucle sur un
haut-parleur, et son compteur se suit dans `loop` (§1.5). Mêmes identifiants et même
cloisonnement que §1.5 : seule l'app du préfixe `speaker` ; toute autre app, une webcam ou un
inconnu → `404 unknown_device`. **Écriture seule** : aucune route ne relit le message.

```
PUT    /v1/speakers/<id>/loop?repetitions=<1..1000>      (absent ou vide = sans fin)
       Content-Type: audio/webm | audio/ogg | audio/mp4   (paramètres admis : audio/webm;codecs=opus)
       Content-Length: <taille>                            corps : le message, 5 Mio au plus
DELETE /v1/speakers/<id>/loop
```

| Réponse | Cas |
|---|---|
| `201` + objet `loop` | boucle acceptée, `state: "pending"` jusqu'à sa prise en charge par le lecteur |
| `400 bad_repetitions` | `repetitions` hors de 1..1000, ou pas un entier en chiffres ASCII (`0`, `1001`, `+3`, `abc`) |
| `400 empty_body` · `400 incomplete_body` | corps vide · plus court que `Content-Length` |
| `411 length_required` | pas de `Content-Length` (pas d'envoi par morceaux) |
| `413 too_large` | plus de 5 Mio (5 242 880 octets) — refusé sur `Content-Length`, avant réception |
| `415 unsupported_media` | type absent ou autre que les trois admis, **ou** contenu qui ne correspond pas au type déclaré (premiers octets : EBML pour WebM, `OggS`, boîte `ftyp` pour MP4) |
| `409 loop_busy` | une boucle est déjà active (`pending`, `playing`, `suspended`) ou en cours d'envoi sur ce haut-parleur : l'arrêter d'abord |
| `404 unknown_device` | pas un haut-parleur de l'app |
| `503 loop_storage_unavailable` | volume des boucles inutilisable (voir le journal de `lab-media-auth`) |
| `204` (DELETE) | boucle arrêtée (`stopped`) et message effacé ; `204` aussi s'il n'y avait rien (idempotent) |

Ordre des contrôles : identifiants (401), haut-parleur (404), `repetitions` (400), type (415),
taille (411, 413, 400), occupation (409), puis réception et contrôle du contenu (400, 415). Une
demande refusée avant réception voit sa réponse lue normalement par le client (le corps déjà
envoyé est vidé, jusqu'à 8 Mio).

Objet `loop` (réponse du `PUT`, et `loop` de `GET /v1/devices[/<id>]`) — réponses réelles de
`verify.sh` (LP3, LP6, LP22) :

```json
{"active": true, "state": "pending", "play_count": 0, "repetitions": 2,
 "started_at": "2026-11-27T00:57:31+00:00", "duration_s": null, "error_detail": null}
{"active": true, "state": "playing", "play_count": 1, "repetitions": 2,
 "started_at": "2026-11-27T00:57:31+00:00", "duration_s": 2.0, "error_detail": null}
{"active": false, "state": "stopped", "play_count": 1, "repetitions": null,
 "started_at": "2026-11-27T00:57:38+00:00", "duration_s": 20.0, "error_detail": null}
```
En erreur : `"state": "error", "active": false, "error_detail": "Message plus long que 120 s."` (LP11).

| Champ | Sens |
|---|---|
| `state` | `pending` (pas encore pris en charge : mesure en cours, lecteur absent ou en erreur de sortie) · `playing` · `suspended` (une parole est en cours sur ce haut-parleur) · `finished` (`repetitions` atteint) · `stopped` (DELETE) · `error` |
| `active` | vrai pour `pending`, `playing`, `suspended` |
| `play_count` | lectures **complètes** jouées ; une lecture interrompue par une parole ne compte pas |
| `repetitions` | `null` = sans fin |
| `started_at` | instant du `PUT` accepté (RFC 3339) |
| `duration_s` | durée du message, au dixième, mesurée par le lecteur (décodage complet) ; `null` tant que non mesurée |
| `error_detail` | seulement en `error`, phrase sans secret : « Message illisible (format non reconnu, piste audio absente ou fichier abîmé). », « Message plus long que 120 s. », « Sortie ALSA en échec pendant la boucle : voir le journal de lab-media-capture. », « Message introuvable par le lecteur : voir le journal de lab-media-capture. » |

- **Après `finished`, `stopped` ou `error`**, l'objet reste visible (inactif) jusqu'à la boucle
  suivante, ou jusqu'au redémarrage de `lab-media-auth` (alors `null`). **Le message est effacé
  dès que la boucle n'est plus active** : tout de suite pour un `DELETE`, au plus tard 2 s après
  la fin ou l'erreur rendue par le lecteur.
- **Parole prioritaire** : une publication WHIP autorisée sur le même haut-parleur (§3) tue la
  lecture en cours **en moins de 0,5 s** (mesuré : voir §6, LP16), avant d'ouvrir la sortie pour la
  parole ; `state: "suspended"` pendant la parole ; à sa fin, la boucle reprend **au début du
  message** (sous 2 à 3 s, le temps que la fin de parole soit constatée). Une parole autorisée par
  le hook mais qui n'arrive jamais tient la boucle en pause 15 s au plus (attente de la parole, §3).
- **Silence entre deux lectures** : 1 s (`MEDIA_SPEAKER_LOOP_PAUSE_MS`, par pas de 0,1 s).
- **Redémarrages** : `lab-media-auth` redémarré retrouve la boucle active (même `started_at`, le
  compteur continue : le lecteur n'a pas cessé de jouer). Capture redémarrée : la boucle reprend
  au début du message, le compteur est conservé.
- La coupure globale de peripheriques n'est pas connue ici : `lab-media` n'arrête une boucle que
  sur `DELETE`, `repetitions` atteint ou erreur.
- Le message n'est **jamais** servi par MediaMTX (aucun chemin RTSP/WHEP/HLS), jamais sous
  `/recordings`, jamais dans la sauvegarde : il vit dans le volume dédié `lab-media_loops`
  (`README.md`, « Boucle imposée »).

---

## 2. Hook de l'app : lecture, et parole sur un haut-parleur

Chaque demande de lecture d'un chemin sous un préfixe de l'app lui est relayée (sauf sur un
chemin de haut-parleur, voir plus bas) :

```
POST <URL du hook>?key=<clé de hook de l'app>
Content-Type: application/json
X-Lab-Media-Key: <clé de hook de l'app>
{"ip": "192.168.48.3", "user": "", "password": "", "token": "<jeton>", "action": "read",
 "path": "webcam/usb-32e4-9230-p3-4/av", "protocol": "hls", "id": "0c0c1eba-f412-4813-ac23-ac8d84a39164",
 "query": "", "userAgent": "Mozilla/5.0 …"}
```

- **URL du hook** : `read_hook` au registre, ou — avec `"read_hook_env": true` — la valeur de
  `LAB_MEDIA_APP_<NOM>_HOOK_URL` dans `lab-media/.env` (URL hors du dépôt public ; même forme :
  http(s), sans query ni fragment ; absente ou invalide ⇒ `lab-media-auth` ne démarre pas).
  Vers `https://`, certificat et nom d'hôte vérifiés ; aucune redirection suivie.
- **Clé** : la même valeur (`LAB_MEDIA_APP_<NOM>_HOOK_KEY`) en query `?key=` **et** dans l'en-tête
  `X-Lab-Media-Key` (chantier ecran), pour toutes les apps. Une app vérifie l'une ou l'autre, en
  temps constant ; lire l'en-tête permet de garder la query hors de ses journaux.
- `path` est un chemin de `paths` d'un périphérique (I2 du chantier webcams :
  `webcam/<id>/<av|video|audio>`, ou `webcam/<av|video|audio>` pour `webcam-ancienne`). L'app
  retrouve le périphérique **par ses chemins connus** (`GET /v1/devices`), jamais en découpant
  la chaîne ; un chemin qu'elle ne connaît pas ⇒ refus. Un chemin d'un périphérique oublié
  n'arrive jamais au hook.
- Le corps est celui de MediaMTX, **octet pour octet**. `action` vaut `read`, ou `publish`
  pour une parole sur un haut-parleur ou une publication sur un chemin `"whip": true` (ci-dessous) :
  aucune autre publication, ni l'API, la
  relecture et les métriques de MediaMTX ne parviennent à l'app (`lab-media-auth` les tranche
  lui-même).
- **Haut-parleur (chantier haut-parleur, I2)** : une demande de publication WHIP sur un
  `paths.talk` (`speaker/<id>`) est relayée de même, avec `"action": "publish"`,
  `"protocol": "webrtc"`, le jeton du navigateur dans `token` (corps réel de `verify.sh`) :
  ```json
  {"ip": "192.168.80.3", "user": "", "password": "", "token": "<jeton>", "action": "publish",
   "path": "speaker/hp-test", "protocol": "webrtc", "id": "761036f0-db07-4180-9b8e-7dbce5a7410b",
   "query": "", "userAgent": "Python-urllib/3.12"}
  ```
  Même règle : `200` autorise, tout le reste refuse (hook injoignable, lent, saturé compris).
  L'`id` est celui de la session à expulser pour couper la parole (§1.2). **Une lecture d'un
  chemin `speaker/*` n'arrive jamais au hook** : elle est refusée à tous par `lab-media-auth`.
  Un second publieur sur un haut-parleur occupé **passe par le hook** (qui peut dire `200`) :
  c'est MediaMTX qui le refuse ensuite (§3).
- **Chemin `"whip": true` (chantier ecran, I1)** : une demande de publication WebRTC (WHIP) y est
  relayée exactement de même (`"action": "publish"`, `"protocol": "webrtc"`, jeton du client dans
  `token`, corps octet pour octet) ; `200` autorise, tout le reste refuse. Une publication en tout
  autre protocole (RTSP…) y est refusée **sans consulter l'app**, et aucun identifiant (de l'app,
  d'une source, de contrôle, internes) n'y ouvre rien. Une **lecture** y est relayée comme sur
  tout chemin (`"action": "read"`, tout protocole : c'est à l'app de n'accepter que ce qu'elle
  veut). Comme pour un haut-parleur, un second publieur passe par le hook puis est refusé par
  MediaMTX (un seul publieur, `overridePublisher: no`).
- **`200` autorise. Toute autre réponse refuse** (`204` compris), de même qu'un hook injoignable
  ou qui ne répond pas en `LAB_MEDIA_READ_HOOK_TIMEOUT_S` (3 s, délai total). Échec fermé.
- `token` : le jeton du navigateur (`Authorization: Bearer …`, sans le préfixe) en WHEP et en HLS.
  En RTSP, il n'y a pas d'en-tête : le mot de passe de l'URL arrive dans `password` **et** dans
  `token` (`rtsp://x:<jeton>@lab-media:8554/<chemin>`).
- `id` : identifiant de la session. C'est lui qu'il faut garder pour l'expulser (§1.2).
- **Quand le hook est appelé** :
  - WebRTC/WHEP : à l'ouverture de la session. Une session expulsée doit repasser par le hook.
  - HLS : **à l'ouverture seulement** (playlist `index.m3u8`). Sous-playlists et segments sont
    ensuite servis sur le secret de session, sans jeton et sans appel au hook. Seule l'expulsion
    coupe un lecteur HLS ; sa requête suivante reçoit alors `401`.
  - RTSP : deux appels par connexion — le premier sans identifiants (avant le défi `401`), le
    second avec.
- Au plus 8 appels simultanés vers le hook d'une app ; au-delà, refus immédiat (protège les
  autres apps d'un hook qui pend).
- L'app doit continuer de vérifier `key` : son URL de hook reste joignable par toute app de
  `dev-net`.

## 3. Navigateur : lecture, et parole sur un haut-parleur

| Protocole | URL | Jeton |
|---|---|---|
| WebRTC (WHEP) | `POST https://<DOMAIN>/lab-media-webrtc/<chemin>/whep` (offre SDP) | `Authorization: Bearer <jeton>` |
| HLS | `GET https://<DOMAIN>/lab-media-hls/<chemin>/index.m3u8` | `Authorization: Bearer <jeton>` sur la playlist d'ouverture (`hls.js` : `xhrSetup`) |
| WebRTC (WHIP), haut-parleur | `POST https://<DOMAIN>/lab-media-webrtc/speaker/<id>/whip` (offre SDP avec une piste audio Opus, sans vidéo) | `Authorization: Bearer <jeton>` (ce que le hook de l'app accepte : jeton Keycloak, ticket…) |
| WebRTC (WHIP), chemin `"whip": true` | `POST https://<DOMAIN>/lab-media-webrtc/<chemin>/whip` (offre SDP ; pistes au choix de l'app, ex. vidéo seule) | `Authorization: Bearer <jeton>` (ce que le hook de l'app accepte) |

WHIP (chantier haut-parleur, I2) :
- `201` + réponse SDP + en-tête `Location` (préfixe `/lab-media-webrtc/` réécrit par Caddy) :
  l'authentification est passée. `401` : le hook a refusé (ou ne répond pas). Une offre sans
  piste utilisable : `406 {"status":"error","error":"no valid tracks found"}`.
- **Fin de parole** : `DELETE` sur l'URL `Location`, ou fermeture de la `RTCPeerConnection`.
- **Un seul publieur** : sur un haut-parleur occupé, le second reçoit quand même `201` et sa
  réponse SDP ; MediaMTX ferme sa session dès que la connexion s'établit (« someone is already
  publishing »). Le client le voit à l'état de sa connexion (`failed`/`closed`), pas à un code
  HTTP. Pour l'éviter, regarder d'abord `state` (`talking` = quelqu'un parle, §1.5).
- Chemin `"whip": true` : mêmes réponses (`201` + `Location`, `401`, `406`), même fin (`DELETE`
  sur `Location`), même règle du publieur unique.
- Sur tout autre chemin (webcams comprises), WHIP est refusé (`401`) **sans consulter l'app**.
- Personne ne peut écouter ce qui est dit : WHEP, HLS et RTSP sur `speaker/*` → `401`.

Caddy retire le préfixe et réécrit les `Location` que MediaMTX renvoie (session WHEP ; redirection
`?cookieCheck=1` de HLS → `/lab-media-hls/<chemin>/index.m3u8?cookieCheck=1`). Média ICE : port
8189 UDP et TCP de l'hôte.

## 4. RTSP

- **Publier** (app dont l'entrée de registre porte `"publish": true`) :
  `rtsp://<utilisateur>:<mot de passe de publication>@lab-media:8554/<chemin>`, TCP seulement, sur
  un chemin déclaré au registre sous un préfixe de l'app. Tout autre cas est refusé en `401`
  (`400` pour un chemin non déclaré) : mauvais identifiants, préfixe d'une autre app, chemin
  tiré, identifiants de contrôle.
- **Publication WebRTC (WHIP) : fermée**, avec ou sans identifiants (`401`), sauf sur les
  chemins de haut-parleur et les chemins `"whip": true`, où elle est décidée par le hook de l'app
  (§2, §3).
- **Chemins `"whip": true`** : publication RTSP refusée à tous (identifiants de l'app ou d'une
  source compris) ; lecture RTSP relayée au hook de l'app comme ailleurs.
- **Chemins de haut-parleur** : publication RTSP refusée à tous (identifiants de l'app ou d'une
  source compris) ; lecture RTSP refusée à tous sauf au lecteur interne de la capture.
- **Lire depuis un backend** : `rtsp://x:<jeton>@lab-media:8554/<chemin>` — passe par le hook de
  l'app propriétaire comme toute lecture.

---

## 5. Ce que `peripheriques` appelait avant la bascule du 2026-10-11, et ce qui l'a remplacé (historique)

Référence : `deploiement/peripheriques/backend/api/media_client.py`, `kick.py`, `hook.py`
(contrat `chantiers/peripheriques`, I2 et I4).

| Aujourd'hui (MediaMTX en direct) | Remplacé par | À adapter côté app |
|---|---|---|
| `MEDIA_API_URL=http://peripheriques-media:9997` et `MEDIA_PLAYBACK_URL=http://peripheriques-media:9996`, Basic `MEDIA_INTERNAL_USER:PASSWORD` | une seule base `http://lab-media-auth:9100`, Basic = identifiants de contrôle de l'app | les deux clés pointent sur la même base ; `MEDIA_INTERNAL_USER/PASSWORD` peuvent garder leurs valeurs (elles deviennent les identifiants de contrôle, à recopier dans `lab-media/.env`) |
| *(depuis la phase B : `MEDIA_PLAYBACK_URL` disparaît côté app — une seule base, `MEDIA_API_URL=http://lab-media-auth:9100`)* | | |
| `GET /v3/paths/get/<slug>/av` → `.ready` | `GET /v1/paths/<slug>/av` → `.ready` | chemin d'URL ; un chemin inconnu rend `404` (comme avant) |
| `GET /v3/webrtcsessions/list` et `GET /v3/hlssessions/list` (paginés, `items[].id`, `.path`) | `GET /v1/sessions?protocol=webrtc` et `?protocol=hls` → `items[].id`, `.path` | plus de pagination (`page`, `itemsPerPage`, `pageCount` disparaissent) ; la liste ne contient que les sessions de l'app |
| `POST /v3/webrtcsessions/kick/<id>`, `POST /v3/hlssessions/kick/<id>` → `200`, ou `404` si déjà terminée | `POST /v1/sessions/webrtc/<id>/kick`, `POST /v1/sessions/hls/<id>/kick` → **`204`**, ou `404` | le succès passe de `200` à `204` ; `404` garde son sens (« but atteint ») |
| `GET /list?path=<slug>/av` → `[{"start","duration","url"}]`, **`404` si vide** | `GET /v1/recordings?path=<slug>/av` → `[{"start","duration"}]`, **`200 []` si vide** | le cas `404 → []` devient inutile (un `404` signifie maintenant « pas un chemin de l'app ») ; le champ `url` n'existe plus (il n'était pas lu) ; horodatages toujours à la nanoseconde près |
| `GET /get?path=&start=&duration=&format=fmp4`, flux | `GET /v1/recordings/get?path=&start=&duration=&format=fmp4`, flux | chemin d'URL ; même corps (`stream=True` convient) |
| Hook `POST /api/media-auth/?key=` : règles 2 (`publish`), 3 (`api`/`playback`/…), 4 (`read`) | seul `read` arrive encore | les règles 2 et 3 deviennent du code mort ; `MEDIA_PUBLISH_USER/PASSWORD` ne servent plus à l'app ; la règle 4 et l'enregistrement `(id, email, path, protocol)` sont inchangés |
| URL navigateur `/peripheriques-webrtc/<slug>/<kind>/whep`, `/peripheriques-hls/<slug>/<kind>/index.m3u8` | `/lab-media-webrtc/webcam/<kind>/whep`, `/lab-media-hls/webcam/<kind>/index.m3u8` | préfixes dans `core/api.service.ts` (`whepUrl`, `hlsUrl`) |
| Volume `peripheriques-recordings` monté en lecture seule dans le backend | rien : aucun montage | aucun code de `backend/` ne lit `/recordings` (recherche dans les sources) ; le retirer |
| Service `media` et volume dans le compose de l'app | services de `lab-media/` | retirés du compose de l'app à la bascule |

Depuis le chantier webcams, ces trois chemins sont ceux de `webcam-ancienne` ; chaque webcam
découverte a les siens (§1.4).

## 6. État de preuve

« Prouvé » = constaté en réel par `bash lab-media/verify.sh` (identifiant du contrôle entre
parenthèses), sur MediaMTX 1.21.1, avec deux apps fictives et des sources synthétiques.
« Codé » = écrit, non exercé par un essai.

| Fonction | État |
|---|---|
| Authentification de contrôle : sans identifiants, mauvais mot de passe, mot de passe d'une autre app, identifiants de publication → 401 | prouvé (C1–C4) |
| `GET /v1/paths` limité aux chemins de l'app | prouvé (C5, C6) |
| `GET /v1/paths/<chemin>` : prêt, pistes, source tirée ; chemin d'autrui ou inexistant → 404 identique | prouvé (C7–C10) |
| Aucune route de MediaMTX n'est relayée (`/v3/…` → 404) | prouvé (C11) |
| `GET /v1/sessions` : HLS, WebRTC, RTSP ; `id` = id reçu par le hook ; l'autre app ne les voit pas | prouvé (K1, K2, W1, W2, W4) |
| Filtres `?protocol=` et `?path=` | prouvé (K1, W1) |
| Expulsion HLS : 204, session disparue, lecteur coupé (401) ; par l'autre app → 404 | prouvé (K3, K5, K6) |
| Expulsion WebRTC : 204, session disparue, le lecteur repasse par le hook ; par l'autre app → 404 | prouvé (W4, W5, W2) |
| Expulsion d'une publication → 409 | prouvé (W6) |
| Expulsion d'une session RTSP de lecture | codé |
| `GET /v1/recordings` : plages ; vide → `[]` ; filtre `start`+`end` ; `start` mal formé → 400 ; chemin d'autrui → 404 | prouvé (E1, E6, E7, E8, E10, E11) |
| `GET /v1/recordings/get` en `fmp4` : fMP4 lisible (H.264 + Opus) ; autre app → 404 ; plage vide → 404 | prouvé (E2–E5, E9) |
| `GET /v1/recordings/get` en `format=mp4` | codé |
| Plus de 1000 sessions ou chemins (pagination interne) | codé |
| Hook de lecture : relais à l'app propriétaire seule, corps intact, clé de l'app | prouvé (L1–L3, L6) |
| Hook en panne : arrêté, `500`, suspendu (refus en 3,0 s), puis rétabli | prouvé (D1, H1, H3, H6, H5) |
| Plafond de 8 appels simultanés par app | prouvé hors réseau (test unitaire `RelayTests`) |
| Hook d'app en `https://` | tests unitaires (voir plus bas) |
| Lecture RTSP par jeton en mot de passe | prouvé (L9, L10) |
| Lecture WHEP : signalisation, ICE, média (octets émis en hausse), à travers Caddy | prouvé avec un client WHEP non navigateur (W1, W3) |
| **Image vidéo H.264 dans un vrai navigateur** | **non prouvé** : à valider par l'utilisateur (lot 3 de `peripheriques`) |
| `GET /v1/devices` : héritée seule au départ ; forme complète ; tri ; autre app → `[]` et 404 ; sans identifiants → 401 | prouvé (M0–M0d, M2, M5, M7) |
| Découverte au branchement, capture, `live` ; vidéo seule sans micro (pas de chemin audio, `av` en H.264 seul) ; avec micro : `av` H.264 + Opus | prouvé (M1, M3, M6) sur faux matériel, mode mire |
| Plafond : 3ᵉ webcam `waiting` ; dix d'un coup ⇒ toujours 2 ffmpeg ; pas de préemption | prouvé (M8, M25, M32, M37) |
| ffmpeg tué ⇒ relancé ; débranchement ⇒ `offline`, ffmpeg arrêté, aucun chemin prêt fantôme (< 5 s), place reprise | prouvé (M9, M33, M10–M12, M34, M26, M27, M38) |
| `PATCH record` à chaud, sans couper publication ni capture ; erreurs 400/404/409 | prouvé (M13–M20, M35, M36) |
| `DELETE` : 409 branché, 204, chemins oubliés fermés (API, lecture, publication) | prouvé (M21–M23, M42) |
| Inventaire et réglage conservés quand `lab-media-auth` est recréé ; capture non relancée ; capture continue pendant son arrêt | prouvé (M30, G4, X8) |
| `webcam-ancienne` : jamais capturée, anciens enregistrements relisibles | prouvé (M41, M29) |
| Nom de produit et numéro de série hostiles : rien d'exécuté, jamais au journal ; mot de passe de publication masqué dans le journal de ffmpeg | prouvé (M4, M39, J3, J4) ; tests unitaires |
| `state: error` (capture absente ou en échec depuis plus de 20 s) | codé ; tests unitaires seulement |
| Capture d'une vraie webcam (V4L2, MJPEG 1280x720, repli sur le format du pilote), micro USB réel (`plughw`) | **prouvé en service** pour la vidéo : deux HD USB Camera capturées et enregistrées heure par heure (constaté le 2026-11-01) ; micro réel non relevé |
| **Haut-parleurs** (chantier haut-parleur) : forme I1 dans `/v1/devices` (`kind`, `paths.talk`, `talk: null` des webcams) ; états `idle`, `error` (mixeur, sortie), `talking`, `offline` ; autre app → `[]` et 404 ; `PATCH` → 409 `not_recordable`, `DELETE` → 409 `not_forgettable` ; relecture → 404 | prouvé (HP1–HP5, HP12, HP18, HP22, M0, M2, M3) sur faux matériel ALSA |
| WHIP refusé sans consulter l'app sur un chemin de webcam ou d'app, même avec un jeton que le hook accepterait | prouvé (HP6, P7, P8) |
| WHIP sur `speaker/*` relayé au hook (corps intact) ; 401 si le hook refuse, répond 500, pend (borné), est arrêté ; jeton d'une autre app refusé | prouvé (HP7–HP9, HP11) |
| Publication RTSP sur `speaker/*` refusée (identifiants de l'app, de la source capture) | prouvé (HP23, HP24) ; tests unitaires |
| Lecture de `speaker/*` refusée (WHEP, HLS, RTSP par jeton, identifiants de publication ou de contrôle), hook non appelé ; seul le lecteur de la capture lit | prouvé (HP14, HP16, HP25) |
| Second publieur WHIP refusé par MediaMTX, le premier continue | prouvé (HP17, HP26) |
| Expulsion d'un publieur de haut-parleur : 204, parole coupée ; autre app → 404 ; publieur de webcam → 409 | prouvé (HP15, HP19, HP20, W6) |
| Jamais enregistré | prouvé (HP5, HP29) |
| Le lecteur joue ce qui est publié ; latence publieur → sortie ALSA 218 à 290 ms (+ tampon de la carte, 80 à 160 ms) | prouvé sur faux matériel (HP27, HP28) |
| Échec ALSA ⇒ `error`, sans redémarrage de la capture ni de la vidéo | prouvé (HP2, HP21, HP30) |
| `output` (v2) : prise, volume effectif (minimum de la chaîne), switch, auto-mute par une autre prise, `Auto-Mute Mode` Disabled, contrôle illisible, amixer en échec (état reste `idle`), relevé réel de la carte PCH ; sans mixeur ou carte absente ⇒ tout nul | prouvé sur faux mixeur (HP31–HP40) ; tests unitaires (`test_output_rules`) |
| `output` en `offline` : dernière valeur, `checked_at` ancien, `audible: false` | prouvé (HP42) |
| Aucune écriture nouvelle sur le mixeur : seul `mixer()` du démarrage écrit | prouvé dans les sources (U2) et au faux mixeur (HP41 : une seule écriture, `sset Master 80% unmute`) |
| **Chemin `"whip": true`** (chantier ecran) : connu de son app seule, `recorded: false`, relecture → 404 | prouvé (WP1) ; tests unitaires |
| URL de hook lue dans `.env` (`read_hook_env`) : relais vers elle ; absente, vide, `CHANGE_ME`, avec query ou fragment, mauvais schéma, `read_hook` en même temps → refus de démarrer, URL jamais dans le message | prouvé (WP2, WP3) ; refus : tests unitaires `ReadHookEnvTests` |
| WHIP sur un chemin whip relayé au hook de l'app seule (corps intact) ; 401 si le hook refuse, répond 500, pend (borné), est arrêté ; jeton d'une autre app refusé | prouvé (WP2–WP4) ; injoignable : tests unitaires |
| Clé en query **et** en en-tête `X-Lab-Media-Key`, pour toutes les apps | prouvé (WP3, WP8) ; tests unitaires |
| Publication RTSP sur un chemin whip refusée (identifiants de l'app, de la source), hook non consulté ; aucun identifiant n'ouvre une publication en aucun protocole | prouvé (WP5, WP5b, WP6) ; tests unitaires |
| Publication WHIP vidéo réelle (H.264) acceptée ; lecture WHEP et RTSP relayée au hook ; second publieur refusé par MediaMTX, le premier continue | prouvé (WP7, WP8, WP10–WP12) |
| Expulsion du publieur d'un chemin whip par son app → 204 (autre app → 404) ; jamais enregistré ; `mediamtx.yml` : `record: no`, `overridePublisher: no` | prouvé (WP13–WP15) |
| Hook en `https://` : certificat vérifié (refus si non reconnu, rien n'est envoyé), accepté avec son autorité | tests unitaires `HttpsRelayTests` (serveur https local) ; vers l'adresse publique réelle : non prouvé |
| **Boucle imposée** (I6, I1 v3) : `loop` null au départ ; contrôles de forme 400/413/415 ; autre app, webcam, inconnu → 404 ; `PUT` → 201 `pending` ; seconde boucle → 409 `loop_busy` ; aucune route ni chemin MediaMTX ne relit le message | prouvé (HP1, LP1–LP5) ; tests unitaires `test_loop.py` (dont 411, corps incomplet, 503, 5 Mio pile) |
| Lecture par le lecteur : mesure (2,0 s ; 20,0 s), compteur, `repetitions` atteint ⇒ `finished` ; WebM/Opus et MP4/AAC ; 125 s ⇒ `error` ; illisible ⇒ `error` ; `DELETE` ⇒ `stopped` (idempotent) ; message effacé à chaque fois | prouvé sur faux matériel (LP6–LP12) |
| **Parole pendant la boucle** : `suspended` ; le son de la boucle s'arrête 22 ms après l'autorisation de la parole (limite 500 ms) ; la parole (300 Hz, 9,5 s) n'est jouée qu'après (sortie rouverte 1,26 s plus tard) ; reprise au début du message 1,2 s après la fin de parole ; lecture interrompue non comptée | prouvé sur faux matériel (LP13–LP18) |
| Survie : `lab-media-auth` redémarré (boucle retrouvée, compteur continu) ; capture redémarrée (reprise au début, compteur gardé, webcam republiée) | prouvé (LP19–LP21, LP26) |
| Volume `loops` : auth en écriture, capture en lecture, MediaMTX non ; rien sous `/recordings` ; absent de la sauvegarde nocturne | prouvé (LP23–LP25) |
| **Son audible sur la vraie carte (ALC662), réglage réel du mixeur, WHIP depuis un vrai navigateur** | **non prouvé** : essai avec le propriétaire (aucun son ne devait sortir pendant les essais du secteur) |
