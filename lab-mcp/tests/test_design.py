"""Espace « conception » (chantier claude-code-app-builder, contrat v2, I1) — tests du moteur SEUL.

Aucun Docker, aucun réseau, aucune pièce du lab : le moteur livré (labmcp/, monté depuis le dossier
de travail) contre une racine factice créée dans /tmp. À lancer dans un conteneur jetable de l'image
du moteur, sans réseau — voir tests/design/run.sh, qui joue aussi l'essai Docker réel :

    docker run --rm --name zz-conc-mcp-unit --network none \\
        -v $PWD/lab-mcp/labmcp:/app/labmcp:ro -v $PWD/lab-mcp/tests:/tests:ro \\
        lab-mcp-lab-mcp:latest python /tests/test_design.py -v

Ce qui est remplacé ici, et rien d'autre : `docker` lui-même (chaque appel est ENREGISTRÉ — la ligne
`docker run` vérifiée est celle que le code livré construit), le pare-feu, la sonde vers la passerelle,
oauth-hub, GitHub et work-clone.sh.
"""
import asyncio
import os
import sys
import tempfile
import time
import unittest
from urllib.parse import parse_qs, urlsplit

ROOT = tempfile.mkdtemp(prefix="zz-conc-root-")
os.makedirs(os.path.join(ROOT, "scripts"))
open(os.path.join(ROOT, "scripts", "lab-lock.sh"), "w").close()
for _app in ("zzapp", "zzbob"):
    os.makedirs(os.path.join(ROOT, "deploiement", _app))
    open(os.path.join(ROOT, "deploiement", _app, "docker-compose.yml"), "w").close()
with open(os.path.join(ROOT, ".devs"), "w") as fh:
    fh.write("alice\nbob\nzzroot\n")
with open(os.path.join(ROOT, ".owners"), "w") as fh:
    fh.write("zzapp:alice\nzzbob:bob\n")
with open(os.path.join(ROOT, ".ports"), "w") as fh:
    fh.write("zzapp:18001:14001\nzzbob:18002:14002\n")
WORK = os.path.join(ROOT, "work")
for _uid, _app in (("alice", "zzapp"), ("bob", "zzbob")):
    os.makedirs(os.path.join(WORK, _uid, _app))
os.environ.update(LAB_ROOT=ROOT, DOMAIN="lab.test", LAB_SUPERUSER="zzroot",
                  LAB_STATE_DIR=os.path.join(ROOT, ".lab-state"), LAB_WORK_DIR=WORK)

from labmcp import config, engine as engine_module, web  # noqa: E402
from labmcp import workspaces as ws_module  # noqa: E402
from labmcp.access import Access  # noqa: E402
from labmcp.auth import Caller, WS_TOKEN_PREFIX  # noqa: E402
from labmcp.errors import LabError  # noqa: E402
from labmcp.workspaces import Workspace, WorkspaceManager, valid_spec_id  # noqa: E402

CFG = config.load()
FORBIDDEN_ENV = ("LAB_MCP_TOKEN", "LAB_MCP_URL", "GH_TOKEN", "LAB_APP", "LAB_GIT_AUTHOR_NAME", "LAB_GIT_AUTHOR_EMAIL")
DESIGN_ENV = {"LAB_UID", "LAB_WS_MODE", "LAB_DESIGN_SPEC_ID", "LAB_APP_BUILDER_MCP_URL"}


class Resp:
    def __init__(self, status, payload=None):
        self.status_code, self._payload = status, payload

    def json(self):
        return self._payload


