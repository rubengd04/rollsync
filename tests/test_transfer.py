"""Tests de integración para rollsync.transfer."""

from datetime import datetime
from pathlib import Path

from PIL import Image

from rollsync.models import CompressionSettings, ImageOutputFormat, MediaFile, MediaType
from rollsync.organizer import (
    build_transfer_plan,
    group_media_by_day,
    reconcile_groups_with_existing,
)
from rollsync.transfer import (
    compress_folders_in_place,
    delete_backed_up_from_source,
    execute_transfer_plan,
)


def test_transfer_verifies_and_cleans_sd_preserving_avf_info(tmp_path: Path):
    sd_root = tmp_path / "SD"
    dest_root = tmp_path / "Drive"
    dcim = sd_root / "DCIM" / "101MSDCF"
    mp_root = sd_root / "MP_ROOT" / "101MNV01"
    avf = sd_root / "AVF_INFO"
    dcim.mkdir(parents=True)
    mp_root.mkdir(parents=True)
    avf.mkdir(parents=True)

    img_path = dcim / "DSC00001.JPG"
    Image.new("RGB", (320, 240), color=(40, 120, 200)).save(img_path, format="JPEG", quality=95)

    thm_path = mp_root / "M4H00001.THM"
    thm_path.write_bytes(b"thumb")

    avf_file = avf / "AVIN0001.BNP"
    avf_file.write_bytes(b"do_not_delete")

    media = MediaFile(
        path=img_path,
        media_type=MediaType.IMAGE,
        size_bytes=img_path.stat().st_size,
        captured_at=datetime(2026, 12, 5, 18, 0),
        extension=".jpg",
    )
    groups = group_media_by_day([media], cutoff_hour=6)
    groups[0].name = "Paellas diciembre"
    plan = build_transfer_plan(groups, dest_root)

    settings = CompressionSettings(image_format=ImageOutputFormat.JPEG, jpeg_quality=84)
    summary = execute_transfer_plan(
        plan,
        settings,
        clear_source=True,
        thm_files_to_clean=[thm_path],
    )

    assert summary.processed_count == 1
    assert summary.error_count == 0
    assert summary.cleaned_source_files == 1
    assert summary.cleaned_thm_files == 1
    assert (dest_root / "2026" / "12-05 · Paellas diciembre" / "DSC00001.JPG").exists()
    assert not img_path.exists()
    assert not thm_path.exists()
    assert avf_file.exists(), "AVF_INFO nunca debe borrarse"
    assert dcim.exists(), "La estructura base DCIM debe mantenerse"


def test_transfer_does_not_clean_when_cancelled(tmp_path: Path):
    sd_root = tmp_path / "SD"
    dest_root = tmp_path / "Drive"
    sd_root.mkdir()
    img_path = sd_root / "DSC00002.JPG"
    Image.new("RGB", (200, 150), color=(200, 50, 50)).save(img_path)

    media = MediaFile(
        path=img_path,
        media_type=MediaType.IMAGE,
        size_bytes=img_path.stat().st_size,
        captured_at=datetime(2026, 11, 14, 12, 0),
        extension=".jpg",
    )
    plan = build_transfer_plan(group_media_by_day([media]), dest_root)

    summary = execute_transfer_plan(
        plan,
        CompressionSettings(),
        clear_source=True,
        cancel_check=lambda: True,
    )

    assert summary.cancelled is True
    assert summary.cleaned_source_files == 0
    assert img_path.exists()


def test_transfer_skips_duplicate_by_stem_across_extensions(tmp_path: Path):
    sd_root = tmp_path / "SD"
    dest_root = tmp_path / "Drive"
    event_dir = dest_root / "2026" / "12-05 · Paellas diciembre"
    sd_root.mkdir()
    event_dir.mkdir(parents=True)

    # En la SD está como .JPG, en Drive ya existe como .webp con el mismo stem
    src_img = sd_root / "DSC03453.JPG"
    Image.new("RGB", (120, 90), color=(10, 20, 30)).save(src_img)
    (event_dir / "DSC03453.webp").write_bytes(b"already-converted")

    media = MediaFile(
        path=src_img,
        media_type=MediaType.IMAGE,
        size_bytes=src_img.stat().st_size,
        captured_at=datetime(2026, 12, 5, 14, 0),
        extension=".jpg",
    )
    groups = group_media_by_day([media], cutoff_hour=6)
    groups[0].name = "Paellas diciembre"
    plan = build_transfer_plan(groups, dest_root)

    summary = execute_transfer_plan(plan, CompressionSettings(), clear_source=False, skip_existing=True)
    assert summary.processed_count == 0
    assert summary.skipped_count == 1
    assert not (event_dir / "DSC03453.JPG").exists()


