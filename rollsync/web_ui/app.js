/* RollSync Web UI — Comunicación directa con window.pywebview.api */

const state = {
  config: null,
  sd: null,
  scan: null,
  thumbCache: {},
  transferQueue: [],
  transferEntries: [],
  logExpanded: false,
  compressItems: [],
  compressQueue: [],
  compressEntries: [],
  compressLogExpanded: false,
  shareLink: "",
  shareMessage: "",
  confirmResolver: null,
};

const $ = (id) => document.getElementById(id);
const api = () => window.pywebview.api;

function formatBytesJs(numBytes) {
  let val = Math.max(0, Number(numBytes) || 0);
  const units = ["B", "KB", "MB", "GB", "TB"];
  for (const unit of units) {
    if (val < 1024 || unit === "TB") {
      return unit === "B" ? `${Math.round(val)} B` : `${val.toFixed(1).replace(".", ",")} ${unit}`;
    }
    val /= 1024;
  }
  return `${numBytes} B`;
}

/* ==================== TOAST & CONFIRM MODAL ==================== */
let toastTimer = null;
function showToast(msg, ms = 3200) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), ms);
}

function askConfirm(title, body, okLabel = "Continuar", danger = false) {
  return new Promise((resolve) => {
    state.confirmResolver = resolve;
    $("confirm-title").textContent = title;
    $("confirm-body").textContent = body;
    const okBtn = $("confirm-ok");
    okBtn.textContent = okLabel;
    okBtn.className = danger ? "btn btn-danger" : "btn btn-primary";
    $("modal-confirm").classList.remove("hidden");
  });
}

function closeConfirm(result) {
  $("modal-confirm").classList.add("hidden");
  if (state.confirmResolver) {
    const r = state.confirmResolver;
    state.confirmResolver = null;
    r(result);
  }
}

/* ==================== NAVIGATION ==================== */
function switchMainTab(tabName) {
  document.querySelectorAll(".nav-tab").forEach((b) =>
    b.classList.toggle("active", b.dataset.tab === tabName)
  );
  document.querySelectorAll(".tab-view").forEach((v) =>
    v.classList.toggle("active", v.id === `tab-${tabName}`)
  );
}

function switchSubTab(subName) {
  document.querySelectorAll(".subtab").forEach((b) =>
    b.classList.toggle("active", b.dataset.subtab === subName)
  );
  document.querySelectorAll(".subtab-pane").forEach((p) =>
    p.classList.toggle("active", p.id === `subtab-${subName}`)
  );
}

/* ==================== HEADER & DEST ==================== */
function renderHeader() {
  const badge = $("sd-badge");
  if (state.sd) {
    badge.textContent = `● ${state.sd.display_name}`;
    badge.className = "pill pill-ok sd-pill";
    badge.disabled = false;
    badge.title = `Abrir ${state.sd.display_name} en el Explorador`;
  } else {
    badge.textContent = "SD no detectada";
    badge.className = "pill pill-neutral sd-pill";
    badge.disabled = true;
    badge.title = "No hay tarjeta SD conectada";
  }
}

function renderDestStrip() {
  if (!state.config) return;
  $("dest-path-text").textContent = state.config.destination_root || "Sin destino configurado";
}

/* ==================== IMPORT EVENTS LIST (SELECCIÓN ÚNICA) ==================== */
function getSelectedGroups() {
  const groups = (state.scan && state.scan.groups) || [];
  return groups.filter((g) => g.included);
}

function renderScanState() {
  const scan = state.scan;
  const list = $("cards-list");
  list.innerHTML = "";

  if (!scan || !scan.source_root) {
    list.classList.add("empty-box");
    $("scan-status").textContent = "Conecta la tarjeta SD de la cámara para comenzar.";
    list.innerHTML = `<div class="empty-state"><strong>Ninguna SD detectada</strong><span>Inserta la tarjeta SD y pulsa «Reescanear».</span></div>`;
    $("btn-clean-dups").classList.add("hidden");
    updateSelectionActions();
    return;
  }

  if (scan.groups.length === 0) {
    list.classList.add("empty-box");
    $("scan-status").textContent = `No se encontraron fotos ni vídeos en ${scan.source_root}.`;
    list.innerHTML = `<div class="empty-state"><strong>Tarjeta vacía</strong><span>No hay fotos ni vídeos pendientes de importar.</span></div>`;
    $("btn-clean-dups").classList.add("hidden");
    updateSelectionActions();
    return;
  }

  list.classList.remove("empty-box");
  const evWord = scan.groups.length === 1 ? "evento" : "eventos";
  $("scan-status").textContent =
    `${scan.image_count} fotos y ${scan.video_count} vídeos (${scan.total_size_label}) en ${scan.groups.length} ${evWord}`;

  for (const g of scan.groups) {
    const row = createEventRow(g);
    list.appendChild(row);
    const stackEl = row.querySelector(".thumb-stack");
    loadThumbnailsAsync(g.group_id, stackEl);
  }

  const cleanBtn = $("btn-clean-dups");
  if (scan.total_backed_up > 0) {
    cleanBtn.textContent = `Limpiar SD (${scan.total_backed_up})`;
    cleanBtn.classList.remove("hidden");
  } else {
    cleanBtn.classList.add("hidden");
  }

  const shareLast = $("btn-share-last");
  shareLast.classList.toggle("hidden", !scan.last_created_folder);

  updateSelectionActions();
}

