"""Puente API entre la interfaz web (pywebview) y el núcleo Python de RollSync."""

from __future__ import annotations

import base64
import io
import json
import os
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from rollsync.autostart import (
    is_sd_watcher_registered,
    register_sd_watcher_task,
    set_windows_autostart,
    unregister_sd_watcher_task,
)
from rollsync.config import AppConfig, FOLDER_SEPARATOR, load_config, save_config
from rollsync.media_processor import generate_video_thumbnail
from rollsync.models import (
    CompressionSettings,
    EventGroup,
    ImageOutputFormat,
    MediaFile,
    MediaType,
    ScanResult,
    TransferSummary,
    VideoOutputFormat,
    VideoQualityPreset,
)
from rollsync.organizer import (
    build_transfer_plan,
    format_event_folder_name,
    group_media_by_day,
    merge_groups,
    reconcile_groups_with_existing,
    split_group,
)
from rollsync.scanner import IMAGE_EXTENSIONS, VIDEO_EXTENSIONS, scan_media_source
from rollsync.sd_detector import find_camera_sd
from rollsync.sharing.gdrive_api import make_folder_public_and_get_link
from rollsync.sharing.notifier import (
    build_share_message,
    open_whatsapp_share,
    send_link_by_email,
)
from rollsync.transfer import (
    compress_folders_in_place,
    delete_backed_up_from_source,
    execute_transfer_plan,
)
from rollsync.utils import find_media_binary, format_bytes


def _pick_sample_files(files: list[MediaFile], limit: int = 3) -> list[MediaFile]:
    if len(files) <= limit:
        return files
    step = len(files) / float(limit)
    return [files[int(i * step)] for i in range(limit)]


def _thumbnail_data_uri(
    media: MediaFile,
    ffmpeg_path: str = "",
    size: tuple[int, int] = (180, 135),
) -> str | None:
    try:
        if media.media_type == MediaType.IMAGE:
            with Image.open(media.path) as img:
                img = ImageOps.exif_transpose(img)
                img.thumbnail(size)
                rgb = img.convert("RGB")
                buf = io.BytesIO()
                rgb.save(buf, format="JPEG", quality=78)
                b64 = base64.b64encode(buf.getvalue()).decode("ascii")
                return f"data:image/jpeg;base64,{b64}"
        raw = generate_video_thumbnail(media.path, ffmpeg_path=ffmpeg_path, max_size=size)
        if raw:
            b64 = base64.b64encode(raw).decode("ascii")
            return f"data:image/jpeg;base64,{b64}"
    except Exception:
        return None
    return None


