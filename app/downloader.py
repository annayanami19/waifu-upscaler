"""Pengunduh engine ncnn-Vulkan (zip) dan model foto (raw GitHub -> tools/)."""
from __future__ import annotations

import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Optional

from .engines import (CREATE_NO_WINDOW, PHOTO_MODEL_REF, SWIN_MODEL_FAMILIES,
                      SWIN_MODELS_RELEASE_URL, TOOLS_DIR, EngineError,
                      swin_models_dir)


class DownloadCancelled(RuntimeError):
    pass


_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) WaifuUpscaler/1.0"}

# Folder model realesrgan di dalam aplikasi ini.
MODELS_DIR = TOOLS_DIR / "models"

# Mirror lokal opsional: clone repo upscayl yang diletakkan di sebelah repo
# ini (…/aplikasi-01/upscayl). Kalau ada, file model disalin dari situ —
# tanpa bandwidth. Tidak ada / path tidak cocok → langsung unduh GitHub.
LOCAL_MIRROR = TOOLS_DIR.parent.parent / "upscayl" / "resources" / "models"


def _cleanup(tmp: Path) -> None:
    try:
        tmp.unlink()
    except OSError:
        pass


def _download_to(
    url: str,
    dest: Path,
    progress: Optional[Callable[[int, int], None]] = None,
    cancel: Optional[threading.Event] = None,
    retries: int = 3,
) -> None:
    """Unduh satu file ke dest dengan retry + cancel. progress(done_bytes, total_bytes).

    total bisa 0 bila server tidak mengirim Content-Length.
    """
    last_err: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=_UA)
            with urllib.request.urlopen(req, timeout=90) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                done = 0
                with open(dest, "wb") as f:
                    while True:
                        if cancel is not None and cancel.is_set():
                            raise DownloadCancelled()
                        chunk = resp.read(1 << 16)
                        if not chunk:
                            break
                        f.write(chunk)
                        done += len(chunk)
                        if progress is not None:
                            progress(done, total)
            return
        except DownloadCancelled:
            _cleanup(dest)
            raise
        except Exception as exc:  # noqa: BLE001 — simpan pesan terakhir lalu coba lagi
            last_err = exc
            _cleanup(dest)
            if attempt < retries:
                time.sleep(1.5 * attempt)

    raise EngineError(f"Gagal mengunduh: {last_err}")


def download_zip(
    url: str,
    progress: Optional[Callable[[int, int], None]] = None,
    cancel: Optional[threading.Event] = None,
    retries: int = 3,
) -> None:
    """Unduh zip release lalu ekstrak isinya ke folder tools/."""
    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = TOOLS_DIR / ".unduhan-engine.zip"
    _download_to(url, tmp, progress, cancel, retries)
    try:
        with zipfile.ZipFile(tmp) as z:
            z.extractall(TOOLS_DIR)
    finally:
        _cleanup(tmp)


def download_model(
    model_id: str,
    progress: Optional[Callable[[int, int], None]] = None,
    cancel: Optional[threading.Event] = None,
    retries: int = 3,
) -> None:
    """Siapkan pasangan .param + .bin satu model foto di tools/models/.

    Urutan sumber (hemat bandwidth):
      1. salin dari mirror lokal (clone upscayl di sebelah repo ini) bila ada,
      2. unduh dari GitHub raw repo resmi upscayl/upscayl (commit ter-pin).
    """
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    for ext in (".param", ".bin"):
        dest = MODELS_DIR / (model_id + ext)
        if dest.is_file():
            continue  # sudah ada — jangan unduh ulang
        mirror = LOCAL_MIRROR / (model_id + ext)
        if mirror.is_file():
            shutil.copyfile(mirror, dest)
            continue
        url = (f"https://raw.githubusercontent.com/upscayl/upscayl/"
               f"{PHOTO_MODEL_REF}/resources/models/{model_id}{ext}")
        _download_to(url, dest, progress, cancel, retries)


def download_swin_family(
    family: str,
    progress: Optional[Callable[[int, int], None]] = None,
    cancel: Optional[threading.Event] = None,
    retries: int = 3,
) -> None:
    """Unduh zip satu keluarga model Swin dari GitHub Release repo ini lalu
    ekstrak ke tools/models_onnx/. Zip berisi .onnx + .meta.json + LICENSE MIT.

    Gagal apa pun (unduh, arsip rusak, file dasar tidak muncul) → EngineError;
    penelepon (dialog Kelola) yang menampilkannya ke user.
    """
    meta = SWIN_MODEL_FAMILIES.get(family)
    if meta is None:
        raise EngineError(f"Keluarga model tidak dikenal: {family}")
    dest_dir = swin_models_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)
    tmp = dest_dir / f".unduhan-swin-{family}.zip"
    url = f"{SWIN_MODELS_RELEASE_URL}/swin-models-{family}.zip"
    _download_to(url, tmp, progress, cancel, retries)
    try:
        with zipfile.ZipFile(tmp) as z:
            z.extractall(dest_dir)
    except zipfile.BadZipFile as exc:
        raise EngineError(f"Arsip model rusak: {exc}") from exc
    finally:
        _cleanup(tmp)
    if not (dest_dir / meta["base"]).is_file():
        raise EngineError(
            f"File dasar '{meta['base']}' tidak ditemukan setelah ekstraksi — "
            "arsip tidak lengkap?")


def ensure_swin_runtime(
    progress: Optional[Callable[[int, int], None]] = None,
    cancel: Optional[threading.Event] = None,
    retries: int = 2,
) -> None:
    """Pasang runtime engine Swin: pip install onnxruntime + plugin WebGPU EP
    ke env aplikasi (GPU iGPU/diskrit via WebGPU; fallback CPU tetap ada).

    progress(done, total) memakai total=0 (tak terdefinisi — UI menampilkan
    indeterminate); tiap baris keluaran pip dihitung sebagai satu langkah.
    """
    args = [sys.executable, "-m", "pip", "install", "--quiet",
            "onnxruntime>=1.24.4", "onnxruntime-ep-webgpu"]
    lines: list = []
    last_err: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            proc = subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
            )
        except OSError as exc:
            raise EngineError(f"Gagal memulai pip: {exc}")
        assert proc.stdout is not None
        for line in proc.stdout:
            if cancel is not None and cancel.is_set():
                proc.terminate()
                raise DownloadCancelled()
            lines.append(line.strip())
            if progress is not None:
                progress(len(lines) * 1024, 0)
        if proc.wait() == 0:
            return
        if attempt < retries:
            time.sleep(1.5 * attempt)
    raise EngineError("pip install onnxruntime gagal:\n" + "\n".join(lines[-8:]))
