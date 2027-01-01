#!/usr/bin/env python3
"""Page 404 du lab (vitrine publique) : choisit les apps à montrer et remplit le gabarit.

Lancé par scripts/complete_404.sh, qui documente l'usage et la règle de publication.
La page est servie SANS authentification : dans le doute, une app n'y figure pas.
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
import tempfile
import unicodedata

ROOT, STATE, MODE = sys.argv[1], sys.argv[2], sys.argv[3]
GABARIT = os.path.join(ROOT, "sso-lab", "fallback", "404.template.html")
PAGE = os.path.join(ROOT, "sso-lab", "fallback", "html", "404.html")
APP_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
LIEN_RE = re.compile(r"^/(?:[A-Za-z0-9._~-]+/)+$")
# Même lecture que le moteur (lab-mcp/labmcp/registry.py, caddy_paths).
CHEMIN_RE = re.compile(r'caddy(?:_\d+)?\.handle_path:\s*["\']?(/[A-Za-z0-9._~-]+)/\*["\']?')


def alerte(msg: str) -> None:
    print(f"⚠ {msg}", file=sys.stderr)


def lire(*chemin: str) -> str:
    try:
        with open(os.path.join(*chemin), encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def dossier(app: str) -> str:
    """Même règle que registry_app_dir : deploiement/ d'abord, sinon la racine."""
    d = os.path.join(ROOT, "deploiement", app)
    return d if os.path.isdir(d) else os.path.join(ROOT, app)


def front(app: str) -> str:
    chemins = [c for c in CHEMIN_RE.findall(lire(dossier(app), "docker-compose.yml")) if not c.endswith("-api")]
    if not chemins:
        return ""
    return (f"/{app}" if f"/{app}" in chemins else chemins[0]) + "/"


def prives() -> set[str]:
    """Projets privés : `app-register.sh` leur pose `update = none` dans .gitmodules."""
    out, app = set(), ""
    for ligne in lire(ROOT, ".gitmodules").splitlines():
        if m := re.match(r'^\s*\[submodule\s+"([^"]+)"\]', ligne):
            app = m.group(1).rsplit("/", 1)[-1]
        elif re.match(r"^\s*update\s*=\s*none\s*$", ligne):
            out.add(app)
    return out


def module(app: str) -> tuple[str, str]:
    """Nom et description : ceux du module, puis du catalogue central, sinon le nom du dossier."""
    for chemin in ((dossier(app), "lab-module.json"), (ROOT, "modules", app + ".json")):
        try:
            doc = json.loads(lire(*chemin))
        except ValueError:
            continue
        if isinstance(doc, dict):
            nom, desc = doc.get("label"), doc.get("description")
            return (nom if isinstance(nom, str) and nom.strip() else titre(app),
                    desc if isinstance(desc, str) else "")
    return titre(app), ""


def titre(app: str) -> str:
    return app.replace("-", " ").replace("_", " ").capitalize()


def choisir() -> list[tuple[str, str, str]]:
    choisies: dict[str, tuple[str, str, str]] = {}
    masquees: set[str] = set()
    for ligne in lire(ROOT, ".app-descriptions").splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#"):
            continue
        if ligne.startswith("!"):
            masquees.add(ligne[1:].split("|")[0].strip())
            continue
        app, nom, desc, lien = ([c.strip() for c in ligne.split("|")] + ["", "", ""])[:4]
        if not nom or not desc:
            alerte(f"ligne ignorée (nom ou description manquant) : {app}")
            continue
        lien = lien or front(app)
        if not LIEN_RE.match(lien):
            alerte(f"{app} : aucun chemin front (label caddy.handle_path) — app absente de la page")
            continue
        choisies[app + lien] = (nom, desc, lien)
    explicites = {cle.split("/", 1)[0] for cle in choisies}

    exclues = masquees | prives() | explicites
    try:
        deployees = sorted(f[:-5] for f in os.listdir(os.path.join(STATE, "deployed")) if f.endswith(".json"))
    except OSError:
        deployees = []
    for app in deployees:
        if APP_RE.match(app) and app not in exclues and LIEN_RE.match(lien := front(app)):
            choisies[app + lien] = (*module(app), lien)
    apps = [v for cle, v in choisies.items() if cle.split("/", 1)[0] not in masquees]
    return sorted(apps, key=lambda a: unicodedata.normalize("NFD", a[0]).encode("ascii", "ignore").lower())


def carte(nom: str, desc: str, lien: str) -> str:
    e = html.escape
    texte = f'<span class="desc">{e(desc.strip())}</span>' if desc.strip() else ""
    return (f'      <li><a class="app" href="{e(lien)}"><span class="initiale" aria-hidden="true">{e(nom.strip()[:1].upper())}</span>'
            f'<span class="corps"><strong>{e(nom.strip())}</strong>{texte}<span class="chemin">{e(lien)}</span></span></a></li>')


def ecrire(page: str) -> None:
    """Remplacement atomique : nginx ne sert jamais une page à moitié écrite."""
    rep = os.path.dirname(PAGE)
    fd, tmp = tempfile.mkstemp(dir=rep, prefix=".404-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(page)
        os.chmod(tmp, 0o644)
        if os.geteuid() == 0:      # lancé par le moteur : le fichier reste au propriétaire du dossier
            st = os.stat(rep)
            os.chown(tmp, st.st_uid, st.st_gid)
        os.replace(tmp, PAGE)
    except BaseException:
        os.unlink(tmp)
        raise


def main() -> int:
    gabarit = lire(GABARIT)
    if gabarit.count("<!-- APPS -->") != 1:
        print(f"✗ Gabarit absent ou sans marqueur « APPS » : {GABARIT}", file=sys.stderr)
        return 2
    apps = choisir()
    page = gabarit.replace("<!-- APPS -->", "\n".join(carte(*a) for a in apps).lstrip())
    if MODE == "--dry-run":
        for nom, _, lien in apps:
            print(f"{lien}\t{nom}")
        return 0
    a_jour = lire(PAGE) == page
    if MODE == "--check":
        print("✓ Page 404 à jour" if a_jour else "✗ Page 404 périmée — bash scripts/complete_404.sh")
        return 0 if a_jour else 1
    if not a_jour:
        ecrire(page)
    print(f"✓ Page 404 : {len(apps)} application(s), {'inchangée' if a_jour else 'mise à jour'}")
    return 0


sys.exit(main())
