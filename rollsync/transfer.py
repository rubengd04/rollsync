"""Pipeline de transferencia verificada, compresión paralela y vaciado seguro de la SD."""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from rollsync.media_processor import get_target_filename, process_image, process_video
from rollsync.models import (
    CleanupResult,
    CompressionSettings,
    EventGroup,
    FileTransferOutcome,
    MediaFile,
    MediaType,
    PlannedFolder,
    TransferSummary,
)
from rollsync.scanner import (
    IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    extract_image_capture_date,
    extract_video_capture_date,
    scan_media_source,
)
from rollsync.utils import default_worker_counts


def resolve_collision_path(
    target_dir: Path,
    filename: str,
    reserved: set[Path] | None = None,
) -> Path:
    """Devuelve una ruta sin sobrescribir un archivo existente ni colisionar entre hilos."""
    candidate = target_dir / filename
    if not candidate.exists() and (reserved is None or candidate not in reserved):
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    counter = 1
    while True:
        alt = target_dir / f"{stem}_{counter}{suffix}"
        if not alt.exists() and (reserved is None or alt not in reserved):
            return alt
        counter += 1


def _verify_output(path: Path) -> bool:
    """Comprobación básica de integridad del archivo generado en destino."""
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def execute_transfer_plan(
    plan: list[PlannedFolder],
    settings: CompressionSettings,
    *,
    clear_source: bool = True,
    thm_files_to_clean: list[Path] | None = None,
    skip_existing: bool = True,
    file_progress_cb: Callable[[int, int, str, float], None] | None = None,
    file_outcome_cb: Callable[[FileTransferOutcome, str], None] | None = None,
    log_cb: Callable[[str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    max_workers: int | None = None,
) -> TransferSummary:
    """Ejecuta el plan de transferencia en paralelo verificando antes de limpiar la SD.

    - Fotos en paralelo (hasta `image_workers` hilos).
    - Vídeos en paralelo controlado (hasta `video_workers` FFmpeg simultáneos).
    - Solo borra archivos origen si la transferencia termina sin errores y sin cancelación.
    - Nunca toca carpetas de sistema ni `AVF_INFO`.
    """
    summary = TransferSummary()
    all_items = [(pf, mf) for pf in plan for mf in pf.group.files]
    total_files = len(all_items)
    if total_files == 0:
        return summary

    if cancel_check and cancel_check():
        summary.cancelled = True
        if log_cb:
            log_cb("Transferencia cancelada por el usuario.")
        return summary

    # Preparar directorios y caché de nombres existentes antes de lanzar hilos
    created_dirs_set: set[Path] = set()
    existing_stems_cache: dict[Path, set[str]] = {}
    for pf in plan:
        pf.target_dir.mkdir(parents=True, exist_ok=True)
        if pf.target_dir not in created_dirs_set:
            created_dirs_set.add(pf.target_dir)
            summary.created_folders.append(pf.target_dir)
        if pf.target_dir not in existing_stems_cache:
            try:
                existing_stems_cache[pf.target_dir] = {
                    p.stem.casefold() for p in pf.target_dir.iterdir() if p.is_file()
                }
            except OSError:
                existing_stems_cache[pf.target_dir] = set()

    image_workers, video_workers = default_worker_counts()
    pool_size = max(1, max_workers if max_workers is not None else image_workers)
    video_sem = threading.Semaphore(max(1, video_workers))
    video_threads = max(2, (os.cpu_count() or 4) // max(1, video_workers))

    lock = threading.Lock()
    reserved_paths: set[Path] = set()
    processed_sources: list[Path] = []
    completed = 0

    def _run_one(pf: PlannedFolder, mf: MediaFile) -> None:
        nonlocal completed
        if cancel_check and cancel_check():
            with lock:
                summary.cancelled = True
            return

        out_name = get_target_filename(mf, settings)
        with lock:
            dest_path = pf.target_dir / out_name
            stems = existing_stems_cache[pf.target_dir]
            already_in_dest = (
                dest_path.exists()
                or dest_path in reserved_paths
                or (skip_existing and mf.path.stem.casefold() in stems)
            )
            if already_in_dest:
                if skip_existing:
                    completed += 1
                    cur = completed
                    outcome = FileTransferOutcome(
                        source=mf.path,
                        destination=dest_path,
                        original_bytes=mf.size_bytes,
                        output_bytes=0,
                        status="skipped",
                        message="Ya existe en destino",
                    )
                    summary.outcomes.append(outcome)
                    if file_outcome_cb:
                        file_outcome_cb(outcome, pf.group.group_id)
                    if log_cb:
                        log_cb(f"Omitido (ya existe): {pf.folder_name}/{out_name}")
                    if file_progress_cb:
                        file_progress_cb(cur, total_files, mf.name, 1.0)
                    return
                dest_path = resolve_collision_path(pf.target_dir, out_name, reserved=reserved_paths)
            reserved_paths.add(dest_path)
            stems.add(dest_path.stem.casefold())

        try:
            if mf.media_type == MediaType.IMAGE:
                orig_b, out_b = process_image(
                    mf.path,
                    dest_path,
                    settings,
                    captured_at=mf.captured_at,
                )
            else:
                with video_sem:
                    if cancel_check and cancel_check():
                        raise InterruptedError("Procesamiento cancelado por el usuario.")
                    orig_b, out_b = process_video(
                        mf.path,
                        dest_path,
                        settings,
                        captured_at=mf.captured_at,
                        cancel_check=cancel_check,
                        video_threads=video_threads,
                    )

            if not _verify_output(dest_path):
                raise RuntimeError("El archivo de salida no pasó la verificación de tamaño.")

            with lock:
                completed += 1
                cur = completed
                outcome = FileTransferOutcome(
                    source=mf.path,
                    destination=dest_path,
                    original_bytes=orig_b,
                    output_bytes=out_b,
                    status="ok",
                )
                summary.outcomes.append(outcome)
                processed_sources.append(mf.path)
                if file_outcome_cb:
                    file_outcome_cb(outcome, pf.group.group_id)
                if log_cb:
                    ratio = ((orig_b - out_b) / orig_b * 100.0) if orig_b > 0 else 0.0
                    log_cb(f"OK: {mf.name} -> {pf.folder_name}/{dest_path.name} ({ratio:+.0f}%)")
                if file_progress_cb:
                    file_progress_cb(cur, total_files, mf.name, 1.0)

        except InterruptedError:
            with lock:
                summary.cancelled = True
                if log_cb:
                    log_cb(f"Cancelado durante {mf.name}")
        except Exception as exc:
            err_msg = f"Error con {mf.name}: {exc}"
            with lock:
                completed += 1
                cur = completed
                summary.errors.append(err_msg)
                outcome = FileTransferOutcome(
                    source=mf.path,
                    destination=None,
                    original_bytes=mf.size_bytes,
                    output_bytes=0,
                    status="error",
                    message=str(exc),
                )
                summary.outcomes.append(outcome)
                if file_outcome_cb:
                    file_outcome_cb(outcome, pf.group.group_id)
                if log_cb:
                    log_cb(err_msg)
                if file_progress_cb:
                    file_progress_cb(cur, total_files, mf.name, 1.0)

    if pool_size == 1 or total_files == 1:
        for pf, mf in all_items:
            _run_one(pf, mf)
            if summary.cancelled:
                break
    else:
        with ThreadPoolExecutor(max_workers=pool_size) as pool:
            futures = [pool.submit(_run_one, pf, mf) for pf, mf in all_items]
            for fut in as_completed(futures):
                fut.result()

    # Vaciado seguro: solo si no hubo cancelación ni errores
    if clear_source and not summary.cancelled and summary.error_count == 0:
        for src in processed_sources:
            try:
                if src.is_file():
                    src.unlink()
                    summary.cleaned_source_files += 1
            except OSError as exc:
                summary.errors.append(f"No se pudo borrar {src}: {exc}")

        for thm in (thm_files_to_clean or []):
            try:
                if thm.is_file() and thm.suffix.lower() == ".thm":
                    thm.unlink()
                    summary.cleaned_thm_files += 1
            except OSError as exc:
                summary.errors.append(f"No se pudo borrar miniatura {thm}: {exc}")

        if log_cb:
            log_cb(
                f"SD limpiada de forma segura: {summary.cleaned_source_files} archivos "
                f"y {summary.cleaned_thm_files} miniaturas .THM eliminados."
            )

    return summary


def delete_backed_up_from_source(
    groups: list[EventGroup],
    *,
    thm_files: list[Path] | None = None,
    clean_all_thm: bool = False,
) -> CleanupResult:
    """Elimina de la SD únicamente los archivos ya verificados en su carpeta de Drive."""
    result = CleanupResult()
    deleted_stems: set[str] = set()

    for group in groups:
        match = group.matched_folder
        if match is None:
            continue

        dest_dir = match.existing.path
        if not dest_dir.is_dir():
            result.errors.append(f"La carpeta de Drive no existe o no es accesible: {dest_dir}")
            continue

        verified_stems: set[str] = set()
        try:
            for item in dest_dir.iterdir():
                if item.is_file() and item.stat().st_size > 0:
                    verified_stems.add(item.stem.casefold())
        except OSError as exc:
            result.errors.append(f"No se pudo leer {dest_dir}: {exc}")
            continue

        for mf in group.files:
            stem_key = mf.path.stem.casefold()
            if stem_key not in verified_stems:
                result.skipped_files += 1
                continue

            try:
                if mf.path.is_file():
                    file_size = mf.path.stat().st_size
                    mf.path.unlink()
                    result.deleted_files += 1
                    result.freed_bytes += file_size
                    deleted_stems.add(stem_key)
            except OSError as exc:
                result.errors.append(f"No se pudo borrar {mf.path.name}: {exc}")

    for thm in (thm_files or []):
        if thm.suffix.lower() != ".thm" or not thm.is_file():
            continue
        if clean_all_thm or thm.stem.casefold() in deleted_stems:
            try:
                thm_size = thm.stat().st_size
                thm.unlink()
                result.deleted_thm_files += 1
                result.freed_bytes += thm_size
            except OSError as exc:
                result.errors.append(f"No se pudo borrar {thm.name}: {exc}")

    return result


def compress_folders_in_place(
    folders: list[Path],
    settings: CompressionSettings,
    *,
    ffprobe_path: str = "",
    file_progress_cb: Callable[[int, int, str, float], None] | None = None,
    file_outcome_cb: Callable[[FileTransferOutcome, str], None] | None = None,
    log_cb: Callable[[str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    max_workers: int | None = None,
) -> TransferSummary:
    """Comprime y convierte en paralelo archivos sueltos y/o carpetas dentro de su misma ubicación."""
    summary = TransferSummary()
    all_items: list[tuple[MediaFile, str]] = []
    seen_paths: set[Path] = set()

    for target in folders:
        if target.is_dir():
            scan = scan_media_source(target, ffprobe_path=ffprobe_path, recursive=True)
            for err in scan.errors:
                summary.errors.append(err)
            for mf in scan.media_files:
                resolved = mf.path.resolve()
                if resolved not in seen_paths:
                    seen_paths.add(resolved)
                    all_items.append((mf, str(target)))
        elif target.is_file():
            resolved = target.resolve()
            if resolved in seen_paths:
                continue
            ext = target.suffix.lower()
            if ext in IMAGE_EXTENSIONS:
                media_type = MediaType.IMAGE
                captured_at, src = extract_image_capture_date(target)
            elif ext in VIDEO_EXTENSIONS:
                media_type = MediaType.VIDEO
                captured_at, src = extract_video_capture_date(target, ffprobe_path=ffprobe_path)
            else:
                summary.errors.append(f"Formato no compatible: {target.name}")
                continue
            seen_paths.add(resolved)
            mf = MediaFile(
                path=target,
                media_type=media_type,
                size_bytes=target.stat().st_size,
                captured_at=captured_at,
                extension=ext,
                date_source=src,
            )
            all_items.append((mf, str(target)))
        else:
            summary.errors.append(f"Ruta no encontrada: {target}")

    total_files = len(all_items)
    if total_files == 0:
        if log_cb:
            log_cb("No se encontraron fotos ni vídeos compatibles en la selección.")
        return summary

    if cancel_check and cancel_check():
        summary.cancelled = True
        return summary

    image_workers, video_workers = default_worker_counts()
    pool_size = max(1, max_workers if max_workers is not None else image_workers)
    video_sem = threading.Semaphore(max(1, video_workers))
    video_threads = max(2, (os.cpu_count() or 4) // max(1, video_workers))

    lock = threading.Lock()
    completed = 0

    def _compress_one(mf: MediaFile, item_key: str) -> None:
        nonlocal completed
        if cancel_check and cancel_check():
            with lock:
                summary.cancelled = True
            return

        out_name = get_target_filename(mf, settings)
        dest_path = mf.path.parent / out_name
        same_target = dest_path.resolve() == mf.path.resolve() or (
            dest_path.name.casefold() == mf.path.name.casefold()
        )

        try:
            if mf.media_type == MediaType.IMAGE:
                orig_b, out_b = process_image(
                    mf.path,
                    dest_path,
                    settings,
                    captured_at=mf.captured_at,
                )
            else:
                with video_sem:
                    if cancel_check and cancel_check():
                        raise InterruptedError("Procesamiento cancelado por el usuario.")
                    orig_b, out_b = process_video(
                        mf.path,
                        dest_path,
                        settings,
                        captured_at=mf.captured_at,
                        cancel_check=cancel_check,
                        video_threads=video_threads,
                    )

            if not _verify_output(dest_path):
                raise RuntimeError("El archivo comprimido no pasó la verificación de tamaño.")

            if not same_target and mf.path.exists():
                try:
                    mf.path.unlink()
                except OSError as exc:
                    with lock:
                        summary.errors.append(f"No se pudo eliminar original {mf.path.name}: {exc}")

            with lock:
                completed += 1
                cur = completed
                outcome = FileTransferOutcome(
                    source=mf.path,
                    destination=dest_path,
                    original_bytes=orig_b,
                    output_bytes=out_b,
                    status="ok",
                )
                summary.outcomes.append(outcome)
                if file_outcome_cb:
                    file_outcome_cb(outcome, item_key)
                if log_cb:
                    ratio = ((orig_b - out_b) / orig_b * 100.0) if orig_b > 0 else 0.0
                    log_cb(f"OK: {mf.path.parent.name}\\{dest_path.name} ({ratio:+.0f}%)")
                if file_progress_cb:
                    file_progress_cb(cur, total_files, mf.name, 1.0)

        except InterruptedError:
            with lock:
                summary.cancelled = True
                if log_cb:
                    log_cb(f"Cancelado durante {mf.name}")
        except Exception as exc:
            err_msg = f"Error con {mf.name}: {exc}"
            with lock:
                completed += 1
                cur = completed
                summary.errors.append(err_msg)
                outcome = FileTransferOutcome(
                    source=mf.path,
                    destination=None,
                    original_bytes=mf.size_bytes,
                    output_bytes=0,
                    status="error",
                    message=str(exc),
                )
                summary.outcomes.append(outcome)
                if file_outcome_cb:
                    file_outcome_cb(outcome, item_key)
                if log_cb:
                    log_cb(err_msg)
                if file_progress_cb:
                    file_progress_cb(cur, total_files, mf.name, 1.0)

    if pool_size == 1 or total_files == 1:
        for mf, item_key in all_items:
            _compress_one(mf, item_key)
            if summary.cancelled:
                break
    else:
        with ThreadPoolExecutor(max_workers=pool_size) as pool:
            futures = [pool.submit(_compress_one, mf, item_key) for mf, item_key in all_items]
            for fut in as_completed(futures):
                fut.result()

    return summary
