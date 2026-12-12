#!/usr/bin/env python3
"""Outils internes du moteur de nuit (automatisation/bin/auto.sh) — bibliothèque standard seule.

Contrat chantiers/nuit-auto/CONTRAT.md v1 (I2, I4, I5, I6, I7). Chaque sous-commande est
appelée par les scripts bash du moteur, toujours sous `timeout` et l'entrée standard sur
/dev/null (sauf `scrub`, qui filtre son entrée). Aucune sous-commande n'écrit un secret sur
stdout ou stderr : les jetons arrivent par l'environnement (AUTO_GH_TOKEN, SMTP_PASSWORD) et
n'en sortent pas.

Lecture d'un fichier écrit par Claude (/sortie, correctif) : toujours par `lire_sur()` —
O_NOFOLLOW, fichier ordinaire, taille bornée. Un lien symbolique posé dans /sortie vers un
fichier de l'hôte (un .env…) ne doit jamais être suivi : son contenu partirait dans une PR
publique.
"""
from __future__ import annotations

import base64
import datetime as dt
import fnmatch
import json
import os
import re
import secrets
import stat
import string
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

# ─── utilitaires ────────────────────────────────────────────────────────────────

def die(msg: str, code: int = 1) -> None:
    print(f"outils : {msg}", file=sys.stderr)
    sys.exit(code)


