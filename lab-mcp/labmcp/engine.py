"""Le moteur — TOUTES les fonctions du lab multi-dev, une seule fois (contrat I5).

Les deux entrées (outils MCP de `mcp_entry.py`, routes de `web.py`) n'ont aucune
logique : elles lisent leurs arguments et appellent `Engine.call(op, appelant, …)`.
Ce qui est rendu, ce qui est refusé et ce qui est journalisé se décide ici, donc
à l'identique des deux côtés.

Chaque opération est une méthode `op_<nom>(self, c: Caller, …)` qui rend un objet
JSON ou lève `LabError` (format d'erreur unique, errors.py).

Règles d'autorisation, appliquées par `_app` à toute opération prenant un projet :
le projet doit exister ET appartenir à l'appelant, sauf pour le superutilisateur.
« Inconnu » et « à un autre » donnent la même erreur (`not_found`) : on ne peut
pas énumérer les projets des autres. Un jeton d'espace de travail vaut son dev,
limité au projet ouvert et aux opérations de `WS_OPS`.

(chantier « relais », I2–I5) Un DÉLÉGUÉ (`.delegations`, registry.delegates) agit aussi sur les
projets qui lui sont délégués, mais seulement par les opérations de `DELEGATE_OPS` (`WS_DELEGATE_OPS`
pour le jeton de son espace) ; toute autre opération y rend le même `not_found` qu'un projet
inconnu. Il travaille dans SON espace (`ws-<délégué>`), SON clone et à SON adresse d'essai — celui
du propriétaire n'est jamais touché.
"""
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import dataclasses
import datetime
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sys
import tempfile
import time
from typing import Any

import anyio
import httpx

from . import auto as auto_mod, preview, procs, seed as seed_rules, smtp, sqlconsole
from .auth import RELAIS_CLIENT_ID, Authenticator, Caller
from .config import Config
from .errors import LabError
from .github import Github, GithubError, parse_repo_url
from .jobs import Job, JobManager, QueueFull, PREVIEW_KINDS
from .oauthhub import HubError, OAuthHub
from .registry import Registry, valid_app, valid_uid
from .access import Access
from .firewall import Firewall
from .pgadmin import PgAdminManager
from .workspaces import TARGETS as WS_TARGETS, WorkspaceManager, valid_spec_id

audit_log = logging.getLogger("lab-mcp.audit")
log = logging.getLogger("lab-mcp")

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,38}[a-z0-9]$")
SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")
KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
SERVICE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$")
GROUP_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
JOB_RE = re.compile(r"^[0-9a-f]{16}$")
APP_TYPES = {"django": "3", "django-angular": "4", "angular": "5"}
MAX_LOG_LINES = 4000
# (modules, contrat modules v1, I4)
MODULE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
MODULES_MAX = 20
SETTING_MAX = 4096
MODULES_JOB_TIMEOUT = 6 * 3600     # plusieurs déploiements à la suite ; un seul déploiement : 3 h

# Ce qu'un jeton d'espace de travail peut appeler (I5) — sur SON projet seulement.
# (v8) `sql` en fait partie : c'est le projet du dev, l'IA qui y travaille doit pouvoir lire sa base —
# même exécution que pour lui (rôle dev_<uid> du propriétaire, schéma du projet).
# (v9) `smtp_status` : quel profil SMTP est rattaché au projet (identifiant et libellé, aucun secret).
# (v11) `env_get` : lire la valeur d'une de SES variables, une à la fois.
# (essai-dev) `preview_*` : l'adresse d'essai se construit depuis l'espace (commande `lab-essai`).
WS_OPS = frozenset({"me", "project", "logs", "env_list", "env_get", "env_set", "env_unset", "deploy", "run_tests",
                    "job", "sql", "smtp_status", "preview_deploy", "preview_status", "preview_stop",
                    "preview_e2e"})

# (relais, I3) Ce qu'un DÉLÉGUÉ peut faire sur un projet qui lui est délégué — par son jeton Keycloak
# (entrée web ou MCP) ; et par le jeton de SON espace. Toute autre opération : `not_found` (projet
# indistinct d'un projet inconnu) ou, pour le jeton d'espace, `forbidden` (comme aujourd'hui).
DELEGATE_OPS = frozenset({"project", "logs", "env_list", "run_tests", "job", "commits", "preview_deploy",
                          "preview_status", "preview_stop", "preview_e2e", "workspace_open", "workspace_close", "open_ticket"})
WS_DELEGATE_OPS = frozenset({"me", "project", "logs", "env_list", "run_tests", "job", "preview_deploy",
                             "preview_status", "preview_stop", "preview_e2e"})
SUPERUSER_ONLY = "Réservé au superutilisateur."
RELAIS_REASON_MAX = 200
STATE_MAX = 256 * 1024
# (relais-campagne, contrat v1, I1/I3) campagne du relais : bornes et messages FIXES du contrat.
CAMPAIGN_BUDGET_DEFAULT, CAMPAIGN_BUDGET_MAX = 15, 40
CAMPAIGN_SPEC_KEYS = {"spec_id": 64, "fingerprint": 128, "title": 200, "cahier_des_charges_md": None, "lots_md": None}
CAMPAIGN_TEXTS_MAX = 512 * 1024           # les deux textes ensemble, en octets UTF-8
CAMPAIGN_FILE_MAX = 4 * 1024 * 1024       # lecture de demande.json (textes échappés compris)
CAMPAIGN_MSG = {
    "app": "Nom d'app invalide.",
    "budget": "budget : un entier de 1 à 40.",
    "spec": "Spécification invalide ou trop grande (512 Kio au plus).",
    "not_found": "Projet inconnu ou non délégué au relais.",
    "suspended": "Le relais est suspendu.",
    "busy": "Une campagne est déjà demandée ou en cours.",
    "mode": "mode : annuler ou terminer.",
    "none": "Aucune campagne en cours.",
}
_OP: contextvars.ContextVar[str] = contextvars.ContextVar("lab_mcp_op", default="")

# Écart avec GitHub (I5 v8) : cache en mémoire, rafraîchi en arrière-plan.
REMOTE_MAX_AGE = 300      # au plus un rafraîchissement automatique toutes les 5 minutes par projet
REMOTE_MIN_FORCED = 20    # plancher entre deux rafraîchissements DEMANDÉS (?refresh=1, déploiement, webhook)
REMOTE_CONCURRENCY = 2    # jamais plus de deux `app-remote.sh` à la fois : la liste ne doit rien ralentir


def audit(who: str, op: str, app: str, result: str, detail: str = "", via: str = "") -> None:
    """Qui, quoi, quel projet, résultat. Jamais de valeur de variable, de requête SQL ni de jeton."""
    audit_log.info(json.dumps({
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "audit": True, "user": who, "via": via, "op": op, "app": app,
        "result": result, "detail": detail[:300],
    }, ensure_ascii=False))


