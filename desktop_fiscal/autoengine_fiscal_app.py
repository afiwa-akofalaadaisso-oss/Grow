"""Application Desktop Windows privée AUTOENGINE Fiscal Interne (.exe)."""
import http.server
import json
import os
import socket
import sys
import threading
import urllib.parse
import httpx
import webview


def _resource_path(rel_path: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, rel_path)


def _config_path() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    cfg_dir = os.path.join(appdata, "AUTOENGINE_Fiscal")
    os.makedirs(cfg_dir, exist_ok=True)
    return os.path.join(cfg_dir, "config.json")


def _load_config() -> dict:
    p = _config_path()
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"server_url": "https://grow-2epo.onrender.com", "creator_key": ""}


def _save_config(cfg: dict) -> None:
    with open(_config_path(), "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


_SETUP_HTML = """<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8"><title>AUTOENGINE Fiscal • Connexion</title>
<style>
body{font-family:system-ui,-apple-system,sans-serif;background:#faf8f5;color:#110f10;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0}
.card{background:#ffffff;border:1px solid #e5e7eb;border-radius:20px;padding:30px;width:400px;max-width:92%;box-shadow:0 20px 50px rgba(17,15,16,.08)}
h2{margin:0 0 6px;font-size:20px;color:#110f10}p{margin:0 0 18px;font-size:12px;color:#5f5b5d}
label{display:block;font-size:11px;font-weight:700;color:#44403c;margin-bottom:5px;text-transform:uppercase}
input{width:100%;padding:11px 12px;border-radius:10px;border:1px solid #e5e7eb;background:#faf8f5;color:#110f10;margin-bottom:14px;box-sizing:border-box;font-size:13px;font-weight:600}
button{width:100%;padding:12px;border-radius:10px;border:none;background:#c2410c;color:#fff;font-weight:800;font-size:13px;cursor:pointer}
button:hover{background:#9a3412}.err{color:#b91c1c;font-size:12px;margin-top:10px;display:none}
</style></head>
<body><div class="card">
<h2>AUTOENGINE Fiscal Interne</h2>
<p>Logiciel bureau privé • Préparation DGID (CGU / SMT / SENTAX / SEN-ETAFI)</p>
<form id="f">
<label>Serveur Growth</label>
<input id="srv" type="url" value="__SERVER_URL__" required>
<label>Clé d'accès Créateur</label>
<input id="key" type="password" placeholder="Votre CREATOR_SECURITY_KEY" required autofocus>
<button type="submit">Ouvrir le logiciel fiscal</button>
<div id="err" class="err"></div>
</form></div>
<script>
document.getElementById('f').onsubmit = async (e) => {
  e.preventDefault();
  const err = document.getElementById('err');
  err.style.display = 'none';
  const r = await fetch('/__desktop_setup', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({server_url: document.getElementById('srv').value, creator_key: document.getElementById('key').value})
  });
  const d = await r.json();
  if (r.ok && d.status === 'ok') { window.location.href = '/'; }
  else { err.textContent = d.message || 'Clé refusée par le serveur.'; err.style.display = 'block'; }
};
</script></body></html>"""


class _FiscalProxyHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        return

    def _send_bytes(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        cfg = _load_config()
        if self.path == "/__reset_config":
            cfg["creator_key"] = ""
            _save_config(cfg)
            self.send_response(302)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if self.path in ("/", "/index.html"):
            if not cfg.get("creator_key"):
                html = _SETUP_HTML.replace("__SERVER_URL__", cfg.get("server_url") or "https://grow-2epo.onrender.com")
                self._send_bytes(200, html.encode("utf-8"), "text/html; charset=utf-8")
                return
            tpl = _resource_path(os.path.join("chat_grow", "templates", "fiscal_interne.html"))
            with open(tpl, "r", encoding="utf-8") as f:
                content = f.read().replace(
                    '<button type="button" onclick="exporterJson()"',
                    '<a href="/__reset_config" class="px-3 py-2 rounded-xl bg-white/15 text-white text-xs font-bold no-underline">Changer clé</a> <button type="button" onclick="exporterJson()"',
                )
            self._send_bytes(200, content.encode("utf-8"), "text/html; charset=utf-8")
            return

        self._proxy_request("GET")

    def do_POST(self):
        if self.path == "/__desktop_setup":
            ln = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(ln) if ln > 0 else b"{}"
            data = json.loads(raw.decode("utf-8"))
            srv = str(data.get("server_url") or "https://grow-2epo.onrender.com").strip().rstrip("/")
            key = str(data.get("creator_key") or "").strip()
            try:
                r = httpx.get(f"{srv}/api/admin/dossier-fiscal", headers={"X-Creator-Key": key}, timeout=15.0)
                if r.status_code == 200:
                    _save_config({"server_url": srv, "creator_key": key})
                    self._send_bytes(200, b'{"status":"ok"}', "application/json")
                    return
                self._send_bytes(403, b'{"status":"error","message":"Cl\\u00e9 cr\\u00e9ateur invalide."}', "application/json")
            except Exception as exc:
                msg = json.dumps({"status": "error", "message": f"Serveur inaccessible : {exc}"}).encode("utf-8")
                self._send_bytes(502, msg, "application/json")
            return

        self._proxy_request("POST")

    def _proxy_request(self, method: str):
        cfg = _load_config()
        srv = (cfg.get("server_url") or "https://grow-2epo.onrender.com").rstrip("/")
        key = cfg.get("creator_key") or ""
        target = f"{srv}{self.path}"
        ln = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(ln) if ln > 0 else None
        fwd_headers = {"X-Creator-Key": key}
        if self.headers.get("Content-Type"):
            fwd_headers["Content-Type"] = self.headers["Content-Type"]
        try:
            r = httpx.request(method, target, content=body, headers=fwd_headers, timeout=30.0)
            ctype = r.headers.get("content-type", "application/octet-stream")
            self._send_bytes(r.status_code, r.content, ctype)
        except Exception as exc:
            err = json.dumps({"status": "error", "message": str(exc)}).encode("utf-8")
            self._send_bytes(502, err, "application/json")


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main():
    port = _find_free_port()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), _FiscalProxyHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    webview.create_window(
        "AUTOENGINE • Logiciel Fiscal Interne (DGID / SENTAX / SEN-ETAFI)",
        f"http://127.0.0.1:{port}/",
        width=1280,
        height=840,
        min_size=(960, 640),
    )
    webview.start()


if __name__ == "__main__":
    main()
