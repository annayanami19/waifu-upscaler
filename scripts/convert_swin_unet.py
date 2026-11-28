"""Konversi model swin_unet (nunif/waifu2x) → ncnn untuk engine realesrgan.

Paritas unlimited.waifu2x.net: model art / art scan / photo (swin_unet) dan
art (swin_unet_v3) dikonversi sekali dari PyTorch → TorchScript → pnnx → ncnn,
lalu dijalankan binary realesrgan-ncnn-vulkan yang sudah ada di tools/ (GPU
Vulkan apa pun). Konversi sendiri memakai torch CPU — tidak butuh GPU tertentu.

Pemakaian (dari root repo):
  python scripts/convert_swin_unet.py setup            # env terisolasi + unduhan (±GB, sekali)
  python scripts/convert_swin_unet.py poc              # gerbang POC: 1 model + verifikasi numerik
  python scripts/convert_swin_unet.py convert [--only SUBSTR] [--force] [--dry-run]
  python scripts/convert_swin_unet.py verify --id swinunet-photo-n0
  python scripts/convert_swin_unet.py cleanup          # hapus env terisolasi

Konvensi nama output (dibaca scanner model di app/engines.py):
  swinunet-{art|photo|scan}[-n{0-3}].param      → 4x native (UI tawarkan skala 1-4 emulasi)
  swinunet3-art[-n{0-3}]-x2.param               → 2x native (swin_unet_v3 tanpa checkpoint 4x)

Semantik TTA/alpha tidak tersentuh di sini (level & pass diatur aplikasi).
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

WORK_DIR = REPO / "tools" / "_convert_env"
OUT_DIR = REPO / "tools" / "models"
NUNIF_REPO = "https://github.com/nagadomi/nunif.git"
PNNX_RELEASE_API = "https://api.github.com/repos/pnnx/pnnx/releases/latest"
TORCH_CPU_INDEX = "https://download.pytorch.org/whl/cpu"

# Rencana konversi: (checkpoint relatif di pretrained_models, id output, skala native)
# sumber nama checkpoint: waifu2x/utils.py + export_onnx.py (nunif).
PLAN = []
for style in ("art", "photo", "art_scan"):
    prefix = {"art": "swinunet-art", "photo": "swinunet-photo", "art_scan": "swinunet-scan"}[style]
    sub = {"art": "swin_unet/art", "photo": "swin_unet/photo", "art_scan": "swin_unet/art_scan"}[style]
    for n in range(4):
        PLAN.append((f"{sub}/noise{n}_scale4x.pth", f"{prefix}-n{n}", 4))
    PLAN.append((f"{sub}/scale4x.pth", prefix, 4))
for n in range(4):
    PLAN.append((f"swin_unet_v3/art/noise{n}_scale2x.pth", f"swinunet3-art-n{n}-x2", 2))
PLAN.append(("swin_unet_v3/art/scale2x.pth", "swinunet3-art-x2", 2))

POC_TARGET = (f"swin_unet/photo/noise0_scale4x.pth", "swinunet-photo-n0", 4)

# Gerbang kualitas POC/konversi (bandingkan output binary Vulkan vs referensi
# PyTorch CPU fp32; toleransi fp16/Vulkan).
PSNR_MIN = 28.0          # PSNR minimum ncnn vs referensi PyTorch
PSNR_TILE_MIN = 40.0     # konsistensi antar tile size (-t 128 vs -t 256)
TEST_SIZE = 128          # ukuran gambar uji (px)


# ═══════════════════════════════ worker (dijalankan venv torch) ═══════════

WORKER = r'''
"""Worker konversi — WAJIB dijalankan dengan python venv berisi torch."""
import json, sys
from pathlib import Path

work = Path(__file__).resolve().parent
nunif_root = work / "nunif"
sys.path.insert(0, str(nunif_root))


def cmd_probe():
    import waifu2x.model_dir as md
    print(json.dumps({"model_dir": str(md.MODEL_DIR)}))


def _load(pth):
    import waifu2x.models  # noqa: F401 — registrasi arsitektur waifu2x.* ke registry nunif
    from nunif.models import load_model
    model, *_ = load_model(pth)
    return model.eval().cpu()


def _probe_model(model, scale):
    """Deteksi aturan geometri model swin_unet secara empiris.

    Hasil pengukuran (swin_unet photo/art 4x): ukuran valid H memenuhi
    (H-16) % 48 == 0, dan output = (H - 16) * scale (i2i_offset 32 = pad 16
    per sisi di pemanggil nunif). Return (grid, off, c) dengan:
      H valid  ⇔ (H - off) % grid == 0
      out(H)   = (H - c) * scale
    """
    import math
    import torch
    valid = []
    for s in (64, 112, 160, 208, 256):
        try:
            with torch.no_grad():
                y = model(torch.rand(1, 3, s, s))
        except Exception:
            continue
        if int(y.shape[2]) % scale or int(y.shape[3]) % scale:
            continue
        c = s - int(y.shape[2]) // scale
        valid.append((s, c))
    if len(valid) < 2:
        raise SystemExit("deteksi geometri gagal: tidak cukup ukuran valid")
    grid = 0
    for (a, _), (b, _) in zip(valid, valid[1:]):
        grid = math.gcd(grid, b - a)
    off = valid[0][0] % grid
    c_set = {c for _s, c in valid}
    if len(c_set) != 1:
        raise SystemExit(f"deteksi geometri gagal: offset tidak konstan {c_set}")
    return grid, off, valid[0][1]


def cmd_convert(pth, out_ts, scale):
    import torch
    import torch.nn.functional as F

    model = _load(pth)
    grid, off, c = _probe_model(model, scale)

    x = torch.rand(1, 3, off + grid, off + grid)  # ukuran valid untuk trace
    with torch.no_grad():
        inner = torch.jit.trace(model, x)  # trace di ukuran valid

    class _WrapScaled(torch.nn.Module):
        """Pad dinamis ke ukuran valid ≥ H + c (binary ncnn feed tile ukuran
        apa saja — pad harus hidup di graf, bukan konstanta hasil trace),
        lalu potong hasil ke ukuran asli × scale. Setara pad/crop i2i_offset
        yang di produksi nunif dilakukan pemanggil (tiled_render)."""

        def __init__(self, m, g, o, cc, s):
            super().__init__()
            self.m = m
            self.g = g
            self.o = o
            self.cc = cc
            self.s = s

        def forward(self, x):
            h = int(x.size(2))
            w = int(x.size(3))
            kh = -(-(h + self.cc - self.o) // self.g)
            kw = -(-(w + self.cc - self.o) // self.g)
            ph = kh * self.g + self.o - h
            pw = kw * self.g + self.o - w
            if ph != 0 or pw != 0:
                x = F.pad(x, (0, pw, 0, ph), mode="replicate")
            y = self.m(x)
            return y[:, :, 0:h * self.s, 0:w * self.s]

    wrap = _WrapScaled(inner, grid, off, c, scale)
    with torch.no_grad():
        # sanity: ukuran valid & tidak valid harus menghasilkan dim benar
        assert wrap(x).shape[2] == (off + grid) * scale
        xt = torch.rand(1, 3, 100, 120)  # sengaja bukan ukuran valid
        assert wrap(xt).shape[2] == 100 * scale and wrap(xt).shape[3] == 120 * scale
        # trace murni (bukan script): pnnx menggeneralisasi dim dinamis dari
        # dua inputshape; gerbang verifikasi numerik yang menilai hasilnya
        trace_size = off + grid * 3
        ts = torch.jit.trace(wrap, torch.rand(1, 3, trace_size, trace_size))
    ts.save(out_ts)
    meta = {"grid": grid, "off": off, "c": c, "scale": scale, "trace": trace_size}
    (Path(out_ts + ".json")).write_text(json.dumps(meta), encoding="utf-8")
    print(json.dumps(meta))


def cmd_ref(pth, scale, in_png, out_png):
    """Referensi PyTorch: pad manual ke ukuran valid → forward → crop —
    sama persis dengan graf yang dikonversi."""
    import numpy as np
    import torch
    from PIL import Image

    model = _load(pth)
    grid, off, c = _probe_model(model, scale)
    img = Image.open(in_png).convert("RGB")
    arr = np.asarray(img).astype("float32") / 255.0
    x = torch.from_numpy(arr).permute(2, 0, 1).unsqueeze(0)
    h, w = int(x.shape[2]), int(x.shape[3])
    kh = -(-(h + c - off) // grid)
    kw = -(-(w + c - off) // grid)
    ph = kh * grid + off - h
    pw = kw * grid + off - w
    if ph or pw:
        x = torch.nn.functional.pad(x, (0, pw, 0, ph), mode="replicate")
    with torch.no_grad():
        y = model(x)
    y = y[:, :, 0:h * scale, 0:w * scale]
    out = (y.clamp(0, 1)[0].permute(1, 2, 0).numpy() * 255.0 + 0.5).astype("uint8")
    Image.fromarray(out).save(out_png, "PNG")


def main():
    cmd = sys.argv[1]
    if cmd == "probe":
        cmd_probe()
    elif cmd == "convert":
        cmd_convert(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    elif cmd == "ref":
        cmd_ref(sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5])
    else:
        raise SystemExit(f"perintah tidak dikenal: {cmd}")


if __name__ == "__main__":
    main()
'''


# ═══════════════════════════════ util dasar ═══════════════════════════════

def log(msg: str) -> None:
    print(msg, flush=True)


def run(cmd: list, cwd: Path = None, check=True) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None,
                          text=True, encoding="utf-8", errors="replace")
    if check and proc.returncode != 0:
        raise SystemExit(f"perintah gagal (kode {proc.returncode}): {' '.join(map(str, cmd))}")
    return proc


def venv_python() -> Path:
    return WORK_DIR / "venv" / "Scripts" / "python.exe"


def pnnx_exe() -> Path:
    cands = list(WORK_DIR.glob("pnnx*/pnnx.exe"))
    if not cands:
        raise SystemExit("pnnx.exe tidak ditemukan — jalankan stage 'setup' dahulu.")
    return cands[0]


def ensure_worker() -> None:
    """Tulis worker.py (dijalankan venv torch) — dipanggil semua stage."""
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    (WORK_DIR / "worker.py").write_text(WORKER, encoding="utf-8", newline="\n")


def pretrained_model_dir() -> Path:
    ensure_worker()
    r = subprocess.run([str(venv_python()), str(WORK_DIR / "worker.py"), "probe"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise SystemExit(f"probe model_dir gagal: {r.stderr}")
    line = [l for l in (r.stdout or "").splitlines() if l.strip().startswith("{")][-1]
    return Path(json.loads(line)["model_dir"])


def realesrgan_exe() -> Path:
    # dua layout yang disupport: exe langsung di tools/ (flat) atau di subfolder release
    cands = sorted(REPO.glob("tools/realesrgan-ncnn-vulkan*.exe")) + \
        sorted(REPO.glob("tools/realesrgan-ncnn-vulkan*/realesrgan-ncnn-vulkan.exe"))
    if not cands:
        raise SystemExit("Binary realesrgan tidak ada di tools/ — unduh lewat "
                         "menu engine aplikasi (Engine Real-ESRGAN).")
    return cands[0]


def gpu_report() -> str:
    """Deteksi otomatis GPU (informatif — konversi tetap torch CPU)."""
    try:
        r = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=10)
        if r.returncode == 0 and r.stdout.strip():
            return "NVIDIA: " + " ; ".join(r.stdout.strip().splitlines())
    except Exception:
        pass
    try:
        r = subprocess.run(["wmic", "path", "win32_VideoController", "get", "name"],
                           capture_output=True, text=True, timeout=10)
        names = [l.strip() for l in (r.stdout or "").splitlines()[1:] if l.strip()]
        if names:
            return "GPU: " + " ; ".join(names)
    except Exception:
        pass
    return "GPU: tidak terdeteksi (konversi tetap jalan di CPU)"


# ═══════════════════════════════ stage setup ═══════════════════════════════

def stage_setup() -> None:
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    log(f"== GPU terdeteksi: {gpu_report()}")
    log("(konversi memakai torch CPU — jalan di GPU apa pun; hasil akhirnya "
        "dijalankan binary Vulkan yang sudah ada)\n")

    # 1) venv terisolasi + torch CPU
    if not venv_python().is_file():
        log("== Membuat venv terisolasi (tools/_convert_env/venv)…")
        run([sys.executable, "-m", "venv", str(WORK_DIR / "venv")])
    log("== pip install torch/torchvision (CPU) + dependensi runtime nunif — unduhan ±250MB…")
    run([str(venv_python()), "-m", "pip", "install", "--quiet", "--upgrade", "pip"])
    run([str(venv_python()), "-m", "pip", "install", "--quiet",
         "torch", "torchvision", "--index-url", TORCH_CPU_INDEX])
    run([str(venv_python()), "-m", "pip", "install", "--quiet",
         "pillow", "numpy", "requests", "tqdm", "scipy", "diskcache",
         "psutil", "pyyaml", "platformdirs", "packaging", "filelock"])

    # 2) clone nunif (shallow)
    nunif = WORK_DIR / "nunif"
    if not nunif.is_dir():
        log("== Clone nunif (shallow)…")
        run(["git", "clone", "--depth", "1", NUNIF_REPO, str(nunif)])

    # 3) pnnx release terakhir (binary windows)
    if not list(WORK_DIR.glob("pnnx*/pnnx.exe")):
        log("== Mengunduh pnnx (release terakhir)…")
        req = urllib.request.Request(PNNX_RELEASE_API, headers={"User-Agent": "waifu-upscaler"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            rel = json.loads(resp.read().decode("utf-8"))
        assets = [a for a in rel.get("assets", []) if "windows" in a["name"].lower()
                  and a["name"].endswith(".zip")]
        if not assets:
            raise SystemExit("aset windows pnnx tidak ditemukan di release terakhir.")
        zip_path = WORK_DIR / assets[0]["name"]
        log(f"   {assets[0]['name']} ({assets[0]['size'] // 1048576} MB)")
        urllib.request.urlretrieve(assets[0]["browser_download_url"], zip_path)
        shutil.unpack_archive(zip_path, WORK_DIR)
        zip_path.unlink()

    # 4) pretrained models resmi (±GB — sekali, lokasi standar nunif)
    model_dir = pretrained_model_dir()
    if not (model_dir / "swin_unet").is_dir():
        log(f"== Mengunduh pretrained models nunif (zip ±GB) → {model_dir} …")
        run([str(venv_python()), "-m", "waifu2x.download_models"], cwd=nunif)
    log(f"== Pretrained models: {model_dir}")
    log("== Setup selesai.")


# ═══════════════════ konversi + verifikasi per model ══════════════════════

def make_test_image(path: Path, size: int = TEST_SIZE) -> None:
    """Gambar uji deterministik: gradien + pola (bukan polos — mewakili tekstur)."""
    from PIL import Image
    import math
    img = Image.new("RGB", (size, size))
    px = img.load()
    for y in range(size):
        for x in range(size):
            r = (x * 255) // size
            g = (y * 255) // size
            b = int(127 + 127 * math.sin(x / 7.0) * math.cos(y / 5.0))
            px[x, y] = (r, g, max(0, min(255, b)))
    img.save(path, "PNG")


def psnr(a: Path, b: Path) -> float:
    from PIL import Image
    import math
    ia = Image.open(a).convert("RGB")
    ib = Image.open(b).convert("RGB")
    if ia.size != ib.size:
        return 0.0
    pa, pb = ia.load(), ib.load()
    se = 0
    n = ia.size[0] * ia.size[1]
    for y in range(ia.size[1]):
        for x in range(ia.size[0]):
            ra, ga, ba = pa[x, y]
            rb, gb, bb = pb[x, y]
            se += (ra - rb) ** 2 + (ga - gb) ** 2 + (ba - bb) ** 2
    if se == 0:
        return 99.0
    mse = se / (n * 3)
    return 10 * math.log10(255.0 ** 2 / mse)


def convert_one(pth_rel: str, model_id: str, scale: int, force: bool) -> bool:
    """Konversi 1 checkpoint → tools/models/. True bila file siap (baru/lama)."""
    out_param = OUT_DIR / f"{model_id}.param"
    if out_param.is_file() and out_param.with_suffix(".bin").is_file() and not force:
        log(f"   [skip] {model_id} (sudah ada — pakai --force untuk ulang)")
        return True

    model_dir = pretrained_model_dir()
    pth = model_dir / pth_rel
    if not pth.is_file():
        log(f"   [lewat] {model_id}: checkpoint {pth_rel} tidak ada di pretrained zip")
        return False

    tmp = Path(tempfile.mkdtemp(prefix="wuconv_"))
    try:
        ts = tmp / f"{model_id}.ts"
        log(f"   [trace] {pth_rel} → TorchScript…")
        run([str(venv_python()), str(WORK_DIR / "worker.py"), "convert",
             str(pth), str(ts), str(scale)])

        log(f"   [pnnx ] {model_id}.ts → ncnn…")
        meta = json.loads((tmp / f"{model_id}.ts.json").read_text(encoding="utf-8"))
        tr = meta["trace"]
        run([str(pnnx_exe()), str(ts),
             f"inputshape=[1,3,{tr},{tr}]",
             f"inputshape2=[1,3,{tr + meta['grid']},{tr + meta['grid']}]"], cwd=tmp)

        param = tmp / f"{model_id}.ncnn.param"
        binf = tmp / f"{model_id}.ncnn.bin"
        if not param.is_file() or not binf.is_file():
            produced = sorted(p.name for p in tmp.glob("*.param"))
            raise SystemExit(f"pnnx tidak menghasilkan param ncnn. Yang dihasilkan: {produced}")

        rewrite_blobs(param, tmp / f"{model_id}.param")
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(tmp / f"{model_id}.param", out_param)
        shutil.copyfile(binf, OUT_DIR / f"{model_id}.bin")
        log(f"   [ok   ] {model_id} → tools/models/")
        return True
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def rewrite_blobs(src: Path, dst: Path) -> None:
    """Ganti nama blob Input → 'data' dan blob keluaran terakhir → 'output'
    (kontrak binary realesrgan-ncnn-vulkan). Parsing posisi, bukan replace global."""
    lines = src.read_text(encoding="utf-8", newline="").split("\n")
    body = []
    blob_map = {}
    for line in lines:
        toks = line.split()
        if len(toks) < 4 or not toks[2].lstrip("-").isdigit() or not toks[3].lstrip("-").isdigit():
            body.append(line)
            continue
        n_in, n_out = int(toks[2]), int(toks[3])
        if n_in + n_out == 0 or len(toks) < 4 + n_in + n_out:
            body.append(line)
            continue
        bottoms = toks[4:4 + n_in]
        tops = toks[4 + n_in:4 + n_in + n_out]
        if toks[0] == "Input":
            blob_map[tops[0]] = "data"
            tops = ["data"] + tops[1:]
        body.append((toks, bottoms, tops, 4 + n_in + n_out))
    # blob keluaran = top blob terakhir yang diproduksi baris non-Input
    last_top = None
    for entry in body:
        if isinstance(entry, list) and len(entry) == 4:
            _, _, tops, _ = entry
            if tops:
                last_top = tops[-1]
    if last_top and last_top != "data":
        blob_map[last_top] = "output"

    out_lines = []
    for entry in body:
        if isinstance(entry, list) and len(entry) == 4:
            toks, bottoms, tops, start = entry
            bottoms = [blob_map.get(b, b) for b in bottoms]
            tops = [blob_map.get(t, t) for t in tops]
            out_lines.append(" ".join(toks[:4] + bottoms + tops + toks[start:]))
        else:
            out_lines.append(entry)
    dst.write_text("\n".join(out_lines), encoding="utf-8", newline="\n")


def verify_model(model_id: str, scale: int) -> dict:
    """Verifikasi numerik: binary Vulkan (tile 128 & 256) vs referensi PyTorch CPU."""
    model_dir = pretrained_model_dir()
    pth = OUT_DIR / f"{model_id}.param"
    # temukan checkpoint sumber dari PLAN untuk referensi
    pth_rel = next((p for p, mid, _s in PLAN if mid == model_id), None)
    if pth_rel is None:
        raise SystemExit(f"id {model_id} tidak ada di PLAN")

    tmp = Path(tempfile.mkdtemp(prefix="wuver_"))
    try:
        inp = tmp / "in.png"
        make_test_image(inp)
        ref = tmp / "ref.png"
        run([str(venv_python()), str(WORK_DIR / "worker.py"), "ref",
             str(model_dir / pth_rel), str(scale), str(inp), str(ref)])

        exe = realesrgan_exe()
        res = {}
        outs = {}
        for tile in (128, 256):
            out = tmp / f"out_t{tile}.png"
            run([str(exe), "-i", str(inp), "-o", str(out),
                 "-n", model_id, "-s", str(scale), "-m", str(OUT_DIR),
                 "-t", str(tile)], check=False)
            if not out.is_file():
                res[f"t{tile}"] = {"ok": False, "error": "binary tidak menghasilkan output"}
                continue
            from PIL import Image
            w, h = Image.open(out).size
            exp = (TEST_SIZE * scale, TEST_SIZE * scale)
            entry = {"ok": (w, h) == exp, "size": [w, h], "expected": list(exp)}
            if entry["ok"]:
                entry["psnr_ref"] = round(psnr(ref, out), 2)
                outs[tile] = out
            res[f"t{tile}"] = entry
        if 128 in outs and 256 in outs:
            res["tile_psnr"] = round(psnr(outs[128], outs[256]), 2)
        res["ok"] = all(res.get(k, {}).get("ok") for k in ("t128", "t256")) and \
            res.get("t128", {}).get("psnr_ref", 0) >= PSNR_MIN and \
            res.get("tile_psnr", 0) >= PSNR_TILE_MIN
        return res
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ═══════════════════════════════ stage poc ═══════════════════════════════

def stage_poc() -> int:
    if not venv_python().is_file():
        raise SystemExit("Env belum siap — jalankan 'setup' dahulu.")
    ensure_worker()
    pth_rel, model_id, scale = POC_TARGET
    log(f"== POC: {model_id} ({pth_rel})")
    if not convert_one(pth_rel, model_id, scale, force=True):
        log("POC GAGAL: checkpoint tidak tersedia.")
        return 1
    log("== Verifikasi numerik (PSNR vs PyTorch + tile 128/256)…")
    res = verify_model(model_id, scale)
    log(json.dumps(res, indent=2))
    if res["ok"]:
        log("\nPOC LOLOS — konversi ncnn layak. Lanjut: python scripts/convert_swin_unet.py convert")
        return 0
    log("\nPOC GAGAL — jalur konversi ncnn tidak memenuhi ambang kualitas.")
    log("Fallback (jalur B): engine PyTorch nunif — deteksi GPU NVIDIA otomatis via")
    log("nvidia-smi untuk memilih wheel CUDA/CPU. Laporkan hasil di atas ke user.")
    return 1


# ═══════════════════════════════ stage convert ════════════════════════════

def stage_convert(only: str, force: bool, dry_run: bool, no_verify: bool) -> int:
    if not venv_python().is_file():
        raise SystemExit("Env belum siap — jalankan 'setup' dahulu.")
    ensure_worker()
    targets = [t for t in PLAN if not only or only in t[1]]
    if dry_run:
        log("DRY-RUN — rencana konversi (tanpa eksekusi):")
        for pth_rel, model_id, scale in targets:
            have = (OUT_DIR / f"{model_id}.param").is_file()
            log(f"  {model_id:28s} scale {scale}x  ← {pth_rel}   {'(ada)' if have else ''}")
        return 0
    log(f"== Konversi {len(targets)} checkpoint (torch CPU + pnnx)…")
    ok = []
    for pth_rel, model_id, scale in targets:
        if convert_one(pth_rel, model_id, scale, force):
            ok.append((model_id, scale))
    log(f"\n== Verifikasi {len(ok)} model (binary Vulkan vs PyTorch)…")
    failed = []
    for model_id, scale in ok:
        res = verify_model(model_id, scale)
        status = "OK " if res["ok"] else "GAGAL"
        log(f"  [{status}] {model_id:28s} psnr_ref={res.get('t128', {}).get('psnr_ref')} "
            f"tile_psnr={res.get('tile_psnr')}")
        if not res["ok"]:
            failed.append(model_id)
    log(f"\n== Selesai: {len(ok) - len(failed)} lolos, {len(failed)} gagal")
    if failed:
        log("Model gagal (file tetap tersimpan, tapi di bawah ambang): " + ", ".join(failed))
        return 1
    log("Semua model siap dipakai — buka aplikasi, pilih engine Real-ESRGAN.")
    return 0


# ═══════════════════════════════ stage lainnya ════════════════════════════

def stage_verify(model_id: str) -> int:
    scale = next((s for _p, mid, s in PLAN if mid == model_id), None)
    if scale is None:
        raise SystemExit(f"id {model_id} tidak ada di PLAN")
    res = verify_model(model_id, scale)
    log(json.dumps(res, indent=2))
    return 0 if res["ok"] else 1


def stage_cleanup() -> None:
    if WORK_DIR.is_dir():
        shutil.rmtree(WORK_DIR)
        log(f"Terhapus: {WORK_DIR}")
    else:
        log("Tidak ada env terisolasi.")
    log("Pretrained models nunif (folder home/waifu2x) TIDAK dihapus — hapus manual bila perlu.")


# ═══════════════════════════════ CLI ══════════════════════════════════════

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="stage", required=True)
    sub.add_parser("setup", help="venv torch CPU + clone nunif + pnnx + pretrained models")
    sub.add_parser("poc", help="gerbang POC: konversi 1 model + verifikasi numerik")
    p_conv = sub.add_parser("convert", help="konversi massal sesuai PLAN + verifikasi")
    p_conv.add_argument("--only", default="", help="substring id model (mis. 'photo')")
    p_conv.add_argument("--force", action="store_true", help="konversi ulang yang sudah ada")
    p_conv.add_argument("--dry-run", action="store_true", help="tampilkan rencana saja")
    p_conv.add_argument("--no-verify", action="store_true", help="lewati verifikasi numerik")
    p_ver = sub.add_parser("verify", help="verifikasi ulang satu model")
    p_ver.add_argument("--id", required=True)
    sub.add_parser("cleanup", help="hapus env terisolasi (tools/_convert_env)")
    args = ap.parse_args()

    if args.stage == "setup":
        stage_setup()
        return 0
    if args.stage == "poc":
        return stage_poc()
    if args.stage == "convert":
        return stage_convert(args.only, args.force, args.dry_run, args.no_verify)
    if args.stage == "verify":
        return stage_verify(args.id)
    if args.stage == "cleanup":
        stage_cleanup()
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