class RollSyncApi:
    """Métodos expuestos a JavaScript mediante `window.pywebview.api`."""

    def __init__(self, config: AppConfig | None = None) -> None:
        self.config: AppConfig = config or load_config()
        self._window: Any = None
        self._source_root: Path | None = None
        self._source_is_sd: bool = False
        self._scan_result: ScanResult | None = None
        self._groups: list[EventGroup] = []
        self._last_created_folder: str = ""

        self._transfer_cancel = threading.Event()
        self._transfer_running = False
        self._compress_cancel = threading.Event()
        self._compress_running = False

    def attach_window(self, window: Any) -> None:
        self._window = window

    def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        if self._window is None:
            return
        try:
            js_type = json.dumps(event_type)
            js_payload = json.dumps(payload, ensure_ascii=False)
            self._window.evaluate_js(
                f"window.__rollsyncEvent && window.__rollsyncEvent({js_type}, {js_payload});"
            )
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Serializadores
    # ------------------------------------------------------------------
    def _serialize_config(self) -> dict[str, Any]:
        data = asdict(self.config)
        data["compression_summary"] = self.config.compression_summary_label()
        data["ffmpeg_detected"] = find_media_binary("ffmpeg", self.config.ffmpeg_path) or ""
        return data

    def _serialize_group(self, g: EventGroup) -> dict[str, Any]:
        dest_root = Path(self.config.destination_root)
        date_title = format_event_folder_name(g.dates, "", separator=FOLDER_SEPARATOR)
        match = g.matched_folder

        if match is not None and g.name.strip() == match.existing.event_name:
            preview_rel = f"{match.existing.year}\\{match.existing.folder_name}"
            preview_exists = True
        else:
            folder_name = format_event_folder_name(g.dates, g.name)
            preview_rel = f"{g.year}\\{folder_name}"
            preview_exists = (dest_root / str(g.year) / folder_name).exists()

        match_info = None
        if match is not None:
            match_info = {
                "folder_name": match.existing.folder_name,
                "year": match.existing.year,
                "event_name": match.existing.event_name,
                "matched_files": match.matched_files,
                "new_files": match.new_files,
                "total_files": match.total_files,
                "is_complete": match.is_complete,
                "reason": match.reason,
            }

        return {
            "group_id": g.group_id,
            "year": g.year,
            "date_title": date_title,
            "dates": [d.isoformat() for d in g.dates],
            "is_multi_day": g.is_multi_day,
            "name": g.name,
            "included": g.included,
            "image_count": g.image_count,
            "video_count": g.video_count,
            "file_count": len(g.files),
            "size_bytes": g.total_size_bytes,
            "size_label": format_bytes(g.total_size_bytes),
            "preview_rel": preview_rel,
            "preview_exists": preview_exists,
            "match": match_info,
        }

    def _serialize_scan_state(self) -> dict[str, Any]:
        groups_data = [self._serialize_group(g) for g in self._groups]
        total_backed_up = sum(
            g.matched_folder.matched_files for g in self._groups if g.matched_folder is not None
        )
        complete_count = sum(
            1 for g in self._groups if g.matched_folder is not None and g.matched_folder.is_complete
        )
        res = self._scan_result
        return {
            "source_root": str(self._source_root) if self._source_root else "",
            "source_is_sd": self._source_is_sd,
            "image_count": res.image_count if res else 0,
            "video_count": res.video_count if res else 0,
            "total_size_label": format_bytes(res.total_size_bytes) if res else "0 B",
            "thm_count": len(res.thm_files) if res else 0,
            "complete_count": complete_count,
            "total_backed_up": total_backed_up,
            "errors": list(res.errors) if res else [],
            "groups": groups_data,
            "last_created_folder": self._last_created_folder,
        }

    def _rebuild_groups(self) -> None:
        if not self._scan_result or not self._scan_result.media_files:
            self._groups = []
            return
        raw_groups = group_media_by_day(
            self._scan_result.media_files, cutoff_hour=self.config.cutoff_hour
        )
        self._groups = reconcile_groups_with_existing(raw_groups, self.config.destination_root)

    # ------------------------------------------------------------------
    # Inicialización y detección de SD
    # ------------------------------------------------------------------
    def get_initial_state(self) -> dict[str, Any]:
        sd = find_camera_sd(preferred_label=self.config.sd_volume_label)
        sd_info = None
        if sd is not None:
            sd_info = {
                "letter": sd.letter,
                "display_name": sd.display_name,
                "used_label": format_bytes(sd.used_bytes),
                "total_label": format_bytes(sd.total_bytes),
                "is_camera_sd": sd.is_camera_sd,
            }
            self._source_root = Path(sd.letter)
            self._source_is_sd = True
            self._scan_result = scan_media_source(
                self._source_root, ffprobe_path=self.config.ffprobe_path
            )
            self._rebuild_groups()

        return {
            "config": self._serialize_config(),
            "sd": sd_info,
            "sd_watcher_registered": is_sd_watcher_registered(),
            "scan": self._serialize_scan_state(),
        }

    def detect_sd(self) -> dict[str, Any]:
        sd = find_camera_sd(preferred_label=self.config.sd_volume_label)
        if sd is None:
            if self._source_is_sd:
                self._source_root = None
                self._scan_result = None
                self._groups = []
            return {
                "sd": None,
                "scan": self._serialize_scan_state(),
            }

        self._source_root = Path(sd.letter)
        self._source_is_sd = True
        self._scan_result = scan_media_source(
            self._source_root, ffprobe_path=self.config.ffprobe_path
        )
        self._rebuild_groups()
        return {
            "sd": {
                "letter": sd.letter,
                "display_name": sd.display_name,
                "used_label": format_bytes(sd.used_bytes),
                "total_label": format_bytes(sd.total_bytes),
                "is_camera_sd": sd.is_camera_sd,
            },
            "scan": self._serialize_scan_state(),
        }

    def rescan_current_source(self) -> dict[str, Any]:
        if self._source_root and self._source_root.exists():
            self._scan_result = scan_media_source(
                self._source_root, ffprobe_path=self.config.ffprobe_path
            )
            self._rebuild_groups()
            return {"ok": True, "scan": self._serialize_scan_state()}
        return {"ok": False, "scan": self._serialize_scan_state()}

    def _open_folder_dialog(self, initial_dir: str = "") -> str:
        if self._window is None:
            return ""
        import webview

        directory = initial_dir if (initial_dir and Path(initial_dir).exists()) else str(Path.home())
        result = self._window.create_file_dialog(
            webview.FileDialog.FOLDER, directory=directory
        )
        if result and len(result) > 0:
            return str(result[0])
        return ""

    def _open_file_dialog(self, initial_dir: str = "", file_types: tuple[str, ...] = ()) -> str:
        if self._window is None:
            return ""
        import webview

        directory = initial_dir if (initial_dir and Path(initial_dir).exists()) else str(Path.home())
        result = self._window.create_file_dialog(
            webview.FileDialog.OPEN,
            directory=directory,
            allow_multiple=False,
            file_types=file_types,
        )
        if result and len(result) > 0:
            return str(result[0])
        return ""

    def pick_source_folder(self) -> dict[str, Any]:
        folder = self._open_folder_dialog(str(self._source_root) if self._source_root else "")
        if not folder:
            return {"cancelled": True}
        self._source_root = Path(folder)
        self._source_is_sd = False
        self._scan_result = scan_media_source(
            self._source_root, ffprobe_path=self.config.ffprobe_path
        )
        self._rebuild_groups()
        return {
            "cancelled": False,
            "folder_name": self._source_root.name,
            "scan": self._serialize_scan_state(),
        }

    def pick_dest_folder(self) -> dict[str, Any]:
        folder = self._open_folder_dialog(self.config.destination_root)
        if not folder:
            return {"cancelled": True}
        self.config.destination_root = folder
        save_config(self.config)
        self._rebuild_groups()
        return {
            "cancelled": False,
            "config": self._serialize_config(),
            "scan": self._serialize_scan_state(),
        }

    def set_dest_folder(self, folder: str) -> dict[str, Any]:
        cleaned = folder.strip()
        self.config.destination_root = cleaned
        save_config(self.config)
        if cleaned and Path(cleaned).exists():
            self._rebuild_groups()
        return {
            "config": self._serialize_config(),
            "scan": self._serialize_scan_state(),
        }

    def open_destination_folder(self) -> bool:
        dest = Path(self.config.destination_root)
        if dest.exists() and os.name == "nt":
            os.startfile(str(dest))  # type: ignore[attr-defined]
            return True
        return False

    def open_source_folder(self) -> bool:
        if self._source_root and self._source_root.exists() and os.name == "nt":
            os.startfile(str(self._source_root))  # type: ignore[attr-defined]
            return True
        return False

    # ------------------------------------------------------------------
    # Miniaturas y edición de grupos
    # ------------------------------------------------------------------
    def get_group_thumbnails(self, group_id: str) -> list[dict[str, Any]]:
        group = next((g for g in self._groups if g.group_id == group_id), None)
        if group is None:
            return []
        thumbs: list[dict[str, Any]] = []
        for mf in _pick_sample_files(group.files, limit=3):
            uri = _thumbnail_data_uri(mf, ffmpeg_path=self.config.ffmpeg_path)
            if uri:
                thumbs.append({"src": uri, "is_video": mf.media_type == MediaType.VIDEO})
        return thumbs

    def update_group_name(self, group_id: str, name: str) -> dict[str, Any] | None:
        for g in self._groups:
            if g.group_id == group_id:
                g.name = name
                return self._serialize_group(g)
        return None

    def set_group_included(self, group_id: str, included: bool) -> dict[str, Any] | None:
        for g in self._groups:
            if g.group_id == group_id:
                g.included = bool(included)
                return self._serialize_group(g)
        return None

    def merge_selected_groups(self, group_ids: list[str]) -> dict[str, Any]:
        if len(group_ids) >= 2:
            self._groups = merge_groups(self._groups, group_ids)
            self._groups = reconcile_groups_with_existing(
                self._groups,
                self.config.destination_root,
                auto_merge_same_folder=False,
                auto_uncheck_complete=False,
            )
        return {"scan": self._serialize_scan_state()}

    def split_event_group(self, group_id: str) -> dict[str, Any]:
        self._groups = split_group(self._groups, group_id, cutoff_hour=self.config.cutoff_hour)
        self._groups = reconcile_groups_with_existing(
            self._groups,
            self.config.destination_root,
            auto_merge_same_folder=False,
            auto_uncheck_complete=False,
        )
        return {"scan": self._serialize_scan_state()}

    # ------------------------------------------------------------------
    # Transferencia y borrado seguro de duplicados
    # ------------------------------------------------------------------
    def start_transfer(self) -> dict[str, Any]:
        if self._transfer_running:
            return {"ok": False, "error": "Ya hay una transferencia en curso."}
        dest_text = self.config.destination_root.strip()
        if not dest_text:
            return {"ok": False, "error": "Configura una carpeta destino antes de continuar."}

        plan = build_transfer_plan(self._groups, dest_text)
        if not plan:
            return {"ok": False, "error": "No hay eventos seleccionados para importar."}

        clear_sd = self.config.clear_sd_after_transfer
        thm_files = self._scan_result.thm_files if (self._scan_result and clear_sd) else []
        settings = self.config.to_compression_settings()

        # Enviar metadatos de la cola de carpetas antes de empezar
        queue_items = [
            {
                "group_id": pf.group.group_id,
                "title": f"{pf.group.year} · {pf.folder_name}",
                "total": len(pf.group.files),
                "done": 0,
            }
            for pf in plan
        ]
        total_planned_files = sum(len(pf.group.files) for pf in plan)
        self._transfer_cancel.clear()
        self._transfer_running = True

        def _on_outcome(outcome, group_id: str) -> None:
            if outcome.status == "ok":
                delta = outcome.original_bytes - outcome.output_bytes
                pct = (delta / outcome.original_bytes * 100.0) if outcome.original_bytes > 0 else 0.0
                pct_txt = f"-{pct:.0f}%" if pct >= 0 else f"+{abs(pct):.0f}%"
                self._emit(
                    "transfer:entry",
                    {
                        "group_id": group_id,
                        "kind": "ok",
                        "left": f"OK: {outcome.source.name} → {pct_txt}",
                        "right": f"{format_bytes(outcome.original_bytes)} → {format_bytes(outcome.output_bytes)}",
                    },
                )
            elif outcome.status == "skipped":
                self._emit(
                    "transfer:entry",
                    {
                        "group_id": group_id,
                        "kind": "skipped",
                        "left": f"OMITIDO: {outcome.source.name} (ya en Drive)",
                        "right": "",
                    },
                )
            else:
                self._emit(
                    "transfer:entry",
                    {
                        "group_id": group_id,
                        "kind": "error",
                        "left": f"ERROR: {outcome.source.name} ({outcome.message})",
                        "right": "",
                    },
                )

        def _worker() -> None:
            try:
                summary = execute_transfer_plan(
                    plan,
                    settings,
                    clear_source=clear_sd,
                    thm_files_to_clean=thm_files,
                    skip_existing=self.config.skip_existing_files,
                    file_progress_cb=lambda idx, total, name, frac: self._emit(
                        "transfer:progress",
                        {
                            "idx": idx,
                            "total": total,
                            "filename": name,
                            "percent": round((idx / max(1, total)) * 100, 1) if frac >= 1.0 else round((((idx - 1) + frac) / max(1, total)) * 100, 1),
                        },
                    ),
                    file_outcome_cb=_on_outcome,
                    cancel_check=self._transfer_cancel.is_set,
                )
                if summary.cleaned_thm_files > 0:
                    self._emit(
                        "transfer:entry",
                        {
                            "group_id": "",
                            "kind": "cleanup",
                            "left": f"LIMPIEZA: {summary.cleaned_thm_files} archivos auxiliares .THM eliminados",
                            "right": "",
                        },
                    )
                if summary.created_folders:
                    self._last_created_folder = str(summary.created_folders[-1])
                if self._source_root and self._source_root.exists():
                    self._scan_result = scan_media_source(
                        self._source_root, ffprobe_path=self.config.ffprobe_path
                    )
                    self._rebuild_groups()
                self._emit(
                    "transfer:done",
                    {
                        "summary": self._serialize_summary(summary),
                        "scan": self._serialize_scan_state(),
                    },
                )
            finally:
                self._transfer_running = False

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True, "queue": queue_items, "total_files": total_planned_files}

    def cancel_transfer(self) -> bool:
        self._transfer_cancel.set()
        return True

    def _serialize_summary(self, summary: TransferSummary) -> dict[str, Any]:
        return {
            "processed_count": summary.processed_count,
            "skipped_count": summary.skipped_count,
            "error_count": summary.error_count,
            "cancelled": summary.cancelled,
            "original_label": format_bytes(summary.total_original_bytes),
            "output_label": format_bytes(summary.total_output_bytes),
            "saved_label": format_bytes(max(0, summary.saved_bytes)),
            "saved_percent": round(summary.saved_percent, 1),
            "cleaned_source_files": summary.cleaned_source_files,
            "cleaned_thm_files": summary.cleaned_thm_files,
            "created_folders": [str(p) for p in summary.created_folders],
            "errors": list(summary.errors[:10]),
        }

    def delete_group_backed_up(self, group_id: str) -> dict[str, Any]:
        target = next((g for g in self._groups if g.group_id == group_id), None)
        if target is None or target.matched_folder is None:
            return {"ok": False, "error": "Grupo no encontrado."}
        thm_list = self._scan_result.thm_files if self._scan_result else []
        res = delete_backed_up_from_source([target], thm_files=thm_list, clean_all_thm=False)
        if self._source_root and self._source_root.exists():
            self._scan_result = scan_media_source(
                self._source_root, ffprobe_path=self.config.ffprobe_path
            )
            self._rebuild_groups()
        return {
            "ok": True,
            "deleted_files": res.deleted_files,
            "deleted_thm_files": res.deleted_thm_files,
            "freed_label": format_bytes(res.freed_bytes),
            "errors": res.errors[:5],
            "scan": self._serialize_scan_state(),
        }

    def delete_all_backed_up(self) -> dict[str, Any]:
        matched_groups = [
            g for g in self._groups if g.matched_folder is not None and g.matched_folder.matched_files > 0
        ]
        if not matched_groups:
            return {"ok": False, "error": "No hay archivos verificados en Drive para borrar."}
        thm_list = self._scan_result.thm_files if self._scan_result else []
        res = delete_backed_up_from_source(matched_groups, thm_files=thm_list, clean_all_thm=True)
        if self._source_root and self._source_root.exists():
            self._scan_result = scan_media_source(
                self._source_root, ffprobe_path=self.config.ffprobe_path
            )
            self._rebuild_groups()
        return {
            "ok": True,
            "deleted_files": res.deleted_files,
            "deleted_thm_files": res.deleted_thm_files,
            "freed_label": format_bytes(res.freed_bytes),
            "errors": res.errors[:5],
            "scan": self._serialize_scan_state(),
        }

    # ------------------------------------------------------------------
    # Compresor de archivos y carpetas in-place (multi-selección)
    # ------------------------------------------------------------------
    def _inspect_compress_file(self, p: Path) -> dict[str, Any] | None:
        ext = p.suffix.lower()
        try:
            size_bytes = p.stat().st_size
        except OSError:
            return None

        if ext in IMAGE_EXTENSIONS:
            detail = "Foto"
            try:
                with Image.open(p) as img:
                    detail = f"Foto · {img.width}×{img.height} px"
            except Exception:
                pass
            return {
                "path": str(p),
                "name": p.name,
                "kind": "image",
                "detail": detail,
                "image_count": 1,
                "video_count": 0,
                "size_bytes": size_bytes,
                "size_label": format_bytes(size_bytes),
            }

        if ext in VIDEO_EXTENSIONS:
            return {
                "path": str(p),
                "name": p.name,
                "kind": "video",
                "detail": f"Vídeo · {ext.lstrip('.').upper()}",
                "image_count": 0,
                "video_count": 1,
                "size_bytes": size_bytes,
                "size_label": format_bytes(size_bytes),
            }
        return None

    def pick_compress_files(self, last_dir: str = "") -> dict[str, Any]:
        if self._window is None:
            return {"cancelled": True}
        import webview

        initial = last_dir if (last_dir and Path(last_dir).exists()) else (
            self.config.destination_root if Path(self.config.destination_root).exists() else str(Path.home())
        )
        result = self._window.create_file_dialog(
            webview.FileDialog.OPEN,
            directory=initial,
            allow_multiple=True,
            file_types=(
                "Fotos y vídeos (*.jpg;*.jpeg;*.png;*.webp;*.bmp;*.tif;*.tiff;*.mp4;*.mov;*.avi;*.mts;*.m4v;*.mkv;*.webm;*.3gp)",
                "Todos (*.*)",
            ),
        )
        if not result:
            return {"cancelled": True}

        items: list[dict[str, Any]] = []
        for raw in result:
            info = self._inspect_compress_file(Path(raw))
            if info is not None:
                items.append(info)
        return {"cancelled": False, "items": items}

    def pick_compress_folders(self, last_dir: str = "") -> dict[str, Any]:
        if self._window is None:
            return {"cancelled": True}
        import webview

        initial = last_dir if (last_dir and Path(last_dir).exists()) else (
            self.config.destination_root if Path(self.config.destination_root).exists() else str(Path.home())
        )
        result = self._window.create_file_dialog(
            webview.FileDialog.FOLDER,
            directory=initial,
            allow_multiple=True,
        )
        if not result:
            return {"cancelled": True}

        items: list[dict[str, Any]] = []
        for raw in result:
            p = Path(raw)
            if not p.is_dir():
                continue
            scan = scan_media_source(p, ffprobe_path=self.config.ffprobe_path, recursive=True)
            items.append(
                {
                    "path": str(p),
                    "name": p.name,
                    "kind": "folder",
                    "detail": f"{scan.image_count} fotos, {scan.video_count} vídeos",
                    "image_count": scan.image_count,
                    "video_count": scan.video_count,
                    "size_bytes": scan.total_size_bytes,
                    "size_label": format_bytes(scan.total_size_bytes),
                }
            )
        return {"cancelled": False, "items": items}

    def pick_compress_folder(self, last_dir: str = "") -> dict[str, Any]:
        res = self.pick_compress_folders(last_dir)
        if res.get("cancelled") or not res.get("items"):
            return {"cancelled": True}
        return {"cancelled": False, "folder": res["items"][0]}

    def start_compress_folders(
        self, target_paths: list[str], options: dict[str, Any]
    ) -> dict[str, Any]:
        if self._compress_running:
            return {"ok": False, "error": "Ya hay una compresión en curso."}
        targets = [Path(p) for p in target_paths if p and Path(p).exists()]
        if not targets:
            return {"ok": False, "error": "Selecciona al menos un archivo o carpeta válida."}

        settings = CompressionSettings(
            image_format=ImageOutputFormat(options.get("image_format", self.config.image_format)),
            jpeg_quality=max(30, min(100, int(options.get("jpeg_quality", self.config.jpeg_quality)))),
            webp_quality=self.config.webp_quality,
            video_format=VideoOutputFormat(options.get("video_format", self.config.video_format)),
            video_preset=VideoQualityPreset(options.get("video_preset", self.config.video_preset)),
            ffmpeg_path=self.config.ffmpeg_path,
            ffprobe_path=self.config.ffprobe_path,
        )

        # Construir cola por elemento seleccionado
        queue_items: list[dict[str, Any]] = []
        total_planned_files = 0
        for t in targets:
            if t.is_dir():
                sc = scan_media_source(t, ffprobe_path=self.config.ffprobe_path, recursive=True)
                count = len(sc.media_files)
                total_planned_files += count
                queue_items.append(
                    {
                        "key": str(t),
                        "title": t.name or str(t),
                        "kind": "folder",
                        "total": count,
                        "subtitle": f"{sc.image_count} fotos, {sc.video_count} vídeos",
                        "done": 0,
                    }
                )
            elif t.is_file():
                total_planned_files += 1
                kind = "image" if t.suffix.lower() in IMAGE_EXTENSIONS else "video"
                queue_items.append(
                    {
                        "key": str(t),
                        "title": t.name,
                        "kind": kind,
                        "total": 1,
                        "subtitle": "Foto" if kind == "image" else "Vídeo",
                        "done": 0,
                    }
                )

        self._compress_cancel.clear()
        self._compress_running = True

        def _on_outcome(outcome, item_key: str) -> None:
            if outcome.status == "ok":
                delta = outcome.original_bytes - outcome.output_bytes
                pct = (delta / outcome.original_bytes * 100.0) if outcome.original_bytes > 0 else 0.0
                pct_txt = f"-{pct:.0f}%" if pct >= 0 else f"+{abs(pct):.0f}%"
                self._emit(
                    "compress:entry",
                    {
                        "key": item_key,
                        "kind": "ok",
                        "left": f"OK: {outcome.source.name} → {pct_txt}",
                        "right": f"{format_bytes(outcome.original_bytes)} → {format_bytes(outcome.output_bytes)}",
                    },
                )
            else:
                self._emit(
                    "compress:entry",
                    {
                        "key": item_key,
                        "kind": "error",
                        "left": f"ERROR: {outcome.source.name} ({outcome.message})",
                        "right": "",
                    },
                )

        def _worker() -> None:
            try:
                summary = compress_folders_in_place(
                    targets,
                    settings,
                    ffprobe_path=self.config.ffprobe_path,
                    file_progress_cb=lambda idx, total, name, frac: self._emit(
                        "compress:progress",
                        {
                            "idx": idx,
                            "total": total,
                            "filename": name,
                            "percent": round((idx / max(1, total)) * 100, 1) if frac >= 1.0 else round((((idx - 1) + frac) / max(1, total)) * 100, 1),
                        },
                    ),
                    file_outcome_cb=_on_outcome,
                    cancel_check=self._compress_cancel.is_set,
                )
                self._emit("compress:done", {"summary": self._serialize_summary(summary)})
            finally:
                self._compress_running = False

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True, "queue": queue_items, "total_files": total_planned_files}

    def cancel_compress(self) -> bool:
        self._compress_cancel.set()
        return True

    # ------------------------------------------------------------------
    # Ajustes y tarea programada de Windows
    # ------------------------------------------------------------------
    def pick_credentials_file(self) -> dict[str, Any]:
        path = self._open_file_dialog(file_types=("JSON (*.json)", "Todos (*.*)"))
        if not path:
            return {"cancelled": True}
        return {"cancelled": False, "path": path}

    def save_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        prev_cutoff = self.config.cutoff_hour
        prev_dest = self.config.destination_root

        self.config.destination_root = str(payload.get("destination_root", self.config.destination_root)).strip()
        self.config.sd_volume_label = str(payload.get("sd_volume_label", self.config.sd_volume_label)).strip()
        self.config.cutoff_hour = max(0, min(12, int(payload.get("cutoff_hour", self.config.cutoff_hour))))
        self.config.clear_sd_after_transfer = bool(payload.get("clear_sd_after_transfer", self.config.clear_sd_after_transfer))
        self.config.skip_existing_files = bool(payload.get("skip_existing_files", self.config.skip_existing_files))

        self.config.auto_compress_on_import = bool(payload.get("auto_compress_on_import", self.config.auto_compress_on_import))
        self.config.image_format = str(payload.get("image_format", self.config.image_format))
        self.config.jpeg_quality = max(30, min(100, int(payload.get("jpeg_quality", self.config.jpeg_quality))))
        self.config.webp_quality = max(30, min(100, int(payload.get("webp_quality", self.config.webp_quality))))
        self.config.video_format = str(payload.get("video_format", self.config.video_format))
        self.config.video_preset = str(payload.get("video_preset", self.config.video_preset))
        self.config.ffmpeg_path = str(payload.get("ffmpeg_path", self.config.ffmpeg_path)).strip()

        self.config.start_with_windows = bool(payload.get("start_with_windows", self.config.start_with_windows))

        share_raw = payload.get("share", {})
        if isinstance(share_raw, dict):
            self.config.share.drive_root_marker = str(share_raw.get("drive_root_marker", self.config.share.drive_root_marker)).strip()
            self.config.share.credentials_file = str(share_raw.get("credentials_file", self.config.share.credentials_file)).strip()
            self.config.share.smtp_host = str(share_raw.get("smtp_host", self.config.share.smtp_host)).strip()
            self.config.share.smtp_port = int(share_raw.get("smtp_port", self.config.share.smtp_port) or 587)
            self.config.share.smtp_user = str(share_raw.get("smtp_user", self.config.share.smtp_user)).strip()
            self.config.share.smtp_password = str(share_raw.get("smtp_password", self.config.share.smtp_password))
            self.config.share.recipient_email = str(share_raw.get("recipient_email", self.config.share.recipient_email)).strip()

        save_config(self.config)
        set_windows_autostart(self.config.start_with_windows)

        if self.config.cutoff_hour != prev_cutoff or self.config.destination_root != prev_dest:
            self._rebuild_groups()

        return {
            "ok": True,
            "config": self._serialize_config(),
            "scan": self._serialize_scan_state(),
        }

    def install_sd_task(self) -> dict[str, Any]:
        ok, msg = register_sd_watcher_task()
        return {"ok": ok, "message": msg, "registered": is_sd_watcher_registered()}

    def remove_sd_task(self) -> dict[str, Any]:
        ok, msg = unregister_sd_watcher_task()
        return {"ok": ok, "message": msg, "registered": is_sd_watcher_registered()}

    # ------------------------------------------------------------------
    # Compartir carpeta en Google Drive (Fase 2)
    # ------------------------------------------------------------------
    def pick_share_folder(self, initial_dir: str = "") -> dict[str, Any]:
        folder = self._open_folder_dialog(initial_dir or self.config.destination_root)
        if not folder:
            return {"cancelled": True}
        return {"cancelled": False, "path": folder}

    def generate_drive_link(self, folder_path: str) -> dict[str, Any]:
        try:
            link = make_folder_public_and_get_link(Path(folder_path), self.config.share)
            return {
                "ok": True,
                "link": link,
                "message": build_share_message(Path(folder_path).name, link),
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def send_share_email(self, folder_path: str, link: str) -> dict[str, Any]:
        try:
            send_link_by_email(Path(folder_path).name, link, self.config.share)
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def open_whatsapp(self, folder_path: str, link: str) -> bool:
        open_whatsapp_share(Path(folder_path).name, link)
        return True
