"""Espaces de travail — cycle de vie et contrôle d'accès (contrat I3).

Un espace = un conteneur `ws-<uid>` sur SON réseau `ws-net-<uid>`, ouvert sur UN
projet. Ce module est le seul endroit du moteur qui lance `docker` lui-même
(le contrat confie la création des conteneurs et réseaux d'espaces au moteur) :
toujours en liste d'arguments, avec des noms dérivés d'un uid et d'un nom d'app
déjà validés — jamais d'une chaîne libre de l'appelant.

ACHEMINEMENT (décision du §8, éprouvée en réel) : le Caddy du lab ne route que
vers sso-net, où un espace ne doit jamais être. Une passerelle (`lab-ws-gateway`,
gateway/Caddyfile) a un pied sur sso-net et un pied sur le réseau de chaque
espace ouvert — c'est le moteur qui l'y connecte ici, et l'en retire. Deux
espaces n'ont aucun réseau commun.

ACCÈS : `lab-admin` obtient un TICKET (usage unique, 60 s), que la première
requête échange contre un COOKIE lié à (personne, espace visé) et limité au
chemin `/ws/<uid>/`. La passerelle interroge `authorize()` à CHAQUE requête,
demande d'« upgrade » WebSocket comprise.

DEUX SERVICES DANS UN ESPACE (chantier espace-chat) : l'éditeur (`:8080`, servi
sous `/ws/<uid>/`) et le service de conversation (`:8090`, servi sous
`/ws/<uid>/_chat/`). Même conteneur, même réseau, même ticket, même cookie,
même décision : la cible (`target`) ne choisit que l'URL rendue et le service
dont on attend qu'il réponde. Ouvrir l'un ne ferme pas l'autre.

DEUX MODES (chantier claude-code-app-builder, I1) : « projet » (le clone d'un
projet monté sur `/work/<app>`, jeton du moteur, jeton GitHub) et « conception »
(aucun projet : deux tmpfs, ni jeton du moteur ni jeton GitHub, une étiquette
`spec_id` que le moteur ne vérifie pas). Les deux modes ont en plus le tmpfs `/run/lab-modal`
(clé Modal remise par le navigateur, chantier modal-ia). Même nom de conteneur, même réseau, même
enfermement : un dev n'a toujours qu'UN espace, et ouvrir l'un ferme l'autre.

Tout l'état est en mémoire, et seuls des condensats (SHA-256) des jetons,
tickets et cookies sont gardés. Un redémarrage du moteur invalide donc tous les
jetons d'espace : `reconcile()` ferme alors les espaces restés ouverts plutôt
que de laisser tourner des conteneurs dont le jeton ne vaut plus rien. Un espace
en conception est fermé de la même façon (décision du §8, voir `reconcile`).
"""
from __future__ import annotations

import asyncio
import hashlib
import math
import os
import secrets
import time
from dataclasses import dataclass, field
from urllib.parse import urlencode

import httpx

from . import procs
from .access import TICKET_TTL, Access, digest as _h
from .auth import WS_TOKEN_PREFIX
from .config import Config
from .errors import LabError

HEARTBEAT = ".local/share/code-server/heartbeat"  # touché par code-server tant qu'une fenêtre est connectée
# (relais, I4bis) Touché par l'orchestrateur du relais toutes les 60 s pendant une session d'agent
# (`docker exec … claude -p` ne passe ni par la passerelle ni par code-server).
AGENT_ACTIVITY = ".lab/agent-activity"

# Cibles d'ouverture (API.md §3.6) : cible → (sous-dossier servi par la passerelle, paramètres de l'URL).
# Contrat claude-code-app-builder v3 : Claude n'est plus proposé dans l'écran de conversation ACP
# (« chat-claude » supprimée) ; il se parle dans VS Code, disposition « conversation » : le fichier
# d'espace CONV, écrit par l'image à chaque démarrage (I2), ouvert par `?workspace=`.
CHAT = "_chat/"
CONV = "/tmp/lab-ws/conversation.code-workspace"
TARGETS: dict[str, tuple[str, dict[str, str]]] = {
    "editor": ("", {}),
    "conversation": ("", {"workspace": CONV}),
    "chat-vibe": (CHAT, {"agent": "vibe"}),
}


