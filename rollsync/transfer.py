"""Pipeline de transferencia verificada y vaciado seguro de la tarjeta SD."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from rollsync.media_processor import get_target_filename, process_image, process_video
from rollsync.models import (
    CompressionSettings,
    FileTransferOutcome,
    MediaType,
    PlannedFolder,
    TransferSummary,
)


def resolve_collision_path(target_dir: Path, filename: str) -> Path:
    """Devuelve una ruta sin sobrescribir un archivo existente."""
    candidate = target_dir / filename
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    counter = 1
    while True:
        alt = target_dir / f"{stem}_{counter}{suffix}"
        if not alt.exists():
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
    log_cb: Callable[[str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> TransferSummary:
    """Ejecuta el plan de transferencia verificando antes de limpiar la SD.

    Solo borra archivos origen si la transferencia termina sin errores y sin cancelación.
    Nunca toca carpetas de sistema ni `AVF_INFO`.
    """
    summary = TransferSummary()
    all_items = [(pf, mf) for pf in plan for mf in pf.group.files]
    total_files = len(all_items)
    processed_sources: list[Path] = []
    created_dirs_set: set[Path] = set()
    existing_stems_cache: dict[Path, set[str]] = {}

    for idx, (pf, mf) in enumerate(all_items, start=1):
        if cancel_check and cancel_check():
            summary.cancelled = True
            if log_cb:
                log_cb("Transferencia cancelada por el usuario.")
            break

        pf.target_dir.mkdir(parents=True, exist_ok=True)
        if pf.target_dir not in created_dirs_set:
            created_dirs_set.add(pf.target_dir)
            summary.created_folders.append(pf.target_dir)

        out_name = get_target_filename(mf, settings)
        dest_path = pf.target_dir / out_name

        if pf.target_dir not in existing_stems_cache:
            try:
                existing_stems_cache[pf.target_dir] = {
                    p.stem.casefold() for p in pf.target_dir.iterdir() if p.is_file()
                }
            except OSError:
                existing_stems_cache[pf.target_dir] = set()

        already_in_dest = dest_path.exists() or (
            skip_existing and mf.path.stem.casefold() in existing_stems_cache[pf.target_dir]
        )

        if already_in_dest:
            if skip_existing:
                summary.outcomes.append(
                    FileTransferOutcome(
                        source=mf.path,
                        destination=dest_path,
                        original_bytes=mf.size_bytes,
                        output_bytes=0,
                        status="skipped",
                        message="Ya existe en destino",
                    )
                )
                if log_cb:
                    log_cb(f"Omitido (ya existe): {pf.folder_name}/{out_name}")
                if file_progress_cb:
                    file_progress_cb(idx, total_files, mf.name, 1.0)
                continue
            dest_path = resolve_collision_path(pf.target_dir, out_name)

        if file_progress_cb:
            file_progress_cb(idx, total_files, mf.name, 0.0)

        try:
            if mf.media_type == MediaType.IMAGE:
                orig_b, out_b = process_image(
                    mf.path,
                    dest_path,
                    settings,
                    captured_at=mf.captured_at,
                )
            else:
                def _on_vid_progress(fraction: float, _i=idx, _n=mf.name) -> None:
                    if file_progress_cb:
                        file_progress_cb(_i, total_files, _n, fraction)

                orig_b, out_b = process_video(
                    mf.path,
                    dest_path,
                    settings,
                    captured_at=mf.captured_at,
                    progress_cb=_on_vid_progress,
                    cancel_check=cancel_check,
                )

            if not _verify_output(dest_path):
                raise RuntimeError("El archivo de salida no pasó la verificación de tamaño.")

            summary.outcomes.append(
                FileTransferOutcome(
                    source=mf.path,
                    destination=dest_path,
                    original_bytes=orig_b,
                    output_bytes=out_b,
                    status="ok",
                )
            )
            processed_sources.append(mf.path)
            existing_stems_cache[pf.target_dir].add(dest_path.stem.casefold())
            if log_cb:
                ratio = ((orig_b - out_b) / orig_b * 100.0) if orig_b > 0 else 0.0
                log_cb(f"OK: {mf.name} -> {pf.folder_name}/{dest_path.name} ({ratio:+.0f}%)")
            if file_progress_cb:
                file_progress_cb(idx, total_files, mf.name, 1.0)

        except InterruptedError:
            summary.cancelled = True
            if log_cb:
                log_cb(f"Cancelado durante {mf.name}")
            break
        except Exception as exc:
            err_msg = f"Error con {mf.name}: {exc}"
            summary.errors.append(err_msg)
            summary.outcomes.append(
                FileTransferOutcome(
                    source=mf.path,
                    destination=None,
                    original_bytes=mf.size_bytes,
                    output_bytes=0,
                    status="error",
                    message=str(exc),
                )
            )
            if log_cb:
                log_cb(err_msg)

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
