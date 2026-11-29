"""Unit test app.bridge — antrean, state, unduhan, thumbnail (positif & negatif).

Pipeline proses diuji end-to-end dengan run_engine yang di-mock (menyalin
file input ke output), tanpa engine asli.
"""
import re
import shutil
import threading
import time
from pathlib import Path

import pytest

from app.bridge import Bridge


def wait_until(cond, timeout=5.0, step=0.05):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(step)
    return False


def run_queue_to_completion(bridge, cfg):
    r = bridge.start_queue(cfg)
    assert "error" not in r, r
    assert wait_until(lambda: not bridge.running), "worker tidak selesai dalam 5s"
    return r


# ═══════════════════════ state & antrean gambar ════════════════

def test_initial_state(bridge):
    st = bridge.get_initial_state()
    assert st["app_name"] == "WaifuUpscaler"
    assert st["app_version"] == "2.5.0"
    assert len(st["engines"]) == 4
    assert st["panduan"], "panduan kosong"
    cat = st["photo_catalog"]["items"]
    assert len(cat) == 2
    assert {m["id"] for m in cat} == {"upscayl-lite-4x", "upscayl-standard-4x"}


def test_add_paths_positif_negatif(bridge, sample_images):
    r = bridge.add_paths([str(sample_images / "a.png")], True)
    assert r["added"] == 1
    # folder: png+jpg+broken.png masuk, notimg.txt tidak
    r = bridge.add_paths([str(sample_images)], True)
    assert r["added"] == 2   # a.png sudah ada dari langkah pertama (dup diabaikan)
    r = bridge.add_paths(["Z:/tidak_ada/folder"], True)          # negatif: tidak ada
    assert r["added"] == 0
    r = bridge.add_paths([str(sample_images)], False)             # duplikat diabaikan
    assert r["added"] == 0


def test_list_items_fields(bridge, sample_images):
    bridge.add_paths([str(sample_images / "a.png")], True)
    items = bridge.list_items()["items"]
    it = items[0]
    for key in ("path", "name", "size", "status", "tone", "out", "checked"):
        assert key in it
    assert it["name"] == "a.png"
    assert it["status"] == "Menunggu"


def test_set_checked_positif_negatif(bridge, sample_images):
    p = str(sample_images / "a.png")
    bridge.add_paths([p], True)
    assert bridge.set_checked(p, True)["ok"]
    assert bridge.set_checked("Z:/tak/ada.png", True).get("error")   # negatif
    bridge.set_checked_many([p], False)
    assert bridge.list_items()["items"][0]["checked"] is False


def test_remove_lindungi_item_memproses(bridge, sample_images):
    p = str(sample_images / "a.png")
    bridge.add_paths([p], True)
    bridge.running = True
    bridge.items[p]["status"] = "Memproses"
    r = bridge.remove_paths([p])
    assert r == {"removed": 0, "skipped": 1}
    bridge.running = False
    r = bridge.remove_paths([p])
    assert r["removed"] == 1


def test_clear_list_saat_running_dilarang(bridge, sample_images):
    bridge.add_paths([str(sample_images / "a.png")], True)
    bridge.running = True
    assert "error" in bridge.clear_list()
    bridge.running = False
    assert bridge.clear_list()["ok"]


# ═══════════════════════ start_queue (pipeline) ════════════════

CFG_OK = {"engine": "waifu2x", "model": "models-cunet", "scale": 2, "denoise": 1,
          "format": "png", "output_mode": "custom", "output_dir": "", "suffix": "_up"}


@pytest.fixture
def engine_waifu2x(fake_tools):
    tools = fake_tools
    d = tools / "waifu2x-ncnn-vulkan" / "models-cunet"
    d.mkdir(parents=True, exist_ok=True)
    for n in (0, 1, 2, 3):
        for suffix in (".param", ".bin"):
            (d / f"noise{n}_scale2.0x_model{suffix}").write_bytes(b"x")
            (d / f"noise{n}_model{suffix}").write_bytes(b"x")
    exe = tools / "waifu2x-ncnn-vulkan" / "waifu2x-ncnn-vulkan.exe"
    exe.write_bytes(b"MZ")
    return tools


