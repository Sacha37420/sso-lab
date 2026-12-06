"""Chantier « automatisation-ui » (contrat v2 : I1, I2 consommée, I5) — essais du moteur.

Aucun Docker, aucun réseau, aucune pièce du lab : le moteur livré (labmcp/, monté depuis le dossier de
travail) contre une racine FACTICE créée dans /tmp, avec un FAUX `automatisation/bin/auto.sh`
(tests/auto/faux_auto.py) qui rend exactement les sorties d'I2. Lancement : `bash lab-mcp/tests/auto/run.sh`.
Ce qui est réel : labmcp/ en entier (entrée web, authentification avec une clé de test, audit), et
`scripts/lab-lock.sh` + `scripts/lib/{registry,lock}.sh` du dépôt (seulement pour que config.load démarre).
"""
import asyncio
import contextlib
import json
import logging
import os
import shutil
import stat
import sys
import threading
import time
import unittest

import httpx
import uvicorn
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

REAL_SCRIPTS = "/lab-scripts"
DOMAIN = "lab.test"
BASE = "http://127.0.0.1:8000"

ROOT = "/tmp/zz-auto-root"
shutil.rmtree(ROOT, ignore_errors=True)
os.makedirs(os.path.join(ROOT, "scripts", "lib"))
os.makedirs(os.path.join(ROOT, ".trace"))
os.makedirs(os.path.join(ROOT, "automatisation", "bin"))
for rel in ("lab-lock.sh", "lib/registry.sh", "lib/lock.sh"):
    shutil.copy(os.path.join(REAL_SCRIPTS, rel), os.path.join(ROOT, "scripts", rel))
AUTO_SH = os.path.join(ROOT, "automatisation", "bin", "auto.sh")
with open(AUTO_SH, "w") as fh:
    fh.write('#!/usr/bin/env bash\nexec python3 /tests/auto/faux_auto.py "$@"\n')
STATE = os.path.join(ROOT, ".lab-state")
A = os.path.join(STATE, "auto")
TRACE_DIR = os.path.join(ROOT, ".trace")
CALLS = os.path.join(TRACE_DIR, "auto-calls.log")
MODE = os.path.join(TRACE_DIR, "auto-mode")
with open(os.path.join(ROOT, ".devs"), "w") as fh:
    fh.write("devtest\nrelais\nzzroot\n")
for f in (".ports", ".owners"):
    open(os.path.join(ROOT, f), "w").close()
os.environ.update(LAB_ROOT=ROOT, DOMAIN=DOMAIN, LAB_SUPERUSER="zzroot", LAB_STATE_DIR=STATE,
                  LAB_WORK_DIR=os.path.join(ROOT, "work"),
                  OAUTH_HUB_INTERNAL_URL="http://127.0.0.1:9", GITHUB_API_URL="http://127.0.0.1:9",
                  LAB_MCP_JOB_LOCK_TIMEOUT="3", LAB_MCP_QUICK_LOCK_TIMEOUT="2")
os.environ.pop("LAB_RELAIS_UIDS", None)

sys.path.insert(0, "/tests")
from labmcp import auth, auto as auto_module, config  # noqa: E402
from labmcp.server import build  # noqa: E402

client = type(sys)("client")
exec(compile(open("/tests/client.py").read().replace("sys.exit(main())", ""), "/tests/client.py", "exec"),
     client.__dict__)

_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
with open("/tmp/test-issuer-key.pem", "wb") as fh:
    fh.write(_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()))


class _TestKeys:
    class _K:
        key = _key.public_key()

    def get_signing_key_from_jwt(self, _token):
        return self._K


_orig_init = auth.Authenticator.__init__


def _patched_init(self, *args, **kwargs):
    _orig_init(self, *args, **kwargs)
    self._jwks = _TestKeys()


auth.Authenticator.__init__ = _patched_init
LOGGED: list[str] = []


class _Keep(logging.Handler):
    def emit(self, record):
        LOGGED.append(self.format(record))


logging.getLogger().addHandler(_Keep())
logging.getLogger().setLevel(logging.DEBUG)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

CFG = config.load()
APP = build(CFG)
ENGINE = APP.engine
LOOP = asyncio.new_event_loop()
_server = uvicorn.Server(uvicorn.Config(APP, host="127.0.0.1", port=8000, log_level="warning", access_log=False))
threading.Thread(target=lambda: LOOP.run_until_complete(_server.serve()), daemon=True).start()
for _ in range(100):
    try:
        if httpx.get(BASE + "/mcp/healthz", timeout=2).status_code == 200:
            break
    except httpx.HTTPError:
        time.sleep(0.1)
