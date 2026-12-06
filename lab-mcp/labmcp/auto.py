"""Tâches de nuit (chantier « automatisation-ui », contrat v2 : I1, I2, I5) — partie du moteur.

Le moteur ne lance JAMAIS un passage ni Claude : il lit l'état par `automatisation/bin/auto.sh`
(sous-commandes de lecture et de réglage d'I2), écrit les fichiers d'I1 (pause, jetons Claude,
demande) et c'est l'hôte (unité systemd utilisateur, I3) qui traite une demande.

Règles tenues ici :
  • auto.sh n'est appelé que par ARGV FIXE (`AUTO_COMMANDS`, liste fermée distincte de
    `procs.ALLOWED_SCRIPTS`, qui ne vise que `scripts/`) ; une valeur venue de l'appelant n'entre
    dans l'argv qu'aux positions prévues et après validation (passage, n, tâche, app) ;
  • environnement de `procs.base_env` + `LAB_STATE_DIR` toujours posé (I2), stdin fermé, 30 s ;
  • une sortie d'erreur d'auto.sh n'est jamais rendue brute : soit un message fixe (503), soit la
    première ligne de stderr pour un refus (code 2), bornée à 200 caractères sans caractère de contrôle ;
  • un jeton Claude n'est jamais rendu, journalisé ni passé en argument : il est écrit 0600,
    atomiquement (fichier temporaire du même dossier puis `os.replace`), puis oublié.
"""
from __future__ import annotations

import asyncio
import contextlib
import datetime
import json
import os
import re
import tempfile
import uuid
from typing import Any

from . import procs
from .config import Config
from .errors import LabError

AUTO_SCRIPT = os.path.join("automatisation", "bin", "auto.sh")
AUTO_TIMEOUT = 30.0
# Les seules formes d'appel (premiers arguments) ; le reste de l'argv est validé avant l'appel.
AUTO_COMMANDS = frozenset({
    ("etat", "--json"), ("reglages", "--json"), ("journal",),
    ("calendrier", "ecrire"), ("calendrier", "depot"), ("exclus", "ecrire"), ("rotation",),
    # (v3, I7) prompts : lecture, surcharge, retour au texte du dépôt
    ("prompts", "--json"), ("prompts", "ecrire"), ("prompts", "depot"),
})

PASSAGE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z][a-z0-9-]{0,40}$")
TACHE_RE = re.compile(r"^[a-z][a-z0-9-]{0,40}$")
APP_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,62}$")          # `_racine` compris (cibles fixes)
PROMPT_RE = re.compile(r"^[a-z0-9_][a-z0-9_-]{0,40}\.md$")
TOKEN_RE = re.compile(r"^sk-ant-[a-z0-9]{2,10}-[A-Za-z0-9_-]{20,400}$")
TYPES = ("lancer", "rattraper", "verifier", "verifier-relais")
REASON_MAX = 200
EXCLUS_MAX = 200
FILE_MAX = 64 * 1024
ETAT_N = 14

UNAVAILABLE = "État des nuits illisible."
WRITE_UNAVAILABLE = "Les réglages des nuits n'ont pas pu être appliqués (auto.sh en erreur)."
TOKEN_INVALID = "Jeton Claude attendu (claude setup-token)."
BUSY = "Une demande est déjà en attente ou en cours."
PAUSED = "Les nuits sont en pause."
PASSAGE_UNKNOWN = "Passage inconnu."
PROMPT_UNKNOWN = "Prompt inconnu."
PROMPT_MAX = 200_000          # garde de forme seulement : la vraie borne (60 000 car.) est jugée par auto.sh