@pytest.fixture
def mock_run_engine(monkeypatch):
    """Ganti run_engine versi bridge: salin input → output (PNG) + progres."""
    import app.bridge as bridge_mod

    def fake(cmd, progress_cb, cancel_event=None):
        argv = cmd                      # cmd SUDAH argv tunggal (list of str)
        src = Path(argv[argv.index("-i") + 1])
        dst = Path(argv[argv.index("-o") + 1])
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        progress_cb(50.0)
        progress_cb(100.0)

    monkeypatch.setattr(bridge_mod, "run_engine", fake)


def test_start_queue_tanpa_gambar(bridge):
    r = bridge.start_queue(dict(CFG_OK))
    assert "Belum ada gambar" in r["error"]


def test_start_queue_engine_tak_dikenal(bridge, sample_images):
    bridge.add_paths([str(sample_images / "a.png")], True)
    r = bridge.start_queue({**CFG_OK, "engine": "tidak_ada"})
    assert "Engine tidak dikenal" in r["error"]


def test_start_queue_engine_belum_unduh(bridge, sample_images):
    bridge.add_paths([str(sample_images / "a.png")], True)
    r = bridge.start_queue(dict(CFG_OK))
    assert r.get("need_download") == "waifu2x"
    assert "belum diunduh" in r["error"]


def test_start_queue_kombinasi_salah(bridge, sample_images, engine_waifu2x):
    bridge.add_paths([str(sample_images / "a.png")], True)
    r = bridge.start_queue({**CFG_OK, "scale": 4, "denoise": -1})
    # noise -1 skala 4 valid utk waifu2x (scale2.0x diulang 2x)… tapi denoise -1
    # di skala 4 memang valid. Gunakan kombinasi yang pasti salah: model tak ada.
    r = bridge.start_queue({**CFG_OK, "model": "model-palsu"})
    assert "tidak ditemukan" in r["error"] or "Kombinasi" in r["error"]


def test_start_queue_sukses_end_to_end(bridge, sample_images, engine_waifu2x,
                                       mock_run_engine, fake_output):
    bridge.add_paths([str(sample_images / "a.png")], True)
    r = run_queue_to_completion(bridge, dict(CFG_OK))
    assert r["total"] == 1
    items = bridge.list_items()["items"]
    assert items[0]["status"].startswith("Selesai")
    out = Path(items[0]["out"])
    assert out.is_file()
    assert out.parent == fake_output                       # folder khusus (default OUTPUT_DIR)
    # mode custom: cap waktu di depan, TANPA suffix (suffix hanya untuk mode source — perilaku v1)
    assert re.match(r"\d{8}-\d{6}-a\.png$", out.name), out.name


def _counting_mock(monkeypatch):
    """Mock run_engine penyalin input→output + daftar panggilan (nama file)."""
    import app.bridge as bridge_mod

    calls = []

    def fake(cmd, progress_cb, cancel_event=None):
        argv = cmd
        src = Path(argv[argv.index("-i") + 1])
        dst = Path(argv[argv.index("-o") + 1])
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        progress_cb(100.0)
        calls.append((src.name, dst.name))

    monkeypatch.setattr(bridge_mod, "run_engine", fake)
    return calls


def _add_rgba(bridge, sample_images):
    """Gambar PNG transparan (alpha terpakai) + masuk antrean."""
    from PIL import Image
    rgba = sample_images / "rgba.png"
    Image.new("RGBA", (8, 8), (1, 2, 3, 120)).save(rgba)
    bridge.add_paths([str(rgba)], True)
    return rgba


