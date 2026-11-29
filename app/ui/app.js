/* ═══════════════════════════════════════════════════════════════
   WaifuUpscaler v2 — logika UI (bridge pywebview / mode HTTP test)
   ═══════════════════════════════════════════════════════════════ */
"use strict";

/* ── adapter API ─────────────────────────────────────────────── */
/* Mode HTTP test DITANDAI server --serve lewat window.__SERVE_HTTP__
   (disuntik saat index.html disajikan), BUKAN dari protokol URL —
   pywebview desktop juga menyajikan UI lewat server HTTP internalnya,
   jadi protokol http: tidak berarti mode --serve. */
const HTTP_MODE = window.__SERVE_HTTP__ === true;

async function apiCall(method, ...args) {
  if (!HTTP_MODE && window.pywebview && window.pywebview.api) {
    return await window.pywebview.api[method](...args);
  }
  if (HTTP_MODE) {
    const res = await fetch("/api/" + method, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ args }),
    });
    const data = await res.json().catch(() => ({ error: "Respon tidak valid" }));
    return data;
  }
  return { error: "Bridge belum siap" };
}

/* ── util DOM ────────────────────────────────────────────────── */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function toast(msg, tone = "") {
  const box = $("#toasts");
  const el = document.createElement("div");
  el.className = "toast " + tone;
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => { el.style.opacity = "0"; el.style.transition = "opacity .3s"; }, 3200);
  setTimeout(() => el.remove(), 3600);
}

/* ── state ───────────────────────────────────────────────────── */
const S = {
  cfg: {},
  engines: [],
  denLabels: {},
  viewPx: {},
  engineKey: "waifu2x",
  models: [],            // model engine aktif (hasil scan)
  modelId: null,
  scale: 2,
  denoise: 0,
  gpuOptions: [],
  gpuId: "auto",
  viewMode: "detail",
  items: new Map(),      // path -> {path,name,size,status,tone,out,checked}
  order: [],
  selected: null,        // path terpilih (klik kartu)
  running: false,
  elapsedTimer: null,
  tStart: 0,
  autoStart: false,
  dlKind: null,
  dlBusy: false,
  photoItems: [],
  eventSeq: 0,
  thumbPending: new Set(),
  preview: null,         // {before,after,out,name,srcSize,outSize,imgW,imgH}
  logCount: 0,
};

/* ── kelopak sakura ──────────────────────────────────────────── */
function initPetals() {
  const wrap = $("#petals");
  for (let i = 0; i < 6; i++) {
    const p = document.createElement("div");
    p.className = "petal";
    p.style.left = [6, 22, 43, 63, 81, 93][i] + "%";
    p.style.animationDuration = [11, 14, 12, 15, 13, 16][i] + "s";
    p.style.animationDelay = [0, 3, 6, 1.5, 4.5, 8][i] + "s";
    p.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24"><path d="M12 2c3 3.6 3 7.4 0 11-3-3.6-3-7.4 0-11Z" fill="#f9a8d4"/></svg>';
    wrap.appendChild(p);
  }
}

/* ── dropdown generik (fixed menu di body coords) ────────────── */
function ddToggle(dd) {
  const wasOpen = dd.classList.contains("open");
  closeAllDD();
  if (wasOpen) return;
  const menu = $(".dd-menu", dd);
  const btn = $(".dd-btn", dd);
  const r = btn.getBoundingClientRect();
  menu.style.left = r.left + "px";
  menu.style.top = (r.bottom + 5) + "px";
  menu.style.width = Math.max(r.width, 220) + "px";
  dd.classList.add("open");
}
function closeAllDD() { $$(".dd.open").forEach((d) => d.classList.remove("open")); closeMenus(); }
function closeMenus() { $$(".menu.open").forEach((m) => m.classList.remove("open")); closeCtx(); }

document.addEventListener("click", (e) => {
  if (!e.target.closest(".dd") && !e.target.closest(".menu-wrap")) closeMenus();
});
window.addEventListener("scroll", closeAllDD, true);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    closeMenus();
    closeModal("previewModal"); closeModal("panduanModal");
    closeModal("photoModal"); closeModal("aboutModal"); closeModal("confirmModal");
    $("#logDrawer").classList.remove("open");
  }
  if (e.key === "F1") { e.preventDefault(); openPanduan(); }
});

function fillDD(dd, opts, activeId, onPick) {
  const menu = $(".dd-menu", dd);
  menu.innerHTML = opts.map((o) => `
    <button class="dd-opt${o.id === activeId ? " active" : ""}" data-id="${esc(o.id)}">
      <span>${esc(o.label)}</span>
      ${o.sub ? `<span class="opt-sub">${esc(o.sub)}</span>` : '<span class="opt-check">✓</span>'}
    </button>`).join("");
  $$("button", menu).forEach((b) => {
    b.addEventListener("click", (ev) => {
      ev.stopPropagation();
      onPick(b.dataset.id);
      closeAllDD();
    });
  });
}
function setDDVal(dd, text) { $(".dd-val", dd).textContent = text; }

/* ── modal generik ───────────────────────────────────────────── */
function openModal(id) { $("#" + id).classList.add("open"); }
function closeModal(id) { $("#" + id).classList.remove("open"); }

/* ── konfirmasi generik (pengganti messagebox tkinter) ───────── */
let confirmResolver = null;
function askConfirm(title, text, yesLabel = "Ya", noLabel = "Tidak") {
  $("#confirmTitle").textContent = title;
  $("#confirmText").textContent = text;
  $("#confirmYes").textContent = yesLabel;
  $("#confirmNo").textContent = noLabel;
  openModal("confirmModal");
  return new Promise((resolve) => {
    confirmResolver = resolve;
  });
}
$("#confirmYes").addEventListener("click", () => { closeModal("confirmModal"); confirmResolver?.(true); });
$("#confirmNo").addEventListener("click", () => { closeModal("confirmModal"); confirmResolver?.(false); });

/* ═══════════════════════════════════════════════════════════════
   INISIALISASI
   ═══════════════════════════════════════════════════════════════ */
let INITED = false;
async function init() {
  if (INITED) return;
  INITED = true;
  initPetals();

  if (!HTTP_MODE) {
    // tunggu bridge pywebview siap
    await new Promise((res) => {
      if (window.pywebview && window.pywebview.api) return res();
      window.addEventListener("pywebviewready", res, { once: true });
      setTimeout(res, 8000);  // fallback — tampilkan error bila bridge mati
    });
  }
  window.__pushEvent = handleEvent;

  const st = await apiCall("get_initial_state");
  if (!st || st.error) { toast("Gagal memuat state awal: " + (st?.error || "?"), "err"); return; }
  S.cfg = st.config || {};
  S.engines = st.engines || [];
  S.denLabels = st.den_labels || {};
  S.viewPx = st.view_px || {};
  panduanSections = st.panduan || [];
  window.__appVersion = st.app_version;
  applyLogo(st.logo_b64);
  $("#appTitle").textContent = st.app_name;
  $("#appSub").textContent = `v${st.app_version} · upscale anime & foto di GPU (Vulkan)`;
  $("#panduanVersion").textContent = `${st.app_name} v${st.app_version}`;

  renderEngineChips();
  await restoreSettings();
  bindToolbar();
  bindSettings();
  bindFooter();
  bindModals();
  bindDropzone();

  await refreshList();
  applyViewMode(S.cfg.view_mode || "detail");
  await refreshEngineModels();
  refreshGpus(S.engineKey);
  log("WaifuUpscaler siap. Pindai model dari folder tools/ selesai.", "info");
}

/* ── logo header + favicon ───────────────────────────────────── */
function applyLogo(b64) {
  if (!b64) return;
  const img = $("#logoImg");
  if (img) img.src = b64;
  let link = document.querySelector('link[rel="icon"]');
  if (!link) {
    link = document.createElement("link");
    link.rel = "icon";
    link.type = "image/png";
    document.head.appendChild(link);
  }
  link.href = b64;
}

/* ── chips status engine di header ───────────────────────────── */
function renderEngineChips() {  const box = $("#engineChips");
  box.innerHTML = S.engines.map((e) =>
    `<span class="chip ${e.installed ? "ok" : "off"}" data-eng="${esc(e.key)}">${e.installed ? "✔" : "✖"} ${esc(e.name)}</span>`
  ).join("");
}

