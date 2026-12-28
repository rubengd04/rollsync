"""Procesamiento multimedia: compresión de fotos (Pillow) y transcodificación de vídeos (FFmpeg)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import uuid
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageOps

from rollsync.models import (
    CompressionSettings,
    ImageOutputFormat,
    MediaFile,
    MediaType,
    VideoOutputFormat,
)
from rollsync.utils import find_media_binary, preserve_file_timestamp, read_mp4_mvhd_info

_DURATION_RE = re.compile(r"out_time_us=(\d+)")
_BELOW_NORMAL_PRIORITY_CLASS = 0x00004000


def _ffmpeg_creationflags() -> int:
    if os.name != "nt":
        return 0
    return subprocess.CREATE_NO_WINDOW | _BELOW_NORMAL_PRIORITY_CLASS


@lru_cache(maxsize=8)
def detect_hw_h264_encoder(ffmpeg_bin: str) -> str | None:
    """Detecta una vez si Intel Quick Sync (`h264_qsv`) funciona en este equipo."""
    try:
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-hide_banner",
                "-loglevel", "error",
                "-f", "lavfi",
                "-i", "color=c=black:s=128x128:d=0.1",
                "-frames:v", "1",
                "-c:v", "h264_qsv",
                "-look_ahead", "0",
                "-pix_fmt", "nv12",
                "-f", "null",
                "-",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            creationflags=_ffmpeg_creationflags(),
        )
        if proc.returncode == 0:
            return "h264_qsv"
    except Exception:
        pass
    return None


def get_output_extension(media: MediaFile, settings: CompressionSettings) -> str:
    """Determina la extensión final de un archivo según los ajustes de formato."""
    if media.media_type == MediaType.IMAGE:
        if settings.image_format == ImageOutputFormat.ORIGINAL:
            return media.extension.lower()
        return f".{settings.image_format.value}"
    if settings.video_format == VideoOutputFormat.ORIGINAL:
        return media.extension.lower()
    return f".{settings.video_format.value}"


def get_target_filename(media: MediaFile, settings: CompressionSettings) -> str:
    """Devuelve el nombre final de archivo con la extensión de salida elegida."""
    ext = get_output_extension(media, settings)
    if ext == media.extension.lower():
        return media.name
    return f"{media.path.stem}{ext}"


def _make_local_staging_path(suffix: str) -> Path:
    """Crea una ruta temporal única en el SSD local (%TEMP%) para evitar escrituras lentas en Drive."""
    stage_dir = Path(tempfile.gettempdir()) / "rollsync_stage"
    stage_dir.mkdir(parents=True, exist_ok=True)
    clean_suffix = suffix if suffix.startswith(".") else f".{suffix}" if suffix else ".tmp"
    return stage_dir / f"{uuid.uuid4().hex}{clean_suffix}"


def _commit_staged_file(staged: Path, destination: Path) -> None:
    """Mueve el archivo temporal local a su destino final de forma atómica y rápida."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    same_drive = staged.drive.casefold() == destination.drive.casefold()
    if same_drive:
        try:
            os.replace(staged, destination)
            return
        except OSError:
            pass

    dest_tmp = destination.with_name(f"{destination.name}.{uuid.uuid4().hex[:8]}.rollsync_tmp")
    try:
        shutil.copyfile(staged, dest_tmp)
        os.replace(dest_tmp, destination)
    except Exception:
        dest_tmp.unlink(missing_ok=True)
        raise
    finally:
        staged.unlink(missing_ok=True)


def _probe_video_duration_us(path: Path, ffprobe_path: str = "") -> int:
    """Obtiene la duración del vídeo en microsegundos (mvhd rápido -> ffprobe)."""
    if path.suffix.lower() in {".mp4", ".m4v", ".mov"}:
        _, duration_us = read_mp4_mvhd_info(path)
        if duration_us > 0:
            return duration_us

    ffprobe = find_media_binary("ffprobe", ffprobe_path)
    if not ffprobe:
        return 0
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=_ffmpeg_creationflags(),
        )
        if proc.returncode == 0 and proc.stdout.strip():
            seconds = float(proc.stdout.strip())
            return max(0, int(seconds * 1_000_000))
    except Exception:
        pass
    return 0