def target_url(base: str, target: str, ticket: str) -> str:
    """URL d'une cible : paramètres de la cible, puis le ticket. `/` laissé tel quel dans la valeur
    de `workspace` (forme écrite au contrat) ; le ticket est en base64 URL, rien à échapper."""
    sub, params = TARGETS[target]
    return f"{base}{sub}?{urlencode({**params, 'ticket': ticket}, safe='/')}"
READY_TIMEOUT = 25      # attente de la cible demandée, éditeur comme conversation (conception : les deux, même limite)
CLOCK_SLACK = 5         # un `last_activity_ms` plus loin que cela dans le futur est une erreur du service

# Mode conception (I1). L'utilisateur `coder` de l'image : uid/gid 1000 (workspace/Dockerfile,
# « groupadd -g 1000 coder », « useradd -u 1000 -g 1000 … coder ») — à suivre si l'image change.
CODER_UID = CODER_GID = 1000
DESIGN_WORK = "/work/conception"        # tmpfs, 0755 : `.mcp.json` et `LISEZMOI.md`, sans secret
DESIGN_RUN = "/run/lab-conception"      # tmpfs, 0700 : le seul emplacement du jeton `abt_` (I2)
# tmpfs 0700, dans les DEUX modes (chantier modal-ia, I6) : seul emplacement de la clé Modal que le
# navigateur du titulaire remet à son espace (`POST /ws/<uid>/_chat/api/modal-key`). Vide sinon ;
# disparaît avec le conteneur. Le service de l'espace refuse d'écrire ailleurs que sur un tmpfs.
MODAL_RUN = "/run/lab-modal"


def modal_tmpfs() -> list[str]:
    return ["--tmpfs", f"{MODAL_RUN}:rw,nosuid,nodev,noexec,size=64k,uid={CODER_UID},gid={CODER_GID},mode=0700"]
DESIGN_MCP_PATH = "/app-builder-api/api/mcp/"
SPEC_ID_MAX = 2 ** 63 - 1               # identifiant d'App Builder : un bigint PostgreSQL au plus
MODE_PROJECT, MODE_DESIGN = "projet", "conception"


def valid_spec_id(value) -> bool:
    """Entier JSON de 1 à 2^63−1 ; ni booléen, ni flottant, ni chaîne."""
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= SPEC_ID_MAX


@dataclass
class Workspace:
    uid: str
    app: str | None                 # None en conception
    token_hash: str                 # "" en conception : aucun jeton du moteur n'y est remis
    opened_by: str
    with_github: bool
    with_git_identity: bool = False
    probe_cookie: str = field(default="", repr=False)   # session interne du moteur (sonde de santé)
    opened_at: float = field(default_factory=time.time)
    last_activity: float = field(default_factory=time.time)
    spec_id: int | None = None      # présent si et seulement si l'espace est en conception

    @property
    def mode(self) -> str:
        return MODE_DESIGN if self.spec_id is not None else MODE_PROJECT

    def view(self) -> dict:
        out = {"open": True, "mode": self.mode, "app": self.app}
        if self.spec_id is not None:
            out["spec_id"] = self.spec_id
        out.update({"opened_by": self.opened_by,
                    "opened_at": _iso(self.opened_at), "last_activity": _iso(self.last_activity),
                    "github_token": self.with_github, "git_identity": self.with_git_identity})
        return out


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