/* ── restore pengaturan dari config ──────────────────────────── */
function restoreSettings() {
  const c = S.cfg;
  $("#suffixInput").value = c.suffix ?? "_upscaled";
  $("#outdirInput").value = c.output_dir ?? "";
  $("#chkSubfolders").checked = !!c.subfolders;
  $("#chkAutoOpen").checked = !!c.auto_open;
  S.viewMode = c.view_mode || "detail";
  S.engineKey = c.engine || "";   // kosong = belum dipilih → tampil "Pilih engine…"
  S.scale = int(c.scale, 2);
  S.denoise = int(c.denoise, 0);
  S.gpuId = c.gpu || "auto";
  setChecked$("fmtSeg", "data-fmt", c.format || "png");
  $("#qualitySlider").value = int(c.quality, 90);
  $("#qualityVal").textContent = int(c.quality, 90);
  updateQualityRow();
  const tile = int(c.tile, 0);
  setDDVal($("#ddTile"), displayTileLabel(tile));
  $("#ddTile").dataset.value = String(tile);
  const throttle = Math.max(0, int(c.gpu_throttle_ms, 0));
  $("#ddThrottle").dataset.value = String(throttle);
  setDDVal($("#ddThrottle"), throttleLabel(throttle));
  const tta = normalizeTTA(c.tta);
  setDDVal($("#ddTTA"), ttaLabel(tta));
  $("#ddTTA").dataset.value = String(tta);
  const alpha = c.alpha_process === "disable" ? "disable" : "auto";
  $("#ddAlpha").dataset.value = alpha;
  setDDVal($("#ddAlpha"), alpha === "auto" ? "Auto (alpha lewat model)" : "Disable (alpha bicubic)");
  updateOutMode();
  applyEngineSelectionUI();
}

function normalizeTTA(v) {
  const n = int(v, 0);
  return n === 4 ? 4 : (n === 2 ? 2 : 0);
}

function ttaLabel(tta) {
  return tta === 4 ? "Ensemble penuh · ±8× internal"
    : tta === 2 ? "Flip ensemble · 2× waktu"
    : "Mati";
}

/* Sinkron tampilan panel sesuai state engine: label tombol tidak pernah
   boleh tertinggal "…" default HTML (dulu label hanya diset di selectEngine,
   jadi saat load selalu "…" walau engine sudah dipilih dari config), dan
   komponen di bawah engine (Kategori/Model/Skala/Denoise) baru tampil
   SETELAH engine dipilih. */
function applyEngineSelectionUI() {
  const dd = $("#ddEngine");
  const empty = !S.engineKey;
  dd.classList.toggle("ph", empty);
  const eng = S.engines.find((e) => e.key === S.engineKey);
  setDDVal(dd, empty ? "Pilih engine…" : (eng ? eng.label : S.engineKey));
  const note = $("#engineNote");
  if (!empty && eng?.note) { note.textContent = eng.note; note.classList.remove("hidden"); }
  else note.classList.add("hidden");
  ["catField", "modelField", "scaleField", "denoiseField"].forEach((id) =>
    $("#" + id).classList.toggle("hidden", empty));
  if (empty) { S.models = []; S.modelId = null; }
}

function int(v, d) { const n = parseInt(v, 10); return Number.isFinite(n) ? n : d; }

function displayTileLabel(tile) {
  return tile === 0 ? "Auto (ikut ukuran gambar)" : tile + " px";
}

function throttleLabel(v) {
  const n = int(v, 0);
  return n >= 30 ? "Ala web · 30 ms (±20% lebih lambat)"
    : n > 0 ? "Ringan · " + n + " ms (±7% lebih lambat)"
    : "Mati (penuh, tercepat)";
}

function setChecked$(segSel, attr, val) {
  $$(segSel + " button").forEach((b) => b.classList.toggle("active", b.getAttribute(attr) === val));
}

/* ── toolbar daftar ──────────────────────────────────────────── */
function bindToolbar() {
  $$("#viewSeg button").forEach((b) => b.addEventListener("click", () => {
    applyViewMode(b.dataset.view);
  }));
  $("#chkAll").addEventListener("change", async () => {
    const paths = S.order.filter((p) => S.items.get(p));
    await apiCall("set_checked_many", paths, $("#chkAll").checked);
    paths.forEach((p) => { const it = S.items.get(p); if (it) it.checked = $("#chkAll").checked; });
    renderList();
  });
  $("#btnRemoveChecked").addEventListener("click", async () => {
    const targets = S.order.filter((p) => S.items.get(p)?.checked);
    if (!targets.length) return;
    const r = await apiCall("remove_paths", targets);
    if (r.error) return toast(r.error, "err");
    targets.forEach((p) => { S.items.delete(p); });
    S.order = S.order.filter((p) => !targets.includes(p));
    if (targets.includes(S.selected)) S.selected = null;
    renderList();
  });
  $("#btnClearList").addEventListener("click", async () => {
    const r = await apiCall("clear_list");
    if (r.error) return toast(r.error, "warn");
    S.items.clear(); S.order = []; S.selected = null;
    renderList();
  });
  $("#btnRemoveSelected").addEventListener("click", async () => {
    if (!S.selected) return toast("Pilih dulu sebuah kartu (klik) untuk dihapus.", "warn");
    const r = await apiCall("remove_paths", [S.selected]);
    if (r.error) return toast(r.error, "err");
    S.items.delete(S.selected);
    S.order = S.order.filter((p) => p !== S.selected);
    S.selected = null;
    renderList();
  });
  [["btnAddFiles", "files"], ["btnAddFiles2", "files"], ["btnAddFolder", "folder"], ["btnAddFolder2", "folder"]]
    .forEach(([id, kind]) => $("#" + id).addEventListener("click", () => addViaDialog(kind)));
}

async function addViaDialog(kind) {
  const r = await apiCall("pick_dialog", kind);
  if (r.error && !r.paths?.length) {
    toast(r.error, "warn");
    if (r.paths) return;
    return;
  }
  if (r.paths?.length) await addPaths(r.paths);
}

async function addPaths(paths) {
  if (!paths.length) return;
  const r = await apiCall("add_paths", paths, $("#chkSubfolders").checked);
  if (r.error) return toast(r.error, "err");
  if (r.added > 0) await refreshList();
}

/* ── bind dropzone ───────────────────────────────────────────── */
function bindDropzone() {
  const dz = $("#dropzone");
  ["dragenter", "dragover"].forEach((ev) =>
    dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("drag"); }));
  ["dragleave", "drop"].forEach((ev) =>
    dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("drag"); }));
  dz.addEventListener("drop", async (e) => {
    const files = [...(e.dataTransfer?.files || [])];
    if (files.length && HTTP_MODE) {
      toast("Drop path penuh hanya tersedia di aplikasi desktop — gunakan tombol Tambah File.", "warn");
    }
  });
  dz.addEventListener("dblclick", () => addViaDialog("files"));
  $("#listBody").addEventListener("dblclick", (e) => {
    if (e.target === $("#grid") || e.target === $("#listBody")) addViaDialog("files");
  });
  // Tahan dragover/dragenter/drop di level document — SEMUA mode. Tanpa ini
  // browser tidak men-dispatch `drop` sama sekali dan WebView2 malah
  // bernavigasi ke file yang di-drop. Dipasang di JS murni (bukan handler
  // Python) supaya hover file tidak mengirim pesan ke Python — banjir
  // dragover membuat pesan drop antre di belakangnya (delay terasa saat drop).
  ["dragover", "dragenter", "drop"].forEach((ev) =>
    document.addEventListener(ev, (e) => e.preventDefault()));
}

/* ── daftar gambar ───────────────────────────────────────────── */
async function refreshList() {
  const r = await apiCall("list_items");
  if (r.error) return;
  S.items.clear();
  S.order = [];
  for (const it of r.items) {
    S.items.set(it.path, it);
    S.order.push(it.path);
  }
  renderList();
}

function toneOf(status) {
  if (status.startsWith("Selesai")) return "ok";
  if (status.startsWith("Memproses")) return "acc";
  if (status.startsWith("Gagal")) return "err";
  if (status.startsWith("Dibatalkan")) return "warn";
  return "fg";
}

