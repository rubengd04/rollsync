"""Notificación de enlaces compartidos por correo SMTP y acceso rápido a WhatsApp."""

from __future__ import annotations

import smtplib
import urllib.parse
import webbrowser
from email.message import EmailMessage

from rollsync.config import ShareConfig


def build_share_message(folder_name: str, link: str) -> str:
    """Construye un texto listo para enviar por correo o WhatsApp."""
    return f"Fotos y vídeos de '{folder_name}':\n{link}"


def build_whatsapp_url(folder_name: str, link: str) -> str:
    """Genera el enlace wa.me con el mensaje y URL de Drive pre-rellenados."""
    text = build_share_message(folder_name, link)
    return f"https://wa.me/?text={urllib.parse.quote(text)}"


def open_whatsapp_share(folder_name: str, link: str) -> None:
    """Abre WhatsApp Web/Desktop con el mensaje listo para elegir chat y enviar."""
    webbrowser.open(build_whatsapp_url(folder_name, link))


def send_link_by_email(folder_name: str, link: str, share_cfg: ShareConfig) -> None:
    """Envía el enlace público de la carpeta por correo mediante SMTP TLS."""
    host = share_cfg.smtp_host.strip()
    port = int(share_cfg.smtp_port or 587)
    user = share_cfg.smtp_user.strip()
    password = share_cfg.smtp_password
    recipient = share_cfg.recipient_email.strip() or user

    if not host or not user or not password:
        raise RuntimeError(
            "Configura el servidor SMTP, correo y contraseña de aplicación en Ajustes."
        )

    msg = EmailMessage()
    msg["Subject"] = f"RollSync · {folder_name}"
    msg["From"] = user
    msg["To"] = recipient
    msg.set_content(build_share_message(folder_name, link))

    with smtplib.SMTP(host, port, timeout=20) as smtp:
        smtp.ehlo()
        smtp.starttls()
        smtp.login(user, password)
        smtp.send_message(msg)
