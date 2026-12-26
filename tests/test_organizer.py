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
    parse_existing_folder_name,
    reconcile_groups_with_existing,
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


def test_parse_existing_folder_name_variants():
    plain = parse_existing_folder_name("11-14", 2026)
    assert plain is not None
    assert plain.start_date == date(2026, 11, 14)
    assert plain.end_date == date(2026, 11, 14)
    assert plain.event_name == ""

    named_dot = parse_existing_folder_name("12-05 · Paellas diciembre", 2026)
    assert named_dot is not None
    assert named_dot.event_name == "Paellas diciembre"

    named_bullet = parse_existing_folder_name("10-31 • Jawlin", 2026)
    assert named_bullet is not None
    assert named_bullet.start_date == date(2026, 10, 31)
    assert named_bullet.event_name == "Jawlin"

    multi_period = parse_existing_folder_name("08-18 a 08-24 . Viaje Italia", 2026)
    assert multi_period is not None
    assert multi_period.is_multi_day
    assert multi_period.start_date == date(2026, 8, 18)
    assert multi_period.end_date == date(2026, 8, 24)
    assert multi_period.event_name == "Viaje Italia"

    cross_year = parse_existing_folder_name("12-30 a 01-02 · Nochevieja", 2026)
    assert cross_year is not None
    assert cross_year.end_date == date(2027, 1, 2)


def test_reconcile_detects_named_and_grouped_existing_folders(tmp_path: Path):
    year_dir = tmp_path / "2026"
    # Carpeta vacía de un día vs carpeta multi-día real con archivos
    (year_dir / "11-20").mkdir(parents=True)
    parma_dir = year_dir / "11-19 a 11-22 · Viajesito Parma"
    parma_dir.mkdir(parents=True)
    (parma_dir / "DSC03413.JPG").write_bytes(b"a")
    (parma_dir / "DSC03439.JPG").write_bytes(b"b")

    # Carpeta de un solo día con nombre
    paellas_dir = year_dir / "12-05 · Paellas diciembre"
    paellas_dir.mkdir(parents=True)
    (paellas_dir / "DSC03453.JPG").write_bytes(b"c")

    # Carpeta de un día con separador antiguo "•"
    jawlin_dir = year_dir / "10-31 • Jawlin"
    jawlin_dir.mkdir(parents=True)
    (jawlin_dir / "DSC03340.JPG").write_bytes(b"d")

    files = [
        _make_media("DSC03340.JPG", datetime(2026, 10, 31, 23, 0)),
        _make_media("DSC03413.JPG", datetime(2026, 11, 20, 14, 0)),
        _make_media("DSC03439.JPG", datetime(2026, 11, 21, 11, 0)),
        _make_media("DSC03453.JPG", datetime(2026, 12, 5, 13, 0)),
        _make_media("DSC03499.JPG", datetime(2026, 12, 5, 18, 0)),  # nueva foto del mismo día
    ]

    groups = group_media_by_day(files, cutoff_hour=6)
    reconciled = reconcile_groups_with_existing(groups, tmp_path)

    # 11-20 y 11-21 se fusionan automáticamente bajo Viajesito Parma
    assert len(reconciled) == 3

    jawlin_g, parma_g, paellas_g = reconciled
    assert jawlin_g.matched_folder is not None
    assert jawlin_g.matched_folder.existing.path == jawlin_dir
    assert jawlin_g.matched_folder.is_complete is True
    assert jawlin_g.included is False

    assert parma_g.matched_folder is not None
    assert parma_g.matched_folder.existing.path == parma_dir
    assert parma_g.name == "Viajesito Parma"
    assert parma_g.matched_folder.is_complete is True
    assert parma_g.included is False

    assert paellas_g.matched_folder is not None
    assert paellas_g.matched_folder.existing.path == paellas_dir
    assert paellas_g.matched_folder.matched_files == 1
    assert paellas_g.matched_folder.new_files == 1
    assert paellas_g.matched_folder.is_complete is False
    assert paellas_g.included is True

    # El plan reutiliza la carpeta exacta "12-05 · Paellas diciembre" en vez de crear "12-05"
    plan = build_transfer_plan(reconciled, tmp_path)
    assert len(plan) == 1
    assert plan[0].target_dir == paellas_dir
    assert plan[0].folder_name == "12-05 · Paellas diciembre"


def test_reconcile_detects_files_moved_to_adjacent_day_folder(tmp_path: Path):
    # Caso real: foto del 15/11 guardada dentro de la carpeta 11-14
    nov14_dir = tmp_path / "2026" / "11-14"
    nov14_dir.mkdir(parents=True)
    (nov14_dir / "DSC03411.JPG").write_bytes(b"x")

    files = [_make_media("DSC03411.JPG", datetime(2026, 11, 15, 11, 0))]
    groups = group_media_by_day(files, cutoff_hour=6)
    reconciled = reconcile_groups_with_existing(groups, tmp_path)

    assert len(reconciled) == 1
    assert reconciled[0].matched_folder is not None
    assert reconciled[0].matched_folder.existing.path == nov14_dir
    assert reconciled[0].matched_folder.is_complete is True
