"""Tests sans réseau extérieur : boucle imposée (contrat haut-parleur v3, I6 et I1 v3).

Gestionnaire (plan, progression du lecteur, effacement du message, reprise après redémarrage)
et routes HTTP réelles de l'API de contrôle (serveur lancé sur 127.0.0.1, port libre).
"""
import base64
import http.client
import json
import os
import shutil
import tempfile
import unittest

from labmediaauth import devices as D
from labmediaauth import registry as R
from labmediaauth import server as S

from .test_devices import SPK_REG, Clock
from .test_registry import ENV

WEBM = b'\x1a\x45\xdf\xa3' + b'\x00' * 60
OGG = b'OggS' + b'\x00' * 60
MP4 = b'\x00\x00\x00\x20ftypisom' + b'\x00' * 52
LOOP_KEYS = set(D.LOOP_FIELDS)


class LoopBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        for d in ('sys', 'state', 'speakers', 'loops'):
            os.makedirs(os.path.join(self.tmp, d))
        self.clock = Clock()
        self.reg = R.load(json.dumps(SPK_REG), ENV)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def manager(self):
        return D.Manager(self.reg, {'LAB_MEDIA_SYSFS': os.path.join(self.tmp, 'sys'),
                                    'LAB_MEDIA_STATE_DIR': os.path.join(self.tmp, 'state'),
                                    'LAB_MEDIA_SPEAKER_STATUS_DIR': os.path.join(self.tmp, 'speakers'),
                                    'LAB_MEDIA_LOOPS_DIR': os.path.join(self.tmp, 'loops'),
                                    'MEDIA_CAPTURE_MAX': '2'}, lambda: None, clock=self.clock)

    def plan(self):
        with open(os.path.join(self.tmp, 'state', 'loops')) as fh:
            return fh.read()

    def loops_dir(self):
        return sorted(os.listdir(os.path.join(self.tmp, 'loops')))

    def progress(self, ident, text):
        with open(os.path.join(self.tmp, 'speakers', f'{ident}.loop'), 'w') as fh:
            fh.write(text + '\n')

    def put(self, m, ident='hp-jack', body=WEBM, kind='webm', rep=None):
        m.loop_reserve(ident)
        with open(m.loop_tmp_file(ident), 'wb') as fh:
            fh.write(body)
        return m.loop_install(ident, kind, rep, len(body))


class HelperTests(unittest.TestCase):
    def test_kind(self):
        self.assertEqual(D.loop_kind('audio/webm;codecs=opus'), 'webm')
        self.assertEqual(D.loop_kind(' Audio/OGG '), 'ogg')
        self.assertEqual(D.loop_kind('audio/mp4'), 'mp4')
        for bad in (None, '', 'audio/mpeg', 'video/webm', 'application/octet-stream', 'audio/webmx'):
            self.assertIsNone(D.loop_kind(bad), bad)

    def test_repetitions(self):
        self.assertIsNone(D.loop_repetitions(None))
        self.assertIsNone(D.loop_repetitions(''))
        self.assertEqual(D.loop_repetitions('1'), 1)
        self.assertEqual(D.loop_repetitions('1000'), 1000)
        for bad in ('0', '1001', '-1', '+3', ' 3', '3.0', 'abc', '١٢', '00001', '1e3'):
            with self.assertRaises(ValueError, msg=bad):
                D.loop_repetitions(bad)

    def test_magic(self):
        self.assertTrue(D.loop_magic_ok('webm', WEBM))
        self.assertTrue(D.loop_magic_ok('ogg', OGG))
        self.assertTrue(D.loop_magic_ok('mp4', MP4))
        self.assertFalse(D.loop_magic_ok('webm', OGG))
        self.assertFalse(D.loop_magic_ok('ogg', b'RIFF....WAVE'))
        self.assertFalse(D.loop_magic_ok('mp4', b''))


