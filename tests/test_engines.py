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
    alpha_luma_png,
    blend_flipped,
    build_commands,
    downscale_png,
    encode_output,
    flip_h_png,
    has_transparency,
    list_models,
    merge_alpha,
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
        "swinunet-photo-n0", "swinunet-photo",   # hasil konversi 4x native (nama polos)
        "swinunet3-art-n0-x2",                   # hasil konversi v3 2x native (dengan -x2)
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
    cmds = build_commands("waifu2x", "models-cunet", 2, 1, 4, 512, "1", src, dst)
    argv = cmds[0]
    assert "-x" in argv
    assert argv[argv.index("-g") + 1] == "1"
    assert argv[argv.index("-t") + 1] == "512"


def test_build_commands_tta_level_2_tanpa_flag_x(fake_tools):
    # TTA 2 = ensemble flip diemulasi bridge (2 pass) → binary TANPA -x
    plant_waifu2x(fake_tools)
    make_exe(fake_tools, "waifu2x")
    cmds = build_commands("waifu2x", "models-cunet", 2, 1, 2, 0, "auto",
                          Path("i.png"), Path("o.png"))
    assert "-x" not in cmds[0]


def test_normalize_tta():
    from app.engines import normalize_tta
    assert normalize_tta(True) == 4          # config lama boolean
    assert normalize_tta(False) == 0
    assert normalize_tta(2) == 2
    assert normalize_tta(4) == 4
    assert normalize_tta(0) == 0
    assert normalize_tta(3) == 0             # nilai di luar 0/2/4 → 0
    assert normalize_tta(None) == 0
    assert normalize_tta("2") == 2           # string dari UI dataset


# ═══════════ model hasil konversi swin_unet (nama file & -n binary) ═══════

def test_scan_realesrgan_swinunet(fake_tools):
    plant_realesrgan(fake_tools)
    make_exe(fake_tools, "realesrgan")
    models = list_models(ENGINES["realesrgan"])
    # 4x native nama polos → fixed 4x, kategori foto
    spec = models["swinunet-photo-n0"]
    assert spec.scales == (4,)
    assert spec.category == "foto"
    assert spec.label == "SwinUNet foto · noise 0"
    # v3 2x native dengan akhiran -x2 → id tanpa akhiran, kategori anime
    spec3 = models["swinunet3-art-n0"]
    assert spec3.scales == (2,)
    assert spec3.category == "anime"
    assert spec3.label == "SwinUNet v3 art · noise 0"
    # id polos (tanpa -nN) = tanpa denoise
    assert models["swinunet-photo"].label == "SwinUNet foto · tanpa denoise"


def test_build_commands_realesrgan_swinunet_nama_file(fake_tools):
    # file polos ada → -n = id apa adanya; hanya -x2 ada → -n = id + -x{skala}
    plant_realesrgan(fake_tools)
    make_exe(fake_tools, "realesrgan")
    from app.engines import ModelSpec
    spec_plain = ModelSpec("p", {4: ()})
    argv = build_commands("realesrgan", "swinunet-photo-n0", 4, 0, 0, 128, "auto",
                          Path("i.png"), Path("o.png"), spec=spec_plain)[0]
    assert argv[argv.index("-n") + 1] == "swinunet-photo-n0"
    spec_x2 = ModelSpec("v3", {2: ()})
    argv = build_commands("realesrgan", "swinunet3-art-n0", 2, 0, 0, 128, "auto",
                          Path("i.png"), Path("o.png"), spec=spec_x2)[0]
    assert argv[argv.index("-n") + 1] == "swinunet3-art-n0-x2"
    assert argv[argv.index("-s") + 1] == "2"


def test_validate_combo_swinunet_v3_skala2(fake_tools):
    # file swinunet3-art-n0-x2.param harus lolos validasi untuk skala 2
    plant_realesrgan(fake_tools)
    make_exe(fake_tools, "realesrgan")
    assert validate_combo("realesrgan", "swinunet3-art-n0", 2, 0) is None
    # skala 5 → file swinunet3-art-n0-x5.param tidak ada → ditolak
    assert validate_combo("realesrgan", "swinunet3-art-n0", 5, 0) is not None


# ═════════════ engine "swin" (ONNX onnxruntime, subprocess runner) ═══════════

