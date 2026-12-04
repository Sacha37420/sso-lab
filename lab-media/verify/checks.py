"""Contrôles de verify.sh, lancés DANS le conteneur lmt-client (réseaux lmt-dev et lmt-sso) :
il joue à la fois le backend des apps fictives (API de contrôle) et leurs navigateurs (HLS).

usage : checks.py <phase>      — une ligne « PASS|FAIL  <id>  <ce qui est prouvé> — <observé> » par contrôle.
"""
import base64
import http.cookiejar
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.request

E = os.environ
AUTH, CADDY, MEDIA = E['AUTH_URL'], E['CADDY_URL'], E['MEDIA_HOST']
A = (E['A_USER'], E['A_PASS'])
B = (E['B_USER'], E['B_PASS'])
A_PUB = (E['A_PUB_USER'], E['A_PUB_PASS'])
TA, TB = E['TOKEN_A'], E['TOKEN_B']
APPA, APPB = 'http://lmt-appa:8000', 'http://lmt-appb:8000'
# appc : app fictive à l'URL de hook lue dans .env ("read_hook_env") et au chemin « whip » appc/a.
C = (E['C_USER'], E['C_PASS'])
TC = E['TOKEN_C']
APPC = 'http://lmt-appc:8000'
WP = 'appc/a'
STATE = '/tmp/lmt-state.json'
failed = []


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def opener(follow=True, jar=None):
    handlers = [urllib.request.HTTPCookieProcessor(jar if jar is not None else http.cookiejar.CookieJar())]
    if not follow:
        handlers.append(NoRedirect())
    return urllib.request.build_opener(*handlers)


def call(method, url, basic=None, bearer=None, data=None, op=None, timeout=25, ctype=None, limit=None):
    headers = {}
    if basic:
        headers['Authorization'] = 'Basic ' + base64.b64encode(f'{basic[0]}:{basic[1]}'.encode()).decode()
    if bearer:
        headers['Authorization'] = 'Bearer ' + bearer
    if ctype:
        headers['Content-Type'] = ctype
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    t0 = time.perf_counter()
    try:
        with (op or opener()).open(req, timeout=timeout) as resp:
            code, hdrs, body = resp.status, dict(resp.headers), resp.read(limit) if limit else resp.read()
    except urllib.error.HTTPError as exc:
        code, hdrs, body = exc.code, dict(exc.headers), exc.read()
    except Exception as exc:  # noqa: BLE001
        code, hdrs, body = type(exc).__name__, {}, b''
    return code, hdrs, body, (time.perf_counter() - t0) * 1000


def js(method, url, **kw):
    code, _, body, _ = call(method, url, **kw)
    try:
        return code, json.loads(body) if body else None
    except ValueError:
        return code, None


def check(cid, what, ok, observed=''):
    print(f'{"PASS" if ok else "FAIL"}  {cid:<5} {what} — {observed}', flush=True)
    if not ok:
        failed.append(cid)
    return ok


def hook_log(app):
    return js('GET', f'{app}/_log')[1] or []


def clear_logs():
    for app in (APPA, APPB, APPC):
        call('POST', f'{app}/_clear')


def mode(app, m):
    call('POST', f'{app}/_mode?m={m}')


def save(**kw):
    data = load()
    data.update(kw)
    json.dump(data, open(STATE, 'w'))


def load():
    try:
        return json.load(open(STATE))
    except (OSError, ValueError):
        return {}


def wait_for(fn, seconds=30, step=1.0):
    end = time.time() + seconds
    while True:
        value = fn()
        if value or time.time() > end:
            return value
        time.sleep(step)


def path_of(creds, path):
    return js('GET', f'{AUTH}/v1/paths/{path}', basic=creds)


def hls(path, token, op=None, base=None):
    return call('GET', f'{base or CADDY + "/lab-media-hls"}/{path}/index.m3u8', bearer=token, op=op)


def tcp(host, port):
    try:
        socket.create_connection((host, port), timeout=3).close()
        return 'ouvert'
    except ConnectionRefusedError:
        return 'refusé'
    except OSError as exc:
        return type(exc).__name__


# ─────────────────────────────────────────────────────────────────────────────

def p_ready():
    """Attend que les publications lancées par verify.sh soient prêtes."""
    for creds, path in ((A, 'appa/cam'), (A, 'appa/short'), (B, 'appb/cam'), (B, 'appb/pulled')):
        item = wait_for(lambda: (path_of(creds, path)[1] or {}).get('ready') and path_of(creds, path)[1], 40)
        check('R0', f'chemin {path} prêt', bool(item), json.dumps(item))
    save(ready_a=path_of(A, 'appa/cam')[1]['readyTime'])


def p_whip():
    whip = f'{CADDY}/lab-media-webrtc/appa/cam/whip'
    code, _, _, _ = call('POST', whip, data=b'v=0', ctype='application/sdp')
    check('P7', 'WHIP sans identifiants refusé', code == 401, f'HTTP {code}')
    code, _, _, _ = call('POST', whip, data=b'v=0', ctype='application/sdp', basic=A_PUB)
    check('P8', 'WHIP avec les identifiants de publication d\'appa refusé (WebRTC non ouvert à la publication)',
          code == 401, f'HTTP {code}')


def p_control():
    code, _ = js('GET', f'{AUTH}/v1/paths')
    check('C1', 'contrôle sans identifiants refusé', code == 401, f'HTTP {code}')
    code, _ = js('GET', f'{AUTH}/v1/paths', basic=(A[0], 'mauvais-mot-de-passe'))
    check('C2', 'contrôle avec mauvais mot de passe refusé', code == 401, f'HTTP {code}')
    code, _ = js('GET', f'{AUTH}/v1/paths', basic=(A[0], B[1]))
    check('C3', 'utilisateur d\'appa + mot de passe d\'appb refusé', code == 401, f'HTTP {code}')
    code, _ = js('GET', f'{AUTH}/v1/paths', basic=A_PUB)
    check('C4', 'identifiants de PUBLICATION refusés sur le contrôle', code == 401, f'HTTP {code}')
    code, data = js('GET', f'{AUTH}/v1/paths', basic=A)
    names = sorted(i['path'] for i in (data or {}).get('items', []))
    check('C5', 'appa ne liste que ses chemins', code == 200 and names == [
        'appa/cam', 'appa/short', 'speaker/hp-mixeur', 'speaker/hp-sonde', 'speaker/hp-sortie', 'speaker/hp-test',
        'webcam/audio', 'webcam/av', 'webcam/video'], f'{code} {names}')
    code, data = js('GET', f'{AUTH}/v1/paths', basic=B)
    names = sorted(i['path'] for i in (data or {}).get('items', []))
    check('C6', 'appb ne liste que ses chemins', code == 200 and names == ['appb/cam', 'appb/pulled'], f'{code} {names}')
    code, item = path_of(A, 'appa/cam')
    check('C7', 'état d\'un chemin : prêt, pistes', code == 200 and item['ready'] and 'H264' in item['tracks'],
          json.dumps(item))
    code, item = path_of(B, 'appb/pulled')
    check('C8', 'source tirée (RTSP distant) prête', code == 200 and item['ready'] and item['source'] == 'pull',
          json.dumps(item))
    code, data = path_of(A, 'appb/cam')
    check('C9', 'appa ne voit pas l\'état d\'un chemin d\'appb', code == 404, f'HTTP {code} {data}')
    code, data = path_of(A, 'appa/inexistant')
    check('C10', 'chemin inexistant : même réponse que chemin d\'autrui', code == 404 and data['error'] == 'unknown_path',
          f'HTTP {code} {data}')
    for route in ('/v3/paths/list', '/v1/autre', '/'):
        code, _ = js('GET', f'{AUTH}{route}', basic=A)
        check('C11', f'route inconnue {route} : 404, rien de MediaMTX n\'est relayé', code == 404, f'HTTP {code}')


def p_read():
    clear_logs()
    code, _, body, _ = hls('appa/cam', TA)
    la, lb = hook_log(APPA), hook_log(APPB)
    last = la[-1] if la else {}
    b = last.get('body') or {}
    check('L1', 'lecture HLS (par Caddy) autorisée avec le bon jeton', code == 200 and body.startswith(b'#EXTM3U'),
          f'HTTP {code} {body[:20]!r}')
    check('L2', 'relayée au hook d\'appa, avec SA clé, et à lui seul',
          bool(la) and all(x['key_ok'] for x in la) and not lb, f'appa={len(la)} appel(s), appb={len(lb)}')
    wanted = {'ip', 'user', 'password', 'token', 'action', 'path', 'protocol', 'id', 'query', 'userAgent'}
    check('L3', 'corps MediaMTX transmis tel quel (tous les champs, jeton dans token, id de session)',
          set(b) == wanted and b.get('action') == 'read' and b.get('path') == 'appa/cam'
          and b.get('protocol') == 'hls' and b.get('token') == TA and bool(b.get('id')),
          json.dumps({k: ('…' if k == 'token' else v) for k, v in b.items()}))
    clear_logs()
    code, _, _, _ = hls('appa/cam', 'mauvais-jeton')
    check('L4', 'lecture avec mauvais jeton refusée', code == 401, f'HTTP {code}')
    code, _, _, _ = hls('appa/cam', None)
    check('L5', 'lecture sans jeton refusée', code == 401, f'HTTP {code}')
    clear_logs()
    code, _, _, _ = hls('appb/cam', TA)
    la, lb = hook_log(APPA), hook_log(APPB)
    check('L6', 'jeton d\'appa sur un flux d\'appb : relayé à appb seule, refusé',
          code == 401 and not la and len(lb) >= 1, f'HTTP {code} appa={len(la)} appb={len(lb)}')
    code, _, body, _ = hls('appb/cam', TB)
    check('L7', 'appb lit son propre flux', code == 200 and body.startswith(b'#EXTM3U'), f'HTTP {code}')
    code, hdrs, _, _ = call('GET', f'{CADDY}/lab-media-hls/appa/cam/index.m3u8', bearer=TA, op=opener(follow=False))
    loc = hdrs.get('Location', '')
    check('L8', 'Caddy réécrit le Location de HLS avec le préfixe /lab-media-hls/',
          code == 302 and loc.startswith('/lab-media-hls/appa/cam/'), f'HTTP {code} Location={loc}')