def process_image(
    source: Path,
    destination: Path,
    settings: CompressionSettings,
    captured_at=None,
) -> tuple[int, int]:
    """Optimiza o convierte una imagen manteniendo su resolución original.

    Escribe en staging local (%TEMP%) en una sola pasada (sin doble pasada progresiva)
    para reducir picos de CPU y mueve el resultado en bloque al destino.
    """
    original_bytes = source.stat().st_size
    destination.parent.mkdir(parents=True, exist_ok=True)
    staged_path = _make_local_staging_path(destination.suffix or ".jpg")

    try:
        if settings.image_format == ImageOutputFormat.ORIGINAL:
            shutil.copy2(source, staged_path)
            _commit_staged_file(staged_path, destination)
            return original_bytes, destination.stat().st_size

        with Image.open(source) as img:
            exif_bytes = img.info.get("exif")
            oriented = ImageOps.exif_transpose(img)
            out_fmt = settings.image_format

            if out_fmt == ImageOutputFormat.JPEG:
                if oriented.mode not in ("RGB", "L"):
                    oriented = oriented.convert("RGB")
                save_kwargs = {
                    "format": "JPEG",
                    "quality": max(10, min(100, int(settings.jpeg_quality))),
                    "optimize": True,
                    "subsampling": "4:2:0",
                }
                if exif_bytes:
                    save_kwargs["exif"] = exif_bytes
                oriented.save(staged_path, **save_kwargs)

            elif out_fmt == ImageOutputFormat.WEBP:
                if oriented.mode not in ("RGB", "RGBA"):
                    oriented = oriented.convert("RGB")
                save_kwargs = {
                    "format": "WEBP",
                    "quality": max(10, min(100, int(settings.webp_quality))),
                    "method": 4,
                }
                if exif_bytes:
                    save_kwargs["exif"] = exif_bytes
                oriented.save(staged_path, **save_kwargs)

            elif out_fmt == ImageOutputFormat.PNG:
                oriented.save(staged_path, format="PNG", optimize=True)

            else:
                shutil.copy2(source, staged_path)

        _commit_staged_file(staged_path, destination)
        if captured_at is not None:
            preserve_file_timestamp(destination, captured_at, source=source)
        return original_bytes, destination.stat().st_size

    except Exception:
        staged_path.unlink(missing_ok=True)
        raise


def build_ffmpeg_command(
    ffmpeg_bin: str,
    source: Path,
    tmp_output: Path,
    settings: CompressionSettings,
    *,
    video_threads: int | None = None,
    use_hw: bool = True,
) -> list[str]:
    """Construye el comando ffmpeg manteniendo resolución original y baja carga de CPU."""
    fmt = settings.video_format
    crf = str(settings.video_preset.crf)
    audio_br = settings.video_audio_bitrate or "128k"
    hw_encoder = detect_hw_h264_encoder(ffmpeg_bin) if (use_hw and fmt in (VideoOutputFormat.MP4_H264, VideoOutputFormat.MOV_H264)) else None

    cmd = [
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel", "error",
        "-progress", "pipe:1",
        "-nostats",
        "-i", str(source),
        "-map_metadata", "0",
    ]
    if video_threads and video_threads > 0 and not hw_encoder:
        cmd += ["-threads", str(video_threads)]

    if hw_encoder == "h264_qsv":
        cmd += [
            "-c:v", "h264_qsv",
            "-global_quality", crf,
            "-look_ahead", "0",
            "-pix_fmt", "nv12",
            "-movflags", "+faststart",
            "-c:a", "aac",
            "-b:a", audio_br,
            "-ar", "44100",
        ]
    elif fmt in (VideoOutputFormat.MP4_H264, VideoOutputFormat.MOV_H264):
        cmd += [
            "-c:v", "libx264",
            "-profile:v", "high",
            "-level", "4.1",
            "-pix_fmt", "yuv420p",
            "-crf", crf,
            "-preset", "fast",
            "-movflags", "+faststart",
            "-c:a", "aac",
            "-b:a", audio_br,
            "-ar", "44100",
        ]
    elif fmt == VideoOutputFormat.MKV_H264:
        cmd += [
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-crf", crf,
            "-preset", "fast",
            "-c:a", "aac",
            "-b:a", audio_br,
            "-ar", "44100",
        ]
    elif fmt == VideoOutputFormat.WEBM_VP9:
        cmd += [
            "-c:v", "libvpx-vp9",
            "-crf", str(min(40, int(crf) + 8)),
            "-b:v", "0",
            "-pix_fmt", "yuv420p",
            "-c:a", "libopus",
            "-b:a", audio_br,
        ]
    else:
        cmd += ["-c", "copy"]

    cmd.append(str(tmp_output))
    return cmd


