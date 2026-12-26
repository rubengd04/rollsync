"""Tests unitarios para rollsync.organizer."""

from datetime import date, datetime
from pathlib import Path

from rollsync.models import MediaFile, MediaType
from rollsync.organizer import (
    build_transfer_plan,
    compute_logical_date,
    format_event_folder_name,
    group_media_by_day,
    merge_groups,
    split_group,
)
from rollsync.utils import sanitize_folder_name


def _make_media(name: str, dt: datetime, media_type: MediaType = MediaType.IMAGE) -> MediaFile:
    return MediaFile(
        path=Path(f"D:/DCIM/101MSDCF/{name}"),
        media_type=media_type,
        size_bytes=1024,
        captured_at=dt,
        extension=".jpg" if media_type == MediaType.IMAGE else ".mp4",
    )


def test_compute_logical_date_late_night_cutoff():
    # Noche de fiesta: 01/11 a las 00:09 con corte a las 06:00 -> pertenece al 31/10
    assert compute_logical_date(datetime(2026, 11, 1, 0, 9), cutoff_hour=6) == date(2026, 10, 31)
    assert compute_logical_date(datetime(2026, 11, 1, 5, 59), cutoff_hour=6) == date(2026, 10, 31)
    assert compute_logical_date(datetime(2026, 11, 1, 6, 0), cutoff_hour=6) == date(2026, 11, 1)
    # Con corte desactivado (0)
    assert compute_logical_date(datetime(2026, 11, 1, 0, 9), cutoff_hour=0) == date(2026, 11, 1)


def test_compute_logical_date_year_boundary():
    # Nochevieja: 01/01/2027 03:00 -> 31/12/2026
    assert compute_logical_date(datetime(2027, 1, 1, 3, 0), cutoff_hour=6) == date(2026, 12, 31)


def test_group_merge_and_split_events():
    files = [
        _make_media("DSC1.JPG", datetime(2026, 10, 31, 23, 27)),
        _make_media("DSC2.JPG", datetime(2026, 11, 1, 0, 9)),
        _make_media("DSC3.JPG", datetime(2026, 11, 20, 14, 0)),
        _make_media("DSC4.JPG", datetime(2026, 11, 21, 11, 0)),
    ]

    groups = group_media_by_day(files, cutoff_hour=6)
    assert len(groups) == 3
    assert groups[0].start_date == date(2026, 10, 31)
    assert len(groups[0].files) == 2

    # Fusionar viaje de Parma (20 y 21 nov)
    merged = merge_groups(groups, [groups[1].group_id, groups[2].group_id], name="Viajesito Parma")
    assert len(merged) == 2
    assert merged[1].is_multi_day
    assert format_event_folder_name(merged[1].dates, merged[1].name) == "11-20 a 11-21 · Viajesito Parma"

    # Desagrupar de nuevo
    unmerged = split_group(merged, merged[1].group_id, cutoff_hour=6)
    assert len(unmerged) == 3


def test_format_event_folder_name_conventions():
    assert format_event_folder_name([date(2026, 11, 14)]) == "11-14"
    assert format_event_folder_name([date(2026, 12, 5)], "Paellas diciembre") == "12-05 · Paellas diciembre"
    assert format_event_folder_name([date(2026, 11, 19), date(2026, 11, 22)], "Viajesito Parma") == "11-19 a 11-22 · Viajesito Parma"
    assert format_event_folder_name([date(2026, 11, 19), date(2026, 11, 22)]) == "11-19 a 11-22"


def test_sanitize_folder_name():
    assert sanitize_folder_name('Viaje: Italia/2026? * ') == "Viaje Italia 2026"
    assert sanitize_folder_name("CON") == "_CON"
    assert sanitize_folder_name("   ...  ") == ""


def test_build_transfer_plan(tmp_path: Path):
    files = [_make_media("DSC1.JPG", datetime(2026, 12, 5, 13, 0))]
    groups = group_media_by_day(files, cutoff_hour=6)
    groups[0].name = "Paellas diciembre"

    existing_dir = tmp_path / "2026" / "12-05 · Paellas diciembre"
    existing_dir.mkdir(parents=True)

    plan = build_transfer_plan(groups, tmp_path)
    assert len(plan) == 1
    assert plan[0].target_dir == existing_dir
    assert plan[0].already_exists is True