def lire_sur(path: str, maxbytes: int) -> bytes:
    """Lit un fichier ordinaire sans suivre de lien, taille bornée. Lève OSError/ValueError."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NOCTTY", 0))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("pas un fichier ordinaire")
        if st.st_size > maxbytes:
            raise ValueError(f"trop gros ({st.st_size} octets > {maxbytes})")
        chunks, total = [], 0
        while True:
            b = os.read(fd, 65536)
            if not b:
                break
            total += len(b)
            if total > maxbytes:
                raise ValueError("trop gros")
            chunks.append(b)
        return b"".join(chunks)
    finally:
        os.close(fd)


def ecrire_atomique(path: str, data: str, mode: int = 0o600) -> None:
    tmp = f"{path}.tmp{os.getpid()}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(data)
    os.replace(tmp, path)


def maintenant() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


# ─── I2 : calendrier ───────────────────────────────────────────────────────────

TACHE_RE = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
CIBLE_RE = re.compile(r"^(_racine|[a-z0-9][a-z0-9_-]{0,62})$")


def lire_calendrier(path: str) -> dict[int, tuple[str, str]]:
    try:
        texte = lire_sur(path, 64 * 1024).decode("utf-8")
    except (OSError, ValueError, UnicodeDecodeError) as e:
        raise ValueError(f"calendrier illisible ({path}) : {e}")
    jours: dict[int, tuple[str, str]] = {}
    for n, ligne in enumerate(texte.splitlines(), 1):
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#"):
            continue
        champs = ligne.split()
        if len(champs) != 3:
            raise ValueError(f"ligne {n} : trois champs attendus (jour tache cibles)")
        jour, tache, cibles = champs
        if not re.fullmatch(r"[1-7]", jour):
            raise ValueError(f"ligne {n} : jour ISO 1 à 7 attendu, lu « {jour} »")
        if not TACHE_RE.fullmatch(tache) or tache.startswith("_"):
            raise ValueError(f"ligne {n} : nom de tâche invalide « {tache} »")
        m = re.fullmatch(r"rotation:([1-9][0-9]?)", cibles)
        if not m:
            for c in cibles.split(","):
                if not CIBLE_RE.fullmatch(c):
                    raise ValueError(f"ligne {n} : cible invalide « {c} »")
        if int(jour) in jours:
            raise ValueError(f"ligne {n} : jour {jour} déjà défini")
        jours[int(jour)] = (tache, cibles)
    return jours


def cmd_calendrier(args: list[str]) -> None:
    """calendrier <fichier> <jour ISO> → « tache<TAB>cibles », code 3 si aucun passage ce jour."""
    path, jour = args
    try:
        jours = lire_calendrier(path)
    except ValueError as e:
        die(str(e), 2)
    if int(jour) not in jours:
        sys.exit(3)
    t, c = jours[int(jour)]
    print(f"{t}\t{c}")


def cmd_calendrier_taches(args: list[str]) -> None:
    """calendrier-taches <fichier> → une ligne « jour tache cibles » par jour ; code 2 si mal formé."""
    try:
        jours = lire_calendrier(args[0])
    except ValueError as e:
        die(str(e), 2)
    for j in sorted(jours):
        print(f"{j}\t{jours[j][0]}\t{jours[j][1]}")


def cmd_tache_cibles(args: list[str]) -> None:
    """tache-cibles <fichier> <tache> → la spécification de cibles de cette tâche (premier jour)."""
    try:
        jours = lire_calendrier(args[0])
    except ValueError as e:
        die(str(e), 2)
    for j in sorted(jours):
        if jours[j][0] == args[1]:
            print(jours[j][1])
            return
    sys.exit(3)


# ─── I6 : etat.json ────────────────────────────────────────────────────────────

ETAT_CHAMPS = ("tache", "date", "phase", "statut", "session_id", "debut", "fin", "pr", "detail", "issues")
PHASES = {"principale", "suite", "correction", "reprise"}
STATUTS = {"en_cours", "fini", "limite", "echec", "refuse", "manque", "auth"}


def cmd_etat(args: list[str]) -> None:
    """etat <fichier> [k=v]… [pr+=url] [debut=maintenant] [fin=maintenant] — fusion atomique."""
    path, sets = args[0], args[1:]
    etat = {"tache": "", "date": "", "phase": "principale", "statut": "en_cours",
            "session_id": "", "debut": "", "fin": "", "pr": [], "detail": "", "issues": []}
    if os.path.exists(path):
        try:
            etat.update(json.loads(lire_sur(path, 1 << 20)))
        except (OSError, ValueError):
            pass
    for s in sets:
        if s.startswith("pr+=") or s.startswith("issues+="):
            k, _, url = s.partition("+=")
            if not isinstance(etat.get(k), list):
                etat[k] = []
            if url and url not in etat[k]:
                etat[k].append(url)
            continue
        k, _, v = s.partition("=")
        if k not in ETAT_CHAMPS or k in ("pr", "issues"):
            die(f"champ d'état inconnu : {k}", 2)
        if v == "maintenant" and k in ("debut", "fin"):
            v = maintenant()
        if k == "phase" and v not in PHASES:
            die(f"phase invalide : {v}", 2)
        if k == "statut" and v not in STATUTS:
            die(f"statut invalide : {v}", 2)
        if k == "detail":
            v = " ".join(v.split())[:300]
        etat[k] = v
    ecrire_atomique(path, json.dumps({k: etat[k] for k in ETAT_CHAMPS}, ensure_ascii=False) + "\n")


def cmd_etat_get(args: list[str]) -> None:
    """etat-get <fichier> <champ> → valeur (vide si absente)."""
    try:
        e = json.loads(lire_sur(args[0], 1 << 20))
    except (OSError, ValueError):
        return
    v = e.get(args[1], "")
    print("\n".join(v) if isinstance(v, list) else v)


def cmd_etat_liste(args: list[str]) -> None:
    """etat-liste <dossier runs> [--json] [n]."""
    runs = args[0]
    as_json = "--json" in args
    n = next((int(a) for a in args[1:] if a.isdigit()), 14)
    items = []
    if os.path.isdir(runs):
        for d in sorted(os.listdir(runs), reverse=True):
            p = os.path.join(runs, d, "etat.json")
            if os.path.isfile(p):
                try:
                    e = json.loads(lire_sur(p, 1 << 20))
                    e["passage"] = d
                    e.setdefault("issues", [])        # I8 : absent des anciens passages
                    items.append(e)
                except (OSError, ValueError):
                    continue
            if len(items) >= n:
                break
    if as_json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    if not items:
        print("Aucun passage enregistré.")
        return
    for e in items:
        pr = len(e.get("pr") or [])
        print(f"{e['passage']:<34} {e.get('statut',''):<9} phase={e.get('phase',''):<11} "
              f"PR={pr}  {e.get('detail','')}")
        for u in e.get("pr") or []:
            print(f"{'':<36}{u}")


# ─── résultat de Claude (sortie --output-format json) ──────────────────────────

LIMITE_RE = re.compile(r"limit|quota|rate|usage|credit|overloaded|capacit", re.I)
# Jeton refusé (révoqué, expiré, invalide) : rien ne sert de relancer la session tant que
# l'utilisateur n'a pas refait `claude setup-token` — statut « auth », jamais « limite ».
AUTH_RE = re.compile(r"authenticat|oauth token|token (?:has been )?revoked|token expired|invalid api key|"
                     r"invalid (?:x-api-key|bearer)|log ?in again|run /login|\b401\b|unauthori[sz]ed", re.I)


def cmd_claude_resultat(args: list[str]) -> None:
    """claude-resultat <stdout json> <code de sortie> <essai 0|1>
    → « statut<TAB>session_id<TAB>détail » ; statut ∈ ok|limite|auth|echec."""
    path, rc, essai = args[0], int(args[1]), args[2] == "1"
    try:
        texte = lire_sur(path, 32 << 20).decode("utf-8", "replace")
    except (OSError, ValueError):
        texte = ""
    obj = None
    for ligne in reversed(texte.strip().splitlines()):
        ligne = ligne.strip()
        if ligne.startswith("{"):
            try:
                cand = json.loads(ligne)
            except ValueError:
                continue
            if isinstance(cand, dict) and cand.get("type") == "result":
                obj = cand
                break
    if obj is None:
        try:
            cand = json.loads(texte)
            if isinstance(cand, list):
                cand = next((c for c in reversed(cand) if isinstance(c, dict) and c.get("type") == "result"), None)
            if isinstance(cand, dict):
                obj = cand
        except ValueError:
            pass
    if rc in (124, 137):
        sid = (obj or {}).get("session_id", "")
        print(f"limite\t{sid}\tdélai atteint : session arrêtée par le moteur")
        return
    if obj is None:
        print(f"echec\t\tsortie de claude illisible (code {rc})")
        return
    sid = str(obj.get("session_id", ""))
    sub = str(obj.get("subtype", ""))
    res = " ".join(str(obj.get("result", "")).split())[:160]
    if not obj.get("is_error") and sub in ("", "success"):
        print(f"ok\t{sid}\tsession terminée ({obj.get('num_turns', '?')} tours)")
    elif sub == "error_max_turns" and essai:
        print(f"ok\t{sid}\tessai : nombre de tours maximal atteint")
    elif sub == "error_max_turns":
        print(f"limite\t{sid}\tnombre de tours maximal atteint")
    elif AUTH_RE.search(res) or AUTH_RE.search(sub):
        print(f"auth\t{sid}\tjeton Claude refusé : {res or sub}")
    else:
        print(f"limite\t{sid}\tsession interrompue : {res or sub or 'is_error'}")


# ─── I4 : resume.json ──────────────────────────────────────────────────────────

GRAVITES = ("critique", "haute", "moyenne", "basse")


def valider_resume(obj) -> list[str]:
    err = []
    if not isinstance(obj, dict):
        return ["pas un objet JSON"]
    attendus = {"version", "statut", "charge", "titre_pr", "constats", "tests_ajoutes"}
    if set(obj) - attendus:
        err.append("champs inconnus : " + ", ".join(sorted(set(obj) - attendus)))
    if obj.get("version") != 1:
        err.append("version ≠ 1")
    if obj.get("statut") not in ("fini", "partiel"):
        err.append("statut invalide")
    if obj.get("charge") not in ("faible", "normale", "forte"):
        err.append("charge invalide")
    t = obj.get("titre_pr")
    if not isinstance(t, str) or not t.strip() or len(t) > 72 or "\n" in t or "\r" in t:
        err.append("titre_pr invalide (une ligne, 1 à 72 caractères)")
    c = obj.get("constats")
    if not isinstance(c, list):
        err.append("constats n'est pas une liste")
    else:
        for i, x in enumerate(c):
            if not isinstance(x, dict) or set(x) != {"gravite", "cible", "titre", "fichier", "corrige"}:
                err.append(f"constat {i} : champs attendus gravite, cible, titre, fichier, corrige")
                continue
            if x["gravite"] not in GRAVITES:
                err.append(f"constat {i} : gravité invalide")
            for k in ("cible", "titre", "fichier"):
                if not isinstance(x[k], str) or not x[k] or "\n" in x[k]:
                    err.append(f"constat {i} : {k} invalide")
            if not isinstance(x["corrige"], bool):
                err.append(f"constat {i} : corrige n'est pas un booléen")
    ta = obj.get("tests_ajoutes")
    if not isinstance(ta, int) or isinstance(ta, bool) or ta < 0:
        err.append("tests_ajoutes invalide")
    return err


def charger_resume(path: str) -> tuple[dict | None, list[str]]:
    try:
        obj = json.loads(lire_sur(path, 1 << 20).decode("utf-8"))
    except FileNotFoundError:
        return None, ["resume.json absent"]
    except (OSError, ValueError) as e:
        return None, [f"resume.json illisible : {e}"]
    err = valider_resume(obj)
    return (obj if not err else None), err


def cmd_resume(args: list[str]) -> None:
    """resume <fichier> <champ> → charge | titre_pr | statut | valide (code 0/1, raison sur stderr)."""
    obj, err = charger_resume(args[0])
    champ = args[1]
    if champ == "valide":
        if err:
            print("; ".join(err)[:300])
            sys.exit(1)
        return
    if obj is None:
        sys.exit(1)
    print(obj.get(champ, ""))


def cmd_resume_brouillon(args: list[str]) -> None:
    """resume-brouillon <fichier> <cible> → code 0 si un constat critique NON corrigé concerne
    cette cible (ou une cible inconnue de la mission), 1 sinon."""
    obj, _ = charger_resume(args[0])
    cible, connues = args[1], set(args[2:])
    if obj is None:
        sys.exit(1)
    for c in obj["constats"]:
        if c["gravite"] == "critique" and not c["corrige"] and (c["cible"] == cible or c["cible"] not in connues):
            sys.exit(0)
    sys.exit(1)


# ─── secrets : collecte, filtrage, détection ───────────────────────────────────

SECRET_KEY_RE = re.compile(r"(PASSWORD|PASSWD|SECRET|TOKEN)|(^|_)(KEY|KEYS|PW|PWD)($|_)|[A-Z]KEY$")
TOKEN_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]
IPV4_RE = re.compile(r"(?<![\d.])((?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3})(?![\d.])")
IP_GARDEES = {"127.0.0.1", "0.0.0.0", "255.255.255.255"}


def cle_secrete(cle: str) -> bool:
    """Nom de variable qui porte un secret (I5 : *PASSWORD*|*SECRET*|*KEY*|*TOKEN*).
    « KEY » est pris comme MOT du nom (séparé par _), pas comme sous-chaîne : KEYCLOAK_URL
    ou KEYCLOAK_REQUIRED_GROUPS ne sont pas des secrets, et les rendre aléatoires casserait
    les tests de cloisonnement de toute app. KEYCLOAK_CLIENT_SECRET reste couvert par SECRET."""
    return bool(SECRET_KEY_RE.search(cle.upper()))


def lire_env(path: str) -> list[tuple[str, str]]:
    out = []
    try:
        texte = lire_sur(path, 1 << 20).decode("utf-8", "replace")
    except (OSError, ValueError):
        return out
    for ligne in texte.splitlines():
        m = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$", ligne)
        if not m:
            continue
        v = m.group(2).strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        out.append((m.group(1), v))
    return out


def cmd_secrets_collecter(args: list[str]) -> None:
    """secrets-collecter <sortie> <fichier>… — valeurs à ne jamais publier : celles des clés
    secrètes des .env (≥ 8 caractères), toute adresse IPv4 qui y figure (hors boucle locale),
    et le contenu des fichiers de jetons passés après « -- ». Fichier de sortie en 600."""
    out, rest = args[0], args[1:]
    jetons = []
    if "--" in rest:
        i = rest.index("--")
        rest, jetons = rest[:i], rest[i + 1:]
    vals: set[str] = set()
    for f in rest:
        for k, v in lire_env(f):
            if cle_secrete(k) and len(v) >= 8:
                vals.add(v)
            for ip in IPV4_RE.findall(v):
                if ip not in IP_GARDEES and not ip.startswith("127."):
                    vals.add(ip)
    for f in jetons:
        try:
            v = lire_sur(f, 64 * 1024).decode("utf-8", "replace").strip()
        except (OSError, ValueError):
            continue
        if len(v) >= 8:
            vals.add(v)
    ecrire_atomique(out, "".join(json.dumps(v) + "\n" for v in sorted(vals, key=len, reverse=True)))


def charger_secrets(path: str) -> list[str]:
    try:
        return [json.loads(l) for l in lire_sur(path, 16 << 20).decode().splitlines() if l.strip()]
    except (OSError, ValueError):
        return []


def filtrer(texte: str, secrets_: list[str]) -> tuple[str, int]:
    n = 0
    for s in secrets_:
        if s and s in texte:
            n += texte.count(s)
            texte = texte.replace(s, "[retiré]")
    for p in TOKEN_PATTERNS:
        texte, k = p.subn("[retiré]", texte)
        n += k
    return texte, n


def cmd_scrub(args: list[str]) -> None:
    """scrub <fichier de secrets> : filtre stdin → stdout (journal, sorties de commandes)."""
    sec = charger_secrets(args[0])
    data = sys.stdin.buffer.read(64 << 20).decode("utf-8", "replace")
    data = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", data)
    sys.stdout.write(filtrer(data, sec)[0])


def cmd_contient_secret(args: list[str]) -> None:
    """contient-secret <fichier de secrets> <fichier> → code 0 (et nombre) si un secret y figure."""
    sec = charger_secrets(args[0])
    try:
        data = lire_sur(args[1], 64 << 20).decode("utf-8", "replace")
    except (OSError, ValueError) as e:
        print(f"illisible : {e}")
        sys.exit(0)
    _, n = filtrer(data, sec)
    if n:
        print(n)
        sys.exit(0)
    sys.exit(1)


def cmd_rapport(args: list[str]) -> None:
    """rapport <entrée /sortie/rapport.md> <sortie> <secrets> — lecture sûre, filtrage des
    secrets et des adresses IPv4 (hors boucle locale), 60 000 caractères au plus.
    Code 1 si le rapport est absent ou illisible. Affiche le nombre d'éléments retirés."""
    src, dst, secf = args
    try:
        texte = lire_sur(src, 4 << 20).decode("utf-8", "replace")
    except (OSError, ValueError) as e:
        print(f"rapport illisible : {e}", file=sys.stderr)
        sys.exit(1)
    texte, n = filtrer(texte, charger_secrets(secf))

    def ip(m):
        return m.group(0) if (m.group(1) in IP_GARDEES or m.group(1).startswith("127.")) else "[adresse]"
    texte = IPV4_RE.sub(ip, texte)
    if len(texte) > 60000:
        texte = texte[:59800] + "\n\n…(rapport tronqué à 60 000 caractères par le moteur)\n"
    ecrire_atomique(dst, texte, 0o644)
    print(n)


