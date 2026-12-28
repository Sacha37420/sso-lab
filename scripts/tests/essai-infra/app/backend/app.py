"""Backend du banc : dit ce qu'il voit de l'infra de l'essai. Ne vérifie PAS les jetons (ce n'est pas l'objet)."""
import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

E = os.environ


def call(method, url, data=None, headers=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers or {}, method=method), timeout=15) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except OSError as exc:
        return 0, str(exc).encode()


def service_token():
    body = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": E.get("KEYCLOAK_ADMIN_CLIENT_ID", ""),
                                   "client_secret": E.get("KEYCLOAK_ADMIN_CLIENT_SECRET", "")}).encode()
    status, raw = call("POST", E["KEYCLOAK_ISSUER_URI"] + "/protocol/openid-connect/token", body)
    return json.loads(raw)["access_token"] if status == 200 else ""


def upload(space, token, name="note.txt", content=b"bonjour"):
    edge = "zzbanc"
    body = (f'--{edge}\r\nContent-Disposition: form-data; name="relative_path"\r\n\r\n{name}\r\n--{edge}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            "Content-Type: text/plain\r\n\r\n").encode() + content + f"\r\n--{edge}--\r\n".encode()
    return call("POST", f"{E['STORAGE_INTERNAL_URL']}/api/files/{space}/", body,
                {"Authorization": "Bearer " + token, "Content-Type": f"multipart/form-data; boundary={edge}"})[0]


def infra():
    token = service_token()
    auth = {"Authorization": "Bearer " + token}
    base = E["STORAGE_INTERNAL_URL"] + "/api/files/"
    other = call("GET", base + "conciergerie-bien-1/", None, auth)
    return {
        "compte": E.get("KEYCLOAK_ADMIN_CLIENT_ID"), "jeton": bool(token), "storage": E["STORAGE_INTERNAL_URL"],
        "depot": upload("mon-app-bien-1", token), "relu": call("GET", base + "mon-app-bien-1/", None, auth)[1].decode()[:2000],
        "autre_app": other[0], "autre_app_motif": other[1].decode()[:300],
        "admin_realm": call("GET", E["KEYCLOAK_ISSUER_URI"].replace("/realms/", "/admin/realms/") + "/users", None, auth)[0],
        "ia_reelle": "LAB_AI_SERVICE_CLIENT_SECRET" in E,
    }


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        token = self.headers.get("Authorization", "")[7:]
        if self.path == "/api/infra/":
            out = infra()
        elif self.path == "/api/moi/" and token.count(".") == 2:
            part = token.split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
            out = {"azp": claims.get("azp"), "groups": sorted(claims.get("groups") or [])}
        else:
            self.send_response(401); self.end_headers(); return
        raw = json.dumps(out).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(raw)

    def log_message(self, *args):
        pass


ThreadingHTTPServer(("", 8000), Handler).serve_forever()
