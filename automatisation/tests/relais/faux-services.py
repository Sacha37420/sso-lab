#!/usr/bin/env python3
"""Doubles HTTP des essais du relais, sur 127.0.0.1 (port libre) : Keycloak (/kc), oauth-hub (/hub),
moteur (/moteur, conforme à I2–I5 du contrat relais v1 et à lab-mcp/API.md), GitHub (/gh).

  faux-services.py <dossier>   écrit <dossier>/port puis sert jusqu'à être tué.

État dans <dossier> (fichiers lus à chaque requête, modifiables par l'essai) :
  kc-refresh        jeton de rafraîchissement valide ; kc-refus présent ⇒ invalid_grant
  kc-uid            preferred_username des jetons émis (défaut relais)
  moteur-refus      présent ⇒ 403 « réservé au compte du relais » sur tout le moteur
  projets.json      [{name, owner, kind, access, repo_url, auto_deploy:{enabled}, deployed:{sha,tests}, tests}]
  remotes/<o>/<r>.git   dépôts nus (« GitHub ») ; WORK : dossier des clones de travail (env FAUX_WORK)
  gh-pulls.json     {"o/r": [ {number, title, body, head:{ref, sha, repo:{full_name}}, created_at, html_url} ]}
  gh-issues.json    {"o/r": [ {number, title, body, labels:[…], comments:[{user:{login}, author_association, body, created_at}]} ]}
  pr-etat.json      {"o/r#n": {state, merged, merge_commit_sha, merged_at}} (PR créées par le relais)
  GET /gh/repos/o/r/contents/FEUILLE_DE_ROUTE.md : le fichier de main du dépôt nu (base64), 404 s'il manque
Chaque appel est ajouté à <dossier>/appels.jsonl (méthode, chemin, corps — jamais un en-tête).
"""
import base64
import http.server
import json
import os
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlsplit

D = sys.argv[1]
WORK = os.environ["FAUX_WORK"]


def f(nom):
    return os.path.join(D, nom)


def lire(nom, defaut):
    try:
        return json.load(open(f(nom)))
    except (OSError, ValueError):
        return defaut


def ecrire(nom, obj):
    json.dump(obj, open(f(nom), "w"), ensure_ascii=False, indent=1)


def jwt(payload):
    b = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).decode().rstrip("=")
    return f"{b({'alg': 'none'})}.{b(payload)}.sig"


def acces_valide():
    return open(f("kc-acces")).read().strip() if os.path.exists(f("kc-acces")) else None


def bare(repo):
    return os.path.join(D, "remotes", repo + ".git")