def _run_ffmpeg_encode(
    cmd: list[str],
    duration_us: int,
    progress_cb: Callable[[float], None] | None,
    cancel_check: Callable[[], bool] | None,
) -> tuple[int, str]:
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_ffmpeg_creationflags(),
    )
    try:
        if proc.stdout is not None:
            for line in proc.stdout:
                if cancel_check and cancel_check():
                    proc.terminate()
                    proc.wait(timeout=5)
                    raise InterruptedError("Procesamiento cancelado por el usuario.")
                if duration_us > 0 and progress_cb:
                    match = _DURATION_RE.search(line)
                    if match:
                        out_us = int(match.group(1))
                        progress_cb(max(0.0, min(0.95, out_us / duration_us)))
        stderr_output = proc.stderr.read() if proc.stderr else ""
        return proc.wait(), stderr_output.strip()
    except Exception:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        raise


def process_video(
    source: Path,
    destination: Path,
    settings: CompressionSettings,
    captured_at=None,
    progress_cb: Callable[[float], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    video_threads: int | None = None,
) -> tuple[int, int]:
    """Transcodifica un vídeo a formato universal manteniendo resolución original.

    Usa aceleración por hardware Intel Quick Sync (`h264_qsv`) si está disponible
    con fallback automático a `libx264`, siempre con prioridad `BELOW_NORMAL`.
    """
    original_bytes = source.stat().st_size
    destination.parent.mkdir(parents=True, exist_ok=True)
    ext = destination.suffix or ".mp4"
    staged_path = _make_local_staging_path(ext)

    if settings.video_format == VideoOutputFormat.ORIGINAL:
        try:
            shutil.copy2(source, staged_path)
            _commit_staged_file(staged_path, destination)
            if progress_cb:
                progress_cb(1.0)
            return original_bytes, destination.stat().st_size
        except Exception:
            staged_path.unlink(missing_ok=True)
            raise

    ffmpeg_bin = find_media_binary("ffmpeg", settings.ffmpeg_path)
    if not ffmpeg_bin:
        raise RuntimeError("No se encontró ffmpeg. Instálalo o indica su ruta en Ajustes.")

    duration_us = _probe_video_duration_us(source, settings.ffprobe_path)
    cmd = build_ffmpeg_command(
        ffmpeg_bin, source, staged_path, settings, video_threads=video_threads, use_hw=True
    )

    try:
        return_code, stderr_output = _run_ffmpeg_encode(cmd, duration_us, progress_cb, cancel_check)
        # Si QSV falla en un archivo concreto, reintentar automáticamente con libx264
        if return_code != 0 and "h264_qsv" in cmd:
            staged_path.unlink(missing_ok=True)
            fallback_cmd = build_ffmpeg_command(
                ffmpeg_bin, source, staged_path, settings, video_threads=video_threads, use_hw=False
            )
            return_code, stderr_output = _run_ffmpeg_encode(
                fallback_cmd, duration_us, progress_cb, cancel_check
            )

        if return_code != 0:
            raise RuntimeError(f"ffmpeg falló (código {return_code}): {stderr_output}")

        if not staged_path.exists() or staged_path.stat().st_size <= 0:
            raise RuntimeError("El vídeo convertido resultó vacío.")

        _commit_staged_file(staged_path, destination)
        if captured_at is not None:
            preserve_file_timestamp(destination, captured_at, source=source)
        if progress_cb:
            progress_cb(1.0)
        return original_bytes, destination.stat().st_size

    except Exception:
        staged_path.unlink(missing_ok=True)
        raise


def generate_video_thumbnail(
    source: Path,
    ffmpeg_path: str = "",
    max_size: tuple[int, int] = (240, 180),
) -> bytes | None:
    """Extrae un fotograma JPEG en memoria para mostrarlo como miniatura en la UI."""
    ffmpeg_bin = find_media_binary("ffmpeg", ffmpeg_path)
    if not ffmpeg_bin:
        return None
    w, h = max_size
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel", "error",
        "-ss", "0.5",
        "-i", str(source),
        "-frames:v", "1",
        "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease",
        "-f", "image2pipe",
        "-vcodec", "mjpeg",
        "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=8, creationflags=_ffmpeg_creationflags())
        if proc.returncode == 0 and proc.stdout:
            return proc.stdout
    except Exception:
        pass
    return None
