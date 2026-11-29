"""Integrasi engine upscaler ncnn-Vulkan: waifu2x, Real-CUGAN, Real-ESRGAN.

Opsi model/skala/denoise TIDAK di-hardcode: semuanya dipindai dari file model
yang benar-benar ada di folder tools/, mengikuti aturan penamaan file di source
resmi tiap engine (nihui/waifu2x-ncnn-vulkan, nihui/realcugan-ncnn-vulkan,
xinntao/Real-ESRGAN-ncnn-vulkan). Dengan begitu aplikasi tidak pernah
menawarkan kombinasi yang tidak ada — penyebab umum kegagalan saat Start.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"

# Format yang langsung diterima engine; selain itu dikonversi ke PNG sementara.
SUPPORTED_DIRECT = {".png", ".jpg", ".jpeg", ".webp"}

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

_PERCENT_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")

# Petunjuk tambahan saat engine gagal (dicocokkan ke pesan keluarannya).
# Urutan penting: hint spesifik dulu — pola generik di belakang jangan menelan
# error lain (kasus nyata: "DXC compile failed ... E_FAIL" sempat salah
# dilabeli "file model tidak ditemukan" gara-gara pola "failed").
_FAIL_HINTS = (
    (("vkenumeratephysicaldevices", "vkcreateinstance", "no vulkan", "vulkan device"),
     "Vulkan tidak tersedia. Perbarui driver GPU, atau pilih mode CPU (sangat lambat) di pengaturan GPU."),
    (("dxc compile failed", "webgpu compute pipeline"),
     "Gagal kompilasi shader WebGPU di GPU terpilih (bug driver/kompilator DXC). "
     "Perbarui driver GPU, coba GPU lain di pengaturan, atau pakai mode CPU."),
    (("invalid gpu device",),
     "GPU yang dipilih tidak tersedia — pilih 'Auto' di pengaturan GPU."),
    (("decode image", "failed to open"),
     "File gambar tidak bisa dibaca. Coba simpan ulang sebagai PNG/JPG."),
    (("no such file", "not found"),
     "File model tidak ditemukan — pilih kombinasi model/skala/denoise lain."),
)


class EngineError(RuntimeError):
    """Kegagalan menjalankan engine upscaler."""


class TaskCancelled(RuntimeError):
    """Antrean dibatalkan oleh pengguna."""


@dataclass(frozen=True)
class ModelSpec:
    """Satu model: label tampilan + opsi {skala: tuple level denoise}."""

    label: str
    options: Dict[int, Tuple[int, ...]]  # tuple kosong = model tanpa opsi denoise
    category: str = "anime"  # "anime" (ilustrasi/anime) | "foto" (real manusia/objek)

    @property
    def scales(self) -> Tuple[int, ...]:
        return tuple(sorted(self.options))

    def denoise_levels(self, scale: int) -> Tuple[int, ...]:
        return tuple(self.options.get(scale, ()))


@dataclass(frozen=True)
class Engine:
    key: str
    label: str
    exe_name: str
    zip_url: str
    default_model: str
    note: str


ENGINES: Dict[str, Engine] = {
    "waifu2x": Engine(
        "waifu2x",
        "Waifu2x · klasik anime",
        "waifu2x-ncnn-vulkan.exe",
        "https://github.com/nihui/waifu2x-ncnn-vulkan/releases/download/20220728/waifu2x-ncnn-vulkan-20220728-windows.zip",
        "models-cunet",
        "Model legendaris untuk ilustrasi & anime.",
    ),
    "realcugan": Engine(
        "realcugan",
        "Real-CUGAN · anime tajam",
        "realcugan-ncnn-vulkan.exe",
        "https://github.com/nihui/realcugan-ncnn-vulkan/releases/download/20220728/realcugan-ncnn-vulkan-20220728-windows.zip",
        "models-se",
        "Kualitas tinggi khusus anime; opsi skala mengikuti model.",
    ),
    "realesrgan": Engine(
        "realesrgan",
        "Real-ESRGAN",
        "realesrgan-ncnn-vulkan.exe",
        "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-windows.zip",
        "realesr-animevideov3",
        "Sangat cepat, cocok untuk batch besar.",
    ),
    "swin": Engine(
        "swin",
        "Waifu2x Baru · Swin (ONNX)",
        "onnxruntime",  # sentinel: modul pip, bukan exe — lihat find_exe
        "",             # tanpa zip; runtime dipasang via pip (downloader.ensure_swin_runtime)
        "swinunet-art",
        "Model generasi baru (situs unlimited.waifu2x.net) — GPU via WebGPU "
        "(iGPU/GPU diskrit) otomatis, fallback CPU.",
    ),
}

# Label ramah untuk nama model (opsi tetap dipindai dari disk).
REALESRGAN_LABELS = {
    "realesr-animevideov3": "AnimeVideoV3 · super cepat (anime)",
    "realesrgan-x4plus-anime": "x4plus-anime · kualitas tinggi",
    "realesrgan-x4plus": "x4plus · umum / foto",
    "realesrnet-x4plus": "realesrnet-x4plus · restorasi foto",
    "upscayl-lite-4x": "Upscayl Lite · foto cepat",
    "upscayl-standard-4x": "Upscayl Standard · foto umum",
}
KNOWN_MODEL_LABELS = {
    "models-cunet": "CUNET · kualitas terbaik (anime)",
    "models-upconv_7_anime_style_art_rgb": "UPCONV7 anime · tercepat",
    "models-upconv_7_photo": "UPCONV7 foto · tercepat",
    "models-se": "SE · seimbang",
    "models-pro": "PRO · paling tajam",
    "models-nose": "NOSE · denoise saja",
}

# Kategori "foto": model yang dilatih untuk foto real manusia/objek
# (bukan ilustrasi/anime). Dipakai filter kategori di UI.
FOTO_MODEL_IDS = {  # realesrgan: id model (nama file .param tanpa ekstensi)
    "realesrgan-x4plus",
    "realesrnet-x4plus",
    "upscayl-lite-4x",
    "upscayl-standard-4x",
}
FOTO_FOLDER_IDS = {"models-upconv_7_photo"}  # waifu2x: nama subfolder model

# Katalog model foto yang bisa diunduh lewat dialog "Kelola model foto".
# File .param/.bin ncnn kompatibel dengan binary realesrgan-ncnn-vulkan
# official yang sudah ada di tools/ (konvensi input blob "data" — sama seperti
# model bawaan). Sumber: repo resmi upscayl/upscayl, di-pin ke satu commit
# supaya file yang diterima tidak pernah berubah tanpa sadar.
PHOTO_MODEL_REF = "a00d55fee90e0f9435d5eaa86e76700df8199af8"  # upscayl ≥ v2.15.1
PHOTO_CATALOG = {
    "upscayl-lite-4x": {
        "bin_mb": 2.4,
        "deskripsi": "Foto cepat & ringan — paling hemat, hasil mulus.",
    },
    "upscayl-standard-4x": {
        "bin_mb": 33.4,
        "deskripsi": "Foto umum berkualitas — seimbang untuk manusia & objek.",
    },
}


def photo_model_files_ready(model_id: str) -> bool:
    """True bila pasangan .param + .bin model katalog sudah ada di tools/models/."""
    base = TOOLS_DIR / "models" / model_id
    return base.with_suffix(".param").is_file() and base.with_suffix(".bin").is_file()


def swin_models_dir() -> Path:
    """Folder model ONNX engine Swin (tools/models_onnx) — dihitung saat dipanggil
    agar monkeypatch TOOLS_DIR di test tetap efektif."""
    return TOOLS_DIR / "models_onnx"


def swin_runtime_ready() -> bool:
    """True bila paket onnxruntime tersedia di env aplikasi (runner berjalan
    dengan interpreter yang sama lewat subprocess)."""
    import importlib.util
    return importlib.util.find_spec("onnxruntime") is not None


# ─── Katalog keluarga model Swin yang bisa diunduh ───
# Zip di-host di GitHub Release repo ini (tag swin-models-v1); dibuat dari
# ekspor checkpoint resmi nunif + menyertakan LICENSE MIT nagadomi.
SWIN_MODELS_RELEASE_URL = ("https://github.com/annayanami19/waifu-upscaler/"
                           "releases/download/swin-models-v1")
SWIN_MODEL_FAMILIES = {
    "art":   {"label": "SwinUNet art (anime ilustrasi)", "base": "swinunet-art.onnx",
              "size_mb": 208},
    "photo": {"label": "SwinUNet foto",                  "base": "swinunet-photo.onnx",
              "size_mb": 81},
    "scan":  {"label": "SwinUNet art scan",              "base": "swinunet-scan.onnx",
              "size_mb": 81},
    "v3":    {"label": "SwinUNet v3 art",                "base": "swinunet3-art-x2.onnx",
              "size_mb": 117},
}


def swin_family_installed(family: str) -> bool:
    """True bila file dasar keluarga sudah ada di tools/models_onnx/."""
    meta = SWIN_MODEL_FAMILIES.get(family)
    return bool(meta) and (swin_models_dir() / meta["base"]).is_file()


def swin_gpu_arg(gpu: str) -> str:
    """Normalisasi pilihan GPU user untuk runner swin: 'cpu' diteruskan;
    'wgpu:{N}' diteruskan; nilai lain/stale dari engine lain → 'auto'."""
    g = str(gpu or "").strip().lower()
    if g == "cpu" or g.startswith("wgpu:"):
        return g
    return "auto"


def swin_device_list():
    """Daftar device WebGPU via subprocess runner (--list-devices).

    Return list dict {id, name, vendor, discrete} — [] bila plugin absen/
    tidak ada GPU/terjadi error. Di-cache pemanggil (bridge)."""
    runner = Path(__file__).resolve().parent / "swin_runner.py"
    try:
        proc = subprocess.run(
            [str(sys.executable), "-I", str(runner), "--list-devices"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            creationflags=CREATE_NO_WINDOW,
        )
        start = proc.stdout.find("{")
        if start < 0:
            return []
        data = json.loads(proc.stdout[start:])
        return [d for d in data.get("devices", []) if isinstance(d, dict)]
    except Exception:
        return []

_EXE_CACHE: Dict[str, Optional[Path]] = {}


def invalidate_exe_cache() -> None:
    _EXE_CACHE.clear()


def find_exe(engine: Engine) -> Optional[Path]:
    if engine.key in _EXE_CACHE:
        return _EXE_CACHE[engine.key]
    found: Optional[Path] = None
    if engine.key == "swin":
        # "exe" engine swin = interpreter aplikasi sendiri (runner subprocess).
        # Tersedia bila paket onnxruntime sudah terpasang di env aplikasi.
        if swin_runtime_ready():
            found = Path(sys.executable)
    elif TOOLS_DIR.is_dir():
        for candidate in TOOLS_DIR.rglob(engine.exe_name):
            found = candidate
            break
    _EXE_CACHE[engine.key] = found
    return found


# ---------------------------------------------------------------------------
# Pemindaian file model — sumber kebenaran untuk opsi yang ditampilkan di UI.
#
# Aturan nama file (dari source resmi):
#   waifu2x   : noiseN_scale2.0x_model (skala 2x; skala 4 = model 2x diulang 2x),
#               noiseN_model (skala 1 / denoise-saja), scale2.0x_model (noise -1).
#   realcugan : up{S}x-{conservative|no-denoise|denoiseNx}
#               (conservative = noise -1, no-denoise = noise 0).
#   realesrgan: {nama}-x{S} untuk model bertingkat (animevideov3);
#               {nama} tanpa akhiran = 4x bawaan (x4plus dkk).

_W2X_SCALE2_RE = re.compile(r"^noise(-?\d+)_scale2\.0x_model$")
_W2X_1X_RE = re.compile(r"^noise(-?\d+)_model$")
_RC_RE = re.compile(r"^up(\d)x-(conservative|no-denoise|denoise(\d)x)$")
_ESR_SCALED_RE = re.compile(r"^(.+)-x(\d)$")

# Id model yang nama file-nya di-suffix -x{scale} OLEH BINARY (bukan oleh kita):
# binary realesrgan menambahkan -x{scale} sendiri khusus nama-nama ini.
# Id lain memakai file persis {id}.param, atau {id}-x{scale}.param bila file
# polos tidak ada (konvensi model hasil konversi, mis. swinunet3 2x native).
SUFFIX_IN_NAME_IDS = {"realesr-animevideov3"}


def realesrgan_binary_name(model_dir: Path, model_id: str, scale: int) -> str:
    """Nilai flag -n untuk binary realesrgan = nama file model di folder models/."""
    if model_id in SUFFIX_IN_NAME_IDS:
        return model_id  # binary menambahkan -x{scale} sendiri
    if (model_dir / f"{model_id}.param").is_file():
        return model_id
    return f"{model_id}-x{scale}"


def _scan_waifu2x_folder(folder: Path) -> Dict[int, Tuple[int, ...]]:
    combos: Dict[int, set] = {}
    for param in folder.glob("*.param"):
        name = param.stem
        m = _W2X_SCALE2_RE.match(name)
        if m:
            noise = int(m.group(1))
            combos.setdefault(2, set()).add(noise)
            combos.setdefault(4, set()).add(noise)  # model 2x diterapkan 2×
            continue
        m = _W2X_1X_RE.match(name)
        if m:
            combos.setdefault(1, set()).add(int(m.group(1)))
            continue
        if name == "scale2.0x_model":
            combos.setdefault(2, set()).add(-1)
            combos.setdefault(4, set()).add(-1)
    return {scale: tuple(sorted(levels)) for scale, levels in combos.items()}


def _scan_realcugan_folder(folder: Path) -> Dict[int, Tuple[int, ...]]:
    combos: Dict[int, set] = {}
    for param in folder.glob("*.param"):
        m = _RC_RE.match(param.stem)
        if not m:
            continue
        scale = int(m.group(1))
        variant = m.group(2)
        if variant == "conservative":
            noise = -1
        elif variant == "no-denoise":
            noise = 0
        else:
            noise = int(m.group(3))
        combos.setdefault(scale, set()).add(noise)
    return {scale: tuple(sorted(levels)) for scale, levels in combos.items()}


def _scan_realesrgan_models(folder: Path, suffix: str = ".param") -> Dict[str, Dict[int, Tuple[int, ...]]]:
    found: Dict[str, Dict[int, Tuple[int, ...]]] = {}
    if not folder.is_dir():
        return found
    for param in folder.glob(f"*{suffix}"):
        m = _ESR_SCALED_RE.match(param.stem)
        if m:
            found.setdefault(m.group(1), {})[int(m.group(2))] = ()
        else:
            found.setdefault(param.stem, {})[4] = ()  # x4plus: 4x bawaan
    return found


def _swinunet_label(name: str) -> Optional[str]:
    """Label ramah untuk model hasil konversi swin_unet (id tanpa akhiran -xN).

    Pola id: swinunet[3]-{art|photo|scan}[-n{0-3}] (noise 0-3 = level denoise
    yang dibake di checkpoint; tanpa -n = pure upscale tanpa denoise)."""
    m = re.match(r"^swinunet(3?)-([a-z]+?)(?:-n(\d))?$", name)
    if not m:
        return None
    v3, style, noise = m.groups()
    style_label = {"art": "art", "photo": "foto", "scan": "art scan"}.get(style, style)
    noise_part = f"noise {noise}" if noise is not None else "tanpa denoise"
    ver = " v3" if v3 else ""
    return f"SwinUNet{ver} {style_label} · {noise_part}"


# Keluarga model swin: swinunet[3]-{style}[-n{denoise}][-x{skala native}]
# Level denoise & skala TIDAK dijadikan model terpisah di UI — satu keluarga
# memakai slider Denoise yang sudah ada (file -n{N}.onnx dipilih otomatis).
_SWINUNET_FAMILY_RE = re.compile(r"^(swinunet(?:3)?-[a-z]+?)(?:-n(\d))?(?:-x(\d))?$")

_SWINUNET_STYLE_LABEL = {"art": "art", "photo": "foto", "scan": "art scan"}


def _swinunet_family_label(family: str) -> str:
    m = re.match(r"^swinunet(3?)-([a-z]+)$", family)
    if not m:
        return family
    v3, style = m.groups()
    style_label = _SWINUNET_STYLE_LABEL.get(style, style)
    return f"SwinUNet{' v3' if v3 else ''} {style_label}"


def swin_model_file(family: str, denoise: int, native_scale: int) -> Optional[str]:
    """Nama file ONNX ({id}.onnx) untuk keluarga model swin pada kombinasi
    denoise + skala native. Konvensi: tanpa -n = tanpa denoise; akhiran -x{S}
    hanya bila S != 4 (model 4x pertama tidak memakai akhiran)."""
    m = _SWINUNET_FAMILY_RE.match(family)
    if not m:
        return None  # bukan keluarga swin — pakai {id}.onnx apa adanya
    stem = family + ("" if denoise < 0 else f"-n{int(denoise)}")
    if int(native_scale) != 4:
        stem += f"-x{int(native_scale)}"
    return stem + ".onnx"


def list_models(engine: Engine) -> Dict[str, ModelSpec]:
    """Model + opsi (skala & denoise) yang benar-benar tersedia di disk."""
    exe = find_exe(engine)
    if exe is None:
        return {
            engine.default_model: ModelSpec(
                "Default bawaan (engine belum diunduh)", {2: (-1, 0, 1, 2, 3)}
            )
        }

    models: Dict[str, ModelSpec] = {}
    if engine.key == "realesrgan":
        for name, options in sorted(_scan_realesrgan_models(exe.parent / "models").items()):
            label = REALESRGAN_LABELS.get(name) or _swinunet_label(name) or name
            is_foto = name in FOTO_MODEL_IDS or name.startswith("swinunet-photo")
            models[name] = ModelSpec(
                label, options,
                category="foto" if is_foto else "anime",
            )
    elif engine.key == "swin":
        # Model ONNX hasil scripts/export_swin_onnx.py — dikelompokkan per
        # keluarga (swinunet[-3]-{style}): level denoise dipilih lewat slider
        # Denoise biasa (file -n{N}.onnx dipetakan otomatis), bukan model terpisah.
        # PENTING: akhiran -x{S} pada nama file = skala NATIVE (bukan varian
        # seperti di realesrgan), jadi nama diparse langsung tanpa diupas.
        families: Dict[str, Dict[int, set]] = {}
        d = swin_models_dir()
        for p in sorted(d.glob("*.onnx")) if d.is_dir() else ():
            m = _SWINUNET_FAMILY_RE.match(p.stem)
            if not m:  # file asing — tampilkan apa adanya tanpa opsi denoise
                models[p.stem] = ModelSpec(_swinunet_label(p.stem) or p.stem, {4: ()})
                continue
            family, n, x = m.groups()
            scale = int(x) if x else 4
            noise = int(n) if n is not None else -1  # tanpa -n = tanpa denoise
            families.setdefault(family, {}).setdefault(scale, set()).add(noise)
        for family, opts in sorted(families.items()):
            models[family] = ModelSpec(
                _swinunet_family_label(family),
                {s: tuple(sorted(lv)) for s, lv in sorted(opts.items())},
                category="foto" if family.startswith("swinunet-photo") else "anime",
            )
    else:
        scan = _scan_waifu2x_folder if engine.key == "waifu2x" else _scan_realcugan_folder
        for child in sorted(exe.parent.iterdir()):
            if not (child.is_dir() and child.name.lower().startswith("models")):
                continue
            options = scan(child)
            if not options:
                continue  # folder tak dikenali — jangan ditawarkan
            models[child.name] = ModelSpec(
                KNOWN_MODEL_LABELS.get(child.name, child.name), options,
                category="foto" if child.name in FOTO_FOLDER_IDS else "anime",
            )

    if not models:
        models = {
            engine.default_model: ModelSpec(
                KNOWN_MODEL_LABELS.get(engine.default_model, engine.default_model),
                {2: (-1, 0, 1, 2, 3)},
            )
        }
    return models


# ---------------------------------------------------------------------------
# Validasi kombinasi sebelum antrean dimulai.

def _expected_param(engine_key: str, exe: Path, model_id: str,
                    scale: int, denoise: int,
                    spec: Optional["ModelSpec"] = None) -> Tuple[Optional[Path], Optional[str]]:
    """Path file model yang diharapkan engine, mengikuti aturan nama di source-nya."""
    if engine_key == "realesrgan":
        model_dir = exe.parent / "models"
        if not model_dir.is_dir():
            return None, "Folder 'models' Real-ESRGAN tidak ditemukan di folder tools/."
        name = realesrgan_binary_name(model_dir, model_id, scale)
        return model_dir / f"{name}.param", None

    if engine_key == "swin":
        fname = swin_model_file(model_id, denoise, resolve_pass_scale(engine_key, spec, scale))
        if fname is None:
            fname = f"{model_id}.onnx"
        return swin_models_dir() / fname, None

    model_dir = exe.parent / model_id
    if not model_dir.is_dir():
        return None, f"Folder model '{model_id}' tidak ditemukan di folder tools/."

    if engine_key == "waifu2x":
        if denoise < 0:
            if scale == 1:
                return None, ("Waifu2x: denoise -1 tidak tersedia untuk skala 1x.\n"
                              "Pilih skala 2x/4x, atau denoise 0-3.")
            return model_dir / "scale2.0x_model.param", None
        if scale == 1:
            return model_dir / f"noise{denoise}_model.param", None
        return model_dir / f"noise{denoise}_scale2.0x_model.param", None

    # realcugan
    if denoise < 0:
        variant = "conservative"
    elif denoise == 0:
        variant = "no-denoise"
    else:
        variant = f"denoise{denoise}x"
    return model_dir / f"up{scale}x-{variant}.param", None


def validate_combo(engine_key: str, model_id: str, scale: int, denoise: int) -> Optional[str]:
    """Cek kombinasi engine/model/skala/denoise. Return pesan error atau None."""
    engine = ENGINES[engine_key]
    exe = find_exe(engine)
    if exe is None:
        return f"Engine '{engine.label}' belum diunduh ke folder tools/."

    spec = list_models(engine).get(model_id)
    param, err = _expected_param(engine_key, exe, model_id, scale, denoise, spec)
    if err:
        return err
    assert param is not None

    if not param.is_file():
        return (
            f"Kombinasi tidak tersedia untuk {engine.label}:\n"
            f"model '{model_id}', skala {scale}x, denoise {denoise}.\n\n"
            f"File model yang dicari: {param.name}\n\n"
            "Pilih kombinasi skala/denoise lain, atau model lain."
        )
    if engine_key != "swin" and not param.with_suffix(".bin").is_file():
        return f"File bobot model tidak lengkap: {param.with_suffix('.bin').name} tidak ditemukan."
    return None


# ---------------------------------------------------------------------------
# Eksekusi engine.

def enumerate_gpus(exe: Path) -> list:
    """Coba ambil daftar GPU dari teks bantuan engine. Return list[(id, nama)]."""
    try:
        proc = subprocess.run(
            [str(exe)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception:
        return []
    text = proc.stdout or ""
    gpus = []
    for m in re.finditer(r"gpu\s*(\d+)\s*:\s*([^\r\n]+)", text, re.IGNORECASE):
        name = m.group(2).strip().rstrip(".")
        if name:
            gpus.append((m.group(1), name))
    return gpus


def resolve_pass_scale(engine_key: str, spec: Optional["ModelSpec"],
                       scale: int) -> int:
    """Skala yang dikirim ke engine untuk kombinasi terpilih.

    Skala yang ditawarkan UI bisa lebih banyak daripada skala native model:
    permintaan non-native dijalankan di skala native terkecil yang ≥ permintaan,
    lalu hasilnya diturunkan di Python (downscale_png) — pola "Downscayl"
    Upscayl. Contoh: keluarga swinunet-art (native 1x/2x/4x) diminta 3x →
    dijalankan 4x lalu diturunkan; model fixed-4x diminta 1x-3x → dijalankan 4x.
    """
    if engine_key not in ("realesrgan", "swin") or spec is None:
        return scale
    if scale in spec.options:
        return scale
    natives = sorted(spec.scales)
    for n in natives:
        if n >= scale:
            return n
    return natives[-1] if natives else scale


def build_commands(
    engine_key: str,
    model_id: str,
    scale: int,
    denoise: int,
    tta: int,
    tile: int,
    gpu: str,
    src: Path,
    dst: Path,
    spec: Optional["ModelSpec"] = None,
    throttle_ms: int = 0,
) -> list:
    """Susun argv untuk engine terpilih. Output engine selalu PNG (re-encode dilakukan GUI).

    tta: 0 = mati, 2 = ensemble flip (diemulasi bridge dengan 2 pass), 4 = ensemble
    penuh via flag -x binary (8 transform, setara TTA=4 di unlimited.waifu2x.net).
    throttle_ms: jeda antar tile runner Swin (GPU hemat) — diabaikan engine ncnn.
    """
    engine = ENGINES[engine_key]
    exe = find_exe(engine)
    if exe is None:
        raise EngineError(f"Engine '{engine.label}' belum diunduh ke folder tools/.")

    if engine_key == "swin":
        # Runner ONNX subprocess: GPU via --gpu (auto = WebGPU diskrit dulu,
        # wgpu:{N} = device spesifik, cpu = paksa CPU); TTA 4 diteruskan
        # sebagai --tta (ensemble 8 transform di runner), TTA 2 tetap
        # diemulasi bridge lewat 2 pass flip. Denoise = pemilihan file
        # model (-n{N} dibake di checkpoint, bukan argumen engine).
        fname = swin_model_file(model_id, denoise, resolve_pass_scale(engine_key, spec, scale))
        if fname is None:
            fname = f"{model_id}.onnx"
        runner = Path(__file__).resolve().parent / "swin_runner.py"
        return [[
            str(sys.executable), "-I", str(runner),
            "-i", str(src), "-o", str(dst),
            "--model", str(swin_models_dir() / fname),
            "--scale", str(resolve_pass_scale(engine_key, spec, scale)),
            "--tta", str(int(tta)),
            "--tile", str(int(tile) if tile and int(tile) > 0 else 256),
            "--throttle-ms", str(max(0, int(throttle_ms or 0))),
            "--gpu", swin_gpu_arg(gpu),
        ]]

    common: list = []
    if gpu not in (None, "", "auto"):
        common += ["-g", str(gpu)]
    if tta == 4:
        common += ["-x"]
    common += ["-t", str(int(tile or 0))]

    if engine_key == "realesrgan":
        model_dir = exe.parent / "models"
        binary_name = realesrgan_binary_name(model_dir, model_id,
                                             resolve_pass_scale(engine_key, spec, scale))
        return [
            [
                str(exe),
                "-i", str(src),
                "-o", str(dst),
                "-n", binary_name,
                "-s", str(resolve_pass_scale(engine_key, spec, scale)),
                "-m", str(model_dir),
                *common,
            ]
        ]

    model_dir = exe.parent / model_id
    return [
        [
            str(exe),
            "-i", str(src),
            "-o", str(dst),
            "-s", str(scale),
            "-n", str(denoise),
            "-m", str(model_dir),
            *common,
        ]
    ]


def run_engine(argv: list, progress_cb: Callable[[float], None],
               cancel_event=None) -> None:
    """Jalankan satu perintah engine sambil mem-parse persentase progres.

    Pembatalan ditangani watcher thread terpisah yang memantau cancel_event
    setiap 50 ms — terminate() segera dieksekusi walau engine sedang lama
    tidak mencetak apa pun (perbaikan delay tombol Batalkan versi tkinter
    yang dulu hanya mengecek cancel saat baris stdout baru masuk).
    """
    try:
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )
    except OSError as exc:
        raise EngineError(f"Gagal menjalankan engine: {exc}")

    cancelled = threading.Event()

    def _cancel_watcher() -> None:
        while proc.poll() is None:
            if cancel_event is not None and cancel_event.is_set():
                cancelled.set()
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                return
            time.sleep(0.05)

    watcher = threading.Thread(target=_cancel_watcher, daemon=True)
    watcher.start()

    tail: deque = deque(maxlen=12)
    try:
        for line in proc.stdout:  # type: ignore[union-attr]
            line = line.strip()
            if not line:
                continue
            tail.append(line)
            m = _PERCENT_RE.search(line)
            if m:
                try:
                    progress_cb(min(99.5, float(m.group(1))))
                except Exception:
                    pass
        try:
            proc.wait(timeout=120)
        except Exception:
            pass
    finally:
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except Exception:
                pass

    if cancelled.is_set():
        raise TaskCancelled()
    if proc.returncode != 0:
        msg = "\n".join(tail) or f"engine keluar dengan kode {proc.returncode}"
        low = msg.lower()
        for needles, hint in _FAIL_HINTS:
            if any(n in low for n in needles):
                msg += f"\nCatatan: {hint}"
                break
        raise EngineError(msg)
    progress_cb(100.0)


def prepare_input(src: Path, tmpdir: Path) -> Path:
    """Format selain png/jpg/webp dikonversi dulu ke PNG sementara."""
    if src.suffix.lower() in SUPPORTED_DIRECT:
        return src
    img = Image.open(src)
    img.load()
    out = tmpdir / (src.stem + ".png")
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() or img.mode == "P" else "RGB")
    img.save(out, "PNG")
    return out


def downscale_png(png_path: Path, factor: float) -> None:
    """Turunkan ukuran PNG hasil engine sebesar factor (0 < factor < 1).

    Emulasi skala ala Upscayl ("Downscayl"): inferensi dijalankan di skala
    native model, hasil 4x diturunkan LANCZOS ke skala yang diminta user.
    Disimpan in-place; tidak mengubah format (tetap PNG untuk re-encode GUI).
    """
    if not (0.0 < factor < 1.0):
        return
    img = Image.open(png_path)
    img.load()
    w = max(1, round(img.width * factor))
    h = max(1, round(img.height * factor))
    if (w, h) == img.size:
        return
    img = img.resize((w, h), Image.Resampling.LANCZOS)
    img.save(png_path, "PNG")


def encode_output(png_path: Path, out: Path, fmt: str, quality: int) -> None:
    """PNG hasil engine di-encode ulang ke jpg/webp (kualitas terkontrol, alpha diratakan)."""
    img = Image.open(png_path)
    img.load()
    if fmt == "jpg":
        if img.mode != "RGB":
            if "A" in img.getbands():
                rgba = img.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[-1])
                img = bg
            else:
                img = img.convert("RGB")
        img.save(out, "JPEG", quality=int(quality), optimize=True)
    elif fmt == "webp":
        img.save(out, "WEBP", quality=int(quality))
    else:
        img.save(out, "PNG")


def move_file(src: Path, dst: Path) -> None:
    shutil.move(str(src), str(dst))


# ═══════════════ TTA 2 (ensemble flip) & Alpha Auto (paritas
# unlimited.waifu2x.net) — pass tambahan diorkestrasi bridge._process_one ════

def normalize_tta(v) -> int:
    """Normalisasi nilai tta dari config/UI: bool lama → 0/4, selainnya → int 0/2/4."""
    if isinstance(v, bool):
        return 4 if v else 0
    try:
        return 4 if int(v) == 4 else (2 if int(v) == 2 else 0)
    except (TypeError, ValueError):
        return 0


def flip_h_png(src: Path, dst: Path) -> Path:
    """Cermin horizontal PNG → Path hasil (untuk pass kedua ensemble TTA 2)."""
    img = Image.open(src)
    img.load()
    img.transpose(Image.FLIP_LEFT_RIGHT).save(dst, "PNG")
    return dst


def blend_flipped(main_png: Path, flip_png: Path) -> None:
    """Unflip hasil pass cermin lalu rata-ratakan ke pass utama (in-place).

    Kedua PNG dijamin berdimensi sama (input beda, engine sama)."""
    img = Image.open(main_png)
    img.load()
    mir = Image.open(flip_png)
    mir.load()
    mir = mir.transpose(Image.FLIP_LEFT_RIGHT)
    if mir.size != img.size:
        mir = mir.resize(img.size, Image.Resampling.LANCZOS)
    blended = Image.blend(img, mir, 0.5)
    blended.save(main_png, "PNG")


def has_transparency(png_path: Path) -> bool:
    """True bila PNG/WebP punya kanal alpha yang benar-benar terpakai (ada piksel
    transparan/benar-benar transparan parsial). Alpha penuh 255 = tidak perlu pass."""
    try:
        img = Image.open(png_path)
        img.load()
    except Exception:
        return False
    if img.mode == "P":
        img = img.convert("RGBA")
    if "A" not in img.getbands():
        return False
    lo, _hi = img.getchannel("A").getextrema()
    return lo < 255


def alpha_luma_png(png_path: Path, out_path: Path) -> Path:
    """Ekstrak kanal alpha jadi PNG grayscale-RGB (alpha→luminansi) agar bisa
    di-upscale engine yang hanya menerima input 3 kanal — pola yang sama dipakai
    waifu2x asli untuk memproses alpha lewat model."""
    img = Image.open(png_path)
    img.load()
    if img.mode == "P":
        img = img.convert("RGBA")
    luma = img.getchannel("A").convert("RGB")
    luma.save(out_path, "PNG")
    return out_path


def merge_alpha(main_png: Path, alpha_png: Path, dst_png: Path) -> None:
    """Gabungkan: RGB dari hasil pass utama + alpha dari hasil pass alpha.

    Kanal alpha hasil engine (bicubic binary) diganti dengan hasil upscale model
    (channel R dari alpha_png). Dimensi disamakan bila beda tipis (downscale emulasi)."""
    img = Image.open(main_png)
    img.load()
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    alpha = Image.open(alpha_png)
    alpha.load()
    if alpha.size != img.size:
        alpha = alpha.resize(img.size, Image.Resampling.LANCZOS)
    img.putalpha(alpha.getchannel("R"))
    img.save(dst_png, "PNG")