function buildStatusBadge(g) {
  if (g.match) {
    if (g.match.is_complete) {
      return `<span class="pill pill-ok">✓ Ya en Drive (${g.match.matched_files}/${g.match.total_files})</span>`;
    }
    if (g.match.matched_files > 0) {
      return `<span class="pill pill-warn">${g.match.new_files} nuevos · ${g.match.matched_files} ya en Drive</span>`;
    }
    return `<span class="pill pill-warn">Carpeta existente en Drive</span>`;
  }
  return `<span class="pill pill-neutral">Carpeta nueva</span>`;
}

function createEventRow(g) {
  const row = document.createElement("div");
  row.className = `event-row${g.included ? " selected-group" : ""}`;
  row.dataset.groupId = g.group_id;
  row.title = "Selecciona una o varias filas para agrupar, desagrupar o procesar";

  const countsTxt = `${g.image_count} fotos, ${g.video_count} vídeos · ${g.size_label}`;

  let deleteBtnHtml = "";
  if (g.match && g.match.matched_files > 0) {
    const lbl = g.match.is_complete
      ? `Borrar de la SD (${g.match.matched_files})`
      : `Borrar copiadas (${g.match.matched_files})`;
    deleteBtnHtml = `<button class="btn btn-sm btn-danger btn-del-dup" type="button">${lbl}</button>`;
  }

  const showPreviewPath = !g.match;
  const previewPathHtml = showPreviewPath
    ? `<span>·</span><span class="row-preview-path">→ ${escapeHtml(g.preview_rel)}</span>`
    : "";

  const nameEmptyCls = g.name.trim() ? "" : " is-empty";

  row.innerHTML = `
    <div class="row-check">
      <input type="checkbox" class="chk-inc" ${g.included ? "checked" : ""} title="Seleccionar fila" />
    </div>

    <div class="thumb-stack">
      <div class="stack-card card-back hidden"></div>
      <div class="stack-card card-mid hidden"></div>
      <div class="stack-card card-front">…</div>
    </div>

    <div class="row-main">
      <div class="row-line-1">
        <span class="row-date">${g.year} · ${g.date_title}</span>
        <input
          type="text"
          class="row-name-input${nameEmptyCls}"
          value="${escapeHtml(g.name)}"
          placeholder="Añadir nombre opcional…"
        />
        <span class="badge-slot">${buildStatusBadge(g)}</span>
      </div>
      <div class="row-line-2">
        <span>${countsTxt}</span>
        ${previewPathHtml}
      </div>
    </div>

    <div class="row-actions">
      ${deleteBtnHtml}
    </div>
  `;

  const chkInc = row.querySelector(".chk-inc");
  const applySelection = async (checked) => {
    chkInc.checked = checked;
    g.included = checked;
    row.classList.toggle("selected-group", checked);
    updateSelectionActions();
    await api().set_group_included(g.group_id, checked);
  };

  chkInc.addEventListener("click", (e) => e.stopPropagation());
  chkInc.addEventListener("change", (e) => {
    applySelection(e.target.checked);
  });

  // Clic en cualquier parte libre de la fila alterna la MISMA selección única
  row.addEventListener("click", () => {
    applySelection(!g.included);
  });

  // Edición inline de nombre
  let nameTimer = null;
  const nameInput = row.querySelector(".row-name-input");
  const previewPathEl = row.querySelector(".row-preview-path");
  nameInput.addEventListener("click", (e) => e.stopPropagation());
  nameInput.addEventListener("input", () => {
    nameInput.classList.toggle("is-empty", !nameInput.value.trim());
    clearTimeout(nameTimer);
    nameTimer = setTimeout(async () => {
      const updated = await api().update_group_name(g.group_id, nameInput.value);
      if (updated) {
        g.name = updated.name;
        g.preview_rel = updated.preview_rel;
        if (previewPathEl) {
          previewPathEl.textContent = `→ ${updated.preview_rel}`;
        }
      }
    }, 150);
  });

  // Botón borrar duplicados de la SD
  const btnDel = row.querySelector(".btn-del-dup");
  if (btnDel) {
    btnDel.addEventListener("click", async (e) => {
      e.stopPropagation();
      const ok = await askConfirm(
        "Confirmar borrado en la SD",
        `Se borrarán de la SD ${g.match.matched_files} archivo(s) verificados en:\n` +
          `  ${g.match.year}\\${g.match.folder_name}\n\n` +
          "Las copias en Google Drive NO se tocarán.",
        "Borrar de la SD",
        true
      );
      if (!ok) return;
      const res = await api().delete_group_backed_up(g.group_id);
      if (res.ok) {
        state.scan = res.scan;
        renderScanState();
        showToast(`Eliminados ${res.deleted_files} archivos (${res.freed_label} liberados)`);
      } else {
        showToast(res.error || "Error al limpiar la SD");
      }
    });
  }

  return row;
}

