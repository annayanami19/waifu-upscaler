"""Ekspor checkpoint swin_unet (nunif) → ONNX dinamis untuk engine "swin".

ONNX dihasilkan dari pretrained resmi nunif memakai env terisolasi
`tools/_convert_env/` (dibuat sekali via `scripts/convert_swin_unet.py setup`).
Runtime aplikasi cukup onnxruntime CPU (general: semua PC, tanpa syarat GPU).

Pemakaian (dari root repo):
  tools/_convert_env/venv/Scripts/python.exe scripts/export_swin_onnx.py [--only SUBSTR] [--force]

Output: tools/models_onnx/{model-id}.onnx (+ {id}.meta.json berisi geometri
grid/off/c hasil verifikasi empiris — dipakai runner untuk pad/crop).

Nama id mengikuti konvensi yang sama dengan rencana konversi ncnn:
  swinunet-{art|photo|scan}[-n{0-3}]   → 4x native
  swinunet3-art[-n{0-3}]-x2            → 2x native (v3 tanpa checkpoint 4x)
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
ENV_DIR = REPO / "tools" / "_convert_env"
OUT_DIR = REPO / "tools" / "models_onnx"

PLAN = []
for style in ("art", "photo", "art_scan"):
    prefix = {"art": "swinunet-art", "photo": "swinunet-photo", "art_scan": "swinunet-scan"}[style]
    sub = {"art": "swin_unet/art", "photo": "swin_unet/photo", "art_scan": "swin_unet/art_scan"}[style]
    for n in range(4):
        PLAN.append((f"{sub}/noise{n}_scale4x.pth", f"{prefix}-n{n}", 4))
    PLAN.append((f"{sub}/scale4x.pth", prefix, 4))
# art punya checkpoint 2x & 1x asli → skala native (v3 juga punya 1x)
for n in range(4):
    PLAN.append((f"swin_unet/art/noise{n}_scale2x.pth", f"swinunet-art-n{n}-x2", 2))
PLAN.append(("swin_unet/art/scale2x.pth", "swinunet-art-x2", 2))
for n in range(4):
    PLAN.append((f"swin_unet/art/noise{n}.pth", f"swinunet-art-n{n}-x1", 1))
for n in range(4):
    PLAN.append((f"swin_unet_v3/art/noise{n}_scale2x.pth", f"swinunet3-art-n{n}-x2", 2))
for n in range(4):
    PLAN.append((f"swin_unet_v3/art/noise{n}.pth", f"swinunet3-art-n{n}-x1", 1))
PLAN.append(("swin_unet_v3/art/scale2x.pth", "swinunet3-art-x2", 2))

WORKER = r'''
"""Dijalankan venv _convert_env (berisi torch + onnxruntime)."""
import json, math, sys
from pathlib import Path

work = Path(__file__).resolve().parent
sys.path.insert(0, str(work / "nunif"))


def _load(pth):
    import waifu2x.models  # noqa: F401 — registrasi arsitektur
    from nunif.models import load_model
    model, *_ = load_model(pth)
    model = model.eval().cpu()
    return model


def _probe(model, scale):
    """Geometri empiris: H valid ⇔ (H-off) % grid == 0 ; out = (H-c)*scale."""
    import torch
    valid = []
    for s in (64, 112, 160, 208, 256):
        try:
            with torch.no_grad():
                y = model(torch.rand(1, 3, s, s))
        except Exception:
            continue
        if int(y.shape[2]) % scale:
            continue
        valid.append((s, s - int(y.shape[2]) // scale))
    if len(valid) < 2:
        raise SystemExit("deteksi geometri gagal")
    g = 0
    for (a, _), (b, _) in zip(valid, valid[1:]):
        g = math.gcd(g, b - a)
    off = valid[0][0] % g
    cs = {c for _s, c in valid}
    if len(cs) != 1:
        raise SystemExit("offset geometri tidak konstan")
    return g, off, valid[0][1]


def cmd_export(pth, scale, out_onnx, out_meta, tta_style):
    import torch
    import onnxruntime as ort

    model = _load(pth)
    if hasattr(model, "mode") and tta_style in ("photo", "art_scan"):
        model.mode = "bicubic_onnx"   # pola resmi export_onnx.py nunif
    model.export_onnx(str(out_onnx))

    grid, off, c = _probe(model, scale)
    meta = {"grid": grid, "off": off, "c": c, "scale": scale}
    Path(out_meta).write_text(json.dumps(meta), encoding="utf-8", newline="\n")

    # verifikasi: ONNX vs PyTorch pada 1 ukuran non-valid
    import numpy as np
    sess = ort.InferenceSession(str(out_onnx), providers=["CPUExecutionProvider"])
    iname = sess.get_inputs()[0].name
    h, w = 100, 120
    kh = -(-(h + c - off) // grid); kw = -(-(w + c - off) // grid)
    ph, pw = kh * grid + off - h, kw * grid + off - w
    x = torch.rand(1, 3, h, w)
    xp = torch.nn.functional.pad(x, (0, pw, 0, ph), mode="replicate") if (ph or pw) else x
    with torch.no_grad():
        ref = model(xp)[:, :, 0:h * scale, 0:w * scale]
    out = torch.from_numpy(sess.run(None, {iname: xp.numpy()})[0])[:, :, 0:h * scale, 0:w * scale]
    mse = torch.mean((ref.float() - out.float()) ** 2).item()
    psnr = 99.0 if mse == 0 else 10 * math.log10(1.0 / mse)
    if psnr < 40:
        raise SystemExit(f"verifikasi gagal: PSNR {psnr:.2f}")
    print(json.dumps({"psnr": round(psnr, 2), **meta}), flush=True)


def main():
    cmd, pth, scale, out_onnx, out_meta, style = sys.argv[1:7]
    cmd_export(pth, int(scale), out_onnx, out_meta, style)


if __name__ == "__main__":
    main()
'''


def ensure_worker() -> None:
    ENV_DIR.mkdir(parents=True, exist_ok=True)
    (ENV_DIR / "export_worker.py").write_text(WORKER, encoding="utf-8", newline="\n")


def venv_python() -> Path:
    return ENV_DIR / "venv" / "Scripts" / "python.exe"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", default="", help="substring id model")
    ap.add_argument("--force", action="store_true", help="ekspor ulang yang sudah ada")
    args = ap.parse_args()

    if not venv_python().is_file():
        print("Env belum siap — jalankan dahulu: scripts/convert_swin_unet.py setup", file=sys.stderr)
        return 1
    ensure_worker()
    model_dir = ENV_DIR / "nunif" / "waifu2x" / "pretrained_models"
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    ok = 0
    for rel, mid, scale in PLAN:
        if args.only and args.only not in mid:
            continue
        out_onnx = OUT_DIR / f"{mid}.onnx"
        out_meta = OUT_DIR / f"{mid}.meta.json"
        if out_onnx.is_file() and out_meta.is_file() and not args.force:
            print(f"[skip] {mid}")
            ok += 1
            continue
        pth = model_dir / rel
        if not pth.is_file():
            print(f"[lewat] {mid}: checkpoint {rel} tidak ada (varian ini memang tidak diproduksi nunif)")
            continue
        style = "art" if mid.startswith("swinunet3") else mid.split("-")[1]
        print(f"[ekspor] {mid} <- {rel} ...", flush=True)
        r = subprocess.run([str(venv_python()), str(ENV_DIR / "export_worker.py"),
                            "export", str(pth), str(scale), str(out_onnx), str(out_meta), style],
                           text=True, encoding="utf-8", errors="replace")
        if r.returncode == 0:
            ok += 1
        else:
            print(f"[GAGAL] {mid}")
    print(f"Selesai: {ok}/{len(PLAN)} model ONNX siap di {OUT_DIR}")
    return 0 if ok == len(PLAN) else 1


if __name__ == "__main__":
    sys.exit(main())
