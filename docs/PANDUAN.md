# 📖 Panduan Lengkap WaifuUpscaler

Panduan penggunaan sehari-hari: fitur detail, memilih model, dan mengatasi masalah.
Untuk ringkasan singkat lihat [README](../README.md); untuk riwayat versi lihat [CHANGELOG](../CHANGELOG.md).

---

## 🚀 Alur Dasar

1. Klik dua kali **`run.bat`** (setup pertama berjalan otomatis) — jendela terbuka langsung **maximized** memenuhi layar.
2. **Tarik & lepas** gambar/folder ke jendela — atau klik dua kali area daftar, atau pakai tombol *Tambah File/Folder*.
3. Atur **Engine → Model → Skala → Denoise** di panel *Engine & Kualitas*.
4. Tekan **▶ Mulai Proses** — pantau progres & panel Log.
5. Klik dua kali baris berstatus *Selesai* untuk pratinjau **sebelum/sesudah**.

## ✨ Fitur

- 🖱️ **Drag & drop** ke mana saja di jendela; drop folder memindai subfolder (bisa dimatikan).
- 🔄 **Opsi model otomatis**: model/skala/denoise yang tampil di UI dipindai dari file model asli di `tools/`, jadi kombinasi yang tidak ada tidak akan pernah ditawarkan.
- 🧑‍🎤 **Kategori model** (dropdown *Kategori*): filter daftar model jadi **Semua / Anime / Foto** — model foto real manusia langsung kelihatan tanpa menabur daftar anime.
- 📥 **Kelola model foto** (tombol *Kelola foto…*): unduh model foto ncnn tambahan (Upscayl Lite ±2,4 MB, Upscayl Standard ±33 MB) yang berjalan di engine Real-ESRGAN bawaan; file diambil dari clone upscayl lokal bila ada, selain itu GitHub (commit ter-pin). Model siap otomatis muncul di dropdown.
- 🎚️ **Emulasi skala 1x-3x** untuk model fixed-4x ala Upscayl: upscale native 4x lalu diturunkan LANCZOS — dropdown skala model 4x menawarkan 1x-4x lengkap. Keluarga Swin juga: `SwinUNet art` punya checkpoint native 1x (denoise saja), 2x, dan 4x — skala 3x dijalankan 4x lalu diturunkan.
- 🧯 **Preflight**: kombinasi divalidasi saat menekan Mulai — kalau bermasalah, muncul dialog penjelasan alih-alih gagal diam-diam per file.
- 🎚️ **Denoise tersinkron per skala**: saat ganti skala, slider otomatis menyesuaikan level yang tersedia.
- 🌸 **Engine Waifu2x Baru (Swin/ONNX)**: model generasi baru dari unlimited.waifu2x.net — `SwinUNet art` / `foto` / `art scan` / `v3 art`. Denoise dipilih lewat slider biasa (0–3, dipetakan ke checkpoint `-n{N}`), GPU via WebGPU (iGPU & GPU diskrit), fallback CPU otomatis.
- 🛠️ **Kelola engine & model** (tombol di bawah dropdown Engine): satu dialog untuk semua — engine yang sudah terpasang bertanda ✅, yang belum tampil abu-abu dengan tombol **Unduh** (engine ncnn, runtime Swin, dan 4 keluarga model Swin per keluarga). Setelah instalasi selesai, aplikasi menawarkan **restart otomatis** agar perubahan langsung terbaca.
- 🧱 **Ukuran tile**: VRAM kecil → pilih 64/128; Auto mengikuti ukuran gambar (juga dipakai runner Swin).
- 🧪 **Mode TTA 0/2/4** (dropdown): Mati · Flip ensemble (±2× waktu) · Ensemble penuh (≈8× internal) — paritas situs unlimited.waifu2x.net.
- 🌡️ **GPU hemat** (dropdown, engine Swin): jeda antar tile ala perilaku *bernapas* unlimited.waifu2x.net — **Mati** (penuh/tercepat), **Ringan · 10 ms** (±7% lebih lambat), **Ala web · 30 ms** (±20% lebih lambat; **default**). GPU tidak menyatu 100% terus-menerus: laptop lebih adem, GPU masih kebagian aplikasi lain saat batch panjang.
- 💾 **Semua pengaturan tersimpan segera saat diubah** (auto-persist) — menutup aplikasi kapan pun tidak menghilangkan pilihan terakhir, bahkan yang diubah tanpa pernah memproses; pemilihan model juga diingat per engine.
- ↺ **Reset pengaturan ke bawaan** (tombol di bawah *Kelola engine & model*): mengembalikan SEMUA pengaturan ke default lalu aplikasi restart otomatis — setelah konfirmasi, tidak bisa dibatalkan.
- 🫥 **Alpha channel Auto/Disable**: Auto meng-upscale transparansi lewat model (hanya gambar PNG/WebP transparan, ±2× waktu — tepi alpha lebih bersih); Disable tercepat (alpha bicubic). Output JPG selalu melewati pass alpha.
- 🖥️ **Pilihan GPU**: engine ncnn — terdeteksi otomatis, ada mode CPU darurat (sangat lambat). Engine Swin — **WebGPU**: iGPU & GPU diskrit terdeteksi, Auto memilih yang diskrit dulu, gagal apa pun jatuh ke CPU.
- 📊 Progres keseluruhan antrean, statistik, tombol **Batalkan** kapan saja.
- ☑️ **Checkbox per gambar**: tandai beberapa gambar (atau **Pilih Semua** / klik header kolom ☐) lalu tekan **🗑 Hapus Tercentang** untuk menghapus sekaligus. Tombol **🧹 Bersihkan Daftar** mengosongkan seluruh antrean, **🧹 Bersihkan Log** mengosongkan panel log. Gambar yang sedang diproses selalu dilindungi dari penghapusan.
- 🖼️ Pratinjau sebelum/sesudah: zoom Ctrl+scroll, pan, tombol Fit.
- 🗂️ **Mode tampilan daftar** (dropdown *Tampilan:* di toolbar): Detail, Ikon Kecil, Ikon Sedang, Ikon Besar, Ikon Ekstra Besar — thumbnail gambar tampil berdampingan dengan nama filenya, pilihan tersimpan otomatis.
- 🗂️ **Section bisa dilipat**: klik strip judul **Daftar Gambar**, **Pengaturan**, atau **Log** untuk collapse/expand (chevron ▾/▸). Saat satu section dilipat, section di bawahnya otomatis naik mengisi ruang kosongnya.
- 📖 **Menu Bantuan bawaan**: menu **Bantuan** di atas jendela berisi *Panduan & Fitur…* — jendela panduan lengkap & daftar seluruh fitur yang **tertanam di aplikasi** (tetap ada walau folder `docs/` tidak ikut), lengkap dengan dropdown *Lompat ke bagian*, tombol ⬆ Ke Atas, dan Esc untuk menutup. Bisa dibuka juga lewat tombol **❓ Panduan** di pojok kanan atas header atau tombol **F1**; menu ini juga memuat *Buka PANDUAN.md di editor* dan *Tentang WaifuUpscaler*.
- 📂 Output ke folder asal (dengan akhiran nama) atau folder khusus. Nama file output selalu diawali **tanggal-jam sampai detik** (`YYYYMMDD-HHMMSS-namafile.png`), jadi gambar yang sama bisa di-upscale **berkali-kali** tanpa menimpa hasil sebelumnya; dua sumber bernama sama yang diproses di antrean yang sama otomatis diberi akhiran ` (2)`.
- 💾 Ukuran jendela & semua pengaturan tersimpan otomatis di `config.json` (tersimpan segera saat diubah, bukan baru saat proses jalan — kecuali ukuran jendela, yang tersimpan saat ditutup).
- 🌸 Ikon aplikasi kustom (sakura) di title bar & taskbar; logo bunga di header **beranimasi berputar** dan melaju lebih cepat saat proses berjalan. Semua aset bisa dibuat ulang via `python scripts/make_icon.py`.