class Manager(WorkspaceManager):
    """Le gestionnaire livré ; seuls `docker`, le pare-feu et la sonde sont remplacés.
    `_start`, `_start_design`, `_launch` et `run_args` sont le code livré."""

    def __init__(self, cfg=CFG):
        class _Fw:
            async def ensure(self, force=False):
                return None
        super().__init__(cfg, Access(secure_cookies=True), _Fw())
        self.docker_calls: list[tuple[tuple, dict]] = []
        self.probes: list[str] = []
        self.answers: dict[str, object] = {"healthz": Resp(200, {}), "_chat/healthz": Resp(200, {"ok": True})}
        self.ps_output = ""

    async def _docker(self, *args, env=None, timeout=60):
        self.docker_calls.append((args, dict(env or {})))
        if args[:1] == ("ps",) or args[:2] == ("network", "ls"):
            return 0, self.ps_output if args[0] == "ps" else "", ""
        return 0, "", ""

    async def _probe(self, ws, path, timeout=3):
        self.probes.append(path)
        answer = self.answers.get(path)
        return answer() if callable(answer) else answer

    def runs(self):
        return [(a, e) for a, e in self.docker_calls if a[:1] == ("run",)]

    def removed(self):
        return [a[2] for a, _ in self.docker_calls if a[:2] == ("rm", "-f")]


def opt_values(args, flag):
    return [args[i + 1] for i, a in enumerate(args) if a == flag]


# ═════════════════════════════════════════════════════════════════════════════
class SpecIdTests(unittest.TestCase):
    def test_valeurs(self):
        for good in (1, 12, 2 ** 63 - 1):
            self.assertTrue(valid_spec_id(good), good)
        for bad in (None, 0, -1, 2 ** 63, True, False, 1.0, 12.5, "12", "", [12], {"id": 12}, float("nan")):
            self.assertFalse(valid_spec_id(bad), repr(bad))