async function loadThumbnailsAsync(groupId, stackEl) {
  if (!stackEl) return;
  try {
    const thumbs = await api().get_group_thumbnails(groupId);
    const front = stackEl.querySelector(".card-front");
    const mid = stackEl.querySelector(".card-mid");
    const back = stackEl.querySelector(".card-back");

    const setCard = (el, item) => {
      if (!el) return;
      if (!item) {
        el.classList.add("hidden");
        return;
      }
      el.classList.remove("hidden");
      el.innerHTML =
        `<img src="${item.src}" alt="" />` +
        (item.is_video ? `<span class="thumb-video-badge">MP4</span>` : "");
    };

    if (!thumbs || thumbs.length === 0) {
      front.textContent = "—";
      mid.classList.add("hidden");
      back.classList.add("hidden");
      return;
    }

    state.thumbCache[groupId] = thumbs[0].src;
    setCard(front, thumbs[0]);
    setCard(mid, thumbs[1] || null);
    setCard(back, thumbs[2] || null);
  } catch {
    const front = stackEl.querySelector(".card-front");
    if (front) front.textContent = "!";
  }
}

function updateSelectionActions() {
  const groups = (state.scan && state.scan.groups) || [];
  const selected = getSelectedGroups();
  const n = selected.length;
  const multiSelected = selected.filter((g) => g.is_multi_day);

  // Botón Agrupar (activo cuando hay 2+ filas seleccionadas)
  const btnMerge = $("btn-merge");
  btnMerge.innerHTML = `
    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
      <circle cx="18" cy="18" r="3"/><circle cx="6" cy="6" r="3"/>
      <path d="M6 21V9a9 9 0 0 0 9 9"/>
    </svg>
    Agrupar (${n})
  `;
  btnMerge.disabled = n < 2;

  // Botón Desagrupar (visible cuando hay al menos 1 evento multi-día seleccionado)
  const btnSplit = $("btn-split-selected");
  if (multiSelected.length > 0) {
    btnSplit.textContent =
      multiSelected.length === 1 ? "Desagrupar" : `Desagrupar (${multiSelected.length})`;
    btnSplit.classList.remove("hidden");
  } else {
    btnSplit.classList.add("hidden");
  }

  // Resumen inferior y botón Procesar y mover
  const withFiles = selected.filter((g) => g.file_count > 0);
  const totalFiles = withFiles.reduce((acc, g) => acc + g.file_count, 0);
  const totalBytes = withFiles.reduce((acc, g) => acc + (g.size_bytes || 0), 0);
  const summaryEl = $("selection-summary");
  const startBtn = $("btn-start-transfer");

  if (totalFiles > 0) {
    const folderWord = withFiles.length === 1 ? "carpeta" : "carpetas";
    summaryEl.innerHTML =
      `Listo para importar: <strong>${totalFiles} archivos</strong> en ` +
      `<strong>${withFiles.length} ${folderWord}</strong> · ${formatBytesJs(totalBytes)}`;
    startBtn.disabled = false;
  } else if (groups.length > 0) {
    summaryEl.textContent = "Selecciona al menos un evento para agrupar o procesar.";
    startBtn.disabled = true;
  } else {
    summaryEl.textContent = "Sin archivos seleccionados.";
    startBtn.disabled = true;
  }
}

/* ==================== COMPRESSOR TAB ==================== */
function iconForKind(kind) {
  if (kind === "video") {
    return `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="4" width="20" height="16" rx="2"/><path d="M10 9l5 3-5 3z"/></svg>`;
  }
  if (kind === "image") {
    return `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-5-5L5 21"/></svg>`;
  }
  return `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/></svg>`;
}

function formatPhotoVideoCount(imgs, vids) {
  const parts = [];
  if (imgs > 0) parts.push(`${imgs} ${imgs === 1 ? "foto" : "fotos"}`);
  if (vids > 0) parts.push(`${vids} ${vids === 1 ? "vídeo" : "vídeos"}`);
  return parts.length ? parts.join(", ") : "0 fotos, 0 vídeos";
}

