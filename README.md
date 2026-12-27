# RollSync

Aplicación de escritorio para Windows (Python + pywebview / WebView2 + Pillow + FFmpeg) que automatiza la descarga, organización por fechas/eventos, compresión y conversión universal de fotos y vídeos desde una cámara digital antigua (SD) hacia una carpeta local o Google Drive.

## Funcionalidades

- **Detección automática de la SD (`WM_DEVICECHANGE`):** se ejecuta en la bandeja del sistema, detecta al momento cuando insertas la tarjeta `SDCAMARA` (o cualquier unidad con `DCIM`/`MP_ROOT`) y abre la ventana lista para importar.
- **Organización inteligente por días y eventos:**
  - Lee la fecha real de captura (EXIF en fotos y `creation_time` en vídeos Sony respetando la hora local sin desfase UTC).
  - Ignora las miniaturas `.THM` basura al copiar y las limpia al vaciar la SD (sin tocar nunca `AVF_INFO`).
  - **Corte de madrugada configurable** (6 h por defecto) para que las fotos de una fiesta tras medianoche sigan en el día anterior.
  - Esquema unificado de carpetas (`YYYY\`):
    - Día sin nombre: `MM-DD`
    - Día con nombre: `MM-DD · Nombre`
    - Varios días agrupados: `MM-DD a MM-DD · Nombre`
  - Miniaturas asíncronas de cada día para reconocer eventos al instante.
- **Compresión y conversión universal (resolución original):**
  - Fotos: JPEG optimizado (o conversión a WebP/PNG) manteniendo exactamente la resolución original y los metadatos EXIF.
  - Vídeos: conversión con `ffmpeg` a `MP4 (H.264 + yuv420p + faststart + AAC 44.1 kHz)` para reproducción universal en Windows, macOS, iPhone, Android y WhatsApp.
  - Pestaña **Conversor** independiente con drag-and-drop para convertir archivos o carpetas antiguas.
- **Transferencia segura:** escribe en archivo temporal, verifica la salida antes de renombrar y solo vacía la SD si todo terminó sin errores ni cancelaciones.
- **Compartir carpeta (Fase 2):** activa acceso público ("cualquier persona con el enlace") mediante Google Drive API, envía el enlace por correo (SMTP TLS) y ofrece botón de copia rápida y WhatsApp Web.

## Requisitos

- Windows 10/11
- Python 3.11+
- [FFmpeg](https://ffmpeg.org/) instalado en el `PATH` (o configurado manualmente en **Ajustes**)

## Instalación y uso

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m rollsync
```

Para iniciar minimizado en la bandeja del sistema sin ventana de consola:

```powershell
wscript.exe scripts\launch_rollsync.vbs --minimized
```

También puedes activar el **arranque automático con Windows** desde **Ajustes → Sistema y bandeja**.

## Pruebas automatizadas

```powershell
pip install -r requirements-dev.txt
pytest -v
```

## Configuración de Fase 2 (Google Drive API y correo)

1. Instala las dependencias opcionales:
   ```powershell
   pip install -r requirements-share.txt
   ```
2. En [Google Cloud Console](https://console.cloud.google.com/), crea un proyecto, habilita **Google Drive API** y crea credenciales **OAuth 2.0 (Aplicación de escritorio)**. Descarga el archivo `credentials.json`.
3. En RollSync, ve a **Ajustes → Compartir carpeta** y selecciona `credentials.json`.
4. Para el envío automático por Gmail, activa la verificación en dos pasos en tu cuenta Google y genera una **Contraseña de aplicación** de 16 caracteres; introdúcela junto con tu correo en **Ajustes**.

## Empaquetado opcional a `.exe`

```powershell
pip install pyinstaller
pyinstaller --noconsole --name RollSync --add-data "scripts;scripts" -m rollsync
```

## Estructura del proyecto

```text
rollsync/
├── rollsync/
│   ├── __main__.py          # Punto de entrada y bloqueo de instancia única
│   ├── autostart.py         # Inicio automático en Windows
│   ├── config.py            # Configuración persistente (%APPDATA%/RollSync)
│   ├── models.py            # Modelos de datos
│   ├── utils.py             # FFmpeg/ffprobe, sanitización y fechas
│   ├── sd_detector.py       # Detección Win32 de unidades SD
│   ├── scanner.py           # Escaneo y lectura precisa de fechas
│   ├── organizer.py         # Agrupación, corte madrugada y nombres
│   ├── media_processor.py   # Compresión Pillow y transcodificación FFmpeg
│   ├── transfer.py          # Transferencia verificada y limpieza segura
│   ├── sharing/             # Drive API + correo SMTP / WhatsApp
│   ├── web_api.py           # Puente Python <-> JS (pywebview)
│   └── web_ui/              # Interfaz moderna HTML/CSS/JS (WebView2)
├── scripts/
│   └── launch_rollsync.vbs  # Lanzador silencioso sin consola
└── tests/                   # Tests unitarios e integración
```