def test_alpha_auto_pass_kedua_dan_hasil_alpha_model(bridge, sample_images,
                                                     engine_waifu2x, monkeypatch,
                                                     fake_output):
    _add_rgba(bridge, sample_images)
    calls = _counting_mock(monkeypatch)
    run_queue_to_completion(bridge, {**CFG_OK, "alpha_process": "auto"})
    assert len(calls) == 2                       # pass utama + pass alpha
    assert any(".alpha." in dst for _, dst in calls)
    items = bridge.list_items()["items"]
    out = Path(items[0]["out"])
    from PIL import Image
    with Image.open(out) as im:
        assert im.mode == "RGBA"
        assert im.getpixel((0, 0)) == (1, 2, 3, 120)   # alpha hasil pass model (mock salin)


def test_alpha_disable_satu_pass(bridge, sample_images, engine_waifu2x,
                                 monkeypatch, fake_output):
    _add_rgba(bridge, sample_images)
    calls = _counting_mock(monkeypatch)
    run_queue_to_completion(bridge, {**CFG_OK, "alpha_process": "disable"})
    assert len(calls) == 1                       # perilaku lama: alpha bicubic binary


def test_alpha_auto_rgb_tanpa_transparansi_satu_pass(bridge, sample_images,
                                                     engine_waifu2x, monkeypatch,
                                                     fake_output):
    bridge.add_paths([str(sample_images / "a.png")], True)
    calls = _counting_mock(monkeypatch)
    run_queue_to_completion(bridge, {**CFG_OK, "alpha_process": "auto"})
    assert len(calls) == 1                       # tidak ada alpha terpakai → skip


def test_alpha_auto_jpg_output_satu_pass(bridge, sample_images, engine_waifu2x,
                                         monkeypatch, fake_output):
    _add_rgba(bridge, sample_images)
    calls = _counting_mock(monkeypatch)
    run_queue_to_completion(bridge, {**CFG_OK, "format": "jpg", "quality": 90})
    assert len(calls) == 1                       # jpg meratakan alpha → pass sia-sia


def test_tta2_ensemble_flip_dua_pass(bridge, sample_images, engine_waifu2x,
                                     monkeypatch, fake_output):
    bridge.add_paths([str(sample_images / "a.png")], True)
    calls = _counting_mock(monkeypatch)
    run_queue_to_completion(bridge, {**CFG_OK, "tta": 2})
    assert len(calls) == 2                       # utama + pass cermin
    assert any(".flip." in src for src, _ in calls)
    items = bridge.list_items()["items"]
    assert Path(items[0]["out"]).is_file()       # hasil blend valid


def test_tta2_dan_alpha_auto_tiga_pass(bridge, sample_images, engine_waifu2x,
                                       monkeypatch, fake_output):
    _add_rgba(bridge, sample_images)
    calls = _counting_mock(monkeypatch)
    run_queue_to_completion(bridge, {**CFG_OK, "tta": 2, "alpha_process": "auto"})
    assert len(calls) == 3                       # utama + flip + alpha
    items = bridge.list_items()["items"]
    assert Path(items[0]["out"]).is_file()


def test_tta_legacy_boolean_dinormalisasi(bridge, sample_images, engine_waifu2x,
                                          monkeypatch, fake_output):
    bridge.add_paths([str(sample_images / "a.png")], True)
    calls = _counting_mock(monkeypatch)
    run_queue_to_completion(bridge, {**CFG_OK, "tta": True})   # config lama
    assert len(calls) == 1                       # True → 4 = flag -x, TANPA pass ke-2


def test_start_queue_persist_alpha_process_dan_tta(bridge, sample_images,
                                                   engine_waifu2x, monkeypatch,
                                                   fake_output):
    import json
    from app import config
    bridge.add_paths([str(sample_images / "a.png")], True)
    calls = _counting_mock(monkeypatch)
    run_queue_to_completion(bridge, {**CFG_OK, "tta": 2, "alpha_process": "disable"})
    saved = json.loads(config.CONFIG_PATH.read_text(encoding="utf-8"))
    assert saved["tta"] == 2
    assert saved["alpha_process"] == "disable"


