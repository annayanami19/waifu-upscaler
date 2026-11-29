"""Bridge pywebview — jembatan antara UI HTML (app/ui/) dan logika aplikasi.

Semua method publik (tanpa awalan _) dipanggil dari JavaScript lewat
`window.pywebview.api.<method>(...)` (mode desktop) atau POST /api/<method>
(mode HTTP --serve untuk pengujian di browser). Hasil dikembalikan sebagai
dict sederhana; event asinkron didorong ke UI lewat window.__pushEvent().

Prinsip yang dipertahankan dari gui.py lama:
  worker thread terpisah + antrean event — UI tidak pernah memblokir.
Penyempurnaan atas versi tkinter:
  - pembatalan antrean instan (watcher thread memantau cancel_event dan
    langsung terminate() subprocess tanpa menunggu baris stdout berikutnya);
  - thumbnail & pratinjau dikirim sebagai data-URI base64 agar bekerja di
    desktop maupun mode HTTP tanpa file-server tambahan.
"""
from __future__ import annotations

import base64
import io
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional

from PIL import Image, ImageOps

from . import APP_NAME, APP_VERSION
from .config import (
    ASSETS_DIR,
    DEFAULTS,
    OUTPUT_DIR,
    ROOT_DIR,
    load_config,
    save_config,
)
from .downloader import (DownloadCancelled, download_model, download_swin_family,
                         download_zip, ensure_swin_runtime)
from .engines import (
    ENGINES,
    PHOTO_CATALOG,
    REALESRGAN_LABELS,
    SWIN_MODEL_FAMILIES,
    EngineError,
    TaskCancelled,
    alpha_luma_png,
    blend_flipped,
    build_commands,
    downscale_png,
    encode_output,
    enumerate_gpus,
    find_exe,
    flip_h_png,
    has_transparency,
    invalidate_exe_cache,
    list_models,
    merge_alpha,
    move_file,
    normalize_tta,
    photo_model_files_ready,
    prepare_input,
    resolve_pass_scale,
    run_engine,
    swin_device_list,
    swin_family_installed,
    swin_runtime_ready,
    validate_combo,
)
from .panduan import SECTIONS as PANDUAN_SECTIONS

IMG_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif"}

# Ukuran sisi thumbnail per mode tampilan (identik dengan konvensi gui lama).
VIEW_PX = {"small": 32, "medium": 64, "large": 128, "xlarge": 256}

DEN_LABELS = {
    -1: "-1 · tanpa denoise",
    0: "0 · ringan",
    1: "1 · sedang",
    2: "2 · kuat",
    3: "3 · maksimal",
}

STATUS_TONE = {
    "Menunggu": "fg",
    "Memproses": "acc",
    "Selesai": "ok",
    "Gagal": "err",
    "Dibatalkan": "warn",
}


def fmt_size(path: Path) -> str:
    """Ukuran file dalam bentuk ramah manusia ('-', '12 B', '3,4 MB')."""
    try:
        n = path.stat().st_size
    except OSError:
        return "-"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return "-"


