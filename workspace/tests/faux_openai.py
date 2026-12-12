#!/usr/bin/env python3
# Faux serveur compatible OpenAI (chat/completions) pour la section 12 de verify.sh (chantier
# « modal-ia », I6) : prouve, sans Modal ni réseau, que Mistral Vibe configuré par l'environnement
# (VIBE_PROVIDERS…, comme le fait l'espace) appelle `<api_base>/chat/completions` avec
# `Authorization: Bearer <key_id>.<key_secret>` et le modèle remis. Écoute sur 127.0.0.1:9999 ;
# note chaque requête dans /tmp/vu.log (chemin, en-tête Authorization, modèle) — fichier de
# l'essai, dans le conteneur jetable. Répond « pong ».
import http.server, json, sys
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        n = int(self.headers.get('content-length') or 0); body = json.loads(self.rfile.read(n) or b'{}')
        with open('/tmp/vu.log', 'a') as f:
            f.write(json.dumps({"path": self.path, "auth": self.headers.get('authorization'), "model": body.get("model"), "stream": body.get("stream")}) + "\n")
        if body.get("stream"):
            self.send_response(200); self.send_header('content-type', 'text/event-stream'); self.end_headers()
            for ch in [{"choices":[{"index":0,"delta":{"role":"assistant","content":"pong"}}]},
                       {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":1,"completion_tokens":1,"total_tokens":2}}]:
                self.wfile.write(b"data: " + json.dumps({"id":"x","object":"chat.completion.chunk","model":"m",**ch}).encode() + b"\n\n")
            self.wfile.write(b"data: [DONE]\n\n")
        else:
            out = json.dumps({"id":"x","object":"chat.completion","model":"m","choices":[{"index":0,"message":{"role":"assistant","content":"pong"},"finish_reason":"stop"}],"usage":{"prompt_tokens":1,"completion_tokens":1,"total_tokens":2}}).encode()
            self.send_response(200); self.send_header('content-type','application/json'); self.send_header('content-length', str(len(out))); self.end_headers(); self.wfile.write(out)
    def do_GET(self):
        with open('/tmp/vu.log', 'a') as f: f.write(json.dumps({"get": self.path, "auth": self.headers.get('authorization')}) + "\n")
        self.send_response(404); self.end_headers()
http.server.HTTPServer(('127.0.0.1', 9999), H).serve_forever()