function renderList() {
  const grid = $("#grid");
  const detail = S.viewMode === "detail";
  grid.className = "thumb-grid size-" + S.viewMode;
  grid.innerHTML = S.order.map((p) => {
    const it = S.items.get(p);
    if (!it) return "";
    const tone = toneOf(it.status);
    const badgeTxt = it.status.startsWith("Memproses") ? "⟳ " + esc(it.status.replace("…", "")) :
      it.status.startsWith("Selesai") ? "✔ " + esc(it.status.replace("Selesai · ", "")) :
      it.status === "Menunggu" ? "⏳ antre" : esc(it.status);
    const done = it.status.startsWith("Selesai");
    const sel = p === S.selected ? " selected" : "";
    if (detail) {
      return `<div class="thumb detail-row${sel}" data-path="${esc(p)}">
        <span class="check${it.checked ? " on" : ""}" data-check="${esc(p)}"><svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round"><path d="M5 13l4 4 10-10"/></svg></span>
        <span class="name" title="${esc(p)}">${esc(it.name)}</span>
        <span class="status-cell"><span class="badge ${tone}">${badgeTxt}</span></span>
        <span class="imginfo">${esc(it.size)}</span>
        <span class="row-actions">
          <button class="mini" data-open="${esc(p)}" title="Buka file (aplikasi default Windows)">↗</button>
          ${done ? `<button class="mini" data-preview="${esc(p)}" title="Pratinjau sebelum/sesudah">🖼</button>` : ""}
        </span>
      </div>`;
    }
    const showInfo = S.viewMode === "large" || S.viewMode === "xlarge";
    return `<div class="thumb${sel}" data-path="${esc(p)}">
      <div class="img" data-img="${esc(p)}">
        <div class="ph loading"></div>
      </div>
      <span class="check${it.checked ? " on" : ""}" data-check="${esc(p)}"><svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round"><path d="M5 13l4 4 10-10"/></svg></span>
      <span class="badge ${tone}">${badgeTxt}</span>
      <div class="overlay">
        <div class="txt">
          <span class="name" title="${esc(p)}">${esc(it.name)}</span>
          ${showInfo ? `<span class="imginfo">${esc(it.size)}</span>` : ""}
        </div>
        ${done ? `<span class="peek" data-preview="${esc(p)}" title="Pratinjau sebelum/sesudah">
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>
        </span>` : ""}
        <span class="peek" data-open="${esc(p)}" title="Buka file (aplikasi default Windows)">↗</span>
      </div>
      <div class="progress-mini" data-mini="${esc(p)}" style="width:${it.status === "Memproses" ? "40%" : "0"}"></div>
    </div>`;
  }).join("");

  // dropzone & tombol bawah hanya saat daftar kosong
  $("#dropzone").classList.toggle("hidden", S.order.length > 0);
  $(".list-buttons").classList.toggle("hidden", S.order.length > 0);

  bindItemEvents();
  updateCounts();
  if (!detail) loadThumbs();
}

function updateCounts() {
  const total = S.order.length;
  const done = S.order.filter((p) => {
    const it = S.items.get(p);
    return it && String(it.status).startsWith("Selesai");
  }).length;
  const checked = S.order.filter((p) => S.items.get(p)?.checked).length;
  $("#countBadge").textContent = `${total} gambar · ${done} selesai`;
  const btn = $("#btnRemoveChecked");
  btn.textContent = `🗑 Hapus Tercentang (${checked})`;
  btn.disabled = checked === 0;
  const chk = $("#chkAll");
  chk.checked = total > 0 && checked === total;
  chk.indeterminate = checked > 0 && checked < total;
}

function applyViewMode(mode) {
  const valid = ["detail", "small", "medium", "large", "xlarge"];
  if (!valid.includes(mode)) mode = "detail";
  S.viewMode = mode;
  $$("#viewSeg button").forEach((b) => b.classList.toggle("active", b.dataset.view === mode));
  if (S.cfg) scheduleSave();
  renderList();
}

function bindItemEvents() {
  $$("#grid .thumb").forEach((el) => {
    const path = el.dataset.path;
    el.addEventListener("click", (e) => {
      if (e.target.closest("[data-check]") || e.target.closest("[data-preview]") || e.target.closest("[data-open]")) return;
      S.selected = (S.selected === path) ? null : path;
      $$("#grid .thumb").forEach((x) => x.classList.toggle("selected", x.dataset.path === S.selected));
    });
    el.addEventListener("dblclick", (e) => {
      if (e.target.closest("[data-check]") || e.target.closest("[data-preview]") || e.target.closest("[data-open]")) return;
      const it = S.items.get(path);
      if (!it) return;
      if (it.out) openPreview(path, it.out);
      else log("Pratinjau muncul setelah item berstatus 'Selesai'.", "info");
    });
    el.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      openCtx(e.clientX, e.clientY, path);
    });
  });
  $$("#grid [data-check]").forEach((el) => el.addEventListener("click", async (e) => {
    e.stopPropagation();
    const p = el.dataset.check;
    const it = S.items.get(p);
    if (!it) return;
    const nv = !it.checked;
    await apiCall("set_checked", p, nv);
    it.checked = nv;
    renderList();
  }));
  $$("#grid [data-preview]").forEach((el) => el.addEventListener("click", (e) => {
    e.stopPropagation();
    const it = S.items.get(el.dataset.preview);
    if (it?.out) openPreview(el.dataset.preview, it.out);
  }));
  $$("#grid [data-open]").forEach((el) => el.addEventListener("click", async (e) => {
    e.stopPropagation();
    const r = await apiCall("open_path", el.dataset.open);
    if (r.error) toast(r.error, "err");
  }));
}

/* ── thumbnail mode ikon ─────────────────────────────────────── */
function loadThumbs() {
  const px = S.viewPx[S.viewMode];
  if (!px) return;
  for (const p of S.order) {
    const slot = $(`#grid [data-img="${cssEsc(p)}"]`);
    if (!slot) continue;
    slot.innerHTML = PH_SVG;
    apiCall("get_thumb", p, S.viewMode).then((r) => {
      if (r?.b64) {
        slot.innerHTML = `<img src="${r.b64}" alt="">`;
      } else if (!r?.error) {
        S.thumbPending.add(p + "|" + px);
      }
    });
  }
}

