# 🏗️ Arsitektur WaifuUpscaler

Dokumen untuk kontributor: cara kerja internal, kontrak engine, dan aturan pemindaian model.
Untuk penggunaan harian lihat [Panduan](PANDUAN.md).

---

## Gambaran Umum

```
┌─────────── UI HTML (app/ui/) di pywebview ──────────┐
│  Daftar Gambar · Pengaturan · Footer · Log Drawer   │
└──────────────┬──────────────────────────────────────┘
               │  window.pywebview.api.*  (desktop)
               │  POST /api/<method>      (mode --serve)
               ▼
┌──────────── bridge.py (jembatan + worker) ──────────┐
│  antrean, progres, unduhan, thumbnail b64, config   │
│  event asinkron → evaluate_js / polling /api/events │
└──────────────┬──────────────────────────────────────┘
               ▼
┌──────────── engines.py ─────────────────────────────┐
│ list_models()  → pindai tools/ (sumber kebenaran)   │
│ validate_combo() → preflight sebelum antrean        │
│ resolve_pass_scale() → skala native utk binary      │
│ build_commands() → susun argv engine                │
│ run_engine()   → subprocess + parse progres %       │
│                  + watcher thread cancel instan     │
│ downscale_png() → emulasi skala 1x-3x (Downscayl)   │
└──────────────┬──────────────────────────────────────┘
               │ subprocess (CREATE_NO_WINDOW)
               ▼
   tools/*/…-ncnn-vulkan.exe  (GPU via Vulkan)
```

Prinsip: **UI tidak pernah memanggil engine langsung**; semua eksekusi lewat `subprocess` dengan daftar argumen, sehingga tidak butuh PyTorch dan engine bisa diganti/diunduh secara independen.

## Struktur Proyek

```
app/
├── __init__.py     ← APP_NAME & APP_VERSION (sumber tunggal versi)
├── config.py       ← konstanta path + load/save config.json
├── engines.py      ← spesifikasi engine, scan model, validasi, eksekusi,
│                       kategori foto/anime, katalog model foto terpin
├── downloader.py   ← unduh & ekstrak zip engine; unduh model foto
│                       (mirror lokal clone upscayl → fallback GitHub raw)
├── bridge.py       ← jembatan UI↔Python: API untuk JS, worker antrean,
│                       event asinkron, thumbnail/pratinjau base64
├── ui/             ← seluruh tampilan HTML (index.html, style.css, app.js)
├── assets/         ← icon.ico (multi-ukuran 16–256 px) + icon.png (fallback)
└── main.py         ← entry point: pywebview desktop, atau --serve (HTTP uji)
tests/               ← pytest: config, engines, bridge, server HTTP (110 test)
scripts/
└── make_icon.py    ← generator aset ikon (Pillow) — hasil deterministik
```

## Alur Satu File

1. `_worker` mengambil antrean → `_process_one(src, cfg, progress_cb)`.
2. `_output_path` menentukan tujuan (folder asal + akhiran, atau folder khusus + dedupe ` (2)`).
3. `prepare_input` — format di luar png/jpg/webp dikonversi ke PNG sementara (Pillow).
4. `build_commands` menyusun argv sesuai aturan engine (lihat tabel di bawah).
5. `run_engine` menjalankan subprocess, mem-parse persentase progres dari stdout (`%.2f%%`), membatalkan lewat `terminate()` bila `cancel_event` ter-set.
6. **Emulasi skala** (`resolve_pass_scale`): model fixed-4x realesrgan yang diminta di skala 1x-3x dijalankan penuh di skala native 4x, lalu `downscale_png` menurunkan hasilnya LANCZOS di Python — binary official tidak punya downscale (pola "Downscayl" Upscayl).
7. **TTA 2 = ensemble flip di Python**: pass kedua pada input tercermin (`flip_h_png`), hasilnya dicermin balik lalu dirata-rata ke pass utama (`blend_flipped`, `Image.blend` 0,5). TTA 4 = flag `-x` binary (ensemble 8 transform). Keduanya paritas dengan level TTA 0/2/4 di unlimited.waifu2x.net.
8. **Alpha Auto** (paritas waifu2x asli): kanal alpha diekstrak jadi PNG grayscale-RGB (`alpha_luma_png`) → dijalankan lewat model sebagai pass kedua → channel R hasil mengganti alpha utama (`merge_alpha`). Hanya gambar transparan dengan output PNG/WebP; JPG selalu skip (alpha memang diratakan). `alpha_process: "disable"` = perilaku bawaan binary (alpha bicubic, tercepat).
9. Output engine selalu PNG sementara → `png` langsung dipindah; `jpg/webp` di-encode ulang via Pillow (kualitas terkontrol, alpha diratakan ke putih untuk JPG).

