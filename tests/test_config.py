"""Unit test app.config — positif & negatif."""
import json

from app.config import DEFAULTS, load_config, save_config


def test_defaults_bila_file_tidak_ada(tmp_path, monkeypatch):
    monkeypatch.setattr("app.config.CONFIG_PATH", tmp_path / "tidak_ada.json")
    cfg = load_config()
    assert cfg["engine"] == DEFAULTS["engine"]
    assert cfg["scale"] == 2
    assert cfg["format"] == "png"


def test_baca_nilai_tersimpan(tmp_path, monkeypatch):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"scale": 3, "suffix": "_coba", "bukan_key": "x"}), encoding="utf-8")
    monkeypatch.setattr("app.config.CONFIG_PATH", p)
    cfg = load_config()
    assert cfg["scale"] == 3
    assert cfg["suffix"] == "_coba"
    assert "bukan_key" not in cfg          # negatif: key asing diabaikan


def test_roundtrip_save_load(tmp_path, monkeypatch):
    monkeypatch.setattr("app.config.CONFIG_PATH", tmp_path / "config.json")
    cfg = load_config()
    cfg["quality"] = 77
    cfg["suffix"] = "_x"
    save_config(cfg)
    cfg2 = load_config()
    assert cfg2["quality"] == 77
    assert cfg2["suffix"] == "_x"


def test_file_rusak_fallback_default(tmp_path, monkeypatch):
    p = tmp_path / "config.json"
    p.write_text("{ ini bukan json", encoding="utf-8")
    monkeypatch.setattr("app.config.CONFIG_PATH", p)
    cfg = load_config()
    assert cfg["scale"] == 2   # fallback default, tidak crash


def test_save_tidak_ikut_key_asing(tmp_path, monkeypatch):
    monkeypatch.setattr("app.config.CONFIG_PATH", tmp_path / "config.json")
    cfg = load_config()
    cfg["key_palsu"] = 123
    save_config(cfg)
    saved = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert "key_palsu" not in saved


def test_migrasi_tta_boolean_lama(tmp_path, monkeypatch):
    # config lama: "tta": true/false (bool) → dinormalisasi ke 4/0
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"tta": True}), encoding="utf-8")
    monkeypatch.setattr("app.config.CONFIG_PATH", p)
    assert load_config()["tta"] == 4
    p.write_text(json.dumps({"tta": False}), encoding="utf-8")
    assert load_config()["tta"] == 0
    # config baru: int tidak diubah
    p.write_text(json.dumps({"tta": 2}), encoding="utf-8")
    assert load_config()["tta"] == 2


def test_alpha_process_default_dan_persist(tmp_path, monkeypatch):
    monkeypatch.setattr("app.config.CONFIG_PATH", tmp_path / "config.json")
    assert load_config()["alpha_process"] == "auto"   # default
    cfg = load_config()
    cfg["alpha_process"] = "disable"
    save_config(cfg)
    assert load_config()["alpha_process"] == "disable"


def test_gpu_throttle_ms_default_dan_persist(tmp_path, monkeypatch):
    # GPU hemat: default 30 ms (ala web unlimited.waifu2x.net), tersimpan ikut ter-load
    monkeypatch.setattr("app.config.CONFIG_PATH", tmp_path / "config.json")
    assert load_config()["gpu_throttle_ms"] == 30
    cfg = load_config()
    cfg["gpu_throttle_ms"] = 0
    save_config(cfg)
    assert load_config()["gpu_throttle_ms"] == 0
