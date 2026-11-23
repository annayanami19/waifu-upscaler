"""Fixture bersama untuk seluruh unit test WaifuUpscaler.

Semua test berjalan terisolasi: folder tools/ dan output dipalsukan ke
directory sementara berisi file model ncnn PALSU (nama file mengikuti
kontrak engine), jadi scan/validasi/eksekusi bisa diuji tanpa engine asli.
"""
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

# Arahkan konstanta path ke temp SEBELUM modul aplikasi diimpor.
FAKE_ROOT = Path(os.environ.get("WU_TEST_ROOT", "")) if os.environ.get("WU_TEST_ROOT") else None


def make_model_dir(tools: Path, engine_key: str, model_id: str, files: list) -> Path:
    """Buat folder model palsu dengan pasangan .param/.bin."""
    if engine_key == "realesrgan":
        d = tools / "realesrgan-ncnn-vulkan-20220424-windows" / "models"
    else:
        d = tools / f"{engine_key}-ncnn-vulkan" / model_id
    d.mkdir(parents=True, exist_ok=True)
    for name in files:
        (d / (name + ".param")).write_bytes(b"param")
        (d / (name + ".bin")).write_bytes(b"bin")
    return d


@pytest.fixture
def fake_tools(tmp_path, monkeypatch):
    """Ganti TOOLS_DIR & MODELS_DIR modul engines/downloader ke temp."""
    tools = tmp_path / "tools"
    tools.mkdir()
    from app import engines, downloader
    monkeypatch.setattr(engines, "TOOLS_DIR", tools)
    monkeypatch.setattr(downloader, "TOOLS_DIR", tools)
    monkeypatch.setattr(downloader, "MODELS_DIR", tools / "models")
    monkeypatch.setattr(downloader, "LOCAL_MIRROR", tmp_path / "mirror")
    engines.invalidate_exe_cache()
    yield tools
    engines.invalidate_exe_cache()


@pytest.fixture
def fake_output(tmp_path, monkeypatch):
    from app import bridge as bridge_mod
    from app import config
    out = tmp_path / "output"
    out.mkdir()
    # patch semua binding OUTPUT_DIR yang dipakai modul aplikasi
    monkeypatch.setattr(config, "OUTPUT_DIR", out)
    monkeypatch.setattr(bridge_mod, "OUTPUT_DIR", out)
    return out


@pytest.fixture
def bridge(fake_tools, fake_output, tmp_path, monkeypatch):
    """Bridge mode HTTP (tanpa pywebview) dengan path terisolasi."""
    from app import config
    from app.bridge import Bridge
    # config.json asli tidak boleh tersentuh test
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    Bridge._dl_active = False
    return Bridge(http_mode=True)


@pytest.fixture
def sample_images(tmp_path):
    """Gambar valid PNG kecil + file rusak + non-gambar."""
    from PIL import Image
    d = tmp_path / "imgs"
    d.mkdir()
    Image.new("RGB", (60, 40), (200, 40, 120)).save(d / "a.png")
    Image.new("RGB", (40, 40), (40, 200, 120)).save(d / "b.jpg")
    (d / "broken.png").write_bytes(b"BUKAN PNG")
    (d / "notimg.txt").write_text("halo")
    return d