def test_delete_backed_up_from_source_only_removes_verified_files(tmp_path: Path):
    sd_root = tmp_path / "SD"
    dcim = sd_root / "DCIM" / "101MSDCF"
    mp_root = sd_root / "MP_ROOT" / "101MNV01"
    avf = sd_root / "AVF_INFO"
    drive_event = tmp_path / "Drive" / "2026" / "12-05 · Paellas diciembre"
    for d in (dcim, mp_root, avf, drive_event):
        d.mkdir(parents=True)

    # Foto ya copiada (existe con tamaño > 0 en Drive)
    backed_img = dcim / "DSC03453.JPG"
    backed_img.write_bytes(b"source-backed-up")
    (drive_event / "DSC03453.JPG").write_bytes(b"drive-copy-ok")

    # Foto nueva (NO está en Drive)
    new_img = dcim / "DSC03499.JPG"
    new_img.write_bytes(b"source-new")

    # Miniatura .THM y archivo interno AVF_INFO
    thm = mp_root / "M4H03453.THM"
    thm.write_bytes(b"thm")
    avf_file = avf / "AVIN0001.BNP"
    avf_file.write_bytes(b"keep")

    media_files = [
        MediaFile(
            path=backed_img,
            media_type=MediaType.IMAGE,
            size_bytes=backed_img.stat().st_size,
            captured_at=datetime(2026, 12, 5, 13, 0),
            extension=".jpg",
        ),
        MediaFile(
            path=new_img,
            media_type=MediaType.IMAGE,
            size_bytes=new_img.stat().st_size,
            captured_at=datetime(2026, 12, 5, 18, 0),
            extension=".jpg",
        ),
    ]
    groups = reconcile_groups_with_existing(group_media_by_day(media_files), tmp_path / "Drive")
    res = delete_backed_up_from_source(groups, thm_files=[thm], clean_all_thm=True)

    assert res.deleted_files == 1
    assert res.skipped_files == 1
    assert res.deleted_thm_files == 1
    assert not backed_img.exists()
    assert new_img.exists(), "Nunca debe borrar un archivo que no esté en Drive"
    assert not thm.exists()
    assert avf_file.exists(), "AVF_INFO nunca debe borrarse"
    assert (drive_event / "DSC03453.JPG").exists(), "La copia en Drive nunca debe borrarse"


def test_compress_folders_in_place_replaces_and_handles_format_change(tmp_path: Path):
    folder_a = tmp_path / "Evento A"
    folder_b = tmp_path / "Evento B"
    folder_a.mkdir()
    folder_b.mkdir()

    img_a = folder_a / "DSC00001.JPG"
    img_b = folder_b / "DSC00002.JPG"
    Image.effect_noise((640, 480), 40).convert("RGB").save(img_a, format="JPEG", quality=98)
    Image.effect_noise((640, 480), 40).convert("RGB").save(img_b, format="JPEG", quality=98)

    orig_a = img_a.stat().st_size
    summary_jpg = compress_folders_in_place(
        [folder_a],
        CompressionSettings(image_format=ImageOutputFormat.JPEG, jpeg_quality=75),
    )
    assert summary_jpg.processed_count == 1
    assert summary_jpg.error_count == 0
    assert img_a.exists()
    assert img_a.stat().st_size < orig_a
    # No debe dejar archivos duplicados ni temporales
    assert [p.name for p in folder_a.iterdir()] == ["DSC00001.JPG"]

    # Cambio de formato (.JPG -> .webp) dentro de la misma carpeta
    summary_webp = compress_folders_in_place(
        [folder_b],
        CompressionSettings(image_format=ImageOutputFormat.WEBP, webp_quality=75),
    )
    assert summary_webp.processed_count == 1
    assert summary_webp.error_count == 0
    assert not img_b.exists()
    assert (folder_b / "DSC00002.webp").exists()


def test_parallel_transfer_processes_batch_safely(tmp_path: Path):
    sd_root = tmp_path / "SD"
    dest_root = tmp_path / "Drive"
    sd_root.mkdir()

    media_files = []
    for i in range(12):
        p = sd_root / f"DSC0{i:04d}.JPG"
        Image.effect_noise((400, 300), 30).convert("RGB").save(p, format="JPEG", quality=95)
        media_files.append(
            MediaFile(
                path=p,
                media_type=MediaType.IMAGE,
                size_bytes=p.stat().st_size,
                captured_at=datetime(2026, 12, 26, 20, i),
                extension=".jpg",
            )
        )

    plan = build_transfer_plan(group_media_by_day(media_files), dest_root)
    summary = execute_transfer_plan(plan, CompressionSettings(), clear_source=True, max_workers=4)

    assert summary.processed_count == 12
    assert summary.error_count == 0
    assert summary.cleaned_source_files == 12
    out_dir = dest_root / "2026" / "12-26"
    assert len(list(out_dir.glob("*.JPG"))) == 12


def test_compress_in_place_accepts_individual_files_and_folders(tmp_path: Path):
    folder = tmp_path / "Viaje"
    folder.mkdir()
    single_file = tmp_path / "suelta.JPG"
    folder_file = folder / "dentro.JPG"
    Image.effect_noise((500, 375), 35).convert("RGB").save(single_file, format="JPEG", quality=98)
    Image.effect_noise((500, 375), 35).convert("RGB").save(folder_file, format="JPEG", quality=98)

    orig_single = single_file.stat().st_size
    events: list[tuple[str, str]] = []
    summary = compress_folders_in_place(
        [single_file, folder],
        CompressionSettings(image_format=ImageOutputFormat.JPEG, jpeg_quality=72),
        file_outcome_cb=lambda outcome, key: events.append((outcome.source.name, key)),
    )

    assert summary.processed_count == 2
    assert summary.error_count == 0
    assert single_file.exists() and single_file.stat().st_size < orig_single
    assert folder_file.exists()
    assert len(events) == 2
    assert {name for name, _ in events} == {"suelta.JPG", "dentro.JPG"}