def now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def iso_of(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def _first_line(text: str) -> str:
    for line in procs.strip_ansi(text).splitlines():
        line = re.sub(r"[\x00-\x1f\x7f]", " ", line).strip()
        if line:
            return line[:200]
    return ""


def write_atomic(folder: str, name: str, content: str, *, dir_mode: int = 0o700) -> str:
    """Écrit `folder/name` d'un bloc, 0600 : fichier temporaire du même dossier puis `os.replace`."""
    os.makedirs(folder, mode=dir_mode, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{name}.", suffix=".tmp", dir=folder)   # mkstemp : 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.chmod(tmp, 0o600)
        path = os.path.join(folder, name)
        os.replace(tmp, path)
        return path
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _read_json(path: str) -> tuple[bool, Any]:
    """(présent, objet JSON ou None si illisible / trop gros)."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read(FILE_MAX + 1)
    except FileNotFoundError:
        return False, None
    except OSError:
        return True, None
    if len(raw) > FILE_MAX:
        return True, None
    try:
        return True, json.loads(raw)
    except ValueError:
        return True, None


class Auto:
    def __init__(self, cfg: Config, state_dir) -> None:
        self.cfg = cfg
        self._state_dir = state_dir           # callable : relu à chaque appel, comme registry.state_dir
        self._lock: asyncio.Lock | None = None

    # ── chemins ─────────────────────────────────────────────────────────────
    @property
    def dir(self) -> str:
        return os.path.join(self._state_dir(), "auto")

    def path(self, name: str) -> str:
        return os.path.join(self.dir, name)

    def token_path(self, cible: str) -> str:
        if cible == "nuits":
            return self.path("claude-token")
        return os.path.join(self._state_dir(), "relais", "claude-token")

    def gate(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    # ── auto.sh ─────────────────────────────────────────────────────────────
    async def run(self, args: list[str]) -> tuple[int, str, str]:
        if not any(tuple(args[:len(head)]) == head for head in AUTO_COMMANDS):
            raise ValueError(f"commande auto.sh hors contrat : {args[:2]}")
        script = os.path.join(self.cfg.root, AUTO_SCRIPT)
        if not os.path.isfile(script):
            return 127, "", ""
        env = procs.base_env(self.cfg, self.cfg.quick_lock_timeout)
        env["LAB_STATE_DIR"] = self._state_dir()
        return await procs.run(["bash", script, *args], env, cwd=self.cfg.root, timeout=AUTO_TIMEOUT)

    async def _json(self, args: list[str], *, refusal_field: str | None = None, unavailable: str = UNAVAILABLE,
                    kind: type = dict) -> Any:
        code, out, err = await self.run(args)
        if code == 2 and refusal_field is not None:
            raise LabError("invalid", _first_line(err) or "Valeur refusée.", field=refusal_field)
        if code != 0:
            raise LabError("auto_unavailable", unavailable)
        try:
            data = json.loads(out)
        except ValueError:
            raise LabError("auto_unavailable", unavailable) from None
        if not isinstance(data, kind):
            raise LabError("auto_unavailable", unavailable)
        return data

    async def reglages(self) -> dict:
        return await self._json(["reglages", "--json"])

    # ── lecture ─────────────────────────────────────────────────────────────
    def pause(self) -> dict | None:
        path = self.path("pause")
        present, data = _read_json(path)
        if not present:
            return None
        if isinstance(data, dict):
            return {k: str(data.get(k) or "") for k in ("by", "at", "reason")}
        try:
            at = iso_of(os.stat(path).st_mtime)
        except OSError:
            at = ""
        return {"by": "", "at": at, "reason": ""}

    def token_state(self, cible: str) -> dict:
        try:
            st = os.stat(self.token_path(cible))
        except OSError:
            return {"present": False, "depose_le": None}
        return {"present": True, "depose_le": iso_of(st.st_mtime)}

    def demande(self) -> dict | None:
        for name, etat in (("demande.json", "en_attente"), ("demande.en-cours.json", "en_cours")):
            present, data = _read_json(self.path(name))
            if present:
                data = data if isinstance(data, dict) else {}
                out = {k: data.get(k) for k in ("id", "type", "tache", "by", "at")}
                out["etat"] = etat
                return out
        return None

    def derniere_demande(self) -> dict | None:
        _, data = _read_json(self.path("demande-resultat.json"))
        return data if isinstance(data, dict) else None

    async def state(self) -> dict:
        passages = await self._json(["etat", "--json", str(ETAT_N)], kind=list)
        for p in passages:                    # (v3, I8) « issues » absent des anciens passages ⇒ []
            if isinstance(p, dict) and "issues" not in p:
                p["issues"] = []
        reglages = await self.reglages()
        journal = reglages.pop("pause_journal", [])
        reglages.pop("pause", None)
        return {
            "pause": self.pause(),
            "passages": passages,
            "reglages": reglages,
            "pause_journal": journal if isinstance(journal, list) else [],
            "jetons": {"nuits": self.token_state("nuits"), "relais": self.token_state("relais")},
            "demande": self.demande(),
            "derniere_demande": self.derniere_demande(),
            "consommateur": "inconnu",
        }

    async def journal(self, passage: Any, n: Any) -> dict:
        if not isinstance(passage, str) or not PASSAGE_RE.fullmatch(passage):
            raise LabError("not_found", PASSAGE_UNKNOWN)
        args = ["journal", passage]
        if n is not None:
            if not (isinstance(n, str) and re.fullmatch(r"[0-9]{1,4}", n) and 1 <= int(n) <= 2000):
                raise LabError("invalid", "n : entier de 1 à 2000.", field="n")
            args.append(str(int(n)))
        code, out, _ = await self.run(args)
        if code == 2:
            raise LabError("not_found", PASSAGE_UNKNOWN)
        if code != 0:
            raise LabError("auto_unavailable", UNAVAILABLE)
        try:
            data = json.loads(out)
        except ValueError:
            raise LabError("auto_unavailable", UNAVAILABLE) from None
        if not isinstance(data, dict):
            raise LabError("auto_unavailable", UNAVAILABLE)
        return data

    # ── pause (I1) ──────────────────────────────────────────────────────────
    async def pause_put(self, by: str, reason: Any) -> dict:
        if reason is None:
            reason = ""
        if not isinstance(reason, str) or len(reason) > REASON_MAX:
            raise LabError("invalid", f"reason : texte de {REASON_MAX} caractères au plus.", field="reason")
        reason = re.sub(r"[\x00-\x1f\x7f]", " ", reason).strip()
        async with self.gate():
            current = self.pause()
            if current is not None:
                return {"pause": current}
            pause = {"by": by, "at": now_iso(), "reason": reason}
            write_atomic(self.dir, "pause", json.dumps(pause, ensure_ascii=False))
        return {"pause": pause}

    async def pause_delete(self) -> dict:
        async with self.gate():
            with contextlib.suppress(FileNotFoundError):
                os.unlink(self.path("pause"))
        return {"pause": None}

    # ── réglages (I2) ───────────────────────────────────────────────────────
    async def _with_input(self, args: list[str], payload: dict, field: str) -> dict:
        """Fichier d'entrée 0600 dans A/ (mkstemp), passé à auto.sh ; supprimé s'il reste."""
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".entree-", suffix=".json", dir=self.dir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False)
            return await self._json([*args, tmp], refusal_field=field, unavailable=WRITE_UNAVAILABLE)
        finally:
            with contextlib.suppress(OSError):
                os.unlink(tmp)

    async def calendrier_put(self, by: str, jours: Any) -> dict:
        ok = (isinstance(jours, list) and len(jours) == 7
              and all(isinstance(j, dict) and set(j) <= {"jour", "tache", "cibles"}
                      and all(v is None or isinstance(v, (str, int)) and not isinstance(v, bool)
                              and len(str(v)) <= 2000 for v in j.values())
                      for j in jours))
        if not ok:
            raise LabError("invalid", "jours : 7 objets {jour, tache, cibles} attendus.", field="jours")
        async with self.gate():
            return await self._with_input(["calendrier", "ecrire"], {"jours": jours, "by": by, "at": now_iso()},
                                          "jours")

    async def calendrier_delete(self) -> dict:
        async with self.gate():
            return await self._json(["calendrier", "depot"], unavailable=WRITE_UNAVAILABLE)

    async def exclus_put(self, apps: Any) -> dict:
        if not (isinstance(apps, list) and len(apps) <= EXCLUS_MAX
                and all(isinstance(a, str) and APP_RE.fullmatch(a) for a in apps)):
            raise LabError("invalid", "apps : liste de noms de projet attendue.", field="apps")
        async with self.gate():
            return await self._with_input(["exclus", "ecrire"], {"apps": apps}, "apps")

    async def rotation_put(self, tache: Any, app: Any) -> dict:
        async with self.gate():
            reglages = await self.reglages()
            en_rotation = {r.get("tache") for r in reglages.get("rotations") or [] if isinstance(r, dict)}
            if not (isinstance(tache, str) and TACHE_RE.fullmatch(tache) and tache in en_rotation):
                raise LabError("invalid", "Tâche inconnue ou hors rotation.", field="tache")
            if not (isinstance(app, str) and APP_RE.fullmatch(app)):
                raise LabError("invalid", "app : nom de projet attendu.", field="app")
            return await self._json(["rotation", tache, app, "--json"], refusal_field="app",
                                    unavailable=WRITE_UNAVAILABLE)

    # ── prompts (v3, I7) ────────────────────────────────────────────────────
    async def prompts(self) -> dict:
        return await self._json(["prompts", "--json"])

    @staticmethod
    def _prompt_name(nom: Any) -> str:
        if not isinstance(nom, str) or not PROMPT_RE.fullmatch(nom):
            raise LabError("not_found", PROMPT_UNKNOWN)
        return nom

    async def prompt_put(self, by: str, nom: Any, texte: Any) -> dict:
        nom = self._prompt_name(nom)
        if not isinstance(texte, str) or len(texte) > PROMPT_MAX:
            raise LabError("invalid", "texte : le texte du prompt est attendu.", field="texte")
        async with self.gate():
            os.makedirs(self.dir, mode=0o700, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".entree-", suffix=".json", dir=self.dir)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump({"nom": nom, "texte": texte, "by": by, "at": now_iso()}, fh, ensure_ascii=False)
                code, out, err = await self.run(["prompts", "ecrire", tmp])
            finally:
                with contextlib.suppress(OSError):
                    os.unlink(tmp)
        return self._prompt_result(code, out, err, refusal_field="texte")

    async def prompt_delete(self, nom: Any) -> dict:
        nom = self._prompt_name(nom)
        async with self.gate():
            code, out, err = await self.run(["prompts", "depot", nom])
        return self._prompt_result(code, out, err, refusal_field=None)

    @staticmethod
    def _prompt_result(code: int, out: str, err: str, refusal_field: str | None) -> dict:
        if code == 2:
            first = _first_line(err)
            if refusal_field is None or first.startswith("prompt inconnu"):
                raise LabError("not_found", PROMPT_UNKNOWN)
            raise LabError("invalid", first or "Texte refusé.", field=refusal_field)
        if code != 0:
            raise LabError("auto_unavailable", WRITE_UNAVAILABLE)
        try:
            data = json.loads(out)
        except ValueError:
            raise LabError("auto_unavailable", WRITE_UNAVAILABLE) from None
        if not isinstance(data, dict):
            raise LabError("auto_unavailable", WRITE_UNAVAILABLE)
        return data

    # ── jetons (I1) — écriture seule ───────────────────────────────────────
    async def token_put(self, cible: Any, token: Any) -> dict:
        if cible not in ("nuits", "relais"):
            raise LabError("not_found", "Cible inconnue.")
        value = token.strip() if isinstance(token, str) else ""
        if not TOKEN_RE.fullmatch(value):
            raise LabError("invalid", TOKEN_INVALID, field="token")
        path = self.token_path(cible)
        async with self.gate():
            write_atomic(os.path.dirname(path), os.path.basename(path), value + "\n")
        return {"cible": cible, **self.token_state(cible)}

    # ── demandes (I1/I3) ────────────────────────────────────────────────────
    async def demande_post(self, by: str, type_: Any, tache: Any) -> dict:
        if type_ not in TYPES:
            raise LabError("invalid", f"type : {', '.join(TYPES)}.", field="type")
        if tache is not None:
            if type_ != "lancer":
                raise LabError("invalid", "tache : seulement pour « lancer ».", field="tache")
            if not (isinstance(tache, str) and TACHE_RE.fullmatch(tache)):
                raise LabError("invalid", "Tâche inconnue.", field="tache")
            calendrier = (await self.reglages()).get("calendrier")
            taches = calendrier.get("taches") if isinstance(calendrier, dict) else None
            taches = taches if isinstance(taches, list) else []
            if tache not in taches:
                raise LabError("invalid", "Tâche inconnue.", field="tache")
        async with self.gate():
            if os.path.lexists(self.path("demande.json")) or os.path.lexists(self.path("demande.en-cours.json")):
                raise LabError("demande_en_cours", BUSY)
            if type_ in ("lancer", "rattraper") and os.path.lexists(self.path("pause")):
                raise LabError("paused", PAUSED)
            demande = {"id": uuid.uuid4().hex, "type": type_, "tache": tache, "by": by, "at": now_iso()}
            write_atomic(self.dir, "demande.json", json.dumps(demande, ensure_ascii=False))
        return {"demande": {**demande, "etat": "en_attente"}}