## 🎯 Memilih Model: Anime vs Foto

Filter dropdown **Kategori** jadi **Foto** untuk menyembunyikan model anime dan hanya menampilkan model foto real.

| Jenis gambar | Engine | Model | Skala | Catatan |
|---|---|---|---|---|
| Anime / ilustrasi (generasi baru) | **Waifu2x Baru (Swin)** | **SwinUNet art** | 1x/2x/4x | 1x = denoise saja; 3x diemulasi; denoise 0–3 via slider |
| Anime scan / manga | **Waifu2x Baru (Swin)** | **SwinUNet art scan** | 4x | Khusus materi scan; skala 1x-3x diemulasi |
| Foto (generasi baru) | **Waifu2x Baru (Swin)** | **SwinUNet foto** | 4x | Model foto swin_unet; skala 1x-3x diemulasi |
| Anime (v3 · ringan) | **Waifu2x Baru (Swin)** | **SwinUNet v3 art** | 1x/2x | v3 hanya punya checkpoint 1x & 2x |
| Anime / ilustrasi (terbaik) | Waifu2x | CUNET · kualitas terbaik | 1x/2x/4x | Denoise 1–2 untuk JPEG ber-noise |
| Anime / ilustrasi (cepat) | Waifu2x | UPCONV7 anime | 2x/4x | Paling responsif |
| Anime tajam | Real-CUGAN | SE / PRO | 2x–4x | **Khusus anime** — kurang cocok untuk foto |
| Anime super cepat (batch) | Real-ESRGAN | AnimeVideoV3 | 2x/3x/4x | Ideal untuk banyak file |
| **Foto manusia/objek (terbaik)** | **Real-ESRGAN** | **Upscayl Standard · foto umum** | 1x–4x | Kualitas foto terbaik di katalog; skala 1x-3x diemulasi |
| **Foto / gambar umum** | **Real-ESRGAN** | **x4plus · umum / foto** | 1x–4x | Model dunia-nyata bawaan; skala 1x-3x diemulasi |
| **Foto (cepat & ringan)** | **Real-ESRGAN** | **Upscayl Lite · foto cepat** | 1x–4x | Cukup 2,4 MB; paling responsif untuk kualitas sekelasnya |
| **Foto (cepat)** | **Waifu2x** | **UPCONV7 foto** | 2x/4x | Varian foto waifu2x |

