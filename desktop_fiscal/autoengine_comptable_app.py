"""Application Desktop Windows privée AUTOENGINE Supervision Comptable (.exe)."""
import base64
import ctypes
from ctypes import wintypes
import http.server
import json
import os
import secrets
import socket
import sys
import threading
import urllib.parse
import httpx
import webview

_LOCAL_SESSION_TOKEN = secrets.token_urlsafe(24)
_BOOT_NONCE = secrets.token_urlsafe(24)
_BOOT_CONSUMED = False
_BOOT_LOCK = threading.Lock()
_ALLOWED_PROXY_PREFIXES = ("/api/audit-comptable",)


def _is_valid_server_url(raw_url: str) -> bool:
    try:
        p = urllib.parse.urlparse(str(raw_url or "").strip())
    except Exception:
        return False
    if not p.netloc:
        return False
    host = (p.hostname or "").lower()
    if p.scheme == "https":
        return True
    if p.scheme == "http" and host in ("127.0.0.1", "localhost"):
        return True
    return False


def _is_allowed_proxy_path(raw_path: str) -> bool:
    raw_s = str(raw_path or "")
    parsed = urllib.parse.urlsplit(raw_s)
    if parsed.scheme or parsed.netloc or raw_s.startswith("//"):
        return False
    raw_path_only = parsed.path
    decoded = urllib.parse.unquote(raw_path_only)
    for p_chk in (raw_path_only, decoded):
        if not p_chk.startswith("/") or ".." in p_chk or "\\" in p_chk or "//" in p_chk or "@" in p_chk:
            return False
    return any(raw_path_only == pfx or raw_path_only.startswith(pfx + "/") for pfx in _ALLOWED_PROXY_PREFIXES)


def _resource_path(rel_path: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, rel_path)


def _config_path() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    cfg_dir = os.path.join(appdata, "AUTOENGINE_Comptable")
    os.makedirs(cfg_dir, exist_ok=True)
    return os.path.join(cfg_dir, "config.json")


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_encrypt_str(plain: str) -> str:
    raw = str(plain or "").encode("utf-8")
    if not raw or os.name != "nt":
        return ""
    buf = ctypes.create_string_buffer(raw, len(raw))
    blob_in = _DATA_BLOB(len(raw), buf)
    blob_out = _DATA_BLOB()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    if not crypt32.CryptProtectData(ctypes.byref(blob_in), "AUTOENGINE_Comptable", None, None, None, 0x01, ctypes.byref(blob_out)):
        raise OSError("CryptProtectData failed")
    try:
        enc = ctypes.string_at(blob_out.pbData, blob_out.cbData)
        return "dpapi:" + base64.b64encode(enc).decode("ascii")
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _dpapi_decrypt_str(token: str) -> str:
    s = str(token or "")
    if not s.startswith("dpapi:") or os.name != "nt":
        return s
    raw = base64.b64decode(s[6:].encode("ascii"))
    buf = ctypes.create_string_buffer(raw, len(raw))
    blob_in = _DATA_BLOB(len(raw), buf)
    blob_out = _DATA_BLOB()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    if not crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0x01, ctypes.byref(blob_out)):
        return ""
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData).decode("utf-8")
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _load_config() -> dict:
    p = _config_path()
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                enc_k = data.get("audit_key_dpapi")
                if enc_k:
                    data["audit_key"] = _dpapi_decrypt_str(enc_k)
                elif data.get("audit_key"):
                    _save_config(data)
                return data
        except Exception:
            return {"server_url": "https://grow-2epo.onrender.com", "audit_key": "", "_corrupt": True}
    return {"server_url": "https://grow-2epo.onrender.com", "audit_key": ""}


def _save_config(data: dict) -> None:
    p = _config_path()
    out = dict(data or {})
    plain_k = str(out.pop("audit_key", "") or "")
    if plain_k:
        out["audit_key_dpapi"] = _dpapi_encrypt_str(plain_k)
    else:
        out.pop("audit_key_dpapi", None)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)