class Engine:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.registry = Registry(cfg.root)
        self.hub = OAuthHub(cfg)
        self.jobs = JobManager()
        self.access = Access(secure_cookies=cfg.public_origin.startswith("https://"))
        self.firewall = Firewall(cfg)
        self.ws = WorkspaceManager(cfg, self.access, self.firewall)
        self.pg = PgAdminManager(cfg, self.access, self.firewall)
        self.authn = Authenticator(cfg, self.registry, self.ws.lookup_token)
        self.smtp = smtp.Store(self.registry.state_dir)
        self._smtp_tested: dict[str, float] = {}    # uid → dernier email d'essai
        self._remote: dict[str, dict] = {}          # app → {reachable, head, deployed, behind, checked_at}
        self._remote_asked: dict[str, float] = {}   # app → dernier rafraîchissement lancé
        self._remote_tasks: set[asyncio.Task] = set()
        self._remote_gate: asyncio.Semaphore | None = None
        # Adresse d'essai (essai-dev) : rien n'est gardé ici — l'état se relit par `app-preview.sh status`.
        self._preview_lock: asyncio.Lock | None = None    # un `up` ou un `down` lancé par le moteur à la fois
        self._preview_task: asyncio.Task | None = None    # veille du terme
        self._preview_err: dict[str, str] = {}            # uid → dernière erreur de veille déjà journalisée
        self._preview_targets: dict[str, str] = {}        # job_id → adresse visée (propriétaire ou délégué)
        self._delegations_lock: asyncio.Lock | None = None   # une écriture de .delegations à la fois
        self.auto = auto_mod.Auto(cfg, self.registry.state_dir)   # tâches de nuit (automatisation-ui)

        def job_done(job: Job) -> None:
            audit(job.owner, f"job:{job.kind}", job.app, "ok" if job.state == "succeeded" else "error",
                  f"job {job.id} {job.state} étape={job.result.get('step', '')} sha={job.result.get('sha', '')}")
            if job.kind == "deploy":
                # Ce qui tourne vient peut-être de changer : l'écart avec GitHub est à relire.
                self._remote_refresh(job.app, force=True)
                # Le déploiement a rejoué le test de cloisonnement : son verdict devient le dernier connu.
                verdict = (job.result.get("tests") or {}).get("cloisonnement")
                if job.result.get("ok") and verdict in ("ok", "ko", "absent"):
                    self._tests_write(job.app, verdict, [], "déploiement")

        self.jobs.on_done = job_done
        self.ws.on_idle_close = lambda uid: audit("(moteur)", "workspace_idle_close", "", "ok", f"espace de {uid}")
        self.pg.on_idle_close = lambda uid: audit("(moteur)", "pgadmin_idle_close", "", "ok", f"pgAdmin de {uid}")

    async def startup(self) -> None:
        """Au démarrage du moteur : pare-feu des ponts d'espace, puis fermeture des espaces et
        pgAdmin d'une vie précédente (leurs jetons et sessions, gardés en mémoire, sont morts)."""
        try:
            await self.firewall.ensure(force=True)
            audit("(moteur)", "firewall", "", "ok", f"règles « {self.cfg.ws_bridge_prefix}+ » en place")
        except LabError as exc:
            # Le moteur démarre quand même (tout le reste fonctionne) ; aucune ouverture d'espace
            # ne passera tant que les règles ne peuvent pas être posées.
            audit("(moteur)", "firewall", "", "error", exc.detail)
        await self.ws.reconcile()
        await self.pg.reconcile()
        # Adresses d'essai : le terme ne vit pas dans la mémoire du moteur, il se relit. Ce qui est
        # échu (ou dont le projet a été retiré) pendant que le moteur était arrêté est démonté ici.
        try:
            await self.preview_sweep()
        except Exception:
            log.exception("veille des adresses d'essai : passage de démarrage en échec")
        self._preview_lock = None     # créé dans la boucle de démarrage : la boucle du serveur aura le sien

    # ═════════════════════════════════════════════════════════════════════════
    # Point d'entrée unique des deux entrées
    # ═════════════════════════════════════════════════════════════════════════
    async def call(self, op: str, c: Caller, **kw: Any) -> Any:
        app = str(kw.get("app") or kw.get("name") or "")[:64]
        _OP.set(op)
        try:
            if c.scope_app is not None and op not in (WS_DELEGATE_OPS if c.delegated else WS_OPS):
                raise LabError("forbidden",
                               "Un jeton d'espace de travail ne permet que d'agir sur le projet ouvert "
                               "(état, journaux, variables, base, déploiement, tests, adresse d'essai).")
            result = await getattr(self, "op_" + op)(c, **kw)
        except LabError as exc:
            audit(c.label, op, app, "refused" if exc.refused else "error", f"{exc.code} : {exc.detail}", c.entrance)
            raise
        except HubError as exc:
            err = self._hub_error(exc)
            audit(c.label, op, app, "refused" if err.refused else "error", err.code, c.entrance)
            raise err from None
        except GithubError as exc:
            audit(c.label, op, app, "error", f"github : {exc}", c.entrance)
            raise LabError("upstream", str(exc), service="github") from None
        except Exception as exc:
            # Message générique : un détail d'exception interne n'a rien à faire chez l'appelant.
            audit(c.label, op, app, "error", f"interne:{type(exc).__name__}", c.entrance)
            if "smtp" in op or op in ("database_password", "module_install", "auto_token_put"):
                # Opérations qui manipulent un secret : ni message ni trace d'exception au journal.
                log.error("erreur interne dans %s : %s", op, type(exc).__name__)
            else:
                log.exception("erreur interne dans %s", op)
            raise LabError("failed", f"Erreur interne du moteur ({type(exc).__name__}).") from None
        audit(c.label, op, app, "ok", via=c.entrance)
        return result

    @staticmethod
    def _hub_error(exc: HubError) -> LabError:
        if exc.kind == "not_linked":
            return LabError("github_not_linked", str(exc), connect_url=exc.connect_url)
        if exc.kind == "scope":
            return LabError("github_scope", str(exc), connect_url=exc.connect_url or None)
        return LabError("upstream", str(exc), service="oauth-hub")

    # ── gardes ──────────────────────────────────────────────────────────────
    @staticmethod
    def _member(c: Caller) -> bool:
        """Membre du lab À CET INSTANT : le claim `groups` du jeton porte `developers`, ou superutilisateur
        (son rôle vient de LAB_SUPERUSER, jamais d'un groupe). L'inscription (`.devs`) ne suffit PAS : un
        inscrit retiré du groupe perd l'accès à son prochain jeton (constat sso-lab#45). Un jeton d'espace
        porte `in_developers=True` (son ouverture l'a déjà exigé, et il meurt avec l'espace) ; le relais
        (`lab-relais`) lit le claim `groups` comme tout jeton Keycloak."""
        return bool(c.uid) and (c.in_developers or c.is_superuser)

    def _dev(self, c: Caller) -> str:
        """L'appelant doit être un dev initialisé ET encore membre de `developers` ; rend son uid."""
        if not self._member(c):
            raise LabError("forbidden", "Réservé aux développeurs du lab (membres du groupe « developers »).")
        if not c.initialized:
            raise LabError("not_initialized",
                           "Votre espace de développeur n'est pas encore initialisé (POST /mcp/api/me/init).")
        return c.uid

    def _app(self, c: Caller, app: Any) -> str:
        self._dev(c)
        ok = (valid_app(app) and self.registry.app_exists(app)
              and (c.is_superuser or self.registry.app_owner(app) == c.uid
                   # (relais, I3) délégué : seulement les opérations de DELEGATE_OPS, relu à chaque appel
                   or (_OP.get() in DELEGATE_OPS and self.registry.is_delegate(app, c.uid or "")))
              and (c.scope_app is None or c.scope_app == app))
        if not ok:
            raise LabError("not_found", f"Le projet « {str(app)[:64]} » est inconnu ou ne vous appartient pas.")
        return app

    def _worker(self, c: Caller, app: str) -> str:
        """(relais, I4/I5) uid dont l'ESPACE, le CLONE et l'ADRESSE D'ESSAI servent à cet appelant sur
        ce projet (déjà admis par `_app`) : le propriétaire pour lui-même et pour le superutilisateur
        (comportement d'avant), le délégué pour lui-même — jamais l'un pour l'autre."""
        owner = self.registry.app_owner(app)
        if c.is_superuser or c.uid == owner:
            return owner
        if c.uid and self.registry.is_delegate(app, c.uid):
            return c.uid
        raise LabError("not_found", f"Le projet « {str(app)[:64]} » est inconnu ou ne vous appartient pas.")

    def _as(self, c: Caller, as_uid: str | None) -> str:
        """`?as=<uid>` — réservé au superutilisateur."""
        uid = self._dev(c)
        if not as_uid or as_uid == uid:
            return uid
        if not c.is_superuser:
            raise LabError("forbidden", "« as » est réservé au superutilisateur.")
        if not valid_uid(as_uid) or not self.registry.is_dev(as_uid):
            raise LabError("not_found", f"Développeur « {str(as_uid)[:40]} » inconnu.")
        return as_uid

    def _need_token(self, c: Caller) -> str:
        if not c.token:
            raise LabError("forbidden", "Cette action demande votre connexion personnelle, pas un jeton d'espace de travail.")
        return c.token

    # ── scripts d'I4 ────────────────────────────────────────────────────────
    async def _script(self, name: str, args: list[str], *, stdin: bytes | None = None,
                      timeout: float = 120) -> tuple[int, str, str]:
        if not os.path.isfile(os.path.join(self.cfg.scripts, name)):
            raise LabError("unavailable", f"scripts/{name} n'est pas installé sur ce lab.")
        code, out, err = await procs.run(
            procs.script(self.cfg, name) + args, procs.base_env(self.cfg, self.cfg.quick_lock_timeout),
            cwd=self.cfg.root, stdin=stdin, timeout=timeout)
        if code == procs.LOCK_BUSY:
            raise LabError("busy", "Un déploiement ou une création est en cours sur le lab (verrou occupé) — "
                                   "réessayez dans quelques minutes.")
        return code, out, err

    @staticmethod
    def _last(text: str, n: int = 6) -> str:
        return " | ".join(ln.strip() for ln in text.strip().splitlines()[-n:] if ln.strip())

    async def _status(self, app: str) -> dict:
        code, out, err = await self._script("app-status.sh", [app])
        if code != 0:
            raise LabError("failed", f"app-status.sh a rendu {code} : {self._last(err)}")
        try:
            data = json.loads(out)
        except ValueError:
            raise LabError("failed", "app-status.sh a rendu une sortie illisible.") from None
        return data if isinstance(data, dict) else {}

    # ── écart avec GitHub (I5 v8) ───────────────────────────────────────────
    async def _remote_raw(self, app: str) -> dict | None:
        """`scripts/app-remote.sh <app>` (I4 v8) : une ligne JSON, délai borné, ne prend pas le verrou."""
        if not os.path.isfile(os.path.join(self.cfg.scripts, "app-remote.sh")):
            return None
        code, out, _ = await procs.run(
            procs.script(self.cfg, "app-remote.sh") + [app],
            procs.base_env(self.cfg, self.cfg.quick_lock_timeout), cwd=self.cfg.root, timeout=25)
        if code != 0:
            return None
        try:
            data = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return None
        return data if isinstance(data, dict) else None

    def _remote_refresh(self, app: str, force: bool = False) -> None:
        """Planifie un rafraîchissement EN ARRIÈRE-PLAN — jamais attendu par une requête."""
        now = time.time()
        asked = self._remote_asked.get(app, 0.0)
        if now - asked < (REMOTE_MIN_FORCED if force else REMOTE_MAX_AGE):
            return
        try:
            parse_repo_url(self.registry.repo_url(app))
        except GithubError:
            return                      # pas d'origine GitHub : rien à demander (« no_repo »)
        self._remote_asked[app] = now
        if self._remote_gate is None:
            self._remote_gate = asyncio.Semaphore(REMOTE_CONCURRENCY)

        async def work() -> None:
            assert self._remote_gate is not None
            async with self._remote_gate:
                try:
                    data = await self._remote_raw(app)
                except Exception:
                    data = None
            if data is None:
                return                  # script absent ou en échec : on garde ce qui était connu
            behind = data.get("behind")
            self._remote[app] = {
                "reachable": bool(data.get("reachable")),
                "head": data.get("head") if isinstance(data.get("head"), str) else None,
                "behind": behind if isinstance(behind, int) and not isinstance(behind, bool) else None,
                "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }

        task = asyncio.get_running_loop().create_task(work(), name=f"lab-remote-{app}")
        self._remote_tasks.add(task)
        task.add_done_callback(self._remote_tasks.discard)

    def _github_field(self, app: str, item: dict) -> dict:
        """Le champ `github` d'un projet (forme exacte d'I5 v8), depuis le cache — aucun appel ici."""
        out = {"status": "unknown", "head": None, "behind": None, "checked_at": None}
        try:
            parse_repo_url(item.get("repo_url") or "")
        except GithubError:
            out["status"] = "no_repo"
            return out
        cached = self._remote.get(app)
        if cached is None:
            return out                  # pas encore vérifié : « unknown », checked_at null
        out["checked_at"] = cached["checked_at"]
        if not cached["reachable"]:
            out["status"] = "unreachable"
            return out
        out["head"] = cached["head"]
        if cached["behind"] is not None:
            out["behind"] = cached["behind"]
            out["status"] = "up_to_date" if cached["behind"] == 0 else "behind"
        elif item.get("deployed") is None and item.get("state") in ("never_deployed", "stopped"):
            out["status"] = "not_deployed"   # rien en service
        # sinon : en service, mais la version déployée est inconnue (ou plus dans l'historique)
        return out

    # ── jobs ────────────────────────────────────────────────────────────────
    def _submit(self, kind: str, app: str, launched_by: str, work) -> dict:
        if kind == "modules":
            # (modules) Un job modules n'est refusé que par un autre job modules : `app` y vaut "", comme
            # pour `tests_all`, sans que l'un bloque l'autre (jobs.active_for écarte les jobs modules).
            active = next(iter(self.jobs.active("modules")), None)
            if active:
                raise LabError("job_exists", "Une installation de modules est déjà en file ou en cours.",
                               job_id=active.id)
        active = None if kind == "modules" else self.jobs.active_for(app, preview=(kind in PREVIEW_KINDS))
        if active:
            what = f"pour « {app} »" if app else "(lancement de tous les tests de cloisonnement)"
            raise LabError("job_exists", f"Un job est déjà en file ou en cours {what}.", job_id=active.id)
        try:
            job = self.jobs.submit(kind, app, launched_by, work)
        except QueueFull:
            raise LabError("queue_full", "Trop de jobs en attente sur le lab — réessayez plus tard.") from None
        return {"job_id": job.id, "kind": kind, "app": app, "state": job.state, "jobs_ahead": self.jobs.position(job)}

    def _chain(self, chain_args: list[str], token: str = "", seed: dict | None = None,
               settings: dict | None = None, timeout: float = 3 * 3600):
        """Travail d'un job : un enchaînement lancé PAR lab-lock.sh (chain.py).

        `seed` (création seulement) : comme le jeton, la graine vit dans la fermeture du job, de sa
        mise en file à sa fin. Elle est remise à la chaîne par un FICHIER 0600 dont seul le chemin
        passe (LAB_MCP_SEED_FILE) : jamais un argument (lisible par `ps`), jamais le journal.
        `settings` (modules seulement) : les réglages fournis, par la même voie (LAB_MCP_SETTINGS_FILE)."""
        cfg = self.cfg

        async def work(job: Job) -> dict:
            fd, result_path = tempfile.mkstemp(prefix="lab-mcp-", suffix=".json")
            os.close(fd)
            os.unlink(result_path)
            seed_path = ""
            if seed is not None:
                fd, seed_path = tempfile.mkstemp(prefix="lab-mcp-seed-", suffix=".json")   # créé en 0600
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(seed, fh)
            settings_path = ""
            if settings:
                fd, settings_path = tempfile.mkstemp(prefix="lab-mcp-settings-", suffix=".json")   # 0600
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(settings, fh)
            env = procs.base_env(cfg, cfg.job_lock_timeout)
            env.update({
                "LAB_ROOT": cfg.root,
                "PYTHONPATH": os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "LAB_MCP_RESULT_FILE": result_path,
                "GITHUB_API_URL": cfg.github_api, "GITHUB_WEB_URL": cfg.github_web,
                "LAB_HOOK_BASE": f"{cfg.public_url}/api/hooks/github",
            })
            if token:
                env["LAB_GIT_TOKEN"] = token
            if seed_path:
                env["LAB_MCP_SEED_FILE"] = seed_path
            if settings_path:
                env["LAB_MCP_SETTINGS_FILE"] = settings_path
            argv = procs.script(cfg, "lab-lock.sh") + [sys.executable, "-m", "labmcp.chain", *chain_args]
            try:
                code, _, err = await procs.run(argv, env, cwd=cfg.root, timeout=timeout, on_line=job.add_line)
            finally:
                # La chaîne les a déjà supprimés en les lisant ; ceci couvre « verrou occupé » et l'échec.
                for path in (seed_path, settings_path):
                    if path:
                        with contextlib.suppress(OSError):
                            os.unlink(path)
            result: dict = {}
            try:
                with open(result_path, encoding="utf-8") as fh:
                    result = json.load(fh)
            except (OSError, ValueError):
                pass
            finally:
                with contextlib.suppress(OSError):
                    os.unlink(result_path)
            if not result:
                if code == procs.LOCK_BUSY:
                    result = {"ok": False, "step": "lock",
                              "error": f"verrou de déploiement toujours occupé après {cfg.job_lock_timeout} s — "
                                       "rien n'a été lancé, recommencez plus tard"}
                else:
                    result = {"ok": False, "step": "interne",
                              "error": f"l'enchaînement s'est arrêté sans résultat (code {code}) {err}".strip()}
            result["exit_code"] = code
            return result

        return work

    # ═════════════════════════════════════════════════════════════════════════
    # Identité, initialisation
    # ═════════════════════════════════════════════════════════════════════════
    async def op_me(self, c: Caller, as_uid: str | None = None) -> dict:
        if as_uid and as_uid != c.uid:
            uid = self._as(c, as_uid)
            subject = dataclasses.replace(c, username=uid, uid=uid, is_superuser=self.registry.is_superuser(uid),
                                          in_developers=True, initialized=True, token="")
        else:
            subject = c
        reason = None
        if subject.uid is None:
            reason = "invalid_uid"
        elif not self._member(subject):
            reason = "not_in_developers"
        out: dict = {
            "username": subject.username, "uid": subject.uid, "is_superuser": subject.is_superuser,
            "eligible": reason is None, "ineligible_reason": reason, "initialized": subject.initialized,
            "github_linked": None, "github": None, "database": None,
            "mcp_url": self.cfg.public_url, "oauth_hub_url": f"{self.cfg.public_origin}/oauth-hub/",
            "workspace": None,
            "pgadmin": {"open": bool(subject.uid) and self.pg.is_open(subject.uid)},
            "scope_app": c.scope_app, "viewed_as": subject.uid if subject is not c else None,
            "remaining": [],
        }
        if reason is None and not subject.initialized:
            out["remaining"].append({"step": "init", "detail": "Initialisation à lancer (POST /mcp/api/me/init)."})
        if subject.initialized and subject.uid:
            out["database"] = {"host": "postgres", "name": f"dev_{subject.uid}", "user": f"dev_{subject.uid}"}
            ws = self.ws.get(subject.uid)
            out["workspace"] = ws.view() if ws else {"open": False}
        if reason is None and subject.token:
            try:
                gh = await self.hub.status(subject.token)
                out["github_linked"] = gh["linked"]
                out["github"] = {"account": gh["account"], "scope": gh["scope"], "connect_url": gh["connect_url"]}
                if not gh["linked"]:
                    out["remaining"].append({
                        "step": "link_github", "url": gh["connect_url"] or out["oauth_hub_url"],
                        "detail": "Reliez votre compte GitHub dans oauth-hub (obligatoire pour créer un projet, "
                                  "ouvrir un ticket et ouvrir l'éditeur)."})
            except HubError as exc:
                # L'état est INCONNU — pas « non relié ».
                out["github"] = {"error": str(exc)}
        return out

    async def op_me_init(self, c: Caller) -> dict:
        """Tout ce qui ne demande pas le dev : inscription, base, dossiers. Idempotente, synchrone."""
        if c.uid is None:
            raise LabError("forbidden",
                           f"L'identifiant « {c.username} » n'a pas la forme d'un compte de développeur "
                           "(minuscules et chiffres, commençant par une lettre) — rien n'a été créé.")
        if not c.in_developers:
            raise LabError("forbidden", "Votre compte n'est pas membre du groupe « developers » — rien n'a été créé.")
        uid = c.uid
        steps: list[dict] = []
        if self.registry.is_dev(uid):
            steps.append({"name": "enroll", "done": True, "detail": "déjà inscrit"})
        else:
            # Contrôle qui fait foi (annuaire, pas le jeton), en lecture seule d'abord :
            # un refus ne doit rien avoir créé.
            code, out, err = await self._script("dev-enroll.sh", ["--check", uid], timeout=60)
            if code != 0:
                raise LabError("forbidden", "Inscription refusée — rien n'a été créé : " + (self._last(err or out, 3) or f"code {code}"))
            code, out, err = await self._script("dev-enroll.sh", [uid], timeout=300)
            if code != 0 or not self.registry.is_dev(uid):
                raise LabError("failed", "dev-enroll.sh a échoué : " + (self._last(err or out, 4) or f"code {code}"))
            steps.append({"name": "enroll", "done": True, "detail": f"inscrit ; base dev_{uid} provisionnée"})
        try:
            os.makedirs(self.ws.home(uid), mode=0o700, exist_ok=True)
            os.chmod(os.path.join(self.cfg.work_dir, uid), 0o700)
            steps.append({"name": "workdir", "done": True, "detail": "dossier de travail et maison prêts"})
        except OSError as exc:
            raise LabError("unavailable", f"Dossier de travail inaccessible ({self.cfg.work_dir}) : {exc.strerror}") from None
        me = await self.op_me(dataclasses.replace(c, initialized=True, is_superuser=self.registry.is_superuser(uid)))
        me["steps"] = steps
        return me

    # ── profils SMTP (I10) ───────────────────────────────────────────────────
    def _smtp_marker(self, app: str) -> str | None:
        """Profil rattaché à un projet : le marqueur LAB_SMTP_PROFILE de son .env (posé par app-smtp.sh)."""
        marker = self.registry.app_env(app, "LAB_SMTP_PROFILE")
        return marker if smtp.ID_RE.fullmatch(marker or "") else None

    def _smtp_projects(self, uid: str) -> dict[str, list[str]]:
        attached: dict[str, list[str]] = {}
        for app in self.registry.apps_of(uid):
            marker = self._smtp_marker(app)
            if marker:
                attached.setdefault(marker, []).append(app)
        return attached

    def _smtp_stale(self, app: str, marker: str | None, doc: dict, status: dict) -> bool:
        """Le projet tourne-t-il avec une ancienne version du profil rattaché ?

        Vrai si quelque chose est en service ET que : le profil a été modifié depuis qu'il a été
        écrit dans le projet (compteur `rev`), ou qu'il y a été écrit sans être encore entré en
        service. « Entré en service » se sait de deux façons : un redémarrage demandé ici a réussi
        (`applied_at`), ou un déploiement RÉUSSI est postérieur à l'écriture (`at` rendu par
        app-status.sh — vrai aussi pour un déploiement lancé hors du moteur).
        Sans trace d'écriture par le moteur (marqueur posé à la main) : on ne sait pas, donc faux.
        """
        record = (doc.get("applied") or {}).get(app)
        profile = (doc.get("profiles") or {}).get(marker or "")
        if not marker or not profile or not record or record.get("profile") != marker:
            return False
        if not status.get("services"):
            return False                              # rien ne tourne : rien n'est « ancien »
        if record.get("rev") != profile.get("rev", 1):
            return True
        if record.get("applied_at"):
            return False
        try:
            deployed_at = datetime.datetime.fromisoformat(str(status.get("at"))).timestamp()
        except (TypeError, ValueError):
            return True
        return deployed_at <= float(record.get("written_at") or 0)

    def _smtp_of(self, app: str, status: dict | None = None) -> dict:
        marker = self._smtp_marker(app)
        label, stale = None, False
        if marker:
            try:
                doc = self.smtp.read(self.registry.app_owner(app))
                label = (doc["profiles"].get(marker) or {}).get("label")
                stale = self._smtp_stale(app, marker, doc, status or {})
            except LabError:
                pass
        out = {"profile": marker, "label": label}
        if status is not None:                        # `stale` : détail d'un projet seulement (I10)
            out["stale"] = stale
        return out

    def _smtp_get(self, uid: str, pid: Any) -> tuple[dict, dict]:
        doc = self.smtp.read(uid)
        if not isinstance(pid, str) or pid not in doc["profiles"]:
            raise LabError("not_found", "Profil SMTP inconnu.")
        return doc, doc["profiles"][pid]

    async def op_smtp_list(self, c: Caller, as_uid: str | None = None) -> dict:
        uid = self._as(c, as_uid)
        attached = self._smtp_projects(uid)
        return {"profiles": [smtp.public(pid, p, attached.get(pid, [])) for pid, p in self.smtp.load(uid).items()]}

    async def op_smtp_create(self, c: Caller, data: dict) -> dict:
        uid = self._dev(c)
        self._need_token(c)
        doc = self.smtp.read(uid)
        if len(doc["profiles"]) >= smtp.MAX_PROFILES:
            raise LabError("invalid", f"Au plus {smtp.MAX_PROFILES} profils SMTP par développeur.")
        profile = smtp.validate(data if isinstance(data, dict) else {})
        profile["rev"] = 1
        pid = smtp.Store.new_id(doc["profiles"])
        doc["profiles"][pid] = profile
        self.smtp.write(uid, doc)
        return smtp.public(pid, profile, [])

    async def op_smtp_update(self, c: Caller, profile_id: str, data: dict) -> dict:
        uid = self._dev(c)
        self._need_token(c)
        doc, current = self._smtp_get(uid, profile_id)
        rev = int(current.get("rev", 1))
        updated = smtp.validate(data if isinstance(data, dict) else {}, base=current)
        changed = updated != {k: v for k, v in current.items() if k != "rev"}
        updated["rev"] = rev + 1 if changed else rev
        doc["profiles"][profile_id] = updated
        self.smtp.write(uid, doc)
        attached = self._smtp_projects(uid).get(profile_id, [])
        out = smtp.public(profile_id, updated, attached)
        # Projets qui tournent encore avec l'ancienne version : même calcul que `smtp.stale` du détail.
        stale = []
        for app in attached:
            try:
                status = await self._status(app)
            except LabError:
                status = {}
            if self._smtp_stale(app, profile_id, doc, status):
                stale.append(app)
        out["stale_projects"] = stale
        return out

    async def op_smtp_delete(self, c: Caller, profile_id: str) -> dict:
        uid = self._dev(c)
        self._need_token(c)
        doc, _ = self._smtp_get(uid, profile_id)
        attached = self._smtp_projects(uid).get(profile_id, [])
        if attached:
            raise LabError("smtp_in_use", "Ce profil est rattaché à des projets : détachez-le d'abord.",
                           projects=attached)
        del doc["profiles"][profile_id]
        self.smtp.write(uid, doc)
        return {"deleted": True}

    async def op_smtp_test(self, c: Caller, profile_id: str) -> dict:
        """Email d'essai — UNIQUEMENT vers l'adresse du compte de l'appelant : le lab ne sert pas à
        écrire à une adresse arbitraire."""
        uid = self._dev(c)
        self._need_token(c)
        _, profile = self._smtp_get(uid, profile_id)
        if not smtp.EMAIL_RE.fullmatch(c.email or ""):
            raise LabError("invalid", "Votre compte du lab n'a pas d'adresse email : aucun destinataire pour l'essai.")
        wait = smtp.TEST_INTERVAL_S - (time.time() - self._smtp_tested.get(uid, 0.0))
        if wait > 0:
            raise LabError("rate_limited", f"Un email d'essai toutes les {smtp.TEST_INTERVAL_S} s : réessayez dans "
                                           f"{int(wait) + 1} s.", retry_after=int(wait) + 1)
        self._smtp_tested[uid] = time.time()
        try:
            await asyncio.wait_for(
                anyio.to_thread.run_sync(smtp.send_test, profile, c.email, profile["label"], self.cfg.domain),
                timeout=smtp.TEST_DEADLINE_S + 3)
        except asyncio.TimeoutError:
            raise LabError("smtp_error", f"délai de {smtp.TEST_DEADLINE_S} s dépassé : le serveur ne répond pas") from None
        return {"sent": True, "to": c.email}

    async def op_smtp_status(self, c: Caller, app: str) -> dict:
        self._app(c, app)
        return self._smtp_of(app)

    async def op_project_smtp(self, c: Caller, app: str, profile: Any, apply: str = "next_deploy") -> dict:
        """Rattache (ou détache) un profil : propriétaire du projet seulement, avec un profil À LUI."""
        uid = self._dev(c)
        self._app(c, app)
        self._need_token(c)
        if self.registry.app_owner(app) != uid:
            raise LabError("forbidden", "Seul le propriétaire du projet choisit son profil SMTP.")
        if apply not in ("now", "next_deploy"):
            raise LabError("invalid", "apply : « now » ou « next_deploy ».")
        doc = self.smtp.read(uid)
        if profile is None:
            code, out, err = await self._script("app-smtp.sh", [app, "clear"])
        else:
            doc, chosen = self._smtp_get(uid, profile)
            # Le profil entier, mot de passe compris, sur STDIN : rien sur la ligne de commande.
            line = json.dumps({"id": profile, "host": chosen["host"], "port": chosen["port"],
                               "security": chosen["security"], "username": chosen["username"],
                               "password": chosen.get("password") or "", "from_email": chosen["from_email"]},
                              ensure_ascii=False)
            code, out, err = await self._script("app-smtp.sh", [app, "set"], stdin=(line + "\n").encode("utf-8"))
        if code != 0:
            # La sortie du script n'est pas relayée : seul son code l'est.
            raise LabError("failed", f"app-smtp.sh a échoué (code {code}) : la configuration du projet n'a pas changé.")
        # Trace de ce qui vient d'être écrit dans le projet : quelle version du profil, et quand.
        if profile is None:
            doc["applied"].pop(app, None)
        else:
            doc["applied"][app] = {"profile": profile, "rev": int(doc["profiles"][profile].get("rev", 1)),
                                   "written_at": time.time(), "applied_at": None}
        self.smtp.write(uid, doc)
        applied = False
        if apply == "now":
            status = await self._status(app)
            if status.get("services"):          # rien en service : il n'y a rien à redémarrer
                code, out, err = await self._script("app-restart.sh", [app], timeout=300)
                if code != 0:
                    # app-restart.sh ne manipule aucun secret : sa raison peut être dite. Cas attendu :
                    # l'image étiquetée n'est plus celle qui tourne (déploiement refusé par un test
                    # rouge) — il refuse alors de démarrer du code qui n'a pas passé les tests.
                    reason = self._last(err or out, 2) or f"code {code}"
                    raise LabError("failed", "Les variables sont posées, mais le projet n'a pas été redémarré : "
                                             f"{reason} — redéployez d'abord le projet (Déployer) : le déploiement "
                                             "appliquera aussi ces variables.")
                applied = True
                if profile is not None:
                    doc = self.smtp.read(uid)
                    if app in doc["applied"]:
                        doc["applied"][app]["applied_at"] = time.time()
                        self.smtp.write(uid, doc)
        return {"app": app, "profile": profile, "applied": applied}

    # ── ma base : mot de passe, pgAdmin (I9) ─────────────────────────────────
    def _self_initialized(self, c: Caller) -> str:
        """Routes « soi-même » d'I9 : dev initialisé, avec sa connexion personnelle. 403 sinon (I9)."""
        if not c.uid or not c.initialized or not c.token or not self._member(c):
            raise LabError("not_initialized", "Réservé à un développeur initialisé du lab, pour lui-même.", http=403)
        return c.uid

    def _role_passwords(self, uid: str) -> tuple[str, str]:
        return (sqlconsole._password(self.cfg.root, f"DEV_PG_PASSWORD__{uid}"),
                sqlconsole._password(self.cfg.root, f"DEV_GIS_PASSWORD__{uid}"))

    async def op_database_password(self, c: Caller) -> dict:
        """Le mot de passe de SA base. Jamais celui d'un autre (pas de `as`), jamais journalisé."""
        uid = self._self_initialized(c)
        password, gis_password = self._role_passwords(uid)
        if not password:
            raise LabError("unavailable", f"Aucun mot de passe enregistré pour le rôle dev_{uid} (infra/dev-roles.env).")
        return {
            "database": {"host": "postgres", "name": f"dev_{uid}", "user": f"dev_{uid}"},
            "gis": {"host": "postgis", "name": f"gis_{uid}", "user": f"dev_{uid}"} if gis_password else None,
            "password": password,
            "gis_password": gis_password or None,
        }

    async def _pg_locked(self) -> bool:
        """PostgreSQL exige-t-il un mot de passe de tous depuis les réseaux Docker ?
        Lu par la commande du lab ; code 0 = verrouillé, tout autre code = non (ou illisible)."""
        code, _, _ = await self._script("dev-db.sh", ["hba-status"], timeout=30)
        return code == 0

    async def op_pgadmin_open(self, c: Caller) -> dict:
        uid = self._self_initialized(c)
        if not await self._pg_locked():
            raise LabError(
                "pg_trust_enabled",
                "pgAdmin par développeur indisponible : PostgreSQL accepte encore le rôle d'administration "
                "sans mot de passe depuis les réseaux du lab. À ouvrir une fois ce réglage retiré par "
                "l'administrateur.")
        _, gis_password = self._role_passwords(uid)
        servers = [{"name": f"Ma base ({uid})", "host": "postgres", "port": 5432,
                    "database": f"dev_{uid}", "user": f"dev_{uid}"}]
        if gis_password:
            # 5433 : port du relais vers l'instance PostGIS (préenregistré, le dev n'a rien à saisir).
            servers.append({"name": f"Ma base SIG ({uid})", "host": "postgis", "port": 5433,
                            "database": f"gis_{uid}", "user": f"dev_{uid}"})
        ticket = await self.pg.open(uid, servers)
        return {"url": f"{self.cfg.public_origin}/pg/{uid}/?ticket={ticket}",
                "servers": [{"name": s["name"], "host": s["host"], "database": s["database"], "user": s["user"]}
                            for s in servers]}

    async def op_pgadmin_close(self, c: Caller) -> dict:
        uid = self._self_initialized(c)
        return {"closed": await self.pg.close(uid)}

    async def op_groups(self, c: Caller) -> dict:
        """Groupes qu'un dev peut choisir pour cloisonner un projet : nom + libellé, rien d'autre."""
        self._dev(c)
        return {"groups": [{"name": g, "label": g.replace("_", " ").replace("-", " ").capitalize()}
                           for g in self.registry.lab_groups()]}

    async def op_devs(self, c: Caller) -> dict:
        self._dev(c)
        if not c.is_superuser:
            raise LabError("forbidden", "Réservé au superutilisateur.")
        devs = []
        for uid in self.registry.devs():
            ws = self.ws.get(uid)
            devs.append({"uid": uid, "is_superuser": self.registry.is_superuser(uid),
                         "projects": len(self.registry.apps_of(uid)),
                         "workspace": ws.view() if ws else {"open": False}})
        return {"devs": devs}

    # ═════════════════════════════════════════════════════════════════════════
    # Projets
    # ═════════════════════════════════════════════════════════════════════════
    def _item(self, app: str, status: dict, viewer: str | None = None, superuser: bool = False) -> dict:
        """`viewer` : celui pour qui l'élément est rendu (champ `access`, relais I3, et l'espace qu'il
        ouvrirait — `ws-<délégué>` pour un délégué, sinon celui du propriétaire)."""
        owner = self.registry.app_owner(app)
        back, front = self.registry.ports().get(app, ("", ""))
        services = status.get("services") or []
        running = sum(1 for s in services if s.get("state") == "running")
        deployed = None
        if status.get("sha"):
            deployed = {"sha": status.get("sha"), "at": status.get("at"), "tests": status.get("tests")}
        if services and running == len(services):
            state = "running"
        elif running:
            state = "partial"
        else:
            state = "stopped" if (services or deployed) else "never_deployed"
        if viewer == owner:
            access = "owner"
        elif superuser:
            access = "superuser"
        else:
            access = "delegate"
        ws = self.ws.get(viewer if access == "delegate" and viewer else owner)
        origin = self.cfg.public_origin
        front_path, api_path = self.registry.caddy_paths(app)
        item = {
            "name": app, "owner": owner, "access": access,
            # (v10) Nature du projet : c'est son EMPLACEMENT réel qui décide, pas une liste de noms —
            # une application vit dans deploiement/, un outil du lab à la racine du dépôt.
            "kind": "application" if self.registry.in_deploiement(app) else "outil",
            "repo_url": self.registry.repo_url(app) or None,
            # Chemins LUS dans les labels Caddy de l'app (registry.caddy_paths), comme la page 404 :
            # une app historique peut servir un autre chemin que son nom (analyse-lora → /lora/).
            "urls": {"app": f"{origin}{front_path}" if front_path else None,
                     "api": f"{origin}{api_path}" if api_path else None},
            "ports": {"backend": int(back) if back.isdigit() else None,
                      "frontend": int(front) if front.isdigit() else None},
            "state": state, "deployed": deployed,
            "workspace": {"open": bool(ws and ws.app == app)},
        }
        item["github"] = self._github_field(app, item)
        # (v11) Vitrine publique et dernier test de cloisonnement connu.
        showcase = self.registry.showcase()
        item["showcased"] = app in showcase
        item["description"] = (showcase.get(app) or None) if app in showcase else None
        item["tests"] = {"cloisonnement": self._tests_field(app, status)}
        return item

    # ── résultats des tests de cloisonnement (v11) ──────────────────────────
    def _tests_path(self, app: str) -> str:
        return os.path.join(self.registry.state_dir(), "tests", app + ".json")

    def _tests_write(self, app: str, verdict: str, cases: list[dict], origin: str) -> None:
        """Dernier lancement du test de cloisonnement d'un projet — le moteur est le seul à l'écrire."""
        path = self._tests_path(app)
        try:
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            tmp = f"{path}.{secrets.token_hex(4)}.tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"verdict": verdict, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                           "cases": [{"title": c.get("title"), "status": c.get("status")} for c in cases],
                           "origin": origin}, fh, ensure_ascii=False)
            os.replace(tmp, path)
        except OSError:
            log.error("résultat de test non enregistré pour %s", app)

    def _tests_field(self, app: str, status: dict) -> dict:
        """`tests.cloisonnement` d'un projet : le plus récent de ce que le moteur a lancé lui-même
        (bouton, MCP, « tout lancer ») et du verdict enregistré par le dernier déploiement."""
        out = {"verdict": "non-lancé", "at": None, "cases": []}
        stamp = 0.0
        try:
            with open(self._tests_path(app), encoding="utf-8") as fh:
                saved = json.load(fh)
            if saved.get("verdict") in ("ok", "ko", "absent", "non-lancé"):
                out = {"verdict": saved["verdict"], "at": saved.get("at"),
                       "cases": [{"title": c.get("title"), "status": c.get("status")}
                                 for c in saved.get("cases") or [] if isinstance(c, dict)]}
                stamp = datetime.datetime.fromisoformat(str(saved.get("at")).replace("Z", "+00:00")).timestamp()
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        # Un déploiement plus récent (lancé ici ou à la main) a rejoué le test : son verdict prime.
        deployed = (status.get("tests") or {}).get("cloisonnement") if isinstance(status.get("tests"), dict) else None
        if deployed in ("ok", "ko", "absent"):
            try:
                at = datetime.datetime.fromisoformat(str(status.get("at")))
                if at.timestamp() > stamp:
                    out = {"verdict": deployed, "at": at.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                           "cases": []}
            except (TypeError, ValueError):
                pass
        return out

    async def _runner_request(self, app: str) -> tuple[int, bytes, str]:
        """Demande à envoyer au runner, composée par scripts/lib/runner_request.py : (code, JSON, raison).
        Le JSON porte les mots de passe des comptes de test — jamais journalisé, jamais rendu."""
        proc = await asyncio.create_subprocess_exec(
            sys.executable, os.path.join(self.registry.root, "scripts", "lib", "runner_request.py"), app,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await proc.communicate()
        return proc.returncode or 0, out, err.decode("utf-8", "replace").strip()[-300:]

    async def _cloisonnement(self, app: str, say) -> dict:
        """Joue le test de cloisonnement d'UN projet sur lab-runner. Rend {verdict, cases, error?}.
        Le runner ne fait qu'un test à la fois sur tout le lab : son 409 s'attend (10 min au plus)."""
        code, request, why = await self._runner_request(app)
        if code == 3:
            # Aucun test dans cette app : ce n'est pas un succès, le verdict le dit.
            self._tests_write(app, "absent", [], "moteur")
            return {"verdict": "absent", "cases": []}
        if code != 0:
            return {"verdict": "non-lancé", "cases": [], "error": f"demande au runner impossible : {why}"}
        for _ in range(60):
            try:
                async with httpx.AsyncClient(timeout=httpx.Timeout(1200, connect=10)) as client:
                    resp = await client.post(f"{self.cfg.runner_url}/run", content=request,
                                             headers={"Content-Type": "application/json"})
            except httpx.HTTPError as exc:
                return {"verdict": "non-lancé", "cases": [], "error": f"lab-runner injoignable ({type(exc).__name__})"}
            if resp.status_code != 409:
                break
            say("   … un autre test est en cours sur le lab, attente")
            await asyncio.sleep(10)
        else:
            return {"verdict": "non-lancé", "cases": [], "error": "lab-runner occupé depuis 10 minutes"}
        try:
            data = resp.json()
        except ValueError:
            data = None
        if resp.status_code != 200 or not isinstance(data, list):
            detail = data.get("error", "") if isinstance(data, dict) else ""
            return {"verdict": "non-lancé", "cases": [],
                    "error": f"lab-runner : HTTP {resp.status_code} {str(detail)[:500]}"}
        if not data:
            # [] du runner = aucun test trouvé. Relayé tel quel, ce serait indiscernable d'un succès.
            self._tests_write(app, "absent", [], "moteur")
            return {"verdict": "absent", "cases": []}
        cases = [{"title": t.get("title"), "status": t.get("status"),
                  "message": str(t.get("message") or "")[:4000], "duration_ms": t.get("durationMs")} for t in data]
        verdict = "ok" if all(c["status"] == "PASSED" for c in cases) else "ko"
        self._tests_write(app, verdict, cases, "moteur")
        return {"verdict": verdict, "cases": cases}

    async def op_projects(self, c: Caller, as_uid: str | None = None, refresh: bool = False) -> dict:
        uid = self._as(c, as_uid)
        superuser = c.is_superuser and not as_uid
        if superuser:
            names = self.registry.all_apps()
        else:
            # (relais, I3) ses projets, et ceux qui lui sont délégués (effectivement : hors suspension)
            names = sorted(set(self.registry.apps_of(uid)) | set(self.registry.delegated_to(uid)))
        gate = asyncio.Semaphore(4)

        async def one(app: str) -> dict:
            async with gate:
                try:
                    return self._item(app, await self._status(app), uid, superuser)
                except LabError:
                    item = self._item(app, {}, uid, superuser)
                    item["state"] = "unknown"
                    return item

        projects = await asyncio.gather(*(one(a) for a in names))
        # Écart avec GitHub : on rend ce qui est connu, et on planifie (sans attendre) la mise à jour
        # de ce qui a plus de 5 minutes — ou de tout, sur demande (?refresh=1).
        for name in names:
            self._remote_refresh(name, force=bool(refresh))
        return {"projects": list(projects), "count": len(projects)}

    async def op_project(self, c: Caller, app: str, refresh: bool = False) -> dict:
        self._app(c, app)
        status = await self._status(app)
        item = self._item(app, status, c.uid, c.is_superuser)
        self._remote_refresh(app, force=bool(refresh))
        where = sqlconsole.target(self.cfg, self.registry, app)
        auto = self._auto_read(app)
        item.update({
            "services": status.get("services") or [],
            # null pour une app historique, encore dans la base partagée (pas de console SQL).
            "database": ({"host": where["host"], "name": where["name"], "user": where["user"],
                          "schema": where["schema"]} if where["per_dev"] else None),
            "auto_deploy": {"enabled": bool(auto.get("enabled")), "available": bool(auto.get("secret"))},
            "smtp": self._smtp_of(app, status),
            "mcp_url": self.cfg.public_url,
        })
        return item

    async def op_check_name(self, c: Caller, name: str) -> dict:
        self._dev(c)
        if not isinstance(name, str) or len(name) > 64 or "\n" in name or name.startswith("-") or not name:
            return {"ok": False, "reasons": ["règle 1 : nom invalide"]}
        code, out, err = await self._script("check-app-name.sh", [name])
        if code == 0:
            return {"ok": True, "reasons": []}
        if code == 1:
            return {"ok": False, "reasons": [ln for ln in out.splitlines() if ln.strip()]}
        raise LabError("failed", f"check-app-name.sh a rendu {code} : {self._last(err)}")

    async def op_create_project(self, c: Caller, name: str, type: str, required_groups: list,
                                visibility: str = "private", seed: Any = None) -> dict:
        uid = self._dev(c)
        if uid in self.cfg.relais_uids:
            raise LabError("forbidden", "Le relais ne crée pas de projet.")
        token_kc = self._need_token(c)
        if not isinstance(name, str) or not NAME_RE.fullmatch(name) or "--" in name:
            raise LabError("invalid", "Nom invalide : 3 à 40 caractères, minuscules, chiffres et tirets.")
        if not isinstance(type, str) or type not in APP_TYPES:   # un objet JSON n'est pas hachable : 400, pas 500
            raise LabError("invalid", "type : « django », « django-angular » ou « angular ».")
        if visibility not in ("private", "public"):
            raise LabError("invalid", "visibility : « private » ou « public ».")
        if (not isinstance(required_groups, list) or not required_groups or len(required_groups) > 10
                or not all(isinstance(g, str) and GROUP_RE.fullmatch(g) for g in required_groups)):
            raise LabError("invalid", "required_groups : au moins un groupe du lab (liste de noms) — un projet "
                                      "sans groupe requis serait ouvert à tout compte du realm.")
        known = self.registry.lab_groups()
        unknown = [g for g in required_groups if known and g not in known]
        if unknown:
            raise LabError("invalid", "Groupe(s) inconnu(s) du lab.", reasons=[f"groupe inconnu : {g}" for g in unknown])
        if seed is not None:
            # Graine d'une spécification (seed.py). Refus AVANT toute création ; revalidée sous le verrou.
            # Ni `detail` ni `reasons` ne citent son contenu (le journal d'audit garde `detail`).
            seed_reasons = seed_rules.validate(seed)
            if seed_reasons:
                raise LabError("invalid", "seed : graine refusée — rien n'a été créé.", reasons=seed_reasons)
            seed = {key: seed[key] for key in seed_rules.KEYS}
        # Réponse immédiate si le nom est refusé (le contrôle qui fait foi est refait sous le verrou).
        check = await self.op_check_name(c, name)
        if not check["ok"]:
            raise LabError("name_refused", f"Le nom « {name} » est refusé.", reasons=check["reasons"])
        token = await self.hub.github_token(token_kc, need_repo_scope=True)
        return self._submit("create", name, uid, self._chain(
            ["create", uid, name, APP_TYPES[type], visibility, ",".join(required_groups)], token, seed))

    # ── déploiement ─────────────────────────────────────────────────────────
    async def op_deploy(self, c: Caller, app: str, sha: str = "") -> dict:
        self._app(c, app)
        if not isinstance(sha, str) or (sha and not SHA_RE.fullmatch(sha)):
            raise LabError("invalid", "sha : 7 à 40 caractères hexadécimaux (pas de nom de branche ni de tag).")
        # Aucun jeton GitHub (v5) : app-sync.sh lit la clé de déploiement du projet.
        return self._submit("deploy", app, c.uid or "?", self._chain(["deploy", app] + ([sha] if sha else [])))

    # ═════════════════════════════════════════════════════════════════════════
    # Adresse d'essai d'un développeur (chantier « essai-dev », I2)
    #
    # Le moteur ne fait que LANCER `scripts/app-preview.sh` (I1) et TENIR LE TERME. Aucune logique
    # de réécriture, de base ni de Keycloak ici : voir preview.py pour ce qui est lu du script.
    # L'essai est celui du PROPRIÉTAIRE du projet (`.owners`), quel que soit celui qui le lance —
    # sauf pour un DÉLÉGUÉ (relais, I5) : le sien, `/dev-<délégué>/`, depuis SON clone, schéma
    # `<slug>__<délégué>` (choisi par app-preview.sh, qui revérifie la délégation).
    # ═════════════════════════════════════════════════════════════════════════
    def _preview_installed(self) -> bool:
        return os.path.isfile(os.path.join(self.cfg.scripts, "app-preview.sh"))

    def _preview_need(self) -> None:
        if not self._preview_installed():
            raise LabError("unavailable", "scripts/app-preview.sh n'est pas installé sur ce lab.")

    def _preview_gate(self) -> asyncio.Lock:
        """Un seul `up`/`down` lancé par le moteur à la fois. Le verrou du lab sérialise déjà les
        commandes, mais pas leur ORDRE : sans ceci, un démontage décidé avant un build (terme échu)
        pourrait obtenir le verrou après lui, et démonter l'essai qui vient d'être construit."""
        if self._preview_lock is None:
            self._preview_lock = asyncio.Lock()
        return self._preview_lock

    def _preview_job(self, uid: str) -> Job | None:
        """Job d'essai en file ou en cours pour l'adresse de ce développeur."""
        for job in [j for kind in PREVIEW_KINDS for j in self.jobs.active(kind)]:
            if self._preview_targets.get(job.id, self.registry.app_owner(job.app)) == uid:
                return job
        return None

    async def _preview_status(self, uid: str) -> dict:
        """`app-preview.sh status <uid>` — lecture seule, SANS verrou (I1)."""
        self._preview_need()
        code, out, err = await procs.run(
            procs.script(self.cfg, "app-preview.sh") + ["status", uid],
            procs.base_env(self.cfg, self.cfg.quick_lock_timeout), cwd=self.cfg.root, timeout=60)
        if code != 0:
            raise LabError("failed", f"app-preview.sh status a rendu {code} : {self._last(err, 3)}".rstrip(" :"))
        try:
            return preview.status(preview.parse(preview.last_line(out)), uid)
        except preview.Incoherent as exc:
            raise LabError("failed", f"app-preview.sh status a rendu une sortie inexploitable : {exc}.") from None

    async def _preview_down(self, uid: str, lock_timeout: int) -> bool:
        """`lab-lock.sh app-preview.sh down <uid>` ; rend `stopped`. `busy` si le verrou est occupé."""
        self._preview_need()
        argv = procs.script(self.cfg, "lab-lock.sh") + procs.script(self.cfg, "app-preview.sh") + ["down", uid]
        code, out, err = await procs.run(argv, procs.base_env(self.cfg, lock_timeout), cwd=self.cfg.root,
                                         timeout=lock_timeout + 600)
        if code == procs.LOCK_BUSY:
            raise LabError("busy", "Un déploiement ou une création est en cours sur le lab (verrou occupé) — "
                                   "réessayez dans quelques minutes.")
        try:
            return preview.down(preview.parse(preview.last_line(out)), uid, code)
        except preview.Incoherent as exc:
            raise LabError("failed", f"app-preview.sh down a échoué : {exc}.") from None

    def _preview_work(self, uid: str, app: str):
        """Travail d'un job `preview` : `lab-lock.sh app-preview.sh up <uid> <app>`, dont les lignes
        font le journal et dont la DERNIÈRE ligne (`RESULTAT=`) fait le résultat. Aucun jeton, aucun
        secret dans l'environnement (procs.base_env)."""
        cfg = self.cfg

        def failed(step: str, error: str) -> dict:
            return {"ok": False, "step": step, "error": error, "reasons": []}

        async def work(job: Job) -> dict:
            async with self._preview_gate():
                job.add_line(f"══ [lab-mcp] étape « preview » — essai de {app} à l'adresse dev-{uid} "
                             f"(app-preview.sh up {uid} {app})")
                seen = {"last": ""}

                def on_line(line: str) -> None:
                    if line.strip():
                        seen["last"] = line.strip()
                    if not line.startswith(preview.PREFIX):     # la ligne de résultat est une donnée
                        job.add_line(line)

                argv = (procs.script(cfg, "lab-lock.sh") + procs.script(cfg, "app-preview.sh") + ["up", uid, app])
                code, _, err = await procs.run(argv, procs.base_env(cfg, cfg.job_lock_timeout), cwd=cfg.root,
                                               timeout=3 * 3600, on_line=on_line)
                if not seen["last"].startswith(preview.PREFIX):
                    if code == procs.LOCK_BUSY:
                        return failed("lock", f"verrou de déploiement toujours occupé après {cfg.job_lock_timeout} s — "
                                              "rien n'a été lancé, recommencez plus tard")
                    return failed("interne", f"app-preview.sh s'est arrêté sans résultat (code {code}) {err}".strip())
                try:
                    failure = preview.up(preview.parse(seen["last"]), uid, app, code)
                except preview.Incoherent as exc:
                    return failed("interne", f"résultat d'app-preview.sh inexploitable : {exc} (code {code})")
                if failure is not None:
                    return failure
                # L'objet rendu est l'ÉTAT relu (I1 `status`), pas ce que `up` vient d'annoncer.
                try:
                    st = await self._preview_status(uid)
                except LabError as exc:
                    return failed("interne", f"l'essai a été construit, mais son état ne se lit pas : {exc.detail}")
                if st["state"] == "absent" or st["app"] != app:
                    return failed("interne", "app-preview.sh annonce un succès, mais l'adresse ne montre pas ce projet")
                return {"ok": True, "step": "done", "preview": preview.view(st, app, cfg.preview_ttl_h)}

        return work

    async def op_preview_deploy(self, c: Caller, app: str) -> dict:
        """Construit l'essai du projet à l'adresse de son propriétaire (ou du délégué qui le lance),
        depuis son dossier de travail."""
        self._app(c, app)
        owner = self._worker(c, app)
        self._preview_need()
        if not self.cfg.domain or self.cfg.domain == "CHANGE_ME" or not self.cfg.public_origin.startswith("https://"):
            raise LabError("unavailable", "Pas d'adresse d'essai sur un lab sans domaine (HTTPS requis).")
        if not os.path.isdir(self.ws.clone(owner, app)):
            raise LabError("no_workspace", f"Aucun dossier de travail pour « {app} » : ouvrez d'abord son espace "
                                           "de travail (l'essai se construit à partir de ce dossier).")
        ticket = self._submit("preview", app, c.uid or "?", self._preview_work(owner, app))
        self._preview_targets[ticket["job_id"]] = owner
        if len(self._preview_targets) > 200:      # borné : seuls les jobs encore connus comptent
            for job_id in [j for j in self._preview_targets if self.jobs.get(j) is None]:
                self._preview_targets.pop(job_id, None)
        return ticket

    async def op_preview_e2e(self, c: Caller, app: str) -> dict:
        """(essai-infra) Joue les parcours du dossier de travail sur l'essai en service, connecté, dans un
        navigateur isolé. Tout est dans `scripts/app-preview-e2e.sh`. Le verdict vient du code testé :
        il est rendu, jamais enregistré ni lu par un déploiement."""
        self._app(c, app)
        uid = self._worker(c, app)
        if not os.path.isfile(os.path.join(self.cfg.scripts, "app-preview-e2e.sh")):
            raise LabError("unavailable", "scripts/app-preview-e2e.sh n'est pas installé sur ce lab.")
        st = await self._preview_status(uid)
        if st["state"] not in ("running", "degraded") or st["app"] != app:
            raise LabError("no_preview", f"L'adresse d'essai ne montre pas « {app} » : construisez d'abord son essai.")
        cfg = self.cfg

        async def work(job: Job) -> dict:
            async with self._preview_gate():
                job.add_line(f"══ [lab-mcp] étape « parcours » — scénarios de {app} sur l'essai dev-{uid}")
                seen = {"last": ""}

                def on_line(line: str) -> None:
                    if line.strip():
                        seen["last"] = line.strip()
                    if not line.startswith(preview.PREFIX):
                        job.add_line(line)

                argv = procs.script(cfg, "lab-lock.sh") + procs.script(cfg, "app-preview-e2e.sh") + [uid, app]
                code, _, err = await procs.run(argv, procs.base_env(cfg, cfg.job_lock_timeout), cwd=cfg.root,
                                               timeout=cfg.job_lock_timeout + 600, on_line=on_line)
                if code == procs.LOCK_BUSY and not seen["last"].startswith(preview.PREFIX):
                    return {"ok": False, "step": "lock", "reasons": [], "error": "verrou de déploiement toujours occupé — "
                                                                                "rien n'a été joué, recommencez plus tard"}
                try:
                    return preview.e2e(preview.parse(seen["last"]), uid, app, code)
                except preview.Incoherent as exc:
                    return {"ok": False, "step": "interne", "reasons": [],
                            "error": f"résultat d'app-preview-e2e.sh inexploitable : {exc} (code {code})"}

        ticket = self._submit("preview_e2e", app, c.uid or "?", work)
        self._preview_targets[ticket["job_id"]] = uid
        return ticket

    async def op_preview_status(self, c: Caller, app: str) -> dict:
        """L'objet « essai » — lecture seule : ne prend aucun verrou, ne lance que `status`."""
        self._app(c, app)
        st = await self._preview_status(self._worker(c, app))
        return preview.view(st, app, self.cfg.preview_ttl_h)

    async def op_preview_stop(self, c: Caller, app: str) -> dict:
        """Arrête l'essai SI l'adresse du propriétaire (ou du délégué appelant) montre ce projet ;
        sinon rien n'est arrêté."""
        self._app(c, app)
        owner = self._worker(c, app)
        self._preview_need()
        gate = self._preview_gate()
        try:
            await asyncio.wait_for(gate.acquire(), timeout=self.cfg.quick_lock_timeout)
        except asyncio.TimeoutError:
            raise LabError("busy", "Un essai est en cours de construction ou d'arrêt sur le lab — "
                                   "réessayez dans quelques minutes.") from None
        try:
            st = await self._preview_status(owner)
            if st["state"] == "absent" or st["app"] != app:
                return {"app": app, "stopped": False}
            return {"app": app, "stopped": await self._preview_down(owner, self.cfg.quick_lock_timeout)}
        finally:
            gate.release()

    # ── terme d'un essai ────────────────────────────────────────────────────
    def _preview_uids(self) -> list[str]:
        """Les adresses à regarder : tout développeur inscrit, le superutilisateur, et tout uid qui a
        un dossier d'état d'essai (un développeur désinscrit peut avoir laissé un essai)."""
        uids = set(self.registry.devs()) | {self.registry.superuser()}
        try:
            uids.update(os.listdir(os.path.join(self.registry.state_dir(), "preview")))
        except OSError:
            pass
        return sorted(u for u in uids if valid_uid(u))

    def _preview_due(self, uid: str, st: dict) -> str | None:
        """Pourquoi l'essai de `uid` est à démonter, ou None."""
        if st["state"] == "absent":
            return None
        if not self.registry.app_exists(st["app"]):
            return "son projet a été retiré (ou n'appartient plus à ce développeur)"
        if self.registry.app_owner(st["app"]) != uid:
            if not self.registry.is_delegate(st["app"], uid):     # (relais, I5) délégation retirée ou suspendue
                return "son projet a été retiré (ou n'appartient plus à ce développeur, ni ne lui est délégué)"
        return preview.due(st, time.time(), self.cfg.preview_ttl_h)

    async def _preview_expire(self, uid: str) -> bool:
        if self._preview_job(uid):
            return False                # jamais sous un build en file ou en cours
        if not self._preview_due(uid, await self._preview_status(uid)):
            return False
        gate = self._preview_gate()
        if gate.locked():
            return False                # un `up`/`down` est en cours : au prochain passage
        async with gate:
            # Tout est relu une fois la main prise : un build a pu passer entre-temps.
            if self._preview_job(uid):
                return False
            st = await self._preview_status(uid)
            reason = self._preview_due(uid, st)
            if not reason:
                return False
            try:
                # Verrou du lab occupé (déploiement, build lancé à la main) : on n'attend pas — un
                # démontage qui patienterait derrière un build démonterait ce qu'il vient de construire.
                await self._preview_down(uid, 1)
            except LabError as exc:
                if exc.code == "busy":
                    return False
                raise
        audit("(moteur)", "preview_expire", st["app"], "ok", f"essai de {uid} démonté : {reason}")
        return True

    async def preview_sweep(self) -> list[str]:
        """Un passage de la veille : démonte (`down`) tout essai échu ou dont le projet a été
        retiré. Rend les uid démontés. Sans effet tant que le script n'est pas installé."""
        if not self._preview_installed():
            return []
        done = []
        for uid in self._preview_uids():
            try:
                if await self._preview_expire(uid):
                    done.append(uid)
                self._preview_err.pop(uid, None)
            except LabError as exc:
                seen = f"{exc.code} : {exc.detail}"
                if self._preview_err.get(uid) != seen:      # une fois par erreur, pas à chaque passage
                    self._preview_err[uid] = seen
                    audit("(moteur)", "preview_expire", "", "error", f"essai de {uid} — {seen}")
        return done

    def preview_watch(self) -> None:
        """Lance la veille du terme dans la boucle du serveur (appelée à chaque requête et au
        démarrage du serveur : un essai construit avant un redémarrage doit expirer sans qu'aucune
        requête n'arrive)."""
        if self._preview_task is not None and not self._preview_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._preview_task = loop.create_task(self._preview_loop(), name="lab-preview-terms")

    async def _preview_loop(self) -> None:
        while True:
            await asyncio.sleep(min(300.0, max(2.0, self.cfg.preview_ttl_h * 3600 / 4)))
            try:
                await self.preview_sweep()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("veille des adresses d'essai : passage en échec")

    async def op_commits(self, c: Caller, app: str) -> dict:
        self._app(c, app)
        owner, repo = parse_repo_url(self.registry.repo_url(app))
        token = await self.hub.github_token(self._need_token(c), need_repo_scope=False)
        status = await self._status(app)
        deployed = status.get("sha") or ""

        def fetch() -> tuple[str, list[dict]]:
            with Github(self.cfg.github_api, token) as gh:
                branch = gh.default_branch(owner, repo)
                return branch, gh.commits(owner, repo, branch)

        branch, commits = await anyio.to_thread.run_sync(fetch)
        for commit in commits:
            commit["deployed"] = bool(deployed) and commit["sha"] == deployed
        return {"app": app, "repository": f"{owner}/{repo}", "branch": branch, "commits": commits}

    async def op_job(self, c: Caller, job_id: str, tail: int = 200) -> dict:
        uid = self._dev(c)
        job = self.jobs.get(job_id) if isinstance(job_id, str) and JOB_RE.fullmatch(job_id) else None
        allowed = job is not None and (
            c.is_superuser
            or (self.registry.app_exists(job.app) and self.registry.app_owner(job.app) == uid)
            # son propre job — sur un projet qui n'est pas à un autre, ou qui lui est (encore) délégué
            or (job.owner == uid and (not self.registry.app_exists(job.app)
                                      or self.registry.is_delegate(job.app, uid))))
        if job is None or not allowed or (c.scope_app is not None and job.app != c.scope_app):
            raise LabError("not_found", "Job inconnu (ou lancé par un autre développeur, ou perdu au redémarrage du moteur).")
        try:
            tail = max(0, min(int(tail), 1000))
        except (TypeError, ValueError):
            raise LabError("invalid", "tail : entier de 0 à 1000.") from None
        view = job.view(tail)
        view["jobs_ahead"] = self.jobs.position(job) if job.state == "queued" else 0
        return view

    # ── observation ─────────────────────────────────────────────────────────
    async def op_logs(self, c: Caller, app: str, service: str = "", tail: int = 200) -> dict:
        self._app(c, app)
        if not isinstance(service, str) or (service and not SERVICE_RE.fullmatch(service)):
            raise LabError("invalid", "service : nom de service Compose invalide.")
        try:
            tail = int(tail)
        except (TypeError, ValueError):
            tail = 0
        if not 1 <= tail <= 2000:
            raise LabError("invalid", "tail : entier de 1 à 2000.")
        args = [app] + ([service] if service else []) + ["--tail", str(tail)]
        code, out, err = await self._script("app-logs.sh", args, timeout=60)
        if code != 0:
            raise LabError("failed", self._last(err) or f"app-logs.sh a rendu {code}")
        lines = out.splitlines()
        truncated = len(lines) > MAX_LOG_LINES
        return {"app": app, "service": service or None, "tail": tail,
                "lines": lines[-MAX_LOG_LINES:], "truncated": truncated}

    # ── variables d'environnement ───────────────────────────────────────────
    @staticmethod
    def _key(key: Any) -> str:
        if not isinstance(key, str) or not KEY_RE.fullmatch(key):
            raise LabError("invalid", "Clé invalide : majuscules, chiffres et « _ », commençant par une lettre (64 max).")
        return key

    async def _env_lines(self, app: str) -> list[tuple[str, bool, str]]:
        """[(clé, gérée, valeur)] d'après app-env.sh — la valeur ne quitte cette fonction que par env_get."""
        code, out, err = await self._script("app-env.sh", ["list", app])
        if code != 0:
            raise LabError("failed", f"app-env.sh list a rendu {code} : {self._last(err)}")
        rows = []
        for line in out.splitlines():
            key, sep, value = line.partition("=")
            if sep:
                managed = value == "******** #géré"
                rows.append((key, managed, "" if managed else value))
        return rows

    async def op_env_list(self, c: Caller, app: str) -> dict:
        """(v11) Les NOMS des variables, jamais leurs valeurs — pour personne."""
        self._app(c, app)
        return {"app": app, "variables": [
            {"key": key, "managed": managed,
             "has_value": bool(self.registry.app_env(app, key)) if managed else bool(value)}
            for key, managed, value in await self._env_lines(app)]}

    async def op_env_get(self, c: Caller, app: str, key: str) -> dict:
        """La valeur d'UNE variable non gérée — son propriétaire seulement, pas même le superutilisateur
        sur le projet d'un autre."""
        uid = self._dev(c)
        self._app(c, app)
        if self.registry.app_owner(app) != uid:
            raise LabError("forbidden", "Seul le propriétaire du projet lit la valeur de ses variables.")
        self._key(key)
        for name, managed, value in await self._env_lines(app):
            if name == key:
                if managed:
                    raise LabError("managed_key", f"La variable {key} est gérée par le lab : sa valeur ne se lit pas ici.")
                return {"app": app, "key": key, "value": value}
        raise LabError("not_found", f"Variable {key} absente de ce projet.")

    async def op_env_set(self, c: Caller, app: str, key: str, value: str) -> dict:
        self._app(c, app)
        self._key(key)
        if not isinstance(value, str) or "\n" in value or "\r" in value or "\x00" in value or len(value) > 4096:
            raise LabError("invalid", "La valeur doit tenir sur une seule ligne (4096 caractères maximum).")
        # Valeur sur stdin, jamais en argument : une ligne de commande se lit par `ps`.
        code, _, err = await self._script("app-env.sh", ["set", app, key], stdin=value.encode("utf-8"))
        if code == 1:
            raise LabError("invalid", self._last(err, 2) or "app-env.sh a refusé cette clé.")
        if code != 0:
            raise LabError("failed", f"app-env.sh set a rendu {code} : {self._last(err)}")
        return {"app": app, "key": key, "set": True, "effective": "next_deploy"}

    async def op_env_unset(self, c: Caller, app: str, key: str) -> dict:
        self._app(c, app)
        self._key(key)
        code, _, err = await self._script("app-env.sh", ["unset", app, key])
        if code == 1:
            raise LabError("invalid", self._last(err, 2) or "app-env.sh a refusé cette clé.")
        if code != 0:
            raise LabError("failed", f"app-env.sh unset a rendu {code} : {self._last(err)}")
        return {"app": app, "key": key, "unset": True, "effective": "next_deploy"}

    # ── console SQL ─────────────────────────────────────────────────────────
    async def op_sql(self, c: Caller, app: str, query: str) -> dict:
        self._app(c, app)
        return await anyio.to_thread.run_sync(sqlconsole.run, self.cfg, self.registry, app, query)

    # ── tests ───────────────────────────────────────────────────────────────
    async def op_run_tests(self, c: Caller, app: str) -> dict:
        self._app(c, app)

        async def work(job: Job) -> dict:
            job.add_line(f"══ [lab-mcp] étape « cloisonnement » — test de cloisonnement de {app} (lab-runner, navigateur réel)")
            run = await self._cloisonnement(app, job.add_line)
            if run.get("error"):
                return {"ok": False, "step": "cloisonnement", "error": run["error"]}
            if run["verdict"] == "absent":
                summary = (f"AUCUN TEST TROUVÉ pour « {app} » — ce n'est PAS un succès : le cloisonnement de ce "
                           "projet n'est vérifié par rien (frontend/e2e/cloisonnement.spec.ts absent).")
                job.add_line("   ✗ " + summary)
                return {"ok": False, "step": "cloisonnement", "found": False, "all_passed": False,
                        "verdict": "absent", "summary": summary, "tests": [], "error": summary}
            tests = run["cases"]
            passed = sum(1 for t in tests if t["status"] == "PASSED")
            for t in tests:
                job.add_line(f"   {'✓' if t['status'] == 'PASSED' else '✗'} {t['title']} — {t['status']}")
            summary = f"{passed}/{len(tests)} test(s) réussi(s)"
            out = {"ok": run["verdict"] == "ok", "step": "cloisonnement", "found": True,
                   "all_passed": run["verdict"] == "ok", "verdict": run["verdict"], "summary": summary, "tests": tests}
            if not out["ok"]:
                out["error"] = summary
            return out

        return self._submit("tests", app, c.uid or "?", work)

    async def op_run_all_tests(self, c: Caller) -> dict:
        """(v11) Le test de cloisonnement de chaque projet qui a un spec, l'un après l'autre."""
        uid = self._dev(c)
        if not c.is_superuser:
            raise LabError("forbidden", "Réservé au superutilisateur.")
        apps = [a for a in self.registry.all_apps() if self.registry.has_spec(a)]

        async def work(job: Job) -> dict:
            results = []
            for app in apps:
                job.add_line(f"══ [lab-mcp] étape « {app.replace('-', '_')} » — test de cloisonnement de {app}")
                run = await self._cloisonnement(app, job.add_line)
                if run.get("error"):
                    job.add_line(f"   ✗ non lancé : {run['error']}")
                elif run["verdict"] == "absent":
                    job.add_line("   ✗ AUCUN TEST TROUVÉ — ce n'est pas un succès")
                else:
                    for t in run["cases"]:
                        job.add_line(f"   {'✓' if t['status'] == 'PASSED' else '✗'} {t['title']} — {t['status']}")
                results.append({"app": app, "verdict": run["verdict"],
                                "cases": [{"title": t.get("title"), "status": t.get("status")} for t in run["cases"]]})
            ok = bool(results) and all(r["verdict"] == "ok" for r in results)
            out = {"ok": ok, "step": "done", "results": results}
            if not ok:
                bad = [r["app"] for r in results if r["verdict"] != "ok"]
                out["error"] = ("aucun projet n'a de test de cloisonnement" if not results
                                else f"{len(bad)} projet(s) sans verdict « ok » : {', '.join(bad)}")
            return out

        job = self._submit("tests_all", "", uid, work)
        return {"job_id": job["job_id"], "kind": "tests_all", "apps": apps}

    # ═════════════════════════════════════════════════════════════════════════
    # Modules (chantier « modules », contrat v1, I4) — superutilisateur seul, entrée web seule
    #
    # Le moteur ne lit aucune description de module : tout vient de `scripts/lab-modules.sh` (I2),
    # rendu tel quel. Une installation est un job `modules` (app "") qui enchaîne, sous le verrou,
    # le même déploiement qu'un `deploy` pour chaque pas du plan (chain.py, `modules`).
    # ═════════════════════════════════════════════════════════════════════════
    def _superuser(self, c: Caller) -> str:
        uid = self._dev(c)
        if not c.is_superuser:
            raise LabError("forbidden", "Réservé au superutilisateur.")
        return uid

    async def _lab_modules(self, args: list[str], timeout: float = 60) -> tuple[int, dict]:
        """`lab-modules.sh <args>` : une ligne JSON (codes 0 et 1 la rendent tous deux, I2)."""
        code, out, err = await self._script("lab-modules.sh", args, timeout=timeout)
        data = None
        if code in (0, 1):
            try:
                data = json.loads(out.strip().splitlines()[-1])
            except (ValueError, IndexError):
                data = None
        if not isinstance(data, dict):
            raise LabError("failed", f"lab-modules.sh {args[0]} a rendu {code} sans réponse lisible : {self._last(err)}")
        return code, data

    @staticmethod
    def _module_args(modules: Any, reinstall: Any, with_deps: Any) -> list[str]:
        if (not isinstance(modules, list) or not 1 <= len(modules) <= MODULES_MAX
                or not all(isinstance(m, str) and MODULE_RE.fullmatch(m) for m in modules)):
            raise LabError("invalid", f"modules : liste de 1 à {MODULES_MAX} noms de module "
                                      "(minuscules, chiffres, « - » et « _ »).")
        bad = [k for k, v in (("reinstall", reinstall), ("with_deps", with_deps)) if not isinstance(v, bool)]
        if bad:
            raise LabError("invalid", "reinstall et with_deps : true ou false.",
                           reasons=[f"{k} : booléen attendu" for k in bad])
        return (["--for-engine"] + (["--reinstall"] if reinstall else []) + (["--with-deps"] if with_deps else [])
                + [",".join(modules)])

    async def op_modules(self, c: Caller) -> dict:
        self._superuser(c)
        _, data = await self._lab_modules(["list", "--json"])
        active = next(iter(self.jobs.active("modules")), None)
        return {**data, "job": active.id if active else None}

    async def op_module(self, c: Caller, name: str, check: bool = False) -> dict:
        self._superuser(c)
        if not isinstance(name, str) or not MODULE_RE.fullmatch(name):
            raise LabError("not_found", "Module inconnu du lab.")
        code, data = await self._lab_modules(["show", name, "--json"] + (["--check"] if check is True else []),
                                             timeout=120)
        if data.get("error") == "not_found":
            raise LabError("not_found", str(data.get("detail") or "Module inconnu du lab.")[:300])
        if code != 0 or "error" in data:
            raise LabError("failed", f"lab-modules.sh show a rendu {code}.")
        return data

    async def op_module_plan(self, c: Caller, modules: Any = None, reinstall: Any = False,
                             with_deps: Any = False) -> dict:
        self._superuser(c)
        _, plan = await self._lab_modules(["plan", "--json"] + self._module_args(modules, reinstall, with_deps))
        return plan

    async def op_module_install(self, c: Caller, modules: Any = None, reinstall: Any = False,
                                with_deps: Any = False, settings: Any = None) -> dict:
        """Les VALEURS des réglages ne sortent de cette fonction que vers le fichier 0600 du job :
        ni `detail`, ni `reasons`, ni le journal, ni l'audit n'en citent une."""
        uid = self._superuser(c)
        args = self._module_args(modules, reinstall, with_deps)
        if settings is None:
            settings = {}
        if not isinstance(settings, dict):
            raise LabError("invalid", "settings : objet {module: {CLÉ: valeur}} attendu.")
        reasons: list[str] = []
        given: dict[str, dict[str, str]] = {}
        for mod, kv in settings.items():
            if not isinstance(mod, str) or not MODULE_RE.fullmatch(mod) or not isinstance(kv, dict):
                reasons.append("settings : nom de module invalide, ou réglages qui ne sont pas un objet")
                continue
            for key, value in kv.items():
                if not isinstance(key, str) or not KEY_RE.fullmatch(key):
                    reasons.append(f"{mod} : clé invalide (majuscules, chiffres et « _ », 64 au plus)")
                elif (not isinstance(value, str) or len(value) > SETTING_MAX
                      or any(ch in value for ch in "\r\n\x00")):
                    reasons.append(f"{mod} : {key} — valeur : chaîne d'une seule ligne, {SETTING_MAX} caractères au plus")
                elif value:     # vide = non fourni : rien n'est écrit, le réglage reste à faire
                    given.setdefault(mod, {})[key] = value
        if reasons:
            raise LabError("invalid", "settings : réglages refusés — rien n'a été lancé.", reasons=reasons)

        _, plan = await self._lab_modules(["plan", "--json"] + args)
        if not plan.get("ok"):
            raise LabError("invalid", "Ce plan n'est pas réalisable — rien n'a été lancé.",
                           reasons=[str(b.get("reason") or b.get("module")) for b in plan.get("blocked") or []])
        declared = {st.get("module"): {s.get("key") for s in st.get("settings") or []}
                    for st in plan.get("steps") or [] if st.get("action") in ("install", "reinstall")}
        undeclared = [f"{mod} : {key} non déclaré par un module à installer"
                      for mod, kv in settings.items() for key in kv
                      if key not in declared.get(mod, set())]
        if undeclared:
            raise LabError("invalid", "settings : clé(s) que le plan ne demande pas — rien n'a été lancé.",
                           reasons=undeclared)
        missing = [f"{m.get('module')} : {m.get('key')} requis" for m in plan.get("settings_missing") or []
                   if m.get("required") and m.get("key") not in given.get(m.get("module"), {})]
        if missing:
            raise LabError("invalid", "Réglage(s) requis manquant(s) — rien n'a été lancé.", reasons=missing)

        chain_args = ["modules", uid, "1" if reinstall else "0", "1" if with_deps else "0", ",".join(modules)]
        inner = self._chain(chain_args, settings=given or None, timeout=MODULES_JOB_TIMEOUT)

        async def work(job: Job) -> dict:
            result = await inner(job)
            result.pop("exit_code", None)          # forme d'I4 : ok, step, results, skipped, error
            result.setdefault("results", [])
            result.setdefault("skipped", [])
            return result

        ticket = self._submit("modules", "", uid, work)
        return {**ticket, "plan": plan}

    # ── tickets ─────────────────────────────────────────────────────────────
    async def op_open_ticket(self, c: Caller, title: str, body: str, scope: str = "app", app: str = "") -> dict:
        uid = self._dev(c)
        if scope not in ("app", "lab"):
            raise LabError("invalid", "scope : « app » ou « lab ».")
        if not isinstance(title, str) or not title.strip() or len(title) > 256 or "\n" in title:
            raise LabError("invalid", "title : une ligne non vide, 256 caractères maximum.")
        if not isinstance(body, str) or len(body) > 60000:
            raise LabError("invalid", "body : 60 000 caractères maximum.")
        if scope == "app" or app:
            self._app(c, app)
        if scope == "app":
            try:
                owner, repo = parse_repo_url(self.registry.repo_url(app))
            except GithubError as exc:
                raise LabError("invalid", str(exc)) from None
        else:
            owner, repo = self.cfg.lab_repo.split("/", 1)
        token = await self.hub.github_token(self._need_token(c), need_repo_scope=False)
        footer = f"\n\n---\nOuvert via le lab par `{uid}`" + (f" — projet `{app}`" if app else "")

        def create() -> dict:
            with Github(self.cfg.github_api, token) as gh:
                return gh.create_issue(owner, repo, title.strip(), body + footer)

        issue = await anyio.to_thread.run_sync(create)
        return {"repository": f"{owner}/{repo}", "number": issue["number"], "url": issue["url"]}

    # ═════════════════════════════════════════════════════════════════════════
    # Déploiement automatique (webhook GitHub signé, par projet)
    # ═════════════════════════════════════════════════════════════════════════
    def _auto_path(self, app: str) -> str:
        return os.path.join(self.registry.state_dir(), "auto-deploy", app + ".json")

    def _auto_read(self, app: str) -> dict:
        try:
            with open(self._auto_path(app), encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _auto_write(self, app: str, data: dict) -> None:
        path = self._auto_path(app)
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(path + ".tmp", path)

    async def op_auto_deploy(self, c: Caller, app: str, enabled: bool) -> dict:
        self._app(c, app)
        if not isinstance(enabled, bool):
            raise LabError("invalid", "enabled : true ou false.")
        auto = self._auto_read(app)
        if enabled and not auto.get("secret"):
            # Projet créé sans webhook : on le crée maintenant, avec le compte GitHub de l'appelant.
            try:
                owner, repo = parse_repo_url(self.registry.repo_url(app))
            except GithubError as exc:
                raise LabError("invalid", str(exc)) from None
            token = await self.hub.github_token(self._need_token(c), need_repo_scope=True)
            secret = secrets.token_hex(32)

            def create() -> int:
                with Github(self.cfg.github_api, token) as gh:
                    return gh.create_hook(owner, repo, f"{self.cfg.public_url}/api/hooks/github/{app}", secret)

            auto = {"secret": secret, "hook_id": await anyio.to_thread.run_sync(create)}
        auto["enabled"] = enabled
        self._auto_write(app, auto)
        return {"app": app, "enabled": enabled, "available": bool(auto.get("secret"))}

    async def hook(self, app: str, event: str, signature: str, body: bytes) -> dict:
        """Webhook GitHub. Aucune identité Keycloak : ce qui authentifie est la signature HMAC du projet."""
        auto = self._auto_read(app) if valid_app(app) and self.registry.app_exists(app) else {}
        secret = str(auto.get("secret") or "")
        expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        if not secret or not hmac.compare_digest(expected, signature or ""):
            audit("github-webhook", "hook", str(app)[:64], "refused", "signature absente ou invalide", "web")
            raise LabError("forbidden", "Signature du webhook invalide.")
        ignored = None
        if event == "ping":
            ignored = "ping"
        elif event != "push":
            ignored = "event"
        elif not auto.get("enabled"):
            ignored = "disabled"
        else:
            try:
                payload = json.loads(body)
            except ValueError:
                raise LabError("invalid", "Corps du webhook illisible.") from None
            branch = str((payload.get("repository") or {}).get("default_branch") or "")
            # Seule la tête de la branche par défaut se déploie ; le SHA du webhook n'est PAS
            # repris : app-sync.sh redemande la tête à origin.
            if payload.get("deleted") or not branch or payload.get("ref") != f"refs/heads/{branch}":
                ignored = "branch"
        if event == "push":
            # GitHub vient de bouger : l'écart est à relire, que le déploiement automatique soit actif ou non.
            self._remote_refresh(app, force=True)
        if ignored:
            audit("github-webhook", "hook", app, "ok", f"ignoré : {ignored}", "web")
            return {"ok": True, "deployed": False, "ignored": ignored}
        try:
            job = self._submit("deploy", app, "auto-deploy", self._chain(["deploy", app]))
        except LabError as exc:
            audit("github-webhook", "hook", app, "ok", f"ignoré : {exc.code}", "web")
            return {"ok": True, "deployed": False, "ignored": exc.code}
        audit("github-webhook", "hook", app, "ok", f"job {job['job_id']}", "web")
        return {"ok": True, "deployed": True, "job_id": job["job_id"]}

    # ═════════════════════════════════════════════════════════════════════════
    # Espaces de travail
    # ═════════════════════════════════════════════════════════════════════════
    async def op_workspace_open(self, c: Caller, app: str, target: Any = None) -> dict:
        """`target` : ce que l'URL rendue ouvre dans l'espace — l'éditeur (défaut), VS Code en
        disposition « conversation » (Claude, extension d'Anthropic) ou l'écran de conversation de
        Vibe. Même espace, mêmes contrôles, même ticket dans les trois cas."""
        viewer = self._dev(c)
        self._app(c, app)
        if target is None or target == "":
            target = "editor"
        if not isinstance(target, str) or target not in WS_TARGETS:
            raise LabError("invalid", "Cible d'ouverture inconnue : « editor », « conversation » ou « chat-vibe ».",
                           field="target")
        token_kc = self._need_token(c)
        # (relais, I4) L'espace est indexé par celui qui TRAVAILLE : le propriétaire (pour lui-même et
        # pour le superutilisateur, comme avant), ou le délégué pour lui-même — `ws-<délégué>`, son
        # clone, sa maison. L'espace du propriétaire n'est jamais touché par un délégué.
        owner = self._worker(c, app)
        delegated = owner != self.registry.app_owner(app)
        current = self.ws.get(owner)
        gh_token = ""
        author = None
        if not (current and current.app == app):
            if viewer == owner:
                # GH_TOKEN = le jeton GitHub DU DEV (propriétaire, ou délégué : le sien, demandé à
                # oauth-hub avec SON jeton Keycloak). Quand le superutilisateur ouvre l'espace d'un
                # autre, aucun jeton n'y est injecté : le sien n'a rien à faire dans la maison d'un autre.
                gh_token = await self.hub.github_token(token_kc, need_repo_scope=False)
                # Auteur des commits : le même que pour le premier commit d'un projet (chain.py).
                def identity() -> tuple[str, str] | None:
                    try:
                        with Github(self.cfg.github_api, gh_token) as gh:
                            me = gh.user()
                    except GithubError:
                        return None
                    name = re.sub(r"[\r\n<>]", " ", str(me["name"]))[:100].strip()
                    return (name or me["login"], f"{me['id']}+{me['login']}@users.noreply.github.com")
                author = await anyio.to_thread.run_sync(identity)
            code, out, err = await self._script("work-clone.sh", [owner, app], timeout=300)
            if code != 0:
                raise LabError("failed", "work-clone.sh a échoué : " + (self._last(err or out, 4) or f"code {code}"))
        return await self.ws.open(owner, app, viewer, gh_token, author, target, delegated=delegated)

    async def op_workspace_close(self, c: Caller, app: str) -> dict:
        self._app(c, app)
        owner = self._worker(c, app)
        current = self.ws.get(owner)
        if current and current.app == app:
            return {"app": app, "closed": await self.ws.close(owner)}
        return {"app": app, "closed": False}

    # ── espace en conception (chantier claude-code-app-builder, I1) ─────────
    async def op_design_workspace_open(self, c: Caller, spec_id: Any = None) -> dict:
        """Ouvre l'espace de l'APPELANT en mode conception (superutilisateur compris, pour lui-même
        seulement : aucun `as`). `spec_id` n'est qu'une étiquette : le moteur n'appelle jamais App
        Builder. Aucun jeton GitHub ni du moteur n'est remis : jamais `github_not_linked`."""
        viewer = self._dev(c)
        if not valid_spec_id(spec_id):
            raise LabError("invalid", "spec_id doit être un entier ≥ 1.", field="spec_id")
        return await self.ws.open_design(viewer, spec_id)

    async def op_design_workspace_close(self, c: Caller) -> dict:
        """Ferme l'espace de l'appelant s'il est en conception ; jamais un espace ouvert sur un projet."""
        viewer = self._dev(c)
        return {"closed": await self.ws.close_design(viewer)}

    def ws_authorize(self, kind: str, target: str, forwarded_uri: str, cookie: str) -> tuple[str, dict]:
        """Décision de la passerelle pour UNE requête vers `/ws/<uid>/` ou `/pg/<uid>/`."""
        if kind not in ("ws", "pg") or not valid_uid(target):
            return "deny", {"reason": "service inconnu"}
        manager = self.ws if kind == "ws" else self.pg
        if kind == "ws":
            # (relais, I3) Un espace ouvert sur le projet d'un autre ne vit que de la délégation : retirée
            # ou suspendue (même à la main, hors du moteur), plus personne n'y entre.
            ws = self.ws.get(target)
            if (ws is not None and ws.app and self.registry.app_owner(ws.app) != target
                    and not self.registry.is_delegate(ws.app, target)):
                return "deny", {"reason": "délégation retirée ou suspendue"}
        return manager.authorize(
            target, forwarded_uri, cookie,
            lambda viewer, owner: self.registry.is_dev(viewer) and (viewer == owner or self.registry.is_superuser(viewer)))


    # ═════════════════════════════════════════════════════════════════════════
    # Délégations et relais (chantier « relais », I2) — superutilisateur seul, entrée web seule
    #
    # `.delegations` (racine du dépôt, `<app>:<uid>`) n'est écrit QUE par ici, atomiquement (fichier
    # temporaire puis `rename`, sous un verrou du moteur). Le fichier de suspension
    # `<LAB_STATE_DIR>/relais/suspendu` aussi ; l'orchestrateur ne fait que le lire (I7).
    # ═════════════════════════════════════════════════════════════════════════
    def _superuser_only(self, c: Caller) -> str:
        if not c.is_superuser:
            raise LabError("forbidden", SUPERUSER_ONLY)
        return self._dev(c)

    def _delegations_gate(self) -> asyncio.Lock:
        if self._delegations_lock is None:
            self._delegations_lock = asyncio.Lock()
        return self._delegations_lock

    def _delegations_write(self, lines: list[tuple[str, str]]) -> None:
        """Réécrit `.delegations` d'un bloc : fichier temporaire dans le même dossier, puis rename."""
        path = os.path.join(self.cfg.root, ".delegations")
        fd, tmp = tempfile.mkstemp(prefix=".delegations.", suffix=".tmp", dir=self.cfg.root)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write("# Délégations du lab (chantier « relais ») — <app>:<uid>. Écrit par le moteur seul.\n")
                for app, uid in lines:
                    fh.write(f"{app}:{uid}\n")
            os.chmod(tmp, 0o644)
            os.replace(tmp, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise

    def _relais_dir(self) -> str:
        return os.path.join(self.registry.state_dir(), "relais")

    def _delegate_uids(self) -> list[str]:
        """Tout uid présent dans `.delegations` (lignes écrites, hors règles) ou dans LAB_RELAIS_UIDS."""
        uids = {uid for _, uid in self.registry.delegation_lines()} | set(self.cfg.relais_uids)
        return sorted(u for u in uids if valid_uid(u))

    async def _preview_stop_quiet(self, uid: str, app: str | None = None) -> bool:
        """Arrête l'essai `/dev-<uid>/` (s'il montre `app`, quand elle est donnée). Best-effort : ne
        lève jamais ; rend True si quelque chose a été arrêté. N'attend pas un build en cours."""
        if not self._preview_installed():
            return False
        gate = self._preview_gate()
        try:
            await asyncio.wait_for(gate.acquire(), timeout=self.cfg.quick_lock_timeout)
        except asyncio.TimeoutError:
            audit("(moteur)", "preview_stop", app or "", "error", f"essai de {uid} non arrêté : un essai est en cours")
            return False
        try:
            st = await self._preview_status(uid)
            if st["state"] == "absent" or (app is not None and st["app"] != app):
                return False
            return await self._preview_down(uid, self.cfg.quick_lock_timeout)
        except LabError as exc:
            audit("(moteur)", "preview_stop", app or "", "error", f"essai de {uid} non arrêté : {exc.code}")
            return False
        finally:
            gate.release()

    async def op_delegations(self, c: Caller) -> dict:
        self._superuser_only(c)
        rows = [{"app": app, "delegate": uid, "owner": self.registry.app_owner(app)}
                for app, uid in sorted(self.registry.delegation_lines())]
        return {"delegations": rows, "suspended": self.registry.suspended()}

    async def op_delegation_put(self, c: Caller, app: Any, uid: Any) -> dict:
        self._superuser_only(c)
        if not valid_app(app) or not self.registry.app_exists(app):
            raise LabError("not_found", f"Le projet « {str(app)[:64]} » est inconnu.")
        if not self.registry.in_deploiement(app):
            raise LabError("invalid", "Les services du cadriciel ne se délèguent pas.", field="app")
        shown = str(uid)[:40]
        if uid == "essai":
            raise LabError("invalid", "« essai » est réservé.", field="delegate")
        if uid == self.registry.app_owner(app):
            raise LabError("invalid", "Le propriétaire n'a pas à être délégué.", field="delegate")
        if isinstance(uid, str) and self.registry.is_superuser(uid):
            raise LabError("invalid", "Le superutilisateur n'a pas à être délégué.", field="delegate")
        if not valid_uid(uid) or not self.registry.is_dev(uid):
            raise LabError("invalid", f"« {shown} » n'est pas un développeur inscrit.", field="delegate")
        async with self._delegations_gate():
            lines = self.registry.delegation_lines()
            created = (app, uid) not in lines
            if created:
                self._delegations_write(lines + [(app, uid)])
        return {"app": app, "delegate": uid, "created": created}

    async def op_delegation_delete(self, c: Caller, app: Any, uid: Any) -> dict:
        self._superuser_only(c)
        removed = False
        async with self._delegations_gate():
            lines = self.registry.delegation_lines()
            kept = [line for line in lines if line != (app, uid)]
            if len(kept) != len(lines):
                self._delegations_write(kept)
                removed = True
        closed = False
        # Ce qui ne vivait que de la délégation : son espace sur CE projet, son essai de CE projet. Jamais
        # l'espace ni l'essai du propriétaire (une ligne écrite à la main ne doit pas les faire tomber).
        if (valid_app(app) and valid_uid(uid) and uid != self.registry.app_owner(app)
                and not self.registry.is_superuser(uid)):
            current = self.ws.get(uid)
            if current is not None and current.app == app:
                closed = await self.ws.close(uid)
            await self._preview_stop_quiet(uid, app)
        return {"app": app, "delegate": uid, "removed": removed, "workspace_closed": closed}

    async def op_relais_stop(self, c: Caller, reason: Any = None) -> dict:
        by = self._superuser_only(c)
        if reason is None:
            reason = ""
        if not isinstance(reason, str) or len(reason) > RELAIS_REASON_MAX:
            raise LabError("invalid", f"reason : texte de {RELAIS_REASON_MAX} caractères au plus.", field="reason")
        reason = re.sub(r"[\x00-\x1f\x7f]", " ", reason).strip()
        suspended = self.registry.suspended()
        if suspended is None:
            # Écrit AVANT de fermer quoi que ce soit : dès cet instant, toute délégation est sans effet
            # (jetons d'espace, ouvertures, work-clone.sh, app-preview.sh).
            folder = self._relais_dir()
            os.makedirs(folder, mode=0o755, exist_ok=True)
            suspended = {"by": by, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "reason": reason}
            fd, tmp = tempfile.mkstemp(prefix=".suspendu.", suffix=".tmp", dir=folder)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(suspended, fh, ensure_ascii=False)
                os.chmod(tmp, 0o644)
                os.replace(tmp, self.registry.suspension_path())
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(tmp)
                raise
        closed, stopped = [], []
        for uid in self._delegate_uids():
            if self.registry.is_superuser(uid):
                continue
            if self.ws.get(uid) is not None and await self.ws.close(uid):
                closed.append(uid)
            if await self._preview_stop_quiet(uid):
                stopped.append(uid)
        return {"suspended": suspended, "workspaces_closed": closed, "previews_stopped": stopped}

    async def op_relais_resume(self, c: Caller) -> dict:
        self._superuser_only(c)
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self.registry.suspension_path())
        return {"suspended": None}

    def _relais_uid(self) -> str | None:
        return self.cfg.relais_uids[0] if self.cfg.relais_uids else None

    def _orchestrator_state(self) -> tuple[dict | None, int | None]:
        """`<LAB_STATE_DIR>/relais/etat.json` (I6), relayé TEL QUEL s'il est un objet JSON de 256 Kio au
        plus — jamais interprété. Rend (objet ou None, âge en secondes d'après sa date, ou None)."""
        path = os.path.join(self._relais_dir(), "etat.json")
        try:
            st = os.stat(path)
        except OSError:
            return None, None
        age = max(0, int(time.time() - st.st_mtime))
        if st.st_size > STATE_MAX:
            return None, age
        try:
            with open(path, "rb") as fh:
                raw = fh.read(STATE_MAX + 1)
            data = json.loads(raw) if len(raw) <= STATE_MAX else None
        except (OSError, ValueError):
            data = None
        return (data if isinstance(data, dict) else None), age

    async def op_relais(self, c: Caller) -> dict:
        self._superuser_only(c)
        uid = self._relais_uid()
        ws = self.ws.get(uid) if uid else None
        orchestrator, age = self._orchestrator_state()
        return {"suspended": self.registry.suspended(),
                "workspace": {"uid": uid, "open": ws is not None, "app": ws.app if ws else None},
                "orchestrator": orchestrator, "state_age_s": age,
                "campaign_request": self._campaign_request()}

    # ── campagne du relais (relais-campagne, contrat v1, I1 et I3) — entrée web seule ──────────────
    def _campaign_dir(self) -> str:
        return os.path.join(self._relais_dir(), "campagne")

    def _campaign_request_raw(self) -> dict | None:
        """`demande.json` (I3) tel qu'écrit, ou None s'il manque ou est illisible."""
        try:
            with open(os.path.join(self._campaign_dir(), "demande.json"), "rb") as fh:
                raw = fh.read(CAMPAIGN_FILE_MAX + 1)
            data = json.loads(raw) if len(raw) <= CAMPAIGN_FILE_MAX else None
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _campaign_request(self) -> dict | None:
        """Champ `campaign_request` de GET /relais : la demande SANS les textes de la spec."""
        data = self._campaign_request_raw()
        if data is None:
            return None
        app, budget, by, at = (data.get(k) for k in ("app", "budget", "by", "at"))
        if not (isinstance(app, str) and type(budget) is int and isinstance(by, str) and isinstance(at, str)):
            return None
        return {"app": app, "budget": budget, "by": by, "at": at, "spec": isinstance(data.get("spec"), dict)}

    def _campaign_running(self) -> dict | None:
        """La campagne de `etat.json` (I2) si elle est un objet NON terminal (`terminal is False`), sinon None."""
        orchestrator, _ = self._orchestrator_state()
        camp = orchestrator.get("campagne") if orchestrator else None
        return camp if isinstance(camp, dict) and camp.get("terminal") is False else None

    @staticmethod
    def _campaign_spec_ok(spec: Any) -> bool:
        if spec is None:
            return True
        if not isinstance(spec, dict) or set(spec) != set(CAMPAIGN_SPEC_KEYS):
            return False
        for key, limit in CAMPAIGN_SPEC_KEYS.items():
            if not isinstance(spec[key], str) or (limit is not None and len(spec[key]) > limit):
                return False
        try:
            size = len(spec["cahier_des_charges_md"].encode("utf-8")) + len(spec["lots_md"].encode("utf-8"))
        except UnicodeEncodeError:        # demi-paire de substitution isolée (« \ud800 ») : pas de l'UTF-8
            return False
        return size <= CAMPAIGN_TEXTS_MAX

    async def op_relais_campaign(self, c: Caller, app: Any = None, budget: Any = CAMPAIGN_BUDGET_DEFAULT,
                                 spec: Any = None) -> dict:
        by = self._superuser_only(c)
        if not valid_app(app):
            raise LabError("invalid", CAMPAIGN_MSG["app"], field="app")
        # un booléen n'est pas un entier (True == 1 en Python)
        if type(budget) is not int or not 1 <= budget <= CAMPAIGN_BUDGET_MAX:
            raise LabError("invalid", CAMPAIGN_MSG["budget"], field="budget")
        if not self._campaign_spec_ok(spec):
            raise LabError("invalid", CAMPAIGN_MSG["spec"], field="spec")
        uid = self._relais_uid()
        # Délégation au relais d'après le REGISTRE (`.delegations` tel qu'écrit, et les règles du délégué) —
        # pas `registry.delegates`, vide pendant une suspension : la suspension a son propre refus, après.
        if not (uid and self.registry.app_exists(app) and (app, uid) in self.registry.delegation_lines()
                and self.registry._delegate_ok(app, uid)):
            raise LabError("not_found", CAMPAIGN_MSG["not_found"])
        if self.registry.suspended() is not None:
            raise LabError("conflict", CAMPAIGN_MSG["suspended"], field="suspended")
        folder = self._campaign_dir()
        # Aucun `await` entre ce contrôle et l'écriture : deux demandes simultanées ne passent pas toutes deux.
        if os.path.lexists(os.path.join(folder, "demande.json")) or self._campaign_running() is not None:
            raise LabError("conflict", CAMPAIGN_MSG["busy"], field="campaign")
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        demande = {"v": 1, "app": app, "budget": budget, "by": by, "at": at,
                   "spec": dict(spec) if spec is not None else None}
        os.makedirs(self._relais_dir(), mode=0o755, exist_ok=True)
        auto_mod.write_atomic(folder, "demande.json", json.dumps(demande, ensure_ascii=False))
        return {"app": app, "budget": budget, "requested_at": at, "spec": spec is not None}

    async def op_relais_campaign_stop(self, c: Caller, mode: Any = None) -> dict:
        by = self._superuser_only(c)
        if mode not in ("annuler", "terminer"):
            raise LabError("invalid", CAMPAIGN_MSG["mode"], field="mode")
        folder = self._campaign_dir()
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        request = os.path.join(folder, "demande.json")
        if os.path.lexists(request):
            # Campagne seulement DEMANDÉE : la demande est retirée, quel que soit `mode`. Aucun arret.json :
            # il n'y a rien à arrêter, et un arrêt laissé là s'appliquerait à la campagne suivante.
            data = self._campaign_request_raw() or {}
            try:
                os.unlink(request)
            except FileNotFoundError:
                pass                       # l'orchestrateur vient de la prendre : c'est une campagne, plus bas
            else:
                shown = data.get("app")
                return {"app": shown if isinstance(shown, str) else None, "mode": "annuler",
                        "requested_at": at, "removed_request": True}
        camp = self._campaign_running()
        if camp is None:
            raise LabError("conflict", CAMPAIGN_MSG["none"], field="campaign")
        auto_mod.write_atomic(folder, "arret.json",
                              json.dumps({"v": 1, "mode": mode, "by": by, "at": at}, ensure_ascii=False))
        shown = camp.get("app")
        return {"app": shown if isinstance(shown, str) else None, "mode": mode, "requested_at": at,
                "removed_request": False}

    async def op_relais_observe(self, c: Caller) -> dict:
        viewer = self._superuser_only(c)
        uid = self._relais_uid()
        ws = self.ws.get(uid) if uid else None
        if ws is None or not ws.app:
            raise LabError("no_workspace", "Le relais n'a pas d'espace ouvert.")
        # Ticket d'OBSERVATEUR (usage unique, 60 s) : la passerelle laisse entrer le superutilisateur
        # dans l'espace d'un autre (ws_authorize) — rien d'autre n'est ouvert ni remis.
        ticket = self.access.ticket("ws", viewer, uid)
        return {"url": f"{self.ws.url(uid)}?ticket={ticket}", "app": ws.app}


    # ═════════════════════════════════════════════════════════════════════════
    # Tâches de nuit (chantier « automatisation-ui », contrat v2, I5) — superutilisateur seul,
    # entrée web seule. Tout le travail est dans labmcp/auto.py ; ici, la garde d'appelant.
    # ═════════════════════════════════════════════════════════════════════════
    async def op_auto(self, c: Caller) -> dict:
        self._superuser_only(c)
        return await self.auto.state()

    async def op_auto_journal(self, c: Caller, passage: Any = None, n: Any = None) -> dict:
        self._superuser_only(c)
        return await self.auto.journal(passage, n)

    async def op_auto_pause_put(self, c: Caller, reason: Any = None) -> dict:
        return await self.auto.pause_put(self._superuser_only(c), reason)

    async def op_auto_pause_delete(self, c: Caller) -> dict:
        self._superuser_only(c)
        return await self.auto.pause_delete()

    async def op_auto_calendrier_put(self, c: Caller, jours: Any = None) -> dict:
        return await self.auto.calendrier_put(self._superuser_only(c), jours)

    async def op_auto_calendrier_delete(self, c: Caller) -> dict:
        self._superuser_only(c)
        return await self.auto.calendrier_delete()

    async def op_auto_exclus_put(self, c: Caller, apps: Any = None) -> dict:
        self._superuser_only(c)
        return await self.auto.exclus_put(apps)

    async def op_auto_rotation_put(self, c: Caller, tache: Any = None, app: Any = None) -> dict:
        self._superuser_only(c)
        return await self.auto.rotation_put(tache, app)

    async def op_auto_prompts(self, c: Caller) -> dict:
        self._superuser_only(c)
        return await self.auto.prompts()

    async def op_auto_prompt_put(self, c: Caller, nom: Any = None, texte: Any = None) -> dict:
        return await self.auto.prompt_put(self._superuser_only(c), nom, texte)

    async def op_auto_prompt_delete(self, c: Caller, nom: Any = None) -> dict:
        self._superuser_only(c)
        return await self.auto.prompt_delete(nom)

    async def op_auto_token_put(self, c: Caller, cible: Any = None, token: Any = None) -> dict:
        self._superuser_only(c)
        return await self.auto.token_put(cible, token)

    async def op_auto_demande_post(self, c: Caller, type: Any = None, tache: Any = None) -> dict:  # noqa: A002
        return await self.auto.demande_post(self._superuser_only(c), type, tache)
