"""Entry point WaifuUpscaler v2 — UI HTML di jendela native (pywebview).

Jalankan dengan: python -m app.main            (desktop, WebView2)
                  python -m app.main --serve   (mode HTTP untuk pengujian UI
                                                di browser — bukan mode rilis)
"""
from __future__ import annotations

import argparse
import ctypes
import sys
import threading
from pathlib import Path

UI_DIR = Path(__file__).resolve().parent / "ui"
HTTP_PORT = 8791


def _set_app_user_model_id() -> None:
    """Windows: identitas taskbar sendiri agar ikon aplikasi dipakai."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("WaifuUpscaler.App")
    except Exception:
        pass


def run_desktop() -> None:
    import webview

    from . import APP_NAME, APP_VERSION
    from .bridge import Bridge
    from .config import ICON_ICO, OUTPUT_DIR

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    bridge = Bridge(http_mode=False)

    window = webview.create_window(
        f"{APP_NAME} v{APP_VERSION} — Upscale Gambar Anime & Foto",
        url=str(UI_DIR / "index.html"),
        js_api=bridge,
        width=int(bridge.cfg.get("window_w", 1150)),
        height=int(bridge.cfg.get("window_h", 820)),
        min_size=(760, 520),
        background_color="#0b0d16",
        # Selalu buka maximized: geometry tersimpan kadang menempatkan jendela
        # di luar layar. width/height tetap dipakai sebagai ukuran restore-down.
        maximized=True,
    )
    bridge._window = window

    def _on_closed():
        try:
            bridge.cfg["window_w"] = window.width
            bridge.cfg["window_h"] = window.height
            from .config import save_config
            save_config(bridge.cfg)
        except Exception:
            pass

    window.events.closed += _on_closed

    def _dnd_watch():
        """Registrasi handler drop DOM di sisi Python.

        pywebview 6 memperkaya event drop dengan path file asli lewat
        e['dataTransfer']['files'][i]['pywebviewFullPath'] (key 'domTransfer'
        pada contoh dokumen lama TIDAK ADA lagi di 6.x). dragover ditahan di
        level document agar seluruh jendela jadi target drop sah dan WebView2
        tidak bernavigasi ke file yang di-drop (pola resmi: DOMEventHandler
        dengan prevent_default)."""
        from webview.dom import DOMEventHandler
        import time as _t
        while True:
            try:
                # HANYA drop yang didengar di sini (satu event per drop).
                # dragover TIDAK didengar dari Python: event itu menyala
                # terus-menerus selama hover dan tiap pemanggilan menyendam
                # pesan ke antrean WebView2 — pesan drop jadi antre di
                # belakangnya (delay drop). Penahanan dragover dilakukan JS
                # murni di app.js (nol lalu lintas ke Python). Debounce
                # bawaan pywebview 6.2.1 juga cacat — timer-nya dibuat ulang
                # per event sehingga tidak pernah menggabungkan.
                window.dom.document.events.drop += DOMEventHandler(
                    _on_drop, prevent_default=True, stop_propagation=True)
                break
            except Exception:
                _t.sleep(0.5)

    def _on_drop(e):
        try:
            dt = e.get("dataTransfer") or e.get("domTransfer") or {}
            paths = [f["pywebviewFullPath"] for f in (dt.get("files") or [])
                     if isinstance(f, dict) and f.get("pywebviewFullPath")]
            if paths:
                # subfolders=None → add_paths memakai cfg['subfolders'] (checkbox UI)
                bridge.add_paths(paths)
        except Exception:
            pass

    threading.Thread(target=_dnd_watch, daemon=True).start()
    # Ikon jendela/taskbar: pywebview 6 HANYA membaca ikon dari argumen ini.
    # Tanpa ini ia mengekstrak ikon dari executable yang berjalan
    # (ExtractIconW(sys.executable)) = ikon Python (lihat platforms/winforms.py).
    webview.start(icon=str(ICON_ICO) if ICON_ICO.is_file() else None)
    _on_closed()


def build_server(port: int, bridge):
    """Bangun ThreadingHTTPServer untuk mode pengujian (dipisah agar bisa diuji)."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import json
    import urllib.parse

    MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8", ".png": "image/png", ".ico": "image/x-icon",
            ".svg": "image/svg+xml"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # hening — jangan banjiri output pengujian
            pass

        def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/api/events":
                q = urllib.parse.parse_qs(parsed.query)
                since = int((q.get("since") or ["0"])[0])
                data = bridge.drain_events(since)
                self._send(200, json.dumps(data).encode("utf-8"))
                return
            rel = parsed.path.lstrip("/") or "index.html"
            f = UI_DIR / rel
            if f.is_file():
                body = f.read_bytes()
                if rel == "index.html":
                    # Tandai halaman sebagai mode --serve agar app.js memakai
                    # transport fetch, bukan pywebview.api (lihat app.js adapter).
                    body = body.replace(
                        b"<head>",
                        b"<head><script>window.__SERVE_HTTP__=true</script>", 1)
                self._send(200, body, MIME.get(f.suffix, "application/octet-stream"))
            else:
                self._send(404, b'{"error": "not found"}')

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            if not parsed.path.startswith("/api/"):
                self._send(404, b'{"error": "not found"}')
                return
            method = parsed.path[len("/api/"):]
            try:
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
            except Exception:
                payload = {}
            fn = getattr(bridge, method, None)
            if fn is None or method.startswith("_") or not callable(fn):
                self._send(404, json.dumps({"error": f"Method tidak ada: {method}"}).encode("utf-8"))
                return
            args = payload.get("args", [])
            kwargs = payload.get("kwargs") or {}
            try:
                result = fn(*args, **kwargs)
            except TypeError as e:
                self._send(400, json.dumps({"error": f"Argumen salah: {e}"}).encode("utf-8"))
                return
            self._send(200, json.dumps(result, default=str).encode("utf-8"))

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def run_serve(port: int = HTTP_PORT) -> None:
    """Server HTTP kecil (stdlib) untuk menjalankan UI di browser pengujian.

    Endpoint:
      GET  /            -> app/ui/index.html (dan file statis ui/)
      POST /api/<method> -> Bridge.<method>(args JSON) -> hasil JSON
      GET  /api/events?since=N -> event yang terakumulasi (polling)
    """
    from .bridge import Bridge
    from .config import OUTPUT_DIR

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    bridge = Bridge(http_mode=True)
    server = build_server(port, bridge)
    print(f"WaifuUpscaler mode pengujian: http://127.0.0.1:{server.server_address[1]}  (Ctrl+C untuk berhenti)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


def main() -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    _set_app_user_model_id()

    ap = argparse.ArgumentParser()
    ap.add_argument("--serve", action="store_true", help="mode HTTP untuk pengujian UI di browser")
    ap.add_argument("--port", type=int, default=HTTP_PORT)
    args = ap.parse_args()

    if args.serve:
        run_serve(args.port)
    else:
        run_desktop()


if __name__ == "__main__":
    main()
