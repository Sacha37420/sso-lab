"""Espace « conception » (I1) — essai Docker RÉEL, conteneurs jetables `zz-conc-*`.

Le code livré (`_start_design`, `_start`, `_launch`, `run_args`, `close_design`, `reconcile`) lance de
vrais conteneurs, que `docker inspect` décrit ensuite. Remplacés, et rien d'autre :
  • le pare-feu (il toucherait l'iptables de l'hôte) — le pont est préfixé « zzc », hors des règles `lws+` ;
  • l'image : `python:3.12-slim` (LAB_WS_IMAGE), à qui `run_args` ajoute `sleep infinity` APRÈS le nom
    de l'image — seule différence avec la ligne livrée, pour que le conteneur reste en vie ;
  • la passerelle : un conteneur jetable `zz-conc-mcpgw` sur son propre réseau.
Lancé par tests/design/run.sh (socket Docker monté, dossier de travail au même chemin que sur l'hôte).
"""
import asyncio
import json
import os
import subprocess
import sys
import tempfile

ROOT = tempfile.mkdtemp(prefix="zz-conc-root-")
os.makedirs(os.path.join(ROOT, "scripts"))
open(os.path.join(ROOT, "scripts", "lab-lock.sh"), "w").close()
WORK = os.environ["ZZ_WORK"]          # chemin de l'hôte, monté au même chemin
os.environ.update(LAB_ROOT=ROOT, DOMAIN="lab.test", LAB_SUPERUSER="zzroot",
                  LAB_STATE_DIR=os.path.join(ROOT, ".lab-state"), LAB_WORK_DIR=WORK,
                  LAB_WS_PREFIX="zz-conc-mcpws-", LAB_WS_BRIDGE_PREFIX="zzc", LAB_WS_GATEWAY="zz-conc-mcpgw",
                  LAB_WS_IMAGE="python:3.12-slim")

from labmcp import config  # noqa: E402
from labmcp.access import Access  # noqa: E402
from labmcp.workspaces import WorkspaceManager  # noqa: E402

CFG = config.load()
NAME = "zz-conc-mcpws-alice"
failures: list[str] = []


def check(cond: bool, label: str) -> None:
    print(("  ok   " if cond else "  ÉCHEC ") + label)
    if not cond:
        failures.append(label)


def sh(*args: str) -> str:
    return subprocess.run(args, capture_output=True, text=True).stdout.strip()


def inspect(name: str) -> dict:
    out = sh("docker", "inspect", name)
    data = json.loads(out) if out else []
    return data[0] if data else {}


def image_env() -> set[str]:
    return set(json.loads(sh("docker", "image", "inspect", CFG.ws_image))[0]["Config"]["Env"] or [])


class Manager(WorkspaceManager):
    def __init__(self):
        class _Fw:
            async def ensure(self, force=False):
                return None
        super().__init__(CFG, Access(secure_cookies=True), _Fw())

    def run_args(self, *a, **kw):
        return super().run_args(*a, **kw) + ["sleep", "infinity"]