class Bridge:
    """API aplikasi untuk UI. Method publik = endpoint JS."""

    def __init__(self, http_mode: bool = False):
        # PENTING: seluruh atribut state WAJIB berawalan "_" — pywebview 6
        # menelusuri & mengekspos atribut publik non-callable ke JS, dan objek
        # bersarang seperti Window/threading.Event membuat penelusurannya
        # masuk ke objek native WinForms (rekursi tak berujung → jendela
        # berat/crash). Method publik = endpoint JS; state = underscore.
        self.http_mode = http_mode
        self._window: Any = None          # diisi pywebview saat start (mode desktop)
        self.cfg = load_config()

        self.items: Dict[str, dict] = {}      # path -> {status, out, checked}
        self.order: List[str] = []
        self.results: Dict[str, str] = {}
        self.produced: Dict[str, str] = {}    # output -> sumber (cegah tabrakan nama)

        self._cancel_event = threading.Event()
        self._dl_cancel = threading.Event()
        self.running = False
        self.t_start = 0.0
        self._auto_start = False
        self._dl_kind = "engine"              # "engine" | "model"

        self._events: list = []               # mode HTTP: buffer event untuk polling
        self._events_lock = threading.Lock()
        self._event_seq = 0

        self._gpu_cache: Dict[str, list] = {}
        self._thumb_cache: Dict[tuple, Optional[str]] = {}   # (path, px) -> b64 | None(gagal)
        self._thumb_lock = threading.Lock()
        self._thumb_q: "queue.Queue[tuple]" = queue.Queue()
        self._thumb_gen = 0

    # --------------------------------------------------------- event push

    def _push(self, event: dict) -> None:
        """Kirim satu event ke UI: evaluate_js (desktop) atau buffer (HTTP)."""
        with self._events_lock:
            self._event_seq += 1
            event = {"seq": self._event_seq, **event}
            self._events.append(event)
        if not self.http_mode and self._window is not None:
            try:
                import json as _json
                self._window.evaluate_js(f"window.__pushEvent && window.__pushEvent({_json.dumps(event)})")
            except Exception:
                pass

    def drain_events(self, since: int = 0) -> dict:
        """Mode HTTP: ambil event dengan seq > since."""
        with self._events_lock:
            items = [e for e in self._events if e["seq"] > since]
        return {"events": items}

    # --------------------------------------------------------- state awal

    def get_initial_state(self) -> dict:
        engines = []
        for key, eng in ENGINES.items():
            exe = find_exe(eng)
            engines.append({
                "key": key,
                "label": eng.label,
                "name": eng.label.split(" ·")[0],
                "note": eng.note,
                "installed": exe is not None,
                "default_model": eng.default_model,
            })
        return {
            "app_name": APP_NAME,
            "app_version": APP_VERSION,
            "config": self.cfg,
            "engines": engines,
            "den_labels": DEN_LABELS,
            "view_px": VIEW_PX,
            "photo_catalog": self.photo_catalog(),
            "panduan": PANDUAN_SECTIONS,
            "output_default": str(OUTPUT_DIR),
            "http_mode": self.http_mode,
            # logo bunga sakura asli (master RGBA) untuk header + favicon
            "logo_b64": self.asset_b64("logo.png"),
        }

    def asset_b64(self, name: str) -> Optional[str]:
        """Aset gambar dari app/assets sebagai data-URI base64 (None bila tak ada)."""
        f = ASSETS_DIR / name
        if not f.is_file():
            return None
        return "data:image/png;base64," + base64.b64encode(f.read_bytes()).decode("ascii")

    # --------------------------------------------------------- engine/model

    def engine_models(self, engine_key: str, category: str = "semua") -> dict:
        """Daftar model hasil scan disk + opsi skala/denoise per model."""
        eng = ENGINES.get(engine_key)
        if eng is None:
            return {"error": f"Engine tidak dikenal: {engine_key}"}
        models = list_models(eng)
        items = []
        for mid, spec in models.items():
            if category == "foto" and spec.category != "foto":
                continue
            if category == "anime" and spec.category != "anime":
                continue
            scales = spec.scales
            if engine_key == "realesrgan" and spec.scales == (4,):
                scales = (1, 2, 3, 4)   # emulasi ala Upscayl — diturunkan di Python
            elif engine_key == "swin" and spec.scales:
                # skala native + sisanya diemulasi (native terkecil ≥ permintaan)
                scales = tuple(range(1, max(spec.scales) + 1))
            items.append({
                "id": mid,
                "label": spec.label,
                "category": spec.category,
                "scales": list(scales),
                "native_scales": list(spec.scales),
                "denoise": {
                    str(s): list(spec.denoise_levels(resolve_pass_scale(engine_key, spec, s)))
                    for s in scales
                },
            })
        return {"models": items}

    def gpu_options(self, engine_key: str) -> dict:
        """Enumerate GPU secara non-blocking; hasil menyusul via event 'gpus'."""
        eng = ENGINES.get(engine_key)
        if eng is None:
            return {"error": "Engine tidak dikenal"}
        if engine_key == "swin":
            # Device WebGPU via runner --list-devices (plugin onnxruntime-ep-webgpu)
            if not swin_runtime_ready():
                return {"options": []}
            cached = self._gpu_cache.get("swin")
            if cached is not None:
                return {"options": cached}
            threading.Thread(target=self._gpu_worker_swin, daemon=True).start()
            return {"options": [], "pending": True}
        exe = find_exe(eng)
        if exe is None:
            return {"options": []}
        key = str(exe)
        cached = self._gpu_cache.get(key)
        if cached is not None:
            return {"options": self._gpu_list(cached)}
        threading.Thread(target=self._gpu_worker, args=(exe, key), daemon=True).start()
        return {"options": [], "pending": True}

    def _swin_gpu_options(self, devices: list) -> list:
        opts = [{"id": "auto", "label": "Auto (WebGPU → CPU)"}]
        for dev in devices:
            tanda = "dGPU" if dev.get("discrete") else "GPU"
            opts.append({"id": str(dev.get("id")), "label": f"{tanda} · {dev.get('name')}"})
        opts.append({"id": "cpu", "label": "CPU"})
        return opts

    def _gpu_worker_swin(self) -> None:
        try:
            devices = swin_device_list()
        except Exception:
            devices = []
        opts = self._swin_gpu_options(devices)
        self._gpu_cache["swin"] = opts
        self._push({"type": "gpus", "engine_exe": "swin", "options": opts})

    def _gpu_list(self, pairs: list) -> list:
        opts = [{"id": "auto", "label": "Auto (pilihan Vulkan)"}]
        for gid, name in pairs:
            opts.append({"id": str(gid), "label": f"GPU {gid} · {name}"})
        opts.append({"id": "-1", "label": "CPU (-1) · sangat lambat"})
        return opts

    def _gpu_worker(self, exe: Path, key: str) -> None:
        try:
            pairs = enumerate_gpus(exe)
        except Exception:
            pairs = []
        self._gpu_cache[key] = pairs
        self._push({"type": "gpus", "engine_exe": key, "options": self._gpu_list(pairs)})

    # --------------------------------------------------------- antrean gambar

    def add_paths(self, paths: List[str], subfolders: Optional[bool] = None) -> dict:
        """Tambah file/folder ke daftar (port dari gui._add_paths)."""
        if subfolders is None:
            subfolders = bool(self.cfg.get("subfolders", True))
        added = 0
        for raw in paths or []:
            p = Path(raw)
            if p.is_dir():
                if subfolders:
                    files = [f for f in p.rglob("*") if f.is_file() and f.suffix.lower() in IMG_EXTS]
                else:
                    files = [f for f in p.iterdir() if f.is_file() and f.suffix.lower() in IMG_EXTS]
                files.sort()
            elif p.is_file() and p.suffix.lower() in IMG_EXTS:
                files = [p]
            else:
                files = []
            for f in files:
                s = str(f)
                if s in self.items:
                    continue
                self.items[s] = {"status": "Menunggu", "out": None, "checked": False}
                self.order.append(s)
                added += 1
        if added:
            self._push({"type": "items_added", "added": added})
            self._log(f"+{added} gambar masuk antrean.", "ok")
        return {"added": added}

    def list_items(self) -> dict:
        out = []
        for s in self.order:
            info = self.items.get(s)
            if info is None:
                continue
            out.append({
                "path": s,
                "name": Path(s).name,
                "size": fmt_size(Path(s)),
                "status": info["status"],
                "tone": STATUS_TONE.get(info["status"].split(" ·")[0].split("…")[0].strip(), "fg")
                        if info["status"] else "fg",
                "out": info["out"],
                "checked": info["checked"],
            })
        return {"items": out, "running": self.running}

    def set_checked(self, path: str, checked: bool) -> dict:
        info = self.items.get(path)
        if info is None:
            return {"error": "Item tidak ditemukan"}
        info["checked"] = bool(checked)
        return {"ok": True}

    def set_checked_many(self, paths: List[str], checked: bool) -> dict:
        for p in paths or []:
            info = self.items.get(p)
            if info is not None:
                info["checked"] = bool(checked)
        return {"ok": True}

    def remove_paths(self, paths: List[str]) -> dict:
        """Hapus sekumpulan item; yang sedang diproses dilindungi saat antrean jalan."""
        removed = skipped = 0
        for p in paths or []:
            info = self.items.get(p)
            if info is None:
                continue
            if self.running and info["status"] == "Memproses":
                skipped += 1
                continue
            self.items.pop(p, None)
            self.order = [s for s in self.order if s != p]
            self.results.pop(p, None)
            removed += 1
        if removed:
            self._log(f"−{removed} gambar dihapus dari daftar.", "info")
        if skipped:
            self._log(f"{skipped} gambar sedang diproses — tidak dihapus.", "warn")
        return {"removed": removed, "skipped": skipped}

    def clear_list(self) -> dict:
        if self.running:
            return {"error": "Proses sedang berjalan — batalkan dulu sebelum mengosongkan daftar."}
        self.items.clear()
        self.order.clear()
        self.results.clear()
        self.produced.clear()
        with self._thumb_lock:
            self._thumb_cache.clear()
        self._thumb_gen += 1
        self._log("Daftar gambar dibersihkan.", "info")
        return {"ok": True}

    def get_thumb(self, path: str, size_key: str) -> dict:
        """Thumbnail base64 dari cache, atau None + jadwal pembuatan background."""
        px = VIEW_PX.get(size_key)
        if px is None or Path(path).suffix.lower() not in IMG_EXTS:
            return {"b64": None}
        with self._thumb_lock:
            if (path, px) in self._thumb_cache:
                return {"b64": self._thumb_cache[(path, px)]}
        threading.Thread(target=self._thumb_worker_one, args=(path, px), daemon=True).start()
        return {"b64": None, "pending": True}

    def _thumb_worker_one(self, path: str, px: int) -> None:
        try:
            with Image.open(path) as im:
                im.draft("RGB", (px, px))
                im = ImageOps.exif_transpose(im)
                im.thumbnail((px, px), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                im.convert("RGBA").save(buf, "PNG")
                b64 = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        except Exception:
            b64 = None
        with self._thumb_lock:
            self._thumb_cache[(path, px)] = b64
        self._push({"type": "thumb", "path": path, "px": px, "b64": b64})

    def read_image_b64(self, path: str, max_side: int = 2400) -> dict:
        """Gambar untuk pratinjau — dikecilkan ke max_side supaya data-URI ringan."""
        try:
            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im)
                im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                fmt = "PNG" if im.mode in ("RGBA", "P", "LA") else "JPEG"
                if fmt == "JPEG":
                    im = im.convert("RGB")
                    im.save(buf, "JPEG", quality=90)
                else:
                    im.save(buf, "PNG")
                mime = "image/png" if fmt == "PNG" else "image/jpeg"
                return {"b64": f"data:{mime};base64," + base64.b64encode(buf.getvalue()).decode("ascii"),
                        "width": im.width, "height": im.height}
        except Exception as e:
            return {"error": f"Gagal memuat gambar: {e}"}

    # --------------------------------------------------------- proses antrean

    def start_queue(self, cfg: dict) -> dict:
        if self.running:
            return {"error": "Proses sudah berjalan."}
        pending = [Path(p) for p in self.order if self.items.get(p, {}).get("status") != "Selesai"]
        if not pending:
            return {"error": "Belum ada gambar untuk diproses. Tambahkan gambar atau folder dahulu."}
        eng = ENGINES.get(cfg.get("engine", "waifu2x"))
        if eng is None:
            return {"error": "Engine tidak dikenal."}
        if find_exe(eng) is None:
            return {"error": f"Engine '{eng.label}' belum diunduh ke folder tools/.",
                    "need_download": cfg.get("engine")}
        problem = validate_combo(cfg.get("engine", ""), cfg.get("model", ""),
                                 int(cfg.get("scale", 2)), int(cfg.get("denoise", 0)))
        if problem:
            self._log(f"Kombinasi tidak valid: {problem.splitlines()[0]}", "err")
            return {"error": problem}
        for key in ("engine", "model", "scale", "denoise", "model_category", "tile", "gpu",
                    "gpu_throttle_ms", "tta", "alpha_process", "format", "quality", "output_mode", "output_dir",
                    "suffix", "subfolders", "auto_open", "view_mode"):
            if key in cfg:
                self.cfg[key] = cfg[key]
        self.cfg[f"model_{cfg.get('engine')}"] = cfg.get("model")
        save_config(self.cfg)
        for p in pending:
            s = str(p)
            info = self.items.get(s)
            if info is not None:
                info["status"] = "Menunggu"
        self._cancel_event.clear()
        self.running = True
        self.t_start = time.time()
        self._push({"type": "queue_started", "total": len(pending)})
        self._set_status(f"Menyiapkan {len(pending)} gambar…")
        threading.Thread(target=self._worker, args=(pending, dict(cfg)), daemon=True).start()
        return {"ok": True, "total": len(pending)}

    def cancel_queue(self) -> dict:
        """Batalkan antrean — efeknya instan: event diset + subprocess dihentikan
        oleh watcher thread (perbaikan delay cancel versi tkinter)."""
        if not self.running:
            return {"error": "Tidak ada proses yang berjalan."}
        self._cancel_event.set()
        self._set_status("Membatalkan…")
        self._push({"type": "cancelling"})
        return {"ok": True}

    def is_running(self) -> dict:
        return {"running": self.running}

    def _set_status(self, text: str) -> None:
        self._push({"type": "status", "text": text})

    def _log(self, text: str, tone: str = "info") -> None:
        stamp = time.strftime("%H:%M:%S")
        self._push({"type": "log", "text": text, "tone": tone, "stamp": stamp})

    def _worker(self, jobs: List[Path], cfg: dict) -> None:
        ok = fail = 0
        total = len(jobs)
        t_all = time.time()
        for i, src in enumerate(jobs, 1):
            if self._cancel_event.is_set():
                for rest in jobs[i - 1:]:
                    s = str(rest)
                    info = self.items.get(s)
                    if info is not None and info["status"] in ("Menunggu", "Memproses"):
                        info["status"] = "Dibatalkan"
                        self._push({"type": "item", "path": s, "status": "Dibatalkan"})
                break
            s_src = str(src)
            info = self.items.get(s_src)
            if info is None:
                continue  # item dihapus dari daftar saat antrean berjalan — lewati
            info["status"] = "Memproses"
            self._push({"type": "item", "path": s_src, "status": "Memproses…"})
            self._push({"type": "file", "index": i, "total": total, "name": src.name})
            t0 = time.time()

            def file_prog(pct, idx=i, n=total):
                pct = max(0.0, min(100.0, pct))
                overall = ((idx - 1) + pct / 100.0) / n * 100.0
                self._push({"type": "prog", "value": overall})

            try:
                out = self._process_one(src, cfg, file_prog)
                ok += 1
                status_txt = f"Selesai · {time.time() - t0:.1f}s"
                info["status"] = status_txt
                info["out"] = str(out)
                self.results[s_src] = str(out)
                self._push({"type": "item", "path": s_src,
                            "status": status_txt, "out": str(out)})
            except TaskCancelled:
                info["status"] = "Dibatalkan"
                self._push({"type": "item", "path": s_src, "status": "Dibatalkan"})
                for rest in jobs[i:]:
                    s = str(rest)
                    info2 = self.items.get(s)
                    if info2 is not None and info2["status"] in ("Menunggu", "Memproses"):
                        info2["status"] = "Dibatalkan"
                        self._push({"type": "item", "path": s, "status": "Dibatalkan"})
                break
            except EngineError as e:
                fail += 1
                info["status"] = "Gagal"
                self._push({"type": "item", "path": s_src, "status": "Gagal"})
                for line in str(e).splitlines():
                    self._log(f"[GAGAL] {src.name} — {line}", "err")
            except Exception as e:  # noqa: BLE001 — jangan biarkan worker mati
                fail += 1
                info["status"] = "Gagal"
                self._push({"type": "item", "path": s_src, "status": "Gagal"})
                detail = "".join(traceback.format_exception_only(type(e), e)).strip()
                self._log(f"[GAGAL] {src.name} — {detail}", "err")
                self._log(traceback.format_exc().strip().splitlines()[-3], "info")
        elapsed = time.time() - t_all
        self.running = False
        cancelled = self._cancel_event.is_set()
        summary = f"Selesai dalam {elapsed:.0f}s — berhasil {ok}, gagal {fail}"
        if cancelled:
            summary = f"Dibatalkan — berhasil {ok}, gagal {fail}"
        self._push({"type": "done", "ok": ok, "fail": fail, "elapsed": elapsed,
                    "cancelled": cancelled, "summary": summary})
        self._log(("✔ " if fail == 0 and not cancelled else "⚠ ") + summary,
                  "ok" if fail == 0 and not cancelled else "warn")
        if self.cfg.get("auto_open") and ok and not cancelled:
            self.open_output_folder(silent=True)

    def _process_one(self, src: Path, cfg: dict, progress_cb) -> Path:
        out = self._output_path(src, cfg)
        if cfg.get("output_mode") == "custom":
            out = self._dedupe_output(out, src)
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="waifuup_") as td:
            td_path = Path(td)
            work_in = prepare_input(src, td_path)
            tmp_png = td_path / (src.stem + ".out.png")
            spec = list_models(ENGINES[cfg["engine"]]).get(cfg["model"])
            tta = normalize_tta(cfg.get("tta"))

            def _cmds(inp: Path, outp: Path, tta_val: int) -> list:
                return build_commands(
                    cfg["engine"], cfg["model"], int(cfg["scale"]), int(cfg["denoise"]),
                    tta_val, int(cfg.get("tile", 0)), cfg.get("gpu", "auto"),
                    inp, outp, spec=spec,
                    throttle_ms=int(cfg.get("gpu_throttle_ms", 0) or 0),
                )

            cmds = _cmds(work_in, tmp_png, tta)

            # TTA 2 = ensemble flip: pass kedua pada input tercermin, hasilnya
            # dicermin balik lalu dirata-rata (TTA 4 sudah ditangani flag -x).
            flip_png = None
            flip_cmds: list = []
            if tta == 2:
                flip_in = flip_h_png(work_in, td_path / (src.stem + ".flip.png"))
                flip_png = td_path / (src.stem + ".flip.out.png")
                flip_cmds = _cmds(flip_in, flip_png, 0)

            # Alpha Auto (paritas unlimited.waifu2x.net): alpha di-upscale lewat
            # model lewat pass kedua — hanya gambar transparan & output ber-alpha
            # (jpg memang meratakan alpha). TTA flip tidak diulang untuk alpha
            # agar biaya terkendali; -x tetap diikutkan bila TTA 4.
            alpha_out = None
            alpha_cmds: list = []
            alpha_on = (
                cfg.get("alpha_process", "auto") == "auto"
                and cfg.get("format") in ("png", "webp")
                and has_transparency(work_in)
            )
            if alpha_on:
                alpha_in = alpha_luma_png(work_in, td_path / (src.stem + ".alpha.png"))
                alpha_out = td_path / (src.stem + ".alpha.out.png")
                alpha_cmds = _cmds(alpha_in, alpha_out, 4 if tta == 4 else 0)

            runs = cmds + flip_cmds + alpha_cmds
            n = len(runs)
            for idx, cmd in enumerate(runs):
                off = 100.0 * idx / n
                span = 100.0 / n
                run_engine(
                    cmd,
                    lambda pct, off=off, span=span: progress_cb(off + pct * span / 100.0),
                    self._cancel_event,
                )
            if flip_png is not None:
                blend_flipped(tmp_png, flip_png)
            pass_scale = resolve_pass_scale(cfg["engine"], spec, int(cfg["scale"]))
            if pass_scale != int(cfg["scale"]):
                downscale_png(tmp_png, int(cfg["scale"]) / pass_scale)
                if alpha_out is not None:
                    downscale_png(alpha_out, int(cfg["scale"]) / pass_scale)
            if alpha_out is not None:
                merge_alpha(tmp_png, alpha_out, tmp_png)
            if cfg["format"] == "png":
                move_file(tmp_png, out)
            else:
                encode_output(tmp_png, out, cfg["format"], int(cfg.get("quality", 90)))
        self.produced[str(out)] = str(src)
        progress_cb(100.0)
        return out

    def _output_path(self, src: Path, cfg: dict) -> Path:
        ext = "." + cfg["format"]
        stamp = time.strftime("%Y%m%d-%H%M%S")
        if cfg.get("output_mode") == "source":
            return src.with_name(f"{stamp}-{src.stem}{cfg.get('suffix', '_upscaled')}{ext}")
        base = Path(cfg.get("output_dir") or OUTPUT_DIR)
        return base / f"{stamp}-{src.stem}{ext}"

    def _dedupe_output(self, out: Path, src: Path) -> Path:
        guard = 0
        while str(out) in self.produced and self.produced[str(out)] != str(src) and guard < 1000:
            m = re.match(r"^(.*) \((\d+)\)$", out.stem)
            base = m.group(1) if m else out.stem
            num = (int(m.group(2)) if m else 1) + 1
            out = out.with_name(f"{base} ({num}){out.suffix}")
            guard += 1
        return out

    # --------------------------------------------------------- unduhan

    def download_engine(self, engine_key: str) -> dict:
        eng = ENGINES.get(engine_key)
        if eng is None:
            return {"error": "Engine tidak dikenal"}
        if self._download_busy():
            return {"error": "Ada unduhan lain yang sedang berjalan."}
        self._dl_cancel.clear()
        self._dl_kind = "engine"
        if engine_key == "swin":
            # Runtime ONNX dipasang via pip (bukan zip release).
            self._push({"type": "dl_started", "kind": "engine",
                        "title": f"Menyiapkan runtime {eng.label}"})
            threading.Thread(target=self._download_worker,
                             args=(lambda p, c: ensure_swin_runtime(p, c),),
                             daemon=True).start()
            return {"ok": True}
        self._push({"type": "dl_started", "kind": "engine", "title": f"Mengunduh {eng.label}"})
        threading.Thread(target=self._download_worker,
                         args=(lambda p, c: download_zip(eng.zip_url, p, c),),
                         daemon=True).start()
        return {"ok": True}

    def download_photo_model(self, model_id: str) -> dict:
        if model_id not in PHOTO_CATALOG:
            return {"error": f"Model tidak ada di katalog: {model_id}"}
        if self._download_busy():
            return {"error": "Ada unduhan lain yang sedang berjalan."}
        self._dl_cancel.clear()
        self._dl_kind = "model"
        self._push({"type": "dl_started", "kind": "model",
                    "title": f"Mengunduh {REALESRGAN_LABELS.get(model_id, model_id)}"})
        threading.Thread(target=self._download_worker,
                         args=(lambda p, c: download_model(model_id, p, c),),
                         daemon=True).start()
        return {"ok": True}

    @staticmethod
    def _download_busy() -> bool:
        # Satu unduhan pada satu waktu: ditandai dengan event cancel yang belum selesai.
        return getattr(Bridge, "_dl_active", False)

    def _download_worker(self, fn) -> None:
        Bridge._dl_active = True
        try:
            fn(self._on_dl_progress, self._dl_cancel)
        except DownloadCancelled:
            self._push({"type": "dl_done", "ok": False, "error": "cancelled"})
        except EngineError as e:
            self._push({"type": "dl_done", "ok": False, "error": str(e)})
        else:
            self._push({"type": "dl_done", "ok": True, "error": ""})
        finally:
            Bridge._dl_active = False
            invalidate_exe_cache()   # exe baru bisa muncul setelah ekstraksi

    def _on_dl_progress(self, done: int, total: int) -> None:
        self._push({"type": "dl", "done": done, "total": total})

    def cancel_download(self) -> dict:
        self._dl_cancel.set()
        return {"ok": True}

    # ------------------------------------------- kelola engine & model

    def manage_list(self) -> dict:
        """Daftar engine + keluarga model Swin + status terpasang — untuk
        dialog 'Kelola engine & model' (✅ = terpasang; abu-abu = bisa unduh)."""
        items = []
        for key in ("waifu2x", "realcugan", "realesrgan"):
            eng = ENGINES[key]
            items.append({
                "kind": "engine", "id": key, "label": eng.label,
                "note": "binary ncnn-Vulkan + model bawaan (unduhan resmi)",
                "installed": find_exe(eng) is not None,
                "size_mb": None,
            })
        eng = ENGINES["swin"]
        items.append({
            "kind": "engine", "id": "swin", "label": eng.label,
            "note": "runtime onnxruntime + plugin WebGPU (pip)",
            "installed": swin_runtime_ready(),
            "size_mb": None,
        })
        for fam, meta in SWIN_MODEL_FAMILIES.items():
            items.append({
                "kind": "swin_model", "id": fam, "label": meta["label"],
                "note": "model ONNX Swin — ekspor checkpoint resmi nunif",
                "installed": swin_family_installed(fam),
                "size_mb": meta["size_mb"],
            })
        return {"items": items, "can_restart": not self.http_mode}

    def manage_download(self, kind: str, item_id: str) -> dict:
        """Unduh satu item dari dialog Kelola. kind: engine | swin_model."""
        if kind == "swin_model":
            meta = SWIN_MODEL_FAMILIES.get(item_id)
            if meta is None:
                return {"error": f"Keluarga model tidak dikenal: {item_id}"}
            if self._download_busy():
                return {"error": "Ada unduhan lain yang sedang berjalan."}
            self._dl_cancel.clear()
            self._dl_kind = "swin_model"
            self._push({"type": "dl_started", "kind": "swin_model",
                        "title": f"Mengunduh {meta['label']}"})
            threading.Thread(target=self._download_worker,
                             args=(lambda p, c: download_swin_family(item_id, p, c),),
                             daemon=True).start()
            return {"ok": True}
        if kind == "engine":
            return self.download_engine(item_id)
        return {"error": f"Jenis item tidak dikenal: {kind}"}

    def restart_app(self) -> dict:
        """Jalankan ulang aplikasi (mode desktop). Proses baru di-spawn lebih
        dulu, proses lama berhenti setelah event sempat tersampaikan; UI sudah
        mengonfirmasi ke user sebelum memanggil ini."""
        if self.http_mode:
            return {"error": "Restart hanya tersedia di mode desktop."}
        self._spawn_and_exit()
        return {"ok": True}

    def photo_catalog(self) -> dict:
        items = []
        for mid, meta in PHOTO_CATALOG.items():
            items.append({
                "id": mid,
                "label": REALESRGAN_LABELS.get(mid, mid),
                "bin_mb": meta["bin_mb"],
                "deskripsi": meta["deskripsi"],
                "ready": photo_model_files_ready(mid),
            })
        return {"items": items}

    # --------------------------------------------------------- shell & dialog

    def reveal(self, path: str) -> dict:
        """Tampilkan file di Explorer (pilih) atau buka foldernya."""
        p = Path(path)
        try:
            if p.is_file():
                subprocess.Popen(["explorer", "/select,", str(p)])
            elif p.is_dir():
                os.startfile(str(p))  # noqa: S606 — Windows only, sesuai target aplikasi
            else:
                return {"error": f"Lokasi tidak ditemukan: {p}"}
            return {"ok": True}
        except Exception as e:
            return {"error": f"Tidak bisa membuka lokasi: {e}"}

    def open_path(self, path: str) -> dict:
        """Buka file dengan aplikasi default Windows (asosiasi ekstensi).

        os.startfile = ShellExecuteW: persis klik-ganda di Explorer —
        .png → Photos (atau viewer default), kembali seketika tanpa menunggu.
        """
        p = Path(path)
        if not p.is_file():
            return {"error": f"File tidak ditemukan: {p}"}
        try:
            os.startfile(str(p))  # noqa: S606 — Windows only, sesuai target aplikasi
            return {"ok": True}
        except OSError as e:
            return {"error": f"Tidak ada aplikasi default untuk file ini: {e}"}

    def open_output_folder(self, silent: bool = False) -> dict:
        base = str(self.cfg.get("output_dir") or "").strip()
        target = Path(base) if base and self.cfg.get("output_mode") == "custom" else OUTPUT_DIR
        try:
            target.mkdir(parents=True, exist_ok=True)
            os.startfile(str(target))  # noqa: S606
            return {"ok": True}
        except Exception as e:
            if silent:
                self._log(f"Tidak bisa membuka folder output: {e}", "warn")
                return {"error": str(e)}
            return {"error": f"Tidak bisa membuka folder: {e}"}

    def pick_dialog(self, kind: str) -> dict:
        """Dialog pilih file/folder native (hanya mode desktop pywebview)."""
        if self.http_mode or self._window is None:
            return {"error": "Dialog native hanya tersedia di aplikasi desktop.",
                    "paths": []}
        try:
            import webview
            try:
                fd_open = webview.FileDialog.OPEN
                fd_folder = webview.FileDialog.FOLDER
            except AttributeError:  # pywebview < 5
                fd_open = webview.OPEN_DIALOG
                fd_folder = webview.FOLDER_DIALOG
            if kind == "files":
                result = self._window.create_file_dialog(
                    fd_open, allow_multiple=True,
                    file_types=("Gambar (*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.tif;*.tiff;*.gif)",
                                "Semua file (*.*)"))
            elif kind == "folder":
                result = self._window.create_file_dialog(fd_folder)
            else:
                return {"error": f"Jenis dialog tidak dikenal: {kind}", "paths": []}
            paths = list(result or [])
            return {"paths": paths}
        except Exception as e:
            return {"error": f"Dialog gagal: {e}", "paths": []}

    def open_panduan_md(self) -> dict:
        path = ROOT_DIR / "docs" / "PANDUAN.md"
        if not path.exists():
            return {"error": "File docs/PANDUAN.md tidak ditemukan. Gunakan Panduan & Fitur — "
                             "panduan lengkap sudah tertanam di dalam aplikasi."}
        try:
            os.startfile(str(path))  # noqa: S606
            return {"ok": True}
        except Exception as e:
            return {"error": f"Tidak bisa membuka file: {e}"}

    def get_panduan(self) -> dict:
        return {"sections": PANDUAN_SECTIONS}

    # --------------------------------------------------------- konfigurasi

    def save_config(self, cfg: dict) -> dict:
        for key in ("denoise", "quality", "output_mode", "output_dir", "suffix",
                    "subfolders", "auto_open", "view_mode", "engine", "model",
                    "scale", "model_category", "tile", "gpu", "gpu_throttle_ms", "tta",
                    "alpha_process", "format"):
            if key in cfg:
                self.cfg[key] = cfg[key]
        # Auto-persist UI: pemilihan model ikut tersimpan per engine
        # (pola yang sama dengan start_queue) supaya restoreSettings
        # menemukan `model_<engine>` walau antrean belum pernah jalan.
        if cfg.get("engine") and "model" in cfg:
            self.cfg[f"model_{cfg['engine']}"] = cfg.get("model")
        save_config(self.cfg)
        return {"ok": True}

    def reset_settings(self) -> dict:
        """Reset SEMUA pengaturan ke bawaan lalu mulai ulang aplikasi (desktop).

        Dipanggil setelah konfirmasi UI; setelah titik ini restart tidak bisa
        dibatalkan — proses baru di-spawn lebih dulu, proses lama berhenti
        0,8 s kemudian (pola yang sama dengan restart_app)."""
        self.cfg = dict(DEFAULTS)
        save_config(self.cfg)
        self._log("Pengaturan direset ke bawaan.", "warn")
        self._push({"type": "settings_reset"})
        if self.http_mode:
            return {"ok": True, "restarted": False}
        self._spawn_and_exit()
        return {"ok": True, "restarted": True}

    def _spawn_and_exit(self) -> None:
        """Spawn proses aplikasi baru lalu hentikan proses ini 0,8 s kemudian
        (memberi waktu event app_restarting tersampaikan ke UI)."""
        main_py = Path(__file__).resolve().parent / "main.py"
        subprocess.Popen(
            [sys.executable, str(main_py)],
            cwd=str(main_py.parent.parent),
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        self._push({"type": "app_restarting"})
        threading.Timer(0.8, lambda: os._exit(0)).start()

    def app_info(self) -> dict:
        return {"name": APP_NAME, "version": APP_VERSION}

    # Ikon jendela/taskbar dipasang lewat webview.start(icon=...) di main.py
    # (satu-satunya tempat yang dibaca pywebview).
