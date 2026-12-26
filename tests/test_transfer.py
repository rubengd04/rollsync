"""Tests de integración para rollsync.transfer."""

from datetime import datetime
from pathlib import Path

from PIL import Image

from rollsync.models import CompressionSettings, ImageOutputFormat, MediaFile, MediaType
from rollsync.organizer import build_transfer_plan, group_media_by_day
from rollsync.transfer import execute_transfer_plan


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