class WorkspaceManager:
    def __init__(self, cfg: Config, access: Access, firewall) -> None:
        self.cfg = cfg
        self.access = access
        self.firewall = firewall
        self._ws: dict[str, Workspace] = {}
        self._lock = asyncio.Lock()
        self._reaper: asyncio.Task | None = None
        self._reconciled = False

    # ── noms ────────────────────────────────────────────────────────────────
    def container(self, uid: str) -> str:
        return f"{self.cfg.ws_prefix}{uid}"

    def network(self, uid: str) -> str:
        return f"{self.cfg.ws_prefix}net-{uid}"

    def home(self, uid: str) -> str:
        return os.path.join(self.cfg.work_dir, uid, ".home")

    def clone(self, uid: str, app: str) -> str:
        return os.path.join(self.cfg.work_dir, uid, app)

    def url(self, uid: str) -> str:
        return f"{self.cfg.public_origin}/ws/{uid}/"

    # ── lecture ─────────────────────────────────────────────────────────────
    def get(self, uid: str) -> Workspace | None:
        return self._ws.get(uid)

    def count(self) -> int:
        return len(self._ws)

    def lookup_token(self, token: str) -> tuple[str, str] | None:
        if not token.startswith(WS_TOKEN_PREFIX):
            return None
        digest = _h(token)
        for ws in self._ws.values():
            if ws.token_hash and secrets.compare_digest(ws.token_hash, digest):
                return ws.uid, ws.app
        return None

    # ── docker ──────────────────────────────────────────────────────────────
    async def _docker(self, *args: str, env: dict[str, str] | None = None, timeout: float = 60) -> tuple[int, str, str]:
        base = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                "HOME": os.environ.get("HOME", "/home/lab")}
        if env:
            base.update(env)
        return await procs.run(["docker", *args], base, cwd="/", timeout=timeout)

    async def _remove(self, uid: str) -> None:
        name, net = self.container(uid), self.network(uid)
        await self._docker("rm", "-f", name)
        await self._docker("network", "disconnect", "-f", net, self.cfg.ws_gateway)
        await self._docker("network", "rm", net)

    async def reconcile(self) -> None:
        """Au démarrage : ferme les espaces d'une vie précédente du moteur — en projet COMME en
        conception (question ouverte du §8 du contrat claude-code-app-builder, tranchée : fermer).

        Un espace en conception n'a pas de jeton du moteur, on pourrait donc le « reprendre » par
        ses étiquettes (`lab.ws.mode`, `lab.ws.spec`). On ne le fait pas : les sessions (cookies)
        et la sonde de santé sont en mémoire et mortes avec l'ancien moteur, le dev doit de toute
        façon repasser par lab-admin pour un nouveau ticket — et rouvrir est alors l'affaire de
        quelques secondes. Fermer garde aussi la règle « un jeton `abt_` par vie de conteneur »
        sans exception : le jeton remis (tmpfs) disparaît avec le conteneur, et un conteneur dont
        le moteur ne sait plus rien (ni `opened_by`, ni `opened_at`, ni l'inactivité) ne reste pas
        en marche hors de toute surveillance. Le filtre `lab.ws=<préfixe>` couvre les deux modes."""
        if self._reconciled:
            return
        self._reconciled = True
        label = f"label=lab.ws={self.cfg.ws_prefix}"
        _, out, _ = await self._docker("ps", "-a", "--filter", label, "--format", "{{.Names}}")
        for name in out.split():
            if name.startswith(self.cfg.ws_prefix) and name not in (self.container(u) for u in self._ws):
                await self._docker("rm", "-f", name)
        _, out, _ = await self._docker("network", "ls", "--filter", label, "--format", "{{.Name}}")
        for net in out.split():
            uid = net[len(self.cfg.ws_prefix) + 4:]
            if net.startswith(self.cfg.ws_prefix + "net-") and uid not in self._ws:
                await self._docker("network", "disconnect", "-f", net, self.cfg.ws_gateway)
                await self._docker("network", "rm", net)

    # ── cycle de vie ────────────────────────────────────────────────────────
    async def open(self, owner: str, app: str, viewer: str, gh_token: str,
                   author: tuple[str, str] | None = None, target: str = "editor",
                   delegated: bool = False) -> dict:
        """Ouvre (ou rejoint) l'espace de `owner` sur `app` ; rend l'URL à ticket de la cible
        demandée (éditeur ou conversation — le même espace, la même session).

        (relais, I4) `owner` est celui qui TRAVAILLE : le propriétaire du projet, ou un délégué
        (`delegated`, étiquette Docker `lab.ws.delegated=1`) — jamais l'un pour l'autre."""
        sub, _ = TARGETS[target]
        async with self._lock:
            await self.reconcile()
            current = self._ws.get(owner)
            if current and current.app != app:
                # « Ouvrir un autre projet ferme le précédent. »
                await self._close_locked(owner)
                current = None
            reused = current is not None
            if not current:
                if len(self._ws) >= self.cfg.ws_max:
                    raise LabError(
                        "workspace_limit",
                        f"{len(self._ws)} espaces de travail sont déjà ouverts sur le lab (maximum "
                        f"{self.cfg.ws_max}). Réessayez quand l'un d'eux sera fermé (arrêt automatique après "
                        f"{self.cfg.ws_idle_min:g} min sans activité).",
                        open=len(self._ws), max=self.cfg.ws_max,
                    )
                # `delegated` en mot-clé, et seulement s'il est vrai : la signature d'avant reste valable
                # pour un appelant (ou un double de test) qui ne connaît pas les délégations.
                current = await self._start(owner, app, viewer, gh_token, author,
                                            **({"delegated": True} if delegated else {}))
            # La cible demandée doit répondre avant que l'URL ne parte (sinon la première page
            # serait un 502). Espace neuf : une seule attente, celle de la cible. Espace rejoint :
            # l'éditeur y tourne déjà (comportement inchangé) ; le service de conversation, lui,
            # a pu ne pas avoir fini de démarrer — on l'attend dans la même limite.
            if not reused or sub:
                await self._wait_ready(current, sub)
            ticket = self.access.ticket("ws", viewer, owner)
            self._start_reaper()
            return {"url": target_url(self.url(owner), target, ticket),
                    "uid": owner, "app": app, "target": target,
                    "reused": reused, "ticket_expires_in": TICKET_TTL, "workspace": current.view()}

    async def _start(self, owner: str, app: str, viewer: str, gh_token: str,
                     author: tuple[str, str] | None, delegated: bool = False) -> Workspace:
        cfg = self.cfg
        clone, home = self.clone(owner, app), self.home(owner)
        if not os.path.isdir(clone):
            raise LabError("unavailable", f"Clone de travail absent pour « {app} » (work-clone.sh n'a rien produit).")
        os.makedirs(home, mode=0o700, exist_ok=True)
        token = WS_TOKEN_PREFIX + secrets.token_urlsafe(32)   # 256 bits
        env = {"LAB_MCP_URL": cfg.public_url, "LAB_MCP_TOKEN": token, "LAB_APP": app, "LAB_UID": owner,
               "GH_TOKEN": gh_token, "LAB_WS_MODE": MODE_PROJECT}
        if author:
            # Auteur des commits (I7) : le compte GitHub du propriétaire, connu en même temps que
            # son jeton. Sans jeton, pas d'identité : rien n'est inventé.
            env["LAB_GIT_AUTHOR_NAME"], env["LAB_GIT_AUTHOR_EMAIL"] = author
        labels = [f"lab.ws.app={app}"] + (["lab.ws.delegated=1"] if delegated else [])
        await self._launch(owner, labels=labels,
                           # Deux montages, et rien d'autre : le projet et la maison du dev
                           # (plus le tmpfs vide de la clé Modal, I6 de modal-ia).
                           mounts=["-v", f"{clone}:/work/{app}", "-v", f"{home}:/home/coder"] + modal_tmpfs(),
                           env=env)
        ws = Workspace(uid=owner, app=app, token_hash=_h(token), opened_by=viewer, with_github=bool(gh_token),
                       with_git_identity=bool(author),
                       # Session interne : le moteur n'est sur aucun réseau d'espace, il sonde
                       # l'éditeur PAR la passerelle. Elle ne compte jamais comme une activité du dev.
                       probe_cookie=self.access.engine_session("ws", owner))
        self._ws[owner] = ws
        return ws

    def design_spec(self, owner: str, spec_id: int) -> tuple[list[str], list[str], dict[str, str]]:
        """Étiquettes, montages et environnement d'un espace en conception (I1), EXACTEMENT :
        la maison et trois tmpfs (dont celui de la clé Modal, I6 de modal-ia) ; quatre variables, aucun secret. Ni `LAB_MCP_TOKEN`, ni
        `LAB_MCP_URL`, ni `GH_TOKEN`, ni `LAB_APP`, ni identité git."""
        if not valid_spec_id(spec_id):
            raise LabError("invalid", "spec_id doit être un entier ≥ 1.", field="spec_id")
        owner_opts = f"uid={CODER_UID},gid={CODER_GID}"
        labels = [f"lab.ws.mode={MODE_DESIGN}", f"lab.ws.spec={spec_id}"]
        mounts = ["-v", f"{self.home(owner)}:/home/coder",
                  "--tmpfs", f"{DESIGN_WORK}:rw,nosuid,nodev,exec,size=64m,{owner_opts},mode=0755",
                  "--tmpfs", f"{DESIGN_RUN}:rw,nosuid,nodev,noexec,size=1m,{owner_opts},mode=0700"] + modal_tmpfs()
        env = {"LAB_UID": owner, "LAB_WS_MODE": MODE_DESIGN, "LAB_DESIGN_SPEC_ID": str(spec_id),
               "LAB_APP_BUILDER_MCP_URL": self.cfg.public_origin + DESIGN_MCP_PATH}
        return labels, mounts, env

    async def _start_design(self, owner: str, spec_id: int, viewer: str) -> Workspace:
        labels, mounts, env = self.design_spec(owner, spec_id)
        os.makedirs(self.home(owner), mode=0o700, exist_ok=True)
        await self._launch(owner, labels=labels, mounts=mounts, env=env)
        ws = Workspace(uid=owner, app=None, token_hash="", opened_by=viewer, with_github=False,
                       with_git_identity=False, spec_id=spec_id,
                       probe_cookie=self.access.engine_session("ws", owner))
        self._ws[owner] = ws
        return ws

    def run_args(self, owner: str, labels: list[str], mounts: list[str], env_keys: list[str]) -> list[str]:
        """La ligne `docker run` d'un espace, commune aux deux modes ; seuls changent les
        étiquettes propres au mode, les montages et la LISTE des variables (leurs valeurs ne
        passent jamais sur la ligne de commande)."""
        cfg = self.cfg
        name, net = self.container(owner), self.network(owner)
        args = ["run", "-d", "--name", name, "--hostname", name, "--restart", "no",
                "--label", f"lab.ws={cfg.ws_prefix}"]
        for label in labels:
            args += ["--label", label]
        args += [
            "--network", net,
            # Enfermement (I3) : ni socket Docker, ni privilège, ni capacité.
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--memory", cfg.ws_memory, "--memory-swap", cfg.ws_memory,
            "--cpus", cfg.ws_cpus, "--pids-limit", str(cfg.ws_pids),
            *mounts,
        ]
        # Valeurs lues dans l'environnement du client docker : jamais sur
        # sa ligne de commande (lisible par `ps`), jamais sur disque.
        for key in env_keys:
            args += ["-e", key]
        if cfg.ws_public_via_host:
            # L'URL publique du lab, jointe par l'hôte (edge-router) : ne dépend
            # pas du NAT en épingle de la box.
            args += ["--add-host", f"{cfg.domain}:host-gateway"]
        args.append(cfg.ws_image)
        return args

    async def _launch(self, owner: str, labels: list[str], mounts: list[str], env: dict[str, str]) -> None:
        """Réseau propre, conteneur, raccordement de la passerelle — les deux modes."""
        cfg = self.cfg
        net = self.network(owner)
        # Pare-feu des ponts d'espace (I3 v7) : vérifié AVANT chaque ouverture. S'il ne peut pas
        # être posé, l'espace n'est pas ouvert — il joindrait les ports de l'hôte.
        await self.firewall.ensure()
        await self._remove(owner)  # reste éventuel d'une ouverture interrompue
        bridge = cfg.ws_bridge_prefix + "w" + _h(net)[:10]     # nom d'interface ≤ 15 caractères
        code, _, err = await self._docker("network", "create", "--label", f"lab.ws={cfg.ws_prefix}",
                                          "-o", f"com.docker.network.bridge.name={bridge}", net)
        if code != 0:
            raise LabError("failed", f"Création du réseau de l'espace impossible : {err.strip()[-200:]}")
        code, _, err = await self._docker(*self.run_args(owner, labels, mounts, list(env)), env=env, timeout=120)
        if code != 0:
            await self._remove(owner)
            raise LabError("failed", f"Démarrage de l'espace impossible : {err.strip()[-300:]}")
        code, _, err = await self._docker("network", "connect", net, cfg.ws_gateway)
        if code != 0:
            await self._remove(owner)
            raise LabError("unavailable", f"Passerelle des espaces ({cfg.ws_gateway}) injoignable : {err.strip()[-200:]}")

    # ── mode conception (I1) ────────────────────────────────────────────────
    async def open_design(self, owner: str, spec_id: int) -> dict:
        """Ouvre l'espace de `owner` en conception sur `spec_id` (étiquette, jamais vérifiée auprès
        d'App Builder). Projet ouvert, ou conception sur une autre spec : fermé puis rouvert. Même
        spec : réutilisé, avec un nouveau ticket. Rend l'URL de VS Code, une fois l'éditeur ET le
        service `:8090` prêts — le récepteur du jeton d'App Builder (I2) est ce service. L'URL est
        celle de la cible « conversation » (contrat v3) : VS Code en disposition conversation."""
        if not valid_spec_id(spec_id):
            raise LabError("invalid", "spec_id doit être un entier ≥ 1.", field="spec_id")
        async with self._lock:
            await self.reconcile()
            current = self._ws.get(owner)
            if current and current.spec_id != spec_id:
                await self._close_locked(owner)
                current = None
            if not current:
                if len(self._ws) >= self.cfg.ws_max:
                    raise LabError(
                        "workspace_limit",
                        f"{len(self._ws)} espaces de travail sont déjà ouverts sur le lab (maximum "
                        f"{self.cfg.ws_max}). Réessayez quand l'un d'eux sera fermé (arrêt automatique après "
                        f"{self.cfg.ws_idle_min:g} min sans activité).",
                        open=len(self._ws), max=self.cfg.ws_max,
                    )
                current = await self._start_design(owner, spec_id, owner)
            # Les deux services, dans UNE limite commune (celle de l'ouverture d'un projet). Passé ce
            # délai, l'URL est rendue quand même, comme pour un projet.
            deadline = time.time() + READY_TIMEOUT
            for sub in ("", CHAT):
                await self._wait_ready(current, sub, timeout=max(0.0, deadline - time.time()))
            ticket = self.access.ticket("ws", owner, owner)
            self._start_reaper()
            return {"url": target_url(self.url(owner), "conversation", ticket), "target": "conversation",
                    "workspace": current.view()}

    async def close_design(self, uid: str) -> bool:
        """Ferme l'espace de `uid` s'il est en conception ; ne touche jamais un espace en projet."""
        async with self._lock:
            current = self._ws.get(uid)
            if current is None or current.mode != MODE_DESIGN:
                return False
            return await self._close_locked(uid)

    async def _probe(self, ws: Workspace, path: str, timeout: float = 3) -> httpx.Response | None:
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                return await client.get(f"{self.cfg.ws_gateway_url}/ws/{ws.uid}/{path}",
                                        headers={"Cookie": f"{Access.cookie_name('ws', ws.uid)}={ws.probe_cookie}"})
        except httpx.HTTPError:
            return None

    async def _wait_ready(self, ws: Workspace, sub: str = "", timeout: float = READY_TIMEOUT) -> bool:
        """Attend que la cible réponde derrière la passerelle (sinon la première page du dev
        serait une erreur 502) : l'éditeur (`sub` vide), ou le service de conversation
        (`sub` = « _chat/ », dont `/healthz` rend 200 dès qu'il peut servir). Même limite pour
        les deux. Un service qui ne répond pas à temps n'est pas une erreur d'ouverture : l'URL
        est rendue quand même, comme pour l'éditeur."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            r = await self._probe(ws, sub + "healthz")
            if r is not None and (r.status_code == 200 if sub else r.status_code < 500):
                return True
            await asyncio.sleep(0.7)
        return False

    async def close(self, uid: str) -> bool:
        async with self._lock:
            return await self._close_locked(uid)

    async def _close_locked(self, uid: str) -> bool:
        ws = self._ws.pop(uid, None)
        self.access.drop("ws", uid)
        await self._remove(uid)
        return ws is not None

    # ── contrôle d'accès, à chaque requête ──────────────────────────────────
    def authorize(self, target: str, forwarded_uri: str, cookie_header: str, allowed) -> tuple[str, dict]:
        ws = self._ws.get(target)
        if ws is None:
            return "deny", {"reason": "espace fermé"}

        def touch() -> None:
            ws.last_activity = time.time()

        # `landings` ne touche pas à la décision : seulement à l'adresse de retour après l'échange
        # d'un ticket (la conversation revient sur la conversation, paramètre `agent` conservé).
        return self.access.authorize("ws", target, forwarded_uri, cookie_header, allowed, touch, landings=(CHAT,))

    # ── arrêt après inactivité ──────────────────────────────────────────────
    async def _activity(self, ws: Workspace) -> float:
        """Dernier signe de vie : dernière requête du dev passée par la passerelle, ou dernier
        battement de code-server (`GET /healthz` → `lastHeartbeat`, en ms). Le battement continue
        tant qu'une fenêtre de l'éditeur est connectée, même sans nouvelle requête HTTP — c'est lui
        qui évite de fermer un espace où quelqu'un tape. `/healthz` ne fait pas battre le cœur, et
        la passerelle ne garde aucune connexion ouverte vers l'éditeur (keepalive off) : sonder ne
        prolonge donc pas la vie d'un espace.

        Troisième signe (chantier espace-chat) : `last_activity_ms` du service de conversation
        (`GET :8090/activity`, par la passerelle). Une conversation ne tient qu'un WebSocket ouvert
        — aucune requête ne passe pendant qu'un tour d'assistant dure, et code-server ne bat pas si
        l'éditeur n'est pas ouvert : sans ce signe, l'espace serait fermé sous une conversation en
        cours. Service absent, en erreur ou rendant n'importe quoi ⇒ IGNORÉ : ni une raison de
        garder l'espace, ni une raison de le fermer.

        Quatrième signe (chantier relais, I4bis) : la date de `<maison>/.lab/agent-activity`, touché
        par l'orchestrateur pendant une session d'agent. Mêmes gardes que le battement : au-delà de
        l'horloge + CLOCK_SLACK, ignoré. Vaut pour tout espace."""
        last = max(ws.last_activity, await self._chat_activity(ws), self._agent_activity(ws))
        r = await self._probe(ws, "healthz")
        try:
            beat = float(r.json().get("lastHeartbeat") or 0) / 1000 if r is not None and r.status_code == 200 else 0
        except (ValueError, TypeError, AttributeError):
            beat = 0
        # Même règle que pour la conversation : le dev tient le processus qui répond sur
        # `healthz` et la date du fichier de battement. Un battement infini ou dans le futur
        # est une erreur, pas une activité — il garderait l'espace ouvert indéfiniment.
        if not math.isfinite(beat) or beat > time.time() + CLOCK_SLACK:
            beat = 0
        if not beat:
            try:  # repli : le même battement, écrit par code-server dans la maison
                beat = os.stat(os.path.join(self.home(ws.uid), HEARTBEAT)).st_mtime
            except OSError:
                beat = 0
            if beat > time.time() + CLOCK_SLACK:
                beat = 0
        return max(last, beat)

    def _agent_activity(self, ws: Workspace) -> float:
        """(relais, I4bis) Date de modification de `<maison>/.lab/agent-activity`, en secondes ; 0 si
        le fichier est absent ou illisible, ou si sa date est dans le futur (le dev tient sa maison :
        une date infinie garderait l'espace ouvert indéfiniment)."""
        try:
            mtime = os.stat(os.path.join(self.home(ws.uid), AGENT_ACTIVITY)).st_mtime
        except (OSError, ValueError):
            return 0
        if not math.isfinite(mtime) or mtime <= 0 or mtime > time.time() + CLOCK_SLACK:
            return 0
        return mtime

    async def _chat_activity(self, ws: Workspace) -> float:
        """Dernière activité déclarée par le service de conversation, en secondes ; 0 si elle est
        illisible. Jamais dans le futur : une valeur au-delà de l'horloge (les deux conteneurs ont
        celle de l'hôte) est une erreur du service, pas une activité — elle garderait l'espace
        ouvert indéfiniment."""
        r = await self._probe(ws, CHAT + "activity")
        if r is None or r.status_code != 200:
            return 0
        try:
            value = r.json().get("last_activity_ms")
        except (ValueError, TypeError, AttributeError):
            return 0
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            return 0
        seconds = value / 1000
        return seconds if seconds <= time.time() + CLOCK_SLACK else 0

    def _start_reaper(self) -> None:
        if self._reaper is None or self._reaper.done():
            self._reaper = asyncio.create_task(self._reap(), name="lab-ws-reaper")

    async def _reap(self) -> None:
        while self._ws:
            await asyncio.sleep(min(30, max(2, self.cfg.ws_idle_min * 60 / 4)))
            now = time.time()
            self.access.purge()
            try:   # les règles ont pu être vidées par un tiers : reposées ici (au plus toutes les 2 min)
                await self.firewall.ensure()
            except Exception:
                pass
            limit = self.cfg.ws_idle_min * 60
            for uid, ws in list(self._ws.items()):
                if now - await self._activity(ws) <= limit:
                    continue
                async with self._lock:
                    if self._ws.get(uid) is ws and time.time() - await self._activity(ws) > limit:
                        await self._close_locked(uid)
                        self.on_idle_close(uid)

    def on_idle_close(self, uid: str) -> None:  # remplacé par le moteur (audit)
        pass
