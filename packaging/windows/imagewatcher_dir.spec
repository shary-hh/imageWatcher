# -*- mode: python ; coding: utf-8 -*-
# Spec de PyInstaller para generar una distribucion portable/instalable de
# imageWatcher en Windows (modo onedir).
#
# Requiere PyGObject + GTK3 instalados en el interprete de Windows
# (MSYS2/gvsbuild). Ver packaging/windows/README.md.
import os

spec_dir = os.path.dirname(os.path.abspath(SPEC))
project_root = os.path.abspath(os.path.join(spec_dir, "..", ".."))
icon_path = os.path.join(spec_dir, "..", "assets", "imagewatcher.ico")
svg_path = os.path.join(spec_dir, "..", "assets", "imagewatcher.svg")
ffmpeg_path = os.environ.get("IMAGEWATCHER_FFMPEG") or os.path.join(
    spec_dir, "ffmpeg.exe"
)
binaries = [(ffmpeg_path, ".")] if os.path.exists(ffmpeg_path) else []

hiddenimports = [
    "imagewatcher",
    "imagewatcher.app",
    "imagewatcher.capture",
    "imagewatcher.region",
    "imagewatcher.editor",
    "imagewatcher.recorder",
    "imagewatcher.hotkeys",
    "imagewatcher.config",
    "imagewatcher.gtk_util",
    "imagewatcher.win32",
    "imagewatcher.tools.color_picker",
    "imagewatcher.tools.magnifier",
    "imagewatcher.tools.ruler",
    "imagewatcher.tools.crosshair",
    "imagewatcher.tools.protractor",
    "imagewatcher.tools.whiteboard",
    "gi",
    "gi.repository.Gtk",
    "gi.repository.Gdk",
    "gi.repository.GdkPixbuf",
    "gi.repository.GLib",
    "PIL",
    "PIL.Image",
    "PIL.ImageDraw",
    "PIL.ImageFont",
    "PIL.ImageFilter",
    "PIL.ImageEnhance",
    "PIL.ImageOps",
]

try:
    from PyInstaller.utils.hooks import collect_data_files, collect_submodules

    hiddenimports += collect_submodules("gi")
    hiddenimports += collect_submodules("PIL")
    datas = collect_data_files("gi")
except Exception:
    datas = []

if os.path.exists(icon_path):
    datas.append((icon_path, "."))
if os.path.exists(svg_path):
    datas.append((svg_path, os.path.join("share", "icons", "hicolor", "scalable", "apps")))

gtk_dir = os.environ.get("IMAGEWATCHER_GTK_DIR")
if gtk_dir:
    for sub in (
        "etc/fonts",
        "etc/gtk-3.0",
        "share/fontconfig",
        "share/themes",
        "share/glib-2.0",
        "share/gtk-3.0",
        "share/icons",
    ):
        source = os.path.join(gtk_dir, sub)
        if os.path.isdir(source):
            datas.append((source, sub))
a = Analysis(
    [os.path.join(spec_dir, "entry.py")],
    pathex=[project_root],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="imageWatcher",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon_path if os.path.exists(icon_path) else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="imageWatcher",
)
