"""Unit test app.engines — pemindaian model, validasi, perintah, eksekusi & cancel watcher.

File model ncnn dipalsukan (nama mengikuti kontrak engine) sehingga scan dan
validasi bisa diuji tanpa engine asli. run_engine diuji dengan script Python
dummy sebagai pengganti binary engine.
"""
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

from app.engines import (
    ENGINES,
    EngineError,
    TaskCancelled,
    build_commands,
    downscale_png,
    encode_output,
    list_models,
    prepare_input,
    resolve_pass_scale,
    run_engine,
    validate_combo,
)


def make_exe(tools, key):
    """File .exe dummy agar find_exe menemukan engine."""
    d = tools / f"{key}-ncnn-vulkan"
    d.mkdir(parents=True, exist_ok=True)
    exe = d / f"{key}-ncnn-vulkan.exe"
    exe.write_bytes(b"MZ")
    return exe


def plant_waifu2x(tools):
    """Model waifu2x palsu: noise0-3 + scale2.0x (noise -1), skala 1/2/4."""
    d = tools / "waifu2x-ncnn-vulkan" / "models-cunet"
    d.mkdir(parents=True, exist_ok=True)
    for n in (0, 1, 2, 3):
        for suffix in (".param", ".bin"):
            (d / f"noise{n}_scale2.0x_model{suffix}").write_bytes(b"x")
            (d / f"noise{n}_model{suffix}").write_bytes(b"x")
    for suffix in (".param", ".bin"):
        (d / f"scale2.0x_model{suffix}").write_bytes(b"x")
    return d


def plant_realcugan(tools):
    d = tools / "realcugan-ncnn-vulkan" / "models-se"
    d.mkdir(parents=True, exist_ok=True)
    for variant in ("conservative", "no-denoise", "denoise1x", "denoise2x"):
        for suffix in (".param", ".bin"):
            (d / f"up2x-{variant}{suffix}").write_bytes(b"x")
    return d


def plant_realesrgan(tools):
    d = tools / "realesrgan-ncnn-vulkan" / "models"
    d.mkdir(parents=True, exist_ok=True)
    names = (
        "realesr-animevideov3-x2", "realesr-animevideov3-x3", "realesr-animevideov3-x4",
        "realesrgan-x4plus", "upscayl-lite-4x",
    )
    for name in names:
        for suffix in (".param", ".bin"):
            (d / (name + suffix)).write_bytes(b"x")
    return d


def plant_realesrgan_tanpa_bin(tools):
    """Hanya .param tanpa .bin — untuk test bobot tidak lengkap."""
    d = tools / "realesrgan-ncnn-vulkan" / "models"
    d.mkdir(parents=True, exist_ok=True)
    (d / "realesrgan-x4plus.param").write_bytes(b"x")
    return d


# ═══════════════════════ pemindaian model ═══════════════════════

def test_scan_waifu2x(fake_tools):
    plant_waifu2x(fake_tools)
    make_exe(fake_tools, "waifu2x")
    models = list_models(ENGINES["waifu2x"])
    spec = models["models-cunet"]
    assert 1 in spec.scales and 2 in spec.scales and 4 in spec.scales
    assert spec.denoise_levels(2) == (-1, 0, 1, 2, 3)
    # skala 1x memang tidak menerima denoise -1 (tanpa file noise-1_model)
    assert spec.denoise_levels(1) == (0, 1, 2, 3)
    assert spec.category == "anime"


def test_scan_realcugan(fake_tools):
    plant_realcugan(fake_tools)
    make_exe(fake_tools, "realcugan")
    models = list_models(ENGINES["realcugan"])
    spec = models["models-se"]
    assert spec.scales == (2,)
    assert spec.denoise_levels(2) == (-1, 0, 1, 2)
    assert spec.category == "anime"


def test_scan_realesrgan(fake_tools):
    plant_realesrgan(fake_tools)
    make_exe(fake_tools, "realesrgan")
    models = list_models(ENGINES["realesrgan"])
    assert "realesr-animevideov3" in models
    assert models["realesr-animevideov3"].scales == (2, 3, 4)
    # x4plus tanpa akhiran -xN dianggap fixed-4x bawaan
    assert models["realesrgan-x4plus"].scales == (4,)
    # model foto dikenali kategorinya
    assert models["upscayl-lite-4x"].category == "foto"


def test_folder_tak_dikenali_tidak_ditawarkan(fake_tools):
    d = fake_tools / "waifu2x-ncnn-vulkan" / "models-acak"
    d.mkdir(parents=True, exist_ok=True)
    (d / "acak.param").write_bytes(b"x")
    (d / "acak.bin").write_bytes(b"x")
    make_exe(fake_tools, "waifu2x")
    models = list_models(ENGINES["waifu2x"])
    # folder acak tidak muncul sebagai model
    assert "models-acak" not in models


