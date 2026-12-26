"""Agrupación de medios por días, corte de madrugada y reglas de nombres."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from rollsync.config import FOLDER_SEPARATOR
from rollsync.models import EventGroup, MediaFile, PlannedFolder
from rollsync.utils import sanitize_folder_name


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


def build_transfer_plan(
    groups: list[EventGroup],
    destination_root: Path | str,
    separator: str = FOLDER_SEPARATOR,
) -> list[PlannedFolder]:
    """Genera el plan de carpetas destino `<base>/<YYYY>/<folder_name>`."""
    dest_root = Path(destination_root)
    planned: list[PlannedFolder] = []

    for g in groups:
        if not g.included or not g.files:
            continue
        folder_name = format_event_folder_name(g.dates, g.name, separator=separator)
        target_dir = dest_root / str(g.year) / folder_name
        planned.append(
            PlannedFolder(
                group=g,
                folder_name=folder_name,
                target_dir=target_dir,
                already_exists=target_dir.exists(),
            )
        )

    return planned
