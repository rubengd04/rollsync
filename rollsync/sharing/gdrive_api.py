"""Integración con Google Drive API para permisos públicos y enlaces compartibles."""

from __future__ import annotations

from pathlib import Path

from rollsync.config import ShareConfig, get_config_dir

SCOPES = ["https://www.googleapis.com/auth/drive"]


def _escape_drive_query(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _resolve_relative_parts(local_folder: Path, drive_root_marker: str) -> list[str]:
    """Convierte una ruta local (ej. G:\\Mi unidad\\Camarita\\2026\\12-05) en partes relativas."""
    folder = local_folder.resolve()
    marker = Path(drive_root_marker).resolve()
    try:
        rel = folder.relative_to(marker)
    except ValueError as exc:
        raise ValueError(
            f"La carpeta '{local_folder}' no está dentro de la raíz de Google Drive '{drive_root_marker}'."
        ) from exc
    return [part for part in rel.parts if part not in ("", ".")]


def get_drive_service(share_cfg: ShareConfig):
    """Inicializa y devuelve el cliente autenticado de Google Drive API v3."""
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise RuntimeError(
            "Faltan las librerías de Google Drive API. Instala: "
            "pip install google-api-python-client google-auth-oauthlib"
        ) from exc

    creds_path = Path(share_cfg.credentials_file) if share_cfg.credentials_file else None
    token_path = Path(share_cfg.token_file) if share_cfg.token_file else (get_config_dir() / "token.json")

    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not creds_path or not creds_path.is_file():
                raise RuntimeError(
                    "No se encontró credentials.json. Configúralo en Ajustes → Compartir carpeta."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(creds_path), SCOPES)
            creds = flow.run_local_server(port=0)

        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json(), encoding="utf-8")

    return build("drive", "v3", credentials=creds)


def find_drive_folder_id(service, local_folder: Path, drive_root_marker: str) -> str:
    """Resuelve una ruta local dentro de Google Drive al fileId real en Drive."""
    parts = _resolve_relative_parts(local_folder, drive_root_marker)
    parent_id = "root"

    for part in parts:
        escaped = _escape_drive_query(part)
        query = (
            f"name = '{escaped}' "
            f"and mimeType = 'application/vnd.google-apps.folder' "
            f"and '{parent_id}' in parents "
            f"and trashed = false"
        )
        response = (
            service.files()
            .list(q=query, fields="files(id, name, webViewLink)", pageSize=5)
            .execute()
        )
        files = response.get("files", [])
        if not files:
            raise FileNotFoundError(
                f"No se encontró la carpeta '{part}' en Google Drive. "
                "Asegúrate de que Drive ya haya terminado de sincronizar."
            )
        parent_id = files[0]["id"]

    return parent_id


def make_folder_public_and_get_link(local_folder: Path, share_cfg: ShareConfig) -> str:
    """Activa 'cualquier persona con el enlace (lector)' y devuelve webViewLink."""
    service = get_drive_service(share_cfg)
    folder_id = find_drive_folder_id(service, local_folder, share_cfg.drive_root_marker)

    service.permissions().create(
        fileId=folder_id,
        body={"type": "anyone", "role": "reader"},
        fields="id",
    ).execute()

    meta = (
        service.files()
        .get(fileId=folder_id, fields="id, name, webViewLink")
        .execute()
    )
    link = meta.get("webViewLink", "")
    if not link:
        link = f"https://drive.google.com/drive/folders/{folder_id}"
    return link