function renderCompressList() {
  const list = $("compress-folders-list");
  const meta = $("compress-queue-meta");
  const totalBytes = state.compressItems.reduce((acc, item) => acc + (item.size_bytes || 0), 0);
  const totalImgs = state.compressItems.reduce((acc, item) => acc + (item.image_count || 0), 0);
  const totalVids = state.compressItems.reduce((acc, item) => acc + (item.video_count || 0), 0);

  if (state.compressItems.length === 0) {
    list.innerHTML = `<div class="empty-state compact-empty">Pulsa «Añadir archivos…» o «Añadir carpetas…» para seleccionar desde el explorador.</div>`;
    meta.textContent = "0 elementos · 0 B";
    $("btn-clear-compress").disabled = true;
    $("btn-start-compress").disabled = true;
    $("compress-status").textContent = "No hay archivos ni carpetas seleccionados.";
    return;
  }

  const elWord = state.compressItems.length === 1 ? "elemento" : "elementos";
  meta.textContent = `${state.compressItems.length} ${elWord} en cola · ${formatBytesJs(totalBytes)}`;

  list.innerHTML = "";
  state.compressItems.forEach((item, idx) => {
    const row = document.createElement("div");
    row.className = "queue-item-row";
    const displayName = item.kind === "folder" ? item.path : item.name;
    const detail = item.kind === "folder"
      ? formatPhotoVideoCount(item.image_count, item.video_count)
      : item.detail;

    row.innerHTML = `
      <div class="queue-item-left">
        <span class="kind-icon ${item.kind}">${iconForKind(item.kind)}</span>
        <div class="queue-item-text">
          <span class="queue-item-name" title="${escapeHtml(item.path)}">${escapeHtml(displayName)}</span>
          <span class="queue-item-detail">${escapeHtml(detail)}</span>
        </div>
      </div>
      <div class="queue-item-right">
        <span class="queue-item-size">${escapeHtml(item.size_label)}</span>
        <button class="btn-icon" type="button" title="Quitar">✕</button>
      </div>
    `;
    row.querySelector("button").addEventListener("click", () => {
      state.compressItems.splice(idx, 1);
      renderCompressList();
    });
    list.appendChild(row);
  });

  $("btn-clear-compress").disabled = false;
  $("btn-start-compress").disabled = false;
  $("compress-status").innerHTML =
    `Total: <strong>${formatPhotoVideoCount(totalImgs, totalVids)}</strong> · ${formatBytesJs(totalBytes)}`;
}

function addUniqueCompressItems(newItems) {
  for (const item of newItems || []) {
    const exists = state.compressItems.some(
      (existing) => existing.path.toLowerCase() === item.path.toLowerCase()
    );
    if (!exists) {
      state.compressItems.push(item);
    }
  }
  renderCompressList();
}

function renderCompressQueueCards() {
  const container = $("compress-queue-cards");
  container.innerHTML = "";
  for (const item of state.compressQueue) {
    const card = document.createElement("div");
    card.className = "queue-card";

    let statusText = "pendiente en cola";
    let pillHtml = `<span class="pill pill-neutral">En cola</span>`;
    if (item.status === "running") {
      statusText = "en curso";
      pillHtml = `<span class="pill pill-accent">Comprimiendo…</span>`;
    } else if (item.status === "done") {
      statusText = "completado";
      pillHtml = `<span class="pill pill-ok">Completado</span>`;
    }

    card.innerHTML = `
      <div class="queue-thumb"><span class="kind-icon ${item.kind}">${iconForKind(item.kind)}</span></div>
      <div class="queue-info">
        <div class="queue-title">${escapeHtml(item.title)}</div>
        <div class="queue-sub">${escapeHtml(item.subtitle)} · ${statusText}</div>
      </div>
      ${pillHtml}
    `;
    container.appendChild(card);
  }
}

function renderCompressLog() {
  const box = $("compress-log");
  const total = state.compressEntries.length;
  const shown = state.compressLogExpanded ? state.compressEntries : state.compressEntries.slice(-4);
  const label = $("compress-log-label");
  if (state.compressLogExpanded) {
    label.textContent = `Registro de compresión (${total} líneas)`;
  } else {
    label.textContent =
      total <= 4
        ? `Registro de compresión (${total} ${total === 1 ? "línea" : "líneas"})`
        : `Registro de compresión (4 últimas líneas de ${total})`;
  }
  $("compress-log-chevron").classList.toggle("expanded", state.compressLogExpanded);

  box.innerHTML = "";
  for (const entry of shown) {
    const row = document.createElement("div");
    row.className = `log-row ${entry.kind || "ok"}`;
    row.innerHTML = `
      <span class="log-left">${escapeHtml(entry.left)}</span>
      <span class="log-right">${escapeHtml(entry.right || "")}</span>
    `;
    box.appendChild(row);
  }
  box.scrollTop = box.scrollHeight;
}

function showCompressProgressView(queue, totalFiles) {
  state.compressQueue = queue.map((q, idx) => ({
    ...q,
    done: 0,
    status: idx === 0 ? "running" : "pending",
  }));
  state.compressEntries = [];
  state.compressLogExpanded = false;

  $("compress-setup-view").classList.add("hidden");
  $("compress-progress-view").classList.remove("hidden");
  $("compress-spinner").classList.remove("hidden");
  $("compress-file").textContent = "Iniciando…";
  $("compress-count").textContent = `0 / ${totalFiles}`;
  $("compress-bar").style.width = "0%";
  $("btn-cancel-compress").classList.remove("hidden");
  $("btn-cancel-compress").disabled = false;
  $("compress-summary-card").classList.add("hidden");
  $("btn-compress-back").classList.add("hidden");

  renderCompressQueueCards();
  renderCompressLog();
}

function hideCompressProgressView() {
  $("compress-progress-view").classList.add("hidden");
  $("compress-setup-view").classList.remove("hidden");
  renderCompressList();
}

