"""Utilidades Win32 para imageWatcher.

Solo se importa en Windows. Usa ctypes para evitar dependencias externas
(pywin32). La captura de pantalla se apoya en Pillow/ImageGrab, que en Windows
usa GDI y soporta varios monitores.
"""
import ctypes
import os
import sys
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageDraw

# Constantes Win32
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
SM_CXCURSOR = 13
SM_CYCURSOR = 14

CURSOR_SHOWING = 0x0001
DI_NORMAL = 0x0003
MOUSEEVENTF_WHEEL = 0x0800
GA_ROOT = 2
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
WS_EX_TOOLWINDOW = 0x00000080


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class CURSORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hCursor", wintypes.HANDLE),
        ("ptScreenPos", POINT),
    ]


class ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


_configured = False


def _user32():
    global _configured
    user32 = ctypes.windll.user32
    if not _configured:
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.WindowFromPoint.restype = wintypes.HWND
        user32.WindowFromPoint.argtypes = [POINT]
        user32.GetAncestor.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetDC.restype = wintypes.HDC
        user32.GetDC.argtypes = [wintypes.HWND]
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
        user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextW.argtypes = [
            wintypes.HWND,
            wintypes.LPWSTR,
            ctypes.c_int,
        ]
        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetCursorInfo.argtypes = [ctypes.POINTER(CURSORINFO)]
        user32.GetCursorInfo.restype = wintypes.BOOL
        user32.GetIconInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(ICONINFO),
        ]
        user32.GetIconInfo.restype = wintypes.BOOL
        user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
        user32.mouse_event.argtypes = [
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.c_void_p,
        ]
        _configured = True
    return user32


def _gdi32():
    gdi32 = ctypes.windll.gdi32
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.CreateCompatibleBitmap.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
    ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(BITMAPINFO),
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.HANDLE,
        wintypes.DWORD,
    ]
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC,
        wintypes.HBITMAP,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.POINTER(BITMAPINFO),
        wintypes.UINT,
    ]
    gdi32.BitBlt.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.DWORD,
    ]
    gdi32.DrawIconEx.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
        wintypes.HANDLE,
        wintypes.UINT,
    ]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    return gdi32


def _dwm():
    dwmapi = ctypes.windll.dwmapi
    dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
    dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    return dwmapi


def prepare():
    """Activa DPI awareness y prepara la GTK runtime para Windows.

    Sin esto, Gdk y Win32 pueden usar coordenadas logicas distintas y las
    capturas/overlays quedan desplazados o escalados. Tambien registra el
    directorio de DLLs de GTK para que Pillow/pycairo/PyGObject encuentren sus
    dependencias.
    """
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            _user32().SetProcessDPIAware()
        except Exception:
            pass

    candidates = []
    configured = os.environ.get("IMAGEWATCHER_GTK_DIR")
    if configured:
        candidates.append(Path(configured))
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
        internal = base / "_internal"
        if internal.is_dir():
            try:
                os.add_dll_directory(str(internal))
            except Exception:
                pass
            share = internal / "share"
            if share.is_dir():
                os.environ["XDG_DATA_DIRS"] = str(share)
            typelibs = internal / "gi_typelibs"
            if typelibs.is_dir():
                os.environ["GI_TYPELIB_PATH"] = str(typelibs)
            cache = internal / "lib" / "gdk-pixbuf" / "loaders.cache"
            if cache.is_file():
                os.environ["GDK_PIXBUF_MODULE_FILE"] = str(cache)
            fonts = internal / "etc" / "fonts"
            if fonts.is_dir():
                os.environ["FONTCONFIG_PATH"] = str(fonts)
                font_conf = fonts / "fonts.conf"
                if font_conf.is_file():
                    os.environ["FONTCONFIG_FILE"] = str(font_conf)
        candidates += [base / "gtk", base]
    else:
        candidates.append(Path(__file__).resolve().parent.parent / "gtk")

    for candidate in candidates:
        bin_dir = candidate / "bin"
        if not bin_dir.is_dir():
            continue
        try:
            os.add_dll_directory(str(bin_dir))
        except Exception:
            pass
        os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
        typelib = candidate / "lib" / "girepository-1.0"
        if typelib.is_dir():
            os.environ["GI_TYPELIB_PATH"] = str(typelib)
        share = candidate / "share"
        if share.is_dir():
            os.environ["XDG_DATA_DIRS"] = str(share)
        cache = (
            candidate
            / "lib"
            / "gdk-pixbuf-2.0"
            / "2.10.0"
            / "loaders.cache"
        )
        if cache.is_file():
            os.environ["GDK_PIXBUF_MODULE_FILE"] = str(cache)
        fonts = candidate / "etc" / "fonts"
        if fonts.is_dir():
            os.environ["FONTCONFIG_PATH"] = str(fonts)
            font_conf = fonts / "fonts.conf"
            if font_conf.is_file():
                os.environ["FONTCONFIG_FILE"] = str(font_conf)
        break