def cmd_env_assaini(args: list[str]) -> None:
    """env-assaini <.env de service> <sortie> [CLE=VALEUR]… — .env pour les tests (I5.3) :
    valeurs des clés secrètes remplacées par de l'aléa de même forme, clés d'email écartées
    (comme app-test.sh), guillemets retirés (docker --env-file ne les comprend pas), puis
    les surcharges passées en argument (base jetable). Fichier en 600."""
    src, dst, extra = args[0], args[1], args[2:]
    lignes = []
    for k, v in lire_env(src):
        if re.fullmatch(r"EMAIL_[A-Z_]+|DEFAULT_FROM_EMAIL|LAB_SMTP_PROFILE", k):
            continue
        if "\n" in v:
            continue
        if cle_secrete(k) and v:
            v = alea_meme_forme(v)
        lignes.append(f"{k}={v}")
    for e in extra:
        if "=" in e and "\n" not in e:
            lignes.append(e)
    ecrire_atomique(dst, "\n".join(lignes) + "\n")


def alea_meme_forme(v: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_-]{43}=", v):          # clé Fernet
        return base64.urlsafe_b64encode(os.urandom(32)).decode()
    if re.fullmatch(r"[0-9a-f]+", v):
        return secrets.token_hex((len(v) + 1) // 2)[:len(v)]
    alph = string.ascii_letters + string.digits
    return "".join(secrets.choice(alph) for _ in range(max(len(v), 16)))


# ─── I3 : chemins refusés dans un correctif ────────────────────────────────────

def cmd_chemins(args: list[str]) -> None:
    """chemins <racine 0|1> <diff --raw -z> <arbre exporté> → une ligne « chemin — raison » par
    chemin refusé ; code 1 s'il y en a, 0 sinon. Rien d'autre sur stdout."""
    racine, raw_path, arbre = args[0] == "1", args[1], args[2]
    try:
        raw = lire_sur(raw_path, 64 << 20).split(b"\0")
    except (OSError, ValueError) as e:
        print(f"(diff) — illisible : {e}")
        sys.exit(1)
    entrees = []
    i = 0
    while i < len(raw):
        meta = raw[i].decode("utf-8", "surrogateescape")
        if not meta.startswith(":"):
            i += 1
            continue
        champs = meta[1:].split()
        statut = champs[4] if len(champs) > 4 else ""
        n = 2 if statut[:1] in ("R", "C") else 1
        for p in raw[i + 1:i + 1 + n]:
            entrees.append((champs[0], champs[1], p.decode("utf-8", "surrogateescape")))
        i += 1 + n
    refus = []
    for old, new, chemin in entrees:
        r = raison_refus(chemin, old, new, racine, arbre)
        if r:
            refus.append(f"{chemin} — {r}")
    if refus:
        print("\n".join(sorted(set(refus))))
        sys.exit(1)


def raison_refus(chemin: str, old: str, new: str, racine: bool, arbre: str) -> str:
    parts = chemin.split("/")
    base = parts[-1]
    low = [p.lower() for p in parts]
    if any(ord(ch) < 32 for ch in chemin):
        return "caractère de contrôle dans le nom"
    if "120000" in (old, new):
        return "lien symbolique"
    if "160000" in (old, new):
        return "sous-module (gitlink)"
    if ".github" in low:
        return ".github/**"
    for j, p in enumerate(parts):
        if p.startswith(".env") and not (p == ".env.example" and j == len(parts) - 1):
            return "**/.env* (sauf .env.example)"
        if p.startswith(".keycloak-"):
            return ".keycloak-*"
    if base.lower().startswith("dockerfile"):
        return "**/Dockerfile*"
    if fnmatch.fnmatch(base.lower(), "docker-compose*.yml") or fnmatch.fnmatch(base.lower(), "docker-compose*.yaml"):
        return "**/docker-compose*.yml"
    if fnmatch.fnmatch(base.lower(), "nginx*.conf"):
        return "**/nginx*.conf"
    if base == "nginx-entrypoint.sh":
        return "**/nginx-entrypoint.sh"
    if base == ".gitmodules":
        return ".gitmodules"
    if racine:
        if parts[0] in ("sso-lab", "infra", ".claude"):
            return f"{parts[0]}/** (dépôt racine)"
        if chemin == "CLAUDE.md":
            return "CLAUDE.md (dépôt racine)"
        if parts[0].startswith("~"):
            return "chemin ~-relatif (dépôt racine)"
    p = os.path.join(arbre, chemin)
    try:
        st = os.lstat(p)
        if stat.S_ISLNK(st.st_mode):
            return "lien symbolique"
        if stat.S_ISREG(st.st_mode) and st.st_size > 1024 * 1024:
            return f"fichier de plus de 1 Mo ({st.st_size} octets)"
    except FileNotFoundError:
        pass   # suppression
    return ""


# ─── tests.txt (phase correction) ──────────────────────────────────────────────

def cmd_tests_txt(args: list[str]) -> None:
    """tests-txt <sortie> <secrets> <cible=fichier>… — sortie des tests rouges pour Claude :
    séquences ANSI retirées, secrets filtrés, chaque cible tronquée à 15 000 caractères (la FIN
    est gardée : c'est là que Django résume les échecs), 45 000 au total."""
    out, secf, items = args[0], args[1], args[2:]
    sec = charger_secrets(secf)
    budget = 45000 // max(1, len(items))
    blocs = []
    for it in items:
        cible, _, f = it.partition("=")
        try:
            t = lire_sur(f, 64 << 20).decode("utf-8", "replace")
        except (OSError, ValueError):
            t = "(sortie illisible)"
        t = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", t)
        t = filtrer(t, sec)[0]
        lim = min(15000, budget)
        if len(t) > lim:
            t = f"…({len(t) - lim} caractères coupés au début)…\n" + t[-lim:]
        blocs.append(f"===== {cible} =====\n{t.rstrip()}\n")
    ecrire_atomique(out, "\n".join(blocs), 0o644)


# ─── GitHub (API REST, jeton par l'environnement) ──────────────────────────────

def gh_requete(api: str, methode: str, chemin: str, corps=None, timeout: float = 30):
    jeton = os.environ.get("AUTO_GH_TOKEN", "")
    if not jeton:
        raise RuntimeError("jeton GitHub absent de l'environnement")
    data = json.dumps(corps).encode() if corps is not None else None
    req = urllib.request.Request(api.rstrip("/") + chemin, data=data, method=methode, headers={
        "Authorization": f"Bearer {jeton}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "lab-nuit-auto",
        **({"Content-Type": "application/json"} if data else {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        try:
            b = json.loads(e.read() or b"null")
        except ValueError:
            b = None
        return e.code, dict(e.headers), b


def cmd_pr(args: list[str]) -> None:
    """pr <api> <propriétaire/dépôt> <branche> <base> <titre> <fichier corps> <brouillon 0|1>
    → URL de la PR sur stdout ; code 1 et message (sans jeton) sur stderr sinon."""
    api, repo, head, base, titre, corps_f, draft = args
    corps = lire_sur(corps_f, 1 << 20).decode("utf-8", "replace")[:65000]
    try:
        code, _, b = gh_requete(api, "POST", f"/repos/{repo}/pulls",
                                {"title": titre[:256], "head": head, "base": base, "body": corps,
                                 "draft": draft == "1", "maintainer_can_modify": False})
    except (OSError, RuntimeError) as e:
        die(f"PR impossible : {type(e).__name__}")
    if code == 201 and isinstance(b, dict) and b.get("html_url"):
        print(b["html_url"])
        return
    msg = (b or {}).get("message", "") if isinstance(b, dict) else ""
    errs = (b or {}).get("errors", []) if isinstance(b, dict) else []
    det = "; ".join(str(e.get("message", e)) if isinstance(e, dict) else str(e) for e in errs)[:200]
    die(f"PR refusée par GitHub (HTTP {code}) : {msg[:120]} {det}".strip())


def cmd_gh_verifier(args: list[str]) -> None:
    """gh-verifier <api> [propriétaire/dépôt]… — jeton valide, à portée fine, sans delete_repo,
    chaque dépôt lisible. Une ligne « ok|ko<TAB>message » par contrôle ; code 1 si un ko."""
    api, repos = args[0], args[1:]
    ko = False
    jeton = os.environ.get("AUTO_GH_TOKEN", "")

    def ligne(ok, m):
        nonlocal ko
        ko |= not ok
        print(f"{'ok' if ok else 'ko'}\t{m}")
    if not jeton.startswith("github_pat_"):
        ligne(False, "le jeton n'est pas un jeton à portée fine (github_pat_…) — un jeton classique porte des portées globales")
    try:
        code, h, b = gh_requete(api, "GET", "/user", timeout=20)
    except (OSError, RuntimeError) as e:
        ligne(False, f"API GitHub injoignable ({type(e).__name__})")
        sys.exit(1)
    if code != 200:
        ligne(False, f"jeton refusé par GitHub (HTTP {code})")
        sys.exit(1)
    ligne(True, f"jeton valide (compte {(b or {}).get('login', '?')})")
    scopes = {s.strip() for s in (h.get("X-OAuth-Scopes") or h.get("x-oauth-scopes") or "").split(",") if s.strip()}
    if "delete_repo" in scopes:
        ligne(False, "le jeton porte la portée delete_repo — refusé")
    else:
        ligne(True, "pas de portée delete_repo")
    for r in repos:
        try:
            code, _, _ = gh_requete(api, "GET", f"/repos/{r}", timeout=20)
        except (OSError, RuntimeError) as e:
            code = type(e).__name__
        ligne(code == 200, f"dépôt {r} " + ("accessible" if code == 200 else f"inaccessible ({code})"))
    sys.exit(1 if ko else 0)


def cmd_pr_nuit(args: list[str]) -> None:
    """pr-nuit <api> <propriétaire/dépôt> → URL d'une PR ouverte dont la branche commence par
    « auto/ » (une PR de nuit pas encore fusionnée) ; code 0 = trouvée, 1 = aucune,
    2 = réponse illisible ou refus (l'appelant décide alors : on ne saute pas une cible
    sur la foi d'une erreur)."""
    api, repo = args
    try:
        code, _, b = gh_requete(api, "GET", f"/repos/{repo}/pulls?state=open&per_page=100", timeout=20)
    except (OSError, RuntimeError) as e:
        die(f"liste des PR impossible : {type(e).__name__}", 2)
    if code != 200 or not isinstance(b, list):
        die(f"liste des PR de {repo} : HTTP {code}", 2)
    for pr in b:
        head = (pr or {}).get("head") or {}
        proche = ((head.get("repo") or {}).get("full_name") or repo).lower() == repo.lower()
        if str(head.get("ref", "")).startswith("auto/") and proche:
            print(pr.get("html_url", ""))
            return
    sys.exit(1)


ALERTE_TITRE = "Relectures de nuit : panne"


def gh_refus(quoi: str, code, h, b) -> str:
    """Message d'un refus GitHub, sans jeton : code, message de GitHub (texte fixe de l'API) et droit
    demandé par l'API pour un jeton à portée fine (en-tête X-Accepted-GitHub-Permissions) — c'est ce
    qui dit, au journal, quel droit manque au jeton."""
    msg = (b.get("message") or "") if isinstance(b, dict) else ""
    msg = re.sub(r"[^\w .,:;'()/-]", "", str(msg))[:120]
    droit = next((v for k, v in (h or {}).items() if str(k).lower() == "x-accepted-github-permissions"), "")
    droit = re.sub(r"[^\w=;, -]", "", str(droit))[:120]
    return f"{quoi} : HTTP {code}" + (f" ({msg})" if msg else "") + (f" — droit demandé : {droit}" if droit else "")


def cmd_alerte(args: list[str]) -> None:
    """alerte <api> <propriétaire/dépôt> ouvrir|fermer <fichier corps>
    Canal d'alerte indépendant du SMTP : une issue GitHub unique, au titre fixe.
    ouvrir : commentaire sur l'issue ouverte, ou création ; fermer : commentaire puis fermeture
    si elle est ouverte, rien sinon. → URL de l'issue (vide si rien à fermer) ; code 1 et message
    sans jeton sinon (droit « Issues » absent du jeton, réseau…).
    fermer : un commentaire refusé ne l'empêche pas de fermer (avertissement sur stderr, code 0 si
    la fermeture passe) — sinon une alerte reste ouverte pour toujours (sso-lab#37, 403 sur le
    commentaire chaque nuit du 06/12 au 12/12)."""
    api, repo, action, corps_f = args
    if action not in ("ouvrir", "fermer"):
        die("action inconnue", 2)
    corps = lire_sur(corps_f, 1 << 20).decode("utf-8", "replace")[:60000]
    try:
        code, h, b = gh_requete(api, "GET", f"/repos/{repo}/issues?state=open&per_page=100", timeout=20)
        if code != 200 or not isinstance(b, list):
            die(gh_refus(f"issues de {repo}", code, h, b))
        num = next((i.get("number") for i in b if isinstance(i, dict) and i.get("title") == ALERTE_TITRE
                    and "pull_request" not in i), None)
        if num is None and action == "fermer":
            return
        if num is None:
            code, h, b = gh_requete(api, "POST", f"/repos/{repo}/issues", {"title": ALERTE_TITRE, "body": corps})
            if code != 201 or not isinstance(b, dict):
                die(gh_refus("création de l'issue d'alerte", code, h, b))
            print(b.get("html_url", ""))
            return
        code, h, b = gh_requete(api, "POST", f"/repos/{repo}/issues/{num}/comments", {"body": corps})
        if code != 201:
            if action != "fermer":
                die(gh_refus("commentaire sur l'issue d'alerte", code, h, b))
            print("outils : " + gh_refus("commentaire sur l'issue d'alerte (fermée quand même)", code, h, b),
                  file=sys.stderr)
        if action == "fermer":
            code, h, b2 = gh_requete(api, "PATCH", f"/repos/{repo}/issues/{num}", {"state": "closed"})
            if code != 200:
                die(gh_refus("fermeture de l'issue d'alerte", code, h, b2))
        print(f"https://github.com/{repo}/issues/{num}")
    except (OSError, RuntimeError) as e:
        die(f"alerte impossible : {type(e).__name__}")


# ─── email ─────────────────────────────────────────────────────────────────────

def cmd_email(args: list[str]) -> None:
    """email <sujet> <fichier corps> — SMTP_* et ALERT_TO dans l'environnement (jamais en
    argument). AUTO_EMAIL_DIR (essais) : le message est écrit dans ce dossier au lieu d'être
    envoyé. Code 1 si non envoyé."""
    import smtplib
    import ssl
    from email.message import EmailMessage
    sujet, corps_f = args
    corps = lire_sur(corps_f, 2 << 20).decode("utf-8", "replace")
    e = os.environ.get
    m = EmailMessage()
    m["From"] = e("SMTP_FROM") or "lab@localhost"
    m["To"] = e("ALERT_TO") or e("SMTP_FROM") or "lab@localhost"
    m["Subject"] = sujet[:200]
    m.set_content(corps)
    d = e("AUTO_EMAIL_DIR")
    if d:
        p = os.path.join(d, f"{dt.datetime.now():%Y%m%d-%H%M%S}-{os.getpid()}.eml")
        ecrire_atomique(p, m.as_string(), 0o600)
        return
    h, u, pw = e("SMTP_HOST", ""), e("SMTP_USER", ""), e("SMTP_PASSWORD", "")
    if not (h and u and pw and e("SMTP_FROM")):
        die("SMTP incomplet dans sso-lab/.env")
    s = smtp_connexion(h)
    s.login(u, pw)
    s.send_message(m)
    s.quit()


def smtp_connexion(h: str):
    import smtplib
    import ssl
    e = os.environ.get
    port = int(e("SMTP_PORT") or 587)
    if (e("SMTP_SSL") or "").lower() == "true":
        return smtplib.SMTP_SSL(h, port, context=ssl.create_default_context(), timeout=30)
    s = smtplib.SMTP(h, port, timeout=30)
    if (e("SMTP_STARTTLS") or "true").lower() != "false":
        s.starttls(context=ssl.create_default_context())
    return s


def cmd_smtp_verifier(_args: list[str]) -> None:
    """smtp-verifier — connexion et authentification, sans rien envoyer. Code 1 sinon."""
    e = os.environ.get
    d = e("AUTO_EMAIL_DIR")
    if d:
        if os.path.isdir(d) and os.access(d, os.W_OK):
            print(f"emails écrits dans un dossier (AUTO_EMAIL_DIR, essai)")
            return
        die("AUTO_EMAIL_DIR n'est pas un dossier inscriptible")
    h, u, pw, f = e("SMTP_HOST", ""), e("SMTP_USER", ""), e("SMTP_PASSWORD", ""), e("SMTP_FROM", "")
    manque = [k for k, v in (("SMTP_HOST", h), ("SMTP_USER", u), ("SMTP_PASSWORD", pw), ("SMTP_FROM", f)) if not v]
    if manque:
        die("clés absentes de sso-lab/.env : " + ", ".join(manque))
    try:
        s = smtp_connexion(h)
        s.login(u, pw)
        s.quit()
    except Exception as ex:  # noqa: BLE001 — le message d'une exception SMTP ne porte pas le mot de passe
        die(f"connexion SMTP impossible : {type(ex).__name__}")
    print(f"authentification SMTP réussie ({h})")


# ─── divers ────────────────────────────────────────────────────────────────────

def cmd_uuid(_args: list[str]) -> None:
    print(uuid.uuid4())


def cmd_fin(args: list[str]) -> None:
    """fin <HH:MM> → epoch de la prochaine occurrence de cette heure (strictement après maintenant)."""
    h, m = (int(x) for x in args[0].split(":"))
    now = dt.datetime.now().astimezone()
    t = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if t <= now:
        t += dt.timedelta(days=1)
    print(int(t.timestamp()))


def cmd_json_champ(args: list[str]) -> None:
    """json-champ <fichier> <champ> → valeur d'un champ de premier niveau (lecture sûre)."""
    try:
        o = json.loads(lire_sur(args[0], 1 << 20))
    except (OSError, ValueError):
        sys.exit(1)
    v = o.get(args[1], "") if isinstance(o, dict) else ""
    print(v)


def lien_github(url: str) -> str | None:
    m = re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
                     r"([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100}?)(?:\.git)?/?", url.strip())
    if not m or ".." in m.group(2):
        return None
    return f"{m.group(1)}/{m.group(2)}"


def cmd_lien_github(args: list[str]) -> None:
    """lien-github <url> → « propriétaire/dépôt » d'une URL GitHub https ou ssh ; code 1 sinon."""
    d = lien_github(args[0])
    if d is None:
        sys.exit(1)
    print(d)


def cmd_liens_github(args: list[str]) -> None:
    """liens-github <cible> <url> [<cible> <url>]… → les cibles dont l'URL est un dépôt GitHub,
    dans l'ordre (rotation_liste en un seul appel au lieu d'un par app)."""
    for c, u in zip(args[0::2], args[1::2]):
        if u and lien_github(u) is not None:
            print(c)


# ─── contrôle statique : un timeout sur chaque commande externe (I7) ───────────

EXTERNES = {"docker", "git", "python", "python3", "npm", "npx", "curl", "wget", "gh", "crontab", "claude", "bash", "sh", "ssh"}
SEP_RE = re.compile(r"(?:;|&&|\|\||\||\$\(|<\(|`|\{|\bthen\b|\bdo\b|\belse\b|\bexec\b|!)")
ASSIGN_RE = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]*=(?:\"[^\"]*\"|'[^']*'|\S*)\s+)+")


def cmd_lint_timeout(args: list[str]) -> None:
    """lint-timeout <fichier>… — une ligne « fichier:ligne : commande » par commande externe
    lancée sans passer par x/gx/py/timeout. Rien sur stdout = conforme."""
    for f in args:
        try:
            lignes = open(f, encoding="utf-8").read().splitlines()
        except OSError as e:
            print(f"{f} : illisible ({e})")
            continue
        logiques, debut, acc = [], 0, ""
        for n, l in enumerate(lignes, 1):     # lignes continuées (« \\ » final) jointes
            if not acc:
                debut = n
            if l.rstrip().endswith("\\") and not l.strip().startswith("#"):
                acc += l.rstrip()[:-1] + " "
                continue
            logiques.append((debut, acc + l))
            acc = ""
        for n, l in logiques:
            t = l.strip()
            if not t or t.startswith("#") or "# x-ok" in l:
                continue
            if f.endswith(".py"):
                if re.search(r"\b(subprocess|os\.system|os\.popen|os\.exec)\b[.(]", t):
                    print(f"{f}:{n} : lancement de processus depuis Python")
                if re.search(r"\b(urlopen|SMTP|SMTP_SSL)\(", t) and "timeout=" not in t:
                    print(f"{f}:{n} : appel réseau sans timeout=")
                continue
            t = re.sub(r"'[^']*'", "''", t)          # rien ne s'exécute entre apostrophes
            for seg in SEP_RE.split(t):
                seg = ASSIGN_RE.sub("", seg.strip())
                mot = seg.split()[0] if seg.split() else ""
                if mot in EXTERNES:
                    print(f"{f}:{n} : {mot} sans timeout")


# ─── chantier automatisation-ui (contrat v1, I1–I3) : réglages, pause, demandes ─

UID_RE = re.compile(r"^[a-z][a-z0-9]{1,30}$")
ISO_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|[+-][0-9]{2}:?[0-9]{2})?$")
PASSAGE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z][a-z0-9-]{0,40}$")
DEMANDE_TYPES = ("lancer", "rattraper", "verifier", "verifier-relais")
CONTROLE_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def refus(msg: str, code: int = 2) -> None:
    """Erreur lue par le moteur (I2) : une ligne lisible, ≤ 200 car., sans chemin ni secret."""
    print(" ".join(msg.split())[:200], file=sys.stderr)
    sys.exit(code)


def propre(v, n: int = 200) -> str:
    """Texte d'un fichier écrit par le moteur, pour un journal ou une sortie JSON : sans caractère
    de contrôle, une ligne, borné."""
    return CONTROLE_RE.sub(" ", str(v)).replace("\n", " ")[:n]


def lire_json_sur(path: str, maxbytes: int):
    return json.loads(lire_sur(path, maxbytes).decode("utf-8"))


def dans_dossier(path: str, dossier: str) -> bool:
    """Fichier d'entrée posé par le moteur : directement dans A/, fichier ordinaire, pas un lien."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return (stat.S_ISREG(st.st_mode)
            and os.path.realpath(os.path.dirname(os.path.abspath(path))) == os.path.realpath(dossier))


def supprimer(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def taches_connues(prompts: str) -> list[str]:
    """prompts/<t>.md hors _*.md, *-suite.md et relais-*.md (prompts de l'agent relais, pas des
    tâches de nuit), nom au format d'une tâche, triées."""
    try:
        noms = os.listdir(prompts)
    except OSError:
        return []
    out = []
    for f in noms:
        if not f.endswith(".md") or f.startswith("_") or f.endswith("-suite.md") or f.startswith("relais-"):
            continue
        t = f[:-3]
        if TACHE_RE.fullmatch(t) and os.path.isfile(os.path.join(prompts, f)):
            out.append(t)
    return sorted(out)


def lire_lignes(path: str, maxbytes: int = 1 << 20) -> list[str]:
    try:
        return lire_sur(path, maxbytes).decode("utf-8", "replace").splitlines()
    except (OSError, ValueError):
        return []


def lire_pause(etat: str):
    p = os.path.join(etat, "pause")
    if not os.path.lexists(p):
        return None
    try:
        o = lire_json_sur(p, 64 * 1024)
    except (OSError, ValueError):
        o = {}
    if not isinstance(o, dict):
        o = {}
    return {k: propre(o.get(k) or "", 200) for k in ("by", "at", "reason")}


def lire_exclus(etat: str) -> list[str]:
    return sorted({l.strip() for l in lire_lignes(os.path.join(etat, "exclus"), 64 * 1024)
                   if CIBLE_RE.fullmatch(l.strip() or "-")})


def separer(args: list[str], *noms: str) -> tuple[list[str], dict[str, list[str]]]:
    """args positionnels puis « --nom a b c » répétés."""
    pos, listes, cur = [], {n: [] for n in noms}, None
    for a in args:
        if a.startswith("--") and a[2:] in listes:
            cur = a[2:]
        elif cur is None:
            pos.append(a)
        else:
            listes[cur].append(a)
    return pos, listes


def cmd_reglages(args: list[str]) -> None:
    """reglages <calendrier effectif> <dossier prompts> <dossier d'état A> --apps … --fixes …
    → document I2 « reglages --json » sur stdout."""
    (cal, prompts, etat), l = separer(args, "apps", "fixes", "relais")
    apps, fixes = l["apps"], sorted(set(l["fixes"]))
    try:
        jours = lire_calendrier(cal)
    except ValueError:
        refus("Calendrier illisible.", 1)
    exclus = lire_exclus(etat)
    rotations, vus = [], set()
    for j in sorted(jours):
        t, spec = jours[j]
        m = re.fullmatch(r"rotation:([0-9]+)", spec)
        if not m or t in vus:
            continue
        vus.add(t)
        n, total = int(m.group(1)), len(apps)
        try:
            idx = int(lire_sur(os.path.join(etat, f"rotation-{t}"), 64).decode().strip())
        except (OSError, ValueError):
            idx = 0
        pos = idx % total if total else 0
        prochaines = []
        for k in range(total):
            a = apps[(pos + k) % total]
            if a in exclus:
                continue
            if len(prochaines) >= n:
                break
            prochaines.append(a)
        rotations.append({"tache": t, "n": n, "position": pos, "total": total, "prochaines": prochaines})
    rotations.sort(key=lambda r: r["tache"])
    doc = {
        "calendrier": {
            "source": "reglage" if os.path.lexists(os.path.join(etat, "calendrier.conf")) else "depot",
            "jours": [{"jour": j, "tache": jours[j][0] if j in jours else None,
                       "cibles": jours[j][1] if j in jours else None} for j in range(1, 8)],
            "taches": taches_connues(prompts),
        },
        "apps": apps,
        "cibles_fixes": fixes,
        "exclus": exclus,
        "rotations": rotations,
        "pause": lire_pause(etat),
        "pause_journal": [propre(x, 400) for x in lire_lignes(os.path.join(etat, "pause.journal"))[-20:]],
        "planification": lire_planification(etat),
        "relais": relais_conf(l["relais"][0]) if l["relais"] else relais_conf(""),
    }
    print(json.dumps(doc, ensure_ascii=False, indent=2))


def cmd_journal(args: list[str]) -> None:
    """journal <dossier runs> <passage> [n] → {"passage","lignes","tronque"} (n dernières lignes)."""
    runs, pid = args[0], args[1]
    n = 400
    if len(args) > 2:
        if not re.fullmatch(r"[0-9]{1,4}", args[2]) or not 1 <= int(args[2]) <= 2000:
            refus("Nombre de lignes attendu entre 1 et 2000.")
        n = int(args[2])
    if not PASSAGE_RE.fullmatch(pid) or not os.path.isdir(os.path.join(runs, pid)) \
       or os.path.islink(os.path.join(runs, pid)):
        refus("passage inconnu")
    p = os.path.join(runs, pid, "journal.txt")
    lignes: list[str] = []
    tronque = False
    if os.path.lexists(p):
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            refus("Journal illisible.", 1)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                refus("Journal illisible.", 1)
            borne = 4 << 20                     # au plus 4 Mio lus, en fin de fichier
            debut = max(0, st.st_size - borne)
            os.lseek(fd, debut, os.SEEK_SET)
            data = b""
            while len(data) < borne:
                b = os.read(fd, 65536)
                if not b:
                    break
                data += b
        finally:
            os.close(fd)
        tout = data.decode("utf-8", "replace").splitlines()
        if debut > 0 and tout:
            tout = tout[1:]                     # première ligne coupée
        tronque = debut > 0 or len(tout) > n
        lignes = [CONTROLE_RE.sub("", x) for x in tout[-n:]]
    print(json.dumps({"passage": pid, "lignes": lignes, "tronque": tronque}, ensure_ascii=False))


ENTETE_CAL = """# Calendrier des relectures de nuit RÉGLÉ depuis lab-admin (contrat automatisation-ui v1, I2).
# Remplace automatisation/calendrier.conf du dépôt tant que ce fichier existe ;
# « auto.sh calendrier depot » (ou « Revenir au calendrier du dépôt » dans lab-admin) le supprime.
# Format : <jour ISO 1-7> <tache> <cibles> — voir automatisation/calendrier.conf.
"""


def cmd_calendrier_ecrire(args: list[str]) -> None:
    """calendrier-ecrire <fichier JSON> <dossier d'état A> <dossier prompts> --fixes … — valide,
    écrit A/calendrier.conf atomiquement ; <fichier> supprimé dans tous les cas (s'il est dans A/)."""
    (src, etat, prompts), l = separer(args, "fixes")
    fixes = set(l["fixes"])
    if not dans_dossier(src, etat):
        refus("Fichier d'entrée absent ou hors du dossier d'état.")
    try:
        try:
            o = lire_json_sur(src, 64 * 1024)
        except (OSError, ValueError):
            refus("JSON illisible.")
        taches = set(taches_connues(prompts))
        if not isinstance(o, dict) or not isinstance(o.get("jours"), list) or len(o["jours"]) != 7:
            refus("« jours » : sept jours attendus.")
        lignes, vus = [], set()
        for e in o["jours"]:
            if not isinstance(e, dict) or set(e) - {"jour", "tache", "cibles"}:
                refus("« jours » : chaque jour est {jour, tache, cibles}.")
            j, t, c = e.get("jour"), e.get("tache"), e.get("cibles")
            if type(j) is not int or not 1 <= j <= 7 or j in vus:
                refus("« jours » : chaque jour de 1 à 7, une fois chacun.")
            vus.add(j)
            if t is None and c is None:
                continue
            if t is None or c is None:
                refus(f"Jour {j} : tâche et cibles vont ensemble (toutes deux vides, ou toutes deux remplies).")
            if not isinstance(t, str) or t not in taches:
                refus(f"Jour {j} : tâche inconnue.")
            if not isinstance(c, str):
                refus(f"Jour {j} : cibles invalides.")
            m = re.fullmatch(r"rotation:([0-9]{1,2})", c)
            if m:
                if not 1 <= int(m.group(1)) <= 5:
                    refus(f"Jour {j} : rotation de 1 à 5 apps.")
            else:
                noms = c.split(",")
                if not c or any(x not in fixes for x in noms):
                    refus(f"Jour {j} : cibles « rotation:N » ou liste d'apps connues séparées par des virgules.")
                if len(set(noms)) != len(noms):
                    refus(f"Jour {j} : cible en double.")
            lignes.append((j, t, c))
        by, at = o.get("by"), o.get("at")
        if by is not None and (not isinstance(by, str) or not UID_RE.fullmatch(by)):
            refus("« by » : uid attendu.")
        if at is not None and (not isinstance(at, str) or not ISO_RE.fullmatch(at)):
            refus("« at » : date ISO 8601 attendue.")
        entete = "# écrit depuis lab-admin" + (f" par {by}" if by else "") + (f" le {at}" if at else "") + "\n"
        texte = entete + ENTETE_CAL + "".join(f"{j} {t} {c}\n" for j, t, c in sorted(lignes))
        dest = os.path.join(etat, "calendrier.conf")
        tmp = os.path.join(etat, f".calendrier.conf.verif{os.getpid()}")
        ecrire_atomique(tmp, texte)
        try:
            lire_calendrier(tmp)            # le fichier écrit doit se relire au format I2
        except ValueError:
            supprimer(tmp)
            refus("Calendrier refusé.")
        os.replace(tmp, dest)
    finally:
        supprimer(src)


def cmd_exclus_ecrire(args: list[str]) -> None:
    """exclus-ecrire <fichier JSON> <dossier d'état A> --apps … — écrit A/exclus (une app par
    ligne) ; <fichier> supprimé dans tous les cas (s'il est dans A/)."""
    (src, etat), l = separer(args, "apps")
    apps = set(l["apps"])
    if not dans_dossier(src, etat):
        refus("Fichier d'entrée absent ou hors du dossier d'état.")
    try:
        try:
            o = lire_json_sur(src, 64 * 1024)
        except (OSError, ValueError):
            refus("JSON illisible.")
        if not isinstance(o, dict) or not isinstance(o.get("apps"), list):
            refus("« apps » : liste d'apps attendue.")
        if any(not isinstance(a, str) or a not in apps for a in o["apps"]):
            refus("« apps » : chaque nom doit être une app de la rotation.")
        ex = sorted(set(o["apps"]))
        dest = os.path.join(etat, "exclus")
        if ex:
            ecrire_atomique(dest, "".join(a + "\n" for a in ex))
        else:
            supprimer(dest)
    finally:
        supprimer(src)


def cmd_exclu(args: list[str]) -> None:
    """exclu <dossier d'état A> <app> → code 0 si l'app est exclue."""
    sys.exit(0 if args[1] in lire_exclus(args[0]) else 1)


def pause_qui(etat: str) -> str:
    p = lire_pause(etat) or {"by": "", "at": ""}
    return f"par {p['by'] or '?'} le {p['at'] or '?'}"


def cmd_pause_qui(args: list[str]) -> None:
    """pause-qui <dossier d'état A> → « par <by> le <at> » ; code 1 si les nuits ne sont pas en pause."""
    if lire_pause(args[0]) is None:
        sys.exit(1)
    print(pause_qui(args[0]))


def cmd_pause_noter(args: list[str]) -> None:
    """pause-noter <dossier d'état A> — une ligne « nuits en pause » dans A/pause.journal
    (0600, 100 dernières lignes) ; rend « par <by> le <at> » sur stdout."""
    etat = args[0]
    qui = pause_qui(etat)
    ligne = f"[{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] ‖ nuits en pause ({qui}) : rien lancé"
    j = os.path.join(etat, "pause.journal")
    anciennes = lire_lignes(j)
    try:
        ecrire_atomique(j, "\n".join((anciennes + [ligne])[-100:]) + "\n")
    except OSError:
        pass
    print(qui)


def demande_valeur(v):
    return propre(v, 100) if isinstance(v, str) else None


def cmd_demande_lire(args: list[str]) -> None:
    """demande-lire <A/demande.en-cours.json> → « type<TAB>tache » ; code 2 si demande invalide."""
    try:
        o = lire_json_sur(args[0], 16 * 1024)
    except (OSError, ValueError):
        sys.exit(2)
    if not isinstance(o, dict) or o.get("type") not in DEMANDE_TYPES:
        sys.exit(2)
    t = o.get("tache")
    if o["type"] != "lancer" or t is None or t == "":
        t = ""
    elif not isinstance(t, str) or not TACHE_RE.fullmatch(t):
        sys.exit(2)
    print(f"{o['type']}\t{t}")


def cmd_demande_resultat(args: list[str]) -> None:
    """demande-resultat <demande> <sortie brute> <secrets> <résultat> <debut> <code> — écrit
    A/demande-resultat.json (0600, atomique) : champs recopiés de la demande, sortie filtrée
    (secrets, ANSI, contrôles), ≤ 8 Kio, dernières lignes."""
    dem, brute, sec, dest, debut, code = args
    try:
        o = lire_json_sur(dem, 16 * 1024)
        if not isinstance(o, dict):
            o = {}
    except (OSError, ValueError):
        o = {}
    try:
        texte = lire_sur(brute, 64 << 20).decode("utf-8", "replace") if os.path.exists(brute) else ""
    except (OSError, ValueError):
        texte = ""
    if len(texte) > (1 << 20):
        texte = texte[-(1 << 20):]
    texte = re.sub(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)", "", texte)
    texte = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b.", "", texte)
    texte = filtrer(texte.replace("\r\n", "\n").replace("\r", "\n"), charger_secrets(sec))[0]
    texte = CONTROLE_RE.sub("", texte.replace("\t", "    "))
    b = texte.encode("utf-8")
    if len(b) > 8192:
        texte = b[-8192:].decode("utf-8", "ignore")
        texte = texte.split("\n", 1)[1] if "\n" in texte else texte
    res = {
        "id": demande_valeur(o.get("id")), "type": demande_valeur(o.get("type")),
        "tache": demande_valeur(o.get("tache")), "by": demande_valeur(o.get("by")),
        "at": demande_valeur(o.get("at")),
        "debut": debut, "fin": maintenant(), "code": int(code), "sortie": texte,
    }
    ecrire_atomique(dest, json.dumps(res, ensure_ascii=False) + "\n")


def cmd_maintenant(_args: list[str]) -> None:
    print(maintenant())


# ─── contrat automatisation-ui v3 : prompts (I7), dépôt racine (I8), réglages affichés (I10) ─

MARQUEURS = {
    "nuits": [("tache", "nom de la tâche"), ("date", "date du passage (AAAA-MM-JJ)"),
              ("cibles", "cibles du passage, séparées par « , »"), ("fin", "heure de fin impérative (HH:MM)")],
    "relais": [("app", "projet délégué"), ("depot", "dépôt GitHub (Propriétaire/nom)"),
               ("element", "id de l'élément (ou de la campagne)"), ("source", "decision|pr_nuit|propose|feuille|campagne"),
               ("phase", "principale|correction (campagne : fusion|inventaire|travail|correction)"),
               ("fin", "heure de fin impérative (HH:MM)")],
}
MARQUEUR_RE = re.compile(r"\{\{([^{}]*)\}\}")
PROMPT_NOM_RE = re.compile(r"^[a-z0-9_][a-z0-9_-]{0,40}\.md$")
PROMPT_MAX = 60000


def prompt_classer(nom: str):
    """nom de fichier du dépôt → (famille, rôle, tâche, source_relais) ; None si ce n'est pas un prompt."""
    if not PROMPT_NOM_RE.fullmatch(nom):
        return None
    b = nom[:-3]
    if b.startswith("relais-"):
        if b == "relais-commun":
            return ("relais", "relais-commun", None, None)
        if b == "relais-correction":
            return ("relais", "relais-correction", None, None)
        return ("relais", "relais-source", None, b[len("relais-"):])
    if b.startswith("_"):
        r = {"_commun": "commun", "_correction": "correction", "_reprise": "reprise"}.get(b)
        return ("nuits", r, None, None) if r else None
    if b.endswith("-suite"):
        return ("nuits", "suite", b[:-len("-suite")], None)
    return ("nuits", "tache", b, None)


def prompts_depot(depot: str) -> dict:
    out = {}
    try:
        noms = os.listdir(depot)
    except OSError:
        return out
    for n in noms:
        c = prompt_classer(n)
        if c and os.path.isfile(os.path.join(depot, n)) and not os.path.islink(os.path.join(depot, n)):
            out[n] = c
    return out


def lire_texte(path: str) -> str:
    return lire_sur(path, 1 << 20).decode("utf-8")


def surcharge_lire(surch: str, nom: str):
    """Texte de la surcharge A/prompts/<nom> (jamais un lien), None si absente ou illisible."""
    if not surch:
        return None
    p = os.path.join(surch, nom)
    if not os.path.lexists(p):
        return None
    try:
        return lire_texte(p)
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def marqueurs_presents(texte: str) -> list[str]:
    return sorted({m for m in MARQUEUR_RE.findall(texte)})


def prompts_doc(depot: str, surch: str) -> dict:
    items = []
    for nom, (fam, role, tache, src) in prompts_depot(depot).items():
        try:
            td = lire_texte(os.path.join(depot, nom))
        except (OSError, ValueError, UnicodeDecodeError):
            continue
        s = surcharge_lire(surch, nom)
        modifie, par = None, None
        if s is not None:
            try:
                modifie = dt.datetime.fromtimestamp(os.lstat(os.path.join(surch, nom)).st_mtime).astimezone() \
                    .isoformat(timespec="seconds")
            except OSError:
                pass
            try:
                m = lire_json_sur(os.path.join(surch, nom + ".meta.json"), 4096)
                b = m.get("by") if isinstance(m, dict) else None
                par = b if isinstance(b, str) and UID_RE.fullmatch(b) else None
            except (OSError, ValueError):
                pass
        texte = s if s is not None else td
        items.append({"nom": nom, "famille": fam, "role": role, "tache": tache, "source_relais": src,
                      "origine": "reglage" if s is not None else "depot", "texte": texte, "texte_depot": td,
                      "marqueurs": marqueurs_presents(texte), "modifie_le": modifie, "par": par})
    items.sort(key=lambda p: (p["famille"], p["role"], p["nom"]))
    return {"marqueurs": {f: [{"nom": n, "sens": s} for n, s in l] for f, l in MARQUEURS.items()},
            "prompts": items}


def cmd_prompts(args: list[str]) -> None:
    """prompts <dossier du dépôt> <dossier des surcharges A/prompts> → document I7 « prompts --json »."""
    print(json.dumps(prompts_doc(args[0], args[1]), ensure_ascii=False, indent=2))


def cmd_prompts_ecrire(args: list[str]) -> None:
    """prompts-ecrire <fichier JSON> <dossier d'état A> <dossier du dépôt> — I7 ; <fichier> supprimé
    dans tous les cas (s'il est dans A/)."""
    src, etat, depot = args
    if not dans_dossier(src, etat):
        refus("Fichier d'entrée absent ou hors du dossier d'état.")
    try:
        try:
            o = lire_json_sur(src, 1 << 20)
        except (OSError, ValueError):
            refus("JSON illisible.")
        if not isinstance(o, dict):
            refus("Objet {nom, texte} attendu.")
        nom, texte = o.get("nom"), o.get("texte")
        connus = prompts_depot(depot)
        if not isinstance(nom, str) or nom not in connus:
            refus(f"prompt inconnu : {propre(nom if isinstance(nom, str) else '?', 60)}")
        if not isinstance(texte, str):
            refus("texte attendu")
        if len(texte) > PROMPT_MAX:
            refus(f"texte trop long ({len(texte)} caractères, {PROMPT_MAX} au plus)")
        if not texte.strip():
            refus("texte vide")
        if "\x00" in texte:
            refus("texte invalide (caractère nul)")
        admis = {n for n, _ in MARQUEURS[connus[nom][0]]}
        for m in MARQUEUR_RE.findall(texte):
            if m not in admis:
                refus("marqueur inconnu : {{" + propre(m, 40) + "}}")
        by, at = o.get("by"), o.get("at")
        if by is not None and (not isinstance(by, str) or not UID_RE.fullmatch(by)):
            refus("« by » : uid attendu.")
        if at is not None and (not isinstance(at, str) or not ISO_RE.fullmatch(at)):
            refus("« at » : date ISO 8601 attendue.")
        surch = os.path.join(etat, "prompts")
        try:
            identique = texte == lire_texte(os.path.join(depot, nom))
        except (OSError, ValueError, UnicodeDecodeError):
            refus("Prompt du dépôt illisible.", 1)
        if identique:
            supprimer(os.path.join(surch, nom))
            supprimer(os.path.join(surch, nom + ".meta.json"))
            return
        os.makedirs(surch, mode=0o700, exist_ok=True)
        os.chmod(surch, 0o700)
        ecrire_atomique(os.path.join(surch, nom), texte)
        ecrire_atomique(os.path.join(surch, nom + ".meta.json"), json.dumps({"by": by, "at": at}) + "\n")
    finally:
        supprimer(src)


def cmd_prompts_depot(args: list[str]) -> None:
    """prompts-depot <dossier d'état A> <dossier du dépôt> <nom> — supprime la surcharge."""
    etat, depot, nom = args
    if nom not in prompts_depot(depot):
        refus(f"prompt inconnu : {propre(nom, 60)}")
    surch = os.path.join(etat, "prompts")
    supprimer(os.path.join(surch, nom))
    supprimer(os.path.join(surch, nom + ".meta.json"))


def cmd_prompt_assembler(args: list[str]) -> None:
    """prompt-assembler <dossier du dépôt> <surcharges|""> <nom>… -- k=v… → texte effectif des
    prompts joints par « --- », marqueurs des nuits substitués (texte du dépôt comme surcharge)."""
    i = args.index("--")
    depot, surch, noms, kv = args[0], args[1], args[2:i], args[i + 1:]
    vals = dict(a.split("=", 1) for a in kv if "=" in a)
    admis = {n for n, _ in MARQUEURS["nuits"]}
    parts = []
    for nom in noms:
        t = surcharge_lire(surch, nom)
        if t is None:
            try:
                t = lire_texte(os.path.join(depot, nom))
            except (OSError, ValueError, UnicodeDecodeError):
                die(f"prompt absent : {nom}", 1)
        parts.append(MARQUEUR_RE.sub(lambda m: vals.get(m.group(1), m.group(0)) if m.group(1) in admis
                                     else m.group(0), t))
    sys.stdout.write("\n\n---\n\n".join(p.rstrip("\n") for p in parts))


def relais_conf(path: str) -> dict:
    d: dict[str, str] = {}
    for ligne in lire_lignes(path, 256 * 1024):
        m = re.match(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*(.*?)\s*$", ligne)
        if m and not ligne.lstrip().startswith("#"):
            d[m.group(1)] = m.group(2)

    def entier(k):
        v = d.get(k)
        return int(v) if v is not None and re.fullmatch(r"[0-9]{1,6}", v) else None
    ess = d.get("RELAIS_ESSAI")
    couts = d.get("RELAIS_PROPOSE_COUTS")
    return {"plage": d.get("RELAIS_PLAGE"), "limite_jour": entier("RELAIS_LIMITE_JOUR"),
            "session_min": entier("RELAIS_SESSION_MIN"), "scrutation_s": entier("RELAIS_SCRUTATION_S"),
            "essai": None if ess is None else ess.strip().lower() in ("1", "oui", "true", "yes"),
            "propose_jours": entier("RELAIS_PROPOSE_JOURS"),
            "propose_couts": None if couts is None else [c.strip() for c in couts.split(",") if c.strip()],
            "label_decide": d.get("RELAIS_LABEL_DECIDE"),
            "sources": ["decision", "pr_nuit", "propose", "feuille"]}


def lire_planification(etat: str):
    p = os.path.join(etat, "planification.json")
    if not os.path.lexists(p):
        return None
    try:
        o = lire_json_sur(p, 16 * 1024)
    except (OSError, ValueError):
        return None
    return o if isinstance(o, dict) else None


def cmd_planification_ecrire(args: list[str]) -> None:
    """planification-ecrire <A> <lancer> <rattraper> <fin> <fin_rattrapage> <durée min> <unité 0|1>."""
    etat, lancer, ratt, fin, finr, duree, unite = args
    os.makedirs(etat, mode=0o700, exist_ok=True)
    ecrire_atomique(os.path.join(etat, "planification.json"), json.dumps({
        "lancer": lancer, "rattraper": ratt, "fin": fin, "fin_rattrapage": finr,
        "duree_manuelle_min": int(duree) if duree.isdigit() else None,
        "unite_demande": unite == "1", "at": maintenant()}, ensure_ascii=False) + "\n")


def cmd_racine_issue(args: list[str]) -> None:
    """racine-issue <api> <propriétaire/dépôt> <titre> <fichier corps> — I8 : ouvre l'issue (étiquette
    « relecture-planifiée », créée si absente) → URL ; code 1 et message sans jeton sinon."""
    api, repo, titre, corps_f = args
    corps = lire_sur(corps_f, 1 << 20).decode("utf-8", "replace")[:65000]
    lab = "relecture-planifiée"
    try:
        code, _, _ = gh_requete(api, "GET", f"/repos/{repo}/labels/{urllib.parse.quote(lab)}", timeout=20)
        if code == 404:
            gh_requete(api, "POST", f"/repos/{repo}/labels",
                       {"name": lab, "color": "c5def5", "description": "Constats d'une relecture planifiée (automatisation/)"},
                       timeout=20)
        code, h, b = gh_requete(api, "POST", f"/repos/{repo}/issues", {"title": titre, "body": corps, "labels": [lab]})
        if code != 201 or not isinstance(b, dict):
            die(gh_refus("issue du dépôt racine", code, h, b))
        print(b.get("html_url", ""))
        # GitHub ignore SANS ERREUR les étiquettes d'une création quand le jeton n'a pas le droit
        # de les poser (sso-lab#45, #46 créées sans) : on vérifie la réponse, on la pose à part,
        # et un refus est dit sur stderr (l'issue reste ouverte : code 0).
        noms = {(x or {}).get("name") for x in (b.get("labels") or []) if isinstance(x, dict)}
        if lab not in noms and b.get("number"):
            c2, h2, b2 = gh_requete(api, "POST", f"/repos/{repo}/issues/{b['number']}/labels",
                                    {"labels": [lab]}, timeout=20)
            if c2 != 200:
                print("outils : " + gh_refus(f"étiquette « {lab} » non posée", c2, h2, b2), file=sys.stderr)
    except (OSError, RuntimeError) as e:
        die(f"issue impossible : {type(e).__name__}")


def cmd_racine_corps(args: list[str]) -> None:
    """racine-corps <resume.json> <rapport publié> <correctif|-> <secrets> <sortie> — corps I8 :
    constats de _racine, sections « Non corrigé — proposé » et lignes Ⓟ du rapport, diff proposé
    (≤ 60 000 car.), mention « hors de portée » ; filtre de secrets appliqué."""
    resume, rapport, patch, sec, out = args
    l = ["Relecture planifiée : le dépôt racine (`_racine`) n'est jamais modifié par l'automatisation. "
         "Voici ses constats.", ""]
    try:
        o = json.loads(lire_sur(resume, 1 << 20).decode("utf-8"))      # lu même s'il est non conforme
    except (OSError, ValueError):
        o = None
    cs = o.get("constats") if isinstance(o, dict) else None
    constats = [c for c in (cs if isinstance(cs, list) else []) if isinstance(c, dict) and c.get("cible") == "_racine"]
    l.append("## Constats sur le dépôt racine")
    l.append("")
    if constats:
        for c in constats:
            l.append(f"- **{c.get('gravite', '?')}** — {c.get('titre', '')} (`{c.get('fichier', '')}`)"
                     f"{' — correctif proposé ci-dessous' if c.get('corrige') else ' — non corrigé'}")
    else:
        l.append("_(aucun constat dans resume.json pour `_racine`)_")
    try:
        r = lire_sur(rapport, 1 << 20).decode("utf-8", "replace").splitlines()
    except (OSError, ValueError):
        r = []
    sect, dans = [], False
    for x in r:
        if x.startswith("## "):
            dans = x.strip().lower().startswith("## non corrigé")
            if dans:
                sect.append(x)
            continue
        if dans:
            sect.append(x)
    if sect:
        l += ["", *sect]
    p_lignes = [x for x in r if "Ⓟ" in x and x not in sect]
    if p_lignes:
        l += ["", "## Décisions demandées (Ⓟ)", "", *p_lignes]
    if patch != "-" and os.path.isfile(patch) and not os.path.islink(patch):
        try:
            d = lire_sur(patch, 50 << 20).decode("utf-8", "replace")
        except (OSError, ValueError):
            d = ""
        if d.strip():
            tronque = len(d) > 60000
            d = d[:60000]
            l += ["", "## Diff proposé", "", "```diff", d.rstrip("\n"), "```"]
            if tronque:
                l.append("_(diff tronqué à 60 000 caractères)_")
    l += ["", "**Hors de portée de l'automatisation : à appliquer à la main.**"]
    texte = filtrer("\n".join(l) + "\n", charger_secrets(sec))[0]
    ecrire_atomique(out, texte)


COMMANDES = {
    "calendrier": cmd_calendrier, "calendrier-taches": cmd_calendrier_taches, "tache-cibles": cmd_tache_cibles,
    "etat": cmd_etat, "etat-get": cmd_etat_get, "etat-liste": cmd_etat_liste,
    "claude-resultat": cmd_claude_resultat, "resume": cmd_resume, "resume-brouillon": cmd_resume_brouillon,
    "secrets-collecter": cmd_secrets_collecter, "scrub": cmd_scrub, "contient-secret": cmd_contient_secret,
    "rapport": cmd_rapport, "env-assaini": cmd_env_assaini, "chemins": cmd_chemins, "tests-txt": cmd_tests_txt,
    "pr": cmd_pr, "pr-nuit": cmd_pr_nuit, "alerte": cmd_alerte, "gh-verifier": cmd_gh_verifier, "email": cmd_email, "smtp-verifier": cmd_smtp_verifier,
    "uuid": cmd_uuid, "lint-timeout": cmd_lint_timeout, "fin": cmd_fin, "json-champ": cmd_json_champ, "lien-github": cmd_lien_github, "liens-github": cmd_liens_github,
    "reglages": cmd_reglages, "journal": cmd_journal, "calendrier-ecrire": cmd_calendrier_ecrire,
    "exclus-ecrire": cmd_exclus_ecrire, "exclu": cmd_exclu, "pause-noter": cmd_pause_noter, "pause-qui": cmd_pause_qui,
    "demande-lire": cmd_demande_lire, "demande-resultat": cmd_demande_resultat, "maintenant": cmd_maintenant,
    "prompts": cmd_prompts, "prompts-ecrire": cmd_prompts_ecrire, "prompts-depot": cmd_prompts_depot,
    "prompt-assembler": cmd_prompt_assembler, "planification-ecrire": cmd_planification_ecrire,
    "racine-issue": cmd_racine_issue, "racine-corps": cmd_racine_corps,
}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDES:
        die("usage : outils.py <" + "|".join(COMMANDES) + "> …", 2)
    COMMANDES[sys.argv[1]](sys.argv[2:])