class ContainerTests(unittest.IsolatedAsyncioTestCase):
    """La ligne `docker run` construite par le code livré, dans les deux modes."""

    async def asyncSetUp(self):
        self.m = Manager()
        self.m._start_reaper = lambda: None

    async def test_conception_exactement(self):
        await self.m._start_design("alice", 12, "alice")
        (args, env), = self.m.runs()
        # Environnement : exactement les quatre variables d'I1, avec leurs valeurs.
        self.assertEqual(env, {"LAB_UID": "alice", "LAB_WS_MODE": "conception", "LAB_DESIGN_SPEC_ID": "12",
                               "LAB_APP_BUILDER_MCP_URL": "https://lab.test/app-builder-api/api/mcp/"})
        self.assertEqual(set(opt_values(args, "-e")), DESIGN_ENV)
        self.assertEqual(len(opt_values(args, "-e")), 4)
        for key in FORBIDDEN_ENV:
            self.assertNotIn(key, env)
            self.assertNotIn(key, args)
        # Aucune valeur sur la ligne de commande : seulement des noms.
        for value in env.values():
            self.assertNotIn(value, opt_values(args, "-e"))
        # Montages : exactement la maison et trois tmpfs (dont la clé Modal, modal-ia I6).
        self.assertEqual(opt_values(args, "-v"), [f"{WORK}/alice/.home:/home/coder"])
        self.assertEqual(opt_values(args, "--tmpfs"), [
            "/work/conception:rw,nosuid,nodev,exec,size=64m,uid=1000,gid=1000,mode=0755",
            "/run/lab-conception:rw,nosuid,nodev,noexec,size=1m,uid=1000,gid=1000,mode=0700",
            "/run/lab-modal:rw,nosuid,nodev,noexec,size=64k,uid=1000,gid=1000,mode=0700"])
        self.assertFalse(any(a.startswith("--mount") or a == "--volume" for a in args))
        # Étiquettes : lab.ws (reconcile), mode et spec ; jamais lab.ws.app.
        self.assertEqual(opt_values(args, "--label"), ["lab.ws=ws-", "lab.ws.mode=conception", "lab.ws.spec=12"])
        # Même nom, même réseau, même enfermement, mêmes limites, même --add-host que pour un projet.
        for flag, value in (("--name", "ws-alice"), ("--hostname", "ws-alice"), ("--network", "ws-net-alice"),
                            ("--cap-drop", "ALL"), ("--security-opt", "no-new-privileges"), ("--restart", "no"),
                            ("--memory", CFG.ws_memory), ("--memory-swap", CFG.ws_memory), ("--cpus", CFG.ws_cpus),
                            ("--pids-limit", str(CFG.ws_pids)), ("--add-host", "lab.test:host-gateway")):
            self.assertEqual(opt_values(args, flag), [value], flag)
        self.assertEqual(args[-1], CFG.ws_image)
        ws = self.m.get("alice")
        self.assertEqual((ws.mode, ws.app, ws.spec_id, ws.token_hash, ws.with_github), ("conception", None, 12, "", False))
        # Le pont, puis la passerelle : comme pour un projet.
        kinds = [a[:2] for a, _ in self.m.docker_calls]
        self.assertIn(("network", "create"), kinds)
        self.assertIn(("network", "connect"), kinds)

    async def test_projet_inchange_sauf_lab_ws_mode(self):
        """La ligne d'avant ce chantier, à l'identique, plus « -e LAB_WS_MODE » (valeur « projet ») et le
        tmpfs vide de la clé Modal (chantier modal-ia, I6)."""
        await self.m._start("alice", "zzapp", "alice", "gho_faux", ("Alice", "7+a@users.noreply.github.com"))
        (args, env), = self.m.runs()
        clone, home = f"{WORK}/alice/zzapp", f"{WORK}/alice/.home"
        old = ["run", "-d", "--name", "ws-alice", "--hostname", "ws-alice", "--restart", "no",
               "--label", "lab.ws=ws-", "--label", "lab.ws.app=zzapp", "--network", "ws-net-alice",
               "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
               "--memory", CFG.ws_memory, "--memory-swap", CFG.ws_memory, "--cpus", CFG.ws_cpus,
               "--pids-limit", str(CFG.ws_pids), "-v", f"{clone}:/work/zzapp", "-v", f"{home}:/home/coder",
               "--tmpfs", "/run/lab-modal:rw,nosuid,nodev,noexec,size=64k,uid=1000,gid=1000,mode=0700",
               "-e", "LAB_MCP_URL", "-e", "LAB_MCP_TOKEN", "-e", "LAB_APP", "-e", "LAB_UID", "-e", "GH_TOKEN",
               "-e", "LAB_WS_MODE",
               "-e", "LAB_GIT_AUTHOR_NAME", "-e", "LAB_GIT_AUTHOR_EMAIL",
               "--add-host", "lab.test:host-gateway", CFG.ws_image]
        self.assertEqual(list(args), old)
        self.assertEqual(set(env), {"LAB_MCP_URL", "LAB_MCP_TOKEN", "LAB_APP", "LAB_UID", "GH_TOKEN", "LAB_WS_MODE",
                                    "LAB_GIT_AUTHOR_NAME", "LAB_GIT_AUTHOR_EMAIL"})
        self.assertEqual((env["LAB_WS_MODE"], env["LAB_APP"], env["GH_TOKEN"]), ("projet", "zzapp", "gho_faux"))
        self.assertTrue(env["LAB_MCP_TOKEN"].startswith(WS_TOKEN_PREFIX))
        # Un seul tmpfs en mode projet : celui de la clé Modal (aucun tmpfs de conception).
        self.assertEqual(opt_values(args, "--tmpfs"),
                         ["/run/lab-modal:rw,nosuid,nodev,noexec,size=64k,uid=1000,gid=1000,mode=0700"])
        self.assertEqual(self.m.lookup_token(env["LAB_MCP_TOKEN"]), ("alice", "zzapp"))

    async def test_projet_sans_identite(self):
        await self.m._start("alice", "zzapp", "zzroot", "", None)
        (args, env), = self.m.runs()
        self.assertEqual(opt_values(args, "-e"), ["LAB_MCP_URL", "LAB_MCP_TOKEN", "LAB_APP", "LAB_UID", "GH_TOKEN",
                                                  "LAB_WS_MODE"])

    async def test_aucun_jeton_d_espace_ne_designe_la_conception(self):
        await self.m._start_design("alice", 12, "alice")
        for token in (WS_TOKEN_PREFIX, WS_TOKEN_PREFIX + "x" * 43, ""):
            self.assertIsNone(self.m.lookup_token(token))

    async def test_spec_invalide_ne_lance_rien(self):
        for bad in (0, -3, True, "12", None, 1.5):
            with self.assertRaises(LabError) as cm:
                await self.m.open_design("alice", bad)
            self.assertEqual((cm.exception.code, cm.exception.body().get("field")), ("invalid", "spec_id"))
        self.assertEqual(self.m.docker_calls, [])


class OpenDesignTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.m = Manager()
        self.m._start_reaper = lambda: None

    async def test_reponse(self):
        out = await self.m.open_design("alice", 12)
        self.assertEqual(set(out), {"url", "target", "workspace"})
        self.assertEqual(out["target"], "conversation")
        self.assertRegex(out["url"], r"^https://lab\.test/ws/alice/\?workspace=/tmp/lab-ws/conversation\.code-workspace"
                                     r"&ticket=[\w-]{43}$")
        url = urlsplit(out["url"])
        q = parse_qs(url.query)
        self.assertEqual(list(q), ["workspace", "ticket"])
        w = out["workspace"]
        self.assertEqual({k: w[k] for k in ("open", "mode", "app", "spec_id", "opened_by", "github_token", "git_identity")},
                         {"open": True, "mode": "conception", "app": None, "spec_id": 12, "opened_by": "alice",
                          "github_token": False, "git_identity": False})
        self.assertRegex(w["opened_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        # Le ticket rendu ouvre bien l'espace de l'appelant, et seulement lui.
        allow = lambda viewer, owner: viewer == owner   # noqa: E731
        d, info = self.m.authorize("alice", f"{url.path}?{url.query}", "", allow)
        self.assertEqual(d, "redirect")
        self.assertEqual(parse_qs(urlsplit(info["location"]).query), {"workspace": ["/tmp/lab-ws/conversation.code-workspace"]})
        self.assertEqual(urlsplit(info["location"]).path, "/ws/alice/")

    async def test_attend_les_deux_healthz(self):
        await self.m.open_design("alice", 12)
        self.assertEqual(self.m.probes, ["healthz", "_chat/healthz"])
        # Réutilisé : on revérifie les deux (rapide s'ils répondent).
        self.m.probes.clear()
        await self.m.open_design("alice", 12)
        self.assertEqual(self.m.probes, ["healthz", "_chat/healthz"])

    async def test_attend_le_service_8090_jusqu_a_200(self):
        seq = iter([None, Resp(502), Resp(404), Resp(200, {"ok": True})])
        self.m.answers["_chat/healthz"] = lambda: next(seq)
        t0 = time.time()
        await self.m.open_design("alice", 12)
        self.assertEqual(self.m.probes, ["healthz"] + ["_chat/healthz"] * 4)
        self.assertGreater(time.time() - t0, 1.9)

    async def test_attend_l_editeur_avant_le_service(self):
        seq = iter([None, Resp(502), Resp(200, {})])
        self.m.answers["healthz"] = lambda: next(seq)
        await self.m.open_design("alice", 12)
        self.assertEqual(self.m.probes, ["healthz"] * 3 + ["_chat/healthz"])

    async def test_limite_commune_et_url_rendue_quand_meme(self):
        """Une seule limite pour les deux services (celle d'un projet), pas une chacun."""
        self.assertEqual(ws_module.READY_TIMEOUT, 25)
        old = ws_module.READY_TIMEOUT
        ws_module.READY_TIMEOUT = 1.5
        try:
            self.m.answers["healthz"] = Resp(502)
            self.m.answers["_chat/healthz"] = Resp(502)
            t0 = time.time()
            out = await self.m.open_design("alice", 12)
            elapsed = time.time() - t0
        finally:
            ws_module.READY_TIMEOUT = old
        self.assertLess(elapsed, 2.6)
        self.assertGreaterEqual(elapsed, 1.4)
        self.assertIn("ticket=", out["url"])

    async def test_meme_spec_reutilise_nouveau_ticket(self):
        a = await self.m.open_design("alice", 12)
        ws = self.m.get("alice")
        b = await self.m.open_design("alice", 12)
        self.assertIs(self.m.get("alice"), ws)
        self.assertEqual(len(self.m.runs()), 1)
        self.assertNotEqual(parse_qs(urlsplit(a["url"]).query)["ticket"], parse_qs(urlsplit(b["url"]).query)["ticket"])

    async def test_autre_spec_ferme_puis_rouvre(self):
        await self.m.open_design("alice", 12)
        before = len(self.m.removed())
        out = await self.m.open_design("alice", 13)
        self.assertEqual(out["workspace"]["spec_id"], 13)
        self.assertEqual(len(self.m.runs()), 2)
        self.assertGreater(len(self.m.removed()), before)
        self.assertEqual(self.m.runs()[-1][1]["LAB_DESIGN_SPEC_ID"], "13")

    async def test_projet_remplace_par_conception_et_inversement(self):
        await self.m.open("alice", "zzapp", "alice", "gho", None)
        token = self.m.runs()[-1][1]["LAB_MCP_TOKEN"]
        self.assertIsNotNone(self.m.lookup_token(token))
        out = await self.m.open_design("alice", 12)
        self.assertEqual(out["workspace"]["mode"], "conception")
        self.assertIsNone(self.m.lookup_token(token), "le jeton du moteur de l'espace projet doit mourir avec lui")
        self.assertEqual(len(self.m.runs()), 2)
        # Ouvrir un projet ferme la conception (règle d'origine : un autre « projet » ferme le précédent).
        out = await self.m.open("alice", "zzapp", "alice", "gho", None)
        self.assertFalse(out["reused"])
        self.assertEqual((out["workspace"]["mode"], out["workspace"]["app"]), ("projet", "zzapp"))
        self.assertNotIn("spec_id", out["workspace"])
        self.assertEqual(len(self.m.runs()), 3)

    async def test_limite_d_espaces(self):
        for uid in ("u1", "u2", "u3"):
            await self.m.open_design(uid, 1)
        with self.assertRaises(LabError) as cm:
            await self.m.open_design("alice", 12)
        self.assertEqual((cm.exception.code, cm.exception.status), ("workspace_limit", 429))
        self.assertEqual((cm.exception.body()["open"], cm.exception.body()["max"]), (3, 3))
        # Remplacer son propre espace ne compte pas double.
        out = await self.m.open_design("u1", 2)
        self.assertEqual(out["workspace"]["spec_id"], 2)

    async def test_fermeture(self):
        self.assertFalse(await self.m.close_design("alice"))                 # rien d'ouvert
        await self.m.open("alice", "zzapp", "alice", "gho", None)
        self.assertFalse(await self.m.close_design("alice"))                 # projet : jamais fermé par là
        self.assertEqual(self.m.get("alice").mode, "projet")
        await self.m.open_design("alice", 12)
        self.assertTrue(await self.m.close_design("alice"))
        self.assertIsNone(self.m.get("alice"))
        self.assertFalse(await self.m.close_design("alice"))

    async def test_reconcile_ferme_aussi_la_conception(self):
        """Décision du §8 : un espace en conception d'une vie précédente du moteur est fermé."""
        self.m.ps_output = "ws-alice\nws-bob\n"
        await self.m.reconcile()
        self.assertEqual(sorted(self.m.removed()), ["ws-alice", "ws-bob"])
        ps = [a for a, _ in self.m.docker_calls if a[0] == "ps"]
        self.assertIn("label=lab.ws=ws-", ps[0])   # le filtre ne regarde que lab.ws : les deux modes


# ═════════════════════════════════════════════════════════════════════════════
class RouteTests(unittest.TestCase):
    """`POST`/`DELETE /mcp/api/design/workspace` : les vraies routes, le vrai moteur (I1)."""

    @classmethod
    def setUpClass(cls):
        from starlette.applications import Starlette
        from starlette.testclient import TestClient

        cls.engine = engine = engine_module.Engine(CFG)
        manager = Manager()
        manager._start_reaper = lambda: None
        engine.ws = manager
        cls.m = manager
        cls.calls = calls = []

        async def github_token(token, need_repo_scope=False):
            calls.append("hub")
            return "gho_faux"
        engine.hub.github_token = github_token

        async def hub_status(token):
            return {"linked": True, "account": "x", "scope": "repo", "connect_url": ""}
        engine.hub.status = hub_status

        async def script(name, args, *, stdin=None, timeout=120):
            calls.append(f"{name} {' '.join(args)}")
            return 0, "", ""
        engine._script = script

        class _Gh:
            def __init__(self, *a): pass
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def user(self): return {"login": "alice-gh", "id": 7, "name": "Alice"}
        engine_module.Github = _Gh

        inner = Starlette(routes=web.routes(engine))
        cls.who = {"uid": "alice", "scope_app": None}

        async def app(scope, receive, send):
            uid = cls.who["uid"]
            if scope["type"] == "http" and uid:
                scope["lab.caller"] = Caller(
                    username=uid, uid=uid, entrance="web", in_developers=uid != "visiteur",
                    initialized=engine.registry.is_dev(uid), is_superuser=engine.registry.is_superuser(uid),
                    token="" if cls.who["scope_app"] else "jeton-kc", scope_app=cls.who["scope_app"])
            await inner(scope, receive, send)
        cls.http = TestClient(app)

    def setUp(self):
        self.who.update(uid="alice", scope_app=None)
        for uid in list(self.m._ws):
            self.m._ws.pop(uid)
        self.calls.clear()

    def post(self, **kw):
        return self.http.post("/mcp/api/design/workspace", **kw)

    def test_succes(self):
        r = self.post(json={"spec_id": 12})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(set(body), {"url", "target", "workspace"})
        self.assertRegex(body["url"], r"^https://lab\.test/ws/alice/\?workspace=/tmp/lab-ws/conversation\.code-workspace"
                                      r"&ticket=[\w-]{43}$")
        self.assertEqual(body["target"], "conversation")
        w = body["workspace"]
        self.assertEqual((w["open"], w["mode"], w["app"], w["spec_id"], w["opened_by"], w["github_token"], w["git_identity"]),
                         (True, "conception", None, 12, "alice", False, False))
        self.assertEqual(self.calls, [], "ni oauth-hub, ni GitHub, ni work-clone.sh")

    def test_spec_id_refuse(self):
        for body in ({}, {"spec_id": None}, {"spec_id": "12"}, {"spec_id": 12.0}, {"spec_id": 12.5},
                     {"spec_id": True}, {"spec_id": False}, {"spec_id": 0}, {"spec_id": -1},
                     {"spec_id": 2 ** 63}, {"spec_id": [12]}, {"spec_id": {"id": 12}}, {"id": 12}):
            r = self.post(json=body)
            self.assertEqual(r.status_code, 400, body)
            self.assertEqual((r.json()["error"], r.json()["field"]), ("invalid", "spec_id"), body)
        r = self.http.post("/mcp/api/design/workspace")       # aucun corps
        self.assertEqual((r.status_code, r.json()["error"], r.json()["field"]), (400, "invalid", "spec_id"))
        for raw in (b"{", b"[12]", b"12"):
            r = self.post(content=raw, headers={"Content-Type": "application/json"})
            self.assertEqual((r.status_code, r.json()["error"]), (400, "invalid"), raw)
        self.assertIsNone(self.m.get("alice"), "un spec_id refusé ne doit rien lancer")

    def test_gardes_d_appelant(self):
        self.who["uid"] = "visiteur"                       # hors de « developers »
        self.assertEqual(self.post(json={"spec_id": 1}).status_code, 403)
        self.who["uid"] = "carol"                          # dans « developers », pas inscrit
        r = self.post(json={"spec_id": 1})
        self.assertEqual((r.status_code, r.json()["error"]), (409, "not_initialized"))
        self.who["uid"] = ""                               # sans appelant
        self.assertEqual(self.post(json={"spec_id": 1}).status_code, 401)
        self.assertEqual(self.http.delete("/mcp/api/design/workspace").status_code, 401)
        self.who.update(uid="alice", scope_app="zzapp")    # jeton d'espace (entrée MCP) : jamais
        r = self.post(json={"spec_id": 1})
        self.assertEqual((r.status_code, r.json()["error"]), (403, "forbidden"))
        self.assertEqual(self.http.delete("/mcp/api/design/workspace").status_code, 403)
        self.assertEqual(self.m._ws, {})

    def test_superutilisateur_pour_lui_meme(self):
        self.who["uid"] = "zzroot"
        r = self.post(json={"spec_id": 5, "as": "alice", "uid": "alice"})   # champs étrangers ignorés
        self.assertEqual(r.status_code, 200)
        self.assertRegex(r.json()["url"], r"^https://lab\.test/ws/zzroot/\?workspace=")
        self.assertEqual(set(self.m._ws), {"zzroot"})
        r = self.http.post("/mcp/api/design/workspace?as=alice", json={"spec_id": 5})
        self.assertRegex(r.json()["url"], r"^https://lab\.test/ws/zzroot/")

    def test_jamais_github_not_linked(self):
        async def not_linked(token, need_repo_scope=False):
            from labmcp.oauthhub import HubError
            raise HubError("not_linked", "non relié")
        saved = self.engine.hub.github_token
        self.engine.hub.github_token = not_linked
        try:
            self.assertEqual(self.post(json={"spec_id": 3}).status_code, 200)
        finally:
            self.engine.hub.github_token = saved

    def test_delete(self):
        r = self.http.delete("/mcp/api/design/workspace")
        self.assertEqual((r.status_code, r.json()), (200, {"closed": False}))
        # Un espace ouvert sur un projet n'est jamais fermé par cette route.
        self.assertEqual(self.http.post("/mcp/api/projects/zzapp/workspace").status_code, 200)
        r = self.http.delete("/mcp/api/design/workspace")
        self.assertEqual((r.status_code, r.json()), (200, {"closed": False}))
        self.assertEqual(self.m.get("alice").mode, "projet")
        # En conception : fermé.
        self.post(json={"spec_id": 12})
        r = self.http.delete("/mcp/api/design/workspace")
        self.assertEqual((r.status_code, r.json()), (200, {"closed": True}))
        self.assertIsNone(self.m.get("alice"))
        # Et la route de fermeture d'un projet ne ferme pas une conception.
        self.post(json={"spec_id": 12})
        r = self.http.delete("/mcp/api/projects/zzapp/workspace")
        self.assertEqual(r.json(), {"app": "zzapp", "closed": False})
        self.assertEqual(self.m.get("alice").mode, "conception")

    def test_objet_workspace_partout(self):
        # Projet : « mode: projet », pas de spec_id, le reste inchangé.
        r = self.http.post("/mcp/api/projects/zzapp/workspace")
        w = r.json()["workspace"]
        self.assertEqual(set(w), {"open", "mode", "app", "opened_by", "opened_at", "last_activity",
                                  "github_token", "git_identity"})
        self.assertEqual((w["mode"], w["app"]), ("projet", "zzapp"))
        me = self.http.get("/mcp/api/me").json()["workspace"]
        self.assertEqual((me["mode"], me["app"]), ("projet", "zzapp"))
        self.assertTrue(self.engine._item("zzapp", {})["workspace"]["open"])
        # Conception.
        self.post(json={"spec_id": 12})
        me = self.http.get("/mcp/api/me").json()["workspace"]
        self.assertEqual(set(me), {"open", "mode", "app", "spec_id", "opened_by", "opened_at", "last_activity",
                                   "github_token", "git_identity"})
        self.assertEqual((me["mode"], me["app"], me["spec_id"]), ("conception", None, 12))
        self.assertEqual(self.engine._item("zzapp", {})["workspace"], {"open": False})
        self.who["uid"] = "zzroot"
        devs = {d["uid"]: d["workspace"] for d in self.http.get("/mcp/api/devs").json()["devs"]}
        self.assertEqual((devs["alice"]["mode"], devs["alice"]["spec_id"]), ("conception", 12))
        self.assertEqual(devs["bob"], {"open": False})
        me = self.http.get("/mcp/api/me?as=alice").json()["workspace"]
        self.assertEqual(me["mode"], "conception")

    def test_aucun_outil_mcp_nouveau(self):
        from labmcp import mcp_entry
        for op in ("design_workspace_open", "design_workspace_close"):
            self.assertNotIn(op, mcp_entry.TOOL_OPS.values())
            self.assertNotIn(op, engine_module.WS_OPS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
