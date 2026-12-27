"""Tests unitarios para rollsync.scanner."""

from datetime import datetime
from pathlib import Path

from PIL import Image

from rollsync.models import MediaType
from rollsync.scanner import (
    extract_image_capture_date,
    parse_exif_datetime,
    parse_video_creation_time,
    scan_media_source,
)


def test_parse_exif_datetime_valid_and_invalid():
    assert parse_exif_datetime("2026:10:31 21:39:17") == datetime(2026, 10, 31, 21, 39, 17)
    assert parse_exif_datetime(b"2026:12:05 14:00:00\x00") == datetime(2026, 12, 5, 14, 0, 0)
    assert parse_exif_datetime("0000:00:00 00:00:00") is None
    assert parse_exif_datetime("") is None
    assert parse_exif_datetime(None) is None


def test_parse_video_creation_time_preserves_sony_local_time():
    # Sony escribe hora local con sufijo 'Z': no debe desplazarse a UTC+1/UTC+2
    dt = parse_video_creation_time("2026-10-31T23:55:10.000000Z")
    assert dt == datetime(2026, 10, 31, 23, 55, 10)

    dt2 = parse_video_creation_time("2026-11-01T00:09:00Z")
    assert dt2 == datetime(2026, 11, 1, 0, 9, 0)


def test_extract_image_capture_date_reads_exif(tmp_path: Path):
    img_path = tmp_path / "DSC00001.JPG"
    img = Image.new("RGB", (64, 48), color=(120, 80, 200))
    exif = img.getexif()
    exif[306] = "2026:10:31 22:15:30"
    img.save(img_path, exif=exif)

    dt, source = extract_image_capture_date(img_path)
    assert source == "exif"
    assert dt == datetime(2026, 10, 31, 22, 15, 30)


def test_scan_media_source_separates_thm_and_skips_avf_info(tmp_path: Path):
    dcim = tmp_path / "DCIM" / "101MSDCF"
    mp_root = tmp_path / "MP_ROOT" / "101MNV01"
    avf = tmp_path / "AVF_INFO"
    dcim.mkdir(parents=True)
    mp_root.mkdir(parents=True)
    avf.mkdir(parents=True)

    # Foto válida
    img_path = dcim / "DSC00010.JPG"
    Image.new("RGB", (32, 32), color=(255, 0, 0)).save(img_path)

    # Vídeo válido (vacío para el test de escaneo)
    vid_path = mp_root / "M4H00011.MP4"
    vid_path.write_bytes(b"\x00" * 128)

    # Miniaturas .THM (una asociada y una huérfana)
    thm1 = mp_root / "M4H00011.THM"
    thm2 = mp_root / "M4H00001.THM"
    thm1.write_bytes(b"thm")
    thm2.write_bytes(b"orphan")

    # Archivo en AVF_INFO (nunca debe aparecer)
    (avf / "AVIN0001.BNP").write_bytes(b"meta")

    res = scan_media_source(tmp_path)
    assert len(res.media_files) == 2
    assert res.image_count == 1
    assert res.video_count == 1
    assert len(res.thm_files) == 2
    assert all(f.media_type in (MediaType.IMAGE, MediaType.VIDEO) for f in res.media_files)


def test_read_mp4_mvhd_info_without_ffprobe(tmp_path: Path):
    import struct
    from rollsync.utils import read_mp4_mvhd_info

    # Construir un MP4 mínimo válido con ftyp + mdat + moov/mvhd (version 0)
    # Fecha objetivo: 2026-10-31 21:39:08 -> segundos desde 1904-01-01
    target_dt = datetime(2026, 10, 31, 21, 39, 8)
    secs = int((target_dt - datetime(1904, 1, 1)).total_seconds())
    timescale = 1000
    duration = 2500  # 2.5 segundos

    mvhd_payload = struct.pack(">I", 0) + struct.pack(">IIII", secs, secs, timescale, duration) + b"\x00" * 16
    mvhd_box = struct.pack(">I4s", 8 + len(mvhd_payload), b"mvhd") + mvhd_payload
    moov_box = struct.pack(">I4s", 8 + len(mvhd_box), b"moov") + mvhd_box
    ftyp_box = struct.pack(">I4s", 16, b"ftyp") + b"isom\x00\x00\x00\x00"
    mdat_box = struct.pack(">I4s", 1008, b"mdat") + (b"\x00" * 1000)

    mp4_path = tmp_path / "sony_fast.MP4"
    mp4_path.write_bytes(ftyp_box + mdat_box + moov_box)

    parsed_dt, dur_us = read_mp4_mvhd_info(mp4_path)
    assert parsed_dt == target_dt
    assert dur_us == 2_500_000