def p_hook_modes():
    mode(APPA, '500')
    code, _, _, ms = hls('appa/cam', TA)
    check('H1', 'hook d\'appa qui répond 500 : lecture refusée', code == 401, f'HTTP {code}')
    code, _, _, _ = hls('appb/cam', TB)
    check('H2', '… et appb continue de lire pendant ce temps', code == 200, f'HTTP {code}')
    mode(APPA, 'hang')
    code, _, _, ms = hls('appa/cam', TA)
    # délai du relais (3 s) + délai anti-force-brute de MediaMTX (0 à 4 s) + marge
    check('H3', 'hook d\'appa qui PEND : lecture refusée, en temps borné', code == 401 and ms < 9000,
          f'HTTP {code} en {ms:.0f} ms (hook suspendu 60 s)')
    code, item = path_of(A, 'appa/cam')
    check('H4', 'publication d\'appa/cam toujours prête pendant que son hook pend',
          code == 200 and item['ready'] and item['readyTime'] == load().get('ready_a'), json.dumps(item))
    mode(APPA, 'ok')
    code, _, _, _ = hls('appa/cam', TA)
    check('H5', 'hook rétabli : lecture de nouveau autorisée', code == 200, f'HTTP {code}')


def p_app_down():
    """verify.sh a ARRÊTÉ le conteneur de l'app fictive appa."""
    before = path_of(A, 'appa/cam')[1]
    code, _, _, ms = hls('appa/cam', TA)
    check('D1', 'app autorité arrêtée : lecture refusée (échec fermé)', code == 401, f'HTTP {code} en {ms:.0f} ms')
    time.sleep(4)
    after = path_of(A, 'appa/cam')[1]
    check('D2', 'app autorité arrêtée : la publication continue (même session, octets reçus en hausse)',
          after['ready'] and after['readyTime'] == load().get('ready_a')
          and after['inboundBytes'] > before['inboundBytes'],
          f'inboundBytes {before["inboundBytes"]} → {after["inboundBytes"]}, readyTime {after["readyTime"]}')
    code, _, _, _ = hls('appb/cam', TB)
    check('D3', '… et l\'autre app n\'est pas affectée', code == 200, f'HTTP {code}')
    code, _, _, ms = whip('speaker/hp-test', TA)
    check('HP11', 'haut-parleur, app autorité arrêtée (hook injoignable) : WHIP refusé (échec fermé)',
          code == 401, f'HTTP {code} en {ms:.0f} ms')


def _sessions(creds, **params):
    query = '&'.join(f'{k}={v}' for k, v in params.items())
    return js('GET', f'{AUTH}/v1/sessions?{query}', basic=creds)


def p_hls_kick():
    clear_logs()
    jar = http.cookiejar.CookieJar()
    op = opener(jar=jar)
    code, _, body, _ = hls('appa/cam', TA, op=op)
    sub = next((l for l in body.decode().splitlines() if l and not l.startswith('#')), 'absente')
    sub_url = f'{CADDY}/lab-media-hls/appa/cam/{sub}'
    hook_ids = [x['body']['id'] for x in hook_log(APPA) if x['body'].get('protocol') == 'hls' and x['status'] == 200]
    code_l, data = _sessions(A, protocol='hls')
    mine = [s for s in (data or {}).get('items', []) if s['id'] in hook_ids]
    check('K1', 'session HLS listée par appa, avec l\'id reçu par son hook', code_l == 200 and len(mine) == 1,
          json.dumps(mine))
    if not mine:
        return
    sid = mine[0]['id']
    code_b, data_b = _sessions(B)
    check('K2', 'appb ne voit pas la session d\'appa', code_b == 200 and sid not in [s['id'] for s in data_b['items']],
          f'{len(data_b["items"])} session(s) vue(s) par appb')
    code_b, _ = js('POST', f'{AUTH}/v1/sessions/hls/{sid}/kick', basic=B)
    still = sid in [s['id'] for s in _sessions(A, protocol='hls')[1]['items']]
    check('K3', 'appb ne peut pas expulser la session d\'appa', code_b == 404 and still, f'HTTP {code_b}, session toujours là : {still}')
    # la session sert encore, sans repasser par le hook (secret de session)
    calls = len(hook_log(APPA))
    code2, _, _, _ = call('GET', sub_url, op=op)
    check('K4', 'avant expulsion : la sous-playlist de la session HLS est servie SANS jeton et SANS appel au hook (d\'où l\'expulsion)',
          code2 == 200 and len(hook_log(APPA)) == calls, f'HTTP {code2}, appels au hook {calls} → {len(hook_log(APPA))}')
    code_k, _, _, _ = call('POST', f'{AUTH}/v1/sessions/hls/{sid}/kick', basic=A, data=b'')
    gone = sid not in [s['id'] for s in _sessions(A, protocol='hls')[1]['items']]
    code3, _, _, _ = call('GET', sub_url, op=op)
    check('K5', 'appa expulse sa session HLS : 204, session disparue, le lecteur est coupé',
          code_k == 204 and gone and code3 != 200, f'kick HTTP {code_k}, disparue : {gone}, requête suivante HTTP {code3}')
    code_k, _ = js('POST', f'{AUTH}/v1/sessions/hls/{sid}/kick', basic=A)
    check('K6', 'expulser une session déjà terminée : 404', code_k == 404, f'HTTP {code_k}')


def p_webrtc_kick():
    """lmt-src (un second MediaMTX) lit appa/cam en WHEP à travers Caddy : vraie session WebRTC."""
    def reader():
        items = (_sessions(A, protocol='webrtc', path='appa/cam')[1] or {}).get('items', [])
        return [s for s in items if s['state'] == 'read' and s['outboundBytes'] > 0]
    found = wait_for(reader, 40)
    check('W1', 'session WebRTC (WHEP par Caddy) ouverte en lecture, média émis', bool(found), json.dumps(found))
    if not found:
        return
    sid, sent = found[0]['id'], found[0]['outboundBytes']
    time.sleep(3)
    now = [s for s in reader() if s['id'] == sid]
    check('W3', 'le flux WebRTC coule (octets émis en hausse)', bool(now) and now[0]['outboundBytes'] > sent,
          f'{sent} → {now[0]["outboundBytes"] if now else "session disparue"}')
    seen_b = [s['id'] for s in _sessions(B)[1]['items']]
    code_b, _ = js('POST', f'{AUTH}/v1/sessions/webrtc/{sid}/kick', basic=B)
    check('W4', 'appb ne voit ni n\'expulse la session WebRTC d\'appa', sid not in seen_b and code_b == 404,
          f'vue par appb : {sid in seen_b}, kick HTTP {code_b}')
    code_k, _, _, _ = call('POST', f'{AUTH}/v1/sessions/webrtc/{sid}/kick', basic=A, data=b'')
    gone = wait_for(lambda: sid not in [s['id'] for s in _sessions(A, protocol='webrtc')[1]['items']], 5, 0.5)
    check('W5', 'appa expulse sa session WebRTC : 204, session disparue', code_k == 204 and gone,
          f'kick HTTP {code_k}, disparue : {gone}')
    clear_logs()
    again = wait_for(lambda: [s for s in reader() if s['id'] != sid], 40)
    new_id = again[0]['id'] if again else None
    hook = [x['body'] for x in hook_log(APPA) if x['body'].get('protocol') == 'webrtc' and x['body'].get('id') == new_id]
    check('W2', 'le lecteur expulsé doit repasser par le hook d\'appa ; l\'id de sa nouvelle session est celui que le hook reçoit (jeton en Authorization: Bearer)',
          bool(hook) and hook[0]['token'] == TA and hook[0]['action'] == 'read', f'nouvelle session {new_id}, {len(hook)} appel(s) au hook')
    # sessions RTSP : la publication d'appa est listée mais ne peut pas être expulsée
    pubs = [s for s in _sessions(A, protocol='rtsp')[1]['items'] if s['state'] == 'publish' and s['path'] == 'appa/cam']
    code_p = js('POST', f'{AUTH}/v1/sessions/rtsp/{pubs[0]["id"]}/kick', basic=A)[0] if pubs else None
    check('W6', 'une session de PUBLICATION n\'est pas expulsable par l\'API (409)', code_p == 409,
          f'{len(pubs)} publication(s) RTSP d\'appa/cam, kick HTTP {code_p}')


