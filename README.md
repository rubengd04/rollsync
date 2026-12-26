# RollSync

Aplicación de escritorio para Windows que automatiza la descarga, organización por fechas/eventos, compresión y conversión universal de fotos y vídeos desde una cámara digital antigua (SD) hacia una carpeta local o Google Drive.

## Qué hace

- **Detección automática de la SD:** escucha en segundo plano (bandeja del sistema) y detecta la tarjeta `SDCAMARA` (o unidades con estructura `DCIM` / `MP_ROOT`).
- **Organización por días y eventos:**
  - Agrupa fotos (`.JPG`) y vídeos (`.MP4`) por su fecha real, ignorando archivos `.THM`.
  - Soporte para corte de madrugada (para que una fiesta que pasa de medianoche siga en el día anterior).
  - Esquema de carpetas:
    - Día sin nombre: `MM-DD`
    - Día con nombre: `MM-DD · Nombre`
    - Varios días agrupados: `MM-DD a MM-DD · Nombre`
- **Compresión y conversión universal:**
  - Fotos: optimización JPEG manteniendo la resolución original (`3648×2736`), conservando metadatos EXIF y fechas. Opción de conversión a otros formatos (WebP, PNG).
  - Vídeos: conversión con `ffmpeg` a `MP4 (H.264 + yuv420p + faststart + AAC)` manteniendo la resolución original para compatibilidad total (Windows, Mac, iPhone, Android, WhatsApp).
- **Movimiento seguro:** procesa y verifica en destino antes de vaciar la SD.
- **Compartir carpeta (Fase 2):** generar enlace público de Google Drive y enviarlo por correo (o preparar el enlace para WhatsApp).

## Requisitos

- Windows 10/11
- Python 3.11+
- [FFmpeg](https://ffmpeg.org/) en el `PATH`

## Instalación

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Estructura del proyecto

```text
rollsync/
├── rollsync/          # Código fuente de la aplicación
├── tests/             # Pruebas unitarias
├── requirements.txt
└── README.md
```
