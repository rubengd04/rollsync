"""Agrupación de medios por días, corte de madrugada, detección de duplicados y nombres."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from rollsync.config import FOLDER_SEPARATOR
from rollsync.models import (
    EventGroup,
    ExistingFolder,
    FolderMatch,
    MediaFile,
    PlannedFolder,
)
from rollsync.utils import sanitize_folder_name

_IGNORED_META_FILES = {"desktop.ini", "thumbs.db", ".ds_store"}

# Soporta:
#   "11-14"
#   "12-05 · Paellas diciembre"
#   "10-31 • Jawlin"
#   "08-18 a 08-24 . Viaje Italia"
#   "11-19 a 11-22 · Viajesito Parma"
#   "07-24 - Viaje"
_EXISTING_FOLDER_RE = re.compile(
    r"^(?P<m1>\d{1,2})-(?P<d1>\d{1,2})"
    r"(?:\s+a\s+(?P<m2>\d{1,2})-(?P<d2>\d{1,2}))?"
    r"(?:\s*[·•.\-—–]\s*(?P<name>.+))?$",
    re.IGNORECASE,
)


def compute_logical_date(captured_at: datetime, cutoff_hour: int = 6) -> date:
    """Calcula el día lógico aplicando el corte de madrugada.

    Si cutoff_hour=6, una foto tomada a las 02:30 del 1 de noviembre pertenece
    al día lógico 31 de octubre.
    """
    hour_limit = max(0, min(12, int(cutoff_hour)))
    if hour_limit > 0 and captured_at.hour < hour_limit:
        return (captured_at - timedelta(days=1)).date()
    return captured_at.date()


def group_media_by_day(files: list[MediaFile], cutoff_hour: int = 6) -> list[EventGroup]:
    """Agrupa una lista de MediaFile en EventGroup individuales por día lógico."""
    buckets: dict[date, list[MediaFile]] = defaultdict(list)
    for mf in files:
        logical_day = compute_logical_date(mf.captured_at, cutoff_hour=cutoff_hour)
        buckets[logical_day].append(mf)

    groups: list[EventGroup] = []
    for day in sorted(buckets.keys()):
        day_files = sorted(buckets[day], key=lambda m: (m.captured_at, m.name.lower()))
        groups.append(
            EventGroup(
                group_id=day.isoformat(),
                dates=[day],
                files=day_files,
                name="",
                included=True,
            )
        )
    return groups


def format_event_folder_name(
    dates: list[date],
    name: str = "",
    separator: str = FOLDER_SEPARATOR,
) -> str:
    """Formatea el nombre de carpeta según la convención unificada de RollSync.

    - Un día sin nombre: `MM-DD`
    - Un día con nombre: `MM-DD · Nombre`
    - Varios días sin nombre: `MM-DD a MM-DD`
    - Varios días con nombre: `MM-DD a MM-DD · Nombre`
    """
    if not dates:
        raise ValueError("Se necesita al menos una fecha para nombrar la carpeta.")

    unique_dates = sorted(set(dates))
    start = unique_dates[0]
    end = unique_dates[-1]

    if start == end:
        date_part = f"{start.month:02d}-{start.day:02d}"
    else:
        date_part = f"{start.month:02d}-{start.day:02d} a {end.month:02d}-{end.day:02d}"

    clean_name = sanitize_folder_name(name)
    if clean_name:
        return f"{date_part}{separator}{clean_name}"
    return date_part


def merge_groups(groups: list[EventGroup], group_ids: list[str], name: str = "") -> list[EventGroup]:
    """Fusiona los grupos indicados en un único EventGroup multi-día."""
    target_set = set(group_ids)
    to_merge = [g for g in groups if g.group_id in target_set]
    if len(to_merge) < 2:
        return list(groups)

    remaining = [g for g in groups if g.group_id not in target_set]

    all_dates: list[date] = []
    all_files: list[MediaFile] = []
    existing_names: list[str] = []

    for g in to_merge:
        all_dates.extend(g.dates)
        all_files.extend(g.files)
        if g.name.strip():
            existing_names.append(g.name.strip())

    unique_dates = sorted(set(all_dates))
    all_files.sort(key=lambda m: (m.captured_at, m.name.lower()))
    merged_name = name.strip() or (existing_names[0] if existing_names else "")
    merged_id = f"{unique_dates[0].isoformat()}__{unique_dates[-1].isoformat()}"

    merged = EventGroup(
        group_id=merged_id,
        dates=unique_dates,
        files=all_files,
        name=merged_name,
        included=any(g.included for g in to_merge),
    )
    remaining.append(merged)
    remaining.sort(key=lambda g: g.start_date)
    return remaining


def split_group(
    groups: list[EventGroup],
    group_id: str,
    cutoff_hour: int = 6,
) -> list[EventGroup]:
    """Desagrupa un EventGroup multi-día en sus días individuales."""
    result: list[EventGroup] = []
    for g in groups:
        if g.group_id == group_id and g.is_multi_day:
            result.extend(group_media_by_day(g.files, cutoff_hour=cutoff_hour))
        else:
            result.append(g)
    result.sort(key=lambda g: g.start_date)
    return result


def parse_existing_folder_name(
    folder_name: str,
    year: int,
    path: Path | None = None,
    file_stems: set[str] | None = None,
) -> ExistingFolder | None:
    """Parsea el nombre de una carpeta de evento en Drive (`MM-DD`, `MM-DD · Nombre`, rangos)."""
    match = _EXISTING_FOLDER_RE.match(folder_name.strip())
    if not match:
        return None

    try:
        m1, d1 = int(match.group("m1")), int(match.group("d1"))
        start = date(year, m1, d1)
        if match.group("m2") and match.group("d2"):
            m2, d2 = int(match.group("m2")), int(match.group("d2"))
            end = date(year, m2, d2)
            if end < start:
                # Cruce de año (ej. 12-30 a 01-02)
                end = date(year + 1, m2, d2)
        else:
            end = start
    except ValueError:
        return None

    raw_name = (match.group("name") or "").strip()
    return ExistingFolder(
        path=path or Path(folder_name),
        folder_name=folder_name,
        year=year,
        start_date=start,
        end_date=end,
        event_name=raw_name,
        file_stems=file_stems if file_stems is not None else set(),
    )


def index_existing_folders(destination_root: Path | str, year: int) -> list[ExistingFolder]:
    """Indexa las carpetas ya existentes dentro de `<destination_root>/<year>`."""
    year_dir = Path(destination_root) / str(year)
    if not year_dir.is_dir():
        return []

    folders: list[ExistingFolder] = []
    try:
        entries = sorted(year_dir.iterdir(), key=lambda p: p.name.casefold())
    except OSError:
        return []

    for entry in entries:
        if not entry.is_dir():
            continue
        stems: set[str] = set()
        try:
            for item in entry.iterdir():
                if item.is_file() and item.name.casefold() not in _IGNORED_META_FILES:
                    stems.add(item.stem.casefold())
        except OSError:
            pass

        parsed = parse_existing_folder_name(entry.name, year, path=entry, file_stems=stems)
        if parsed is not None:
            folders.append(parsed)

    return folders


def _count_matching_files(files: list[MediaFile], folder: ExistingFolder) -> int:
    if not folder.file_stems:
        return 0
    return sum(1 for mf in files if mf.path.stem.casefold() in folder.file_stems)


def match_existing_folder(
    group: EventGroup,
    existing_folders: list[ExistingFolder],
) -> FolderMatch | None:
    """Encuentra la mejor carpeta ya existente para un EventGroup.

    Prioriza:
    1. Coincidencia real de archivos (por nombre base / stem) dentro de la carpeta.
    2. Coincidencia por rango multi-día que contenga las fechas del grupo.
    3. Coincidencia exacta de día (prefiriendo carpetas con nombre / archivos sobre vacías).
    """
    if not existing_folders:
        return None

    group_dates = set(group.dates)
    total_files = len(group.files)
    candidates: list[tuple[tuple[int, int, int, int, int], FolderMatch]] = []

    for ef in existing_folders:
        overlap = _count_matching_files(group.files, ef)
        date_hits = sum(1 for d in group_dates if ef.covers_date(d))

        if overlap == 0 and date_hits == 0:
            continue

        if overlap > 0:
            reason = "files"
        elif ef.is_multi_day:
            reason = "range"
        else:
            reason = "date"

        score = (
            1 if overlap > 0 else 0,
            overlap,
            1 if ef.file_count > 0 else 0,
            1 if (ef.is_multi_day or ef.event_name) else 0,
            date_hits * 100 + ef.file_count,
        )
        candidates.append(
            (
                score,
                FolderMatch(
                    existing=ef,
                    matched_files=overlap,
                    total_files=total_files,
                    reason=reason,
                ),
            )
        )

    if not candidates:
        return None

    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def reconcile_groups_with_existing(
    groups: list[EventGroup],
    destination_root: Path | str,
    *,
    auto_merge_same_folder: bool = True,
    auto_uncheck_complete: bool = True,
) -> list[EventGroup]:
    """Asocia cada EventGroup con su carpeta existente en Drive (si existe).

    - Agrupa automáticamente días de la SD que ya pertenecen a una misma carpeta
      existente en Drive (por ejemplo, `11-20` y `11-21` dentro de `11-19 a 11-22 · Viajesito Parma`).
    - Prefija el nombre con el nombre existente del evento en Drive.
    - Desmarca por defecto los grupos cuyos archivos ya están 100% copiados en Drive.
    """
    if not groups:
        return []

    by_year: dict[int, list[ExistingFolder]] = {}
    for yr in {g.year for g in groups}:
        by_year[yr] = index_existing_folders(destination_root, yr)

    # Primera pasada: emparejar cada grupo individual con su mejor carpeta
    for g in groups:
        existing_list = by_year.get(g.year, [])
        g.matched_folder = match_existing_folder(g, existing_list)

    if auto_merge_same_folder:
        buckets: dict[Path, list[EventGroup]] = defaultdict(list)
        unmatched: list[EventGroup] = []
        for g in groups:
            if g.matched_folder is not None:
                buckets[g.matched_folder.existing.path].append(g)
            else:
                unmatched.append(g)

        merged_results: list[EventGroup] = list(unmatched)
        for existing_path, bucket in buckets.items():
            ef = bucket[0].matched_folder.existing  # type: ignore[union-attr]
            if len(bucket) == 1:
                g = bucket[0]
                if not g.name and ef.event_name:
                    g.name = ef.event_name
                merged_results.append(g)
            else:
                all_dates: list[date] = []
                all_files: list[MediaFile] = []
                for g in bucket:
                    all_dates.extend(g.dates)
                    all_files.extend(g.files)
                unique_dates = sorted(set(all_dates))
                all_files.sort(key=lambda m: (m.captured_at, m.name.lower()))
                overlap = _count_matching_files(all_files, ef)
                reason = "files" if overlap > 0 else ("range" if ef.is_multi_day else "date")
                merged = EventGroup(
                    group_id=f"{unique_dates[0].isoformat()}__{unique_dates[-1].isoformat()}",
                    dates=unique_dates,
                    files=all_files,
                    name=ef.event_name,
                    included=True,
                    matched_folder=FolderMatch(
                        existing=ef,
                        matched_files=overlap,
                        total_files=len(all_files),
                        reason=reason,
                    ),
                )
                merged_results.append(merged)

        merged_results.sort(key=lambda g: g.start_date)
        groups = merged_results
    else:
        for g in groups:
            if g.matched_folder is not None and not g.name and g.matched_folder.existing.event_name:
                g.name = g.matched_folder.existing.event_name

    if auto_uncheck_complete:
        for g in groups:
            if g.matched_folder is not None and g.matched_folder.is_complete:
                g.included = False

    return groups


def build_transfer_plan(
    groups: list[EventGroup],
    destination_root: Path | str,
    separator: str = FOLDER_SEPARATOR,
) -> list[PlannedFolder]:
    """Genera el plan de carpetas destino `<base>/<YYYY>/<folder_name>`.

    Si el grupo coincide con una carpeta ya existente en Drive y el usuario no
    cambió su nombre respecto al de la carpeta existente, reutiliza la ruta exacta
    (evitando crear carpetas duplicadas con o sin nombre/separadores distintos).
    """
    dest_root = Path(destination_root)
    planned: list[PlannedFolder] = []

    for g in groups:
        if not g.included or not g.files:
            continue

        match = g.matched_folder
        if match is not None and g.name.strip() == match.existing.event_name:
            target_dir = match.existing.path
            folder_name = match.existing.folder_name
            already_exists = target_dir.exists()
        else:
            folder_name = format_event_folder_name(g.dates, g.name, separator=separator)
            target_dir = dest_root / str(g.year) / folder_name
            already_exists = target_dir.exists()

        planned.append(
            PlannedFolder(
                group=g,
                folder_name=folder_name,
                target_dir=target_dir,
                already_exists=already_exists,
            )
        )

    return planned
