# Empaquetado para Windows (.exe)

Genera dos artefactos:

- **Portable:** `dist\imageWatcher-<version>-portable.zip`
- **Instalador:** `dist\imageWatcher-<version>-setup.exe` (NSIS)

```powershell
powershell -ExecutionPolicy Bypass -File packaging\windows\build_windows.ps1
```

El script compila una distribucion **onedir** con PyInstaller, copia `ffmpeg.exe`
junto al ejecutable y crea el ZIP y el instalador.

## Backend Windows

Esta version incluye un backend nativo para Windows:

- Captura de pantalla y region con `PIL.ImageGrab`/GDI (`imagewatcher/win32.py`).
- Ventana activa, lista de ventanas y ventana bajo el puntero con Win32
  (`GetForegroundWindow`, `EnumWindows`, `WindowFromPoint`).
- Cursor real con `GetCursorInfo`/`DrawIconEx` (con respaldo de flecha).
- Atajos globales con `RegisterHotKey` en un hilo con message loop.
- Instancia unica con mutex con nombre.
- Configuracion en `%APPDATA%\imageWatcher`.
- Autostart en la carpeta Startup del usuario.
- Grabacion con `ffmpeg -f gdigrab` (pantalla completa o region) y
  `-draw_mouse 0/1`.
- Captura con desplazamiento mediante rueda (`mouse_event`) y el mismo stitch
  de Pillow.

## Requisitos del Python de compilacion

PyGObject no tiene wheels oficiales en PyPI para Windows. Opciones:

- **MSYS2**: instala `mingw-w64-x86_64-python-gobject` y usa ese Python.
- **gvsbuild**: compila GTK3 + PyGObject para el Python nativo de Windows.

Sin `gi` disponible, PyInstaller genera el ejecutable pero no arrancara.

El script instala/actualiza `pyinstaller`, `pillow` e `imageio-ffmpeg`. Si ya hay
un `ffmpeg` en el `PATH`, usa ese; si no, extrae el binario de `imageio-ffmpeg`
y lo empaqueta como `ffmpeg.exe` junto al ejecutable.

## NSIS

El instalador usa `installer.nsi`. Instala NSIS con MSYS2:

```bash
pacman -S mingw-w64-x86_64-nsis
```

o descarga NSIS desde <https://nsis.sourceforge.io/>.

## Limitaciones conocidas

- La grabacion de audio del sistema no esta implementada en Windows.
- Las notificaciones de escritorio usan el fallback de consola; no hay toasts.
- La bandeja depende de `Gtk.StatusIcon`; si el build de GTK no la soporta, la
  barra de captura sigue disponible.
- Las superposiciones click-through pueden no ser perfectas en Win32.
- `wf-recorder`, GNOME Shell y xdg-desktop-portal no aplican en Windows.

## Icono

Se usa `packaging/assets/imagewatcher.ico` como icono del ejecutable, del
instalador y de la bandeja cuando el tema de iconos no tiene el icono Linux.
