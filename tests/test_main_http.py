"""Unit test server HTTP mode pengujian (app.main.build_server)."""
import json
import threading
import urllib.request

import pytest

from app.bridge import Bridge
from app.main import build_server


@pytest.fixture
def server_url(fake_tools, fake_output, tmp_path, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    Bridge._dl_active = False
    bridge = Bridge(http_mode=True)
    srv = build_server(0, bridge)          # port 0 = pilih port bebas
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{port}"
    srv.shutdown()


def get_raw(url):
    with urllib.request.urlopen(url) as r:
        return r.status, r.read()


def get(url):
    code, body = get_raw(url)
    return code, json.loads(body.decode("utf-8"))


def post(url, payload):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def test_get_index(server_url):
    code, body = get_raw(server_url + "/")
    assert code == 200
    assert "WaifuUpscaler" in body.decode("utf-8")


def test_get_statis_js_css(server_url):
    code_js, _ = get_raw(server_url + "/app.js")
    code_css, _ = get_raw(server_url + "/style.css")
    assert code_js == 200 and code_css == 200


def test_get_404(server_url):
    try:
        get_raw(server_url + "/tidak_ada.txt")
        assert False, "harusnya 404"
    except urllib.error.HTTPError as e:
        assert e.code == 404


def test_post_initial_state(server_url):
    code, data = post(server_url + "/api/get_initial_state", {"args": []})
    assert code == 200
    assert data["app_name"] == "WaifuUpscaler"


def test_post_method_tidak_ada(server_url):
    code, data = post(server_url + "/api/tidak_ada_method", {"args": []})
    assert code == 404


def test_post_method_private_ditolak(server_url):
    code, data = post(server_url + "/api/_worker", {"args": []})
    assert code == 404


def test_post_argumen_salah_400(server_url):
    code, data = post(server_url + "/api/set_checked", {"args": ["cuma-satu"]})
    assert code == 400


def test_api_events(server_url):
    code, data = post(server_url + "/api/list_items", {"args": []})
    assert code == 200 and "items" in data
    code, ev = get(server_url + "/api/events?since=0")
    assert code == 200 and isinstance(ev.get("events"), list)
    seq_terakhir = max((e["seq"] for e in ev["events"]), default=0)
    code, ev2 = get(server_url + f"/api/events?since={seq_terakhir}")
    assert all(e["seq"] > seq_terakhir for e in ev2["events"])


def test_open_path_via_http(server_url, sample_images, monkeypatch):
    import app.bridge as bridge_mod
    monkeypatch.setattr(bridge_mod.os, "startfile", lambda p: None)
    code, r = post(server_url + "/api/open_path",
                   {"args": [str(sample_images / "a.png")]})
    assert code == 200 and r == {"ok": True}


def test_full_flow_via_http(server_url, sample_images):
    """Alur lengkap via HTTP: add → list → check → clear."""
    code, r = post(server_url + "/api/add_paths",
                   {"args": [[str(sample_images / "a.png")]], "kwargs": {"subfolders": True}})
    assert code == 200 and r["added"] == 1
    _, r = post(server_url + "/api/list_items", {"args": []})
    assert len(r["items"]) == 1
    _, r = post(server_url + "/api/set_checked",
                {"args": [str(sample_images / "a.png"), True]})
    assert r["ok"]
    _, r = post(server_url + "/api/clear_list", {"args": []})
    assert r["ok"]
    _, r = post(server_url + "/api/list_items", {"args": []})
    assert r["items"] == []