def p_recordings():
    code, items = js('GET', f'{AUTH}/v1/recordings?path=appa/cam', basic=A)
    ok = code == 200 and isinstance(items, list) and items and set(items[0]) == {'start', 'duration'}
    check('E1', 'relecture : appa liste les plages de son chemin', ok, f'HTTP {code} {json.dumps(items)[:160]}')
    if ok:
        start = items[-1]['start']
        url = f'{AUTH}/v1/recordings/get?path=appa/cam&start={urllib.request.quote(start)}&duration=4&format=fmp4'
        code, hdrs, body, ms = call('GET', url, basic=A)
        boxes = re.findall(rb'ftyp|moov|moof|mdat', body[:4096] + body[-4096:])
        check('E2', 'relecture : appa lit une plage (fMP4)', code == 200 and len(body) > 2000 and b'ftyp' in body[:64]
              and b'moof' in body, f'HTTP {code}, {len(body)} octets, {hdrs.get("Content-Type")}, boîtes {sorted(set(boxes))}')
        open('/tmp/lmt-clip.mp4', 'wb').write(body)
        code, _, body, _ = call('GET', url, basic=B)
        check('E3', 'appb ne peut pas lire la plage d\'appa', code in (401, 404) and b'ftyp' not in body, f'HTTP {code}')
        code, _, body, _ = call('GET', url.replace('path=appa/cam', 'path=appb/cam'), basic=A)
        check('E4', 'appa ne peut pas lire une plage d\'appb', code == 404 and b'ftyp' not in body, f'HTTP {code}')
        code, data = js('GET', f'{AUTH}/v1/recordings/get?path=appa/cam&start=2001-01-01T00:00:00Z&duration=4', basic=A)
        check('E5', 'plage sans enregistrement : 404 no_recording', code == 404 and data['error'] == 'no_recording',
              f'HTTP {code} {data}')
    code, data = js('GET', f'{AUTH}/v1/recordings?path=appb/cam', basic=A)
    check('E6', 'appa ne peut pas lister les enregistrements d\'appb', code == 404, f'HTTP {code} {data}')
    code, items = js('GET', f'{AUTH}/v1/recordings?path=webcam/video', basic=A)
    check('E7', 'chemin non enregistré : liste vide (200)', code == 200 and items == [], f'HTTP {code} {items}')
    code, items = js('GET', f'{AUTH}/v1/recordings?path=appa/cam&start=2001-01-01T00:00:00Z&end=2001-01-02T00:00:00Z', basic=A)
    check('E10', 'filtre start/end hors de toute plage : liste vide', code == 200 and items == [], f'HTTP {code} {items}')
    code, data = js('GET', f'{AUTH}/v1/recordings?path=appa/cam&start=hier', basic=A)
    check('E11', 'start mal formé : 400', code == 400, f'HTTP {code}')
    code, data = js('GET', f'{AUTH}/v1/recordings', basic=A)
    check('E8', 'relecture sans path : 404, jamais « tous les chemins »', code == 404, f'HTTP {code}')


def p_net():
    for port, what in ((9997, 'API de MediaMTX'), (9996, 'relecture de MediaMTX')):
        state = tcp(MEDIA, port)
        check('N1', f'{what} ({MEDIA}:{port}) fermée depuis dev-net et sso-net', state != 'ouvert', state)
    state = tcp('lmt-media-auth', 9000)
    check('N2', 'hook de lab-media-auth (9000) fermé depuis dev-net', state != 'ouvert', state)
    check('N3', 'RTSP (8554) et API de contrôle (9100) ouverts aux apps',
          tcp(MEDIA, 8554) == 'ouvert' and tcp('lmt-media-auth', 9100) == 'ouvert', 'ouverts')


def p_auth_down():
    """verify.sh a ARRÊTÉ lab-media-auth."""
    code, _ = js('GET', f'{AUTH}/v1/paths', basic=A)
    check('X1', 'lab-media-auth arrêté : API de contrôle injoignable (ni état, ni expulsion)', not isinstance(code, int),
          f'{code}')
    code, _, _, ms = hls('appa/cam', TA)
    check('X2', 'lab-media-auth arrêté : toute nouvelle lecture est refusée', code == 401, f'HTTP {code} en {ms:.0f} ms')


def p_auth_back():
    ok = wait_for(lambda: js('GET', f'{AUTH}/healthz')[0] == 200, 20)
    code, item = path_of(A, 'appa/cam')
    check('X5', 'lab-media-auth relancé : la publication n\'a jamais été coupée (même readyTime)',
          bool(ok) and code == 200 and item['ready'] and item['readyTime'] == load().get('ready_a'), json.dumps(item))
    code, _, _, _ = hls('appa/cam', TA)
    check('X6', 'lab-media-auth relancé : la lecture reprend', code == 200, f'HTTP {code}')


def p_reload():
    """verify.sh a ajouté appa/extra au registre et redémarré lab-media-auth SEUL."""
    wait_for(lambda: js('GET', f'{AUTH}/healthz')[0] == 200, 20)
    item = wait_for(lambda: (path_of(A, 'appa/extra')[0] == 200) and path_of(A, 'appa/extra')[1], 10)
    check('G1', 'chemin ajouté au registre : connu après le seul redémarrage de lab-media-auth', bool(item), json.dumps(item))
    code, cam = path_of(A, 'appa/cam')
    check('G2', 'rechargement à chaud : la publication existante n\'est pas coupée (même readyTime)',
          code == 200 and cam['ready'] and cam['readyTime'] == load().get('ready_a'), json.dumps(cam))


# ── Webcams (chantier webcams) : verify.sh branche et débranche du faux matériel ─────────
CAM1 = 'usb-1b3f-0001-ssn01abtouchtmppwned'   # numéro de série hostile, réduit ; avec micro
CAM2 = 'usb-1b3f-0002-p9-2'                    # sans numéro de série, sans micro
CAM3 = 'usb-1b3f-0003-p9-3'
LEGACY = 'webcam-ancienne'
SPEAKERS = ['hp-mixeur', 'hp-sonde', 'hp-sortie', 'hp-test']
FIELDS = {'id', 'kind', 'model', 'vendor_id', 'product_id', 'serial', 'usb_port', 'has_audio', 'connected',
          'state', 'record', 'first_seen', 'last_seen', 'paths'}