function cssEsc(s) {
  return (window.CSS && CSS.escape) ? CSS.escape(s) : s.replace(/["\\]/g, "\\$&");
}

/* placeholder thumbnail */
const PH_SVG = '<svg viewBox="0 0 64 64" width="100%" height="100%"><rect width="64" height="64" fill="#2c313f"/><rect x="8" y="8" width="48" height="48" rx="6" fill="none" stroke="#6e7a94" stroke-width="2"/><circle cx="32" cy="26" r="8" fill="#6e7a94"/><rect x="14" y="42" width="36" height="6" rx="3" fill="#6e7a94"/></svg>';
const PH_FAILED_SVG = '<svg viewBox="0 0 64 64" width="100%" height="100%"><rect width="64" height="64" fill="#4a3438"/><rect x="8" y="8" width="48" height="48" rx="6" fill="none" stroke="#be6464" stroke-width="2"/><path d="M22 22l20 20M42 22 22 42" stroke="#be6464" stroke-width="3"/></svg>';

/* ── menu konteks ────────────────────────────────────────────── */
let ctxPath = null;
function openCtx(x, y, path) {
  ctxPath = path;
  const it = S.items.get(path);
  if (!it) return;
  let menu = $("#ctxMenu");
  if (!menu) {
    menu = document.createElement("div");
    menu.className = "ctx-menu";
    menu.id = "ctxMenu";
    document.body.appendChild(menu);
  }
  const anyChecked = S.order.some((p) => S.items.get(p)?.checked);
  const checkedNow = it.checked;
  menu.innerHTML = `
    <button data-c="check">${checkedNow ? "☐ Lepas centang" : "☑ Centang pilihan"}</button>
    <button data-c="checksel">${anyChecked ? "☐ Lepas semua centang" : "☑ Centang semua"}</button>
    <div class="sep"></div>
    <button data-c="preview" ${it.out ? "" : "disabled"}>🖼 Lihat pratinjau sebelum/sesudah</button>
    <button data-c="opensrcfile">↗ Buka file asal (aplikasi default)</button>
    <button data-c="openoutfile" ${it.out ? "" : "disabled"}>↗ Buka file hasil (aplikasi default)</button>
    <button data-c="openout" ${it.out ? "" : "disabled"}>📂 Buka lokasi hasil</button>
    <button data-c="opensrc">📁 Buka lokasi asal</button>
    <div class="sep"></div>
    <button data-c="remove">✖ Hapus dari daftar</button>`;
  $$("button", menu).forEach((b) => b.addEventListener("click", async () => {
    const act = b.dataset.c;
    closeCtx();
    if (act === "check") {
      await apiCall("set_checked", ctxPath, !checkedNow);
      it.checked = !checkedNow; renderList();
    } else if (act === "checksel") {
      const paths = S.order.filter((p) => S.items.get(p));
      const target = !anyChecked;
      await apiCall("set_checked_many", paths, target);
      paths.forEach((p) => { const i2 = S.items.get(p); if (i2) i2.checked = target; });
      renderList();
    } else if (act === "preview" && it.out) {
      openPreview(ctxPath, it.out);
    } else if (act === "opensrcfile") {
      const r = await apiCall("open_path", ctxPath);
      if (r.error) toast(r.error, "err");
    } else if (act === "openoutfile" && it.out) {
      const r = await apiCall("open_path", it.out);
      if (r.error) toast(r.error, "err");
    } else if (act === "openout" && it.out) {
      const r = await apiCall("reveal", it.out);
      if (r.error) toast(r.error, "err");
    } else if (act === "opensrc") {
      const r = await apiCall("reveal", ctxPath);
      if (r.error) toast(r.error, "err");
    } else if (act === "remove") {
      const r = await apiCall("remove_paths", [ctxPath]);
      if (r.error) return toast(r.error, "err");
      S.items.delete(ctxPath);
      S.order = S.order.filter((p) => p !== ctxPath);
      if (S.selected === ctxPath) S.selected = null;
      renderList();
    }
  }));
  menu.style.left = x + "px";
  menu.style.top = y + "px";
  menu.classList.add("open");
  // jaga supaya menu tidak keluar layar
  const r = menu.getBoundingClientRect();
  if (r.right > innerWidth) menu.style.left = (innerWidth - r.width - 6) + "px";
  if (r.bottom > innerHeight) menu.style.top = (innerHeight - r.height - 6) + "px";
}
function closeCtx() { $("#ctxMenu")?.classList.remove("open"); }
document.addEventListener("click", (e) => { if (!e.target.closest(".ctx-menu")) closeCtx(); });

/* ── pengaturan: engine → model → skala → denoise ────────────── */
function bindSettings() {
  // checkbox subfolder — dipersist agar drop folder memakai state terkini
  $("#chkSubfolders").addEventListener("change", (e) => {
    S.cfg.subfolders = e.target.checked;
    apiCall("save_config", { subfolders: e.target.checked });
  });
  // engine dropdown
  $("#ddEngineBtn").addEventListener("click", () => {
    fillDD($("#ddEngine"), S.engines.map((e) => ({ id: e.key, label: e.label })),
      S.engineKey, (id) => selectEngine(id));
    ddToggle($("#ddEngine"));
  });
  // kategori
  $$("#catSeg button").forEach((b) => b.addEventListener("click", () => {
    $$("#catSeg button").forEach((x) => x.classList.remove("active"));
    b.classList.add("active");
    S.cfg.model_category = b.dataset.cat;
    scheduleSave();
    refreshEngineModels();
  }));
  // model dropdown
  $("#ddModelBtn").addEventListener("click", () => {
    fillDD($("#ddModel"), S.models.map((m) => ({ id: m.id, label: m.label, sub: m.category === "foto" ? "foto" : "" })),
      S.modelId, (id) => selectModel(id));
    ddToggle($("#ddModel"));
  });
  // skala
  $("#ddScaleBtn").addEventListener("click", () => {
    const m = currentModel();
    if (!m) return;
    const opts = m.scales.map((s) => ({ id: String(s), label: scaleLabel(m, s) }));
    fillDD($("#ddScale"), opts, String(S.scale), (id) => applyScale(parseInt(id, 10)));
    ddToggle($("#ddScale"));
  });
  // denoise slider
  $("#denoiseSlider").addEventListener("input", () => {
    applyDenoise(parseInt($("#denoiseSlider").value, 10));
  });
  // tile
  $("#ddTileBtn").addEventListener("click", () => {
    const opts = [
      { id: "0", label: "Auto (ikut ukuran gambar)" },
      { id: "64", label: "64 · VRAM kecil" },
      { id: "128", label: "128 · VRAM hemat" },
      { id: "256", label: "256" },
      { id: "512", label: "512 · VRAM besar" },
    ];
    fillDD($("#ddTile"), opts, $("#ddTile").dataset.value || "0", (id) => {
      $("#ddTile").dataset.value = id;
      setDDVal($("#ddTile"), id === "0" ? "Auto (ikut ukuran gambar)" : id + " px");
      scheduleSave();
    });
    ddToggle($("#ddTile"));
  });
  // gpu
  $("#ddGpuBtn").addEventListener("click", () => {
    fillDD($("#ddGpu"), S.gpuOptions, S.gpuId, (id) => {
      S.gpuId = id;
      const o = S.gpuOptions.find((x) => x.id === id);
      setDDVal($("#ddGpu"), o ? o.label : id);
      scheduleSave();
    });
    ddToggle($("#ddGpu"));
  });
  // GPU hemat — jeda antar tile runner Swin (ala unlimited.waifu2x.net)
  $("#ddThrottleBtn").addEventListener("click", () => {
    const opts = [
      { id: "0", label: "Mati (penuh, tercepat)" },
      { id: "10", label: "Ringan · 10 ms (±7% lebih lambat)" },
      { id: "30", label: "Ala web · 30 ms (±20% lebih lambat)" },
    ];
    fillDD($("#ddThrottle"), opts, $("#ddThrottle").dataset.value || "0", (id) => {
      $("#ddThrottle").dataset.value = id;
      setDDVal($("#ddThrottle"), throttleLabel(id));
      scheduleSave();
    });
    ddToggle($("#ddThrottle"));
  });
  // TTA (0 mati | 2 ensemble flip | 4 ensemble penuh)
  $("#ddTTABtn").addEventListener("click", () => {
    const opts = [
      { id: "0", label: ttaLabel(0) },
      { id: "2", label: ttaLabel(2) },
      { id: "4", label: ttaLabel(4) },
    ];
    fillDD($("#ddTTA"), opts, $("#ddTTA").dataset.value || "0", (id) => {
      $("#ddTTA").dataset.value = id;
      setDDVal($("#ddTTA"), ttaLabel(normalizeTTA(id)));
      scheduleSave();
    });
    ddToggle($("#ddTTA"));
  });
  // alpha channel (auto = alpha lewat model, disable = bicubic binary)
  $("#ddAlphaBtn").addEventListener("click", () => {
    const opts = [
      { id: "auto", label: "Auto (alpha lewat model)" },
      { id: "disable", label: "Disable (alpha bicubic)" },
    ];
    fillDD($("#ddAlpha"), opts, $("#ddAlpha").dataset.value || "auto", (id) => {
      $("#ddAlpha").dataset.value = id;
      setDDVal($("#ddAlpha"), id === "auto" ? "Auto (alpha lewat model)" : "Disable (alpha bicubic)");
      scheduleSave();
    });
    ddToggle($("#ddAlpha"));
  });
  // format
  $$("#fmtSeg button").forEach((b) => b.addEventListener("click", () => {
    $$("#fmtSeg button").forEach((x) => x.classList.remove("active"));
    b.classList.add("active");
    S.cfg.format = b.dataset.fmt;
    updateQualityRow();
    scheduleSave();
  }));
  $("#qualitySlider").addEventListener("input", () => {
    $("#qualityVal").textContent = $("#qualitySlider").value;
    $("#qualitySlider").style.setProperty("--fill", sliderFill($("#qualitySlider")));
    S.cfg.quality = parseInt($("#qualitySlider").value, 10);
    scheduleSave();
  });
  // output mode
  $$('input[name="outMode"]').forEach((r) => r.addEventListener("change", () => {
    updateOutMode();
    scheduleSave();
  }));
  $("#suffixInput").addEventListener("input", scheduleSave);
  $("#outdirInput").addEventListener("input", scheduleSave);
  $("#chkAutoOpen").addEventListener("change", scheduleSave);
  $("#btnBrowseOutdir").addEventListener("click", async () => {
    const r = await apiCall("pick_dialog", "folder");
    if (r.paths?.length) { $("#outdirInput").value = r.paths[0]; scheduleSave(); }
    else if (r.error) toast(r.error, "warn");
  });
  // reset pengaturan ke bawaan + restart otomatis (setelah ya, tak bisa dibatalkan)
  $("#btnResetCfg").addEventListener("click", async () => {
    const yes = await askConfirm(
      "Reset pengaturan",
      "Semua pengaturan dikembalikan ke bawaan dan aplikasi akan dimulai ulang otomatis. Tindakan ini tidak bisa dibatalkan.",
      "Reset & Restart", "Batal");
    if (!yes) return;
    const r = await apiCall("reset_settings");
    if (r?.error) { toast(r.error, "warn"); return; }
    toast("Pengaturan direset — aplikasi dimulai ulang…", "ok");
  });
  // kelola model foto
  $("#btnManagePhoto").addEventListener("click", openPhotoModal);
}

function updateQualityRow() {
  const q = S.cfg.format === "png";
  $("#qualityRow").style.opacity = q ? "0.45" : "1";
  $("#qualitySlider").disabled = q;
  $("#qualitySlider").style.setProperty("--fill", sliderFill($("#qualitySlider")));
}

function updateOutMode() {
  const src = $("#outSrc").checked;
  $("#suffixInput").disabled = !src;
  $("#outdirInput").disabled = src;
  $("#btnBrowseOutdir").disabled = src;
}

function currentModel() { return S.models.find((m) => m.id === S.modelId); }

async function selectEngine(key) {
  S.engineKey = key;
  applyEngineSelectionUI();          // label + tampilkan komponen di bawahnya
  apiCall("save_config", { engine: key });   // pilihan teringat walau belum mulai proses
  await refreshEngineModels(true);
  refreshGpus(key);
}

async function refreshEngineModels(restoreFromCfg = false) {
  if (!S.engineKey) { S.models = []; S.modelId = null; return; }   // belum pilih engine
  const cat = S.cfg.model_category || "semua";
  setChecked$("catSeg", "data-cat", cat);
  const r = await apiCall("engine_models", S.engineKey, cat);
  if (r.error) { toast(r.error, "err"); return; }
  S.models = r.models || [];
  const savedId = S.cfg["model_" + S.engineKey];
  const eng = S.engines.find((e) => e.key === S.engineKey);
  let pick = null;
  if (restoreFromCfg && savedId && S.models.find((m) => m.id === savedId)) pick = savedId;
  else if (S.models.find((m) => m.id === (eng?.default_model || ""))) pick = eng.default_model;
  else if (S.models.length) pick = S.models[0].id;
  if (pick) selectModel(pick);
  else { S.modelId = null; setDDVal($("#ddModel"), "tidak ada model"); }
}

function selectModel(id) {
  S.modelId = id;
  scheduleSave();   // model per engine ikut ter-persist (model_<engine>)
  const m = currentModel();
  setDDVal($("#ddModel"), m ? m.label : id);
  const note = $("#modelNote");
  const emulated = m ? m.scales.filter((s) => !m.native_scales.includes(s)) : [];
  if (emulated.length) {
    note.textContent = "Skala " + emulated.map((s) => s + "x").join(", ") +
      " diemulasi: dijalankan di skala native (" + m.native_scales.map((s) => s + "x").join("/") +
      ") lalu diturunkan Lanczos.";
    note.classList.remove("hidden");
  } else note.classList.add("hidden");
  renderScales();
}

function scaleLabel(m, s) {
  if (s !== 1) return s + "x";
  // 1x = denoise saja hanya bila memang skala native model (checkpoint 1x ada)
  return m && m.native_scales?.includes(1) ? "1x (denoise saja)" : "1x (emulasi)";
}

function renderScales() {
  const m = currentModel();
  if (!m) { $("#scaleNote").classList.add("hidden"); return; }
  if (!m.scales.includes(S.scale)) {
    const want = S.cfg.scale || 2;
    S.scale = m.scales.includes(want) ? want : m.scales[m.scales.length - 1];
  }
  setDDVal($("#ddScale"), scaleLabel(m, S.scale));
  const note = $("#scaleNote");
  if (m.scales.length === 0) {
    note.textContent = "Skala tidak tersedia untuk model ini.";
    note.classList.remove("hidden");
  } else note.classList.add("hidden");
  applyScale(S.scale);
}

function applyScale(scale) {
  S.scale = scale;
  scheduleSave();
  setDDVal($("#ddScale"), scaleLabel(currentModel(), scale));
  const m = currentModel();
  const levels = m ? (m.denoise[String(scale)] || []) : [];
  const slider = $("#denoiseSlider");
  if (!levels.length) {
    slider.disabled = true;
    $("#denoiseVal").textContent = "tidak tersedia di skala ini";
    return;
  }
  slider.disabled = false;
  slider.min = Math.min(...levels);
  slider.max = Math.max(...levels);
  let d = S.denoise;
  if (!levels.includes(d)) d = levels.reduce((a, b) => Math.abs(b - d) < Math.abs(a - d) ? b : a);
  slider.value = d;
  applyDenoise(d);
}

function applyDenoise(d) {
  const m = currentModel();
  const levels = m ? (m.denoise[String(S.scale)] || []) : [];
  if (levels.length && !levels.includes(d)) {
    d = levels.reduce((a, b) => Math.abs(b - d) < Math.abs(a - d) ? b : a);
  }
  S.denoise = d;
  scheduleSave();
  $("#denoiseSlider").value = d;
  $("#denoiseSlider").style.setProperty("--fill", sliderFill($("#denoiseSlider")));
  $("#denoiseVal").textContent = S.denLabels[d] ?? String(d);
}

function refreshGpus(engineKey) {
  if (!engineKey) return;   // belum pilih engine → biarkan default "Auto"
  apiCall("gpu_options", engineKey).then((r) => {
    if (r.error) return;
    if (r.options?.length) applyGpuOptions(r.options);
  });
}

function applyGpuOptions(opts) {
  S.gpuOptions = opts;
  const cur = opts.find((o) => o.id === S.gpuId) || opts[0];
  if (!opts.find((o) => o.id === S.gpuId)) S.gpuId = cur.id;
  setDDVal($("#ddGpu"), cur.label);
}

/* ── footer & proses ─────────────────────────────────────────── */
function bindFooter() {
  $("#btnStart").addEventListener("click", startQueue);
  $("#btnCancel").addEventListener("click", cancelQueue);
  $("#btnOpenOutput").addEventListener("click", async () => {
    const r = await apiCall("open_output_folder");
    if (r.error) toast(r.error, "err");
  });
  $("#btnLogToggle").addEventListener("click", toggleLog);
  $("#btnLogClose").addEventListener("click", toggleLog);
  $("#btnClearLog").addEventListener("click", () => { $("#logBody").innerHTML = ""; });
}

async function startQueue() {
  if (S.running) return;
  if (!S.engineKey) return toast("Pilih engine dulu di panel Pengaturan.", "warn");
  const cfg = gatherConfig();
  const r = await apiCall("start_queue", cfg);
  if (r.error) {
    if (r.need_download) {
      const yes = await askConfirm("Engine belum terunduh",
        r.error + "\n\nUkuran unduhan ±35-46 MB (butuh koneksi internet).\nUnduh sekarang?",
        "Unduh", "Batal");
      if (yes) {
        S.autoStart = true;
        await apiCall("download_engine", r.need_download);
      }
      return;
    }
    toast(r.error, "warn");
    return;
  }
}

/* ── auto-persist pengaturan ─────────────────────────────────── */
/* Perubahan pengaturan apa pun tersimpan segera (debounce 400 ms — slider
   yang sedang digeser tidak membanjiri IPC). Dulu pengaturan hanya tersimpan
   saat antrean mulai jalan, jadi yang diubah tanpa pernah memproses akan
   hilang saat aplikasi ditutup. */
let _saveTimer = null;
function scheduleSave() {
  clearTimeout(_saveTimer);
  _saveTimer = setTimeout(async () => {
    const cfg = gatherConfig();
    Object.assign(S.cfg, cfg);
    await apiCall("save_config", cfg);
  }, 400);
}

function gatherConfig() {
  return {
    engine: S.engineKey,
    model: S.modelId,
    scale: S.scale,
    denoise: S.denoise,
    model_category: S.cfg.model_category || "semua",
    tile: int($("#ddTile").dataset.value || "0", 0),
    gpu: S.gpuId,
    gpu_throttle_ms: Math.max(0, int($("#ddThrottle").dataset.value || "0", 0)),
    tta: normalizeTTA($("#ddTTA").dataset.value || "0"),
    alpha_process: $("#ddAlpha").dataset.value || "auto",
    format: S.cfg.format || "png",
    quality: int($("#qualitySlider").value, 90),
    output_mode: $("#outSrc").checked ? "source" : "custom",
    output_dir: $("#outdirInput").value.trim(),
    suffix: $("#suffixInput").value.trim() || "_upscaled",
    subfolders: $("#chkSubfolders").checked,
    auto_open: $("#chkAutoOpen").checked,
    view_mode: S.viewMode,
  };
}

async function cancelQueue() {
  const r = await apiCall("cancel_queue");
  if (r.error) return toast(r.error, "warn");
  setRunning(true, true);   // status "Membatalkan…" — tombol berubah SEGERA
}

function setRunning(on, cancelling = false) {
  S.running = on;
  $("#btnStart").disabled = on;
  $("#btnCancel").disabled = !on;
  $("#logo").classList.toggle("busy", on);
  if (cancelling) {
    $("#startLabel").textContent = "Membatalkan…";
    $("#statusText").textContent = "Membatalkan…";
  } else {
    $("#startLabel").textContent = "Mulai Proses";
  }
  if (on && !S.elapsedTimer) {
    S.tStart = Date.now();
    S.elapsedTimer = setInterval(() => {
      const el = (Date.now() - S.tStart) / 1000;
      $("#elapsedText").textContent = el < 120 ? `${el.toFixed(0)} detik` : `${(el / 60).toFixed(1)} menit`;
    }, 500);
  }
  if (!on && S.elapsedTimer) {
    clearInterval(S.elapsedTimer);
    S.elapsedTimer = null;
  }
}

/* ── log drawer ──────────────────────────────────────────────── */
function toggleLog() { $("#logDrawer").classList.toggle("open"); }
function log(text, tone = "info") {
  const body = $("#logBody");
  const line = document.createElement("div");
  const stamp = new Date().toTimeString().slice(0, 8);
  line.innerHTML = `<span class="t">[${stamp}]</span><span class="${tone}">${esc(text)}</span>`;
  body.appendChild(line);
  body.scrollTop = body.scrollHeight;
  S.logCount++;
}

/* ── event dari bridge ───────────────────────────────────────── */
function handleEvent(e) {
  if (!e || !e.type) return;
  switch (e.type) {
    case "items_added": refreshList(); break;
    case "prog":
      $("#barFill").style.width = e.value + "%";
      $("#pctText").textContent = Math.round(e.value) + "%";
      break;
    case "file":
      $("#statusText").textContent = `File ${e.index}/${e.total} · ${e.name}`;
      break;
    case "item": {
      const it = S.items.get(e.path);
      if (it) {
        it.status = e.status;
        if (e.out) it.out = e.out;
        renderList();
        updateCounts();
      }
      break;
    }
    case "log": log(e.text, e.tone || "info"); break;
    case "status": $("#statusText").textContent = e.text; break;
    case "cancelling":
      $("#statusText").textContent = "Membatalkan…";
      $("#startLabel").textContent = "Membatalkan…";
      break;
    case "thumb": {
      const px = e.px;
      for (const p of S.order) {
        if (p !== e.path) continue;
        const slot = $(`#grid [data-img="${cssEsc(p)}"]`);
        if (slot) slot.innerHTML = e.b64 ? `<img src="${e.b64}" alt="">` : PH_FAILED_SVG;
        S.thumbPending.delete(p + "|" + px);
      }
      break;
    }
    case "gpus":
      if (e.options?.length) applyGpuOptions(e.options);
      break;
    case "settings_reset":
      log("Pengaturan direset ke bawaan — aplikasi dimulai ulang…", "warn");
      toast("Pengaturan direset ke bawaan", "ok");
      break;
    case "queue_started":
      setRunning(true);
      $("#barFill").style.width = "0%";
      $("#pctText").textContent = "0%";
      $("#startLabel").textContent = "Mulai Proses";
      break;
    case "done": {
      setRunning(false);
      $("#elapsedText").textContent = e.elapsed < 120
        ? `${e.elapsed.toFixed(0)} detik` : `${(e.elapsed / 60).toFixed(1)} menit`;
      if (!e.cancelled) {
        $("#barFill").style.width = "100%";
        $("#pctText").textContent = "100%";
      }
      $("#statusText").textContent = e.summary;
      break;
    }
    case "dl_started":
      S.dlBusy = true;
      S.dlKind = e.kind;
      $("#dlTitle").textContent = e.title + "…";
      $("#dlBar").style.width = "0%";
      $("#dlLabel").textContent = "Menghubungi server…";
      openModal("dlModal");
      break;
    case "dl": {
      const pct = e.total ? (100 * e.done / e.total) : 0;
      $("#dlBar").style.width = pct + "%";
      $("#dlLabel").textContent = e.total
        ? `${(e.done / 1e6).toFixed(1)} / ${(e.total / 1e6).toFixed(1)} MB (${pct.toFixed(0)}%)`
        : `${(e.done / 1e6).toFixed(1)} MB terunduh…`;
      break;
    }
    case "dl_done": {
      S.dlBusy = false;
      closeModal("dlModal");
      if (e.ok) {
        log("Unduhan selesai — memindai ulang engine & model…", "ok");
        renderEngineChips();
        refreshEngineModels(true);
        refreshGpus(S.engineKey);
        refreshPhotoModal();
        refreshManageModal();
        if (S.autoStart && S.dlKind === "engine") {
          S.autoStart = false;
          setTimeout(startQueue, 400);
        } else {
          maybeRestartPrompt(e.kind);
        }
      } else if (e.error !== "cancelled") {
        toast(`Gagal mengunduh: ${e.error}`, "err");
        log(`Gagal mengunduh: ${e.error}`, "err");
      } else {
        log("Unduhan dibatalkan.", "warn");
      }
      break;
    }
  }
}

/* ── polling event mode HTTP ─────────────────────────────────── */
async function pollEvents() {
  try {
    const res = await fetch("/api/events?since=" + S.eventSeq);
    const data = await res.json();
    for (const ev of data.events || []) {
      S.eventSeq = Math.max(S.eventSeq, ev.seq);
      handleEvent(ev);
    }
  } catch { /* server belum siap — coba lagi */ }
  setTimeout(pollEvents, 300);
}
if (HTTP_MODE) pollEvents();

/* ── pratinjau ───────────────────────────────────────────────── */
/* Mode pembanding (standar UI diff gambar, hasil riset Context7+WebSearch):
   Tunggal = satu gambar (radio Sesudah/Sebelum) · Geser = wipe clip-path dgn
   pembatas yg bisa digeser · Baur = onion-skin (opasitas sesudah) ·
   Beda = piksel sama menjadi hitam (mix-blend-mode difference). */
let pvMode = "single";
let pvWipe = 50;   // % posisi pembatas mode Geser
let pvFade = 50;   // % opasitas gambar sesudah mode Baur

async function openPreview(srcPath, outPath) {
  openModal("previewModal");
  $("#pvInfo").textContent = "Memuat…";
  $("#pvAfter").checked = true;
  $("#pvImg").src = "";
  $("#pvImgB").src = "";
  const [b, a] = await Promise.all([
    apiCall("read_image_b64", srcPath, 2400),
    apiCall("read_image_b64", outPath, 2400),
  ]);
  if (b.error || a.error) {
    $("#pvInfo").textContent = b.error || a.error;
    return;
  }
  const it = S.items.get(srcPath);
  S.preview = {
    srcPath, outPath,
    before: b, after: a,
    name: it?.name || srcPath,
  };
  renderPreview();
  // Buka pratinjau = Fit: label, thumb, DAN garis isian slider zoom selaras
  // sejak awal (dulu thumb tertinggal di nilai default HTML 100 → titik
  // tidak sesuai hanya saat pertama dibuka).
  setPvZoomUI(applyPvZoom(), true);
  $("#pvInfo").textContent =
    `${b.width}×${b.height} → ${a.width}×${a.height} · ${(a.width * a.height / Math.max(1, b.width * b.height)).toFixed(1)}× piksel`;
}

function setPvMode(m) {
  pvMode = ["single", "wipe", "fade", "diff"].includes(m) ? m : "single";
  const stack = $("#pvStack");
  stack.classList.remove("pv-mode-single", "pv-mode-wipe", "pv-mode-fade", "pv-mode-diff");
  stack.classList.add("pv-mode-" + pvMode);
  $$("#pvModeSeg button").forEach((b) => b.classList.toggle("active", b.dataset.mode === pvMode));
  $("#pvFadeWrap").classList.toggle("hidden", pvMode !== "fade");
  applyPvCompare();
}

function applyPvCompare() {
  const stack = $("#pvStack");
  stack.style.setProperty("--pv-wipe", pvWipe + "%");   // butuh satuan % (clip-path/left)
  stack.style.setProperty("--pv-fade", pvFade);         // TANPA satuan: calc(50/100)=0.5
  $("#pvFade").style.setProperty("--fill", sliderFill($("#pvFade")));
  const div = $("#pvDivider");
  div.style.left = pvWipe + "%";
  div.setAttribute("aria-valuenow", Math.round(pvWipe));
}

function sliderFill(el) {
  // Posisi warna-stop gradient = pusat THUMB, bukan persen track mentah:
  // thumb berjalan di (lebar − 15px), bukan lebar penuh, jadi stop harus
  // digeser (0.5 − pct/100) × 15px — pola baku slider isian (CSS-Tricks).
  // Tanpa kompensasi ini garis pink selalu meleset dari titik thumb
  // (kecuali tepat di 50% di mana offsetnya nol).
  const min = parseFloat(el.min || "0"), max = parseFloat(el.max || "100");
  const pct = (parseFloat(el.value) - min) / Math.max(1e-9, max - min) * 100;
  return `calc(${pct.toFixed(2)}% + ${((0.5 - pct / 100) * 15).toFixed(2)}px)`;
}

function setPvZoomUI(pct, isFit) {
  // Thumb slider HARUS mencerminkan zoom sebenarnya — termasuk saat Fit
  // (dulu label "Fit" tapi thumb tertinggal di 100 → posisi tidak sesuai titik).
  pct = Math.min(400, Math.max(10, Math.round(pct || 100)));
  $("#pvZoom").value = pct;
  $("#pvZoomLbl").textContent = isFit ? "Fit" : pct + "%";
  $("#pvZoom").style.setProperty("--fill", sliderFill($("#pvZoom")));
}

function renderPreview() {
  const img = $("#pvImg");
  const imgB = $("#pvImgB");
  if (!S.preview) return;
  const side = $("#pvBefore").checked ? "before" : "after";
  img.src = S.preview[side].b64;
  img.dataset.iw = S.preview[side].width;
  img.dataset.ih = S.preview[side].height;
  imgB.src = S.preview.before.b64;
  imgB.dataset.iw = S.preview.before.width;
  imgB.dataset.ih = S.preview.before.height;
  applyPvZoom();
  applyPvCompare();
}

function applyPvZoom() {
  // Ukur lebar/tinggi STACK (kedua gambar menumpuk di dalamnya); kembalikan
  // persen yang benar-benar dipakai untuk sinkronisasi thumb slider.
  const stack = $("#pvStack");
  const img = $("#pvImg");
  const body = $("#pvBody");
  if (!S.preview || !img.dataset.iw) return 100;
  const iw = parseFloat(img.dataset.iw), ih = parseFloat(img.dataset.ih);
  const fitScale = Math.min(body.clientWidth / iw, body.clientHeight / ih, 1);
  const isFit = $("#pvZoomLbl").textContent === "Fit";
  const scale = isFit ? fitScale : parseInt($("#pvZoom").value, 10) / 100;
  stack.style.width = (iw * scale) + "px";
  stack.style.height = (ih * scale) + "px";
  return Math.round(scale * 100);
}

function bindPreview() {
  const resetToFit = () => { renderPreview(); setPvZoomUI(applyPvZoom(), true); };
  $("#pvAfter").addEventListener("change", resetToFit);
  $("#pvBefore").addEventListener("change", resetToFit);
  $("#pvFit").addEventListener("click", resetToFit);
  $("#pvZoom").addEventListener("input", () => {
    setPvZoomUI(parseInt($("#pvZoom").value, 10), false);
    applyPvZoom();
  });
  $$("#pvModeSeg button").forEach((b) => b.addEventListener("click", () => setPvMode(b.dataset.mode)));
  $("#pvFade").addEventListener("input", () => {
    pvFade = parseInt($("#pvFade").value, 10);
    applyPvCompare();
  });
  // pembatas mode Geser: drag (pointer capture) + keyboard panah
  const div = $("#pvDivider");
  div.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    div.setPointerCapture(e.pointerId);
    const move = (ev) => {
      const r = $("#pvStack").getBoundingClientRect();
      if (!r.width) return;
      pvWipe = Math.min(100, Math.max(0, (ev.clientX - r.left) / r.width * 100));
      applyPvCompare();
    };
    const up = () => div.removeEventListener("pointermove", move);
    div.addEventListener("pointermove", move);
    div.addEventListener("pointerup", up, { once: true });
    div.addEventListener("pointercancel", up, { once: true });
  });
  div.addEventListener("keydown", (e) => {
    if (e.key === "ArrowLeft") { pvWipe = Math.max(0, pvWipe - 2); applyPvCompare(); e.preventDefault(); }
    else if (e.key === "ArrowRight") { pvWipe = Math.min(100, pvWipe + 2); applyPvCompare(); e.preventDefault(); }
  });
  const body = $("#pvBody");
  body.addEventListener("wheel", (e) => {
    if (e.ctrlKey) {
      e.preventDefault();
      // thumb kini selalu mencerminkan zoom sebenarnya — mulai dari nilai thumb
      const cur = parseInt($("#pvZoom").value, 10);
      const nv = Math.min(400, Math.max(10, cur + (e.deltaY < 0 ? 10 : -10)));
      setPvZoomUI(nv, false);
      applyPvZoom();
    }
  }, { passive: false });
  // pan drag
  let panning = false, sx = 0, sy = 0, sl = 0, st = 0;
  body.addEventListener("mousedown", (e) => {
    if (e.target.closest("#pvDivider")) return;  // drag pembatas ≠ pan
    panning = true; sx = e.clientX; sy = e.clientY;
    sl = body.scrollLeft; st = body.scrollTop;
    body.classList.add("panning");
  });
  window.addEventListener("mousemove", (e) => {
    if (!panning) return;
    body.scrollLeft = sl - (e.clientX - sx);
    body.scrollTop = st - (e.clientY - sy);
  });
  window.addEventListener("mouseup", () => { panning = false; body.classList.remove("panning"); });
  $("#pvOpenResult").addEventListener("click", async () => {
    if (S.preview) { const r = await apiCall("reveal", S.preview.outPath); if (r.error) toast(r.error, "err"); }
  });
  $("#pvOpenSource").addEventListener("click", async () => {
    if (S.preview) { const r = await apiCall("reveal", S.preview.srcPath); if (r.error) toast(r.error, "err"); }
  });
  $("#pvOpenResultFile").addEventListener("click", async () => {
    if (S.preview) { const r = await apiCall("open_path", S.preview.outPath); if (r.error) toast(r.error, "err"); }
  });
  $("#pvOpenSourceFile").addEventListener("click", async () => {
    if (S.preview) { const r = await apiCall("open_path", S.preview.srcPath); if (r.error) toast(r.error, "err"); }
  });
}