@pytest.fixture
def engine_swin(fake_tools, monkeypatch):
    """Model ONNX keluarga photo + runtime swin dianggap siap (runner di-mock di level run_engine)."""
    from app import engines
    d = engines.swin_models_dir()
    d.mkdir(parents=True, exist_ok=True)
    for mid in ("swinunet-photo", "swinunet-photo-n0", "swinunet-photo-n1",
                "swinunet-photo-n2", "swinunet-photo-n3"):
        (d / f"{mid}.onnx").write_bytes(b"ONNX")
    monkeypatch.setattr(engines, "swin_runtime_ready", lambda: True)
    engines.invalidate_exe_cache()
    return d


def test_engine_models_swin_grouping(bridge, engine_swin):
    """Keluarga swin: noise jadi level Denoise (bukan model terpisah),
    skala ditawarkan 1..native maksimum, denoise per skala mengikuti native."""
    r = bridge.engine_models("swin")
    models = {m["id"]: m for m in r["models"]}
    photo = models["swinunet-photo"]
    assert photo["label"] == "SwinUNet foto"
    assert photo["category"] == "foto"
    assert photo["native_scales"] == [4]
    assert photo["scales"] == [1, 2, 3, 4]              # 1x-3x diemulasi
    for s in (1, 2, 3, 4):
        assert photo["denoise"][str(s)] == [-1, 0, 1, 2, 3]


def test_gpu_options_swin_webgpu(bridge, monkeypatch):
    """Swin kini punya pilihan GPU: Auto + device WebGPU (dGPU dulu) + CPU."""
    import app.bridge as bridge_mod
    devices = [
        {"id": "wgpu:0", "name": "NVIDIA GeForce RTX 5050 Laptop GPU", "vendor": "NVIDIA", "discrete": True},
        {"id": "wgpu:1", "name": "AMD Radeon 780M Graphics", "vendor": "AMD", "discrete": False},
    ]
    monkeypatch.setattr(bridge_mod, "swin_device_list", lambda: devices)
    bridge._gpu_worker_swin()                     # jalankan worker secara sinkron
    opts = bridge.gpu_options("swin")["options"]
    assert opts[0] == {"id": "auto", "label": "Auto (WebGPU → CPU)"}
    assert opts[1] == {"id": "wgpu:0", "label": "dGPU · NVIDIA GeForce RTX 5050 Laptop GPU"}
    assert opts[2] == {"id": "wgpu:1", "label": "GPU · AMD Radeon 780M Graphics"}
    assert opts[-1] == {"id": "cpu", "label": "CPU"}
    assert any(e.get("type") == "gpus" for e in bridge._events)   # event ke UI terkirim


def test_gpu_options_swin_runtime_belum(bridge, monkeypatch):
    import app.bridge as bridge_mod
    monkeypatch.setattr(bridge_mod, "swin_runtime_ready", lambda: False)
    assert bridge.gpu_options("swin") == {"options": []}


def test_manage_list(bridge, fake_tools, monkeypatch):
    """Dialog Kelola: 4 engine + 4 keluarga model Swin, status terpasang benar."""
    import app.bridge as bridge_mod
    from app import engines
    d = engines.swin_models_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / "swinunet-art.onnx").write_bytes(b"ONNX")
    monkeypatch.setattr(bridge_mod, "swin_runtime_ready", lambda: True)
    r = bridge.manage_list()
    eng = [i for i in r["items"] if i["kind"] == "engine"]
    swm = [i for i in r["items"] if i["kind"] == "swin_model"]
    assert len(eng) == 4 and len(swm) == 4
    assert next(i for i in eng if i["id"] == "swin")["installed"] is True
    assert next(i for i in eng if i["id"] == "waifu2x")["installed"] is False
    art = next(i for i in swm if i["id"] == "art")
    assert art["installed"] is True and art["size_mb"] == 208
    assert next(i for i in swm if i["id"] == "photo")["installed"] is False
    assert r["can_restart"] is False                    # fixture http_mode