def virtual_screen_rect():
    """(x, y, ancho, alto) del escritorio virtual completo."""
    user32 = _user32()
    x = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    y = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    width = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    height = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    return (x, y, max(1, width), max(1, height))


def virtual_screen_size():
    _x, _y, width, height = virtual_screen_rect()
    return width, height


def get_pointer_position():
    point = POINT()
    if not _user32().GetCursorPos(ctypes.byref(point)):
        return 0, 0
    return int(point.x), int(point.y)


def _window_rect(hwnd, extended=True):
    rect = RECT()
    if extended:
        try:
            result = _dwm().DwmGetWindowAttribute(
                hwnd,
                DWMWA_EXTENDED_FRAME_BOUNDS,
                ctypes.byref(rect),
                ctypes.sizeof(rect),
            )
            if result == 0:
                return (
                    int(rect.left),
                    int(rect.top),
                    max(1, int(rect.right - rect.left)),
                    max(1, int(rect.bottom - rect.top)),
                )
        except Exception:
            pass
    if not _user32().GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return (
        int(rect.left),
        int(rect.top),
        max(1, int(rect.right - rect.left)),
        max(1, int(rect.bottom - rect.top)),
    )


def _window_title(hwnd):
    user32 = _user32()
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def _is_cloaked(hwnd):
    try:
        cloaked = wintypes.DWORD()
        result = _dwm().DwmGetWindowAttribute(
            hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        return result == 0 and cloaked.value != 0
    except Exception:
        return False


def active_window_rect():
    """(x, y, ancho, alto, titulo) de la ventana activa, o None."""
    hwnd = _user32().GetForegroundWindow()
    if not hwnd:
        return None
    rect = _window_rect(hwnd)
    if rect is None:
        return None
    return (*rect, _window_title(hwnd))


def list_windows():
    """Lista de (x, y, ancho, alto, titulo) de ventanas visibles."""
    user32 = _user32()
    result = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _lparam):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            if user32.GetWindowTextLengthW(hwnd) <= 0:
                return True
            exstyle = user32.GetWindowLongW(hwnd, -20)
            if exstyle & WS_EX_TOOLWINDOW:
                return True
            if _is_cloaked(hwnd):
                return True
            rect = _window_rect(hwnd, extended=False)
            if rect is None or rect[2] < 24 or rect[3] < 24:
                return True
            result.append((*rect, _window_title(hwnd)))
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(callback, 0)
    except Exception:
        pass
    return result


def window_at(x, y):
    """(x, y, ancho, alto) de la ventana raiz bajo un punto, o None."""
    user32 = _user32()
    try:
        hwnd = user32.WindowFromPoint(POINT(int(x), int(y)))
        hwnd = user32.GetAncestor(hwnd, GA_ROOT)
        rect = _window_rect(hwnd, extended=False)
        return rect
    except Exception:
        return None


def capture_region(x, y, width, height):
    """Captura una region de la pantalla como PIL RGBA."""
    from PIL import ImageGrab

    if width <= 0 or height <= 0:
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0))
    try:
        image = ImageGrab.grab(
            bbox=(int(x), int(y), int(x + width), int(y + height)),
            all_screens=True,
        )
        return image.convert("RGBA")
    except Exception:
        return _gdi_capture(x, y, width, height)


def capture_screen(include_cursor=False):
    """Captura todos los monitores como PIL RGBA."""
    from PIL import ImageGrab

    try:
        image = ImageGrab.grab(all_screens=True).convert("RGBA")
    except Exception:
        x, y, width, height = virtual_screen_rect()
        image = _gdi_capture(x, y, width, height)
    if include_cursor:
        x, y, _width, _height = virtual_screen_rect()
        image = composite_cursor(image, (x, y))
    return image


