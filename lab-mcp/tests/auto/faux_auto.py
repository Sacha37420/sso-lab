"""Faux `automatisation/bin/auto.sh` (contrat automatisation-ui v2, I2) — essais du moteur seulement.

Rend EXACTEMENT les formes de sortie d'I2, à partir de fichiers d'un faux état (`$LAB_STATE_DIR/auto`).
Note chaque appel (argv, variables vues, stdin, mode du fichier d'entrée) dans `$FAUX_AUTO_TRACE`, sinon
`<LAB_STATE_DIR>/../.trace/auto-calls.log`. Mode d'échec choisi par le fichier `<trace>/auto-mode` :
  erreur → code 1, stderr avec un chemin d'hôte (le moteur ne doit jamais le rendre) ;
  bavard → code 0, sortie non JSON ;  lent → dort 5 s.
"""
import json
import os
import stat
import sys
import time

S = os.environ.get("LAB_STATE_DIR", "")
A = os.path.join(S, "auto")
TRACE_DIR = os.path.join(os.path.dirname(S), ".trace")
TRACE = os.path.join(TRACE_DIR, "auto-calls.log")
TACHES = ["interface", "metier-ux", "securite", "services"]
APPS = ["analyse-lora", "carto-lab", "code-route", "conciergerie"]
FIXES = sorted(["_racine", "lab-admin", "storage"] + APPS)
DEPOT = {1: ("securite", "rotation:2"), 2: ("metier-ux", "rotation:2"), 3: ("securite", "rotation:2"),
         4: ("metier-ux", "rotation:2"), 5: ("securite", "rotation:2"), 6: ("interface", "lab-admin _racine"),
         7: ("services", "storage")}


def note(extra=None):
    entry = {"argv": sys.argv[1:], "env": sorted(os.environ), "LAB_STATE_DIR": S,
             "stdin_tty_or_null": not sys.stdin.readable() or sys.stdin.read(1) == ""}
    entry.update(extra or {})
    os.makedirs(TRACE_DIR, exist_ok=True)
    with open(TRACE, "a") as fh:
        fh.write(json.dumps(entry) + "\n")


def mode():
    try:
        return open(os.path.join(TRACE_DIR, "auto-mode")).read().strip()
    except OSError:
        return ""


def die(code, msg):
    print(msg, file=sys.stderr)
    sys.exit(code)


def lines(path):
    try:
        return [ln.rstrip("\n") for ln in open(path) if ln.strip()]
    except OSError:
        return []


def calendrier():
    conf = os.path.join(A, "calendrier.conf")
    jours = {j: v for j, v in DEPOT.items()}
    source = "depot"
    if os.path.exists(conf):
        source = "reglage"
        jours = {j: (None, None) for j in range(1, 8)}
        for ln in lines(conf):
            if ln.startswith("#"):
                continue
            j, t, c = ln.split(" ", 2)
            jours[int(j)] = (t, c)
    return source, jours


def reglages():
    source, jours = calendrier()
    exclus = sorted(lines(os.path.join(A, "exclus")))
    rotations = {}
    for t, c in jours.values():
        if c and c.startswith("rotation:"):
            rotations[t] = int(c.split(":")[1])
    rot = []
    for t in sorted(rotations):
        n = rotations[t]
        try:
            pos = int(open(os.path.join(A, f"rotation-{t}")).read().strip())
        except (OSError, ValueError):
            pos = 0
        libres = [a for a in APPS[pos:] + APPS[:pos] if a not in exclus]
        rot.append({"tache": t, "n": n, "position": pos, "total": len(APPS), "prochaines": libres[:n]})
    try:
        pause = json.load(open(os.path.join(A, "pause")))
    except (OSError, ValueError):
        pause = None
    return {"calendrier": {"source": source,
                           "jours": [{"jour": j, "tache": jours[j][0], "cibles": jours[j][1]} for j in range(1, 8)],
                           "taches": TACHES},
            "apps": APPS, "cibles_fixes": FIXES, "exclus": exclus, "rotations": rot, "pause": pause,
            "pause_journal": lines(os.path.join(A, "pause.journal"))[-20:],
            "planification": planification(),
            "relais": {"plage": "09:00-23:00", "limite_jour": 6, "session_min": 45, "scrutation_s": 300,
                       "essai": True, "propose_jours": 14, "propose_couts": ["S"], "label_decide": "décidé",
                       "sources": ["decision", "pr_nuit", "propose", "feuille"]}}


def planification():
    try:
        return json.load(open(os.path.join(A, "planification.json")))
    except (OSError, ValueError):
        return None


# ── prompts (v3, I7) ──
DEPOT_PROMPTS = {"_commun.md": ("nuits", "commun", None, None, "Commun {{tache}} {{date}}"),
                 "securite.md": ("nuits", "tache", "securite", None, "Sécurité de {{cibles}} avant {{fin}}"),
                 "relais-commun.md": ("relais", "relais-commun", None, None, "Relais {{app}}")}
MARQUEURS = {"nuits": ["tache", "date", "cibles", "fin"],
             "relais": ["app", "depot", "element", "source", "phase", "fin"]}


