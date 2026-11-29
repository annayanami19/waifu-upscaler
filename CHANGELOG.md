# Changelog

Semua perubahan penting pada proyek ini akan didokumentasikan di file ini.

Format mengikuti [Keep a Changelog](https://keepachangelog.com/id/1.1.0/),
dan versi mengikuti [Semantic Versioning](https://semver.org/lang/id/).

## [2.5.0] - 2026-11-29

### Ditambahkan

- **Setting "GPU hemat"** untuk engine Swin (dropdown di grup Performa) — jeda antar tile ala perilaku *bernapas* [unlimited.waifu2x.net](https://unlimited.waifu2x.net/), yang memberi jeda event-loop antar tile sehingga GPU tidak menyatu 100% terus-menerus. Opsi: **Mati** (penuh/tercepat), **Ringan · 10 ms** (±7% lebih lambat), **Ala web · 30 ms** (±20% lebih lambat) — **default: Ala web**. Diimplementasi sebagai `--throttle-ms` di runner (`time.sleep` per tile — Windows 10+ memakai waitable timer resolusi tinggi), diteruskan `build_commands` dari config `gpu_throttle_ms`; engine ncnn mengabaikan nilai ini. Manfaat: laptop lebih adem & GPU masih kebagian aplikasi lain saat batch panjang — total kerja sama, jeda hanya menyebarkan waktu.
- **Auto-persist semua pengaturan** — mengubah pengaturan apa pun (dropdown GPU/tile/TTA/alpha/GPU hemat, kategori, model, skala, slider denoise & kualitas, format, output mode, suffix, folder output, checkbox, tampilan daftar) langsung tersimpan (debounce 400 ms) tanpa perlu antrean jalan dulu; pemilihan **model per engine** (`model_<engine>`) kini juga tersimpan lewat `save_config`, bukan hanya saat antrean mulai.
- **Tombol "↺ Reset pengaturan ke bawaan"** (di bawah tombol Kelola) — mengembalikan SEMUA pengaturan ke nilai default (`reset_settings`), lalu **aplikasi restart otomatis** agar UI membaca ulang bersih; setelah konfirmasi, restart tidak bisa dibatalkan (proses baru di-spawn, proses lama berhenti 0,8 s kemudian — pola yang sama dengan restart instalasi). Mode `--serve` mereset tanpa restart.
- **Aplikasi selalu terbuka maximized** (`create_window(maximized=True)`) — tidak perlu memaksimalkan manual lagi; geometry tersimpan kadang menempatkan jendela di luar layar. width/height tersimpan tetap dipakai sebagai ukuran *restore-down*.

### Diubah

- Versi 2.4.0 → 2.5.0; test suite kini 110 unit test.

## [2.4.0] - 2026-11-29

### Ditambahkan

- **Dialog "🛠️ Kelola engine & model"** (tombol di bawah dropdown Engine) — satu tempat untuk memasang semuanya: semua engine + 4 keluarga model Swin terlist dengan status (**✅ terpasang** / abu-abu = belum), yang belum punya tombol **Unduh** per item (`manage_list`/`manage_download`). Model Swin kini punya sumber unduhan resmi: zip per keluarga di [Release `swin-models-v1`](https://github.com/annayanami19/waifu-upscaler/releases/tag/swin-models-v1) repo ini (`download_swin_family` → ekstrak ke `tools/models_onnx/`, verifikasi file dasar keluarga, zip menyertakan LICENSE MIT nagadomi). Setelah instalasi berhasil, aplikasi menawarkan **restart otomatis** (`restart_app`: spawn proses baru → proses lama berhenti) agar scan ulang bersih; mode `--serve` menolak restart dengan pesan.

### Diubah

- Versi 2.3.0 → 2.4.0; test suite kini 107 unit test.

## [2.3.0] - 2026-11-29

### Ditambahkan

- **Akselerasi GPU WebGPU untuk engine Swin (ONNX)** — melalui plugin resmi [`onnxruntime-ep-webgpu`](https://pypi.org/project/onnxruntime-ep-webgpu) (±18 MB, Dawn → D3D12/DXGI): jalan di **iGPU maupun GPU diskrit** tanpa SDK vendor (bandingkan jalur CUDA ±1,5 GB yang hanya melayani NVIDIA). Dropdown GPU kini mengenali engine Swin: **Auto (WebGPU → CPU)** — memilih GPU diskrit lebih dulu — daftar device hasil enumerasi runner (`--list-devices`, nama & tanda dGPU dari metadata DXGI), dan **CPU** paksa. Kegagalan WebGPU apa pun (plugin absen, device tidak ada, init gagal) jatuh ke CPU secara otomatis — antrean tidak pernah mati gara-gara GPU. Terukur (RTX 5050 Laptop + Radeon 780M, tile 256→1024): CPU 1346 ms → WebGPU ±145 ms (**9,3× lebih cepat**), hasil numerik identik (PSNR 126,6 vs CPU).

### Diubah

- `ensure_swin_runtime` kini memasang `onnxruntime>=1.24.4` + plugin `onnxruntime-ep-webgpu` sekaligus; catatan engine & dropdown GPU tidak lagi menyembunyikan baris GPU untuk Swin (dulu label "Auto (pilihan Vulkan)" tampil menyesatkan).
- Versi 2.2.1 → 2.3.0; test suite kini 103 unit test.

## [2.2.1] - 2026-11-29

### Diperbaiki

- **Engine Swin kini memakai slider Denoise yang sudah ada** — varian noise tidak lagi ditampilkan sebagai model terpisah ("noise 0/1/2/3"); satu keluarga = satu entri model (`SwinUNet art`, `SwinUNet foto`, `SwinUNet art scan`, `SwinUNet v3 art`) dan level denoise dipetakan otomatis ke file checkpoint `-n{N}` yang tepat (`swin_model_file`), persis pola engine waifu2x/realcugan. Dulu slider Denoise selalu tampil "tidak tersedia di skala ini".
- **Skala lengkap per keluarga** — checkpoint native yang sebelumnya tidak diekspor kini dihasilkan `scripts/export_swin_onnx.py`: `SwinUNet art` punya native 1x (denoise saja), 2x, dan 4x; `SwinUNet v3 art` punya 1x dan 2x; `SwinUNet foto`/`art scan` 4x dengan 1x–3x diemulasi ala Upscayl. UI menandai skala emulasi di note model, label "1x (denoise saja)" hanya muncul bila 1x memang native, dan `resolve_pass_scale` kini memilih skala native terkecil yang ≥ permintaan (dulu selalu maksimum — art 3x kini 4x→turun, bukan buang kualitas).
- **Dropdown GPU dirapikan untuk engine Swin** — baris GPU disembunyikan saat engine terpilih (engine ONNX ini memang berjalan di CPU; dulu label "Auto (pilihan Vulkan)" tampil menyesatkan tanpa opsi apa pun).
- **Tile diteruskan ke runner Swin** (`--tile`, Auto = 256) — dulu dropdown Ukuran tile diabaikan selalu-harus 256.

### Diubah

- Versi 2.2.0 → 2.2.1; test suite kini 101 unit test.

## [2.2.0] - 2026-11-29

### Ditambahkan

- **Engine ke-4: "Waifu2x Baru · Swin (ONNX)"** — membawa keluarga model waifu2x generasi baru dari [unlimited.waifu2x.net](https://unlimited.waifu2x.net/) (swin_unet art / art scan / photo + swin_unet_v3) ke aplikasi:
  - **Model ONNX dinamis** diekspor dari pretrained resmi nunif via `scripts/export_swin_onnx.py` (env terisolasi `tools/_convert_env/`, torch sekali pakai untuk ekspor; runtime aplikasi cukup onnxruntime CPU) ke `tools/models_onnx/`. Geometri tiap model (grid 48 / offset 16 / crop 16) diverifikasi empiris saat ekspor + disimpan ke `{id}.meta.json`.
  - **`app/swin_runner.py`** — runner subprocess (argv `-i/-o/--model/--scale/--tta`, progres `%` per tile di-parse `run_engine`, batal via terminate watcher yang sudah ada): tile 256 px + overlap 24 px dengan feather-blend kanvas/bobot, padding valid-size ala tiling JS situs, alpha input di-resize bicubic ×scale (alpha lewat model tetap ditangani pipeline bridge).
  - **Runtime otomatis & general**: `pip install onnxruntime` (±60 MB) via alur unduhan engine yang sudah ada (`download_engine` cabang swin); berjalan di CPU semua PC — paritas hasil terverifikasi PSNR ≈ 121 dB vs PyTorch, ±1,3 s per tile 256→1024 di CPU laptop. DirectML/DML terbukti tidak mendukung Reshape dinamis milik window-attention (dipakai situs lewat WebGPU yang hanya ada di browser).
  - Integrasi penuh pola yang ada: chips engine, dropdown model (label + kategori foto/anime), emulasi skala 1–4 untuk model 4x, alpha Auto/Disable, TTA 0/2/4 (level 2 = 2 pass flip, level 4 = ensemble 8 transform di runner), preflight `validate_combo` (file `.onnx`, tanpa cek `.bin`), `find_exe` = kesiapan paket onnxruntime.
- **`scripts/export_swin_onnx.py`** — ekspor massal 20 model (art/photo/scan 4x noise 0-3 + tanpa denoise; v3 2x) + verifikasi numerik per model.

### Diubah

- Versi 2.1.0 → 2.2.0; test suite kini 97 unit test.

## [2.1.0] - 2026-11-29

### Ditambahkan

- **Paritas pengaturan dengan unlimited.waifu2x.net** — tiga gap hasil riset ditutup:
  - **Mode TTA ber-level 0 / 2 / 4** (dropdown menggantikan switch): level 4 = ensemble 8 transform via flag `-x` binary (setara TTA=4 situs), level 2 = ensemble flip yang diemulasi di Python (pass kedua pada input tercermin → dicermin balik → dirata-rata `Image.blend` 0,5). Config `tta` lama boolean dimigrasi otomatis (`true→4`, `false→0`), dan restore TTA saat startup yang selama ini tidak pernah diterapkan ke UI kini benar.
  - **Alpha Channel Auto / Disable** — paritas situs: *Auto* meng-upscale kanal alpha lewat model (pola waifu2x asli: alpha di-expand ke 3 kanal → pass model kedua → dirata-rata; hanya untuk gambar transparan & output PNG/WebP, ±2× waktu); *Disable* = perilaku bawaan binary (alpha bicubic, tercepat). Output JPG selalu melewati pass alpha (alpha memang diratakan ke putih).
  - **Keluarga model swin_unet (art / art scan / foto) + swin_unet_v3** via konversi ncnn sekali pakai — skrip dev `scripts/convert_swin_unet.py` (stage `setup`/`poc`/`convert`/`verify`/`cleanup`): torch CPU terisolasi di `tools/_convert_env/` (gitignored, tak mengotori .venv), TorchScript → pnnx → blob di-rewrite ke konvensi `data`/`output`, hasil `.param/.bin` di `tools/models/` otomatis terdeteksi scanner sebagai model Real-ESRGAN. Gerbang POC: PSNR vs referensi PyTorch ≥ 28 + konsistensi tile ≥ 40 sebelum konversi massal. Label & kategori otomatis (`swinunet-photo*` → kategori Foto; sisanya anime). Latar riset: binary waifu2x-ncnn-vulkan menolak folder model baru (validasi nama + prepadding hardcoded), sedangkan binary realesrgan menerima `.param/.bin` dinamis.
- **`SUFFIX_IN_NAME_IDS` + `realesrgan_binary_name`** (engines.py) — aturan nama `-n` binary realesrgan tergeneralisasi: `realesr-animevideov3` tetap di-suffix `-x{scale}` oleh binary, model konversi 2x native (swinunet3) memakai file `{id}-x{scale}.param` tanpa menyentuh binary.

### Diubah

- **`build_commands` tta: bool → int 0/2/4**; flag `-x` hanya untuk level 4. Test di-update mengikuti kontrak baru.

## [2.0.0] - 2026-11-23

### Diubah

- **UI penuh HTML modern menggantikan Tkinter** — seluruh antarmuka ditulis ulang sebagai HTML/CSS/JS (`app/ui/`) yang dirender di jendela native via **pywebview** (WebView2 bawaan Windows — tanpa bundel browser). Tema gelap sakura dengan glassmorphism, dropdown custom ber-tema, drawer Log terpisah yang slide dari kanan, panel pratinjau sebelum/sesudah dengan slider zoom & pan, serta animasi logo & kelopak sakura yang melaju cepat saat proses berjalan. Semua fitur v1.6.0 tetap tersedia: drag & drop, 5 mode tampilan (Detail–Ekstra Besar) dengan thumbnail, checkbox + Pilih Semua + Hapus Tercentang, menu konteks klik-kanan, kategori model & Kelola model foto, emulasi skala 1x-3x, Panduan & Fitur (F1), Tentang, persist `config.json`, dan info status engine di header.
- **`app/gui.py` (Tkinter) dihapus** — logika UI kini di `app/ui/app.js`; logika proses tetap terpisah di `app/engines.py` & `app/downloader.py` (tidak tersentuh kecuali perbaikan cancel). Dependensi `tkinterdnd2` diganti `pywebview`.

### Ditambahkan

- **`app/bridge.py`** — jembatan Python↔JavaScript: semua aksi UI memanggil method bridge (`window.pywebview.api.*`), event progres/log/status didorong ke UI secara asinkron. Mode `python -m app.main --serve` menjalankan UI yang sama di browser (127.0.0.1:8791) untuk pengujian — endpoint HTTP memetakan method yang identik dengan bridge desktop.
- **Suite pengujian `tests/`** — 68 unit test pytest (positif & negatif): config, pemindaian/validasi model 3 engine, build perintah, emulasi skala, encode output, antrean end-to-end dengan engine mock, proteksi item saat proses, dedupe output, thumbnail, katalog & unduhan model foto, server HTTP. Plus checklist pengujian interaksi UI di browser.
- **"Buka file" dengan aplikasi default Windows** — tombol ↗ di tiap baris Detail dan kartu ikon, plus dua entri baru di menu klik-kanan (*Buka file asal/hasil — aplikasi default*). Memakai `os.startfile` (ShellExecuteW): `.png` terbuka di aplikasi Photos/viewer default persis seperti klik-ganda di Explorer, tanpa menunggu aplikasinya ditutup.
- **Empat mode pembanding di jendela Pratinjau** (pola standar diff gambar): **Tunggal** (radio Sesudah/Sebelum seperti sebelumnya), **Geser** — pembatas yang digeser (drag ↔ atau panah kiri/kanan) menyingkap gambar sesudah di atas gambar sebelum via `clip-path`, berlabel Sebelum/Sesudah; **Baur** — onion-skin, slider opasitas mencampur kedua gambar; **Beda** — piksel yang identik menjadi hitam (`mix-blend-mode: difference`), perubahan menyala. Zoom & pan berlaku di semua mode.
- **2 unit test baru** untuk `open_path` (sukses via mock `os.startfile` + jalur HTTP) — total 71.

### Diperbaiki

- **Dropdown engine menampilkan "…" dan komponen di bawahnya tampil meski engine belum dipilih** — dua masalah sekaligus: (1) label tombol engine **tidak pernah disinkron saat aplikasi dimuat** (hanya diset saat pengguna memilih), jadi selamanya menampilkan "…" default HTML walau engine sudah tersimpan di config; (2) tidak ada konsep "belum dipilih" — engine selalu diam-diam di-default ke waifu2x. Kini: config tanpa engine menampilkan placeholder **"Pilih engine…"** (redup miring) dan komponen **Kategori, Model, Skala, Denoise baru muncul setelah engine dipilih** (menyesuaikan engine yang dipilih); label tombol selalu mencerminkan pilihan aktif; Mulai Proses menolak dengan pesan "Pilih engine dulu" saat belum ada pilihan; dan pilihan engine langsung dipersist ke config (dulu baru tersimpan setelah antrean dijalankan). Terverifikasi di browser: load dengan config "Real-CUGAN" → label benar; state kosong → 4 field tersembunyi; pilih Waifu2x → field muncul terisi; tombol Mulai tanpa engine → `start_queue` tidak pernah dipanggil.
- **Garis isian (pink) slider tidak menempel di titik thumb** — tiga penyebab berbeda, semuanya beres: (1) slider **Opasitas** (mode Baur) tidak pernah memperbarui `--fill` saat digeser, jadi garis pink diam di 50% sementara thumb-nya berjalan — fungsinya benar, tampilannya salah; (2) posisi warna-stop gradient dihitung dari lebar penuh track, padahal thumb browser berjalan di `lebar − 15px` — kini dihitung lewat formula baku `calc(pct% + (0,5 − pct/100) × 15px)` sehingga garis selalu berakhir tepat di pusat thumb pada **semua** slider (Opasitas, Zoom, Denoise, Kualitas); (3) **thumb zoom kini tersinkron sejak pratinjau dibuka** — `openPreview` memanggil sinkronisasi Fit secara eksplisit, tidak lagi mewarisi nilai default HTML 100 (terlihat hanya saat pertama dibuka, sesuai laporan: "zoom cuman di awal"). Terverifikasi di browser: selisih garis-vs-thumb 0 px pada Fit 75% dan opasitas 20/30/80%.

- **Delay lama saat menekan ■ Batalkan** — dulu `cancel_event` hanya dicek saat engine mengeluarkan baris stdout baru; engine yang sibuk (tanpa output) membuat pembatalan menggantung hingga puluhan detik. Kini *watcher thread* memantau event setiap 50 ms dan langsung `terminate()` (fallback `kill()`) — pembatalan terverifikasi < 5 detik pada engine yang diam total, dan UI berubah "Membatalkan…" seketika saat tombol ditekan.
- **Desktop gagal memuat state awal & drag & drop tidak berfungsi** — dua perbaikan menyusul migrasi pywebview: (1) deteksi mode desktop vs `--serve` kini lewat penanda `window.__SERVE_HTTP__` yang disuntik server `--serve` (pywebview desktop juga menyajikan UI lewat server HTTP internalnya, jadi protokol `http:` bukan penanda yang sah), dan listener `pywebviewready` dipindah ke `window` tempat event itu di-dispatch; (2) handler drop Python membaca `e['dataTransfer']['files'][…]['pywebviewFullPath']` sesuai pywebview 6 (key `domTransfer` pada contoh dokumen lama tidak ada lagi) dan `dragover`/`drop` kini ditahan di level document via `DOMEventHandler(prevent_default=True)` sehingga seluruh jendela menjadi target drop yang sah — bukan hanya area dropzone. Dragover sengaja tidak didengarkan dari Python: event itu menyala terus-menerus selama hover dan tiap panggilan menyendam pesan besar ke antrean WebView2 sehingga pesan drop antre di belakangnya (terasa delay saat drop; debounce bawaan pywebview 6.2.1 juga cacat — timer-nya dibuat ulang per event). Penahanan dragover kini JS murni, dan drop terukur terproses sama cepatnya dengan atau tanpa banjir dragover.
- **Ikon judul & taskbar masih ikon Python** — pywebview 6 hanya membaca ikon dari argumen `webview.start(icon=...)`; tanpa itu ia mengekstrak ikon dari executable yang berjalan (`python.exe`). Kini `icon.ico` multi-ukuran (16–256 px) dipasang lewat argumen tersebut, sehingga ikon jendela terpasang sendiri (`WM_GETICON` ICON_BIG/ICON_SMALL) dan taskbar tidak lagi jatuh ke fallback ikon Python.
- **Logo header terlihat tipis** — UI baru menggambar ulang bunga sakura sebagai SVG buatan sendiri (4 kelopak kecil putih semi-transparan) alih-alih memakai `app/assets/logo.png` asli. Header kembali memakai master RGBA asli (sama seperti UI lama) lewat data-URI dari bridge, tetap berputar dan melaju cepat saat proses berjalan; ikut dijadikan favicon.

## [1.6.0] - 2026-11-20

### Ditambahkan

- **Menu Bantuan bawaan** — menubar baru di atas jendela berisi *Panduan & Fitur…*, *Buka PANDUAN.md di editor*, dan *Tentang WaifuUpscaler*. Jendela *Panduan & Fitur* menampilkan panduan lengkap + daftar seluruh fitur yang **tertanam di aplikasi** (`app/panduan.py`, tetap ada walau folder `docs/` tidak ikut) dengan dropdown *Lompat ke bagian*, tombol ⬆ Ke Atas, scroll roda mouse, dan Esc untuk menutup. Dibuka juga lewat tombol **❓ Panduan** di pojok kanan atas header atau tombol **F1**.
- **Penamaan output ber-cap waktu** — semua nama file output kini diawali tanggal-jam sampai detik (`YYYYMMDD-HHMMSS-namafile.ext`, contoh: `20261120-143052-gambar.png`). Mode folder asal ikut memakai cap waktu di depan (akhiran `_upscaled` tetap dipertahankan), mode folder khusus memakai `tanggal-jam-namafile.ext`.

### Diubah

- **Fitur "Lewati file yang output-nya sudah ada" dihapus** — digantikan cap waktu di atas: gambar yang sama kini bisa di-upscale berkali-kali dan setiap hasil tersimpan sebagai file baru, tidak pernah menimpa hasil sebelumnya. Checkbox serta kunci `skip_existing` di `config.json` tidak lagi dipakai (nilai sisa di config lama diabaikan otomatis).

### Diperbaiki

- **Navigasi "Lompat ke bagian" di jendela Panduan & Fitur** — lompatan sebelumnya tidak sesuai karena dua hal: gravitasi mark bawaan (`right`) mendorong mark ke baris kosong sesudah judul, dan `yview_pickplace` tidak menggerakkan view bila bagian tujuan kebetulan sudah terlihat. Kini mark dipasang dengan gravitasi `left` (persis di baris judulnya) dan lompatan mengukur posisi piksel baris judul (`see` + `dlineinfo` + `yview_scroll`) sehingga judul bagian selalu mendarat di puncak jendela.

## [1.5.0] - 2026-11-18

### Ditambahkan

- **Dukungan foto real manusia** — tiga fitur baru dari referensi arsitektur Upscayl:
  - **Kategori model (Semua/Anime/Foto)** — dropdown *Kategori* baru di panel *Engine & Kualitas* memfilter daftar model; kategori ditandai otomatis dari id model (`realesrgan-x4plus`, `upscayl-*`, `upconv7-photo` = foto; sisanya anime). Pilihan tersimpan di `config.json`.
  - **Kelola model foto** — dialog baru (tombol *Kelola foto…*) berisi katalog model foto ncnn yang kompatibel dengan engine Real-ESRGAN yang sudah ada: **Upscayl Lite** (±2,4 MB, cepat) dan **Upscayl Standard** (±33 MB, kualitas umum terbaik). File diambil hemat: disalin dari clone upscayl lokal bila ada, selain itu diunduh dari repo resmi `upscayl/upscayl` (commit ter-pin). Model siap langsung muncul di dropdown tanpa ubah kode.
  - **Emulasi skala 1x-3x ala Upscayl ("Downscayl")** — model fixed-4x (x4plus, model foto Upscayl) kini bisa dipakai di skala 1x/2x/3x: inferensi dijalankan penuh di skala native 4x lalu hasilnya diturunkan LANCZOS di Python (binary official realesrgan tidak punya downscale bawaan). Dropdown skala model 4x kini menawarkan 1x-4x lengkap dengan catatan emulasi.
- Script uji headless `scripts/test_foto_models.py` — memverifikasi kategori, argumen skala, dan alur end-to-end (PNG uji 64×64 → engine → 256×256 → downscale 128×128) tanpa GUI.

### Catatan

- Model Upscayl yang diunduh berlisensi pemakaian pribadi yang sah; untuk rilis publik, ceklis lisensi per model (varian komunitas seperti Remacri/UltraSharp di Upscayl berlabel Non-Commercial — tidak diikutkan katalog).
- Branding aplikasi kini menyebut anime **& foto** (judul jendela + subtitle header).

## [1.4.0] - 2026-10-03

### Ditambahkan

- **Logo aplikasi di header, beranimasi** — emoji 🌸 pada judul diganti logo bunga sakura asli aplikasi. Bunga **berputar terus-menerus** di header dan **melaju lebih cepat selama proses upscale berjalan**, berhenti menggambar saat jendela diminimize (hemat CPU). Framanya dirender saat aplikasi jalan dari master `app/assets/logo.png` (RGBA resolusi tinggi, dirotasi PIL) — bukan GIF — sehingga bebas artefak bintik palet. Aset dibuat ulang via `python scripts/make_icon.py`.

## [1.3.0] - 2026-10-03

### Ditambahkan

- **Collapse/uncollapse section** — panel **Daftar Gambar**, **Pengaturan**, dan **Log** bisa dilipat/bentangkan lewat strip judul masing-masing (chevron ▾/▸); saat dilipat hanya strip judul yang tampil, section di bawahnya **otomatis naik mengisi ruang**, dan posisi grid tiap panel diingat saat di-expand kembali.
- **Mode tampilan daftar gambar** — seperti menu View di Windows Explorer: **Detail**, **Ikon Kecil**, **Ikon Sedang**, **Ikon Besar**, dan **Ikon Ekstra Besar**. Thumbnail gambar tampil di daftar berdampingan dengan nama file; pilihan tersimpan otomatis di config.
- Thumbnail dibuat di **background thread** (UI tetap responsif), menghormati **orientasi EXIF** kamera, memakai placeholder saat dimuat, dan file yang gagal dibaca ditampilkan sebagai kotak placeholder.

## [1.2.0] - 2026-10-03

### Ditambahkan

- **Ikon aplikasi kustom** (bunga sakura) untuk title bar, taskbar, dan Alt-Tab — tidak lagi memakai ikon Python bawaan. Aset di `app/assets/` (`.ico` multi-ukuran 16–256 px + `.png` fallback), dibuat ulang dengan `python scripts/make_icon.py`.
- **Checkbox per gambar** di kolom paling kiri daftar — klik untuk menandai gambar yang ingin dihapus, lalu hapus semuanya sekaligus lewat tombol **🗑 Hapus Tercentang (N)** (sebelumnya hanya bisa hapus satu per satu).
- **Pilih Semua**: centang/lepas semua gambar sekaligus lewat checkbox di toolbar atau klik header kolom ☐ (menampilkan ▣ saat sebagian tercentang).
- **Bersihkan Daftar**: tombol untuk mengosongkan seluruh daftar gambar sekali klik (dipindah ke toolbar daftar gambar).
- **Bersihkan Log**: tombol untuk mengosongkan panel log.
- Menu klik-kanan kini punya aksi **Centang / Lepas centang pilihan**.

### Diperbaiki

- **Worker crash saat item dihapus dari daftar** ketika antrean sedang berjalan (`KeyError` karena item tidak lagi ada di daftar) — kini item yang sudah dihapus otomatis dilewati dengan aman.
- Hapus borongan melindungi gambar yang **sedang diproses** — item itu dilewati dan jumlahnya diberitahukan di log.
- Klik ganda di kolom centang tidak lagi memicu aksi pratinjau.

## [1.1.0] - 2026-10-01

### Ditambahkan

- **Pemindaian model otomatis**: daftar model, skala, dan level denoise kini dibaca langsung dari file model di folder `tools/`, mengikuti aturan penamaan source resmi tiap engine — aplikasi tidak pernah menawarkan kombinasi yang tidak ada.
- **Preflight validasi**: kombinasi engine/model/skala/denoise dicek sebelum antrean dimulai; bila tidak valid muncul dialog penjelasan, bukan gagal per-file.
- Slider denoise **tersinkron per skala**: level yang tidak tersedia otomatis di-snap ke terdekat (mis. Real-CUGAN SE 3x hanya punya -1/0/3).
- Ukuran, posisi, dan status **maximize jendela diingat** antar sesi.
- Konten aplikasi **scrollable** (roda mouse) dengan footer tombol aksi yang selalu terlihat.
- Hint diagnostik otomatis pada pesan error engine (Vulkan, GPU invalid, file gambar/model).

### Diperbaiki

- **Tombol Mulai Proses gagal untuk semua file** — `KeyError: 'model'` karena key konfigurasi tidak pernah diisi saat tombol Start ditekan.
- Tombol Mulai **terpotong/tidak terlihat** saat jendela kecil karena tidak ada scroll.
- Layout **tidak mengikuti** saat jendela di-maximize (bobot grid belum diatur).
- **Tabrakan nama file output** di folder khusus — dua sumber bernama sama kini otomatis diberi akhiran ` (2)`.
- Menu klik-kanan **"Buka lokasi hasil"** tidak berfungsi (salah sintaks `os.startfile`).
- **Deteksi GPU membekukan UI** saat berganti engine — kini berjalan di background thread dan di-cache.
- Daftar model tidak cocok dengan isi `tools/` (mis. `realesrnet-x4plus` tidak ada di zip Windows; Real-CUGAN PRO hanya 2x/3x).

### Diubah

- Progress bar kini menampilkan **progres keseluruhan antrean** (sebelumnya hanya per-file yang berulang 0–100).
- README diringkas menjadi deskripsi singkat; detail dipindah ke `docs/`.

## [1.0.0] - 2026-09-28

### Ditambahkan

- Rilis perdana: GUI tkinter bertema gelap dengan **drag & drop** (tkinterdnd2) untuk gambar maupun folder.
- Tiga engine upscaler ncnn-Vulkan siap pakai — **waifu2x**, **Real-CUGAN**, **Real-ESRGAN** — dengan unduhan otomatis saat dibutuhkan.
- Batch queue dengan status per file, progres, tombol batalkan, dan log berwarna.
- Pratinjau **sebelum/sesudah** dengan zoom (Ctrl+scroll) dan pan.
- Output PNG (transparan aman) / JPG / WebP dengan slider kualitas; folder asal atau folder khusus; opsi lewati file yang sudah ada.
- Pengaturan ukuran tile untuk VRAM terbatas, mode TTA, pemilihan GPU/CPU.
- Semua pengaturan tersimpan otomatis ke `config.json`.
