/* RollSync Web UI — Comunicación directa con window.pywebview.api */

const state = {
  config: null,
  sd: null,
  scan: null,
  selectedForMerge: new Set(),
  compressFolders: [],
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
  } else if (state.scan && state.scan.source_root && !state.scan.source_is_sd) {
    const name = state.scan.source_root.split("\\").pop() || state.scan.source_root;
    badge.textContent = `● ${name}`;
    badge.className = "pill pill-warn sd-pill";
    badge.disabled = false;
    badge.title = `Abrir ${state.scan.source_root} en el Explorador`;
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

/* ==================== IMPORT EVENTS LIST ==================== */
function renderScanState() {
  const scan = state.scan;
  const list = $("cards-list");
  list.innerHTML = "";
  state.selectedForMerge.clear();
  updateMergeButton();

  if (!scan || !scan.source_root) {
    list.classList.add("empty-box");
    $("scan-status").textContent = "Conecta tu tarjeta SD o pulsa «Abrir carpeta…» para comenzar.";
    list.innerHTML = `<div class="empty-state"><strong>Ningún origen cargado</strong><span>Inserta la SD de la cámara o selecciona una carpeta del equipo.</span></div>`;
    $("btn-clean-dups").classList.add("hidden");
    updateSelectionSummary();
    return;
  }

  if (scan.groups.length === 0) {
    list.classList.add("empty-box");
    $("scan-status").textContent = `No se encontraron fotos ni vídeos en ${scan.source_root}.`;
    list.innerHTML = `<div class="empty-state"><strong>Tarjeta o carpeta vacía</strong><span>No hay fotos ni vídeos pendientes de importar.</span></div>`;
    $("btn-clean-dups").classList.add("hidden");
    updateSelectionSummary();
    return;
  }

  list.classList.remove("empty-box");
  const evWord = scan.groups.length === 1 ? "evento" : "eventos";
  $("scan-status").textContent =
    `${scan.image_count} fotos y ${scan.video_count} vídeos (${scan.total_size_label}) en ${scan.groups.length} ${evWord}`;

  for (const g of scan.groups) {
    list.appendChild(createEventRow(g));
    loadThumbnailsAsync(g.group_id);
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

  updateSelectionSummary();
}

function buildStatusBadge(g, isSelectedForMerge) {
  if (isSelectedForMerge) {
    return `<span class="pill pill-accent">Para agrupar</span>`;
  }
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
  row.className = "event-row";
  row.dataset.groupId = g.group_id;
  row.title = "Haz clic en la fila para seleccionarla y agrupar varios días";

  const parts = [];
  parts.push(`${g.image_count} fotos`);
  parts.push(`${g.video_count} vídeos`);
  const countsTxt = `${parts.join(", ")} · ${g.size_label}`;

  let deleteBtnHtml = "";
  if (g.match && g.match.matched_files > 0) {
    const lbl = g.match.is_complete
      ? `Borrar de la SD (${g.match.matched_files})`
      : `Borrar copiadas (${g.match.matched_files})`;
    deleteBtnHtml = `<button class="btn btn-sm btn-danger btn-del-dup" type="button">${lbl}</button>`;
  }

  // En carpetas ya existentes en Drive no mostramos la ruta redundante; en nuevas sí
  const showPreviewPath = !g.match;
  const previewPathHtml = showPreviewPath
    ? `<span>·</span><span class="row-preview-path">→ ${escapeHtml(g.preview_rel)}</span>`
    : "";

  const nameEmptyCls = g.name.trim() ? "" : " is-empty";

  row.innerHTML = `
    <div class="row-check">
      <input type="checkbox" class="chk-inc" ${g.included ? "checked" : ""} title="Incluir al importar" />
    </div>

    <div class="thumb-stack" id="thumbs-${CSS.escape(g.group_id)}">
      <div class="stack-card card-back"></div>
      <div class="stack-card card-mid"></div>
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
        <span class="badge-slot">${buildStatusBadge(g, false)}</span>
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

  // Checkbox Importar
  const chkInc = row.querySelector(".chk-inc");
  chkInc.addEventListener("click", (e) => e.stopPropagation());
  chkInc.addEventListener("change", async (e) => {
    const updated = await api().set_group_included(g.group_id, e.target.checked);
    if (updated) {
      g.included = updated.included;
      updateSelectionSummary();
    }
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

  // Clic en la fila para seleccionar / deseleccionar para agrupar
  const badgeSlot = row.querySelector(".badge-slot");
  row.addEventListener("click", () => {
    const selected = !state.selectedForMerge.has(g.group_id);
    if (selected) {
      state.selectedForMerge.add(g.group_id);
      row.classList.add("selected-group");
    } else {
      state.selectedForMerge.delete(g.group_id);
      row.classList.remove("selected-group");
    }
    badgeSlot.innerHTML = buildStatusBadge(g, selected);
    updateMergeButton();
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

async function loadThumbnailsAsync(groupId) {
  try {
    const thumbs = await api().get_group_thumbnails(groupId);
    const container = document.getElementById(`thumbs-${groupId}`);
    if (!container) return;

    const front = container.querySelector(".card-front");
    const mid = container.querySelector(".card-mid");
    const back = container.querySelector(".card-back");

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

    setCard(front, thumbs[0]);
    setCard(mid, thumbs[1] || null);
    setCard(back, thumbs[2] || null);
  } catch { /* ignore */ }
}

function updateMergeButton() {
  const n = state.selectedForMerge.size;
  const btn = $("btn-merge");
  btn.innerHTML = `
    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
      <circle cx="18" cy="18" r="3"/><circle cx="6" cy="6" r="3"/>
      <path d="M6 21V9a9 9 0 0 0 9 9"/>
    </svg>
    Agrupar seleccionados (${n})
  `;
  btn.disabled = n < 2;
}

function updateSelectionSummary() {
  const groups = (state.scan && state.scan.groups) || [];
  const included = groups.filter((g) => g.included && g.file_count > 0);
  const totalFiles = included.reduce((acc, g) => acc + g.file_count, 0);
  const totalBytes = included.reduce((acc, g) => acc + (g.size_bytes || 0), 0);
  const summaryEl = $("selection-summary");
  const startBtn = $("btn-start-transfer");

  if (totalFiles > 0) {
    const folderWord = included.length === 1 ? "carpeta" : "carpetas";
    summaryEl.innerHTML =
      `Listo para importar: <strong>${totalFiles} archivos</strong> en ` +
      `<strong>${included.length} ${folderWord}</strong> · ${formatBytesJs(totalBytes)}`;
    startBtn.disabled = false;
  } else if (groups.length > 0) {
    summaryEl.textContent = "Todos los eventos ya están en Drive o están desmarcados.";
    startBtn.disabled = true;
  } else {
    summaryEl.textContent = "Sin archivos seleccionados.";
    startBtn.disabled = true;
  }
}

/* ==================== COMPRESSOR TAB ==================== */
function renderCompressList() {
  const list = $("compress-folders-list");
  if (state.compressFolders.length === 0) {
    list.innerHTML = `<div class="empty-state">Pulsa «Añadir carpeta…» para elegir una o varias carpetas.</div>`;
    $("btn-clear-compress").disabled = true;
    $("btn-start-compress").disabled = true;
    $("compress-status").textContent = "No hay carpetas seleccionadas.";
    return;
  }

  list.innerHTML = "";
  state.compressFolders.forEach((f, idx) => {
    const row = document.createElement("div");
    row.className = "folder-item";
    row.innerHTML = `
      <div>
        <div class="folder-item-path">${escapeHtml(f.path)}</div>
        <div class="muted">${f.image_count} fotos, ${f.video_count} vídeos · ${f.size_label}</div>
      </div>
      <button class="btn btn-sm" type="button">Quitar</button>
    `;
    row.querySelector("button").addEventListener("click", () => {
      state.compressFolders.splice(idx, 1);
      renderCompressList();
    });
    list.appendChild(row);
  });

  $("btn-clear-compress").disabled = false;
  $("btn-start-compress").disabled = false;
  $("compress-status").textContent = `${state.compressFolders.length} carpeta(s) seleccionada(s).`;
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

/* ==================== PYTHON STREAM EVENTS ==================== */
window.__rollsyncEvent = (type, payload) => {
  if (type === "transfer:progress") {
    $("transfer-file").textContent = `Procesando: ${payload.filename}`;
    $("transfer-count").textContent = `${payload.idx} / ${payload.total}`;
    $("transfer-bar").style.width = `${payload.percent}%`;
  } else if (type === "transfer:log") {
    const log = $("transfer-log");
    log.textContent += (log.textContent ? "\n" : "") + payload.message;
    log.scrollTop = log.scrollHeight;
  } else if (type === "transfer:done") {
    const s = payload.summary;
    $("btn-cancel-transfer").classList.add("hidden");
    $("btn-rescan").disabled = false;
    $("transfer-bar").style.width = s.cancelled ? $("transfer-bar").style.width : "100%";
    $("transfer-file").textContent = s.cancelled
      ? "Transferencia cancelada (la SD no se ha vaciado)."
      : `Completado: ${s.processed_count} archivo(s) · Ahorrado ${s.saved_label} (${s.saved_percent}%)`;
    state.scan = payload.scan;
    renderScanState();
    showToast(
      s.cancelled
        ? "Transferencia cancelada"
        : `Importación lista · Ahorrado ${s.saved_label} (${s.saved_percent}%)`
    );
  } else if (type === "compress:progress") {
    $("compress-file").textContent = `Comprimiendo: ${payload.filename}`;
    $("compress-count").textContent = `${payload.idx} / ${payload.total}`;
    $("compress-bar").style.width = `${payload.percent}%`;
  } else if (type === "compress:log") {
    const log = $("compress-log");
    log.textContent += (log.textContent ? "\n" : "") + payload.message;
    log.scrollTop = log.scrollHeight;
  } else if (type === "compress:done") {
    const s = payload.summary;
    $("btn-cancel-compress").classList.add("hidden");
    $("btn-start-compress").disabled = false;
    $("btn-add-compress-folder").disabled = false;
    $("compress-bar").style.width = s.cancelled ? $("compress-bar").style.width : "100%";
    $("compress-file").textContent = s.cancelled
      ? "Compresión cancelada."
      : `Hecho: ${s.processed_count} comprimidos · Ahorrado ${s.saved_label} (${s.saved_percent}%)`;
    showToast(
      s.cancelled
        ? "Compresión cancelada"
        : `Compresión completada · Ahorrado ${s.saved_label} (${s.saved_percent}%)`
    );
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

  $("btn-open-source").addEventListener("click", async () => {
    const res = await api().pick_source_folder();
    if (!res.cancelled) {
      state.sd = null;
      state.scan = res.scan;
      switchMainTab("import");
      renderHeader();
      renderScanState();
    }
  });

  $("btn-browse-dest").addEventListener("click", async () => {
    const res = await api().pick_dest_folder();
    if (!res.cancelled) {
      state.config = res.config;
      state.scan = res.scan;
      renderDestStrip();
      renderScanState();
    }
  });

  $("btn-rescan").addEventListener("click", async () => {
    $("scan-status").textContent = "Escaneando…";
    const res = state.sd ? await api().detect_sd() : await api().rescan_current_source();
    if ("sd" in res) state.sd = res.sd;
    state.scan = res.scan;
    renderHeader();
    renderScanState();
  });

  $("btn-merge").addEventListener("click", async () => {
    const ids = Array.from(state.selectedForMerge);
    if (ids.length < 2) return;
    const res = await api().merge_selected_groups(ids);
    state.scan = res.scan;
    renderScanState();
  });

  $("btn-open-dest").addEventListener("click", () => api().open_destination_folder());

  $("btn-share-last").addEventListener("click", () => {
    if (state.scan && state.scan.last_created_folder) {
      openShareModal(state.scan.last_created_folder);
    }
  });

  $("btn-start-transfer").addEventListener("click", async () => {
    $("transfer-progress").classList.remove("hidden");
    $("transfer-log").textContent = "";
    $("transfer-bar").style.width = "0%";
    $("transfer-file").textContent = "Iniciando…";
    $("btn-start-transfer").disabled = true;
    $("btn-rescan").disabled = true;
    $("btn-cancel-transfer").classList.remove("hidden");
    const res = await api().start_transfer();
    if (!res.ok) {
      $("btn-cancel-transfer").classList.add("hidden");
      $("btn-rescan").disabled = false;
      updateSelectionSummary();
      showToast(res.error || "No se pudo iniciar la transferencia");
    }
  });

  $("btn-cancel-transfer").addEventListener("click", () => {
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
  $("btn-add-compress-folder").addEventListener("click", async () => {
    const last = state.compressFolders.length
      ? state.compressFolders[state.compressFolders.length - 1].path
      : "";
    const res = await api().pick_compress_folder(last);
    if (!res.cancelled && res.folder) {
      if (!state.compressFolders.some((f) => f.path.toLowerCase() === res.folder.path.toLowerCase())) {
        state.compressFolders.push(res.folder);
        renderCompressList();
      }
    }
  });

  $("btn-clear-compress").addEventListener("click", () => {
    state.compressFolders = [];
    renderCompressList();
  });

  $("btn-start-compress").addEventListener("click", async () => {
    const ok = await askConfirm(
      "Comprimir carpetas",
      `Se comprimirán y convertirán los archivos dentro de ${state.compressFolders.length} carpeta(s), ` +
        "reemplazando cada original solo tras verificar la nueva versión.",
      "Comprimir ahora"
    );
    if (!ok) return;

    $("compress-progress").classList.remove("hidden");
    $("compress-log").textContent = "";
    $("compress-bar").style.width = "0%";
    $("compress-file").textContent = "Iniciando…";
    $("btn-start-compress").disabled = true;
    $("btn-add-compress-folder").disabled = true;
    $("btn-cancel-compress").classList.remove("hidden");

    const res = await api().start_compress_folders(
      state.compressFolders.map((f) => f.path),
      {
        image_format: $("cmp-img-fmt").value,
        jpeg_quality: Number($("cmp-jpg-q").value),
        video_format: $("cmp-vid-fmt").value,
        video_preset: $("cmp-vid-preset").value,
      }
    );
    if (!res.ok) {
      $("btn-cancel-compress").classList.add("hidden");
      $("btn-start-compress").disabled = false;
      $("btn-add-compress-folder").disabled = false;
      showToast(res.error || "No se pudo iniciar la compresión");
    }
  });

  $("btn-cancel-compress").addEventListener("click", () => {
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