/* ── panduan ─────────────────────────────────────────────────── */
let panduanSections = null;
function openPanduan() {
  if (!panduanSections && window.__panduanData) panduanSections = window.__panduanData;
  renderPanduan();
  openModal("panduanModal");
}

function renderPanduan() {
  const secs = panduanSections || [];
  const body = $("#panduanBody");
  body.innerHTML = secs.map((sec, i) => {
    let html = `<h2 class="pj" id="panduan-sec-${i}">${esc(sec.judul)}</h2>`;
    for (const [kind, txt] of sec.isi || []) {
      const t = esc(txt);
      if (kind === "b") html += `<div class="b">${t}</div>`;
      else if (kind === "h") html += `<div class="h">${t}</div>`;
      else if (kind === "n") html += `<div class="n">${t}</div>`;
      else if (kind === "row" || kind === "pre") html += `<div class="${kind === "row" ? "row-t" : "pre"}">${t}</div>`;
      else html += `<div class="p">${t}</div>`;
    }
    return html;
  }).join("");
  const opts = secs.map((sec, i) => ({ id: String(i), label: sec.judul }));
  fillDD($("#ddJump"), opts, "0", (id) => {
    const el = $("#panduan-sec-" + id);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "start" });
      setDDVal($("#ddJump"), opts.find((o) => o.id === id)?.label || "");
    }
  });
  if (opts.length) setDDVal($("#ddJump"), opts[0].label);
}