def test_manage_download_swin_model(bridge, fake_tools, monkeypatch):
    import app.bridge as bridge_mod
    called = {}
    ev = threading.Event()

    def fake_family(family, progress=None, cancel=None, retries=3):
        called["family"] = family
        ev.set()

    monkeypatch.setattr(bridge_mod, "download_swin_family", fake_family)
    assert bridge.manage_download("swin_model", "photo").get("ok") is True
    assert ev.wait(2)
    assert called["family"] == "photo"
    assert "error" in bridge.manage_download("swin_model", "palsu")
    assert "error" in bridge.manage_download("jenis-palsu", "x")


def test_restart_app_http_ditolak(bridge):
    assert bridge.http_mode is True
    assert "error" in bridge.restart_app()


def test_reset_settings_ke_default(bridge):
    """Reset: semua kunci kembali ke DEFAULTS + tersimpan; mode http tanpa restart."""
    import json

    from app import config
    from app.config import DEFAULTS, save_config
    bridge.cfg["tile"] = 512
    bridge.cfg["gpu_throttle_ms"] = 0
    bridge.cfg["engine"] = "swin"
    bridge.cfg["model_swin"] = "swinunet-art"
    save_config(bridge.cfg)   # ada file config lama sebelum reset

    r = bridge.reset_settings()
    assert r == {"ok": True, "restarted": False}          # http_mode → tanpa restart
    assert bridge.cfg["tile"] == DEFAULTS["tile"]
    assert bridge.cfg["engine"] == DEFAULTS["engine"]
    assert bridge.cfg["gpu_throttle_ms"] == DEFAULTS["gpu_throttle_ms"] == 30
    assert "model_swin" not in bridge.cfg                 # sisa kunci ikut hilang
    saved = json.loads(config.CONFIG_PATH.read_text(encoding="utf-8"))
    assert saved["tile"] == DEFAULTS["tile"]
    assert saved["gpu_throttle_ms"] == 30


def test_queue_engine_swin_end_to_end(bridge, sample_images, engine_swin,
                                      monkeypatch, fake_output):
    bridge.add_paths([str(sample_images / "a.png")], True)
    calls = _counting_mock(monkeypatch)
    r = run_queue_to_completion(
        bridge, {**CFG_OK, "engine": "swin", "model": "swinunet-photo", "denoise": 0})
    assert r["total"] == 1
    assert len(calls) == 1
    items = bridge.list_items()["items"]
    out = Path(items[0]["out"])
    assert out.is_file()
    assert out.parent == fake_output


def test_start_queue_swin_belum_unduh(bridge, sample_images, monkeypatch):
    # runtime onnxruntime dipaksakan belum terpasang
    from app import engines
    monkeypatch.setattr(engines, "swin_runtime_ready", lambda: False)
    engines.invalidate_exe_cache()
    bridge.add_paths([str(sample_images / "a.png")], True)
    r = bridge.start_queue({**CFG_OK, "engine": "swin", "model": "swinunet-photo"})
    assert r.get("need_download") == "swin"


def test_start_queue_dibatalkan(bridge, sample_images, engine_waifu2x,
                               monkeypatch, fake_output):
    import app.bridge as bridge_mod

    def slow_engine(cmd, progress_cb, cancel_event=None):
        for _ in range(40):
            if cancel_event is not None and cancel_event.is_set():
                from app.engines import TaskCancelled
                raise TaskCancelled()
            time.sleep(0.1)

    monkeypatch.setattr(bridge_mod, "run_engine", slow_engine)
    bridge.add_paths([str(sample_images / "a.png"), str(sample_images / "b.jpg")], True)
    r = bridge.start_queue(dict(CFG_OK))
    assert r["total"] == 2
    assert wait_until(lambda: bridge.running)
    t0 = time.time()
    cr = bridge.cancel_queue()
    assert cr["ok"]
    assert bridge._cancel_event.is_set()                  # instan
    assert time.time() - t0 < 0.5                          # tanpa delay
    assert wait_until(lambda: not bridge.running)
    statuses = [it["status"] for it in bridge.list_items()["items"]]
    assert statuses[0].startswith("Dibatalkan")
    assert statuses[1] == "Dibatalkan"                     # sisa antrean ikut dibatalkan