def plant_swin(fake_tools, monkeypatch):
    """Model ONNX palsu di tools/models_onnx/ + runtime dianggap terpasang.

    File sengaja mewakili semua konvensi nama: 4x tanpa akhiran, selain itu
    -x{S}; tanpa -nN = tanpa denoise (-1)."""
    from app import engines
    d = engines.swin_models_dir()
    d.mkdir(parents=True, exist_ok=True)
    ids = (
        # keluarga photo: 4x lengkap -1..3
        "swinunet-photo", "swinunet-photo-n0", "swinunet-photo-n1",
        "swinunet-photo-n2", "swinunet-photo-n3",
        # keluarga art: 4x (-1, 0), 2x (-1, 1), 1x (2)
        "swinunet-art", "swinunet-art-n0",
        "swinunet-art-x2", "swinunet-art-n1-x2",
        "swinunet-art-n2-x1",
        # keluarga v3: 2x (-1, 0), 1x (1)
        "swinunet3-art-x2", "swinunet3-art-n0-x2",
        "swinunet3-art-n1-x1",
    )
    for mid in ids:
        (d / f"{mid}.onnx").write_bytes(b"ONNX")
    monkeypatch.setattr(engines, "swin_runtime_ready", lambda: True)
    engines.invalidate_exe_cache()
    return d


def test_swin_model_file_konvensi_nama():
    from app.engines import swin_model_file
    # 4x tanpa akhiran -x; selain itu dengan akhiran; -1 = tanpa -n
    assert swin_model_file("swinunet-art", -1, 4) == "swinunet-art.onnx"
    assert swin_model_file("swinunet-art", 0, 4) == "swinunet-art-n0.onnx"
    assert swin_model_file("swinunet-art", 1, 2) == "swinunet-art-n1-x2.onnx"
    assert swin_model_file("swinunet-art", -1, 2) == "swinunet-art-x2.onnx"
    assert swin_model_file("swinunet-art", 3, 1) == "swinunet-art-n3-x1.onnx"
    assert swin_model_file("swinunet3-art", -1, 2) == "swinunet3-art-x2.onnx"
    # id bukan keluarga swin → None (fallback {id}.onnx)
    assert swin_model_file("model-palsu", 0, 4) is None


def test_resolve_pass_scale_native_terkecil_di_atas():
    from app.engines import ModelSpec, resolve_pass_scale
    art = ModelSpec("art", {1: (0, 1, 2, 3), 2: (-1, 0, 1, 2, 3), 4: (-1, 0, 1, 2, 3)})
    assert resolve_pass_scale("swin", art, 1) == 1   # native
    assert resolve_pass_scale("swin", art, 2) == 2   # native
    assert resolve_pass_scale("swin", art, 3) == 4   # 3x → native 4x lalu diturunkan
    assert resolve_pass_scale("swin", art, 4) == 4
    fixed4 = ModelSpec("p", {4: ()})
    assert resolve_pass_scale("swin", fixed4, 2) == 4
    # engine lain tetap 1:1
    assert resolve_pass_scale("waifu2x", None, 2) == 2


def test_scan_engine_swin(fake_tools, monkeypatch):
    plant_swin(fake_tools, monkeypatch)
    models = list_models(ENGINES["swin"])
    # noise TIDAK lagi model terpisah — 1 keluarga = 1 entri + slider Denoise
    assert set(models) == {"swinunet-art", "swinunet-photo", "swinunet3-art"}
    assert models["swinunet-photo"].label == "SwinUNet foto"
    assert models["swinunet-photo"].category == "foto"
    assert models["swinunet-photo"].options == {4: (-1, 0, 1, 2, 3)}
    assert models["swinunet-art"].label == "SwinUNet art"
    assert models["swinunet-art"].category == "anime"
    assert models["swinunet-art"].options == {
        1: (2,), 2: (-1, 1), 4: (-1, 0)}
    assert models["swinunet3-art"].label == "SwinUNet v3 art"
    assert models["swinunet3-art"].options == {1: (1,), 2: (-1, 0)}


def test_find_exe_swin_runtime_ready_vs_belum(fake_tools, monkeypatch):
    from app import engines
    # belum terpasang → None
    monkeypatch.setattr(engines, "swin_runtime_ready", lambda: False)
    engines.invalidate_exe_cache()
    assert engines.find_exe(ENGINES["swin"]) is None
    # terpasang → interpreter aplikasi (runner subprocess)
    monkeypatch.setattr(engines, "swin_runtime_ready", lambda: True)
    engines.invalidate_exe_cache()
    assert engines.find_exe(ENGINES["swin"]) is not None