/* ==================== SETTINGS TAB ==================== */
function populateSettings(cfg, taskRegistered) {
  $("set-dest").value = cfg.destination_root || "";
  $("set-sd-label").value = cfg.sd_volume_label || "SDCAMARA";
  $("set-cutoff").value = cfg.cutoff_hour ?? 6;
  $("set-clear-sd").checked = !!cfg.clear_sd_after_transfer;
  $("set-skip-existing").checked = !!cfg.skip_existing_files;

  $("set-auto-compress").checked = !!cfg.auto_compress_on_import;
  $("set-img-fmt").value = cfg.image_format || "jpg";
  $("set-jpg-q").value = cfg.jpeg_quality ?? 84;
  $("set-webp-q").value = cfg.webp_quality ?? 82;
  $("set-vid-fmt").value = cfg.video_format || "mp4";
  $("set-vid-preset").value = cfg.video_preset || "balanced";
  $("set-ffmpeg").value = cfg.ffmpeg_path || "";
  if (cfg.ffmpeg_detected) {
    $("set-ffmpeg").placeholder = cfg.ffmpeg_detected;
  }

  $("cmp-img-fmt").value = cfg.image_format || "jpg";
  $("cmp-jpg-q").value = cfg.jpeg_quality ?? 84;
  $("cmp-jpg-q-label").textContent = `${cfg.jpeg_quality ?? 84}%`;
  $("cmp-vid-fmt").value = cfg.video_format || "mp4";
  $("cmp-vid-preset").value = cfg.video_preset || "balanced";

  const sh = cfg.share || {};
  $("set-drive-root").value = sh.drive_root_marker || "";
  $("set-creds").value = sh.credentials_file || "";
  $("set-smtp-host").value = sh.smtp_host || "smtp.gmail.com";
  $("set-smtp-port").value = sh.smtp_port ?? 587;
  $("set-smtp-user").value = sh.smtp_user || "";
  $("set-smtp-pass").value = sh.smtp_password || "";
  $("set-recipient").value = sh.recipient_email || "";

  renderTaskStatus(taskRegistered);
}

function renderTaskStatus(registered) {
  const badge = $("task-status-badge");
  const btnInst = $("btn-install-task");
  const btnRem = $("btn-remove-task");
  if (registered) {
    badge.textContent = "● Tarea de Windows activa";
    badge.className = "pill pill-ok";
    btnInst.textContent = "Reinstalar tarea";
    btnRem.disabled = false;
  } else {
    badge.textContent = "Tarea no activada";
    badge.className = "pill pill-neutral";
    btnInst.textContent = "Activar detección automática";
    btnRem.disabled = true;
  }
}

/* ==================== SHARE MODAL ==================== */
function openShareModal(initialFolder = "") {
  $("share-folder").value = initialFolder || (state.config && state.config.destination_root) || "";
  $("share-link").value = "";
  $("share-status").textContent = "";
  state.shareLink = "";
  state.shareMessage = "";
  $("btn-share-copy").disabled = true;
  $("btn-share-email").disabled = true;
  $("btn-share-wa").disabled = true;
  $("modal-share").classList.remove("hidden");
}

/* ==================== TRANSFER VIEW (STITCH) ==================== */
function renderTransferQueue() {
  const container = $("transfer-queue");
  container.innerHTML = "";
  for (const item of state.transferQueue) {
    const card = document.createElement("div");
    card.className = "queue-card";
    const thumbSrc = state.thumbCache[item.group_id];
    const thumbHtml = thumbSrc ? `<img src="${thumbSrc}" alt="" />` : "—";

    let statusText = "pendiente en cola";
    let pillHtml = `<span class="pill pill-neutral">En cola</span>`;
    if (item.status === "running") {
      statusText = "en curso";
      pillHtml = `<span class="pill pill-accent">Transfiriendo…</span>`;
    } else if (item.status === "done") {
      statusText = "completado";
      pillHtml = `<span class="pill pill-ok">Completado</span>`;
    }

    card.innerHTML = `
      <div class="queue-thumb">${thumbHtml}</div>
      <div class="queue-info">
        <div class="queue-title">${escapeHtml(item.title)}</div>
        <div class="queue-sub">${item.total} archivos · ${statusText}</div>
      </div>
      ${pillHtml}
    `;
    container.appendChild(card);
  }
}

function renderTransferLog() {
  const box = $("transfer-log");
  const total = state.transferEntries.length;
  const shown = state.logExpanded ? state.transferEntries : state.transferEntries.slice(-4);
  const label = $("transfer-log-label");
  if (state.logExpanded) {
    label.textContent = `Registro de compresión y transferencia (${total} líneas)`;
  } else {
    label.textContent =
      total <= 4
        ? `Registro de compresión y transferencia (${total} ${total === 1 ? "línea" : "líneas"})`
        : `Registro de compresión y transferencia (4 últimas líneas de ${total})`;
  }
  $("log-chevron").classList.toggle("expanded", state.logExpanded);

  box.innerHTML = "";
  for (const entry of shown) {
    const row = document.createElement("div");
    row.className = `log-row ${entry.kind || "ok"}`;
    row.innerHTML = `
      <span class="log-left">${escapeHtml(entry.left)}</span>
      <span class="log-right">${escapeHtml(entry.right || "")}</span>
    `;
    box.appendChild(row);
  }
  box.scrollTop = box.scrollHeight;
}