> Baris **Upscayl Standard / Lite** perlu diunduh dulu lewat tombol **Kelola foto…** di panel *Engine & Kualitas*. Model engine lainnya tersedia setelah engine terunduh — tidak perlu unduhan tambahan. **Model Swin** (±624 MB) tidak ikut repo/unduhan otomatis — ekspor sekali lokal via `scripts/convert_swin_unet.py setup` + `scripts/export_swin_onnx.py` (lihat [Arsitektur](ARSITEKTUR.md)).

## 📁 Format File

- **Input langsung**: PNG, JPG/JPEG, WEBP
- **Dikonversi otomatis** ke PNG sementara: BMP, TIF/TIFF, GIF (frame pertama)
- **Output**: PNG (transparan aman) · JPG · WEBP + slider kualitas (40–100)

## 🧾 Membaca Panel Log

- `[HH:MM:SS] +N gambar masuk antrean` — file berhasil ditambahkan.
- `Selesai · 2.4s` — waktu proses per file.
- `[GAGAL] nama.png — <pesan>` — pesan asli dari engine; baris **Catatan:** di bawahnya adalah saran perbaikan otomatis (mis. Vulkan tidak tersedia → perbarui driver GPU).

## 🧯 Troubleshooting

| Masalah | Solusi |
|---|---|
| "Vulkan tidak tersedia" / engine langsung gagal | Perbarui driver GPU (NVIDIA/AMD/Intel). Darurat: pilih `CPU (-1)` di dropdown GPU (sangat lambat), atau pakai **Waifu2x Baru (Swin)** yang tidak butuh Vulkan. |
| Dialog "Kombinasi tidak tersedia" | Skala/denoise tidak punya file model — pilih kombinasi lain; UI memang hanya menampilkan yang valid. |
| Drag & drop tidak jalan | Jalankan lewat `run.bat` (GUI berbasis pywebview, butuh **WebView2 Runtime** yang sudah ada di Windows 10/11). |
| Engine Swin tidak kepakai GPU | Dropdown GPU: biarkan **Auto (WebGPU → CPU)** atau pilih device tertentu. Pastikan alur unduhan engine Swin sudah dijalankan (memasang onnxruntime + plugin WebGPU); tanpa GPU yang kompatibel → otomatis CPU. |
| Dropdown Model Swin kosong / model tidak muncul | Buka **🛠️ Kelola engine & model…** → unduh keluarga model yang diinginkan (art/foto/scan/v3) → restart saat diminta. Alternatif developer: ekspor lokal via `scripts/convert_swin_unet.py setup` + `scripts/export_swin_onnx.py`. |
| Engine diunduh ulang terus? | Folder `tools/` jangan dihapus/dibersihkan antivirus; whitelist jika perlu. |
| Hasil aneh di foto | Jangan pakai model anime — filter **Kategori: Foto** lalu pilih `Upscayl Standard · foto umum`, `x4plus · umum / foto` (Real-ESRGAN), atau `SwinUNet foto` (Waifu2x Baru). |
| Proses lambat / VRAM penuh | Kecilkan **Ukuran tile** (128/64), matikan **TTA**, atau turunkan skala. |
| Laptop panas / kipas meneriak saat proses | Nyalakan **GPU hemat** (Ringan/Ala web) di grup Performa — khusus engine Swin; proses ±7–20% lebih lambat tapi GPU tidak menyatu 100% terus. Alternatif: pilih **iGPU** (Radeon/Intel) di dropdown GPU. |
| Pengaturan berantakan / mau mulai dari awal | Tekan **↺ Reset pengaturan ke bawaan** (di bawah tombol *Kelola*) — semua kembali ke default dan aplikasi restart otomatis (tidak bisa dibatalkan setelah dikonfirmasi). |

## 📁 Struktur Folder

```
waifu-upscaler/
├── run.bat            ← klik dua kali file ini
├── requirements.txt
├── config.json        ← dibuat otomatis (pengaturan tersimpan)
├── app/               ← kode Python (GUI pywebview + integrasi engine) + ui/ + assets/ (ikon)
├── scripts/           ← generator aset & riset model (make_icon.py, export_swin_onnx.py, convert_swin_unet.py)
├── tools/             ← engine ncnn-Vulkan + model ncnn + models_onnx/ (Swin; diabaikan git)
├── output/            ← folder output bawaan
└── docs/              ← dokumentasi
```