def test_validate_combo_engine_swin(fake_tools, monkeypatch):
    plant_swin(fake_tools, monkeypatch)
    # 4x denoise 0 → swinunet-photo-n0.onnx ada
    assert validate_combo("swin", "swinunet-photo", 4, 0) is None
    # 2x denoise -1 → swinunet-art-x2.onnx ada
    assert validate_combo("swin", "swinunet-art", 2, -1) is None
    # 2x denoise 1 → swinunet-art-n1-x2.onnx ada
    assert validate_combo("swin", "swinunet-art", 2, 1) is None
    # 3x (emulasi → native 4x) denoise 0 → swinunet-art-n0.onnx ada
    assert validate_combo("swin", "swinunet-art", 3, 0) is None
    # 1x denoise -1 → swinunet-art-x1.onnx tidak pernah diekspor (1x = denoise saja)
    assert validate_combo("swin", "swinunet-art", 1, -1) is not None
    # 2x denoise 3 → swinunet-art-n3-x2.onnx tidak ada
    assert validate_combo("swin", "swinunet-art", 2, 3) is not None
    assert validate_combo("swin", "model-palsu", 4, 0) is not None


def test_swin_gpu_arg():
    from app.engines import swin_gpu_arg
    assert swin_gpu_arg("cpu") == "cpu"
    assert swin_gpu_arg("wgpu:1") == "wgpu:1"
    assert swin_gpu_arg("auto") == "auto"
    assert swin_gpu_arg("-1") == "auto"      # nilai stale dari engine lain
    assert swin_gpu_arg("") == "auto"
    assert swin_gpu_arg(None) == "auto"


def test_swin_family_installed(fake_tools):
    from app import engines
    d = engines.swin_models_dir()
    d.mkdir(parents=True, exist_ok=True)
    assert engines.swin_family_installed("art") is False
    (d / "swinunet-art.onnx").write_bytes(b"ONNX")
    assert engines.swin_family_installed("art") is True
    assert engines.swin_family_installed("keluarga-palsu") is False


def test_build_commands_engine_swin(fake_tools, monkeypatch):
    from app import engines
    from app.engines import ModelSpec
    photo = ModelSpec("p", {4: (-1, 0, 1, 2, 3)})
    argv = build_commands("swin", "swinunet-photo", 2, 3, 4, 128, "auto",
                          Path("i.png"), Path("o.png"), spec=photo)[0]
    assert argv[0] == sys.executable                     # subprocess python
    assert argv[argv.index("--model") + 1].endswith("swinunet-photo-n3.onnx")  # denoise → pemilihan file
    assert argv[argv.index("--scale") + 1] == "4"        # native 4x (emulasi turun di bridge)
    assert argv[argv.index("--tta") + 1] == "4"          # TTA 4 → flag runner
    assert argv[argv.index("--tile") + 1] == "128"       # tile user diteruskan
    assert argv[argv.index("--gpu") + 1] == "auto"       # nilai engine lain → auto
    assert "-x" not in argv and "-t" not in argv         # flag binary ncnn tidak dipakai
    assert "swin_runner.py" in argv[2]
    # tile Auto/0 → 256 (default runner dieksplisitkan); gpu device diteruskan
    argv2 = build_commands("swin", "swinunet-photo", 4, 0, 0, 0, "wgpu:1",
                           Path("i.png"), Path("o.png"), spec=photo)[0]
    assert argv2[argv2.index("--tta") + 1] == "0"
    assert argv2[argv2.index("--tile") + 1] == "256"
    assert argv2[argv2.index("--gpu") + 1] == "wgpu:1"
    assert any("swinunet-photo-n0.onnx" in a for a in argv2)


def test_build_commands_throttle_ms(fake_tools, monkeypatch):
    """GPU hemat: throttle_ms diteruskan ke runner Swin; negatif dicatup ke 0;
    engine ncnn mengabaikan throttle (tanpa flag)."""
    argv = build_commands("swin", "swinunet-art", 2, 1, 0, 256, "auto",
                          Path("i.png"), Path("o.png"), throttle_ms=30)[0]
    assert argv[argv.index("--throttle-ms") + 1] == "30"
    argv_neg = build_commands("swin", "swinunet-art", 2, 1, 0, 256, "auto",
                              Path("i.png"), Path("o.png"), throttle_ms=-5)[0]
    assert argv_neg[argv_neg.index("--throttle-ms") + 1] == "0"
    make_exe(fake_tools, "waifu2x")   # cabang ncnn butuh exe
    argv_ncnn = build_commands("waifu2x", "models-cunet", 2, 1, 0, 0, "auto",
                               Path("i.png"), Path("o.png"), throttle_ms=30)[0]
    assert "--throttle-ms" not in argv_ncnn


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


