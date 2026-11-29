"""Runner engine Swin (ONNX) — dijalankan aplikasi sebagai subprocess.

Argumen:
  python -I app/swin_runner.py -i IN -o OUT --model M.onnx --scale N [--tta 4] [--tile 256]
      [--throttle-ms N] [--gpu auto|cpu|wgpu:{N}]

Progres dicetak "42.00%" per tile (di-parse run_engine). Pembatalan lewat
terminate() dari watcher run_engine; tidak perlu protokol khusus.

Tiling: tile 256 px, overlap 24 px, feather-blend linear pada margin kiri/atas
tiap tile (kanvas + akumulasi bobot, dinormalisasi di akhir). Padding ke
ukuran valid memakai geometri {model}.meta.json (grid/off/c; default
48/16/16). Alpha input: RGB di-upscale model, alpha di-resize bicubic ×scale
lalu ditempel kembali (paritas perilaku alpha binary ncnn).

GPU: --gpu auto|cpu|wgpu:{N}. auto = WebGPU EP (plugin onnxruntime-ep-webgpu,
Dawn → D3D12; mendukung iGPU maupun GPU diskrit), pilih diskrit dulu bila
ada; gagal apa pun → fallback CPU. --list-devices mencetak JSON daftar
device WebGPU untuk dropdown GPU di UI.

--throttle-ms: jeda (milidetik) antar tile — mode "GPU hemat" ala
unlimited.waifu2x.net yang menyisipkan napas event-loop antar tile; GPU tidak
menyatu 100% (lebih adem) dengan konsekuensi total ±throttle_ms per tile.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path


def _load_webgpu_devices():
    """Daftar device WebGPU [(id, nama, vendor, diskrit)] — None bila plugin
    onnxruntime-ep-webgpu tidak terpasang; [] bila terpasang tapi tak ada GPU."""
    try:
        import onnxruntime as ort
        import onnxruntime_ep_webgpu as webgpu_ep

        ort.set_default_logger_severity(3)
        ort.register_execution_provider_library("swin_wgpu", webgpu_ep.get_library_path())
        devs = [d for d in ort.get_ep_devices() if d.ep_name == webgpu_ep.get_ep_name()]
    except Exception:
        return None
    out = []
    for i, d in enumerate(devs):
        hw = getattr(d, "device", None)
        meta = dict(getattr(hw, "metadata", None) or {})
        vendor = str(getattr(hw, "vendor", "") or meta.get("vendor", "") or "")
        out.append({
            "id": f"wgpu:{i}",
            "name": str(meta.get("Description") or vendor or "GPU"),
            "vendor": vendor,
            "discrete": str(meta.get("Discrete")) == "1",
        })
    return out


def _make_session(model_path, gpu):
    """InferenceSession + label provider. gpu: cpu | auto | wgpu:{N}.
    Kegagalan WebGPU apa pun (plugin absen, device tidak ada, init gagal)
    jatuh ke CPU — antrean tidak boleh mati gara-gara GPU."""
    import onnxruntime as ort

    ort.set_default_logger_severity(3)  # senyapkan noise 'fallback to CPU for node X'
    if gpu == "cpu":
        return ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"]), "CPU"
    try:
        import onnxruntime_ep_webgpu as webgpu_ep

        ort.register_execution_provider_library("swin_wgpu", webgpu_ep.get_library_path())
        devs = [d for d in ort.get_ep_devices() if d.ep_name == webgpu_ep.get_ep_name()]
        if not devs:
            raise RuntimeError("tidak ada device WebGPU")
        if gpu.startswith("wgpu:"):
            idx = int(gpu.split(":", 1)[1])
            if not 0 <= idx < len(devs):
                raise RuntimeError(f"device {gpu} tidak ada")
            dev = devs[idx]
            hw = getattr(dev, "device", None)
            meta = dict(getattr(hw, "metadata", None) or {})
            label = str(meta.get("Description") or "WebGPU")
        else:  # auto — diskrit dulu (urutan sama seperti --list-devices)
            def _is_discrete(d):
                hw = getattr(d, "device", None)
                return str(dict(getattr(hw, "metadata", None) or {}).get("Discrete")) == "1"

            dev = sorted(devs, key=lambda d: 0 if _is_discrete(d) else 1)[0]
            hw = getattr(dev, "device", None)
            meta = dict(getattr(hw, "metadata", None) or {})
            label = str(meta.get("Description") or "WebGPU")
        so = ort.SessionOptions()
        so.add_provider_for_devices([dev], {})
        sess = ort.InferenceSession(str(model_path), sess_options=so)
        return sess, f"WebGPU · {label}"
    except Exception as exc:
        print(f"# WebGPU tidak dipakai ({exc}) — fallback CPU", flush=True)
        return ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"]), "CPU"


def main() -> int:
    ap = argparse.ArgumentParser(description="Runner ONNX engine Swin")
    ap.add_argument("-i", "--input")
    ap.add_argument("-o", "--output")
    ap.add_argument("--model")
    ap.add_argument("--scale", type=int, default=4)
    ap.add_argument("--tta", type=int, default=0)
    ap.add_argument("--tile", type=int, default=256)
    ap.add_argument("--throttle-ms", type=int, default=0, dest="throttle_ms",
                    help="jeda ms antar tile (GPU hemat); 0 = mati")
    ap.add_argument("--gpu", default="auto", help="cpu | auto | wgpu:{N}")
    ap.add_argument("--list-devices", action="store_true",
                    help="cetak JSON daftar device WebGPU lalu keluar")
    args = ap.parse_args()

    if args.list_devices:
        print(json.dumps({"devices": _load_webgpu_devices() or []}), flush=True)
        return 0

    if not args.input or not args.output or not args.model:
        ap.error("-i/-o/--model wajib tanpa --list-devices")
    import numpy as np
    import onnxruntime as ort
    from PIL import Image

    model_path = Path(args.model)
    grid, off, c = 48, 16, 16
    meta_p = model_path.with_suffix(".meta.json")
    if meta_p.is_file():
        m = json.loads(meta_p.read_text(encoding="utf-8"))
        grid, off, c = int(m["grid"]), int(m["off"]), int(m["c"])

    sess, provider_label = _make_session(model_path, args.gpu)
    print(f"provider: {provider_label}", flush=True)
    iname = sess.get_inputs()[0].name
    on_cpu = provider_label == "CPU"

    img = Image.open(args.input)
    img.load()
    alpha = None
    if "A" in img.getbands():
        alpha = img.getchannel("A")
        img = img.convert("RGB")
    arr = np.asarray(img).astype(np.float32) / 255.0
    arr = np.transpose(arr, (2, 0, 1))  # HWC → CHW (format input ONNX)

    h, w = int(arr.shape[1]), int(arr.shape[2])
    out_h, out_w = h * args.scale, w * args.scale
    T = args.tile
    M = 24
    step = T - M

    canvas = np.zeros((3, out_h, out_w), dtype=np.float64)
    weight = np.zeros((1, out_h, out_w), dtype=np.float32)

    anchors_y = list(range(0, h, step)) or [0]
    anchors_x = list(range(0, w, step)) or [0]
    tiles = [(y0, x0) for y0 in anchors_y for x0 in anchors_x]
    total = len(tiles) * (2 if args.tta == 4 else 1)
    done = 0

    def run_ort(tile: np.ndarray) -> np.ndarray:
        th, tw = int(tile.shape[1]), int(tile.shape[2])
        kh = -(-(th + c - off) // grid)
        kw = -(-(tw + c - off) // grid)
        ph, pw = kh * grid + off - th, kw * grid + off - tw
        xp = np.pad(tile, ((0, 0), (0, ph), (0, pw)), mode="edge") if (ph or pw) else tile
        nonlocal sess, iname, on_cpu
        try:
            out = sess.run(None, {iname: xp[None]})[0][0]
        except Exception as exc:
            # Dawn mengompilasi pipeline shader secara lazy saat run pertama,
            # jadi kegagalan WebGPU bisa lolos dari try/except _make_session
            # (mis. "DXC compile failed") — jatuh ke CPU agar antrean tetap jalan.
            if on_cpu:
                raise
            print(f"# WebGPU gagal saat inferensi ({exc}) — fallback CPU", flush=True)
            print("provider: CPU (fallback dari WebGPU)", flush=True)
            sess = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
            iname = sess.get_inputs()[0].name
            on_cpu = True
            out = sess.run(None, {iname: xp[None]})[0][0]
        return out[:, 0:th * args.scale, 0:tw * args.scale]

    def run_tta4(tile):
        outs = []
        for k in range(4):
            # CHW: rotasi wajib di plane H×W — axes default (0,1) malah merotasi
            # C×H sehingga channel pindah ke index 0 (input tak valid untuk model).
            a = np.rot90(tile, k, axes=(1, 2))
            for flipped in (False, True):
                v = a[:, :, ::-1] if flipped else a
                r = run_ort(np.ascontiguousarray(v))
                if flipped:
                    r = r[:, :, ::-1]
                outs.append(np.rot90(r, -k, axes=(1, 2)))
        return np.mean(outs, axis=0)

    for y0, x0 in tiles:
        tile = arr[:, y0:y0 + T, x0:x0 + T]
        th, tw = int(tile.shape[1]), int(tile.shape[2])
        if (th, tw) != (T, T):
            tile = np.pad(tile, ((0, 0), (0, T - th), (0, T - tw)), mode="edge")
        res = run_tta4(tile) if args.tta == 4 else run_ort(tile)
        dy, dx = y0 * args.scale, x0 * args.scale
        dh = min(step * args.scale, out_h - dy)
        dw = min(step * args.scale, out_w - dx)
        wgt = np.ones((1, dh, dw), dtype=np.float32)
        if y0 > 0:
            m_px = min(M * args.scale, dh)
            ramp = np.linspace(0.0, 1.0, m_px + 2)[1:-1]
            wgt[:, 0:m_px, :] *= ramp[None, :, None]
        if x0 > 0:
            m_px = min(M * args.scale, dw)
            ramp = np.linspace(0.0, 1.0, m_px + 2)[1:-1]
            wgt[:, :, 0:m_px] *= ramp[None, None, :]
        canvas[:, dy:dy + dh, dx:dx + dw] += res[:, 0:dh, 0:dw] * wgt
        weight[:, dy:dy + dh, dx:dx + dw] += wgt
        done += 1
        print(f"{done / total * 100:.2f}%", flush=True)
        if args.throttle_ms > 0:
            # time.sleep(float) — Windows 10+ pakai waitable timer resolusi tinggi
            time.sleep(args.throttle_ms / 1000.0)

    final = canvas / np.maximum(weight, 1e-6)
    rgb = (np.clip(final, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)
    rgb = np.transpose(rgb, (1, 2, 0))
    out_img = Image.fromarray(rgb)
    if alpha is not None:
        a = alpha.resize((out_w, out_h), Image.BICUBIC)
        out_img = out_img.convert("RGBA")
        out_img.putalpha(a)
    out_img.save(args.output, "PNG")
    print("100.00%", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