_SETUP_HTML = """<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8"><title>Connexion AUTOENGINE Supervision Comptable</title>
<style>
  body { font-family: system-ui, -apple-system, sans-serif; background:#faf8f5; color:#110f10; display:flex; align-items:center; justify-content:center; height:100vh; margin:0; }
  .card { background:#fff; border:1px solid #e5e7eb; border-radius:18px; padding:28px; width:420px; box-shadow:0 12px 30px rgba(43,27,14,.08); }
  h1 { margin:0 0 6px; font-size:18px; color:#0f0f10; }
  p { margin:0 0 18px; font-size:12.5px; color:#5f5b5d; }
  label { display:block; font-size:11px; font-weight:700; text-transform:uppercase; color:#5f5b5d; margin:12px 0 4px; }
  input { width:100%; box-sizing:border-box; padding:10px 12px; border:1px solid #d6d3d1; border-radius:10px; font-size:13px; }
  button { margin-top:18px; width:100%; padding:12px; border:0; border-radius:10px; background:#eab308; color:#0f0f10; font-weight:700; font-size:13px; cursor:pointer; }
  .err { margin-top:10px; color:#b91c1c; font-size:12px; font-weight:600; display:none; }
</style></head><body>
<form class="card" onsubmit="saveSetup(event)">
  <h1>AUTOENGINE • Supervision Comptable</h1>
  <p>Poste de contrôle temps réel multi-entreprises. Saisissez votre clé d'accès comptable.</p>
  <label>URL du serveur GROWTH</label>
  <input id="srvUrl" type="url" value="__SERVER_URL__" required>
  <label>Clé d'accès Comptable (AUDIT_COMPTABLE_KEY)</label>
  <input id="audKey" type="password" placeholder="Clé secrète..." required>
  <button type="submit" id="btnSave">Connecter et chiffrer sur ce PC</button>
  <div id="errBox" class="err"></div>
</form>
<script>
async function saveSetup(ev){
  ev.preventDefault();
  const btn=document.getElementById('btnSave'), err=document.getElementById('errBox');
  err.style.display='none'; btn.disabled=true; btn.textContent='Vérification...';
  try{
    const r = await fetch('/__desktop_setup', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({ server_url: document.getElementById('srvUrl').value, audit_key: document.getElementById('audKey').value })
    });
    const d = await r.json();
    if(r.ok && d.status==='ok'){ window.location.href='/'; }
    else { err.textContent = d.message || 'Clé refusée.'; err.style.display='block'; }
  }catch(e){ err.textContent='Erreur de connexion.'; err.style.display='block'; }
  finally{ btn.disabled=false; btn.textContent='Connecter et chiffrer sur ce PC'; }
}
</script></body></html>"""