function showTransferView(queue, totalFiles) {
  state.transferQueue = queue.map((q, idx) => ({
    ...q,
    done: 0,
    status: idx === 0 ? "running" : "pending",
  }));
  state.transferEntries = [];
  state.logExpanded = false;

  $("import-list-view").classList.add("hidden");
  $("import-transfer-view").classList.remove("hidden");
  $("transfer-dest-text").textContent = (state.config && state.config.destination_root) || "";
  $("transfer-spinner").classList.remove("hidden");
  $("transfer-file").textContent = "Iniciando…";
  $("transfer-count").textContent = `0 / ${totalFiles}`;
  $("transfer-bar").style.width = "0%";
  $("btn-cancel-transfer").classList.remove("hidden");
  $("btn-cancel-transfer").disabled = false;
  $("transfer-summary-card").classList.add("hidden");
  $("btn-transfer-back").classList.add("hidden");

  renderTransferQueue();
  renderTransferLog();
}

function hideTransferView() {
  $("import-transfer-view").classList.add("hidden");
  $("import-list-view").classList.remove("hidden");
  renderScanState();
}

/* ==================== PYTHON STREAM EVENTS ==================== */
window.__rollsyncEvent = (type, payload) => {
  if (type === "transfer:progress") {
    $("transfer-file").textContent = `Procesando: ${payload.filename}`;
    $("transfer-count").textContent = `${payload.idx} / ${payload.total}`;
    $("transfer-bar").style.width = `${payload.percent}%`;
  } else if (type === "transfer:entry") {
    state.transferEntries.push(payload);
    if (payload.group_id) {
      const q = state.transferQueue.find((item) => item.group_id === payload.group_id);
      if (q) {
        q.done += 1;
        q.status = q.done >= q.total ? "done" : "running";
        renderTransferQueue();
      }
    }
    renderTransferLog();
  } else if (type === "transfer:done") {
    const s = payload.summary;
    state.scan = payload.scan;
    $("transfer-spinner").classList.add("hidden");
    $("btn-cancel-transfer").classList.add("hidden");
    $("btn-transfer-back").classList.remove("hidden");

    if (!s.cancelled) {
      $("transfer-bar").style.width = "100%";
      $("transfer-file").textContent = "Transferencia completada";
      state.transferQueue.forEach((q) => {
        q.status = "done";
      });
      renderTransferQueue();

      $("stat-files").textContent = `${s.processed_count} ${s.processed_count === 1 ? "archivo" : "archivos"}`;
      $("stat-weights").textContent = `${s.original_label} → ${s.output_label}`;
      const pctTxt = s.saved_percent >= 0 ? `-${s.saved_percent}%` : `+${Math.abs(s.saved_percent)}%`;
      $("stat-saved").textContent = `${s.saved_label} · ${pctTxt}`;
      $("transfer-summary-card").classList.remove("hidden");
    } else {
      $("transfer-file").textContent = "Transferencia cancelada";
      showToast("Transferencia cancelada (la SD no se ha vaciado)");
    }
  } else if (type === "compress:progress") {
    $("compress-file").textContent = `Comprimiendo: ${payload.filename}`;
    $("compress-count").textContent = `${payload.idx} / ${payload.total}`;
    $("compress-bar").style.width = `${payload.percent}%`;
  } else if (type === "compress:entry") {
    state.compressEntries.push(payload);
    if (payload.key) {
      const q = state.compressQueue.find((item) => item.key === payload.key);
      if (q) {
        q.done += 1;
        q.status = q.done >= q.total ? "done" : "running";
        renderCompressQueueCards();
      }
    }
    renderCompressLog();
  } else if (type === "compress:done") {
    const s = payload.summary;
    $("compress-spinner").classList.add("hidden");
    $("btn-cancel-compress").classList.add("hidden");
    $("btn-compress-back").classList.remove("hidden");

    if (!s.cancelled) {
      $("compress-bar").style.width = "100%";
      $("compress-file").textContent = "Compresión completada";
      state.compressQueue.forEach((q) => { q.status = "done"; });
      renderCompressQueueCards();

      $("cmp-stat-files").textContent = `${s.processed_count} ${s.processed_count === 1 ? "archivo" : "archivos"}`;
      $("cmp-stat-weights").textContent = `${s.original_label} → ${s.output_label}`;
      const pctTxt = s.saved_percent >= 0 ? `-${s.saved_percent}%` : `+${Math.abs(s.saved_percent)}%`;
      $("cmp-stat-saved").textContent = `${s.saved_label} · ${pctTxt}`;
      $("compress-summary-card").classList.remove("hidden");
    } else {
      $("compress-file").textContent = "Compresión cancelada";
      showToast("Compresión cancelada");
    }
  }
};