## Kontrak Engine (dari source resmi)

| Engine | Argumen kunci | Aturan nama file model |
|---|---|---|
| **waifu2x** | `-n` denoise (-1..3), `-s` 1/2/4/8/16/32 | `noiseN_scale2.0x_model` (2x; skala 4 = model 2x diulang 2×), `noiseN_model` (1x/denoise-saja), `scale2.0x_model` (noise -1) |
| **Real-CUGAN** | `-n` (-1/0/1/2/3), `-s` 1/2/3/4, `-m` folder | `up{S}x-conservative` (noise -1), `up{S}x-no-denoise` (noise 0), `up{S}x-denoiseNx` (noise N) |
| **Real-ESRGAN** | `-n` nama model, `-s` 2/3/4 (hanya animevideov3; model fixed-4x selalu dijalankan di `-s 4` lalu diturunkan di Python), `-m` folder `models` | `{nama}-x{S}.param` untuk id dalam `SUFFIX_IN_NAME_IDS` (animevideov3 — binary menambahkan akhiran sendiri); `{nama}.param` tanpa akhiran = 4x bawaan (x4plus, model foto Upscayl, hasil konversi swinunet 4x); bila file polos tidak ada, `{nama}-x{scale}.param` dicoba (`realesrgan_binary_name`) — dipakai swinunet3 2x native |
| **Swin (ONNX)** | bukan binary: `app/swin_runner.py` via subprocess `sys.executable -I` (argv `-i/-o/--model/--scale/--tta/--tile/--gpu/--throttle-ms`); tile 256 + overlap 24 feather-blend di runner; **GPU via WebGPU EP** (`--gpu auto\|cpu\|wgpu:{N}` — plugin `onnxruntime-ep-webgpu`, Dawn → D3D12/DXGI, mendukung iGPU & GPU diskrit; auto memilih diskrit dulu; gagal apa pun → fallback CPU), enumerasi device UI via `--list-devices`; **GPU hemat** = `--throttle-ms` (jeda `time.sleep` antar tile, ala perilaku bernapas unlimited.waifu2x.net; 0 = mati); TTA 4 = ensemble 8 transform di runner, TTA 2 = 2 pass flip di bridge; **denoise = pemilihan file model** (`-n{N}` dibake di checkpoint — `swin_model_file`), bukan argumen engine | `{keluarga}[-nN][-xS].onnx` + `.meta.json` (geometri grid/off/c) di `tools/models_onnx/` — dihasilkan `scripts/export_swin_onnx.py`; akhiran `-x{S}` hanya bila skala native ≠ 4; keluarga (`swinunet[-3]-{style}`) ditampilkan sebagai SATU model + slider Denoise; runtime dicek lewat `swin_runtime_ready()` (paket onnxruntime) |

Konsekuensi penting: **ketersediaan denoise berbeda per skala** (contoh: Real-CUGAN SE hanya punya denoise 1x/2x di skala 2). Karena itu UI menampilkan opsi hasil **pemindaian disk**, bukan hardcode.

## Pemindaian Model (`list_models`)