class ManagerLoopTests(LoopBase):
    def test_lifecycle_finished(self):
        m = self.manager()
        self.assertIsNone(m.get('hp-jack', set())['loop'])            # I1 v3 : null tant que rien n'a été posé
        loop = self.put(m, rep=3)
        self.assertEqual(set(loop), LOOP_KEYS)
        self.assertEqual((loop['active'], loop['state'], loop['play_count'], loop['repetitions'], loop['duration_s'],
                          loop['error_detail']), (True, 'pending', 0, 3, None, None))
        gen = m.loops['hp-jack']['gen']
        self.assertEqual(self.plan(), f'hp-jack {gen} 3 webm {int(self.clock.t)}\n')
        self.assertEqual(self.loops_dir(), ['hp-jack'])                 # un seul fichier, le message
        with self.assertRaises(D.DeviceError) as ctx:
            m.loop_reserve('hp-jack')
        self.assertEqual((ctx.exception.status, ctx.exception.code), (409, 'loop_busy'))
        m.loop_reserve('hp-libre')                                    # l'autre haut-parleur est libre
        m.loop_release('hp-libre')
        self.progress('hp-jack', f'{gen - 1} playing 9 2.0 -')          # autre génération : ignorée
        self.assertEqual(m.describe_loop('hp-jack')['state'], 'pending')
        self.progress('hp-jack', f'{gen} playing 2 12.4 -')
        loop = m.get('hp-jack', set())['loop']
        self.assertEqual((loop['state'], loop['play_count'], loop['duration_s']), ('playing', 2, 12.4))
        self.progress('hp-jack', f'{gen} suspended 2 12.4 -')
        self.assertEqual(m.describe_loop('hp-jack')['state'], 'suspended')
        self.progress('hp-jack', f'{gen} finished 2 12.4 -')            # incohérent (2 < 3) : ignoré
        self.assertEqual(m.describe_loop('hp-jack')['state'], 'suspended')
        self.progress('hp-jack', f'{gen} finished 3 12.4 -')
        m.tick()                                                      # passage de la découverte
        self.assertEqual(self.plan(), '')
        self.assertEqual(self.loops_dir(), [])                          # message effacé
        loop = m.describe_loop('hp-jack')
        self.assertEqual((loop['active'], loop['state'], loop['play_count']), (False, 'finished', 3))
        loop = self.put(m, body=OGG, kind='ogg')                       # la suivante est acceptée
        self.assertEqual((loop['state'], loop['repetitions'], loop['play_count']), ('pending', None, 0))
        self.assertGreater(m.loops['hp-jack']['gen'], gen)
        self.assertIn(' - ogg ', self.plan())

    def test_stop_and_idempotent_delete(self):
        m = self.manager()
        self.assertFalse(m.loop_stop('hp-jack'))                        # rien : pas d'erreur
        self.put(m)
        self.assertTrue(m.loop_stop('hp-jack'))
        loop = m.describe_loop('hp-jack')
        self.assertEqual((loop['active'], loop['state']), (False, 'stopped'))
        self.assertEqual((self.plan(), self.loops_dir()), ('', []))
        self.assertFalse(m.loop_stop('hp-jack'))
        self.assertEqual(m.describe_loop('hp-jack')['state'], 'stopped')
        for call in (lambda: m.loop_stop('usb-1b3f-0001-p9-1'), lambda: m.loop_reserve('inconnu')):
            with self.assertRaises(D.DeviceError) as ctx:
                call()
            self.assertEqual((ctx.exception.status, ctx.exception.code), (404, 'unknown_device'))

    def test_error_from_reader(self):
        m = self.manager()
        self.put(m)
        gen = m.loops['hp-jack']['gen']
        for code, text in (('too_long', 'plus long que 120 s'), ('unreadable', 'illisible'),
                           ('output', 'Sortie ALSA'), ('bizarre', 'illisible')):
            self.put(m) if m.describe_loop('hp-jack')['state'] != 'pending' else None
            gen = m.loops['hp-jack']['gen']
            self.progress('hp-jack', f'{gen} error 0 - {code}')
            loop = m.describe_loop('hp-jack')
            self.assertEqual((loop['active'], loop['state']), (False, 'error'), code)
            self.assertIn(text, loop['error_detail'])
            self.assertEqual((self.plan(), self.loops_dir()), ('', []))

    def test_garbage_progress_ignored(self):
        m = self.manager()
        self.put(m, rep=2)
        gen = m.loops['hp-jack']['gen']
        for text in ('', 'n importe quoi', f'{gen} playing x 1.0 -', f'{gen} dancing 1 1.0 -',
                     f'{gen} playing 1 1.0 -; rm -rf /', f'{gen} playing 1 1.0 - ' + 'x' * 200):
            self.progress('hp-jack', text)
            self.assertEqual(m.describe_loop('hp-jack')['state'], 'pending', text)
        self.progress('hp-jack', f'{gen} playing 9 1.0 -')              # compteur borné aux répétitions
        self.assertEqual(m.describe_loop('hp-jack')['play_count'], 2)

    def test_restart_keeps_active_loop_and_cleans_orphans(self):
        m = self.manager()
        self.put(m, rep=10)
        self.put(m, ident='hp-libre')
        gen = m.loops['hp-jack']['gen']
        started = m.describe_loop('hp-jack')['started_at']
        self.progress('hp-jack', f'{gen} playing 4 3.0 -')
        m.loop_stop('hp-libre')
        with open(os.path.join(self.tmp, 'loops', 'hp-libre.tmp'), 'wb') as fh:    # envoi interrompu
            fh.write(b'x')
        with open(os.path.join(self.tmp, 'loops', 'orphelin'), 'wb') as fh:
            fh.write(b'x')
        self.clock.t += 60
        m2 = self.manager()                                           # lab-media-auth redémarré
        loop = m2.describe_loop('hp-jack')
        self.assertEqual((loop['active'], loop['state'], loop['play_count'], loop['repetitions'], loop['started_at']),
                         (True, 'playing', 4, 10, started))
        self.assertIsNone(m2.describe_loop('hp-libre'))                 # inactive : pas gardée (I1 v3)
        self.assertEqual(self.loops_dir(), ['hp-jack'])
        self.assertEqual(self.plan().split(' ')[:2], ['hp-jack', str(gen)])
        os.unlink(os.path.join(self.tmp, 'loops', 'hp-jack'))         # plan sans message : abandonné
        m3 = self.manager()
        self.assertIsNone(m3.describe_loop('hp-jack'))
        self.assertEqual(self.plan(), '')

    def test_webcams_have_no_loop_and_plan_never_carries_strings(self):
        m = self.manager()
        self.put(m, kind='mp4', body=MP4, rep=1000)
        line = self.plan().strip()
        self.assertRegex(line, r'^hp-jack [0-9]+ 1000 mp4 [0-9]+$')