else:
    sys.exit("le serveur d'essai ne répond pas")


def tok(uid, azp="lab-admin"):
    return client.mint(uid, DOMAIN, azp)


def web(method, path, uid="zzroot", token=None, body=None, raw=None):
    token = token or tok(uid)
    kw = {"content": raw} if raw is not None else {"json": body}
    r = httpx.request(method, BASE + "/mcp/api" + path, timeout=60,
                      headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, **kw)
    return r.status_code, r.json()


def mcp(tool, args=None, uid="zzroot", azp="lab-mcp"):
    return asyncio.run(client.mcp_call(BASE, tok(uid, azp), tool, args or {}))


def calls():
    try:
        with open(CALLS) as fh:
            return [json.loads(line) for line in fh if line.strip()]
    except OSError:
        return []


def audits(op):
    out = []
    for line in LOGGED:
        with contextlib.suppress(ValueError):
            entry = json.loads(line)
            if isinstance(entry, dict) and entry.get("audit") and entry.get("op") == op:
                out.append(entry)
    return out


def mode(name):
    with open(MODE, "w") as fh:
        fh.write(name)


def fmode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


SUPER_ONLY = {"error": "forbidden", "detail": "Réservé au superutilisateur."}
UNAVAILABLE = {"error": "auto_unavailable", "detail": "État des nuits illisible."}
TOKEN = "sk-ant-oat01-" + "Ab3_-" * 20
DEPOT_JOURS = [{"jour": 1, "tache": "securite", "cibles": "rotation:2"}, {"jour": 2, "tache": "metier-ux", "cibles": "rotation:2"},
               {"jour": 3, "tache": "securite", "cibles": "rotation:2"}, {"jour": 4, "tache": "metier-ux", "cibles": "rotation:2"},
               {"jour": 5, "tache": "securite", "cibles": "rotation:2"}, {"jour": 6, "tache": "interface", "cibles": "lab-admin _racine"},
               {"jour": 7, "tache": "services", "cibles": "storage"}]
ROUTES = [("GET", "/auto", None), ("GET", "/auto/passages/2026-12-05-securite/journal", None),
          ("PUT", "/auto/pause", {"reason": "x"}), ("DELETE", "/auto/pause", None),
          ("PUT", "/auto/calendrier", {"jours": DEPOT_JOURS}), ("DELETE", "/auto/calendrier", None),
          ("PUT", "/auto/exclus", {"apps": []}), ("PUT", "/auto/rotation/securite", {"app": "carto-lab"}),
          ("PUT", "/auto/jetons/nuits", {"token": TOKEN}), ("PUT", "/auto/jetons/relais", {"token": TOKEN}),
          ("PUT", "/auto/jetons/autre", {"token": TOKEN}), ("POST", "/auto/demandes", {"type": "verifier"}),
          ("GET", "/auto/prompts", None), ("PUT", "/auto/prompts/securite.md", {"texte": "x"}),
          ("DELETE", "/auto/prompts/securite.md", None)]