- Untuk setiap folder `models*` di samping exe (waifu2x/realcugan), atau folder `models/` (realesrgan), file `*.param` di-parse dengan regex sesuai tabel di atas.
- Hasilnya `ModelSpec.options: {skala: (level denoise, ...)}`.
- Folder yang tidak dikenali polanya **tidak ditawarkan** — mencegah kombinasi yang pasti gagal.
- `validate_combo(engine, model, skala, denoise)` memverifikasi keberadaan file `.param` + `.bin` yang tepat; dipanggil sebagai preflight di `_on_start` sebelum antrean berjalan.

## Threading Model

- **Worker thread** (daemon) memproses antrean berurutan; semua pembaruan UI dikirim via `queue.Queue` dan dikonsumsi `root.after(80, _poll)` di thread utama.
- `cancel_event` (threading.Event) membatalkan proses berjalan + menandai sisa antrean.
- Enumerasi GPU & unduhan engine juga berjalan di thread terpisah agar UI tidak macet.

## Unduhan Engine

`downloader.download_zip` mengunduh zip release resmi (User-Agent sendiri, 3× retry, bisa dibatalkan) lalu mengekstrak ke `tools/`. `find_exe` mencari exe dengan `rglob` dan hasilnya di-cache (`invalidate_exe_cache` dipanggil setelah unduhan). Engine tidak ikut di repo — ukuran besar dan lisensinya terpisah.

Dialog **Kelola engine & model** (`manage_list` / `manage_download` / `restart_app`) memusatkan semuanya: status ✅/abu-abu per engine (exe/runtime) dan per keluarga model Swin (`swin_family_installed` mengecek file dasar keluarga di `tools/models_onnx/`), tombol Unduh per item (`download_engine` untuk binary/pip; `download_swin_family` untuk zip keluarga dari Release repo ini — tag `swin-models-v1`, isi: bobot ONNX + `.meta.json` + LICENSE MIT nagadomi), lalu `restart_app` (spawn proses baru → proses lama `os._exit` setelah 0,8 s; mode `--serve` menolak dengan pesan) agar scan ulang berjalan bersih. Mekanisme spawn+exit yang sama dipakai `reset_settings`: kembalikan `self.cfg` ke `DEFAULTS`, simpan, lalu restart otomatis (mode `--serve` mereset tanpa restart).

**Persistence pengaturan**: UI memanggil `save_config` segera setiap pengaturan diubah (`scheduleSave` di app.js, debounce 400 ms) — dulu hanya tersimpan saat antrean mulai, jadi perubahan tanpa pernah memproses hilang saat ditutup. `save_config` juga memetakan `model` → `model_<engine>` (pola yang sama dengan `start_queue`) agar pemilihan model per engine teringat walau antrean belum pernah jalan. Jendela desktop dibuka `maximized=True` (geometry tersimpan kadang berada di luar layar; width/height tersimpan tetap dipakai sebagai ukuran restore-down).

## Model Foto (katalog terpin)

- `PHOTO_CATALOG` (engines.py) mendefinisikan model foto yang bisa diunduh via dialog **Kelola foto…**: `upscayl-lite-4x` (±2,4 MB) dan `upscayl-standard-4x` (±33 MB) — keduanya `.param`/`.bin` ncnn yang kompatibel dengan binary realesrgan official (konvensi input blob `data`).
- `downloader.download_model` mengambil tiap file dengan urutan hemat: **salin dari `LOCAL_MIRROR`** (clone upscayl di sebelah repo, `<root>/../upscayl/resources/models`) bila ada, selain itu **unduh GitHub raw** `upscayl/upscayl` di commit ter-pin `PHOTO_MODEL_REF` (file yang diterima tidak pernah berubah diam-diam). Tujuan: `tools/models/` — langsung ketahuan oleh `list_models` tanpa ubah kode.
- Kategori foto/anime diturunkan dari `FOTO_MODEL_IDS` / `FOTO_FOLDER_IDS` saat scan; filter UI menyaring `ModelSpec.category`.
- Lisensi: pemakaian pribadi aman. Untuk rilis publik, ceklis lisensi per model di openmodeldb (varian komunitas Upscayl seperti Remacri/UltraSharp berlabel Non-Commercial dan sengaja tidak masuk katalog).

