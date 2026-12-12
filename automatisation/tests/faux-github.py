#!/usr/bin/env python3
"""Faux GitHub des essais du moteur : API REST minimale sur 127.0.0.1 (port libre).

  faux-github.py <dossier>    écrit <dossier>/port, puis sert jusqu'à être tué.
  FAUX_GH_TOKEN   jeton attendu (Bearer) — un autre jeton reçoit 401
  FAUX_GH_SCOPES  valeur de l'en-tête X-OAuth-Scopes rendu par GET /user (fichier <dossier>/scopes s'il existe)
Chaque POST /repos/<o>/<r>/pulls est ajouté à <dossier>/pulls.jsonl (sans l'en-tête
d'autorisation, mais avec « auth_ok »).
GET /repos/<o>/<r>/pulls : PR ouvertes lues dans <dossier>/ouvertes.json
  ({"<o>/<r>": ["auto/…", …]}, aucune si absent) — les PR créées ne sont pas listées.
Issues : GET/POST /repos/<o>/<r>/issues, POST …/issues/<n>/comments, PATCH …/issues/<n> ;
état dans <dossier>/issues.json, chaque appel ajouté à <dossier>/issues.jsonl ;
<dossier>/issues-refus présent ⇒ 403 (jeton sans le droit « Issues »).
<dossier>/commentaires-refus présent ⇒ 403 sur les seuls commentaires (cas réel de sso-lab#37).
<dossier>/etiquettes-ignorees présent ⇒ étiquettes d'une création ignorées sans erreur (comme
GitHub sans le droit de les poser) ; POST …/issues/<n>/labels : 403 si <dossier>/etiquettes-refus.
"""
import http.server
import json
import os
import sys
from urllib.parse import urlsplit

D = sys.argv[1]
TOKEN = os.environ.get("FAUX_GH_TOKEN", "")


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _auth(self):
        return self.headers.get("Authorization", "") == f"Bearer {TOKEN}"

    def _send(self, code, obj, headers=None):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _issues(self):
        p = os.path.join(D, "issues.json")
        return json.load(open(p)) if os.path.exists(p) else []

    def _issues_ecrire(self, l, trace):
        json.dump(l, open(os.path.join(D, "issues.json"), "w"))
        with open(os.path.join(D, "issues.jsonl"), "a") as f:
            f.write(json.dumps(trace, ensure_ascii=False) + "\n")

    def _body(self):
        n = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(n) or b"{}")

    def _issue_route(self, methode):
        parts = urlsplit(self.path).path.strip("/").split("/")   # repos o r issues [n [comments]]
        if len(parts) < 4 or parts[3] != "issues":
            return False
        if os.path.exists(os.path.join(D, "issues-refus")):
            self._send(403, {"message": "Resource not accessible by personal access token"})
            return True
        repo = parts[1] + "/" + parts[2]
        l = self._issues()
        if methode == "GET" and len(parts) == 4:
            self._send(200, [i for i in l if i["repo"] == repo and i["state"] == "open"])
        elif methode == "POST" and len(parts) == 4:
            b = self._body()
            labs = [] if os.path.exists(os.path.join(D, "etiquettes-ignorees")) else (b.get("labels") or [])
            i = {"repo": repo, "number": len(l) + 1, "title": b.get("title"), "state": "open",
                 "html_url": f"https://github.example/{repo}/issues/{len(l) + 1}",
                 "labels": [{"name": n} for n in labs]}
            l.append(i)
            self._issues_ecrire(l, {"action": "creer", "repo": repo, "title": b.get("title"), "body": b.get("body"),
                                    "labels": b.get("labels"), "labels_posees": labs})
            self._send(201, i)
        elif methode == "POST" and len(parts) == 6 and parts[5] == "labels":
            b = self._body()
            if os.path.exists(os.path.join(D, "etiquettes-refus")):
                return self._send(403, {"message": "Resource not accessible by personal access token"},
                                  {"X-Accepted-GitHub-Permissions": "issues=write; pull_requests=write"}) or True
            self._issues_ecrire(l, {"action": "etiqueter", "repo": repo, "number": int(parts[4]), "labels": b.get("labels")})
            self._send(200, [{"name": n} for n in b.get("labels") or []])
        elif methode == "POST" and len(parts) == 6 and parts[5] == "comments" \
                and os.path.exists(os.path.join(D, "commentaires-refus")):
            self._body()
            self._send(403, {"message": "Resource not accessible by personal access token"},
                       {"X-Accepted-GitHub-Permissions": "issues=write; pull_requests=write"})
        elif methode == "POST" and len(parts) == 6 and parts[5] == "comments":
            b = self._body()
            self._issues_ecrire(l, {"action": "commenter", "repo": repo, "number": int(parts[4]), "body": b.get("body")})
            self._send(201, {"id": 1})
        elif methode == "PATCH" and len(parts) == 5:
            b = self._body()
            for i in l:
                if i["repo"] == repo and i["number"] == int(parts[4]):
                    i["state"] = b.get("state", i["state"])
            self._issues_ecrire(l, {"action": "modifier", "repo": repo, "number": int(parts[4]), "state": b.get("state")})
            self._send(200, {"number": int(parts[4])})
        else:
            self._send(404, {"message": "Not Found"})
        return True

    def do_PATCH(self):
        if not self._auth():
            return self._send(401, {"message": "Bad credentials"})
        if not self._issue_route("PATCH"):
            self._send(404, {"message": "Not Found"})

    def do_GET(self):
        if not self._auth():
            return self._send(401, {"message": "Bad credentials"})
        if self._issue_route("GET"):
            return
        chemin = urlsplit(self.path).path
        if chemin.startswith("/repos/") and chemin.endswith("/pulls"):
            repo = "/".join(chemin.split("/")[2:4])
            p = os.path.join(D, "ouvertes.json")
            ouv = json.load(open(p)).get(repo, []) if os.path.exists(p) else []
            return self._send(200, [{"html_url": f"https://github.example/{repo}/pull/{k + 100}",
                                     "head": {"ref": ref, "repo": {"full_name": repo}}} for k, ref in enumerate(ouv)])
        if self.path == "/user":
            p = os.path.join(D, "scopes")
            scopes = open(p).read().strip() if os.path.exists(p) else os.environ.get("FAUX_GH_SCOPES", "")
            return self._send(200, {"login": "essai"}, {"X-OAuth-Scopes": scopes} if scopes else {})
        if self.path.startswith("/repos/"):
            return self._send(200, {"full_name": self.path[7:]})
        self._send(404, {"message": "Not Found"})

    def do_POST(self):
        if self._auth() and self._issue_route("POST"):
            return
        n = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(n) or b"{}")
        if self.path.endswith("/pulls"):
            rec = {"path": self.path, "auth_ok": self._auth(), **body}
            with open(os.path.join(D, "pulls.jsonl"), "a") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if not self._auth():
                return self._send(401, {"message": "Bad credentials"})
            repo = self.path.split("/")[3]
            return self._send(201, {"html_url": f"https://github.example/{repo}/pull/{len(open(os.path.join(D, 'pulls.jsonl')).readlines())}"})
        self._send(404, {"message": "Not Found"})


s = http.server.HTTPServer(("127.0.0.1", 0), H)
with open(os.path.join(D, "port"), "w") as f:
    f.write(str(s.server_address[1]))
s.serve_forever()
