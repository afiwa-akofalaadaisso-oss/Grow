"""Application Desktop Windows privée AUTOENGINE Fiscal Interne (.exe)."""
import base64
import ctypes
from ctypes import wintypes
import http.server
import json
import os
import secrets
import socket
import sys
import tempfile
import threading
import urllib.parse
import httpx
import webview

_LOCAL_SESSION_TOKEN = secrets.token_urlsafe(24)
_BOOT_NONCE = secrets.token_urlsafe(24)
_BOOT_CONSUMED = False
_BOOT_LOCK = threading.Lock()
_ALLOWED_PROXY_PREFIXES = (
    "/api/admin/dossier-fiscal",
    "/api/admin/fiscal-dossiers",
    "/api/admin/referentiel",
    "/api/admin/courriers",
    "/api/audit-comptable",
)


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
    raw_path_only = urllib.parse.urlsplit(str(raw_path or "")).path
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
    cfg_dir = os.path.join(appdata, "AUTOENGINE_Fiscal")
    os.makedirs(cfg_dir, exist_ok=True)
    return os.path.join(cfg_dir, "config.json")


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_encrypt_str(plain: str) -> str:
    raw = str(plain or "").encode("utf-8")
    if not raw:
        return ""
    if os.name != "nt":
        raise RuntimeError("DPAPI disponible uniquement sous Windows.")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(raw, len(raw))
    blob_in = _DATA_BLOB(len(raw), buf)
    blob_out = _DATA_BLOB()
    # dwFlags=0 => portee CurrentUser uniquement
    if not crypt32.CryptProtectData(ctypes.byref(blob_in), "AUTOENGINE_Fiscal", None, None, None, 0, ctypes.byref(blob_out)):
        raise OSError("Echec chiffrement DPAPI.")
    try:
        enc = ctypes.string_at(blob_out.pbData, blob_out.cbData)
        return base64.b64encode(enc).decode("ascii")
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _dpapi_decrypt_str(b64_cipher: str) -> str:
    enc = base64.b64decode(str(b64_cipher or "").encode("ascii"))
    if not enc:
        return ""
    if os.name != "nt":
        raise RuntimeError("DPAPI disponible uniquement sous Windows.")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(enc, len(enc))
    blob_in = _DATA_BLOB(len(enc), buf)
    blob_out = _DATA_BLOB()
    if not crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
        raise OSError("Echec dechiffrement DPAPI.")
    try:
        dec = ctypes.string_at(blob_out.pbData, blob_out.cbData)
        return dec.decode("utf-8")
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _load_config() -> dict:
    p = _config_path()
    default_srv = "https://grow-2epo.onrender.com"
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return {"server_url": default_srv, "creator_key": ""}
            srv = str(data.get("server_url") or default_srv).strip() or default_srv
            enc_k = str(data.get("creator_key_dpapi") or "").strip()
            if enc_k:
                try:
                    return {"server_url": srv, "creator_key": _dpapi_decrypt_str(enc_k)}
                except Exception:
                    # Echec de dechiffrement : ne jamais ecraser le fichier, redemander la saisie
                    return {"server_url": srv, "creator_key": ""}
            legacy_k = str(data.get("creator_key") or "").strip()
            if legacy_k:
                _save_config({"server_url": srv, "creator_key": legacy_k})
                return {"server_url": srv, "creator_key": legacy_k}
            return {"server_url": srv, "creator_key": ""}
        except Exception:
            pass
    return {"server_url": default_srv, "creator_key": ""}