function bindModals() {
  bindPreview();
  $("#previewClose").addEventListener("click", () => closeModal("previewModal"));
  $("#btnPanduan").addEventListener("click", openPanduan);
  $("#panduanClose").addEventListener("click", () => closeModal("panduanModal"));
  $("#panduanCloseBtn").addEventListener("click", () => closeModal("panduanModal"));
  $("#btnJumpTop").addEventListener("click", () => $("#panduanBody").scrollTo({ top: 0, behavior: "smooth" }));
  $("#btnPanduanMd").addEventListener("click", async () => {
    const r = await apiCall("open_panduan_md");
    if (r.error) toast(r.error, "warn");
  });
  $("#ddJumpBtn").addEventListener("click", () => ddToggle($("#ddJump")));
  // menu bantuan
  $("#btnHelpMenu").addEventListener("click", (e) => {
    e.stopPropagation();
    const menu = $("#helpMenu");
    const wasOpen = menu.classList.contains("open");
    closeMenus();
    if (!wasOpen) {
      const r = $("#btnHelpMenu").getBoundingClientRect();
      menu.style.left = Math.min(r.left, innerWidth - 250) + "px";
      menu.style.top = (r.bottom + 5) + "px";
      menu.classList.add("open");
    }
  });
  $$("#helpMenu button").forEach((b) => b.addEventListener("click", () => {
    closeMenus();
    const act = b.dataset.act;
    if (act === "panduan") openPanduan();
    else if (act === "panduanmd") { apiCall("open_panduan_md").then((r) => { if (r.error) toast(r.error, "warn"); }); }
    else if (act === "about") openAbout();
  }));
  // kelola foto
  $("#photoClose").addEventListener("click", () => closeModal("photoModal"));
  $("#photoCloseBtn").addEventListener("click", () => closeModal("photoModal"));
  $("#photoRefresh").addEventListener("click", refreshPhotoModal);
  $("#btnManage").addEventListener("click", openManageModal);
  $("#manageClose").addEventListener("click", () => closeModal("manageModal"));
  $("#manageCloseBtn").addEventListener("click", () => closeModal("manageModal"));
  $("#manageRefresh").addEventListener("click", refreshManageModal);
  // unduh
  $("#dlCancelBtn").addEventListener("click", () => apiCall("cancel_download"));
  $("#dlCloseBtn").addEventListener("click", () => closeModal("dlModal"));
  // about
  $("#aboutClose").addEventListener("click", () => closeModal("aboutModal"));
  $("#aboutCloseBtn").addEventListener("click", () => closeModal("aboutModal"));
}