## Menambah Model Baru

1. Letakkan folder model di samping exe engine (mis. `tools/waifu2x-ncnn-vulkan-20220728-windows/models-swintt/`).
2. Pastikan penamaan file mengikuti kontrak engine (tabel di atas).
3. Jalankan ulang aplikasi — model otomatis muncul di dropdown lengkap dengan opsi skala/denoise yang valid. Tidak ada kode yang perlu diubah.

### Model swin_unet (paritas unlimited.waifu2x.net) — via ONNX, bukan ncnn

- Sumber model: repo [nagadomi/nunif](https://github.com/nagadomi/nunif) (PyTorch). **Dua jalur ncnn terbukti buntu** (riset 2026-11-28): (1) binary waifu2x-ncnn-vulkan menolak folder model baru + prepadding hardcoded; (2) konversi ncnn apa pun (pnnx maupun ONNX) crash pada reshape **6-dimensi** window-attention Swin — ncnn maksimal 4D. **DirectML juga gagal** menjalankan graf ini (3 varian ekspor: dinamis, statis-dynamo, statis-lama — semua crash di Reshape); jalur yang terbukti: **CPU** dan **WebGPU EP native** (`onnxruntime-ep-webgpu`, plugin ±18 MB via pip, Dawn → D3D12 — jalan di iGPU maupun GPU diskrit tanpa SDK vendor). Terukur 2026-11-29 (RTX 5050 + Radeon 780M, tile 256→1024): CPU 1346 ms → WebGPU ±145 ms (**9,3×**), PSNR vs CPU 126,6 (identik). CUDA EP (onnxruntime-gpu ±1,5 GB runtime NVIDIA, build CUDA 12.8 + driver ≥570) tidak diperlukan.
- Ekspor: `scripts/export_swin_onnx.py` (butuh env `tools/_convert_env/` — dibuat sekali via `scripts/convert_swin_unet.py setup`: venv torch CPU + clone nunif + pretrained resmi). Output `tools/models_onnx/{id}.onnx` + `.meta.json` (geometri terverifikasi PSNR ≥ 40 vs PyTorch per model). 33 model: art 1x/2x/4x, photo & art_scan 4x, v3 1x/2x — masing-masing level denoise -1 (tanpa), 0-3 yang tersedia di checkpoint.
- Konvensi id (diparse `_SWINUNET_FAMILY_RE`; keluarga = 1 entri UI + slider Denoise): `swinunet[-3]-{style}[-n{N}][-x{S}]` — akhiran `-x{S}` hanya bila skala native ≠ 4 (konvensi file 4x pertama); tanpa `-n` = tanpa denoise; level `-n{N}` dipetakan otomatis dari slider Denoise via `swin_model_file`. Ketersediaan skala mengikuti checkpoint asli nunif (art 1x = denoise-saja; foto/scan hanya 4x → 1x-3x diemulasi Downscayl; `resolve_pass_scale` memilih native terkecil ≥ permintaan). `swinunet-photo*` masuk kategori Foto, sisanya anime.
- Runtime engine: `pip install onnxruntime` otomatis via alur unduhan engine (bridge `download_engine` cabang swin). Runner `app/swin_runner.py` berjalan sebagai subprocess dengan interpreter aplikasi sendiri.

## Standar Dokumentasi

- Versi mengikuti [Semantic Versioning](https://semver.org/lang/id/).
- Riwayat perubahan mengikuti [Keep a Changelog](https://keepachangelog.com/id/1.1.0/) di `CHANGELOG.md`.
- Saat merilis: naikkan `APP_VERSION` di `app/__init__.py`, tambahkan entri changelog, sesuaikan tautan pembanding versi di bagian bawah changelog.
