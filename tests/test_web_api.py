"""Tests unitarios para el puente API de pywebview (rollsync.web_api)."""

from datetime import datetime
from pathlib import Path

from PIL import Image

from rollsync.config import AppConfig
from rollsync.web_api import RollSyncApi


def test_web_api_initial_and_folder_workflow(tmp_path: Path):
    sd_dir = tmp_path / "SD" / "DCIM" / "101MSDCF"
    drive_dir = tmp_path / "Drive"
    paellas_dir = drive_dir / "2026" / "12-05 · Paellas diciembre"
    sd_dir.mkdir(parents=True)
    paellas_dir.mkdir(parents=True)

    # Foto 1: ya copiada en Drive
    img1 = sd_dir / "DSC00001.JPG"
    img = Image.new("RGB", (200, 150), color=(90, 140, 220))
    exif = img.getexif()
    exif[306] = "2026:12:05 14:00:00"
    img.save(img1, exif=exif)
    (paellas_dir / "DSC00001.JPG").write_bytes(b"already-in-drive")

    # Foto 2: día nuevo
    img2 = sd_dir / "DSC00002.JPG"
    exif2 = img.getexif()
    exif2[306] = "2026:12:26 22:00:00"
    img.save(img2, exif=exif2)

    cfg = AppConfig(destination_root=str(drive_dir), sd_volume_label="NON_EXISTENT_LABEL_XYZ")
    api = RollSyncApi(config=cfg)
    api._source_root = tmp_path / "SD"
    res = api.rescan_current_source()
    assert res["ok"] is True

    groups = res["scan"]["groups"]
    assert len(groups) == 2

    # Primer grupo (12-05) detectado en Drive y completo
    g_paellas = groups[0]
    assert g_paellas["match"] is not None
    assert g_paellas["match"]["folder_name"] == "12-05 · Paellas diciembre"
    assert g_paellas["match"]["is_complete"] is True
    assert g_paellas["included"] is False

    # Segundo grupo (12-26) nuevo y editable
    g_new = groups[1]
    assert g_new["match"] is None
    assert g_new["included"] is True

    updated = api.update_group_name(g_new["group_id"], "Cena Navidad")
    assert updated is not None
    assert updated["preview_rel"] == r"2026\12-26 · Cena Navidad"

    # Miniaturas base64
    thumbs = api.get_group_thumbnails(g_new["group_id"])
    assert len(thumbs) == 1
    assert thumbs[0]["src"].startswith("data:image/jpeg;base64,")
    assert thumbs[0]["is_video"] is False

    # Borrado seguro de duplicados verificados en Drive
    del_res = api.delete_group_backed_up(g_paellas["group_id"])
    assert del_res["ok"] is True
    assert del_res["deleted_files"] == 1
    assert not img1.exists()
    assert img2.exists()