ISO = re.compile(r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$')


def devs(creds=A):
    code, data = js('GET', f'{AUTH}/v1/devices', basic=creds)
    return code, data


def dev(ident, creds=A):
    return js('GET', f'{AUTH}/v1/devices/{ident}', basic=creds)


def by_id():
    return {d['id']: d for d in (devs()[1] or [])}


def webcams():
    return [d for d in (devs()[1] or []) if d.get('kind') == 'webcam']


def states():
    """États des WEBCAMS (les haut-parleurs ont leur propre section)."""
    return {d['id']: d['state'] for d in webcams()}


def p_m_start():
    code, data = devs()
    cams = [d for d in data or [] if d.get('kind') == 'webcam']
    check('M0', 'avant tout branchement : une seule webcam, l\'entrée héritée, état legacy, chemins actuels webcam/* (talk null)',
          code == 200 and isinstance(data, list) and len(cams) == 1 and cams[0]['id'] == LEGACY
          and cams[0]['state'] == 'legacy' and cams[0]['connected'] is False and cams[0]['record'] is False
          and cams[0]['paths'] == {'av': 'webcam/av', 'video': 'webcam/video', 'audio': 'webcam/audio', 'talk': None}
          and set(cams[0]) == FIELDS, f'HTTP {code} {json.dumps(cams)[:300]}')
    code_b, data_b = devs(B)
    code_l, _ = dev(LEGACY, B)
    check('M0b', 'appb (pas propriétaire du préfixe webcam) : liste vide, 404 sur un périphérique d\'appa',
          code_b == 200 and data_b == [] and code_l == 404, f'liste {code_b} {data_b}, GET {code_l}')
    code_u, data_u = dev('usb-0000-0000-p1-1')
    code_x, _ = dev('..%2F..%2Fetc')
    check('M0c', 'identifiant inconnu ou fabriqué : 404 unknown_device',
          code_u == 404 and (data_u or {}).get('error') == 'unknown_device' and code_x == 404, f'{code_u} {data_u}, {code_x}')
    code, _ = js('GET', f'{AUTH}/v1/devices')
    check('M0d', '/v1/devices sans identifiants : 401', code == 401, f'HTTP {code}')


def p_m_two():
    ok = wait_for(lambda: (lambda st: st.get(CAM1) == 'live' and st.get(CAM2) == 'live' and st)(states()), 60)
    check('M1', 'deux webcams branchées : découvertes, capturées et publiées (état live)', bool(ok), json.dumps(ok))
    d = by_id()
    c1, c2 = d.get(CAM1, {}), d.get(CAM2, {})
    check('M2', 'webcam avec micro : forme I1 complète, identifiant dérivé du numéro de série réduit, 3 chemins',
          set(c1) == FIELDS and c1['kind'] == 'webcam' and c1['vendor_id'] == '1b3f' and c1['product_id'] == '0001'
          and c1['usb_port'] == '9-1' and c1['has_audio'] is True and c1['connected'] is True and c1['record'] is False
          and ISO.match(c1['first_seen']) and ISO.match(c1['last_seen'])
          and c1['paths'] == {'av': f'webcam/{CAM1}/av', 'video': f'webcam/{CAM1}/video', 'audio': f'webcam/{CAM1}/audio', 'talk': None},
          json.dumps({k: c1.get(k) for k in ('id', 'serial', 'usb_port', 'has_audio', 'paths')}))
    check('M3', 'webcam sans micro ni numéro de série : identifiant par port, pas de chemin audio',
          c2.get('has_audio') is False and c2.get('paths') == {'av': f'webcam/{CAM2}/av', 'video': f'webcam/{CAM2}/video', 'audio': None, 'talk': None}
          and c2.get('serial') == '' and c2.get('usb_port') == '9-2', json.dumps(c2.get('paths')))
    model = c1.get('model', '')
    check('M4', 'nom de produit hostile : rendu en texte, sans caractère de contrôle, borné à 100',
          isinstance(model, str) and 0 < len(model) <= 100 and not re.search(r'[\x00-\x1f\x7f\u202e]', model),
          f'{len(model)} caractères : {model[:60]!r}')
    order = [x['id'] for x in devs()[1]]
    check('M5', 'liste : webcams par first_seen croissant (l\'héritée d\'abord), puis les haut-parleurs par id',
          order[:1] == [LEGACY] and set(order[1:3]) == {CAM1, CAM2} and order[3:] == SPEAKERS, ' '.join(order))
    _, p1 = path_of(A, f'webcam/{CAM1}/av')
    _, p1v = path_of(A, f'webcam/{CAM1}/video')
    _, p1a = path_of(A, f'webcam/{CAM1}/audio')
    _, p2 = path_of(A, f'webcam/{CAM2}/av')
    _, p2v = path_of(A, f'webcam/{CAM2}/video')
    code_a, _ = path_of(A, f'webcam/{CAM2}/audio')
    tracks = {'cam1/av': (p1 or {}).get('tracks'), 'cam1/video': (p1v or {}).get('tracks'), 'cam1/audio': (p1a or {}).get('tracks'),
              'cam2/av': (p2 or {}).get('tracks'), 'cam2/video': (p2v or {}).get('tracks')}
    check('M6', 'pistes : micro ⇒ av H264+Opus, video H264, audio Opus ; sans micro ⇒ vidéo seule, aucun chemin audio (404)',
          tracks == {'cam1/av': ['H264', 'Opus'], 'cam1/video': ['H264'], 'cam1/audio': ['Opus'],
                     'cam2/av': ['H264'], 'cam2/video': ['H264']} and code_a == 404, f'{json.dumps(tracks)} audio cam2 → {code_a}')
    code_b, _ = dev(CAM1, B)
    code_bp, _ = path_of(B, f'webcam/{CAM1}/av')
    check('M7', 'appb ne voit ni la webcam ni ses chemins', code_b == 404 and code_bp == 404 and devs(B)[1] == [],
          f'GET {code_b}, chemin {code_bp}')
    save(cam2_ready=(p2 or {}).get('readyTime'))


def p_m_wait():
    st = wait_for(lambda: (lambda s: s.get(CAM3) and s)(states()), 15)
    d = by_id().get(CAM3, {})
    check('M8', 'troisième webcam au-delà du plafond (2) : branchée, état waiting',
          (st or {}).get(CAM3) == 'waiting' and d.get('connected') is True and st.get(CAM1) == 'live' and st.get(CAM2) == 'live',
          json.dumps(st))


def p_m_restart():
    before = load().get('cam2_ready')
    item = wait_for(lambda: (lambda i: i.get('ready') and i.get('readyTime') != before and i)(path_of(A, f'webcam/{CAM2}/av')[1] or {}), 30)
    check('M9', 'ffmpeg d\'une webcam tué : relancé par le superviseur, le chemin revient (nouvelle publication)',
          bool(item) and states().get(CAM2) == 'live', f'readyTime {before} → {(item or {}).get("readyTime")}')
    save(cam2_ready=(item or {}).get('readyTime'))


def p_m_unplug():
    st = wait_for(lambda: (lambda s: s.get(CAM1) == 'offline' and s)(states()), 10, 0.5)
    c1 = by_id().get(CAM1, {})
    check('M10', 'webcam débranchée : offline, connected false, toujours listée', bool(st) and c1.get('connected') is False,
          json.dumps(st))
    t0 = time.time()
    p1 = wait_for(lambda: (lambda p: p and p['ready'] is False and p)(path_of(A, f'webcam/{CAM1}/av')[1]), 5, 0.2)
    check('M11', '… aucun chemin « prêt » fantôme (le ffmpeg arrêté, MediaMTX le voit partir en moins de 5 s)',
          bool(p1), f'{json.dumps(p1)} après {time.time() - t0:.1f} s')
    st = wait_for(lambda: (lambda s: s.get(CAM3) == 'live' and s)(states()), 40)
    check('M12', 'la place libérée va à la webcam en attente (live)', bool(st), json.dumps(states()))


def p_m_record_on():
    code, item = js('PATCH', f'{AUTH}/v1/devices/{CAM2}', basic=A, data=b'{"record": true}', ctype='application/json')
    check('M13', 'PATCH {"record": true} : 200, objet à jour', code == 200 and (item or {}).get('record') is True
          and (item or {}).get('id') == CAM2 and set(item or {}) == FIELDS, f'HTTP {code} record={(item or {}).get("record")}')
    _, p2 = path_of(A, f'webcam/{CAM2}/av')
    check('M14', '… le chemin av est enregistré', (p2 or {}).get('recorded') is True, json.dumps(p2))


def p_m_record_check():
    _, p2 = path_of(A, f'webcam/{CAM2}/av')
    check('M15', 'enregistrement commencé SANS couper la publication (même readyTime)',
          (p2 or {}).get('ready') and p2.get('readyTime') == load().get('cam2_ready'),
          f'readyTime {load().get("cam2_ready")} → {(p2 or {}).get("readyTime")}')
    code, items = js('GET', f'{AUTH}/v1/recordings?path=webcam/{CAM2}/av', basic=A)
    check('M16', 'relecture : la webcam a une plage enregistrée', code == 200 and bool(items), f'HTTP {code} {items}')


def p_m_record_off():
    code, item = js('PATCH', f'{AUTH}/v1/devices/{CAM2}', basic=A, data=b'{"record": false}', ctype='application/json')
    check('M17', 'PATCH {"record": false} : 200', code == 200 and (item or {}).get('record') is False, f'HTTP {code}')


def p_m_errors():
    patch = lambda ident, body, creds=A: js('PATCH', f'{AUTH}/v1/devices/{ident}', basic=creds, data=body, ctype='application/json')
    codes = [patch(CAM2, body)[0] for body in (b'{"record": "yes"}', b'{"record": 1}', b'{"record": true, "x": 1}',
                                                b'{}', b'pas du json', b'[true]', b'')]
    check('M18', 'PATCH : corps invalide (non booléen, clé en plus, vide, pas du JSON) → 400', codes == [400] * 7, str(codes))
    code, data = patch(LEGACY, b'{"record": true}')
    check('M19', 'PATCH de webcam-ancienne → 409 legacy', code == 409 and (data or {}).get('error') == 'legacy', f'{code} {data}')
    code_u, _ = patch('usb-0000-0000-p1-1', b'{"record": true}')
    code_b, _ = patch(CAM2, b'{"record": true}', B)
    check('M20', 'PATCH d\'un inconnu, ou d\'une webcam d\'appa par appb → 404 (indiscernables)',
          code_u == 404 and code_b == 404 and by_id()[CAM2]['record'] is False, f'{code_u} {code_b}')
    code, data = js('DELETE', f'{AUTH}/v1/devices/{CAM3}', basic=A)
    check('M21', 'DELETE d\'une webcam branchée → 409 connected', code == 409 and (data or {}).get('error') == 'connected', f'{code} {data}')
    code_b, _ = js('DELETE', f'{AUTH}/v1/devices/{CAM1}', basic=B)
    code, _, body, _ = call('DELETE', f'{AUTH}/v1/devices/{CAM1}', basic=A)
    code_g, _ = dev(CAM1)
    check('M22', 'DELETE d\'une webcam débranchée → 204 ; elle disparaît (404, absente de la liste) ; appb → 404',
          code_b == 404 and code == 204 and body == b'' and code_g == 404 and CAM1 not in by_id(),
          f'appb {code_b}, appa {code}, GET ensuite {code_g}')
    code_p, _ = path_of(A, f'webcam/{CAM1}/av')
    clear_logs()
    code_h, _, _, _ = hls(f'webcam/{CAM1}/av', TA)
    check('M23', 'chemins d\'une webcam oubliée : inconnus de l\'API, lecture refusée sans même consulter l\'app',
          code_p == 404 and code_h != 200 and not hook_log(APPA), f'chemin {code_p}, HLS {code_h}, appels au hook {len(hook_log(APPA))}')
    clear_logs()
    code_h, _, body, _ = hls(f'webcam/{CAM2}/av', TA)
    seen = [x['body'].get('path') for x in hook_log(APPA)]
    check('M24', 'lecture d\'une webcam : relayée au hook de l\'app propriétaire avec le chemin de `paths` (I2)',
          code_h == 200 and f'webcam/{CAM2}/av' in seen, f'HTTP {code_h}, chemins reçus par le hook {seen}')


def p_m_burst():
    st = wait_for(lambda: (lambda s: sum(1 for k, v in s.items() if k.startswith('usb-1b3f-01')) == 10 and s)(states()), 20)
    st = st or states()
    active = sorted(k for k, v in st.items() if v in ('live', 'starting', 'error'))
    waiting = [k for k, v in st.items() if v == 'waiting']
    check('M25', 'dix webcams d\'un coup : le plafond tient (2 capturées, les nouvelles en attente)',
          active == sorted([CAM2, CAM3]) and len(waiting) == 10, f'capturées {active}, en attente {len(waiting)}')


def p_m_none():
    st = wait_for(lambda: (lambda s: all(v in ('offline', 'legacy') for v in s.values()) and s)(states()), 10, 0.5)
    check('M26', 'tout débranché : toutes offline', bool(st), json.dumps(states())[:200])
    def ready():
        return [i['path'] for i in js('GET', f'{AUTH}/v1/paths', basic=A)[1]['items'] if i['ready'] and i['path'].startswith('webcam/')]
    t0 = time.time()
    left = wait_for(lambda: ready() == [] and ['vide'], 5, 0.2)
    check('M27', '… aucun chemin webcam « prêt » (en moins de 5 s)', bool(left), f'{ready()} après {time.time() - t0:.1f} s')


def p_m_back():
    st = wait_for(lambda: (lambda s: s.get(CAM2) == 'live' and s)(states()), 40)
    code, item = js('PATCH', f'{AUTH}/v1/devices/{CAM2}', basic=A, data=b'{"record": true}', ctype='application/json')
    _, p2 = path_of(A, f'webcam/{CAM2}/av')
    check('M28', 'webcam rebranchée : de nouveau live ; enregistrement réactivé', bool(st) and code == 200 and item['record'],
          json.dumps(st))
    save(cam2_ready=(p2 or {}).get('readyTime'))


def p_m_legacy():
    code, items = js('GET', f'{AUTH}/v1/recordings?path=webcam/av', basic=A)
    check('M29', 'webcam-ancienne : ses enregistrements existants restent relisibles (webcam/av)', code == 200 and bool(items),
          f'HTTP {code} {json.dumps(items)[:120]}')


def p_m_persist():
    """verify.sh a recréé lab-media-auth (nouveau conteneur, même volume d'état)."""
    wait_for(lambda: js('GET', f'{AUTH}/healthz')[0] == 200, 20)
    d = wait_for(lambda: (lambda x: CAM2 in x and x)(by_id()), 10) or {}
    _, p2 = path_of(A, f'webcam/{CAM2}/av')
    check('M30', 'lab-media-auth recréé : inventaire et réglage d\'enregistrement conservés, capture non coupée',
          d.get(CAM2, {}).get('record') is True and CAM1 not in d and LEGACY in d and d[CAM2]['state'] == 'live'
          and (p2 or {}).get('readyTime') == load().get('cam2_ready'),
          f'record={d.get(CAM2, {}).get("record")}, oubliée absente : {CAM1 not in d}, readyTime inchangé : '
          f'{(p2 or {}).get("readyTime") == load().get("cam2_ready")}')


# ── Haut-parleurs (chantier haut-parleur, I1 à I3) ───────────────────────────────────────
HP = 'hp-test'
TALK = f'speaker/{HP}'


def whip(path, token, data=b'v=0\r\n'):
    """WHIP « factice » : une offre SDP invalide. L'autorisation est tranchée AVANT l'analyse du
    SDP : 401 = refusé par l'authentification ; 400 ou 406 (« no valid tracks found ») = autorisé,
    puis SDP rejeté."""
    return call('POST', f'{CADDY}/lab-media-webrtc/{path}/whip', data=data, ctype='application/sdp', bearer=token)


def whep(path, token):
    return call('POST', f'{CADDY}/lab-media-webrtc/{path}/whep', data=b'v=0\r\n', ctype='application/sdp', bearer=token)


def spk(creds=A):
    return {d['id']: d for d in (devs(creds)[1] or []) if d.get('kind') == 'speaker'}


def p_hp_start():
    want = {'hp-test': 'idle', 'hp-mixeur': 'error', 'hp-sortie': 'error', 'hp-sonde': 'idle'}
    st = wait_for(lambda: (lambda d: {k: v['state'] for k, v in d.items()} == want and d)(spk()), 30)
    d = st or spk()
    hp = d.get(HP, {})
    check('HP1', 'haut-parleur dans /v1/devices : forme I1 (kind speaker, chemins av/video/audio null, talk speaker/<id>, jamais enregistré ; loop null tant qu\'aucune boucle n\'a été posée)',
          set(hp) == FIELDS | {'output', 'loop'} and hp['loop'] is None
          and hp['kind'] == 'speaker' and hp['model'] == 'Haut-parleur de test'
          and (hp['vendor_id'], hp['product_id'], hp['serial'], hp['usb_port']) == ('', '', '', '')
          and hp['has_audio'] is False and hp['connected'] is True and hp['record'] is False
          and ISO.match(hp['first_seen']) and ISO.match(hp['last_seen'])
          and hp['paths'] == {'av': None, 'video': None, 'audio': None, 'talk': TALK}, json.dumps(hp))
    m, o = d.get('hp-mixeur', {}), d.get('hp-sortie', {})
    check('HP2', 'états : lecteur prêt ⇒ idle ; carte absente ⇒ error, error_detail distinct (mixeur / sortie), toujours connected',
          bool(st) and 'error_detail' not in hp and m.get('connected') is True and o.get('connected') is True
          and 'mixeur' in m.get('error_detail', '') and 'Sortie ALSA' in o.get('error_detail', ''),
          json.dumps({k: (v['state'], v.get('error_detail', '')[:40]) for k, v in d.items()}, ensure_ascii=False))
    nulls = {'plugged': None, 'volume_pct': None, 'muted': None, 'auto_muted_by': None, 'audible': False, 'min_volume_pct': 20}
    o_t, o_m, o_s = hp.get('output', {}), m.get('output', {}), o.get('output', {})
    check('HP31', 'output (v2) sans lecture possible : pas de mixeur (hp-test, hp-sortie) ⇒ tout nul, checked_at null ; '
          'carte absente (hp-mixeur) ⇒ tout nul mais lecture datée ; jamais audible',
          all(set(x) == OUTPUT_FIELDS for x in (o_t, o_m, o_s))
          and all({k: x[k] for k in nulls} == nulls for x in (o_t, o_m, o_s))
          and o_t['checked_at'] is None and o_s['checked_at'] is None and ISO.match(o_m.get('checked_at') or ''),
          json.dumps({'hp-test': o_t, 'hp-mixeur': o_m}))
    code_l, data_l = devs(B)
    code_g, data_g = dev(HP, B)
    code_p, _ = path_of(B, TALK)
    code_s, _ = _sessions(B, path=TALK)
    check('HP3', 'appb : aucun haut-parleur listé ; 404 unknown_device, 404 sur le chemin et ses sessions',
          code_l == 200 and data_l == [] and code_g == 404 and (data_g or {}).get('error') == 'unknown_device'
          and code_p == 404 and code_s == 404, f'liste {data_l}, GET {code_g}, chemin {code_p}, sessions {code_s}')
    patch = lambda body, creds=A: js('PATCH', f'{AUTH}/v1/devices/{HP}', basic=creds, data=body, ctype='application/json')
    c1, d1 = patch(b'{"record": true}')
    c2, _ = patch(b'{"record": false}')
    c3, _ = patch(b'pas du json')
    c4, _ = patch(b'{"record": true}', B)
    c5, d5 = js('DELETE', f'{AUTH}/v1/devices/{HP}', basic=A)
    check('HP4', 'PATCH d\'un haut-parleur → 409 not_recordable (quel que soit le corps) ; par appb → 404 ; DELETE → 409 not_forgettable',
          (c1, c2, c3, c4, c5) == (409, 409, 409, 404, 409) and d1.get('error') == 'not_recordable'
          and d5.get('error') == 'not_forgettable' and spk()[HP]['record'] is False, f'{c1} {d1} {c2} {c3} {c4} {c5} {d5}')
    code, item = path_of(A, TALK)
    code_r, data_r = js('GET', f'{AUTH}/v1/recordings?path={TALK}', basic=A)
    code_g, _ = js('GET', f'{AUTH}/v1/recordings/get?path={TALK}&start=2026-01-01T00:00:00Z&duration=4', basic=A)
    check('HP5', 'chemin du haut-parleur : connu d\'appa, jamais enregistré ; relecture → 404 (liste et plage)',
          code == 200 and item['recorded'] is False and item['ready'] is False and code_r == 404 and code_g == 404,
          f'{json.dumps(item)} recordings {code_r} {data_r}, get {code_g}')


def p_hp_whip():
    cam2 = f'webcam/{CAM2}/av'
    clear_logs()
    c1, _, _, _ = whip(cam2, TA)
    c2, _, _, _ = whip('appa/cam', TA)
    c3, _, _, _ = whip(f'webcam/{CAM2}/video', TA)
    calls = hook_log(APPA) + hook_log(APPB)
    check('HP6', 'WHIP avec le bon jeton sur des chemins de webcam et d\'app → 401, sans même consulter le hook (qui aurait dit 200)',
          (c1, c2, c3) == (401, 401, 401) and not calls, f'HTTP {c1} {c2} {c3}, appels au hook {len(calls)}')
    clear_logs()
    c1, _, _, _ = whip(TALK, None)
    c2, _, _, _ = whip(TALK, 'mauvais-jeton')
    c3, _, _, _ = whip(TALK, TB)
    la, lb = hook_log(APPA), hook_log(APPB)
    check('HP7', 'WHIP sur speaker/* sans jeton, mauvais jeton, jeton d\'appb → 401 ; chaque fois relayé au hook d\'appa seul, qui refuse',
          (c1, c2, c3) == (401, 401, 401) and len(la) == 3 and not lb and all(x['status'] == 401 for x in la),
          f'HTTP {c1} {c2} {c3}, hook appa {[x["status"] for x in la]}, appb {len(lb)}')
    clear_logs()
    code, _, body, _ = whip(TALK, TA)
    la = hook_log(APPA)
    b = (la[-1] if la else {}).get('body') or {}
    wanted = {'ip', 'user', 'password', 'token', 'action', 'path', 'protocol', 'id', 'query', 'userAgent'}
    check('HP8', 'WHIP sur speaker/* avec le bon jeton : le hook d\'appa reçoit le corps de MediaMTX tel quel (publish, webrtc, jeton) et dit 200 ; l\'authentification passe (400/406 = SDP factice rejeté APRÈS)',
          code in (400, 406) and bool(la) and la[-1]['key_ok'] and la[-1]['status'] == 200 and set(b) == wanted
          and (b['action'], b['protocol'], b['path'], b['token']) == ('publish', 'webrtc', TALK, TA),
          f'HTTP {code} {body[:60]!r}, corps {json.dumps({k: ("…" if k == "token" else v) for k, v in b.items()})}')
    mode(APPA, '500')
    c1, _, _, _ = whip(TALK, TA)
    mode(APPA, 'hang')
    c2, _, _, ms = whip(TALK, TA)
    mode(APPA, 'ok')
    check('HP9', 'WHIP sur speaker/*, hook en 500 ou qui PEND → 401 (échec fermé, en temps borné)',
          c1 == 401 and c2 == 401 and ms < 9000, f'HTTP {c1}, puis {c2} en {ms:.0f} ms')


def p_hp_talk():
    """verify.sh publie en WHIP (ffmpeg, à travers le Caddy de test) sur speaker/hp-test."""
    item = wait_for(lambda: (lambda i: i.get('ready') and i)(path_of(A, TALK)[1] or {}), 20, 0.5)
    st = spk().get(HP, {}).get('state')
    check('HP12', 'publication WHIP acceptée : chemin prêt (Opus), haut-parleur « talking »',
          bool(item) and item['tracks'] == ['Opus'] and st == 'talking', f'{json.dumps(item)} état {st}')
    sessions = (_sessions(A, path=TALK)[1] or {}).get('items', [])
    pubs = [x for x in sessions if x['state'] == 'publish']
    hook_ids = [x['body']['id'] for x in hook_log(APPA) if x['body'].get('action') == 'publish' and x['status'] == 200]
    check('HP13', 'GET /v1/sessions?path=speaker/<id> : une session webrtc « publish », d\'id celui reçu par le hook',
          len(pubs) == 1 and pubs[0]['protocol'] == 'webrtc' and pubs[0]['id'] in hook_ids,
          f'{json.dumps(pubs)} ids du hook {hook_ids[-3:]}')
    save(talk_ready=(item or {}).get('readyTime'), talk_session=pubs[0]['id'] if pubs else None)
    clear_logs()
    c1, _, _, _ = whep(TALK, TA)
    c2, _, _, _ = hls(TALK, TA)
    c3, _, _, _ = whep(TALK, None)
    calls = hook_log(APPA) + hook_log(APPB)
    check('HP14', 'pendant la parole : lecture WHEP (bon jeton, sans jeton) et HLS sur speaker/* → 401, le hook n\'est PAS appelé',
          (c1, c2, c3) == (401, 401, 401) and not calls, f'WHEP {c1}, HLS {c2}, WHEP sans jeton {c3}, appels au hook {len(calls)}')
    seen_b = [x['id'] for x in _sessions(B)[1]['items']]
    code_k, _ = js('POST', f'{AUTH}/v1/sessions/webrtc/{pubs[0]["id"] if pubs else "x"}/kick', basic=B)
    check('HP15', 'appb ne voit pas la session de parole et ne peut pas l\'expulser (404)',
          bool(pubs) and pubs[0]['id'] not in seen_b and code_k == 404 and path_of(A, TALK)[1]['ready'],
          f'vue par appb : {bool(pubs) and pubs[0]["id"] in seen_b}, kick {code_k}')
    clear_logs()


def p_hp_talk2():
    """verify.sh a lancé un second publieur WHIP pendant la parole."""
    item = path_of(A, TALK)[1] or {}
    pubs = [x for x in (_sessions(A, path=TALK)[1] or {}).get('items', []) if x['state'] == 'publish']
    check('HP17', 'second publieur WHIP (accepté par le hook) : MediaMTX le refuse ; le premier continue (même session, même readyTime)',
          item.get('ready') and item.get('readyTime') == load().get('talk_ready') and [x['id'] for x in pubs] == [load().get('talk_session')],
          f'readyTime {load().get("talk_ready")} → {item.get("readyTime")}, publieurs {[x["id"] for x in pubs]}')
    clear_logs()


def p_hp_talk3():
    """verify.sh a tenté des lectures RTSP de speaker/hp-test."""
    calls = [x for x in hook_log(APPA) + hook_log(APPB) if x['body'].get('action') == 'read']
    check('HP16', 'lectures RTSP de speaker/* (jeton, identifiants de publication ou de contrôle d\'appa) : le hook n\'est pas appelé',
          not calls, f'{len(calls)} appel(s) de lecture au hook')


def p_hp_after():
    """La publication WHIP de verify.sh est terminée (fin du flux)."""
    st = wait_for(lambda: (lambda d: d.get(HP, {}).get('state') == 'idle' and d)(spk()), 15, 0.5)
    item = path_of(A, TALK)[1] or {}
    check('HP18', 'fin de parole : le haut-parleur revient à « idle », le chemin n\'est plus prêt',
          bool(st) and item.get('ready') is False, f'état {spk().get(HP, {}).get("state")}, prêt {item.get("ready")}')


def p_hp_kick():
    """verify.sh a lancé une nouvelle publication WHIP, longue."""
    item = wait_for(lambda: (lambda i: i.get('ready') and i)(path_of(A, TALK)[1] or {}), 20, 0.5)
    pubs = [x for x in (_sessions(A, path=TALK)[1] or {}).get('items', []) if x['state'] == 'publish']
    if not (item and pubs):
        check('HP19', 'expulsion d\'un publieur de haut-parleur', False, f'aucune parole en cours : {json.dumps(item)} {pubs}')
        return
    sid = pubs[0]['id']
    code_b, _ = js('POST', f'{AUTH}/v1/sessions/webrtc/{sid}/kick', basic=B)
    code_k, _, body, _ = call('POST', f'{AUTH}/v1/sessions/webrtc/{sid}/kick', basic=A, data=b'')
    gone = wait_for(lambda: (path_of(A, TALK)[1] or {}).get('ready') is False and ['ok'], 5, 0.2)
    st = wait_for(lambda: spk().get(HP, {}).get('state') == 'idle' and ['ok'], 10, 0.5)
    check('HP19', 'I3 : expulsion d\'un publieur sur speaker/* → 204 (appb → 404) ; la parole s\'arrête (chemin non prêt), état idle',
          code_b == 404 and code_k == 204 and body == b'' and bool(gone) and bool(st),
          f'appb {code_b}, appa {code_k}, chemin libéré {bool(gone)}, idle {bool(st)}')
    pubs = [s for s in _sessions(A, protocol='rtsp')[1]['items'] if s['state'] == 'publish' and s['path'] == f'webcam/{CAM2}/av']
    code_p = js('POST', f'{AUTH}/v1/sessions/rtsp/{pubs[0]["id"]}/kick', basic=A)[0] if pubs else None
    check('HP20', 'I3 : un publieur de webcam reste non expulsable (409 not_a_reader)', code_p == 409,
          f'{len(pubs)} publication(s) de webcam/{CAM2}/av, kick HTTP {code_p}')
    _, cams = devs()
    check('HP21', 'webcams non affectées par les haut-parleurs (dont deux en erreur) : la webcam capturée est toujours live',
          {d['id']: d['state'] for d in cams if d['kind'] == 'webcam'}.get(CAM2) == 'live', json.dumps(states()))


def p_hp_offline():
    """verify.sh a ARRÊTÉ la capture."""
    st = wait_for(lambda: (lambda d: all(v['state'] == 'offline' for v in d.values()) and d)(spk()), 20, 1)
    hp = (st or spk()).get(HP, {})
    check('HP22', 'capture arrêtée : les haut-parleurs passent « offline » (connected false) en moins de 20 s',
          bool(st) and hp.get('connected') is False and ISO.match(hp.get('last_seen', '')),
          json.dumps({k: v['state'] for k, v in spk().items()}))
    o = (st or spk()).get(SONDE, {}).get('output', {})
    age = _age(o.get('checked_at'))
    check('HP42', 'offline : output = dernière valeur connue (branché, 80 %) avec son checked_at ancien, et audible false',
          (o.get('plugged'), o.get('volume_pct'), o.get('muted'), o.get('auto_muted_by'), o.get('audible')) == (True, 80, False, None, False)
          and age is not None and age >= 3, f'{json.dumps(o)} (âge {age} s)')


# ── État de la sortie (contrat haut-parleur v2, I1 v2) : faux mixeur posé par verify/fakemixer.py ──
SONDE = 'hp-sonde'
OUTPUT_FIELDS = {'plugged', 'volume_pct', 'muted', 'auto_muted_by', 'audible', 'min_volume_pct', 'checked_at'}
# scénario → (id, ce qui est prouvé, (plugged, volume_pct, muted, auto_muted_by, audible))
OUT_CASES = {
    'audible':    ('HP32', 'prise branchée, Master 70/87 et Line Out 87/87, rien de coupé ⇒ 80 %, audible',
                   (True, 80, False, None, True)),
    'unplugged':  ('HP33', 'prise débranchée ⇒ plugged false, audible false', (False, 80, False, None, False)),
    'low':        ('HP34', 'volume sous le seuil (Master 10/87 = 11 % < 20) ⇒ audible false', (True, 11, False, None, False)),
    'muted':      ('HP35', 'un canal du switch Line Out à off ⇒ muted true, audible false', (True, 80, True, None, False)),
    'automute':   ('HP36', 'casque en façade et Auto-Mute Mode = Line Out+Speaker ⇒ auto_muted_by « Front Headphone Jack », audible false',
                   (True, 80, False, 'Front Headphone Jack', False)),
    'disabled':   ('HP37', 'casque en façade mais Auto-Mute Mode = Disabled ⇒ pas de coupure, audible', (True, 80, False, None, True)),
    'unreadable': ('HP38', 'contrôle Line Out illisible (absent) ⇒ volume_pct et muted null, audible false, état toujours idle',
                   (True, None, None, None, False)),
    'fail':       ('HP39', 'lecture du mixeur en échec (amixer) ⇒ tout null, audible false, état toujours idle (pas error)',
                   (None, None, None, None, False)),
    'real':       ('HP40', 'relevé réel de la carte PCH du 2026-11-26 ⇒ débranché, 80 %, coupé par le casque, non audible',
                   (False, 80, False, 'Front Headphone Jack', False)),
}


def _age(stamp):
    from datetime import datetime
    try:
        return round(time.time() - datetime.fromisoformat(stamp).timestamp(), 1)
    except (TypeError, ValueError):
        return None


def _out_tuple(o):
    return (o.get('plugged'), o.get('volume_pct'), o.get('muted'), o.get('auto_muted_by'), o.get('audible'))


def _hp_out(name):
    ident, text, want = OUT_CASES[name]
    seen = {'n': 0}

    def good():
        item = spk().get(SONDE, {})
        o = item.get('output', {})
        seen['item'] = item
        return _out_tuple(o) == want and item.get('state') == 'idle' and item.get('connected') is True and item
    item = wait_for(good, 15, 0.5) or seen.get('item') or {}
    o = item.get('output', {})
    age = _age(o.get('checked_at'))
    check(ident, text, _out_tuple(o) == want and item.get('state') == 'idle' and set(o) == OUTPUT_FIELDS
          and o.get('min_volume_pct') == 20 and age is not None and age <= 10,
          f'état {item.get("state")}, output {json.dumps(o, ensure_ascii=False)} (âge {age} s)')


for _name in OUT_CASES:
    if f'p_hp_out_{_name}' not in globals():
        globals()[f'p_hp_out_{_name}'] = (lambda n: lambda: _hp_out(n))(_name)


# ── Boucle imposée (contrat haut-parleur v3, I6 et I1 v3) : faux matériel, aucun son ─────────
LOOP_URL = f'{AUTH}/v1/speakers/{HP}/loop'
LOOP_KEYS = {'active', 'state', 'play_count', 'repetitions', 'started_at', 'duration_s', 'error_detail'}
FX = '/fixture'


def fx(name):
    with open(f'{FX}/{name}', 'rb') as fh:
        return fh.read()


def loop_put(body, ctype='audio/webm', rep=None, creds=A, ident=HP):
    q = f'?repetitions={rep}' if rep is not None else ''
    return js('PUT', f'{AUTH}/v1/speakers/{ident}/loop{q}', basic=creds, data=body, ctype=ctype, timeout=40)


def loop_del(creds=A, ident=HP):
    code, _, body, _ = call('DELETE', f'{AUTH}/v1/speakers/{ident}/loop', basic=creds)
    return code, body


def loop_of(creds=A):
    return (dev(HP, creds)[1] or {}).get('loop')


def wait_loop(pred, seconds=30, step=0.3):
    seen = {}

    def ok():
        lp = loop_of()
        seen['lp'] = lp
        return lp is not None and pred(lp) and lp
    return wait_for(ok, seconds, step) or seen.get('lp')


def p_lp_put():
    """Fixtures dans /fixture (verify.sh) ; aucune boucle n'a encore été posée."""
    webm, big = fx('loop-a.webm'), b'\x1a\x45\xdf\xa3' + b'\x00' * (5 * 1024 * 1024 - 3)
    res = {
        'rep 0': loop_put(webm, rep=0), 'rep 1001': loop_put(webm, rep=1001), 'rep abc': loop_put(webm, rep='abc'),
        'audio/mpeg': loop_put(webm, ctype='audio/mpeg'), 'ogg≠webm': loop_put(webm, ctype='audio/ogg'),
        'sans type': loop_put(webm, ctype=None), '5 Mio + 1': loop_put(big), 'vide': loop_put(b''),
    }
    want = {'rep 0': (400, 'bad_repetitions'), 'rep 1001': (400, 'bad_repetitions'), 'rep abc': (400, 'bad_repetitions'),
            'audio/mpeg': (415, 'unsupported_media'), 'ogg≠webm': (415, 'unsupported_media'),
            'sans type': (415, 'unsupported_media'), '5 Mio + 1': (413, 'too_large'), 'vide': (400, 'empty_body')}
    got = {k: (c, (d or {}).get('error')) for k, (c, d) in res.items()}
    check('LP1', 'I6, contrôles de forme : repetitions hors 1..1000 → 400 bad_repetitions ; type non admis, absent ou contenu ≠ type → 415 ; 5 Mio + 1 octet → 413 too_large ; corps vide → 400 ; rien n\'est posé',
          got == want and loop_of() is None, json.dumps(got, ensure_ascii=False))
    c_b, d_b = loop_put(webm, creds=B)
    c_w, d_w = loop_put(webm, ident=CAM2)
    c_u, d_u = loop_put(webm, ident='hp-inconnu')
    c_bd, _ = loop_del(creds=B)
    check('LP2', 'I6 : autre app (appb) → 404 unknown_device (PUT et DELETE) ; une webcam ou un inconnu → 404 unknown_device',
          (c_b, c_w, c_u, c_bd) == (404, 404, 404, 404)
          and all((d or {}).get('error') == 'unknown_device' for d in (d_b, d_w, d_u)) and loop_of() is None,
          f'appb {c_b}/{c_bd}, webcam {c_w}, inconnu {c_u}')
    code, lp = loop_put(webm, ctype='audio/webm;codecs=opus', rep=2)
    check('LP3', 'I6 : PUT accepté → 201 + objet loop (pending, actif, compteur 0, repetitions 2, durée non mesurée)',
          code == 201 and set(lp or {}) == LOOP_KEYS and (lp['active'], lp['state'], lp['play_count'], lp['repetitions'],
                                                          lp['duration_s'], lp['error_detail']) == (True, 'pending', 0, 2, None, None)
          and ISO.match(lp['started_at'] or ''), f'{code} {json.dumps(lp)}')
    c2, d2 = loop_put(fx('loop-a.mp4'), ctype='audio/mp4')
    check('LP4', 'I6 : seconde boucle sur le même haut-parleur pendant que la première est active → 409 loop_busy',
          c2 == 409 and (d2 or {}).get('error') == 'loop_busy', f'{c2} {d2}')
    g1 = js('GET', LOOP_URL, basic=A)[0]
    g2 = js('GET', f'{LOOP_URL}/message', basic=A)[0]
    g3 = js('GET', f'{AUTH}/v1/speakers/{HP}', basic=A)[0]
    w1 = whep(f'{TALK}/loop', TA)[0]
    w2 = hls(f'{TALK}/loop', TA)[0]
    names = [i['path'] for i in (js('GET', f'{AUTH}/v1/paths', basic=A)[1] or {}).get('items', [])]
    check('LP5', 'aucune route ne relit le message : GET …/loop, …/loop/message, /v1/speakers/<id> → 404 ; WHEP et HLS sur speaker/<id>/loop refusés (chemin non déclaré : MediaMTX répond 4xx/5xx, rien n\'est servi) ; aucun chemin MediaMTX « loop »',
          (g1, g2, g3) == (404, 404, 404) and all(isinstance(c, int) and c >= 400 for c in (w1, w2))
          and not any('loop' in n for n in names),
          f'GET {g1} {g2} {g3}, WHEP {w1}, HLS {w2}, chemins {names}')
    lp = wait_loop(lambda x: x['state'] == 'playing' and x['play_count'] >= 1, 30)
    check('LP6', 'le lecteur prend la boucle (playing), mesure le message (≈ 2 s) et le compteur monte après une lecture complète',
          bool(lp) and lp['state'] == 'playing' and lp['play_count'] == 1 and 1.8 <= (lp['duration_s'] or 0) <= 2.2,
          json.dumps(lp))
    lp = wait_loop(lambda x: x['state'] == 'finished', 20)
    check('LP7', 'repetitions atteint (2) → finished, inactive, play_count 2',
          bool(lp) and (lp['active'], lp['state'], lp['play_count'], lp['error_detail']) == (False, 'finished', 2, None),
          json.dumps(lp))


def p_lp_stop():
    code, lp = loop_put(fx('loop-a.mp4'), ctype='audio/mp4')
    playing = wait_loop(lambda x: x['state'] == 'playing', 20)
    c1, b1 = loop_del()
    lp2 = loop_of()
    c2, b2 = loop_del()
    check('LP9', 'audio/mp4 sans fin accepté (201, repetitions null) puis joué ; DELETE → 204, stopped et inactif ; second DELETE → 204 (idempotent)',
          code == 201 and (lp or {}).get('repetitions') is None and bool(playing) and (c1, b1, c2, b2) == (204, b'', 204, b'')
          and (lp2 or {}).get('state') == 'stopped' and lp2.get('active') is False,
          f'PUT {code}, joué {bool(playing)}, DELETE {c1} {c2}, ensuite {json.dumps(lp2)}')


def p_lp_errors():
    out = {}
    for name, ctype, want in (('loop-long.ogg', 'audio/ogg', 'plus long que 120 s'), ('loop-bad.ogg', 'audio/ogg', 'illisible')):
        code, _ = loop_put(fx(name), ctype=ctype)
        lp = wait_loop(lambda x: x['state'] == 'error', 30)
        out[name] = (code, (lp or {}).get('state'), (lp or {}).get('active'), want in ((lp or {}).get('error_detail') or ''))
    check('LP11', 'message de 125 s → error « plus long que 120 s » ; « OggS » + octets au hasard → error « illisible » ; inactifs',
          out == {'loop-long.ogg': (201, 'error', False, True), 'loop-bad.ogg': (201, 'error', False, True)},
          json.dumps(out))


def p_lp_susp_start():
    code, lp = loop_put(fx('loop-s.webm'))
    lp = wait_loop(lambda x: x['state'] == 'playing', 20)
    check('LP13', 'boucle sans fin d\'un message de 20 s : en cours (playing)', code == 201 and bool(lp), json.dumps(lp))
    save(lp_started=(lp or {}).get('started_at'))


def p_lp_suspended():
    """verify.sh vient de lancer une parole WHIP (6 s) pendant la boucle."""
    both = wait_for(lambda: (lambda lp, st: lp and lp['state'] == 'suspended' and st == 'talking' and (lp, st))(
        loop_of(), spk().get(HP, {}).get('state')), 20, 0.3)
    lp, talking = both or (loop_of(), spk().get(HP, {}).get('state'))
    check('LP14', 'parole WHIP pendant la boucle : boucle suspended (active), le haut-parleur est « talking »',
          bool(lp) and lp['state'] == 'suspended' and lp['active'] is True and talking == 'talking',
          f'{json.dumps(lp)} état {talking}')
    save(lp_count=(lp or {}).get('play_count'))


def p_lp_resumed():
    """La parole est finie."""
    lp = wait_loop(lambda x: x['state'] == 'playing', 20)
    check('LP15', 'fin de parole : la boucle reprend (playing), la lecture interrompue n\'est pas comptée',
          bool(lp) and lp['play_count'] == load().get('lp_count') == 0, f'{json.dumps(lp)} compteur pendant la parole {load().get("lp_count")}')


def p_lp_auth_back():
    """verify.sh a redémarré lab-media-auth."""
    lp = wait_loop(lambda x: x['state'] == 'playing', 20)
    check('LP19', 'lab-media-auth redémarré : la boucle active est retrouvée (même started_at, sans fin, toujours playing)',
          bool(lp) and lp['active'] and lp['started_at'] == load().get('lp_started') and lp['repetitions'] is None,
          json.dumps(lp))


def p_lp_cap_back():
    """verify.sh a redémarré la capture."""
    lp = wait_loop(lambda x: x['state'] == 'playing', 30)
    check('LP20', 'capture redémarrée : la boucle reprend (playing, même started_at)',
          bool(lp) and lp['active'] and lp['started_at'] == load().get('lp_started'), json.dumps(lp))
    c, _ = loop_del()
    lp = loop_of()
    check('LP22', 'DELETE de la boucle sans fin → 204, stopped', c == 204 and (lp or {}).get('state') == 'stopped',
          f'{c} {json.dumps(lp)}')
    # La capture a redémarré : la webcam republie ; sa nouvelle publication est la référence de M30.
    p2 = wait_for(lambda: (lambda i: i.get('ready') and states().get(CAM2) == 'live' and i)(path_of(A, f'webcam/{CAM2}/av')[1] or {}), 40)
    check('LP26', 'capture redémarrée pendant la boucle : la webcam capturée republie (live)', bool(p2),
          json.dumps(states()))
    save(cam2_ready=(p2 or {}).get('readyTime'))


# ── Chemin « publication WebRTC relayée » (registre "whip": true, chantier ecran) ──────────────

def p_wp_start():
    code, item = path_of(C, WP)
    code_a, _ = path_of(A, WP)
    code_r, _ = js('GET', f'{AUTH}/v1/recordings?path={WP}', basic=C)
    code_g, _ = js('GET', f'{AUTH}/v1/recordings/get?path={WP}&start=2026-01-01T00:00:00Z&duration=4', basic=C)
    names = [i['path'] for i in (js('GET', f'{AUTH}/v1/paths', basic=C)[1] or {}).get('items', [])]
    check('WP1', 'chemin whip : connu de son app seule (appa → 404), jamais enregistré, relecture → 404 (liste et plage)',
          code == 200 and item['recorded'] is False and item['ready'] is False and names == [WP]
          and code_a == 404 and (code_r, code_g) == (404, 404),
          f'{json.dumps(item)} · appa {code_a} · recordings {code_r}, get {code_g} · liste {names}')
    clear_logs()
    c1, _, _, _ = whip(WP, None)
    c2, _, _, _ = whip(WP, 'mauvais-jeton')
    c3, _, _, _ = whip(WP, TA)
    lc, others = hook_log(APPC), hook_log(APPA) + hook_log(APPB)
    check('WP2', 'WHIP sur le chemin whip sans jeton, mauvais jeton, jeton d\'appa → 401 ; chaque fois relayé au hook d\'appc seul (URL lue dans .env), qui refuse',
          (c1, c2, c3) == (401, 401, 401) and len(lc) == 3 and not others and all(x['status'] == 401 for x in lc),
          f'HTTP {c1} {c2} {c3}, hook appc {[x["status"] for x in lc]}, autres {len(others)}')
    clear_logs()
    code, _, body, _ = whip(WP, TC)
    lc = hook_log(APPC)
    b = (lc[-1] if lc else {}).get('body') or {}
    wanted = {'ip', 'user', 'password', 'token', 'action', 'path', 'protocol', 'id', 'query', 'userAgent'}
    check('WP3', 'WHIP avec le bon jeton : le hook reçoit le corps tel quel (publish, webrtc), la clé en query ET en en-tête X-Lab-Media-Key, et dit 200 (400/406 = SDP factice rejeté APRÈS)',
          code in (400, 406) and bool(lc) and lc[-1]['key_ok'] and lc[-1]['header_ok'] and lc[-1]['status'] == 200
          and set(b) == wanted and (b['action'], b['protocol'], b['path'], b['token']) == ('publish', 'webrtc', WP, TC),
          f'HTTP {code} {body[:60]!r}, key_ok {lc[-1]["key_ok"] if lc else None}, header_ok {lc[-1]["header_ok"] if lc else None}')
    mode(APPC, '500')
    c1, _, _, _ = whip(WP, TC)
    mode(APPC, 'hang')
    c2, _, _, ms = whip(WP, TC)
    mode(APPC, 'ok')
    check('WP4', 'WHIP sur le chemin whip, hook en 500 ou qui PEND → 401 (échec fermé, en temps borné)',
          c1 == 401 and c2 == 401 and ms < 9000, f'HTTP {c1}, puis {c2} en {ms:.0f} ms')
    clear_logs()


def p_wp_rtsp():
    """verify.sh a tenté des publications RTSP sur appc/a (identifiants d'appc, de la source capture)."""
    calls = [x for x in hook_log(APPC) + hook_log(APPA) + hook_log(APPB) if (x['body'] or {}).get('action') == 'publish']
    check('WP6', 'publications RTSP sur le chemin whip : le hook n\'est même pas consulté', not calls, f'{len(calls)} appel(s)')


def p_wp_live():
    """verify.sh publie en WHIP (vidéo H.264, ffmpeg, à travers le Caddy de test) sur appc/a."""
    item = wait_for(lambda: (lambda i: i.get('ready') and i)(path_of(C, WP)[1] or {}), 25, 0.5)
    pubs = [x for x in (_sessions(C, path=WP)[1] or {}).get('items', []) if x['state'] == 'publish']
    hook_ids = [x['body']['id'] for x in hook_log(APPC) if x['body'].get('action') == 'publish' and x['status'] == 200]
    check('WP7', 'publication WHIP réelle acceptée : chemin prêt (H264), une session webrtc « publish » d\'id celui reçu par le hook',
          bool(item) and item['tracks'] == ['H264'] and len(pubs) == 1 and pubs[0]['protocol'] == 'webrtc'
          and pubs[0]['id'] in hook_ids, f'{json.dumps(item)} publieurs {json.dumps(pubs)}')
    save(wp_ready=(item or {}).get('readyTime'), wp_session=pubs[0]['id'] if pubs else None)
    clear_logs()
    c1, _, _, _ = whep(WP, TC)
    c2, _, _, _ = whep(WP, TA)
    lc = hook_log(APPC)
    reads = [x for x in lc if x['body'].get('action') == 'read']
    check('WP8', 'lecture WHEP du chemin whip relayée au hook d\'appc (clé en query et en en-tête) : bon jeton → autorisé (400/406 = SDP factice), jeton d\'appa → 401',
          c1 in (400, 406) and c2 == 401 and len(reads) == 2 and all(x['key_ok'] and x['header_ok'] for x in reads)
          and [x['status'] for x in reads] == [200, 401], f'HTTP {c1} {c2}, hook {[x["status"] for x in reads]}')
    seen_b = [x['id'] for x in _sessions(B)[1]['items']]
    check('WP9', 'appb ne voit pas la session de publication du chemin whip', bool(pubs) and pubs[0]['id'] not in seen_b,
          f'vue par appb : {bool(pubs) and pubs[0]["id"] in seen_b}')
    clear_logs()


def p_wp_second():
    """verify.sh a lancé un second publieur WHIP (accepté par le hook) pendant la publication."""
    item = path_of(C, WP)[1] or {}
    pubs = [x for x in (_sessions(C, path=WP)[1] or {}).get('items', []) if x['state'] == 'publish']
    check('WP11', 'second publieur WHIP : MediaMTX le refuse ; le premier continue (même session, même readyTime)',
          item.get('ready') and item.get('readyTime') == load().get('wp_ready') and [x['id'] for x in pubs] == [load().get('wp_session')],
          f'readyTime {load().get("wp_ready")} → {item.get("readyTime")}, publieurs {[x["id"] for x in pubs]}')


def p_wp_kick():
    pubs = [x for x in (_sessions(C, path=WP)[1] or {}).get('items', []) if x['state'] == 'publish']
    if not pubs:
        check('WP13', 'expulsion du publieur du chemin whip', False, 'aucune publication en cours')
        return
    sid = pubs[0]['id']
    code_a, _ = js('POST', f'{AUTH}/v1/sessions/webrtc/{sid}/kick', basic=A)
    code_c, _, body, _ = call('POST', f'{AUTH}/v1/sessions/webrtc/{sid}/kick', basic=C, data=b'')
    gone = wait_for(lambda: (path_of(C, WP)[1] or {}).get('ready') is False and ['ok'], 5, 0.2)
    check('WP13', 'expulsion du publieur du chemin whip par son app → 204, le flux entrant s\'arrête ; par une autre app → 404',
          code_a == 404 and code_c == 204 and body == b'' and bool(gone), f'appa {code_a}, appc {code_c}, chemin libéré {bool(gone)}')


PHASES = {name[2:]: fn for name, fn in globals().items() if name.startswith('p_')}

if __name__ == '__main__':
    PHASES[sys.argv[1]]()
    sys.exit(1 if failed else 0)