# ── routes HTTP réelles ─────────────────────────────────────────────────────

class FakeState:
    def __init__(self, registry, manager):
        self.registry = registry
        self.internal = R.Creds('lab-media-auth', 'i' * 40)
        self.devices = manager

    def ready_paths(self):
        return set()


class HttpLoopTests(LoopBase):
    A = ('appa-ctl', 'ca' * 10)
    B = ('appb-ctl', 'cb' * 10)

    def setUp(self):
        super().setUp()
        self._log, S.log = S.log, (lambda *a, **k: None)      # journal de l'API : muet pendant les tests
        self.m = self.manager()
        self.srv = S._serve(S.ControlHandler, '127.0.0.1', 0, FakeState(self.reg, self.m), 'test-control')
        self.port = self.srv.server_address[1]

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        S.log = self._log
        super().tearDown()

    def req(self, method, path, body=None, ctype='audio/webm', creds=A, length=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        headers = {'Authorization': 'Basic ' + base64.b64encode(':'.join(creds).encode()).decode()}
        if ctype:
            headers['Content-Type'] = ctype
        if body is not None:
            headers['Content-Length'] = str(len(body) if length is None else length)
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        try:
            return resp.status, json.loads(raw) if raw else None
        except ValueError:
            return resp.status, raw

    def test_put_and_delete(self):
        code, loop = self.req('PUT', '/v1/speakers/hp-jack/loop?repetitions=5', WEBM, 'audio/webm;codecs=opus')
        self.assertEqual(code, 201)
        self.assertEqual(set(loop), LOOP_KEYS)
        self.assertEqual((loop['active'], loop['state'], loop['repetitions']), (True, 'pending', 5))
        with open(os.path.join(self.tmp, 'loops', 'hp-jack'), 'rb') as fh:
            self.assertEqual(fh.read(), WEBM)                         # format d'origine, tel quel
        self.assertEqual(self.req('PUT', '/v1/speakers/hp-jack/loop', WEBM)[1]['error'], 'loop_busy')
        code, items = self.req('GET', '/v1/devices')
        self.assertEqual({i['id']: (i['loop'] or {}).get('state') for i in items if i['kind'] == 'speaker'},
                         {'hp-jack': 'pending', 'hp-libre': None})
        for path in ('/v1/speakers/hp-jack/loop', '/v1/speakers/hp-jack', '/v1/speakers/hp-jack/loop/message'):
            code, data = self.req('GET', path)                         # aucune route ne relit le message
            self.assertEqual((code, data['error']), (404, 'not_found'), path)
        self.assertEqual(self.req('DELETE', '/v1/speakers/hp-jack/loop', creds=self.B)[0], 404)
        self.assertEqual(self.req('DELETE', '/v1/speakers/hp-jack/loop')[0], 204)
        self.assertEqual(self.loops_dir(), [])
        self.assertEqual(self.req('GET', '/v1/devices/hp-jack')[1]['loop']['state'], 'stopped')
        self.assertEqual(self.req('DELETE', '/v1/speakers/hp-jack/loop')[0], 204)      # idempotent
        code, loop = self.req('PUT', '/v1/speakers/hp-jack/loop', OGG, 'audio/ogg')
        self.assertEqual((code, loop['repetitions']), (201, None))                     # sans fin

    def test_refusals(self):
        cases = [
            (('PUT', '/v1/speakers/hp-jack/loop?repetitions=0', WEBM), 400, 'bad_repetitions'),
            (('PUT', '/v1/speakers/hp-jack/loop?repetitions=1001', WEBM), 400, 'bad_repetitions'),
            (('PUT', '/v1/speakers/hp-jack/loop?repetitions=deux', WEBM), 400, 'bad_repetitions'),
            (('PUT', '/v1/speakers/hp-jack/loop', WEBM, 'audio/mpeg'), 415, 'unsupported_media'),
            (('PUT', '/v1/speakers/hp-jack/loop', WEBM, None), 415, 'unsupported_media'),
            (('PUT', '/v1/speakers/hp-jack/loop', OGG, 'audio/webm'), 415, 'unsupported_media'),    # contenu ≠ type
            (('PUT', '/v1/speakers/hp-jack/loop', b''), 400, 'empty_body'),
            (('PUT', '/v1/speakers/usb-1b3f-0001-p9-1/loop', WEBM), 404, 'unknown_device'),
            (('PUT', '/v1/speakers/inconnu/loop', WEBM), 404, 'unknown_device'),
            (('PUT', '/v1/speakers/hp-jack/loop', WEBM, 'audio/webm', self.B), 404, 'unknown_device'),
        ]
        for args, status, error in cases:
            code, data = self.req(*args)
            self.assertEqual((code, (data or {}).get('error')), (status, error), args[:2] + args[3:4])
        self.assertEqual(self.loops_dir(), [])
        self.assertIsNone(self.m.describe_loop('hp-jack'))
        code, _ = self.req('PUT', '/v1/speakers/hp-jack/loop', WEBM, creds=('appa-ctl', 'mauvais'))
        self.assertEqual(code, 401)

    def test_too_large_is_seen_by_the_client(self):
        body = WEBM + b'\x00' * (D.LOOP_MAX_BYTES + 1 - len(WEBM))
        code, data = self.req('PUT', '/v1/speakers/hp-jack/loop', body)
        self.assertEqual((code, data['error']), (413, 'too_large'))
        self.assertEqual(self.loops_dir(), [])
        body = WEBM + b'\x00' * (D.LOOP_MAX_BYTES - len(WEBM))            # 5 Mio pile : accepté
        self.assertEqual(self.req('PUT', '/v1/speakers/hp-jack/loop', body)[0], 201)

    def test_incomplete_body(self):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        conn.putrequest('PUT', '/v1/speakers/hp-jack/loop')
        conn.putheader('Authorization', 'Basic ' + base64.b64encode(b'appa-ctl:' + b'ca' * 10).decode())
        conn.putheader('Content-Type', 'audio/webm')
        conn.putheader('Content-Length', '1000')
        conn.endheaders()
        conn.send(WEBM)
        conn.sock.shutdown(1)                                          # le client s'arrête en route
        resp = conn.getresponse()
        self.assertEqual((resp.status, json.loads(resp.read())['error']), (400, 'incomplete_body'))
        conn.close()
        self.assertEqual(self.loops_dir(), [])
        self.assertEqual(self.req('PUT', '/v1/speakers/hp-jack/loop', WEBM)[0], 201)   # réservation levée

    def test_storage_unavailable(self):
        self.m.loops_dir = os.path.join(self.tmp, 'absent')
        code, data = self.req('PUT', '/v1/speakers/hp-jack/loop', WEBM)
        self.assertEqual((code, data['error']), (503, 'loop_storage_unavailable'))
        self.m.loops_dir = os.path.join(self.tmp, 'loops')
        self.assertEqual(self.req('PUT', '/v1/speakers/hp-jack/loop', WEBM)[0], 201)


if __name__ == '__main__':
    unittest.main()