def git(*a, cwd=None):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True,
                          env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}).stdout.strip()


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _corps(self):
        n = int(self.headers.get("Content-Length", "0"))
        brut = self.rfile.read(n) if n else b""
        if self.headers.get("Content-Type", "").startswith("application/x-www-form-urlencoded"):
            return {k: v[0] for k, v in parse_qs(brut.decode()).items()}
        try:
            return json.loads(brut or b"null")
        except ValueError:
            return None

    def _trace(self, corps):
        c = dict(corps) if isinstance(corps, dict) else corps
        if isinstance(c, dict):
            for k in ("refresh_token", "device_code"):
                if k in c:
                    c[k] = "…"
        with open(f("appels.jsonl"), "a") as fh:
            fh.write(json.dumps({"m": self.command, "p": self.path, "corps": c, "t": time.time()}, ensure_ascii=False) + "\n")

    def _bearer(self):
        a = self.headers.get("Authorization", "")
        return a[7:] if a.startswith("Bearer ") else None

    def do_GET(self):
        self.route(None)

    def do_DELETE(self):
        self.route(None)

    def do_POST(self):
        self.route(self._corps())

    def do_PUT(self):
        self.route(self._corps())

    def route(self, corps):
        self._trace(corps)
        u = urlsplit(self.path)
        p = u.path
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if p.startswith("/kc/"):
            return self.kc(p[3:], corps or {})
        if p.startswith("/hub/"):
            if self._bearer() != acces_valide():
                return self._send(401, {"detail": "jeton"})
            return self._send(200, {"access_token": "ghtok-relais-0123456789"})
        if p.startswith("/moteur/"):
            if self._bearer() != acces_valide() or acces_valide() is None:
                return self._send(401, {"error": "unauthorized", "detail": "Jeton invalide."})
            if os.path.exists(f("moteur-refus")):
                return self._send(403, {"error": "forbidden", "detail": "Le client 'lab-relais' est réservé au compte du relais."})
            return self.moteur(p[7:], q, corps)
        if p.startswith("/gh/"):
            if self._bearer() != "ghtok-relais-0123456789":
                return self._send(401, {"message": "Bad credentials"})
            return self.gh(p[3:], q, corps)
        self._send(404, {})

    # ── Keycloak ──
    def kc(self, p, c):
        if p.endswith("/auth/device"):
            return self._send(200, {"device_code": "dc-1", "user_code": "ABCD-EFGH", "verification_uri": "https://kc.example/device",
                                    "verification_uri_complete": "https://kc.example/device?user_code=ABCD-EFGH",
                                    "expires_in": 30, "interval": 1})
        if p.endswith("/token"):
            uid = open(f("kc-uid")).read().strip() if os.path.exists(f("kc-uid")) else "relais"
            g = c.get("grant_type")
            if g == "urn:ietf:params:oauth:grant-type:device_code":
                n = int(open(f("kc-device-n")).read()) if os.path.exists(f("kc-device-n")) else 0
                open(f("kc-device-n"), "w").write(str(n + 1))
                if n < 1:
                    return self._send(400, {"error": "authorization_pending"})
            elif g == "refresh_token":
                attendu = open(f("kc-refresh")).read().strip() if os.path.exists(f("kc-refresh")) else ""
                if os.path.exists(f("kc-refus")) or c.get("refresh_token") != attendu:
                    return self._send(400, {"error": "invalid_grant", "error_description": "Token is not active"})
            else:
                return self._send(400, {"error": "unsupported_grant_type"})
            acc = jwt({"azp": "lab-relais", "preferred_username": uid, "n": time.time()})
            open(f("kc-acces"), "w").write(acc)
            rt = jwt({"typ": "Offline", "sub": uid, "n": 1})
            open(f("kc-refresh"), "w").write(rt)
            return self._send(200, {"access_token": acc, "refresh_token": rt, "expires_in": 300})
        self._send(404, {})

    # ── moteur ──
    def projet(self, app):
        for pr in lire("projets.json", []):
            if pr["name"] == app:
                return pr
        return None

    def moteur(self, p, q, c):
        parts = p.strip("/").split("/")
        if parts == ["projects"]:
            return self._send(200, {"count": 0, "projects": lire("projets.json", [])})
        if parts[0] == "jobs":
            return self._send(200, {"job_id": parts[1], "kind": "preview", "state": "succeeded", "terminal": True,
                                    "result": {"ok": True, "step": "done", "preview": {"state": "running", "url": "https://lab.example/dev-relais/"}}})
        if parts[0] != "projects" or len(parts) < 2:
            return self._send(404, {"error": "not_found", "detail": "?"})
        app = parts[1]
        pr = self.projet(app)
        if pr is None or pr.get("access") != "delegate":
            return self._send(404, {"error": "not_found", "detail": f"Le projet « {app} » est inconnu."})
        repo = pr["repo_url"].split("github.com/")[1].removesuffix(".git")
        if len(parts) == 2:
            return self._send(200, pr)
        quoi = parts[2]
        if quoi == "commits":
            sha = git("--git-dir", bare(repo), "rev-parse", "refs/heads/main")
            return self._send(200, {"app": app, "repository": repo, "branch": "main",
                                    "commits": [{"sha": sha, "message": "x", "deployed": False}]})
        if quoi == "workspace" and self.command == "POST":
            clone = os.path.join(WORK, "relais", app)
            if not os.path.isdir(clone):
                os.makedirs(os.path.dirname(clone), exist_ok=True)
                git("clone", "-q", bare(repo), clone)
            os.makedirs(os.path.join(WORK, "relais", ".home"), exist_ok=True)
            open(f("ws-ouvert"), "w").write(app)
            return self._send(200, {"url": "https://lab.example/ws/relais/?ticket=x", "uid": "relais", "app": app, "target": "editor",
                                    "reused": False, "ticket_expires_in": 60, "workspace": {"open": True, "mode": "projet", "app": app}})
        if quoi == "workspace" and self.command == "DELETE":
            if os.path.exists(f("ws-ouvert")):
                os.unlink(f("ws-ouvert"))
            return self._send(200, {"app": app, "closed": True})
        if quoi == "preview" and self.command == "POST":
            return self._send(200, {"job_id": "jobessai1", "kind": "preview", "app": app, "state": "queued", "jobs_ahead": 0})
        if quoi == "tickets" and self.command == "POST":
            return self._send(200, {"repository": repo, "number": 77, "url": f"https://github.example/{repo}/issues/77"})
        if quoi in ("deploy", "env", "sql"):
            return self._send(404, {"error": "not_found", "detail": f"Le projet « {app} » est inconnu."})
        self._send(404, {"error": "not_found", "detail": "?"})

    # ── GitHub ──
    def gh(self, p, q, c):
        parts = p.strip("/").split("/")
        if parts == ["user"]:
            return self._send(200, {"login": "relais-bot"})
        if parts[0] != "repos" or len(parts) < 4:
            return self._send(404, {"message": "Not Found"})
        repo = parts[1] + "/" + parts[2]
        quoi = parts[3]
        if quoi == "pulls" and len(parts) == 4 and self.command == "GET":
            l = lire("gh-pulls.json", {}).get(repo, [])
            if "head" in q:
                ref = q["head"].split(":", 1)[1]
                l = [x for x in lire("pr-crees.json", {}).get(repo, []) if x["head"]["ref"] == ref]
            return self._send(200, l)
        if quoi == "pulls" and len(parts) == 4 and self.command == "POST":
            crees = lire("pr-crees.json", {})
            n = 100 + sum(len(v) for v in crees.values())
            pr = {"number": n, "html_url": f"https://github.example/{repo}/pull/{n}", "head": {"ref": c["head"]}, "base": c["base"],
                  "title": c["title"], "body": c["body"]}
            crees.setdefault(repo, []).append(pr)
            ecrire("pr-crees.json", crees)
            et = lire("pr-etat.json", {})
            et[f"{repo}#{n}"] = {"state": "open", "merged": False}
            ecrire("pr-etat.json", et)
            return self._send(201, pr)
        if quoi == "pulls" and len(parts) == 5:
            et = lire("pr-etat.json", {}).get(f"{repo}#{parts[4]}")
            return self._send(200, {"number": int(parts[4]), **et}) if et else self._send(404, {"message": "Not Found"})
        if quoi == "issues" and len(parts) == 4:
            labels = q.get("labels")
            l = [i for i in lire("gh-issues.json", {}).get(repo, []) if not labels or labels in i.get("labels", [])]
            return self._send(200, [{k: v for k, v in i.items() if k != "comments"} | {"html_url": f"https://github.example/{repo}/issues/{i['number']}"} for i in l])
        if quoi == "issues" and len(parts) == 6 and parts[5] == "comments":
            if self.command == "POST":
                with open(f("commentaires.jsonl"), "a") as fh:
                    fh.write(json.dumps({"repo": repo, "n": int(parts[4]), "body": c["body"]}, ensure_ascii=False) + "\n")
                return self._send(201, {"id": 1})
            for i in lire("gh-issues.json", {}).get(repo, []):
                if i["number"] == int(parts[4]):
                    return self._send(200, i.get("comments", []))
            return self._send(200, [])
        if quoi == "contents" and len(parts) == 5 and parts[4] == "FEUILLE_DE_ROUTE.md" and self.command == "GET":
            # Fichier de la branche par défaut (main) du dépôt nu ; absent ⇒ 404 comme GitHub.
            r = subprocess.run(["git", "--git-dir", bare(repo), "show", "main:FEUILLE_DE_ROUTE.md"], capture_output=True,
                               env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"})
            if r.returncode:
                return self._send(404, {"message": "Not Found"})
            return self._send(200, {"type": "file", "encoding": "base64", "name": "FEUILLE_DE_ROUTE.md", "size": len(r.stdout),
                                    "content": base64.encodebytes(r.stdout).decode(),
                                    "html_url": f"https://github.example/{repo}/blob/main/FEUILLE_DE_ROUTE.md"})
        if quoi == "compare":
            a, b = parts[4].split("...")
            return self._send(200, {"status": "identical" if a == b else lire("compare.json", {}).get("status", "diverged")})
        self._send(404, {"message": "Not Found"})


s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
open(f("port"), "w").write(str(s.server_address[1]))
s.serve_forever()