def prompts():
    out = []
    pdir = os.path.join(A, "prompts")
    for nom, (fam, role, tache, src, texte_depot) in sorted(DEPOT_PROMPTS.items(), key=lambda kv: (kv[1][0], kv[1][1], kv[0])):
        sur = os.path.join(pdir, nom)
        origine, texte, modifie, par = "depot", texte_depot, None, None
        if os.path.exists(sur):
            origine, texte = "reglage", open(sur).read()
            modifie = "2026-12-06T12:00:00+00:00"
            try:
                par = json.load(open(sur + ".meta.json")).get("by")
            except (OSError, ValueError):
                par = None
        import re as _re
        out.append({"nom": nom, "famille": fam, "role": role, "tache": tache, "source_relais": src,
                    "origine": origine, "texte": texte, "texte_depot": texte_depot,
                    "marqueurs": sorted(set(_re.findall(r"\{\{([a-z]+)\}\}", texte))),
                    "modifie_le": modifie, "par": par})
    return {"marqueurs": {f: [{"nom": m, "sens": m} for m in ms] for f, ms in MARQUEURS.items()}, "prompts": out}


def entree(path):
    """Contrôle du fichier d'entrée : 0600, dans A/ ; puis supprimé (I2)."""
    st = os.stat(path)
    info = {"input_mode": oct(stat.S_IMODE(st.st_mode)), "input_dir": os.path.dirname(path),
            "input": json.load(open(path))}
    os.unlink(path)
    return info


def main():
    m = mode()
    args = sys.argv[1:]
    if m == "lent":
        note()
        time.sleep(5)
    if m == "erreur":
        note()
        die(1, f"erreur : {A}/runs illisible (secret sk-ant-oat01-FUITE)")
    if m == "bavard":
        note()
        print("pas du json")
        return
    if args[:2] == ["etat", "--json"]:
        note()
        try:
            data = json.load(open(os.path.join(TRACE_DIR, "passages.json")))
        except OSError:
            data = []
        print(json.dumps(data[: int(args[2]) if len(args) > 2 else 14]))
    elif args[:2] == ["reglages", "--json"]:
        note()
        print(json.dumps(reglages()))
    elif args[:1] == ["journal"]:
        note()
        pid = args[1]
        n = int(args[2]) if len(args) > 2 else 400
        src = os.path.join(S, "auto", "runs", pid, "journal.txt")
        if not os.path.exists(src):
            die(2, "passage inconnu")
        all_lines = lines(src)
        print(json.dumps({"passage": pid, "lignes": all_lines[-n:], "tronque": len(all_lines) > n}))
    elif args[:2] == ["calendrier", "ecrire"]:
        info = entree(args[2])
        note(info)
        out = []
        for j in info["input"]["jours"]:
            if (j["tache"] is None) != (j["cibles"] is None):
                die(2, f"jour {j['jour']} : tâche et cibles vont ensemble")
            if j["tache"] is not None and j["tache"] not in TACHES:
                die(2, f"jour {j['jour']} : tâche inconnue « {j['tache']} »")
            if j["tache"] is not None:
                out.append(f"{j['jour']} {j['tache']} {j['cibles']}")
        os.makedirs(A, exist_ok=True)
        with open(os.path.join(A, "calendrier.conf"), "w") as fh:
            fh.write(f"# écrit depuis lab-admin par {info['input'].get('by')} le {info['input'].get('at')}\n")
            fh.write("\n".join(out) + "\n")
        print(json.dumps(reglages()))
    elif args[:2] == ["calendrier", "depot"]:
        note()
        try:
            os.unlink(os.path.join(A, "calendrier.conf"))
        except OSError:
            pass
        print(json.dumps(reglages()))
    elif args[:2] == ["exclus", "ecrire"]:
        info = entree(args[2])
        note(info)
        for a in info["input"]["apps"]:
            if a not in APPS:
                die(2, f"app inconnue : {a}")
        with open(os.path.join(A, "exclus"), "w") as fh:
            fh.write("".join(a + "\n" for a in info["input"]["apps"]))
        print(json.dumps(reglages()))
    elif args[:2] == ["prompts", "--json"]:
        note()
        print(json.dumps(prompts()))
    elif args[:2] == ["prompts", "ecrire"]:
        import re as _re
        info = entree(args[2])
        note(info)
        nom, texte = info["input"]["nom"], info["input"]["texte"]
        if nom not in DEPOT_PROMPTS:
            die(2, f"prompt inconnu : {nom}")
        if not texte.strip():
            die(2, "texte vide")
        for m in _re.findall(r"\{\{([^}]*)\}\}", texte):
            if m not in MARQUEURS[DEPOT_PROMPTS[nom][0]]:
                die(2, "marqueur inconnu : {{" + m + "}}")
        pdir = os.path.join(A, "prompts")
        os.makedirs(pdir, exist_ok=True)
        with open(os.path.join(pdir, nom), "w") as fh:
            fh.write(texte)
        with open(os.path.join(pdir, nom + ".meta.json"), "w") as fh:
            json.dump({"by": info["input"].get("by"), "at": info["input"].get("at")}, fh)
        print(json.dumps(prompts()))
    elif args[:2] == ["prompts", "depot"]:
        note()
        nom = args[2]
        if nom not in DEPOT_PROMPTS:
            die(2, f"prompt inconnu : {nom}")
        for f in (nom, nom + ".meta.json"):
            try:
                os.unlink(os.path.join(A, "prompts", f))
            except OSError:
                pass
        print(json.dumps(prompts()))
    elif args[:1] == ["rotation"] and args[-1:] == ["--json"]:
        note()
        t, app = args[1], args[2]
        if app in lines(os.path.join(A, "exclus")):
            die(2, "app exclue")
        if app not in APPS:
            die(2, f"app inconnue : {app}")
        with open(os.path.join(A, f"rotation-{t}"), "w") as fh:
            fh.write(str(APPS.index(app)))
        print(json.dumps(reglages()))
    else:
        note()
        die(64, "usage")


main()