class Base(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        shutil.rmtree(STATE, ignore_errors=True)
        os.makedirs(A, mode=0o700)
        for p in (CALLS, MODE, os.path.join(TRACE_DIR, "passages.json")):
            with contextlib.suppress(OSError):
                os.unlink(p)
        auto_module.AUTO_TIMEOUT = 30.0


# ═════════════════════════════════════════════════════════════════════════════
class T1_Acces(Base):
    def test_1_non_superutilisateur_403_partout(self):
        for method, path, body in ROUTES:
            for who, token in (("devtest", tok("devtest")), ("relais", tok("relais", "lab-relais")),
                               ("relais(lab-admin)", tok("relais"))):
                with self.subTest(f"{method} {path} par {who}"):
                    self.assertEqual(web(method, path, token=token, body=body), (403, SUPER_ONLY))
        self.assertEqual(calls(), [], "auto.sh jamais appelé pour un refus d'appelant")
        self.assertEqual(sorted(os.listdir(A)), [], "rien écrit")
        self.assertFalse(os.path.exists(os.path.join(STATE, "relais", "claude-token")))
        self.assertTrue(audits("auto_token_put"), "refus journalisés")

    def test_2_aucun_outil_mcp(self):
        _, tools = mcp(None)
        self.assertTrue(tools)
        self.assertFalse([t for t in tools if "auto" in t or "nuit" in t or "jeton" in t or "token" in t], tools)

    def test_3_sans_jeton(self):
        r = httpx.get(BASE + "/mcp/api/auto", timeout=10)
        self.assertEqual(r.status_code, 401)


# ═════════════════════════════════════════════════════════════════════════════
class T2_Etat(Base):
    def test_1_etat_vide(self):
        status, body = web("GET", "/auto")
        self.assertEqual(status, 200, body)
        self.assertEqual(list(body), ["pause", "passages", "reglages", "pause_journal", "jetons", "demande",
                                      "derniere_demande", "consommateur"])
        self.assertIsNone(body["pause"])
        self.assertEqual(body["passages"], [])
        self.assertNotIn("pause", body["reglages"])
        self.assertNotIn("pause_journal", body["reglages"])
        self.assertEqual(body["reglages"]["calendrier"]["source"], "depot")
        self.assertEqual(len(body["reglages"]["calendrier"]["jours"]), 7)
        self.assertEqual(body["pause_journal"], [])
        self.assertIsNone(body["reglages"]["planification"], "(v3, I10) relayé tel quel")
        self.assertEqual(body["reglages"]["relais"]["sources"], ["decision", "pr_nuit", "propose", "feuille"])
        self.assertEqual(body["jetons"], {"nuits": {"present": False, "depose_le": None},
                                          "relais": {"present": False, "depose_le": None}})
        self.assertIsNone(body["demande"])
        self.assertIsNone(body["derniere_demande"])
        self.assertEqual(body["consommateur"], "inconnu")
        # argv fixes, environnement d'I2, stdin fermé
        self.assertEqual([c["argv"] for c in calls()], [["etat", "--json", "14"], ["reglages", "--json"]])
        for c in calls():
            self.assertEqual(c["LAB_STATE_DIR"], STATE)
            self.assertTrue(c["stdin_tty_or_null"])
            self.assertEqual(set(c["env"]) - {"PWD", "SHLVL", "_", "OLDPWD"},
                             {"PATH", "HOME", "LANG", "LAB_LOCK_TIMEOUT", "LAB_SUPERUSER", "LAB_STATE_DIR", "LAB_WORK_DIR"})

    def test_2_etat_rempli(self):
        passages = [{"tache": "securite", "date": "2026-12-05", "phase": "relecture", "statut": "fini",
                     "session_id": "s", "debut": "a", "fin": "b", "pr": ["https://github.com/x/y/pull/1"],
                     "detail": "", "passage": "2026-12-05-securite"}]
        with open(os.path.join(TRACE_DIR, "passages.json"), "w") as fh:
            json.dump(passages, fh)
        with open(os.path.join(A, "pause"), "w") as fh:
            json.dump({"by": "zzroot", "at": "2026-12-06T10:00:00+01:00", "reason": "vacances"}, fh)
        with open(os.path.join(A, "pause.journal"), "w") as fh:
            fh.write("[d] ‖ nuits en pause (par zzroot le …) : rien lancé\n")
        with open(os.path.join(A, "claude-token"), "w") as fh:
            fh.write("x\n")
        with open(os.path.join(A, "demande.en-cours.json"), "w") as fh:
            json.dump({"id": "ab", "type": "verifier", "tache": None, "by": "zzroot", "at": "t"}, fh)
        resultat = {"id": "aa", "type": "verifier", "tache": None, "by": "zzroot", "at": "t", "debut": "d",
                    "fin": "f", "code": 0, "sortie": "ok", "champ_futur": 1}
        with open(os.path.join(A, "demande-resultat.json"), "w") as fh:
            json.dump(resultat, fh)
        plan = {"lancer": "0 0 * * *", "rattraper": "10 5 * * *", "fin": "05:00", "fin_rattrapage": "08:00",
                "duree_manuelle_min": 300, "unite_demande": True, "at": "2026-12-06T10:00:00+01:00"}
        with open(os.path.join(A, "planification.json"), "w") as fh:
            json.dump(plan, fh)
        ancien = dict(passages[0], passage="2026-12-04-securite", date="2026-12-04")
        passages.append(dict(ancien))
        passages[0]["issues"] = ["https://github.com/x/sso-lab/issues/9"]
        with open(os.path.join(TRACE_DIR, "passages.json"), "w") as fh:
            json.dump(passages, fh)
        status, body = web("GET", "/auto")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["reglages"]["planification"], plan, "(v3, I10) tel quel")
        self.assertEqual(body["passages"][0], passages[0], "(v3, I8) issues rendu tel quel")
        self.assertEqual(body["passages"][1], dict(ancien, issues=[]), "(v3, I8) issues absent ⇒ []")
        passages = [passages[0], dict(ancien, issues=[])]
        self.assertEqual(body["passages"], passages)
        self.assertEqual(body["pause"], {"by": "zzroot", "at": "2026-12-06T10:00:00+01:00", "reason": "vacances"})
        self.assertEqual(body["pause_journal"], ["[d] ‖ nuits en pause (par zzroot le …) : rien lancé"])
        self.assertTrue(body["jetons"]["nuits"]["present"])
        self.assertRegex(body["jetons"]["nuits"]["depose_le"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")
        self.assertFalse(body["jetons"]["relais"]["present"])
        self.assertEqual(body["demande"], {"id": "ab", "type": "verifier", "tache": None, "by": "zzroot", "at": "t",
                                           "etat": "en_cours"})
        self.assertEqual(body["derniere_demande"], resultat, "tel quel")
        with open(os.path.join(A, "demande.json"), "w") as fh:
            json.dump({"id": "cd", "type": "lancer", "tache": "securite", "by": "zzroot", "at": "t"}, fh)
        self.assertEqual(web("GET", "/auto")[1]["demande"]["etat"], "en_attente")

    def test_3_auto_sh_en_erreur(self):
        for m in ("erreur", "bavard"):
            with self.subTest(m):
                mode(m)
                self.assertEqual(web("GET", "/auto"), (503, UNAVAILABLE))
        os.unlink(MODE)
        os.rename(AUTO_SH, AUTO_SH + ".absent")
        try:
            self.assertEqual(web("GET", "/auto"), (503, UNAVAILABLE))
        finally:
            os.rename(AUTO_SH + ".absent", AUTO_SH)
        self.assertFalse([l for l in LOGGED if "FUITE" in l], "le stderr d'auto.sh n'est pas journalisé")

    def test_4_delai(self):
        auto_module.AUTO_TIMEOUT = 1.0
        mode("lent")
        t0 = time.time()
        self.assertEqual(web("GET", "/auto"), (503, UNAVAILABLE))
        self.assertLess(time.time() - t0, 4)


# ═════════════════════════════════════════════════════════════════════════════
class T3_Journal(Base):
    def setUp(self):
        super().setUp()
        run = os.path.join(A, "runs", "2026-12-05-securite")
        os.makedirs(run)
        with open(os.path.join(run, "journal.txt"), "w") as fh:
            fh.write("".join(f"ligne {i}\n" for i in range(10)))

    def test_1_journal(self):
        status, body = web("GET", "/auto/passages/2026-12-05-securite/journal?n=3")
        self.assertEqual((status, body), (200, {"passage": "2026-12-05-securite",
                                                "lignes": ["ligne 7", "ligne 8", "ligne 9"], "tronque": True}))
        self.assertEqual(calls()[-1]["argv"], ["journal", "2026-12-05-securite", "3"])
        self.assertEqual(web("GET", "/auto/passages/2026-12-05-securite/journal")[1]["tronque"], False)
        self.assertEqual(calls()[-1]["argv"], ["journal", "2026-12-05-securite"])

    def test_2_passage_invalide_ou_inconnu(self):
        nf = (404, {"error": "not_found", "detail": "Passage inconnu."})
        r = httpx.get(BASE + "/mcp/api/auto/passages/..%2F..%2Fetc/journal", timeout=10,
                      headers={"Authorization": f"Bearer {tok('zzroot')}"})
        self.assertEqual(r.status_code, 404, "hors route")
        for bad in ("2026-12-05-Securite", "2026-12-05-a.b", "2026-12-05-a%20b", "x", "2026-12-05--a", "2026-12-05-" + "a" * 42):
            with self.subTest(bad):
                self.assertEqual(web("GET", f"/auto/passages/{bad}/journal"), nf)
        self.assertEqual(calls(), [], "un passage mal formé n'atteint pas auto.sh")
        self.assertEqual(web("GET", "/auto/passages/2026-12-04-securite/journal"), nf)
        self.assertEqual(len(calls()), 1)

    def test_3_n_invalide(self):
        for n in ("0", "2001", "-1", "abc", "1e3", ""):
            with self.subTest(n):
                status, body = web("GET", f"/auto/passages/2026-12-05-securite/journal?n={n}")
                self.assertEqual((status, body["error"], body["field"]), (400, "invalid", "n"))
        self.assertEqual(calls(), [])


# ═════════════════════════════════════════════════════════════════════════════
class T4_Pause(Base):
    def test_1_poser_lever(self):
        status, body = web("PUT", "/auto/pause", body={"reason": "vacances\x07 de\nNoël"})
        self.assertEqual(status, 200, body)
        p = body["pause"]
        self.assertEqual((p["by"], p["reason"]), ("zzroot", "vacances  de Noël"))
        self.assertRegex(p["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")
        path = os.path.join(A, "pause")
        self.assertEqual(fmode(path), 0o600)
        with open(path) as fh:
            self.assertEqual(json.load(fh), p)
        self.assertEqual([f for f in os.listdir(A) if f.endswith(".tmp")], [])
        # déjà en pause : la pause d'origine, inchangée
        self.assertEqual(web("PUT", "/auto/pause", body={"reason": "autre"}), (200, {"pause": p}))
        self.assertEqual(web("GET", "/auto")[1]["pause"], p)
        self.assertEqual(web("DELETE", "/auto/pause"), (200, {"pause": None}))
        self.assertFalse(os.path.exists(path))
        self.assertEqual(web("DELETE", "/auto/pause"), (200, {"pause": None}), "idempotent")
        self.assertEqual(web("PUT", "/auto/pause")[1]["pause"]["reason"], "", "corps facultatif")

    def test_2_reason_invalide(self):
        for reason in ("x" * 201, 12, ["a"], {"a": 1}):
            with self.subTest(str(reason)[:10]):
                status, body = web("PUT", "/auto/pause", body={"reason": reason})
                self.assertEqual((status, body["error"], body["field"]), (400, "invalid", "reason"))
        self.assertFalse(os.path.exists(os.path.join(A, "pause")))

    def test_3_pause_illisible(self):
        with open(os.path.join(A, "pause"), "w") as fh:
            fh.write("pas du json")
        p = web("GET", "/auto")[1]["pause"]
        self.assertEqual((p["by"], p["reason"]), ("", ""))
        self.assertTrue(p["at"])


# ═════════════════════════════════════════════════════════════════════════════
class T5_Reglages(Base):
    def test_1_calendrier(self):
        jours = [dict(j) for j in DEPOT_JOURS]
        jours[6] = {"jour": 7, "tache": None, "cibles": None}
        status, body = web("PUT", "/auto/calendrier", body={"jours": jours})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["calendrier"]["source"], "reglage")
        self.assertIn("pause_journal", body, "<reglages> d'I2 tel quel")
        c = calls()[-1]
        self.assertEqual(c["argv"][:2], ["calendrier", "ecrire"])
        self.assertEqual(len(c["argv"]), 3)
        self.assertEqual((c["input_mode"], c["input_dir"]), ("0o600", A))
        self.assertEqual(c["input"]["jours"], jours)
        self.assertEqual(c["input"]["by"], "zzroot")
        self.assertRegex(c["input"]["at"], r"^\d{4}-\d\d-\d\dT")
        self.assertEqual(sorted(os.listdir(A)), ["calendrier.conf"], "fichier d'entrée supprimé")
        status, body = web("DELETE", "/auto/calendrier")
        self.assertEqual((status, body["calendrier"]["source"]), (200, "depot"))
        self.assertEqual(calls()[-1]["argv"], ["calendrier", "depot"])

    def test_2_calendrier_refuse_par_auto_sh(self):
        jours = [dict(j) for j in DEPOT_JOURS]
        jours[0]["tache"] = "inconnue"
        self.assertEqual(web("PUT", "/auto/calendrier", body={"jours": jours}),
                         (400, {"error": "invalid", "detail": "jour 1 : tâche inconnue « inconnue »", "field": "jours"}))
        self.assertEqual(os.listdir(A), [], "rien écrit, fichier d'entrée supprimé")

    def test_3_calendrier_mal_forme(self):
        for jours in (None, [], DEPOT_JOURS[:6], DEPOT_JOURS + DEPOT_JOURS[:1], ["x"] * 7,
                      [dict(j, autre=1) for j in DEPOT_JOURS], [dict(j, tache=["a"]) for j in DEPOT_JOURS],
                      [dict(j, jour=True) for j in DEPOT_JOURS]):
            with self.subTest(str(jours)[:30]):
                status, body = web("PUT", "/auto/calendrier", body={"jours": jours})
                self.assertEqual((status, body["error"], body["field"]), (400, "invalid", "jours"))
        self.assertEqual(calls(), [])

    def test_4_exclus(self):
        status, body = web("PUT", "/auto/exclus", body={"apps": ["carto-lab"]})
        self.assertEqual((status, body["exclus"]), (200, ["carto-lab"]), body)
        c = calls()[-1]
        self.assertEqual((c["argv"][:2], c["input"], c["input_mode"]), (["exclus", "ecrire"], {"apps": ["carto-lab"]}, "0o600"))
        self.assertEqual(web("PUT", "/auto/exclus", body={"apps": ["nimporte"]}),
                         (400, {"error": "invalid", "detail": "app inconnue : nimporte", "field": "apps"}))
        n = len(calls())
        for apps in (None, "carto-lab", [1], ["../x"], ["A"]):
            with self.subTest(str(apps)):
                status, body = web("PUT", "/auto/exclus", body={"apps": apps})
                self.assertEqual((status, body["field"]), (400, "apps"))
        self.assertEqual(len(calls()), n)

    def test_5_rotation(self):
        status, body = web("PUT", "/auto/rotation/securite", body={"app": "code-route"})
        self.assertEqual(status, 200, body)
        self.assertEqual(calls()[-1]["argv"], ["rotation", "securite", "code-route", "--json"])
        rot = {r["tache"]: r for r in body["rotations"]}
        self.assertEqual(rot["securite"]["position"], 2)
        web("PUT", "/auto/exclus", body={"apps": ["carto-lab"]})
        self.assertEqual(web("PUT", "/auto/rotation/securite", body={"app": "carto-lab"}),
                         (400, {"error": "invalid", "detail": "app exclue", "field": "app"}))
        # tâche hors rotation : 400 field tache, SANS appel d'écriture d'auto.sh
        for tache in ("interface", "inconnue", "Securite", "a" * 50):
            with self.subTest(tache):
                n = len(calls())
                status, body = web("PUT", f"/auto/rotation/{tache}", body={"app": "code-route"})
                self.assertEqual((status, body["error"], body["field"]), (400, "invalid", "tache"))
                self.assertEqual([c["argv"][0] for c in calls()[n:]], ["reglages"])
        for app in (None, "../x", 3):
            with self.subTest(str(app)):
                status, body = web("PUT", "/auto/rotation/securite", body={"app": app})
                self.assertEqual((status, body["field"]), (400, "app"))
        self.assertFalse([c for c in calls() if c["argv"][0] == "rotation" and c["argv"][2] not in ("code-route", "carto-lab")])

    def test_6_ecriture_en_erreur(self):
        mode("erreur")
        status, body = web("PUT", "/auto/calendrier", body={"jours": DEPOT_JOURS})
        self.assertEqual((status, body["error"]), (503, "auto_unavailable"))
        self.assertNotIn("/", body["detail"])
        self.assertNotIn("FUITE", json.dumps(body))
        self.assertEqual([f for f in os.listdir(A) if f.startswith(".entree")], [], "entrée supprimée")
        self.assertEqual(web("DELETE", "/auto/calendrier")[0], 503)


# ═════════════════════════════════════════════════════════════════════════════
class T6_Jetons(Base):
    def test_1_deposer(self):
        before = len(audits("auto_token_put"))
        for cible, path in (("nuits", os.path.join(A, "claude-token")),
                            ("relais", os.path.join(STATE, "relais", "claude-token"))):
            with self.subTest(cible):
                status, body = web("PUT", f"/auto/jetons/{cible}", body={"token": f"  {TOKEN}\n"})
                self.assertEqual(status, 200, body)
                self.assertEqual(list(body), ["cible", "present", "depose_le"])
                self.assertEqual((body["cible"], body["present"]), (cible, True))
                with open(path) as fh:
                    self.assertEqual(fh.read(), TOKEN + "\n")
                self.assertEqual(fmode(path), 0o600)
                self.assertEqual([f for f in os.listdir(os.path.dirname(path)) if f.endswith(".tmp")], [])
                self.assertTrue(web("GET", "/auto")[1]["jetons"][cible]["present"])
        self.assertFalse([l for l in LOGGED if TOKEN in l or "Ab3_-Ab3_" in l], "jamais journalisé")
        self.assertFalse([c for c in calls() if TOKEN in json.dumps(c)], "jamais en argument")
        new = audits("auto_token_put")[before:]
        self.assertEqual([(a["user"], a["result"]) for a in new], [("zzroot", "ok")] * 2)

    def test_2_jeton_invalide(self):
        expected = (400, {"error": "invalid", "detail": "Jeton Claude attendu (claude setup-token).", "field": "token"})
        for bad in ("sk-ant-oat01-court", "ghp_" + "a" * 40, "sk-ant-OAT01-" + "a" * 30, TOKEN + " x", "",
                    None, 42, ["x"], "sk-ant-oat01-" + "a" * 401, "sk-ant-oat01-" + "a" * 30 + "\n" + "b"):
            with self.subTest(str(bad)[:20]):
                self.assertEqual(web("PUT", "/auto/jetons/nuits", body={"token": bad}), expected)
        self.assertEqual(web("PUT", "/auto/jetons/nuits", raw=b"{pas du json " + TOKEN.encode()),
                         (400, {"error": "invalid", "detail": "Corps JSON illisible."}))
        self.assertFalse(os.path.exists(os.path.join(A, "claude-token")))
        self.assertFalse([l for l in LOGGED if "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" in l or "Ab3_-Ab3_" in l])

    def test_3_cible_inconnue(self):
        for cible in ("autre", "github", "NUITS", "nuits.bak"):
            with self.subTest(cible):
                status, body = web("PUT", f"/auto/jetons/{cible}", body={"token": TOKEN})
                self.assertEqual((status, body["error"]), (404, "not_found"))
        self.assertEqual(os.listdir(A), [])


# ═════════════════════════════════════════════════════════════════════════════
class T8_Prompts(Base):
    """(v3) I5 « routes ajoutées », I7 consommée."""

    def test_1_lire(self):
        status, body = web("GET", "/auto/prompts")
        self.assertEqual(status, 200, body)
        self.assertEqual(list(body), ["marqueurs", "prompts"])
        self.assertEqual([p["nom"] for p in body["prompts"]], ["_commun.md", "securite.md", "relais-commun.md"])
        self.assertEqual(calls()[-1]["argv"], ["prompts", "--json"])
        mode("erreur")
        self.assertEqual(web("GET", "/auto/prompts"), (503, UNAVAILABLE))

    def test_2_ecrire_et_revenir(self):
        texte = "Relis {{cibles}} — fin {{fin}} ✓\n" * 3
        status, body = web("PUT", "/auto/prompts/securite.md", body={"texte": texte})
        self.assertEqual(status, 200, body)
        p = {x["nom"]: x for x in body["prompts"]}["securite.md"]
        self.assertEqual((p["origine"], p["texte"], p["par"]), ("reglage", texte, "zzroot"))
        c = calls()[-1]
        self.assertEqual((c["argv"][:2], len(c["argv"]), c["input_mode"], c["input_dir"]),
                         (["prompts", "ecrire"], 3, "0o600", A))
        self.assertEqual((c["input"]["nom"], c["input"]["texte"], c["input"]["by"]), ("securite.md", texte, "zzroot"))
        self.assertRegex(c["input"]["at"], r"^\d{4}-\d\d-\d\dT")
        self.assertEqual([f for f in os.listdir(A) if f.startswith(".entree")], [])
        status, body = web("DELETE", "/auto/prompts/securite.md")
        self.assertEqual(status, 200, body)
        self.assertEqual({x["nom"]: x for x in body["prompts"]}["securite.md"]["origine"], "depot")
        self.assertEqual(calls()[-1]["argv"], ["prompts", "depot", "securite.md"])
        # un texte long (60 000 caractères non ASCII) passe le corps de la route
        long = "é" * 59_000 + " {{tache}}"
        self.assertEqual(web("PUT", "/auto/prompts/_commun.md", body={"texte": long})[0], 200)

    def test_3_nom_invalide_ou_inconnu(self):
        nf = (404, {"error": "not_found", "detail": "Prompt inconnu."})
        for nom in ("securite", "Securite.md", "-x.md", "a" * 42 + ".md", "x.md.bak", "x%20y.md", ".md"):
            for method, body in (("PUT", {"texte": "x"}), ("DELETE", None)):
                with self.subTest(f"{method} {nom}"):
                    self.assertEqual(web(method, f"/auto/prompts/{nom}", body=body), nf)
        self.assertEqual(calls(), [], "un nom mal formé n'atteint pas auto.sh")
        self.assertEqual(web("PUT", "/auto/prompts/nouvelle.md", body={"texte": "x"}), nf, "« prompt inconnu » ⇒ 404")
        self.assertEqual(web("DELETE", "/auto/prompts/nouvelle.md"), nf)
        self.assertEqual(len(calls()), 2)

    def test_4_texte_refuse(self):
        self.assertEqual(web("PUT", "/auto/prompts/securite.md", body={"texte": "Voir {{app}}"}),
                         (400, {"error": "invalid", "detail": "marqueur inconnu : {{app}}", "field": "texte"}))
        self.assertEqual(web("PUT", "/auto/prompts/securite.md", body={"texte": "  "}),
                         (400, {"error": "invalid", "detail": "texte vide", "field": "texte"}))
        self.assertFalse(os.path.exists(os.path.join(A, "prompts", "securite.md")))
        n = len(calls())
        for texte in (None, 3, ["x"], {"a": 1}, "x" * 200_001):
            with self.subTest(str(texte)[:10]):
                status, body = web("PUT", "/auto/prompts/securite.md", body={"texte": texte})
                self.assertEqual((status, body["error"], body["field"]), (400, "invalid", "texte"))
        self.assertEqual(len(calls()), n, "forme refusée sans appel")

    def test_5_ecriture_en_erreur(self):
        mode("erreur")
        for method, body in (("PUT", {"texte": "x"}), ("DELETE", None)):
            with self.subTest(method):
                status, out = web(method, "/auto/prompts/securite.md", body=body)
                self.assertEqual((status, out["error"]), (503, "auto_unavailable"))
                self.assertNotIn("FUITE", json.dumps(out))
        self.assertEqual([f for f in os.listdir(A) if f.startswith(".entree")], [])


# ═════════════════════════════════════════════════════════════════════════════
class T7_Demandes(Base):
    def test_1_deposer(self):
        status, body = web("POST", "/auto/demandes", body={"type": "lancer", "tache": "securite"})
        self.assertEqual(status, 202, body)
        d = body["demande"]
        self.assertEqual(list(d), ["id", "type", "tache", "by", "at", "etat"])
        self.assertRegex(d["id"], r"^[0-9a-f]{32}$")
        self.assertEqual((d["type"], d["tache"], d["by"], d["etat"]), ("lancer", "securite", "zzroot", "en_attente"))
        path = os.path.join(A, "demande.json")
        self.assertEqual(fmode(path), 0o600)
        with open(path) as fh:
            self.assertEqual(json.load(fh), {k: d[k] for k in ("id", "type", "tache", "by", "at")})
        self.assertEqual(web("GET", "/auto")[1]["demande"], d)
        busy = (409, {"error": "demande_en_cours", "detail": "Une demande est déjà en attente ou en cours."})
        self.assertEqual(web("POST", "/auto/demandes", body={"type": "verifier"}), busy)
        os.rename(path, os.path.join(A, "demande.en-cours.json"))
        self.assertEqual(web("POST", "/auto/demandes", body={"type": "verifier"}), busy)
        os.unlink(os.path.join(A, "demande.en-cours.json"))
        for t in ("rattraper", "verifier", "verifier-relais"):
            with self.subTest(t):
                status, body = web("POST", "/auto/demandes", body={"type": t})
                self.assertEqual((status, body["demande"]["tache"]), (202, None))
                os.unlink(path)
        status, body = web("POST", "/auto/demandes", body={"type": "lancer", "tache": None})
        self.assertEqual((status, body["demande"]["tache"]), (202, None))

    def test_2_pause(self):
        web("PUT", "/auto/pause")
        for t in ("lancer", "rattraper"):
            with self.subTest(t):
                self.assertEqual(web("POST", "/auto/demandes", body={"type": t}),
                                 (409, {"error": "paused", "detail": "Les nuits sont en pause."}))
        self.assertFalse(os.path.exists(os.path.join(A, "demande.json")))
        self.assertEqual(web("POST", "/auto/demandes", body={"type": "verifier"})[0], 202, "verifier passe")

    def test_3_refus(self):
        for body, field in (({}, "type"), ({"type": "autre"}, "type"), ({"type": ["lancer"]}, "type"),
                            ({"type": "verifier", "tache": "securite"}, "tache"),
                            ({"type": "rattraper", "tache": "securite"}, "tache"),
                            ({"type": "lancer", "tache": "inconnue"}, "tache"),
                            ({"type": "lancer", "tache": "../x"}, "tache"),
                            ({"type": "lancer", "tache": 3}, "tache")):
            with self.subTest(json.dumps(body)):
                status, out = web("POST", "/auto/demandes", body=body)
                self.assertEqual((status, out["error"], out["field"]), (400, "invalid", field))
        self.assertEqual(os.listdir(A), [])

    def test_4_course(self):
        """Dix POST simultanés : une seule demande déposée."""
        results = []

        def one():
            results.append(web("POST", "/auto/demandes", body={"type": "verifier"})[0])
        threads = [threading.Thread(target=one) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), [202] + [409] * 9)


if __name__ == "__main__":
    unittest.main(verbosity=2)
