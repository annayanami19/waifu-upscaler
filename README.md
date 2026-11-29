# 🌸 WaifuUpscaler

<p align="center">
  <b>Upscale gambar anime &amp; foto di GPU — tanpa PyTorch, tanpa ribet.</b><br>
  Klik dua kali <code>run.bat</code>, tarik-lepas gambarnya, selesai.
</p>

---

**WaifuUpscaler** adalah aplikasi GUI Windows untuk *image upscaling* yang ditenagai **empat engine**: tiga ncnn-Vulkan terbukti di komunitas (**waifu2x**, **Real-CUGAN**, **Real-ESRGAN**) + satu jalur baru **Waifu2x Baru · Swin (ONNX)** — model generasi baru dari situs [unlimited.waifu2x.net](https://unlimited.waifu2x.net/) yang berjalan via **WebGPU** (iGPU/GPU diskrit) atau CPU. Engine ncnn berjalan di GPU kamu (NVIDIA/AMD/Intel dengan driver Vulkan) lewat executable portabel — tanpa install PyTorch atau environment AI berat.

## ✨ Sekilas Fitur

- 🖱️ **Drag & drop** gambar atau folder (bisa rekursif) ke jendela
- 🖼️ **Mode tampilan daftar gambar** — Detail / Ikon Kecil / Sedang / Besar / Ekstra Besar ala Windows Explorer: thumbnail tampil di daftar, nama file tetap terlihat
- 🗂️ **Section bisa dilipat** — panel **Daftar Gambar**, **Pengaturan**, dan **Log** di-collapse/expand lewat strip judulnya (chevron ▾/▸); section di bawahnya otomatis naik mengisi ruang
- 📖 **Menu Bantuan bawaan** — jendela **Panduan & Fitur** berisi panduan lengkap + daftar seluruh fitur yang tertanam di aplikasi (dropdown *Lompat ke bagian*); dibuka via menu **Bantuan**, tombol **❓ Panduan** di header, atau tombol **F1**
- 🌸 **Ikon aplikasi kustom** (sakura) di title bar & taskbar — aset `.ico` multi-ukuran, bisa dibuat ulang via `scripts/make_icon.py`; **logo di header beranimasi** (bunga berputar, makin cepat saat proses jalan)
- ⚙️ **4 engine** + model **anime & foto** — opsi dipindai otomatis dari folder `tools/`
- 🌸 **Waifu2x Baru · Swin (ONNX)** — keluarga model swin_unet & v3 dari unlimited.waifu2x.net: `SwinUNet art` (native 1x denoise-saja / 2x / 4x), `SwinUNet foto`, `SwinUNet art scan`, `SwinUNet v3 art` — level denoise dipilih lewat slider biasa (0–3), skala lainnya diemulasi ala Upscayl
- ⚡ **GPU otomatis dua jalur** — engine ncnn pakai **Vulkan** (GPU/CPU bisa dipilih), engine Swin pakai **WebGPU**: iGPU maupun GPU diskrit, Auto memilih yang diskrit dulu, gagal apa pun fallback CPU
- 🌡️ **GPU hemat** (engine Swin) — jeda antar tile ala perilaku *bernapas* unlimited.waifu2x.net: GPU tidak menyatu 100% terus (laptop lebih adem) dengan biaya ±7–20% waktu; default **Ala web · 30 ms**
- 💾 **Pengaturan tersimpan segera saat diubah** — tutup aplikasi kapan pun tanpa kehilangan pilihan; model diingat per engine; tombol **↺ Reset pengaturan ke bawaan** mengembalikan semuanya ke default + restart otomatis
- 🖥️ Terbuka langsung **maximized** — tanpa jendela nyasar ke luar layar
- 🫥 **Alpha channel Auto/Disable** + **Mode TTA 0/2/4** — paritas penuh dengan pengaturan unlimited.waifu2x.net
- 🧑‍🎤 **Kategori model (Semua/Anime/Foto)** — filter dropdown model; model foto real manusia terpisah rapi dari anime
- 📥 **Kelola model foto** — unduh model foto Upscayl (Lite ±2,4 MB / Standard ±33 MB) yang berjalan di engine Real-ESRGAN bawaan; hemat (mirror lokal dulu, baru GitHub)
- 🔍 Skala 1x–4x, level denoise tersinkron otomatis dengan skala & model terpilih; model fixed-4x mendukung skala 1x-3x via **emulasi Downscayl** ala Upscayl
- 📦 Batch queue + progres, output PNG / JPG / WebP, folder output fleksibel; nama output diawali tanggal-jam sampai detik (`YYYYMMDD-HHMMSS-namafile.png`) — gambar sama bisa di-upscale berkali-kali tanpa saling menimpa
- ☑️ Checkbox per gambar + **Pilih Semua** — hapus banyak gambar sekaligus; tombol **Bersihkan Daftar** & **Bersihkan Log**
- 🖼️ Pratinjau **sebelum/sesudah** dengan zoom (Ctrl+scroll) & pan

## 🚀 Mulai Cepat

1. Pastikan **Python 3.9+** terpasang (centang *Add Python to PATH* saat install). Engine ncnn butuh GPU ber-driver Vulkan; engine Swin tidak wajib Vulkan (jalan di WebGPU/CPU).
2. Klik dua kali **`run.bat`** — virtual environment & dependensi dipasang otomatis saat pertama kali.
3. Tarik & lepas gambar/folder → tekan **▶ Mulai Proses**.

> 📦 Folder `tools/` (biner engine, ±35–46 MB per engine) tidak disertakan di repo — aplikasi akan menawarkan **unduhan otomatis** saat engine dibutuhkan. Runtime engine Swin (onnxruntime + plugin WebGPU, ±80 MB) juga dipasang otomatis lewat alur unduhan yang sama.
>
> 🌸 **Model engine Swin** (4 keluarga, ±486 MB total ter-zip) tidak disertakan repo — pasang lewat dialog **🛠️ Kelola engine & model** di panel Pengaturan (unduh per keluarga dari [Release repo ini](https://github.com/annayanami19/waifu-upscaler/releases/tag/swin-models-v1), lisensi MIT nagadomi tersertakan), atau ekspor lokal via `scripts/convert_swin_unet.py setup` + `scripts/export_swin_onnx.py`. Lihat [Arsitektur](docs/ARSITEKTUR.md).

## 📚 Dokumentasi

| Dokumen | Isi |
|---|---|
| 📖 [Panduan Lengkap](docs/PANDUAN.md) | Fitur detail, rekomendasi model anime vs foto, troubleshooting |
| 📝 [CHANGELOG](CHANGELOG.md) | Riwayat versi & perubahan |
| 🏗️ [Arsitektur](docs/ARSITEKTUR.md) | Cara kerja internal — untuk kontributor |

## 🙏 Engine Pihak Ketiga

- [waifu2x-ncnn-vulkan](https://github.com/nihui/waifu2x-ncnn-vulkan) — nihui
- [realcugan-ncnn-vulkan](https://github.com/nihui/realcugan-ncnn-vulkan) — nihui
- [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) — xinntao
- [nunif / waifu2x](https://github.com/nagadomi/nunif) — nagadomi (checkpoint swin_unet & v3 untuk engine Swin)
- [ONNX Runtime](https://github.com/microsoft/onnxruntime) + plugin [WebGPU EP](https://pypi.org/project/onnxruntime-ep-webgpu) — Microsoft (runtime engine Swin)
- Model foto [Upscayl Standard & Lite](https://github.com/upscayl/upscayl) — tim Upscayl

Lisensi tiap engine/model mengikuti repo asalnya (lihat tautan di atas; model Upscayl untuk pemakaian pribadi).

## 📄 Lisensi

- **Kode aplikasi**: [MIT](LICENSE) — © 2026 annayanami19.
- **Model Swin (ONNX)**: konversi dari checkpoint resmi [nunif](https://github.com/nagadomi/nunif) — **MIT** © nagadomi (teks lisensi tersertakan di tiap zip release `swin-models-v1`).
- **Engine ncnn** (waifu2x / Real-CUGAN / Real-ESRGAN) + **model foto Upscayl**: lisensi mengikuti repo asalnya — lihat tautan di bagian *Engine Pihak Ketiga* (model Upscayl untuk pemakaian pribadi).