function escapeHtml(str) {
  return String(str || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

/* ==================== EVENT WIRING ==================== */
function bindEvents() {
  document.querySelectorAll(".nav-tab").forEach((b) =>
    b.addEventListener("click", () => switchMainTab(b.dataset.tab))
  );
  document.querySelectorAll(".subtab").forEach((b) =>
    b.addEventListener("click", () => switchSubTab(b.dataset.subtab))
  );
  document.querySelectorAll("[data-close-modal]").forEach((b) =>
    b.addEventListener("click", () => $(b.dataset.closeModal).classList.add("hidden"))
  );

  $("confirm-cancel").addEventListener("click", () => closeConfirm(false));
  $("confirm-ok").addEventListener("click", () => closeConfirm(true));

  // Clic en la pill de la SD conectada -> abre directamente la carpeta en el Explorador
  $("sd-badge").addEventListener("click", () => {
    api().open_source_folder();
  });

  // "Cambiar" junto al destino lleva directamente a Ajustes -> General
  $("btn-browse-dest").addEventListener("click", () => {
    switchMainTab("settings");
    switchSubTab("general");
    setTimeout(() => $("set-dest").focus(), 50);
  });

  $("btn-rescan").addEventListener("click", async () => {
    $("scan-status").textContent = "Escaneando…";
    const res = await api().detect_sd();
    state.sd = res.sd;
    state.scan = res.scan;
    renderHeader();
    renderScanState();
  });

  // Agrupar las filas seleccionadas (mínimo 2)
  $("btn-merge").addEventListener("click", async () => {
    const selected = getSelectedGroups();
    if (selected.length < 2) return;
    const res = await api().merge_selected_groups(selected.map((g) => g.group_id));
    state.scan = res.scan;
    renderScanState();
  });

  // Desagrupar los eventos multi-día seleccionados
  $("btn-split-selected").addEventListener("click", async () => {
    const multi = getSelectedGroups().filter((g) => g.is_multi_day);
    if (multi.length === 0) return;
    let latestScan = state.scan;
    for (const g of multi) {
      const res = await api().split_event_group(g.group_id);
      latestScan = res.scan;
    }
    state.scan = latestScan;
    renderScanState();
  });

  $("btn-open-dest").addEventListener("click", () => api().open_destination_folder());
  $("btn-transfer-open-dest").addEventListener("click", () => api().open_destination_folder());
  $("btn-transfer-back").addEventListener("click", hideTransferView);
  $("btn-toggle-log").addEventListener("click", () => {
    state.logExpanded = !state.logExpanded;
    renderTransferLog();
  });

  $("btn-share-last").addEventListener("click", () => {
    if (state.scan && state.scan.last_created_folder) {
      openShareModal(state.scan.last_created_folder);
    }
  });

  $("btn-start-transfer").addEventListener("click", async () => {
    const res = await api().start_transfer();
    if (!res.ok) {
      showToast(res.error || "No se pudo iniciar la transferencia");
      return;
    }
    showTransferView(res.queue || [], res.total_files || 0);
  });

  $("btn-cancel-transfer").addEventListener("click", () => {
    $("btn-cancel-transfer").disabled = true;
    api().cancel_transfer();
    showToast("Cancelando…");
  });

  $("btn-clean-dups").addEventListener("click", async () => {
    const n = state.scan ? state.scan.total_backed_up : 0;
    const ok = await askConfirm(
      "Limpiar SD (archivos ya en Drive)",
      `Se borrarán de la SD ${n} archivo(s) verificados en Google Drive junto con sus miniaturas .THM.\n\n` +
        "Las copias en Drive y la carpeta AVF_INFO NO se tocarán.",
      "Limpiar SD",
      true
    );
    if (!ok) return;
    const res = await api().delete_all_backed_up();
    if (res.ok) {
      state.scan = res.scan;
      renderScanState();
      showToast(`SD limpiada: ${res.deleted_files} archivos (${res.freed_label} liberados)`);
    } else {
      showToast(res.error || "Error al limpiar");
    }
  });

  /* Compressor */
  $("cmp-jpg-q").addEventListener("input", (e) => {
    $("cmp-jpg-q-label").textContent = `${e.target.value}%`;
  });

  $("btn-add-compress-files").addEventListener("click", async () => {
    const last = state.compressItems.length ? state.compressItems[state.compressItems.length - 1].path : "";
    const res = await api().pick_compress_files(last);
    if (!res.cancelled) addUniqueCompressItems(res.items);
  });

  $("btn-add-compress-folder").addEventListener("click", async () => {
    const last = state.compressItems.length ? state.compressItems[state.compressItems.length - 1].path : "";
    const res = await api().pick_compress_folders(last);
    if (!res.cancelled) addUniqueCompressItems(res.items);
  });

  $("btn-clear-compress").addEventListener("click", () => {
    state.compressItems = [];
    renderCompressList();
  });

  $("btn-compress-back").addEventListener("click", hideCompressProgressView);
  $("btn-toggle-compress-log").addEventListener("click", () => {
    state.compressLogExpanded = !state.compressLogExpanded;
    renderCompressLog();
  });

  $("btn-start-compress").addEventListener("click", async () => {
    const ok = await askConfirm(
      "Comprimir y convertir",
      `Se procesarán los elementos seleccionados (${state.compressItems.length}) dentro de su misma carpeta, ` +
        "sustituyendo cada original solo tras verificar la nueva versión.",
      "Comprimir ahora"
    );
    if (!ok) return;

    const res = await api().start_compress_folders(
      state.compressItems.map((item) => item.path),
      {
        image_format: $("cmp-img-fmt").value,
        jpeg_quality: Number($("cmp-jpg-q").value),
        video_format: $("cmp-vid-fmt").value,
        video_preset: $("cmp-vid-preset").value,
      }
    );
    if (!res.ok) {
      showToast(res.error || "No se pudo iniciar la compresión");
      return;
    }
    showCompressProgressView(res.queue || [], res.total_files || 0);
  });

  $("btn-cancel-compress").addEventListener("click", () => {
    $("btn-cancel-compress").disabled = true;
    api().cancel_compress();
    showToast("Cancelando…");
  });

  /* Settings */
  $("btn-set-dest").addEventListener("click", async () => {
    const res = await api().pick_dest_folder();
    if (!res.cancelled) {
      state.config = res.config;
      state.scan = res.scan;
      $("set-dest").value = res.config.destination_root;
      renderDestStrip();
      renderScanState();
    }
  });

  $("btn-browse-creds").addEventListener("click", async () => {
    const res = await api().pick_credentials_file();
    if (!res.cancelled) $("set-creds").value = res.path;
  });

  $("btn-save-settings").addEventListener("click", async () => {
    const res = await api().save_settings({
      destination_root: $("set-dest").value,
      sd_volume_label: $("set-sd-label").value,
      cutoff_hour: Number($("set-cutoff").value),
      clear_sd_after_transfer: $("set-clear-sd").checked,
      skip_existing_files: $("set-skip-existing").checked,
      auto_compress_on_import: $("set-auto-compress").checked,
      image_format: $("set-img-fmt").value,
      jpeg_quality: Number($("set-jpg-q").value),
      webp_quality: Number($("set-webp-q").value),
      video_format: $("set-vid-fmt").value,
      video_preset: $("set-vid-preset").value,
      ffmpeg_path: $("set-ffmpeg").value,
      share: {
        drive_root_marker: $("set-drive-root").value,
        credentials_file: $("set-creds").value,
        smtp_host: $("set-smtp-host").value,
        smtp_port: Number($("set-smtp-port").value),
        smtp_user: $("set-smtp-user").value,
        smtp_password: $("set-smtp-pass").value,
        recipient_email: $("set-recipient").value,
      },
    });
    if (res.ok) {
      state.config = res.config;
      state.scan = res.scan;
      renderDestStrip();
      renderScanState();
      showToast("Ajustes guardados");
    }
  });

  $("btn-install-task").addEventListener("click", async () => {
    const res = await api().install_sd_task();
    renderTaskStatus(res.registered);
    showToast(res.ok ? "Detección automática activada" : res.message || "Error");
  });

  $("btn-remove-task").addEventListener("click", async () => {
    const res = await api().remove_sd_task();
    renderTaskStatus(res.registered);
    showToast(res.ok ? "Tarea eliminada" : res.message || "Error");
  });

  /* Share modal */
  $("btn-share-browse").addEventListener("click", async () => {
    const res = await api().pick_share_folder($("share-folder").value);
    if (!res.cancelled) $("share-folder").value = res.path;
  });

  $("btn-share-generate").addEventListener("click", async () => {
    const folder = $("share-folder").value.trim();
    if (!folder) return;
    $("share-status").textContent = "Conectando con Google Drive API…";
    const res = await api().generate_drive_link(folder);
    if (res.ok) {
      state.shareLink = res.link;
      state.shareMessage = res.message;
      $("share-link").value = res.link;
      $("btn-share-copy").disabled = false;
      $("btn-share-email").disabled = false;
      $("btn-share-wa").disabled = false;
      $("share-status").textContent = "Enlace público listo.";
    } else {
      $("share-status").textContent = res.error || "Error al generar enlace";
    }
  });

  $("btn-share-copy").addEventListener("click", async () => {
    if (!state.shareMessage) return;
    await navigator.clipboard.writeText(state.shareMessage);
    $("share-status").textContent = "Mensaje y enlace copiados al portapapeles.";
  });

  $("btn-share-email").addEventListener("click", async () => {
    if (!state.shareLink) return;
    const res = await api().send_share_email($("share-folder").value, state.shareLink);
    $("share-status").textContent = res.ok ? "Correo enviado correctamente." : res.error || "Error";
  });

  $("btn-share-wa").addEventListener("click", () => {
    if (!state.shareLink) return;
    api().open_whatsapp($("share-folder").value, state.shareLink);
  });
}

/* ==================== BOOT ==================== */
async function init() {
  bindEvents();
  const initial = await api().get_initial_state();
  state.config = initial.config;
  state.sd = initial.sd;
  state.scan = initial.scan;
  renderHeader();
  renderDestStrip();
  renderScanState();
  populateSettings(initial.config, initial.sd_watcher_registered);
}

window.addEventListener("pywebviewready", init);