def test_cancel_queue_tanpa_proses(bridge):
    assert "error" in bridge.cancel_queue()


def test_start_queue_dua_kali_ditolak(bridge, sample_images, engine_waifu2x, monkeypatch):
    import app.bridge as bridge_mod

    def slow(cmd, progress_cb, cancel_event=None):
        for _ in range(30):
            if cancel_event is not None and cancel_event.is_set():
                from app.engines import TaskCancelled
                raise TaskCancelled()
            time.sleep(0.1)

    monkeypatch.setattr(bridge_mod, "run_engine", slow)
    bridge.add_paths([str(sample_images / "a.png")], True)
    bridge.start_queue(dict(CFG_OK))
    assert wait_until(lambda: bridge.running)
    r = bridge.start_queue(dict(CFG_OK))                   # negatif: double start
    assert "sudah berjalan" in r["error"]
    bridge.cancel_queue()
    assert wait_until(lambda: not bridge.running)


def test_item_dihapus_saant_berjalan_dilewati(bridge, sample_images, engine_waifu2x, monkeypatch):
    import app.bridge as bridge_mod

    def slow(cmd, progress_cb, cancel_event=None):
        dst = Path(cmd[cmd.index("-o") + 1])       # buat output palsu agar move_file sukses
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b"PNGDATA")
        time.sleep(0.5)

    monkeypatch.setattr(bridge_mod, "run_engine", slow)
    pa, pb = str(sample_images / "a.png"), str(sample_images / "b.jpg")
    bridge.add_paths([pa, pb], True)
    bridge.start_queue(dict(CFG_OK))
    assert wait_until(lambda: bridge.running)
    bridge.remove_paths([pb])                              # hapus item ke-2 saat jalan
    assert wait_until(lambda: not bridge.running)
    statuses = {it["path"]: it["status"] for it in bridge.list_items()["items"]}
    assert statuses[pa].startswith("Selesai")
    assert pb not in statuses


def test_output_path_mode_source_dan_custom(bridge, sample_images, monkeypatch):
    from app.config import OUTPUT_DIR
    src = sample_images / "a.png"
    cfg_source = {"format": "jpg", "output_mode": "source", "suffix": "_x"}
    p1 = bridge._output_path(src, cfg_source)
    assert p1.parent == src.parent
    assert p1.name.endswith("a_x.jpg")
    cfg_custom = {"format": "png", "output_mode": "custom", "output_dir": ""}
    p2 = bridge._output_path(src, cfg_custom)
    assert p2.parent == OUTPUT_DIR
    assert p2.name.endswith("a.png")


def test_dedupe_output_dua_sumber_namasama(bridge, sample_images):
    out = Path("D:/out/20240101-000000-a.png")
    bridge.produced[str(out)] = "D:/sumber lain.png"
    src = Path("D:/sumber_a.png")
    result = bridge._dedupe_output(out, src)
    assert " (2)" in result.name
    # sumber sama → tidak di-dedupe
    bridge.produced[str(out)] = str(src)
    assert bridge._dedupe_output(out, src) == out


# ═══════════════════════ thumbnail & pratinjau ═════════════════

def test_get_thumb_negatif(bridge, sample_images):
    assert bridge.get_thumb(str(sample_images / "a.png"), "ukuran_ngawur") == {"b64": None}
    assert bridge.get_thumb(str(sample_images / "notimg.txt"), "medium") == {"b64": None}


def test_get_thumb_valid_via_event(bridge, sample_images):
    p = str(sample_images / "a.png")
    r = bridge.get_thumb(p, "medium")
    assert r.get("pending") or r.get("b64")
    assert wait_until(lambda: any(e["type"] == "thumb" and e["path"] == p
                                  for e in bridge.drain_events(0)["events"]))
    with bridge._events_lock:
        b64 = [e for e in bridge._events if e["type"] == "thumb"][-1]["b64"]
    assert b64 and b64.startswith("data:image/")