def _save_config(cfg: dict) -> None:
    p = _config_path()
    cfg_dir = os.path.dirname(p)
    srv = str(cfg.get("server_url") or "https://grow-2epo.onrender.com").strip()
    plain_k = str(cfg.get("creator_key") or "").strip()
    enc_k = _dpapi_encrypt_str(plain_k) if plain_k else ""
    out_obj = {"server_url": srv, "creator_key_dpapi": enc_k}

    fd, tmp_path = tempfile.mkstemp(prefix=".cfg_", suffix=".tmp", dir=cfg_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(out_obj, f, ensure_ascii=False, indent=2)
        # Relire, dechiffrer et comparer avant de remplacer l'ancien fichier
        with open(tmp_path, "r", encoding="utf-8") as f_chk:
            chk = json.load(f_chk)
        if plain_k and _dpapi_decrypt_str(chk.get("creator_key_dpapi") or "") != plain_k:
            raise RuntimeError("Verification DPAPI post-ecriture echouee.")
        os.replace(tmp_path, p)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        raise


_SETUP_HTML = """<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8"><title>AUTOENGINE Fiscal • Connexion</title>
<style>
body{font-family:system-ui,-apple-system,sans-serif;background:#f8fafc;color:#110f10;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0}
.card{background:#ffffff;border:1px solid #e5e7eb;border-radius:20px;padding:30px;width:400px;max-width:92%;box-shadow:0 20px 50px rgba(17,15,16,.08)}
h2{margin:0 0 6px;font-size:20px;color:#110f10}p{margin:0 0 18px;font-size:12px;color:#5f5b5d}
label{display:block;font-size:11px;font-weight:700;color:#44403c;margin-bottom:5px;text-transform:uppercase}
input{width:100%;padding:11px 12px;border-radius:10px;border:1px solid #e5e7eb;background:#f8fafc;color:#110f10;margin-bottom:14px;box-sizing:border-box;font-size:13px;font-weight:600}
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

    def _send_bytes(self, code: int, body: bytes, ctype: str, extra_headers: dict = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _is_local_origin_allowed(self, require_session: bool = False) -> bool:
        srv_port = self.server.server_address[1]
        expected_hosts = {f"127.0.0.1:{srv_port}", f"localhost:{srv_port}"}
        host_hdr = (self.headers.get("Host") or "").strip().lower()
        if host_hdr not in expected_hosts:
            return False
        sec_fetch = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if sec_fetch == "cross-site":
            return False
        origin = (self.headers.get("Origin") or "").strip().lower()
        if origin:
            if origin not in {f"http://127.0.0.1:{srv_port}", f"http://localhost:{srv_port}"}:
                return False
        if require_session:
            cookie_hdr = self.headers.get("Cookie") or ""
            tok_ok = False
            for part in cookie_hdr.split(";"):
                k, _, v = part.strip().partition("=")
                if k == "ae_local_session" and secrets.compare_digest(v.strip(), _LOCAL_SESSION_TOKEN):
                    tok_ok = True
                    break
            if not tok_ok:
                return False
        return True

    def do_GET(self):
        if not self._is_local_origin_allowed(require_session=False):
            self._send_bytes(403, b'{"detail":"Forbidden"}', "application/json")
            return
        cfg = _load_config()
        parsed_req = urllib.parse.urlsplit(self.path)
        if parsed_req.path == "/__reset_config":
            if not self._is_local_origin_allowed(require_session=True):
                self._send_bytes(403, b'{"detail":"Session locale requise"}', "application/json")
                return
            cfg["creator_key"] = ""
            _save_config(cfg)
            self.send_response(302)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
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
                        self._send_bytes(403, b'{"detail":"Jeton d\'amorcage invalide ou deja consomme"}', "application/json")
                        return
                    _BOOT_CONSUMED = True
                extra_hdrs["Set-Cookie"] = f"ae_local_session={_LOCAL_SESSION_TOKEN}; Path=/; HttpOnly; SameSite=Strict"

            if not cfg.get("creator_key"):
                html = _SETUP_HTML.replace("__SERVER_URL__", cfg.get("server_url") or "https://grow-2epo.onrender.com")
                self._send_bytes(200, html.encode("utf-8"), "text/html; charset=utf-8", extra_hdrs)
                return
            tpl = _resource_path(os.path.join("chat_grow", "templates", "fiscal_interne.html"))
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
            key = str(data.get("creator_key") or "").strip()
            try:
                r = httpx.get(f"{srv}/api/admin/dossier-fiscal", headers={"X-Creator-Key": key}, timeout=15.0, follow_redirects=False)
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
        if not _is_allowed_proxy_path(self.path):
            self._send_bytes(403, b'{"detail":"Chemin non autorise par le proxy fiscal."}', "application/json")
            return
        cfg = _load_config()
        srv = (cfg.get("server_url") or "https://grow-2epo.onrender.com").rstrip("/")
        if not _is_valid_server_url(srv):
            self._send_bytes(400, b'{"detail":"URL serveur non securisee."}', "application/json")
            return
        key = cfg.get("creator_key") or ""
        target = f"{srv}{self.path}"
        ln = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(ln) if ln > 0 else None
        fwd_headers = {"X-Creator-Key": key}
        if self.headers.get("Content-Type"):
            fwd_headers["Content-Type"] = self.headers["Content-Type"]
        try:
            r = httpx.request(method, target, content=body, headers=fwd_headers, timeout=90.0, follow_redirects=False)
            ctype = r.headers.get("content-type", "application/octet-stream")
            self._send_bytes(r.status_code, r.content, ctype)
        except Exception as exc:
            err = json.dumps({"status": "error", "message": str(exc)}).encode("utf-8")
            self._send_bytes(502, err, "application/json")


def _find_free_port(preferred: int = 18765) -> int:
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
    cache_dir = os.path.join(appdata, "AUTOENGINE_Fiscal", "webview_cache")
    os.makedirs(cache_dir, exist_ok=True)
    return cache_dir


def main():
    port = _find_free_port()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), _FiscalProxyHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    webview.create_window(
        "AUTOENGINE • Logiciel Fiscal Interne (DGID / SENTAX / SEN-ETAFI)",
        f"http://127.0.0.1:{port}/?boot={_BOOT_NONCE}",
        width=1280,
        height=840,
        min_size=(960, 640),
    )
    webview.start(debug=False, private_mode=False, storage_path=_webview_storage_path())


if __name__ == "__main__":
    main()
