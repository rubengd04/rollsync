"""Tests de integración para rollsync.media_processor."""

import json
import subprocess
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from rollsync.media_processor import process_image, process_video
from rollsync.models import (
    CompressionSettings,
    ImageOutputFormat,
    VideoOutputFormat,
    VideoQualityPreset,
)
from rollsync.utils import find_media_binary


def _make_noisy_image(path: Path, size: tuple[int, int] = (640, 480)) -> None:
    """Crea una imagen JPEG sintética con ruido suave y resolución conocida."""
    img = Image.effect_noise(size, 40).convert("RGB")
    exif = img.getexif()
    exif[306] = "2026:12:05 14:20:00"
    img.save(path, format="JPEG", quality=98, exif=exif)


def test_process_image_keeps_resolution_and_converts(tmp_path: Path):
    src = tmp_path / "src.JPG"
    dst_jpg = tmp_path / "out.JPG"
    dst_webp = tmp_path / "out.webp"
    _make_noisy_image(src, size=(800, 600))

    settings_jpg = CompressionSettings(image_format=ImageOutputFormat.JPEG, jpeg_quality=80)
    orig_b, out_b = process_image(src, dst_jpg, settings_jpg, captured_at=datetime(2026, 12, 5, 14, 20))
    assert dst_jpg.exists()
    assert out_b < orig_b
    with Image.open(dst_jpg) as out_img:
        assert out_img.size == (800, 600)

    settings_webp = CompressionSettings(image_format=ImageOutputFormat.WEBP, webp_quality=80)
    _, webp_b = process_image(src, dst_webp, settings_webp)
    assert dst_webp.exists()
    assert webp_b > 0
    with Image.open(dst_webp) as out_webp:
        assert out_webp.size == (800, 600)


@pytest.mark.skipif(not find_media_binary("ffmpeg"), reason="ffmpeg no disponible")
def test_process_video_transcodes_mpeg4_to_universal_h264(tmp_path: Path):
    ffmpeg = find_media_binary("ffmpeg")
    ffprobe = find_media_binary("ffprobe")
    assert ffmpeg and ffprobe

    src = tmp_path / "legacy_sony.MP4"
    dst = tmp_path / "universal.mp4"

    # Crear un vídeo corto en códec mpeg4 antiguo (como la Sony Cyber-shot)
    subprocess.run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc=duration=1.5:size=640x360:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5:sample_rate=24000",
            "-c:v", "mpeg4", "-b:v", "4000k",
            "-c:a", "aac", "-ac", "1", "-ar", "24000",
            str(src),
        ],
        check=True,
    )

    settings = CompressionSettings(
        video_format=VideoOutputFormat.MP4_H264,
        video_preset=VideoQualityPreset.BALANCED,
    )
    progress_values: list[float] = []
    orig_b, out_b = process_video(
        src, dst, settings, progress_cb=lambda p: progress_values.append(p)
    )
    assert orig_b > 0
    assert out_b > 0
    assert progress_values[-1] == 1.0

    probe = subprocess.run(
        [
            ffprobe, "-v", "error", "-print_format", "json",
            "-show_streams", str(dst),
        ],
        capture_output=True, text=True, check=True,
    )
    streams = json.loads(probe.stdout)["streams"]
    v_stream = next(s for s in streams if s["codec_type"] == "video")
    a_stream = next(s for s in streams if s["codec_type"] == "audio")

    assert v_stream["codec_name"] == "h264"
    assert v_stream["pix_fmt"] == "yuv420p"
    assert v_stream["width"] == 640
    assert v_stream["height"] == 360
    assert a_stream["codec_name"] == "aac"