async def main() -> None:
    base_env = image_env()

    print("── conception (spec 12) ──")
    m = Manager()
    await m._start_design("alice", 12, "alice")
    d = inspect(NAME)
    env = [e for e in d["Config"]["Env"] if e not in base_env]
    print("  environnement ajouté :", env)
    check(sorted(env) == sorted(["LAB_UID=alice", "LAB_WS_MODE=conception", "LAB_DESIGN_SPEC_ID=12",
                                 "LAB_APP_BUILDER_MCP_URL=https://lab.test/app-builder-api/api/mcp/"]),
          "environnement exactement celui d'I1")
    keys = {e.split("=", 1)[0] for e in d["Config"]["Env"]}
    check(not keys & {"LAB_MCP_TOKEN", "LAB_MCP_URL", "GH_TOKEN", "LAB_APP", "LAB_GIT_AUTHOR_NAME",
                      "LAB_GIT_AUTHOR_EMAIL"}, "ni LAB_MCP_TOKEN, ni LAB_MCP_URL, ni GH_TOKEN, ni LAB_APP, ni identité git")
    mounts = [(x["Type"], x.get("Source"), x["Destination"]) for x in d["Mounts"]]
    print("  Mounts :", mounts)
    print("  Tmpfs  :", d["HostConfig"]["Tmpfs"])
    check(mounts == [("bind", f"{WORK}/alice/.home", "/home/coder")], "un seul montage lié : la maison")
    check(set((d["HostConfig"]["Tmpfs"] or {})) == {"/work/conception", "/run/lab-conception", "/run/lab-modal"}, "trois tmpfs, et eux seuls")
    check(not d["HostConfig"].get("Mounts") and not d["HostConfig"].get("VolumesFrom"), "aucun autre montage")
    labels = {k: v for k, v in d["Config"]["Labels"].items() if k.startswith("lab.")}
    print("  étiquettes :", labels)
    check(labels == {"lab.ws": "zz-conc-mcpws-", "lab.ws.mode": "conception", "lab.ws.spec": "12"},
          "étiquettes lab.ws, lab.ws.mode, lab.ws.spec ; pas de lab.ws.app")
    check(not any(k.startswith("caddy") for k in d["Config"]["Labels"]), "aucun label caddy")
    hc = d["HostConfig"]
    check(hc["CapDrop"] == ["ALL"] and "no-new-privileges" in (hc["SecurityOpt"] or []) and not hc["Privileged"],
          "enfermement : cap-drop ALL, no-new-privileges, non privilégié")
    check(hc["NetworkMode"] == "zz-conc-mcpws-net-alice", "réseau propre à l'espace")
    check(hc["ExtraHosts"] == ["lab.test:host-gateway"], "--add-host du domaine")
    check(hc["PidsLimit"] == CFG.ws_pids and hc["Memory"] > 0 and hc["NanoCpus"] > 0, "limites")
    nets = set(inspect("zz-conc-mcpgw")["NetworkSettings"]["Networks"])
    check("zz-conc-mcpws-net-alice" in nets, "passerelle raccordée au réseau de l'espace")
    stat = sh("docker", "exec", NAME, "stat", "-c", "%n %u:%g %a", "/work/conception", "/run/lab-conception")
    print("  stat :", stat.replace("\n", " | "))
    check(stat.splitlines() == ["/work/conception 1000:1000 755", "/run/lab-conception 1000:1000 700"],
          "tmpfs : propriétaire coder (1000:1000), modes 0755 et 0700")
    mtab = sh("docker", "exec", NAME, "sh", "-c", "grep -E ' /(work/conception|run/lab-conception) ' /proc/mounts")
    print("  /proc/mounts :", mtab.replace("\n", " | "))
    check(all(line.split()[2] == "tmpfs" for line in mtab.splitlines()) and len(mtab.splitlines()) == 2,
          "ce sont bien des tmpfs")
    w = subprocess.run(["docker", "exec", "-u", "1000:1000", NAME, "sh", "-c",
                        "umask 077; echo x > /run/lab-conception/f && echo y > /work/conception/g && echo ok"],
                       capture_output=True, text=True).stdout.strip()
    check(w == "ok", "coder (1000) écrit dans les deux tmpfs")
    r = subprocess.run(["docker", "exec", "-u", "1001:1001", NAME, "ls", "/run/lab-conception"],
                       capture_output=True, text=True)
    check(r.returncode != 0, "un autre uid ne lit pas /run/lab-conception (0700)")

    print("── fermeture ──")
    check(await m.close_design("alice") is True, "close_design ferme la conception")
    check(inspect(NAME) == {}, "conteneur retiré")
    check(sh("docker", "network", "ls", "-q", "--filter", "name=^zz-conc-mcpws-net-alice$") == "", "réseau retiré")

    print("── projet (inchangé, plus LAB_WS_MODE=projet) ──")
    os.makedirs(os.path.join(WORK, "alice", "zzapp"), exist_ok=True)
    await m._start("alice", "zzapp", "alice", "gho_FAUX", None)
    d = inspect(NAME)
    keys = sorted(e.split("=", 1)[0] for e in d["Config"]["Env"] if e not in base_env)
    print("  variables ajoutées :", keys)
    check(keys == sorted(["LAB_MCP_URL", "LAB_MCP_TOKEN", "LAB_APP", "LAB_UID", "GH_TOKEN", "LAB_WS_MODE"]),
          "variables d'un projet : les mêmes qu'avant, plus LAB_WS_MODE")
    check("LAB_WS_MODE=projet" in d["Config"]["Env"], "LAB_WS_MODE=projet")
    mounts = sorted((x["Type"], x["Destination"]) for x in d["Mounts"])
    check(mounts == [("bind", "/home/coder"), ("bind", "/work/zzapp")] and not d["HostConfig"].get("Tmpfs"),
          "projet : clone et maison, aucun tmpfs")
    labels = {k: v for k, v in d["Config"]["Labels"].items() if k.startswith("lab.")}
    check(labels == {"lab.ws": "zz-conc-mcpws-", "lab.ws.app": "zzapp"}, "étiquettes d'un projet inchangées")
    check(await m.close_design("alice") is False and inspect(NAME) != {}, "close_design ne ferme pas un projet")
    await m.close("alice")

    print("── reconcile : un espace en conception d'une vie précédente est fermé ──")
    await m._start_design("alice", 7, "alice")
    check(inspect(NAME) != {}, "espace en conception lancé")
    fresh = Manager()
    await fresh.reconcile()
    check(inspect(NAME) == {}, "fermé par reconcile() d'un moteur neuf")
    check(sh("docker", "network", "ls", "-q", "--filter", "name=^zz-conc-mcpws-net-alice$") == "", "son réseau aussi")

    print(f"\n{'ÉCHECS : ' + str(len(failures)) if failures else 'Tout est vert.'}")
    sys.exit(1 if failures else 0)


asyncio.run(main())