def _gdi_capture(x, y, width, height):
    """Respaldo GDI BitBlt si ImageGrab falla."""
    user32 = _user32()
    gdi32 = _gdi32()
    width = max(1, int(width))
    height = max(1, int(height))
    hdc_screen = user32.GetDC(0)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    bitmap = gdi32.CreateCompatibleBitmap(hdc_screen, width, height)
    old = gdi32.SelectObject(hdc_mem, bitmap)
    try:
        gdi32.BitBlt(hdc_mem, 0, 0, width, height, hdc_screen, int(x), int(y), 0x00CC0020)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0
        buffer = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetDIBits(
            hdc_mem,
            bitmap,
            0,
            height,
            ctypes.cast(buffer, ctypes.c_void_p),
            ctypes.byref(bmi),
            0,
        )
        image = Image.frombuffer(
            "RGBA", (width, height), buffer.raw, "raw", "BGRA", 0, 1
        )
        return image.convert("RGBA")
    finally:
        gdi32.SelectObject(hdc_mem, old)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(0, hdc_screen)


def _cursor_bitmap():
    """Devuelve (imagen RGBA, hotspot, posicion) del cursor actual, o None."""
    try:
        user32 = _user32()
        gdi32 = _gdi32()
        info = CURSORINFO()
        info.cbSize = ctypes.sizeof(info)
        if not user32.GetCursorInfo(ctypes.byref(info)):
            return None
        if not (info.flags & CURSOR_SHOWING) or not info.hCursor:
            return None
        icon = ICONINFO()
        if not user32.GetIconInfo(info.hCursor, ctypes.byref(icon)):
            return None
        width = user32.GetSystemMetrics(SM_CXCURSOR)
        height = user32.GetSystemMetrics(SM_CYCURSOR)
        if width <= 0 or height <= 0:
            return None

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0

        hdc_screen = user32.GetDC(0)
        bits = ctypes.c_void_p()
        bitmap = gdi32.CreateDIBSection(
            hdc_screen, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0
        )
        hdc = gdi32.CreateCompatibleDC(hdc_screen)
        old = gdi32.SelectObject(hdc, bitmap)
        try:
            ctypes.memset(bits.value, 0, width * height * 4)
            gdi32.DrawIconEx(
                hdc, 0, 0, info.hCursor, width, height, 0, None, DI_NORMAL
            )
            data = ctypes.string_at(bits.value, width * height * 4)
            image = Image.frombytes("RGBA", (width, height), data, "raw", "BGRA")
            if image.getchannel("A").getextrema()[1] == 0:
                return None
            return (
                image,
                (int(icon.xHotspot), int(icon.yHotspot)),
                (int(info.ptScreenPos.x), int(info.ptScreenPos.y)),
            )
        finally:
            gdi32.SelectObject(hdc, old)
            gdi32.DeleteObject(bitmap)
            gdi32.DeleteDC(hdc)
            user32.ReleaseDC(0, hdc_screen)
    except Exception:
        return None


def _draw_arrow_cursor(image, x, y):
    """Cursor de respaldo cuando Windows no entrega un bitmap con alfa."""
    draw = ImageDraw.Draw(image)
    points = [
        (x, y),
        (x, y + 18),
        (x + 4, y + 14),
        (x + 7, y + 21),
        (x + 10, y + 20),
        (x + 7, y + 13),
        (x + 13, y + 13),
    ]
    draw.polygon(points, fill=(255, 255, 255, 240), outline=(0, 0, 0, 255))


def composite_cursor(image, geom):
    """Compone el cursor actual sobre ``image`` en coordenadas de ``geom``."""
    try:
        x, y = int(geom[0]), int(geom[1])
        cursor = _cursor_bitmap()
        if cursor is not None:
            cursor_image, hotspot, position = cursor
            px = position[0] - hotspot[0] - x
            py = position[1] - hotspot[1] - y
            image.alpha_composite(cursor_image, (px, py))
            return image
        px, py = get_pointer_position()
        _draw_arrow_cursor(image, px - x, py - y)
    except Exception:
        pass
    return image


def scroll_at(x, y, times=1):
    """Envía rueda hacia abajo en (x, y) y restaura el puntero."""
    try:
        user32 = _user32()
        origin = POINT()
        user32.GetCursorPos(ctypes.byref(origin))
        try:
            user32.SetCursorPos(int(x), int(y))
            for _ in range(max(1, int(times))):
                user32.mouse_event(
                    MOUSEEVENTF_WHEEL, 0, 0, ctypes.c_ulong(-120).value, 0
                )
        finally:
            user32.SetCursorPos(int(origin.x), int(origin.y))
        return True
    except Exception:
        return False
