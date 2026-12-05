"""Chantier « relais » (contrat v1 : I1, I2, I3, I4, I4bis, I5) — essais du moteur.

Aucun Docker, aucun réseau, aucune pièce du lab : le moteur livré (labmcp/, monté depuis le dossier de
travail) contre une racine FACTICE créée dans /tmp. Lancement : `bash lab-mcp/tests/relais/run.sh`
(conteneur jetable de l'image du moteur, `--network none`).

Ce qui est réel : labmcp/ en entier (les deux entrées, l'authentification — seule la clé de vérification
est une clé de test, comme harness.py —, la file de jobs, la veille des essais), `scripts/lab-lock.sh` et
`scripts/lib/{registry,lock}.sh` du dépôt.
Ce qui est remplacé : Docker (aucun conteneur n'est lancé : `WorkspaceManager._docker`, `_launch` et
`_wait_ready` sont des doubles qui notent ce qui aurait été lancé), oauth-hub et GitHub (doubles en
mémoire qui rendent un jeton PAR TITULAIRE du jeton Keycloak), `scripts/work-clone.sh`,
`app-status.sh`, `app-logs.sh`, `app-env.sh` (doubles qui notent leurs arguments) et
`scripts/app-preview.sh` (le double de tests/preview/). Les refus de `work-clone.sh` et
`app-preview.sh` RÉELS (délégation, suspension) sont éprouvés par scripts/tests/preview/run.sh, §11.
"""
import asyncio
import base64
import contextlib
import dataclasses
import json
import logging
import os
import secrets
import shutil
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

# ── racine factice ───────────────────────────────────────────────────────────
ROOT = "/tmp/zz-relais-root"
shutil.rmtree(ROOT, ignore_errors=True)
os.makedirs(os.path.join(ROOT, "scripts", "lib"))
os.makedirs(os.path.join(ROOT, ".trace"))
for rel in ("lab-lock.sh", "lib/registry.sh", "lib/lock.sh"):                 # les VRAIS
    shutil.copy(os.path.join(REAL_SCRIPTS, rel), os.path.join(ROOT, "scripts", rel))
shutil.copy("/tests/preview/scripts/app-preview.sh", os.path.join(ROOT, "scripts", "app-preview.sh"))
TRACE = os.path.join(ROOT, ".trace", "scripts.log")
STATE = os.path.join(ROOT, ".lab-state")
WORK = os.path.join(ROOT, "work")
SUSPEND = os.path.join(STATE, "relais", "suspendu")
ETAT = os.path.join(STATE, "relais", "etat.json")
DELEG = os.path.join(ROOT, ".delegations")

DOUBLE = r'''#!/usr/bin/env bash
# double de test : note ses arguments, rend une sortie minimale de la forme du vrai
printf '%s\n' "$(printf '%s\t' "$(basename "$0")" "$@")" >> "__TRACE__"
case "$(basename "$0")" in
  work-clone.sh) mkdir -p "$LAB_WORK_DIR/$1/$2/.git"; echo "$LAB_WORK_DIR/$1/$2" ;;
  app-status.sh) echo '{"services": [{"service": "backend", "state": "running"}], "sha": "0123456789abcdef0123456789abcdef01234567", "at": "2026-12-05T10:00:00+01:00", "tests": {"backend": "ok", "cloisonnement": "ok"}}' ;;
  app-logs.sh)   echo "ligne de journal" ;;
  app-env.sh)    printf 'DEBUG=True\nDB_PASSWORD=******** #géré\n' ;;
esac
'''.replace("__TRACE__", TRACE)
for name in ("work-clone.sh", "app-status.sh", "app-logs.sh", "app-env.sh"):
    with open(os.path.join(ROOT, "scripts", name), "w") as fh:
        fh.write(DOUBLE)

#        projet        propriétaire    à la racine (service du cadriciel) ?
APPS = [("zzdel", "devtest", False), ("zzdel2", "devtest", False), ("zzother", "devother", False),
        ("zzmine", "devhuman", False), ("zzcadre", None, True)]
with open(os.path.join(ROOT, ".devs"), "w") as fh:
    fh.write("devtest\ndevother\ndevhuman\nrelais\nzzroot\n")
with open(os.path.join(ROOT, ".ports"), "w") as fh:
    fh.write("".join(f"{app}:18100:14100\n" for app, _, _ in APPS))
with open(os.path.join(ROOT, ".owners"), "w") as fh:
    fh.write("".join(f"{app}:{owner}\n" for app, owner, _ in APPS if owner))
for app, owner, at_root in APPS:
    folder = os.path.join(ROOT, app) if at_root else os.path.join(ROOT, "deploiement", app)
    os.makedirs(folder)
    with open(os.path.join(folder, "docker-compose.yml"), "w") as fh:
        fh.write("services: {}\n")
os.environ.update(LAB_ROOT=ROOT, DOMAIN=DOMAIN, LAB_SUPERUSER="zzroot", LAB_STATE_DIR=STATE, LAB_WORK_DIR=WORK,
                  OAUTH_HUB_INTERNAL_URL="http://127.0.0.1:9", GITHUB_API_URL="http://127.0.0.1:9",
                  LAB_MCP_JOB_LOCK_TIMEOUT="3", LAB_MCP_QUICK_LOCK_TIMEOUT="2")
os.environ.pop("LAB_RELAIS_UIDS", None)      # défaut du contrat : « relais »

sys.path.insert(0, "/tests")
from labmcp import auth, config, engine as engine_module  # noqa: E402
from labmcp.access import digest  # noqa: E402
from labmcp.engine import Engine  # noqa: E402
from labmcp.errors import LabError  # noqa: E402
from labmcp.registry import Registry  # noqa: E402
from labmcp.server import build  # noqa: E402
from labmcp.workspaces import AGENT_ACTIVITY, CLOCK_SLACK, Workspace  # noqa: E402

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
logging.getLogger().setLevel(logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)