# ═══════════ alpha channel (auto/disable) & ensemble TTA 2 ══════

def test_has_transparency(sample_images):
    from PIL import Image
    alpha = sample_images / "alpha.png"
    Image.new("RGBA", (10, 10), (1, 2, 3, 128)).save(alpha)
    opaque = sample_images / "opaque.png"
    Image.new("RGBA", (10, 10), (1, 2, 3, 255)).save(opaque)
    rgb = sample_images / "rgb.png"
    Image.new("RGB", (10, 10), (1, 2, 3)).save(rgb)
    assert has_transparency(alpha) is True
    assert has_transparency(opaque) is False      # alpha penuh 255 → skip pass
    assert has_transparency(rgb) is False


def test_alpha_luma_dan_merge_alpha(sample_images):
    from PIL import Image
    src = sample_images / "src.png"
    Image.new("RGBA", (8, 8), (10, 20, 30, 200)).save(src)
    luma = alpha_luma_png(src, sample_images / "luma.png")
    with Image.open(luma) as im:
        assert im.mode == "RGB" and im.size == (8, 8)
        assert im.getpixel((0, 0)) == (200, 200, 200)
    main = sample_images / "main.png"
    Image.new("RGBA", (16, 16), (1, 2, 3, 255)).save(main)   # alpha bicubic binary
    alpha_up = sample_images / "alpha_up.png"                # "hasil pass alpha"
    Image.new("RGB", (16, 16), (77, 77, 77)).save(alpha_up)
    merge_alpha(main, alpha_up, main)
    with Image.open(main) as im:
        assert im.mode == "RGBA"
        assert im.getpixel((0, 0)) == (1, 2, 3, 77)          # alpha diganti hasil model


def test_flip_h_png(sample_images):
    from PIL import Image
    src = sample_images / "f.png"
    Image.new("RGB", (4, 2), (0, 0, 0)).save(src)
    with Image.open(src) as im:
        im.putpixel((0, 0), (255, 255, 255))
        im.save(src, "PNG")
    flipped = flip_h_png(src, sample_images / "f_flip.png")
    with Image.open(flipped) as im:
        assert im.size == (4, 2)
        assert im.getpixel((3, 0)) == (255, 255, 255)        # cermin horizontal
        assert im.getpixel((0, 0)) == (0, 0, 0)


def test_blend_flipped_rata_rata_dua_pass(sample_images):
    # Pass cermin di-unflip dulu (white (3,0) → (0,0)) baru dirata-rata:
    # (100 + 200) / 2 = 150 di posisi (0,0).
    from PIL import Image
    main = sample_images / "f.png"
    flip = sample_images / "f_flip.png"
    Image.new("RGB", (4, 2), (0, 0, 0)).save(main)
    with Image.open(main) as im:
        im.putpixel((0, 0), (100, 100, 100))
        im.save(main, "PNG")
    Image.new("RGB", (4, 2), (0, 0, 0)).save(flip)
    with Image.open(flip) as im:
        im.putpixel((3, 0), (200, 200, 200))
        im.save(flip, "PNG")
    blend_flipped(main, flip)
    with Image.open(main) as im:
        assert im.size == (4, 2)
        px = im.getpixel((0, 0))
        assert all(abs(c - 150) <= 1 for c in px)
        assert im.getpixel((1, 0)) == (0, 0, 0)              # piksel lain tetap 0


def test_blend_flipped_dimensi_beda_tetap_gabung(sample_images):
    from PIL import Image
    main = sample_images / "m.png"
    flip = sample_images / "fl.png"
    Image.new("RGB", (4, 4), (0, 0, 0)).save(main)
    Image.new("RGB", (8, 8), (200, 200, 200)).save(flip)
    blend_flipped(main, flip)
    with Image.open(main) as im:
        assert im.size == (4, 4)
        assert im.getpixel((0, 0))[0] > 0                    # ter-blend, tidak crash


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