def test_read_image_b64_valid_dan_rusak(bridge, sample_images):
    r = bridge.read_image_b64(str(sample_images / "a.png"), 200)
    assert r["b64"].startswith("data:image/") and r["width"] > 0
    r2 = bridge.read_image_b64(str(sample_images / "broken.png"))
    assert "error" in r2


# ═══════════════════════ unduhan & katalog ═════════════════════

def test_photo_catalog_dan_ready(bridge, fake_tools):
    cat = bridge.photo_catalog()["items"]
    assert all(not m["ready"] for m in cat)
    models = fake_tools / "models"
    models.mkdir(parents=True, exist_ok=True)
    (models / "upscayl-lite-4x.param").write_bytes(b"x")
    (models / "upscayl-lite-4x.bin").write_bytes(b"x")
    cat = bridge.photo_catalog()["items"]
    lite = [m for m in cat if m["id"] == "upscayl-lite-4x"][0]
    assert lite["ready"] is True


def test_download_negatif(bridge):
    assert "error" in bridge.download_engine("tidak_ada")
    assert "error" in bridge.download_photo_model("tidak_ada_juga")


def test_download_busy_ditolak(bridge):
    Bridge._dl_active = True
    try:
        assert "unduhan lain" in bridge.download_engine("waifu2x")["error"]
        assert "unduhan lain" in bridge.download_photo_model("upscayl-lite-4x")["error"]
    finally:
        Bridge._dl_active = False


def test_download_engine_sukses_via_mirror(monkeypatch, bridge, fake_tools):
    """Mirror lokal palsu: file model tersalin tanpa jaringan."""
    import os
    from app import downloader
    mirror = fake_tools.parent / "mirror" / "upscayl" / "resources" / "models"
    mirror.mkdir(parents=True, exist_ok=True)
    (mirror / "upscayl-lite-4x.param").write_bytes(b"x")
    (mirror / "upscayl-lite-4x.bin").write_bytes(b"x")
    monkeypatch.setattr(downloader, "LOCAL_MIRROR", mirror)
    r = bridge.download_photo_model("upscayl-lite-4x")
    assert r["ok"]
    assert wait_until(lambda: any(e["type"] == "dl_done" and e["ok"]
                                  for e in bridge.drain_events(0)["events"]))
    assert (fake_tools / "models" / "upscayl-lite-4x.param").is_file()


def test_pick_dialog_mode_http_ditolak(bridge):
    r = bridge.pick_dialog("files")
    assert "hanya tersedia di aplikasi desktop" in r["error"]
    r = bridge.pick_dialog("folder")
    assert "desktop" in r["error"]


def test_reveal_tidak_ada(bridge):
    assert "error" in bridge.reveal("Z:/tak/ada.png")


def test_open_path_sukses(bridge, sample_images, monkeypatch):
    import app.bridge as bridge_mod
    opened = []
    monkeypatch.setattr(bridge_mod.os, "startfile", lambda p: opened.append(p))
    r = bridge.open_path(str(sample_images / "a.png"))
    assert r == {"ok": True}
    assert len(opened) == 1 and opened[0].endswith("a.png")


def test_open_path_tidak_ada(bridge):
    assert "error" in bridge.open_path("Z:/tak/ada.png")


def test_save_config_dan_drain_events(bridge):
    r = bridge.save_config({"quality": 55, "suffix": "_q"})
    assert r["ok"]
    seq_awal = bridge._event_seq
    bridge._log("tes", "info")
    ev = bridge.drain_events(seq_awal)
    assert any(e["type"] == "log" for e in ev["events"])
    ev2 = bridge.drain_events(seq_awal)
    # drain bersifat polling (tidak menghapus): event lama tetap tersedia
    assert ev2["events"]
    assert all(e["seq"] > seq_awal for e in ev["events"])