class _ComptableProxyHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def _is_local_origin_allowed(self, require_session: bool = True) -> bool:
        host_hdr = (self.headers.get("Host") or "").split(":")[0].lower()
        if host_hdr not in ("127.0.0.1", "localhost"):
            return False
        origin_hdr = self.headers.get("Origin") or ""
        if origin_hdr:
            p_orig = urllib.parse.urlparse(origin_hdr)
            if (p_orig.hostname or "").lower() not in ("127.0.0.1", "localhost"):
                return False
        if require_session:
            ck_hdr = self.headers.get("Cookie") or ""
            found = False
            for part in ck_hdr.split(";"):
                k, _, v = part.strip().partition("=")
                if k == "ae_comptable_session" and secrets.compare_digest(v, _LOCAL_SESSION_TOKEN):
                    found = True
                    break
            if not found:
                return False
        return True

    def _send_bytes(self, code: int, data: bytes, ctype: str, extra_headers: dict = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        cfg = _load_config()
        parsed_req = urllib.parse.urlsplit(self.path)
        if parsed_req.path == "/__reset_config":
            if not self._is_local_origin_allowed(require_session=True):
                self._send_bytes(403, b'{"detail":"Session locale requise"}', "application/json")
                return
            cfg["audit_key"] = ""
            _save_config(cfg)
            self.send_response(302)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if parsed_req.path in (
            "/static/wave_logo.png",
            "/static/orange_money_logo.png",
            "/static/mixx_yas_logo.png",
            "/static/banque_logo.jpg",
            "/static/especes_logo.jpg",
        ):
            if not self._is_local_origin_allowed(require_session=True):
                self._send_bytes(403, b'{"detail":"Session locale requise"}', "application/json")
                return
            fname = os.path.basename(parsed_req.path)
            fpath = _resource_path(os.path.join("chat_grow", "static", fname))
            if os.path.isfile(fpath):
                ctype = "image/png" if fname.endswith(".png") else "image/jpeg"
                with open(fpath, "rb") as f_img:
                    self._send_bytes(200, f_img.read(), ctype)
                return

        if parsed_req.path in ("/", "/index.html"):
            global _BOOT_CONSUMED
            has_sess = self._is_local_origin_allowed(require_session=True)
            extra_hdrs = {}
            if not has_sess:
                q_params = urllib.parse.parse_qs(parsed_req.query)
                boot_cand = (q_params.get("boot") or [""])[0]
                with _BOOT_LOCK:
                    if _BOOT_CONSUMED or not boot_cand or not secrets.compare_digest(boot_cand, _BOOT_NONCE):
                        self._send_bytes(403, b'{"detail":"Jeton invalide"}', "application/json")
                        return
                    _BOOT_CONSUMED = True
                extra_hdrs["Set-Cookie"] = f"ae_comptable_session={_LOCAL_SESSION_TOKEN}; Path=/; HttpOnly; SameSite=Strict"

            if not cfg.get("audit_key"):
                html = _SETUP_HTML.replace("__SERVER_URL__", cfg.get("server_url") or "https://grow-2epo.onrender.com")
                self._send_bytes(200, html.encode("utf-8"), "text/html; charset=utf-8", extra_hdrs)
                return
            tpl = _resource_path(os.path.join("chat_grow", "templates", "audit_comptable.html"))
            with open(tpl, "r", encoding="utf-8") as f:
                content = f.read()
            self._send_bytes(200, content.encode("utf-8"), "text/html; charset=utf-8", extra_hdrs)
            return

        if not self._is_local_origin_allowed(require_session=True):
            self._send_bytes(403, b'{"detail":"Session locale requise"}', "application/json")
            return
        self._proxy_request("GET")

    def do_POST(self):
        if not self._is_local_origin_allowed(require_session=True):
            self._send_bytes(403, b'{"detail":"Forbidden"}', "application/json")
            return
        if self.path == "/__desktop_setup":
            ln = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(ln) if ln > 0 else b"{}"
            data = json.loads(raw.decode("utf-8"))
            srv = str(data.get("server_url") or "https://grow-2epo.onrender.com").strip().rstrip("/")
            if not _is_valid_server_url(srv):
                self._send_bytes(400, b'{"status":"error","message":"URL serveur invalide (HTTPS requis)."}', "application/json")
                return
            key = str(data.get("audit_key") or "").strip()
            try:
                r = httpx.get(f"{srv}/api/audit-comptable/flux?limit=10", headers={"X-Audit-Key": key}, timeout=15.0, follow_redirects=False)
                if r.status_code == 200:
                    _save_config({"server_url": srv, "audit_key": key})
                    self._send_bytes(200, b'{"status":"ok"}', "application/json")
                    return
                self._send_bytes(403, b'{"status":"error","message":"Cl\\u00e9 comptable invalide."}', "application/json")
            except Exception as exc:
                msg = json.dumps({"status": "error", "message": f"Serveur inaccessible : {exc}"}).encode("utf-8")
                self._send_bytes(502, msg, "application/json")
            return

        self._proxy_request("POST")

    def _proxy_request(self, method: str):
        if not _is_allowed_proxy_path(self.path):
            self._send_bytes(403, b'{"detail":"Chemin non autorise par le proxy comptable."}', "application/json")
            return
        cfg = _load_config()
        srv = (cfg.get("server_url") or "https://grow-2epo.onrender.com").rstrip("/")
        if not _is_valid_server_url(srv):
            self._send_bytes(400, b'{"detail":"URL serveur non securisee."}', "application/json")
            return
        key = cfg.get("audit_key") or ""
        target = f"{srv}{self.path}"
        ln = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(ln) if ln > 0 else None
        fwd_headers = {"X-Audit-Key": key}
        if self.headers.get("Content-Type"):
            fwd_headers["Content-Type"] = self.headers["Content-Type"]
        try:
            r = httpx.request(method, target, content=body, headers=fwd_headers, timeout=30.0, follow_redirects=False)
            ctype = r.headers.get("content-type", "application/octet-stream")
            self._send_bytes(r.status_code, r.content, ctype)
        except Exception as exc:
            err = json.dumps({"status": "error", "message": str(exc)}).encode("utf-8")
            self._send_bytes(502, err, "application/json")


def _find_free_port(preferred: int = 18766) -> int:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", preferred))
            return preferred
    except OSError:
        pass
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _webview_storage_path() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    cache_dir = os.path.join(appdata, "AUTOENGINE_Comptable", "webview_cache")
    os.makedirs(cache_dir, exist_ok=True)
    return cache_dir


def main():
    port = _find_free_port()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), _ComptableProxyHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    webview.create_window(
        "GROWTH • Supervision Comptable Temps Réel",
        f"http://127.0.0.1:{port}/?boot={_BOOT_NONCE}",
        width=1320,
        height=860,
        min_size=(980, 640),
    )
    webview.start(debug=False, private_mode=False, storage_path=_webview_storage_path())


if __name__ == "__main__":
    main()