function openAbout() {
  $("#aboutBody").innerHTML = `<b>WaifuUpscaler v${window.__appVersion || "?"}</b><br><br>
    Upscale gambar anime &amp; foto di GPU (Vulkan) — tanpa PyTorch.<br><br>
    Engine &amp; model pihak ketiga:<br>
    • waifu2x-ncnn-vulkan — nihui<br>
    • realcugan-ncnn-vulkan — nihui<br>
    • Real-ESRGAN — xinntao<br>
    • Model foto Upscayl Lite &amp; Standard — tim Upscayl`;
  openModal("aboutModal");
}

/* ── kelola model foto ───────────────────────────────────────── */
async function openPhotoModal() {
  openModal("photoModal");
  await refreshPhotoModal();
}

/* ── kelola engine & model ───────────────────────────────────── */
async function openManageModal() {
  openModal("manageModal");
  await refreshManageModal();
}

async function refreshManageModal() {
  const r = await apiCall("manage_list");
  if (r.error) return toast(r.error, "err");
  const items = r.items || [];
  const box = $("#manageList");
  box.innerHTML = items.map((m) => `
    <div class="photo-row${m.installed ? "" : " dim"}">
      <div class="pinfo">
        <div class="pname">${m.installed ? "✅" : "⬜"} ${esc(m.label)}</div>
        <div class="pdesc">${esc(m.note)}${m.size_mb ? ` · ±${m.size_mb} MB` : ""}</div>
      </div>
      <span class="pstatus ${m.installed ? "ok" : ""}">${m.installed ? "terpasang" : "belum ada"}</span>
      ${m.installed ? "" : `<button class="btn ghost" data-mdl="${esc(m.kind)}|${esc(m.id)}" ${S.dlBusy ? "disabled" : ""}>Unduh</button>`}
    </div>`).join("");
  $$("[data-mdl]", box).forEach((b) => b.addEventListener("click", async () => {
    const sep = b.dataset.mdl.indexOf("|");
    const r2 = await apiCall("manage_download",
      b.dataset.mdl.slice(0, sep), b.dataset.mdl.slice(sep + 1));
    if (r2.error) toast(r2.error, "err");
  }));
}