def test_exe_tidak_ada_fallback_default_model(fake_tools):
    models = list_models(ENGINES["waifu2x"])
    # key-nya default_model; labelnya yang berubah jadi "Default bawaan…"
    assert list(models) == ["models-cunet"]
    assert models["models-cunet"].label == "Default bawaan (engine belum diunduh)"


# ═══════════════════════ validasi kombinasi ═════════════════════

def test_validate_combo_positif(fake_tools):
    plant_waifu2x(fake_tools)
    make_exe(fake_tools, "waifu2x")
    assert validate_combo("waifu2x", "models-cunet", 2, 1) is None


def test_validate_combo_skala1(fake_tools):
    plant_waifu2x(fake_tools)
    make_exe(fake_tools, "waifu2x")
    assert validate_combo("waifu2x", "models-cunet", 1, 0) is None


def test_validate_combo_denoise_min1_skala1_dilarang(fake_tools):
    plant_waifu2x(fake_tools)
    make_exe(fake_tools, "waifu2x")
    problem = validate_combo("waifu2x", "models-cunet", 1, -1)
    assert problem is not None and "-1 tidak tersedia" in problem


def test_validate_combo_param_tidak_ada(fake_tools):
    plant_realesrgan_tanpa_bin(fake_tools)
    make_exe(fake_tools, "realesrgan")
    # upscayl-lite-4x belum ditanam → .param tidak ada
    problem = validate_combo("realesrgan", "upscayl-lite-4x", 4, 0)
    assert problem is not None and "Kombinasi tidak tersedia" in problem


def test_validate_combo_bin_hilang(fake_tools):
    plant_realesrgan_tanpa_bin(fake_tools)
    make_exe(fake_tools, "realesrgan")
    problem = validate_combo("realesrgan", "realesrgan-x4plus", 4, 0)
    assert problem is not None and "bobot" in problem


def test_validate_combo_exe_hilang(fake_tools):
    problem = validate_combo("waifu2x", "models-cunet", 2, 0)
    assert "belum diunduh" in problem


# ═══════════════════════ perintah & emulasi ═════════════════════

def test_resolve_pass_scale(fake_tools):
    from app.engines import ModelSpec
    spec4 = ModelSpec("x", {4: ()})
    assert resolve_pass_scale("realesrgan", spec4, 2) == 4
    assert resolve_pass_scale("realesrgan", spec4, 4) == 4
    spec_native = ModelSpec("y", {2: (-1, 0), 4: ()})
    assert resolve_pass_scale("realesrgan", spec_native, 2) == 2
    assert resolve_pass_scale("waifu2x", None, 2) == 2


def test_build_commands_waifu2x(fake_tools):
    plant_waifu2x(fake_tools)
    make_exe(fake_tools, "waifu2x")
    src, dst = Path("i.png"), Path("o.png")
    cmds = build_commands("waifu2x", "models-cunet", 2, 1, False, 0, "auto", src, dst)
    assert len(cmds) == 1
    argv = cmds[0]
    assert argv[argv.index("-s") + 1] == "2"
    assert argv[argv.index("-n") + 1] == "1"
    assert "-g" not in argv           # gpu auto → tanpa -g
    assert "-x" not in argv           # TTA off → tanpa -x
    assert argv[argv.index("-t") + 1] == "0"


def test_build_commands_realesrgan_fixed4x_emulasi(fake_tools):
    plant_realesrgan(fake_tools)
    make_exe(fake_tools, "realesrgan")
    src, dst = Path("i.png"), Path("o.png")
    spec = None
    from app.engines import ModelSpec
    spec = ModelSpec("x4plus", {4: ()})
    cmds = build_commands("realesrgan", "realesrgan-x4plus", 2, 0, False, 256, "1",
                          src, dst, spec=spec)
    argv = cmds[0]
    assert argv[argv.index("-s") + 1] == "4"      # dipaksa ke native 4x
    assert argv[argv.index("-g") + 1] == "1"
    assert "-x" not in argv
    assert argv[argv.index("-t") + 1] == "256"


def test_build_commands_tta_gpu_tile(fake_tools):
    plant_waifu2x(fake_tools)
    make_exe(fake_tools, "waifu2x")
    src, dst = Path("i.png"), Path("o.png")
    cmds = build_commands("waifu2x", "models-cunet", 2, 1, True, 512, "1", src, dst)
    argv = cmds[0]
    assert "-x" in argv
    assert argv[argv.index("-g") + 1] == "1"
    assert argv[argv.index("-t") + 1] == "512"


# ═══════════════════════ gambar masukan & keluaran ══════════════

def test_prepare_input_png_langsung(sample_images):
    src = sample_images / "a.png"
    assert prepare_input(src, sample_images) == src