CFG = config.load()
APP = build(CFG)
ENGINE: Engine = APP.engine


# ── doubles : oauth-hub, GitHub, Docker ──────────────────────────────────────
def _username(token: str) -> str:
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))["preferred_username"]


HUB_CALLS: list[str] = []


async def _github_token(token_kc, need_repo_scope=False):
    who = _username(token_kc)
    HUB_CALLS.append(who)
    return f"gho_JETON_DE_{who}"


ENGINE.hub.github_token = _github_token


class _FakeGithub:
    def __init__(self, _api, token):
        self.token = token

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def user(self):
        who = self.token.replace("gho_JETON_DE_", "")
        return {"name": f"Nom de {who}", "login": f"gh-{who}", "id": 42}


engine_module.Github = _FakeGithub
LAUNCHED: list[dict] = []


async def _docker(*args, env=None, timeout=60):
    return 0, "", ""


async def _launch(owner, labels, mounts, env):
    LAUNCHED.append({"owner": owner, "labels": list(labels), "mounts": list(mounts), "env": dict(env)})


async def _ready(*a, **k):
    return True


ENGINE.ws._docker = _docker
ENGINE.ws._launch = _launch
ENGINE.ws._wait_ready = _ready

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


# ── outils ───────────────────────────────────────────────────────────────────
def tok(uid, azp="lab-admin", **over):
    return client.mint(uid, DOMAIN, azp, **over)


def web(method, path, uid="devtest", token=None, body=None):
    token = token or tok(uid)
    r = httpx.request(method, BASE + "/mcp/api" + path, timeout=60, json=body,
                      headers={"Authorization": f"Bearer {token}"})
    return r.status_code, r.json()


def mcp(tool, args=None, uid="devtest", token=None, azp="lab-mcp"):
    return asyncio.run(client.mcp_call(BASE, token or tok(uid, azp), tool, args or {}))


def on_loop(coro):
    return asyncio.run_coroutine_threadsafe(coro, LOOP).result(60)


def wait_job(job_id, uid):
    for _ in range(600):
        status, job = web("GET", f"/jobs/{job_id}?tail=200", uid)
        assert status == 200, job
        if job["terminal"]:
            return job
        time.sleep(0.1)
    raise AssertionError("job jamais terminé")


def trace():
    try:
        with open(TRACE) as fh:
            return [line.rstrip("\n").rstrip("\t").split("\t") for line in fh if line.strip()]
    except OSError:
        return []


def preview_calls():
    try:
        with open(os.path.join(ROOT, ".trace", "preview-calls.log")) as fh:
            return [json.loads(line)["argv"] for line in fh if line.strip()]
    except OSError:
        return []


def ws_token(uid, app):
    """Jeton d'espace injecté pour (uid, app) sans conteneur (comme test_preview.py)."""
    token = "labws_" + secrets.token_urlsafe(32)
    ENGINE.ws._ws[uid] = Workspace(uid=uid, app=app, token_hash=digest(token), opened_by=uid, with_github=False)
    return token


def delegate(app="zzdel", uid="relais"):
    status, body = web("PUT", f"/delegations/{app}/{uid}", "zzroot")
    assert status == 200, body
    return body


def audits(op):
    out = []
    for line in LOGGED:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("audit") and entry.get("op") == op:
            out.append(entry)
    return out


NOT_FOUND = "Le projet « {} » est inconnu ou ne vous appartient pas."
WS_FORBIDDEN = ("Un jeton d'espace de travail ne permet que d'agir sur le projet ouvert "
                "(état, journaux, variables, base, déploiement, tests, adresse d'essai).")
REVOKED = "Jeton d'espace de travail inconnu ou révoqué (espace fermé ?)."
SUPER_ONLY = {"error": "forbidden", "detail": "Réservé au superutilisateur."}