function maybeRestartPrompt(kind) {
  if (kind !== "engine" && kind !== "swin_model") return;
  askConfirm("Instalasi selesai",
    "Instalasi berhasil. Restart aplikasi sekarang agar engine/model baru langsung terbaca?",
    "Restart", "Nanti").then((yes) => {
    if (yes) apiCall("restart_app").then((r) => {
      if (r.error) toast(r.error, "err");
      else log("Memulai ulang aplikasi…", "ok");
    });
  });
}

async function refreshPhotoModal() {
  const r = await apiCall("photo_catalog");
  if (r.error) return toast(r.error, "err");
  const items = r.items || [];
  const box = $("#photoList");
  box.innerHTML = items.map((m) => `
    <div class="photo-row" data-mid="${esc(m.id)}">
      <div class="pinfo">
        <div class="pname">${esc(m.label)}</div>
        <div class="pdesc">±${m.bin_mb} MB · ${esc(m.deskripsi)}</div>
      </div>
      <span class="pstatus ${m.ready ? "ok" : ""}">${m.ready ? "✔ siap" : "belum ada"}</span>
      <button class="btn ghost" data-dl="${esc(m.id)}" ${m.ready || S.dlBusy ? "disabled" : ""}>Unduh</button>
    </div>`).join("");
  $$("[data-dl]", box).forEach((b) => b.addEventListener("click", async () => {
    const r2 = await apiCall("download_photo_model", b.dataset.dl);
    if (r2.error) toast(r2.error, "err");
  }));
}

/* ── collapse section ────────────────────────────────────────── */
$$("[data-toggle]").forEach((h) => h.addEventListener("click", () => {
  $("#" + h.dataset.toggle).classList.toggle("collapsed");
}));
$$("[data-group]").forEach((h) => h.addEventListener("click", () => {
  $("#" + h.dataset.group).classList.toggle("collapsed");
}));

/* ── start ───────────────────────────────────────────────────── */
if (HTTP_MODE) {
  init();
} else {
  // pywebview men-dispatch pywebviewready pada WINDOW (bukan document)
  window.addEventListener("pywebviewready", init);
  // fallback: bridge sudah ada sebelum event terpasang
  if (window.pywebview && window.pywebview.api) init();
}
window.__pushEvent = handleEvent;