def test_prepare_input_bmp_dikonversi(sample_images):
    from PIL import Image
    bmp = sample_images / "c.bmp"
    Image.new("RGB", (30, 20), (9, 9, 9)).save(bmp)
    out = prepare_input(bmp, sample_images)
    assert out.suffix == ".png" and out.is_file()


def test_prepare_input_file_rusak(sample_images):
    # suffix yang harus dikonversi baru membaca isi file → rusak = raise
    broken_bmp = sample_images / "broken.bmp"
    broken_bmp.write_bytes(b"BUKAN BMP")
    with pytest.raises(Exception):
        prepare_input(broken_bmp, sample_images)


def test_downscale_png_valid_dan_negatif(sample_images):
    from PIL import Image
    p = sample_images / "a.png"
    Image.new("RGB", (40, 40), (1, 2, 3)).save(p)
    downscale_png(p, 0.5)
    with Image.open(p) as im:
        assert im.size == (20, 20)
    downscale_png(p, 1.5)   # negatif: factor >= 1 → tidak diubah
    with Image.open(p) as im:
        assert im.size == (20, 20)


def test_encode_output_jpg_alpha_flatten(sample_images):
    from PIL import Image
    p = sample_images / "alpha.png"
    Image.new("RGBA", (30, 30), (1, 2, 3, 128)).save(p)
    out = sample_images / "out.jpg"
    encode_output(p, out, "jpg", 90)
    with Image.open(out) as im:
        assert im.mode == "RGB"
        assert im.size == (30, 30)


def test_encode_output_webp_dan_png(sample_images):
    from PIL import Image
    p = sample_images / "a.png"
    out_w = sample_images / "o.webp"
    out_p = sample_images / "o2.png"
    encode_output(p, out_w, "webp", 80)
    encode_output(p, out_p, "png", 90)
    assert out_w.is_file() and out_p.is_file()


# ═════════════════ run_engine: sukses, gagal, cancel ════════════

def _dummy_engine(tmp_path, code):
    script = tmp_path / "engine_dummy.py"
    script.write_text(textwrap.dedent(code), encoding="utf-8", newline="\n")
    return [sys.executable, "-I", str(script)]


def test_run_engine_sukses_parse_progres(tmp_path):
    code = """
        import time
        for p in ("10.0%", "50.0%", "99.0%"):
            print(p, flush=True)
            time.sleep(0.05)
    """
    argv = _dummy_engine(tmp_path, code)
    got = []
    run_engine(argv, got.append)
    assert got[-1] == 100.0
    assert max(got) >= 99.0


def test_run_engine_exit_nonzero_engine_error(tmp_path):
    code = """
        import sys
        print("beberapa log error di sini", flush=True)
        sys.exit(2)
    """
    argv = _dummy_engine(tmp_path, code)
    with pytest.raises(EngineError):
        run_engine(argv, lambda p: None)


def test_run_engine_hint_vulkan(tmp_path):
    code = """
        import sys
        print("vkCreateInstance gagal - vulkan device tidak ada", flush=True)
        sys.exit(1)
    """
    argv = _dummy_engine(tmp_path, code)
    with pytest.raises(EngineError) as ei:
        run_engine(argv, lambda p: None)
    assert "Vulkan" in str(ei.value)


def test_run_engine_exe_tidak_ada(tmp_path):
    argv = [str(tmp_path / "tidak_ada.exe"), "-i", "x"]
    with pytest.raises(EngineError) as ei:
        run_engine(argv, lambda p: None)
    assert "Gagal menjalankan engine" in str(ei.value)


def test_run_engine_cancel_instan(tmp_path):
    """Bukti fix bug delay cancel: engine DIAM total (tanpa output) 30 detik,
    cancel diset setelah 0.4 detik -> TaskCancelled harus terjadi < 5 detik.
    (Versi lama hanya mengecek cancel per baris stdout -> menunggu 30s.)"""
    code = """
        import time
        print("1.0%", flush=True)
        time.sleep(30)
    """
    argv = _dummy_engine(tmp_path, code)
    ev = threading.Event()
    threading.Timer(0.4, ev.set).start()
    t0 = time.time()
    with pytest.raises(TaskCancelled):
        run_engine(argv, lambda p: None, cancel_event=ev)
    dt = time.time() - t0
    assert dt < 5, f"cancel masih lambat: {dt:.1f}s (bug delay belum fix)"


def test_run_engine_tanpa_cancel_selesai_normal(tmp_path):
    code = """
        import time
        print("5.0%", flush=True)
        time.sleep(0.5)
        print("100.0%", flush=True)
    """
    argv = _dummy_engine(tmp_path, code)
    got = []
    run_engine(argv, got.append)
    assert got[-1] == 100.0