class Base(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        for _ in range(300):
            if not [j for j in ENGINE.jobs._jobs.values() if j.state in ("queued", "running")]:
                break
            time.sleep(0.1)
        for path in (DELEG, SUSPEND, ETAT, TRACE, os.path.join(ROOT, ".trace", "preview-calls.log")):
            with contextlib.suppress(OSError):
                os.unlink(path)
        shutil.rmtree(os.path.join(STATE, "preview"), ignore_errors=True)
        shutil.rmtree(WORK, ignore_errors=True)
        ENGINE.ws._ws.clear()
        LAUNCHED.clear()
        HUB_CALLS.clear()


# ═════════════════════════════════════════════════════════════════════════════
class T1_ClientRelais(Base):
    """I1 — client `lab-relais`."""

    def test_1_accepte_aux_deux_entrees(self):
        status, me = web("GET", "/me", token=tok("relais", "lab-relais"))
        self.assertEqual(status, 200, me)
        self.assertEqual((me["uid"], me["is_superuser"], me["initialized"]), ("relais", False, True))
        status, me = mcp("whoami", token=tok("relais", "lab-relais"))
        self.assertEqual((status, me["uid"], me["is_superuser"]), (200, "relais", False))

    def test_2_autre_uid_refuse(self):
        """Un dev inscrit (devtest), même superutilisateur (zzroot), avec un jeton `lab-relais` : 403, aux deux entrées."""
        expected = {"error": "forbidden", "detail": "Le client 'lab-relais' est réservé au compte du relais."}
        for uid in ("devtest", "zzroot"):
            self.assertEqual(web("GET", "/me", token=tok(uid, "lab-relais")), (403, expected))
            self.assertEqual(mcp("whoami", token=tok(uid, "lab-relais")), (403, expected))

    def test_3_relais_non_inscrit_refuse(self):
        with open(os.path.join(ROOT, ".devs"), "w") as fh:
            fh.write("devtest\ndevother\ndevhuman\nzzroot\n")
        try:
            status, body = web("GET", "/me", token=tok("relais", "lab-relais"))
            self.assertEqual((status, body["error"]), (403, "forbidden"))
            self.assertEqual(body["detail"], "Le client 'lab-relais' est réservé au compte du relais.")
        finally:
            with open(os.path.join(ROOT, ".devs"), "w") as fh:
                fh.write("devtest\ndevother\ndevhuman\nrelais\nzzroot\n")

    def test_4_jamais_superutilisateur(self):
        """Même si un uid de LAB_RELAIS_UIDS était le superutilisateur, il n'en sort qu'un dev ordinaire."""
        authn = auth.Authenticator(dataclasses.replace(CFG, relais_uids=("relais", "zzroot")), Registry(ROOT),
                                   lambda _t: None)
        for entrance in ("web", "mcp"):
            c = authn.authenticate("Bearer " + tok("zzroot", "lab-relais"), entrance)
            self.assertEqual((c.uid, c.is_superuser, c.initialized), ("zzroot", False, True))
            self.assertTrue(c.token)

    def test_5_autres_clients_inchanges(self):
        self.assertEqual(web("GET", "/me", token=tok("devtest", "lab-mcp"))[0], 403)
        self.assertEqual(web("GET", "/me", token=tok("devtest", "admin-cli"))[0], 403)
        self.assertEqual(web("GET", "/me", token=tok("relais", "lab-admin"))[0], 200)
        self.assertEqual(mcp("whoami", token=tok("devtest", "lab-mcp"))[0], 200)
        self.assertEqual(mcp("whoami", token=tok("devtest", "lab-admin"))[0], 403)
        self.assertEqual(web("GET", "/me", token=tok("relais", "lab-relais", typ="ID"))[0], 401)

    def test_6_configuration(self):
        self.assertEqual(CFG.relais_uids, ("relais",))
        self.assertEqual(config._relais_uids(" relais , Bad!, essai, relais, bot2 ,"), ("relais", "bot2"))
        self.assertEqual(config._relais_uids(""), ())


# ═════════════════════════════════════════════════════════════════════════════
class T2_Delegations(Base):
    """I2 — registre et routes d'administration."""

    def test_1_put_get_delete(self):
        self.assertEqual(web("GET", "/delegations", "zzroot"), (200, {"delegations": [], "suspended": None}))
        self.assertEqual(web("PUT", "/delegations/zzdel/relais", "zzroot"),
                         (200, {"app": "zzdel", "delegate": "relais", "created": True}))
        self.assertEqual(web("PUT", "/delegations/zzdel/relais", "zzroot"),
                         (200, {"app": "zzdel", "delegate": "relais", "created": False}))
        delegate("zzother", "devhuman")
        delegate("zzdel", "devhuman")
        self.assertEqual(web("GET", "/delegations", "zzroot"), (200, {"delegations": [
            {"app": "zzdel", "delegate": "devhuman", "owner": "devtest"},
            {"app": "zzdel", "delegate": "relais", "owner": "devtest"},
            {"app": "zzother", "delegate": "devhuman", "owner": "devother"}], "suspended": None}))
        with open(DELEG) as fh:
            lines = [ln for ln in fh.read().splitlines() if not ln.startswith("#")]
        self.assertEqual(lines, ["zzdel:relais", "zzother:devhuman", "zzdel:devhuman"])
        self.assertEqual(oct(os.stat(DELEG).st_mode & 0o777), "0o644")
        self.assertFalse([f for f in os.listdir(ROOT) if f.startswith(".delegations.")], "fichier temporaire laissé")
        self.assertEqual(web("DELETE", "/delegations/zzdel/relais", "zzroot"),
                         (200, {"app": "zzdel", "delegate": "relais", "removed": True, "workspace_closed": False}))
        self.assertEqual(web("DELETE", "/delegations/zzdel/relais", "zzroot"),
                         (200, {"app": "zzdel", "delegate": "relais", "removed": False, "workspace_closed": False}))
        self.assertEqual([d["delegate"] for d in web("GET", "/delegations", "zzroot")[1]["delegations"]],
                         ["devhuman", "devhuman"])
        for op in ("delegation_put", "delegation_delete"):
            self.assertTrue([a for a in audits(op) if a["result"] == "ok" and a["user"] == "zzroot"], op)

    def test_2_refus_du_put(self):
        cases = [
            ("zzinconnu", "relais", 404, {"error": "not_found", "detail": "Le projet « zzinconnu » est inconnu."}),
            ("zzcadre", "relais", 400, {"error": "invalid", "detail": "Les services du cadriciel ne se délèguent pas.",
                                        "field": "app"}),
            ("zzdel", "devnobody", 400, {"error": "invalid", "field": "delegate",
                                         "detail": "« devnobody » n'est pas un développeur inscrit."}),
            ("zzdel", "Bad-Uid", 400, {"error": "invalid", "field": "delegate",
                                       "detail": "« Bad-Uid » n'est pas un développeur inscrit."}),
            ("zzdel", "devtest", 400, {"error": "invalid", "field": "delegate",
                                       "detail": "Le propriétaire n'a pas à être délégué."}),
            ("zzdel", "zzroot", 400, {"error": "invalid", "field": "delegate",
                                      "detail": "Le superutilisateur n'a pas à être délégué."}),
            ("zzdel", "essai", 400, {"error": "invalid", "field": "delegate", "detail": "« essai » est réservé."}),
        ]
        for app, uid, status, body in cases:
            with self.subTest(f"{app}/{uid}"):
                self.assertEqual(web("PUT", f"/delegations/{app}/{uid}", "zzroot"), (status, body))
        self.assertFalse(os.path.exists(DELEG), "un refus n'écrit rien")
        self.assertTrue([a for a in audits("delegation_put") if a["result"] == "refused"])

    def test_3_superutilisateur_seulement(self):
        routes = [("GET", "/delegations"), ("PUT", "/delegations/zzdel/relais"),
                  ("DELETE", "/delegations/zzdel/relais"), ("GET", "/relais"), ("POST", "/relais/stop"),
                  ("POST", "/relais/resume"), ("POST", "/relais/observe")]
        for method, path in routes:
            for who, token in (("devtest", tok("devtest")), ("relais", tok("relais", "lab-relais")),
                               ("relais(lab-admin)", tok("relais")), ("devhuman", tok("devhuman"))):
                with self.subTest(f"{method} {path} par {who}"):
                    self.assertEqual(web(method, path, token=token), (403, SUPER_ONLY))
        self.assertFalse(os.path.exists(DELEG))
        self.assertFalse(os.path.exists(SUSPEND))
        # Jeton d'espace : refusé avant toute route (entrée web), et aucun outil MCP n'existe pour ces routes.
        token = ws_token("devtest", "zzdel")
        self.assertEqual(web("GET", "/delegations", token=token)[0], 403)
        _, tools = mcp(None)
        self.assertFalse([t for t in tools if "deleg" in t or "relais" in t])

    def test_4_lignes_ecrites_a_la_main(self):
        """registry.delegates applique les règles du délégué ; commentaires et lignes mal formées ignorés."""
        with open(DELEG, "w") as fh:
            fh.write("# commentaire\nzzdel:relais\n  zzdel:devhuman  \nzzdel:devtest\nzzdel:zzroot\nzzdel:essai\n"
                     "zzdel:devnobody\nzzcadre:relais\nmauvaise ligne\nzzdel:relais:x\n")
        reg = Registry(ROOT)
        self.assertEqual(reg.delegates("zzdel"), {"relais", "devhuman"})
        self.assertEqual(reg.delegates("zzcadre"), set())
        self.assertEqual(reg.delegated_to("relais"), ["zzdel"])
        self.assertFalse(reg.is_delegate("zzdel", "devtest"))

    def test_5_suspension_dans_le_registre(self):
        delegate()
        reg = Registry(ROOT)
        os.makedirs(os.path.dirname(SUSPEND), exist_ok=True)
        with open(SUSPEND, "w") as fh:
            fh.write("pas du json")
        self.assertEqual(reg.delegates("zzdel"), set())
        sus = reg.suspended()
        self.assertEqual((sus["by"], sus["reason"]), ("", ""))
        self.assertRegex(sus["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        os.unlink(SUSPEND)
        self.assertEqual(reg.delegates("zzdel"), {"relais"})


# ═════════════════════════════════════════════════════════════════════════════
class T3_Delegue(Base):
    """I3 — ce qu'un délégué peut et ne peut pas faire."""

    def test_1_projets_et_champ_access(self):
        delegate()
        status, body = web("GET", "/projects", token=tok("relais", "lab-relais"))
        self.assertEqual(status, 200, body)
        self.assertEqual([(p["name"], p["owner"], p["access"]) for p in body["projects"]],
                         [("zzdel", "devtest", "delegate")])
        self.assertEqual(mcp("list_apps", token=tok("relais", "lab-relais"))[1]["projects"][0]["access"], "delegate")
        _, body = web("GET", "/projects", "devtest")
        self.assertEqual({(p["name"], p["access"]) for p in body["projects"]}, {("zzdel", "owner"), ("zzdel2", "owner")})
        _, body = web("GET", "/projects", "zzroot")
        access = {p["name"]: p["access"] for p in body["projects"]}
        self.assertEqual(access, {"zzdel": "superuser", "zzdel2": "superuser", "zzother": "superuser",
                                  "zzmine": "superuser", "zzcadre": "owner"})
        delegate("zzdel", "devhuman")
        _, body = web("GET", "/projects", "devhuman")
        self.assertEqual({(p["name"], p["access"]) for p in body["projects"]},
                         {("zzmine", "owner"), ("zzdel", "delegate")})
        _, body = web("GET", "/projects?as=relais", "zzroot")
        self.assertEqual([(p["name"], p["access"]) for p in body["projects"]], [("zzdel", "delegate")])
        status, item = web("GET", "/projects/zzdel", token=tok("relais", "lab-relais"))
        self.assertEqual((status, item["access"], item["deployed"]["sha"][:7]), (200, "delegate", "0123456"))

    def test_2_operations_permises(self):
        delegate()
        t = tok("relais", "lab-relais")
        self.assertEqual(web("GET", "/projects/zzdel/logs", token=t)[0], 200)
        status, env = web("GET", "/projects/zzdel/env", token=t)
        self.assertEqual((status, env["variables"][0]), (200, {"key": "DEBUG", "managed": False, "has_value": True}))
        self.assertEqual(web("GET", "/projects/zzdel/preview", token=t)[0], 200)
        status, ticket = web("POST", "/projects/zzdel/tests", token=t)
        self.assertEqual(status, 200, ticket)
        job = wait_job(ticket["job_id"], "relais")       # visible du délégué qui l'a lancé
        self.assertEqual(job["launched_by"], "relais")
        self.assertEqual(mcp("status", {"app": "zzdel"}, token=tok("relais", "lab-relais"))[0], 200)
        self.assertEqual(mcp("env_list", {"app": "zzdel"}, token=tok("relais", "lab-relais"))[0], 200)

    def test_3_operations_hors_liste_not_found(self):
        delegate()
        expected = {"error": "not_found", "detail": NOT_FOUND.format("zzdel")}
        t = tok("relais", "lab-relais")
        for method, path, body in (("POST", "/projects/zzdel/deploy", {}), ("GET", "/projects/zzdel/env/DEBUG", None),
                                   ("PUT", "/projects/zzdel/env/DEBUG", {"value": "x"}),
                                   ("DELETE", "/projects/zzdel/env/DEBUG", None),
                                   ("POST", "/projects/zzdel/sql", {"query": "select 1"}),
                                   ("PUT", "/projects/zzdel/smtp", {"profile": None}),
                                   ("PUT", "/projects/zzdel/auto-deploy", {"enabled": True})):
            with self.subTest(f"{method} {path}"):
                self.assertEqual(web(method, path, token=t, body=body), (404, expected))
        unknown = web("POST", "/projects/zzinconnu/deploy", token=t, body={})
        self.assertEqual(unknown, (404, {"error": "not_found", "detail": NOT_FOUND.format("zzinconnu")}),
                         "même réponse qu'un projet inconnu")
        for tool, args in (("deploy", {"app": "zzdel"}), ("env_get", {"app": "zzdel", "key": "DEBUG"}),
                           ("env_set", {"app": "zzdel", "key": "DEBUG", "value": "x"}),
                           ("env_unset", {"app": "zzdel", "key": "DEBUG"}),
                           ("sql", {"app": "zzdel", "query": "select 1"}), ("smtp_status", {"app": "zzdel"})):
            with self.subTest(tool):
                self.assertEqual(mcp(tool, args, token=tok("relais", "lab-relais")), (-1, expected))
        self.assertFalse([c for c in trace() if c[0] in ("app-env.sh",) and c[1] != "list"], "rien n'a été écrit")

    def test_4_app_non_deleguee(self):
        delegate()
        t = tok("relais", "lab-relais")
        for app in ("zzdel2", "zzother", "zzcadre"):
            with self.subTest(app):
                self.assertEqual(web("GET", f"/projects/{app}", token=t)[1]["error"], "not_found")
                self.assertEqual(web("POST", f"/projects/{app}/workspace", token=t)[1]["error"], "not_found")
                self.assertEqual(web("POST", f"/projects/{app}/preview", token=t)[1]["error"], "not_found")
        self.assertFalse(LAUNCHED)

    def test_5_creation_refusee_au_relais(self):
        expected = {"error": "forbidden", "detail": "Le relais ne crée pas de projet."}
        body = {"name": "zz-nouveau", "type": "django", "required_groups": ["developers"]}
        self.assertEqual(web("POST", "/projects", token=tok("relais", "lab-relais"), body=body), (403, expected))
        self.assertEqual(web("POST", "/projects", token=tok("relais"), body=body), (403, expected))
        self.assertEqual(mcp("create_app", {"name": "zz-nouveau", "type": "django", "required_groups": ["developers"]},
                             token=tok("relais", "lab-relais")), (-1, expected))
        # le refus tient à l'uid du relais, pas à la délégation : un délégué HUMAIN passe ce contrôle
        # (il échoue ensuite sur le nom, contrôlé par check-app-name.sh, absent de cette racine factice)
        delegate("zzdel", "devhuman")
        status, body2 = web("POST", "/projects", "devhuman", body=body)
        self.assertNotEqual(body2.get("detail"), expected["detail"], body2)

    def test_6_job_d_un_autre(self):
        """Le job d'un délégué reste à lui tant que la délégation tient ; le propriétaire le voit aussi."""
        delegate()
        _, ticket = web("POST", "/projects/zzdel/tests", token=tok("relais", "lab-relais"))
        wait_job(ticket["job_id"], "relais")
        self.assertEqual(web("GET", f"/jobs/{ticket['job_id']}", "devtest")[0], 200)
        self.assertEqual(web("GET", f"/jobs/{ticket['job_id']}", "devother")[0], 404)
        web("DELETE", "/delegations/zzdel/relais", "zzroot")
        self.assertEqual(web("GET", f"/jobs/{ticket['job_id']}", token=tok("relais", "lab-relais"))[0], 404)


# ═════════════════════════════════════════════════════════════════════════════
class T4_Espace(Base):
    """I4 — l'espace indexé par celui qui travaille ; jeton d'espace d'un délégué (I3)."""

    def open_as_relais(self, app="zzdel"):
        status, body = web("POST", f"/projects/{app}/workspace", token=tok("relais", "lab-relais"))
        self.assertEqual(status, 200, body)
        return body

    def test_1_ouverture_par_le_delegue(self):
        delegate()
        owner_token = ws_token("devtest", "zzdel")            # l'espace du propriétaire est ouvert
        owner_ws = ENGINE.ws.get("devtest")
        body = self.open_as_relais()
        self.assertEqual((body["uid"], body["app"], body["reused"]), ("relais", "zzdel", False))
        self.assertTrue(body["url"].startswith("https://lab.test/ws/relais/?ticket="))
        self.assertEqual(body["workspace"]["opened_by"], "relais")
        self.assertTrue(body["workspace"]["github_token"] and body["workspace"]["git_identity"])
        self.assertIs(ENGINE.ws.get("devtest"), owner_ws, "l'espace du propriétaire n'est jamais touché")
        self.assertEqual(mcp("whoami", token=owner_token)[0], 200, "le jeton d'espace du propriétaire vaut toujours")
        [launch] = LAUNCHED
        self.assertEqual(launch["owner"], "relais")
        self.assertIn("lab.ws.delegated=1", launch["labels"])
        self.assertIn("lab.ws.app=zzdel", launch["labels"])
        self.assertEqual(launch["mounts"], ["-v", f"{WORK}/relais/zzdel:/work/zzdel", "-v", f"{WORK}/relais/.home:/home/coder"])
        env = launch["env"]
        self.assertEqual((env["LAB_UID"], env["LAB_APP"], env["GH_TOKEN"]), ("relais", "zzdel", "gho_JETON_DE_relais"))
        self.assertEqual((env["LAB_GIT_AUTHOR_NAME"], env["LAB_GIT_AUTHOR_EMAIL"]),
                         ("Nom de relais", "42+gh-relais@users.noreply.github.com"))
        self.assertEqual(HUB_CALLS, ["relais"], "jeton GitHub demandé avec le jeton Keycloak DU DÉLÉGUÉ")
        self.assertEqual([c for c in trace() if c[0] == "work-clone.sh"], [["work-clone.sh", "relais", "zzdel"]])
        # second appel : réutilisé, sans nouveau lancement ni clone
        again = self.open_as_relais()
        self.assertTrue(again["reused"])
        self.assertEqual(len(LAUNCHED), 1)

    def test_2_proprietaire_et_superutilisateur_inchanges(self):
        delegate()
        status, body = web("POST", "/projects/zzdel/workspace", "devtest")
        self.assertEqual((status, body["uid"]), (200, "devtest"), body)
        self.assertNotIn("lab.ws.delegated=1", LAUNCHED[-1]["labels"])
        self.assertEqual(LAUNCHED[-1]["env"]["GH_TOKEN"], "gho_JETON_DE_devtest")
        ENGINE.ws._ws.clear()
        status, body = web("POST", "/projects/zzdel/workspace", "zzroot")
        self.assertEqual((status, body["uid"]), (200, "devtest"), body)
        self.assertEqual(LAUNCHED[-1]["env"]["GH_TOKEN"], "", "aucun jeton du superutilisateur chez un autre")
        self.assertIsNone(ENGINE.ws.get("relais"))

    def test_3_fermeture(self):
        delegate()
        ws_token("devtest", "zzdel")
        self.open_as_relais()
        self.assertEqual(web("DELETE", "/projects/zzdel/workspace", token=tok("relais", "lab-relais")),
                         (200, {"app": "zzdel", "closed": True}))
        self.assertIsNone(ENGINE.ws.get("relais"))
        self.assertIsNotNone(ENGINE.ws.get("devtest"), "fermer le sien ne ferme pas celui du propriétaire")

    def test_4_jeton_d_espace_du_delegue(self):
        delegate()
        self.open_as_relais()
        token = LAUNCHED[-1]["env"]["LAB_MCP_TOKEN"]
        _, tools = mcp(None, token=token)
        self.assertEqual(tools, sorted(["whoami", "status", "logs", "env_list", "run_tests", "job_status",
                                        "preview_deploy", "preview_status", "preview_stop"]))
        self.assertEqual(mcp("whoami", token=token)[1]["scope_app"], "zzdel")
        self.assertEqual(mcp("status", {"app": "zzdel"}, token=token)[0], 200)
        self.assertEqual(mcp("env_list", {"app": "zzdel"}, token=token)[0], 200)
        self.assertEqual(mcp("logs", {"app": "zzdel"}, token=token)[0], 200)
        forbidden = {"error": "forbidden", "detail": WS_FORBIDDEN}
        for tool, args in (("deploy", {"app": "zzdel"}), ("env_get", {"app": "zzdel", "key": "DEBUG"}),
                           ("env_set", {"app": "zzdel", "key": "A", "value": "b"}),
                           ("env_unset", {"app": "zzdel", "key": "A"}), ("sql", {"app": "zzdel", "query": "select 1"}),
                           ("smtp_status", {"app": "zzdel"}), ("list_apps", {}),
                           ("open_ticket", {"title": "t", "body": "b", "app": "zzdel"})):
            with self.subTest(tool):
                self.assertEqual(mcp(tool, args, token=token), (-1, forbidden))
        # le jeton d'espace du PROPRIÉTAIRE garde toute sa liste
        _, owner_tools = mcp(None, token=ws_token("devtest", "zzdel"))
        self.assertIn("deploy", owner_tools)
        self.assertIn("sql", owner_tools)

    def test_5_delegation_retiree_espace_ouvert(self):
        delegate()
        self.open_as_relais()
        token = LAUNCHED[-1]["env"]["LAB_MCP_TOKEN"]
        self.assertEqual(mcp("status", {"app": "zzdel"}, token=token)[0], 200)
        self.assertEqual(web("DELETE", "/delegations/zzdel/relais", "zzroot"),
                         (200, {"app": "zzdel", "delegate": "relais", "removed": True, "workspace_closed": True}))
        self.assertIsNone(ENGINE.ws.get("relais"), "espace fermé")
        self.assertEqual(mcp("status", {"app": "zzdel"}, token=token), (401, {"error": "unauthorized", "detail": REVOKED}))

    def test_6_retrait_a_la_main_jeton_refuse_aussitot(self):
        """Même sans passer par le moteur (ligne effacée à la main), le jeton d'espace est refusé à l'appel
        suivant, et la passerelle ne laisse plus entrer personne."""
        delegate()
        self.open_as_relais()
        token = LAUNCHED[-1]["env"]["LAB_MCP_TOKEN"]
        ticket = ENGINE.access.ticket("ws", "relais", "relais")
        with open(DELEG, "w") as fh:
            fh.write("")
        self.assertEqual(mcp("whoami", token=token), (401, {"error": "unauthorized", "detail": REVOKED}))
        decision, info = ENGINE.ws_authorize("ws", "relais", f"/ws/relais/?ticket={ticket}", "")
        self.assertEqual((decision, info["reason"]), ("deny", "délégation retirée ou suspendue"))

    def test_7_delete_ne_touche_pas_au_proprietaire(self):
        """Une ligne `<app>:<propriétaire>` (écrite à la main) retirée : l'espace du propriétaire reste ouvert."""
        with open(DELEG, "w") as fh:
            fh.write("zzdel:devtest\n")
        ws_token("devtest", "zzdel")
        self.assertEqual(web("DELETE", "/delegations/zzdel/devtest", "zzroot"),
                         (200, {"app": "zzdel", "delegate": "devtest", "removed": True, "workspace_closed": False}))
        self.assertIsNotNone(ENGINE.ws.get("devtest"))

    def test_8_espace_ouvert_sur_un_autre_projet(self):
        """Le délégué ouvre son propre projet puis un projet délégué : le précédent (le sien) est fermé."""
        delegate("zzdel", "devhuman")
        status, _ = web("POST", "/projects/zzmine/workspace", "devhuman")
        self.assertEqual(status, 200)
        status, body = web("POST", "/projects/zzdel/workspace", "devhuman")
        self.assertEqual((status, body["uid"], body["app"]), (200, "devhuman", "zzdel"))
        self.assertEqual([lc["labels"] for lc in LAUNCHED],
                         [["lab.ws.app=zzmine"], ["lab.ws.app=zzdel", "lab.ws.delegated=1"]])
        status, item = web("GET", "/projects/zzdel", "devhuman")
        self.assertTrue(item["workspace"]["open"], "l'élément montre l'espace de celui qui le lit")
        self.assertFalse(web("GET", "/projects/zzdel", "devtest")[1]["workspace"]["open"])


# ═════════════════════════════════════════════════════════════════════════════
class T5_Essai(Base):
    """I5 — adresse d'essai d'un délégué (le script réel est éprouvé par scripts/tests/preview/run.sh §11)."""

    def test_1_essai_du_delegue(self):
        delegate()
        os.makedirs(os.path.join(WORK, "devtest", "zzdel"))
        t = tok("relais", "lab-relais")
        self.assertEqual(web("POST", "/projects/zzdel/preview", token=t)[1]["error"], "no_workspace",
                         "le clone du PROPRIÉTAIRE ne sert pas au délégué")
        os.makedirs(os.path.join(WORK, "relais", "zzdel"))
        status, ticket = web("POST", "/projects/zzdel/preview", token=t)
        self.assertEqual(status, 200, ticket)
        job = wait_job(ticket["job_id"], "relais")
        self.assertEqual(job["state"], "succeeded", job)
        self.assertEqual(job["result"]["preview"]["url"], "https://lab.test/dev-relais/")
        self.assertEqual(preview_calls()[:2], [["up", "relais", "zzdel"], ["status", "relais"]])
        _, essai = web("GET", "/projects/zzdel/preview", token=t)
        self.assertEqual((essai["current"], essai["url"]), (True, "https://lab.test/dev-relais/"))
        _, owner_view = web("GET", "/projects/zzdel/preview", "devtest")
        self.assertEqual(owner_view["state"], "absent", "l'adresse du propriétaire n'a pas bougé")
        # la veille ne démonte pas l'essai d'un délégué tant que la délégation tient…
        self.assertEqual(on_loop(ENGINE.preview_sweep()), [])
        # … et le démonte quand elle est retirée à la main
        with open(DELEG, "w") as fh:
            fh.write("")
        self.assertEqual(on_loop(ENGINE.preview_sweep()), ["relais"])
        self.assertIn(["down", "relais"], preview_calls())

    def test_2_delete_arrete_l_essai(self):
        delegate()
        os.makedirs(os.path.join(WORK, "relais", "zzdel"))
        _, ticket = web("POST", "/projects/zzdel/preview", token=tok("relais", "lab-relais"))
        wait_job(ticket["job_id"], "relais")
        web("DELETE", "/delegations/zzdel/relais", "zzroot")
        self.assertIn(["down", "relais"], preview_calls())
        self.assertEqual(web("GET", "/projects/zzdel/preview", "devtest")[1]["state"], "absent")


# ═════════════════════════════════════════════════════════════════════════════
class T6_Suspension(Base):
    """I2/I7 — arrêt immédiat et reprise."""

    def test_1_stop_resume(self):
        delegate()
        delegate("zzother", "devhuman")
        os.makedirs(os.path.join(WORK, "relais", "zzdel"))
        _, ticket = web("POST", "/projects/zzdel/preview", token=tok("relais", "lab-relais"))
        wait_job(ticket["job_id"], "relais")
        web("POST", "/projects/zzdel/workspace", token=tok("relais", "lab-relais"))
        token = LAUNCHED[-1]["env"]["LAB_MCP_TOKEN"]
        ws_token("devtest", "zzdel")                       # le propriétaire n'est pas un délégué : rien ne le touche
        status, body = web("POST", "/relais/stop", "zzroot", body={"reason": "essai\nd'arrêt"})
        self.assertEqual(status, 200, body)
        self.assertEqual(list(body), ["suspended", "workspaces_closed", "previews_stopped"])
        self.assertEqual((body["suspended"]["by"], body["suspended"]["reason"]), ("zzroot", "essai d'arrêt"))
        self.assertRegex(body["suspended"]["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual((body["workspaces_closed"], body["previews_stopped"]), (["relais"], ["relais"]))
        with open(SUSPEND) as fh:
            self.assertEqual(json.load(fh), body["suspended"])
        self.assertIsNotNone(ENGINE.ws.get("devtest"))
        # tout ce qui passait par la délégation est refusé
        t = tok("relais", "lab-relais")
        self.assertEqual(web("GET", "/projects/zzdel", token=t)[1]["error"], "not_found")
        self.assertEqual(web("POST", "/projects/zzdel/workspace", token=t)[1]["error"], "not_found")
        self.assertEqual(web("POST", "/projects/zzdel/preview", token=t)[1]["error"], "not_found")
        self.assertEqual(web("GET", "/projects", token=t)[1]["projects"], [])
        self.assertEqual(web("GET", "/projects/zzother", "devhuman")[1]["error"], "not_found")
        self.assertEqual(mcp("whoami", token=token)[0], 401)
        self.assertEqual(mcp("whoami", token=ws_token("relais", "zzdel")),
                         (401, {"error": "unauthorized", "detail": REVOKED}), "même un jeton d'espace encore connu")
        # la liste d'administration montre les lignes et la suspension
        _, listing = web("GET", "/delegations", "zzroot")
        self.assertEqual((len(listing["delegations"]), listing["suspended"]), (2, body["suspended"]))
        self.assertEqual(web("GET", "/relais", "zzroot")[1]["suspended"], body["suspended"])
        # idempotent : 200, la suspension d'origine, listes vides
        ENGINE.ws._ws.pop("relais", None)
        again = web("POST", "/relais/stop", "zzroot", body={"reason": "autre"})
        self.assertEqual(again, (200, {"suspended": body["suspended"], "workspaces_closed": [], "previews_stopped": []}))
        # reprise
        self.assertEqual(web("POST", "/relais/resume", "zzroot"), (200, {"suspended": None}))
        self.assertEqual(web("POST", "/relais/resume", "zzroot"), (200, {"suspended": None}))
        self.assertFalse(os.path.exists(SUSPEND))
        self.assertEqual(web("GET", "/projects/zzdel", token=t)[0], 200)
        for op in ("relais_stop", "relais_resume"):
            self.assertTrue([a for a in audits(op) if a["result"] == "ok"], op)

    def test_2_raison(self):
        self.assertEqual(web("POST", "/relais/stop", "zzroot")[1]["suspended"]["reason"], "")
        web("POST", "/relais/resume", "zzroot")
        status, body = web("POST", "/relais/stop", "zzroot", body={"reason": "x" * 201})
        self.assertEqual((status, body["error"], body["field"]), (400, "invalid", "reason"))
        self.assertFalse(os.path.exists(SUSPEND))
        self.assertEqual(web("POST", "/relais/stop", "zzroot", body={"reason": 3})[0], 400)


# ═════════════════════════════════════════════════════════════════════════════
class T7_EtatEtObservation(Base):
    """I2 — GET /relais (relais d'I6) et POST /relais/observe."""

    def test_1_etat(self):
        self.assertEqual(web("GET", "/relais", "zzroot"), (200, {
            "suspended": None, "workspace": {"uid": "relais", "open": False, "app": None},
            "orchestrator": None, "state_age_s": None}))
        os.makedirs(os.path.dirname(ETAT), exist_ok=True)
        etat = {"version": 1, "updated_at": "2026-12-05T22:00:00Z", "mode": "actif", "raison_mode": "",
                "file": [], "en_cours": None, "dernier_echec": None, "faits_aujourdhui": 0, "limite_jour": 6,
                "champ_inconnu": {"gardé": True}}
        with open(ETAT, "w") as fh:
            json.dump(etat, fh)
        old = time.time() - 300
        os.utime(ETAT, (old, old))
        _, body = web("GET", "/relais", "zzroot")
        self.assertEqual(body["orchestrator"], etat, "relayé tel quel")
        self.assertTrue(299 <= body["state_age_s"] <= 310, body["state_age_s"])
        for content in ("pas du json", "[1, 2]", json.dumps({"x": "y" * (256 * 1024)})):
            with self.subTest(content[:12]):
                with open(ETAT, "w") as fh:
                    fh.write(content)
                _, body = web("GET", "/relais", "zzroot")
                self.assertIsNone(body["orchestrator"])
                self.assertIsInstance(body["state_age_s"], int)
        delegate()
        web("POST", "/projects/zzdel/workspace", token=tok("relais", "lab-relais"))
        self.assertEqual(web("GET", "/relais", "zzroot")[1]["workspace"], {"uid": "relais", "open": True, "app": "zzdel"})

    def test_2_observer(self):
        self.assertEqual(web("POST", "/relais/observe", "zzroot"),
                         (409, {"error": "no_workspace", "detail": "Le relais n'a pas d'espace ouvert."}))
        delegate()
        web("POST", "/projects/zzdel/workspace", token=tok("relais", "lab-relais"))
        status, body = web("POST", "/relais/observe", "zzroot")
        self.assertEqual((status, list(body), body["app"]), (200, ["url", "app"], "zzdel"))
        self.assertTrue(body["url"].startswith("https://lab.test/ws/relais/?ticket="))
        uri = body["url"][len("https://lab.test"):]
        decision, info = ENGINE.ws_authorize("ws", "relais", uri, "")
        self.assertEqual(decision, "redirect", info)
        self.assertEqual(ENGINE.ws_authorize("ws", "relais", uri, "")[0], "deny", "usage unique")


# ═════════════════════════════════════════════════════════════════════════════
class T8_Activite(Base):
    """I4bis — 4ᵉ signe d'activité, et ses gardes."""

    def test_1_signe_d_agent(self):
        ws = Workspace(uid="relais", app="zzdel", token_hash="", opened_by="relais", with_github=False)
        ws.last_activity = time.time() - 3600
        path = os.path.join(WORK, "relais", ".home", AGENT_ACTIVITY)
        self.assertEqual(ENGINE.ws._agent_activity(ws), 0)
        os.makedirs(os.path.dirname(path))
        with open(path, "w"):
            pass
        recent = time.time() - 10
        os.utime(path, (recent, recent))
        self.assertAlmostEqual(ENGINE.ws._agent_activity(ws), recent, delta=1)
        self.assertAlmostEqual(on_loop(ENGINE.ws._activity(ws)), recent, delta=1)
        future = time.time() + CLOCK_SLACK + 3600
        os.utime(path, (future, future))
        self.assertEqual(ENGINE.ws._agent_activity(ws), 0, "un signe dans le futur est ignoré")
        self.assertLess(on_loop(ENGINE.ws._activity(ws)), time.time() - 3000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
