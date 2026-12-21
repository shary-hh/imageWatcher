"""Aplicacion principal: barra de captura, bandeja y orquestacion."""
import logging
import math
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")

from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from . import __app_id__, __app_name__, __version__, capture, session, ui
from .actions import HOTKEY_ACTIONS
from .config import Config, build_auto_save_path
from .editor import EditorWindow
from .hotkeys import (
    HotkeyManager,
    assign_print_key,
    cinnamon_print_conflicts,
    free_cinnamon_bindings,
)
from .memory import trim_memory
from .recorder import open_recorder
from .region import RegionSelector, ask_fixed_size, extract_freehand
from .single_instance import SingleInstance
from .tools import color_picker, whiteboard
from .tools.overlay import OPEN_OVERLAY_MODES, DesktopOverlay
from .welcome import WelcomeWindow

logger = logging.getLogger(__name__)

FAVORITE_TOOLS = [
    ("editor", "Editor de imagenes", "pen"),
    ("recorder", "Grabador de pantalla", "record"),
    ("color", "Selector de color", "color"),
    ("magnifier", "Lupa", "zoom-in"),
    ("ruler", "Regla de pixeles", "ruler"),
    ("crosshair", "Punto de mira", "crosshair"),
    ("protractor", "Transportador", "protractor"),
    ("whiteboard", "Pizarra", "pen"),
    ("color_history", "Historial de colores", "color"),
    ("color_format", "Formato de color", "settings"),
]
FAVORITE_TOOL_MAP = {
    tool_id: (label, kind) for tool_id, label, kind in FAVORITE_TOOLS
}


class CaptureBar(Gtk.Window):
    def __init__(self, app):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.app = app
        self.set_decorated(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(False)
        self.set_resizable(False)
        self.set_title(__app_name__)

        outer = Gtk.EventBox()
        outer.get_style_context().add_class("imagewatcher-bar")
        self.add(outer)

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        box.set_margin_start(6)
        box.set_margin_end(6)
        box.set_margin_top(4)
        box.set_margin_bottom(4)
        outer.add(box)

        box.pack_start(self._brand(), False, False, 4)
        box.pack_start(self._separator(), False, False, 0)

        # Acciones principales, grandes y claras
        for label, kind, callback, tooltip in [
            ("Pantalla", "display", lambda *_: app.do_capture("fullscreen"),
             "Capturar toda la pantalla  (Ctrl+Alt+1)"),
            ("Ventana", "window", lambda *_: app.do_capture("window"),
             "Capturar la ventana activa  (Ctrl+Alt+3)"),
            ("Region", "region", lambda *_: app.do_capture("region"),
             "Seleccionar una region con el raton  (Ctrl+Alt+2)"),
            ("Grabar", "record", lambda *_: app.open_tool("recorder"),
             "Grabar video de la pantalla"),
        ]:
            box.pack_start(ui.glyph_tile(kind, label, tooltip, callback), False, False, 0)

        box.pack_start(
            ui.button(
                icon_name="emblem-favorite",
                tooltip="Herramientas favoritas",
                on_click=lambda *_: app.open_favorites_menu(),
            ),
            False,
            False,
            0,
        )

        self.favorites_sep = self._separator()
        box.pack_start(self.favorites_sep, False, False, 0)
        self.favorites_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        box.pack_start(self.favorites_box, False, False, 0)

        box.pack_start(self._separator(), False, False, 0)
        box.pack_start(self._more_button(), False, False, 0)

        box.pack_start(self._separator(), False, False, 0)
        box.pack_start(ui.button(icon_name="window-close", tooltip="Ocultar en la bandeja",
                                 on_click=lambda *_: self.hide()), False, False, 0)

        outer.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        outer.connect("button-press-event", self._on_press)
        self.connect("delete-event", lambda *args: (self.hide(), True)[1])

        self.show_all()
        self._refresh_favorites()
        self._place()

    def _brand(self):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_margin_start(6)
        box.set_margin_end(8)
        image = ui.make_icon("applications-graphics", 26)
        if image is not None:
            box.pack_start(image, False, False, 0)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        texts.set_valign(Gtk.Align.CENTER)
        name = Gtk.Label(label="imageWatcher", xalign=0)
        name.get_style_context().add_class("brand")
        sub = Gtk.Label(label="Captura y edicion", xalign=0)
        sub.get_style_context().add_class("brand-sub")
        texts.pack_start(name, False, False, 0)
        texts.pack_start(sub, False, False, 0)
        box.pack_start(texts, False, False, 0)
        return box

    def _separator(self):
        return Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)

    def _refresh_favorites(self):
        for child in self.favorites_box.get_children():
            child.destroy()
        ids = self.app.favorite_tool_ids()
        for tool_id in ids:
            label, kind = FAVORITE_TOOL_MAP[tool_id]
            self.favorites_box.pack_start(
                ui.glyph_button(
                    kind,
                    f"Favorito: {label}",
                    on_click=lambda *_, t=tool_id: self.app.open_favorite(t),
                    size=18,
                ),
                False,
                False,
                0,
            )
        visible = bool(ids)
        self.favorites_sep.set_visible(visible)
        self.favorites_box.set_visible(visible)
        self.favorites_box.show_all()

    def _more_button(self):
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        image = ui.glyph_image("more", 22)
        if image is not None:
            content.pack_start(image, False, False, 0)
        caption = Gtk.Label(label="Mas")
        caption.get_style_context().add_class("tile-label")
        content.pack_start(caption, False, False, 0)
        button = Gtk.MenuButton()
        button.add(content)
        button.set_tooltip_text("Mas acciones")

        menu = Gtk.Menu()
        menu.append(
            ui.menu_item(
                "Editor de imagenes", "pen", lambda *_: self.app.open_editor_blank()
            )
        )
        menu.append(self.app._design_tools_menu())
        menu.append(Gtk.SeparatorMenuItem())
        menu.append(self.app._capture_menu(include_primary=False))
        menu.append(self.app._favorites_menu())
        menu.append(Gtk.SeparatorMenuItem())
        menu.append(
            ui.menu_item(
                "Ocultar barra de captura",
                None,
                lambda *_: self.app._set_bar_visible(False),
            )
        )
        menu.append(ui.menu_item("Guia de uso", None, lambda *_: self.app.show_welcome()))
        menu.append(
            ui.menu_item(
                "Preferencias", "settings", lambda *_: self.app.open_preferences()
            )
        )
        menu.show_all()
        button.set_popup(menu)
        return button

    def _place(self):
        display = Gdk.Display.get_default()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        geom = monitor.get_geometry()
        width = self.get_preferred_width()[1]
        self.move(geom.x + max(0, (geom.width - width) // 2), geom.y + 12)

    def _on_press(self, _widget, event):
        if event.button == 3:
            self.app.open_tools_menu()
            return True
        if event.button == 1:
            try:
                self.begin_move_drag(event.button, int(event.x_root), int(event.y_root), event.time)
            except Exception:
                pass
            return False
        return False


class Application:
    def __init__(self):
        ui.install_theme()
        ui.set_app_identity()
        self.config = Config()
        self.hotkeys = HotkeyManager()
        self.editors = []
        self.tool_windows = {}
        self._overlays = {}
        self._last_color = None
        self._escape_grabber = HotkeyManager()
        self._escape_active = False
        self.last_capture = None
        self.notifier = shutil_which("notify-send")
        self.bar = CaptureBar(self)
        if not self.config.get("show_capture_bar", True):
            self.bar.hide()
        self._tray = None
        self._build_tray()
        self._start_hotkeys()

    # -------------------------------------------------------------- tray
    def _build_tray(self):
        self._indicator = None
        self._tray = None
        if session.is_windows():
            # Gtk.StatusIcon no es fiable en el backend Win32; la barra de
            # captura y los atajos globales siguen disponibles.
            return
        if session.is_cinnamon() and not session.is_wayland():
            # En Cinnamon (X11) la bandeja admite Gtk.StatusIcon por XEmbed.
            # AyatanaAppIndicator puede mostrar a la vez el icono SNI y su
            # fallback XEmbed si el watcher SNI aun no esta listo al iniciar
            # sesion, dejando dos iconos duplicados.
            self._build_status_icon()
            return
        if self._build_indicator():
            return
        self._build_status_icon()

    def _build_indicator(self):
        try:
            gi.require_version("AyatanaAppIndicator3", "0.1")
            from gi.repository import AyatanaAppIndicator3 as AppIndicator
        except Exception:
            return False
        try:
            indicator = AppIndicator.Indicator.new(
                __app_id__,
                "accessories-screenshot",
                AppIndicator.IndicatorCategory.APPLICATION_STATUS,
            )
            indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)
            indicator.set_title(__app_name__)
            self._tray_menu = self._build_menu()
            indicator.set_menu(self._tray_menu)
            self._indicator = indicator
            return True
        except Exception:
            self._indicator = None
            return False

    def _build_status_icon(self):
        try:
            icon = Gtk.StatusIcon()
            if ui.has_icon("accessories-screenshot"):
                icon.set_from_icon_name("accessories-screenshot")
            else:
                candidates = []
                if getattr(sys, "frozen", False):
                    candidates.append(Path(sys.executable).resolve().parent / "imagewatcher.ico")
                candidates.append(
                    Path(__file__).resolve().parent.parent
                    / "packaging"
                    / "assets"
                    / "imagewatcher.ico"
                )
                for candidate in candidates:
                    if candidate.exists():
                        icon.set_from_file(str(candidate))
                        break
                else:
                    icon.set_from_icon_name("image-x-generic")
            icon.set_tooltip_text(f"{__app_name__} {__version__}")
            icon.connect("activate", lambda *_: self.bar.present())
            icon.connect("popup-menu", self._show_tray_menu)
            self._tray = icon
        except Exception:
            self._tray = None

    def _show_tray_menu(self, icon, button, activate_time):
        menu = self._build_menu()
        menu.popup(
            None,
            None,
            Gtk.StatusIcon.position_menu,
            icon,
            button,
            activate_time,
        )

    def _design_tools_menu(self, tray=False):
        item = Gtk.MenuItem(label="Herramientas de diseno")
        submenu = Gtk.Menu()
        for label, kind, callback in [
            ("Selector de color", "color", lambda: self.open_tool("color")),
            ("Lupa", "zoom-in", lambda: self.open_tool("magnifier")),
            ("Regla de pixeles", "ruler", lambda: self.open_tool("ruler")),
            ("Punto de mira", "crosshair", lambda: self.open_tool("crosshair")),
            ("Transportador", "protractor", lambda: self.open_tool("protractor")),
            ("Pizarra", "pen", lambda: self.open_tool("whiteboard")),
        ]:
            submenu.append(
                ui.menu_item(label, kind, lambda *_, cb=callback: cb(), tray=tray)
            )
        item.set_submenu(submenu)
        return item

    def _capture_menu(self, include_primary=True, tray=False):
        item = Gtk.MenuItem(label="Capturar")
        submenu = Gtk.Menu()
        entries = []
        if include_primary:
            entries.extend(
                [
                    ("Pantalla completa", "display", lambda: self.do_capture("fullscreen")),
                    ("Ventana activa", "window", lambda: self.do_capture("window")),
                    ("Region", "region", lambda: self.do_capture("region")),
                ]
            )
        entries.extend(
            [
                ("Ventana con desplazamiento", "window", lambda: self.do_capture("scrolling")),
                ("Region fija", "region", lambda: self.do_capture("fixed")),
                ("Captura freehand", "pen", lambda: self.do_capture("freehand")),
                ("Repetir ultima captura", "undo", lambda: self.do_capture("repeat")),
                ("Captura con retardo", "clock", lambda: self.do_capture("delayed")),
                ("Monitor principal", "display", lambda: self.do_capture("monitor")),
            ]
        )
        for label, kind, callback in entries:
            submenu.append(
                ui.menu_item(label, kind, lambda *_, cb=callback: cb(), tray=tray)
            )
        item.set_submenu(submenu)
        return item

    def _tools_category_menu(self, tray=False):
        item = Gtk.MenuItem(label="Herramientas")
        submenu = Gtk.Menu()
        submenu.append(
            ui.menu_item(
                "Editor de imagenes", "pen", lambda *_: self.open_editor_blank(), tray=tray
            )
        )
        submenu.append(
            ui.menu_item(
                "Grabador de pantalla", "record", lambda *_: self.open_tool("recorder"), tray=tray
            )
        )
        submenu.append(Gtk.SeparatorMenuItem())
        submenu.append(self._design_tools_menu(tray=tray))
        submenu.append(Gtk.SeparatorMenuItem())
        submenu.append(self._color_history_menu(tray=tray))
        submenu.append(self._color_format_menu())
        submenu.append(Gtk.SeparatorMenuItem())
        submenu.append(
            ui.menu_item(
                "Ocultar superposiciones", None, lambda *_: self._hide_overlays(), tray=tray
            )
        )
        item.set_submenu(submenu)
        return item

    def _build_menu(self):
        menu = Gtk.Menu()
        menu.append(self._favorites_menu(tray=True))
        menu.append(self._capture_menu(tray=True))
        menu.append(self._tools_category_menu(tray=True))
        menu.append(Gtk.SeparatorMenuItem())
        menu.append(
            ui.menu_item(
                "Mostrar barra de captura",
                None,
                lambda *_: self._set_bar_visible(True, force=True),
                tray=True,
            )
        )
        menu.append(
            ui.menu_item(
                "Ocultar barra de captura",
                None,
                lambda *_: self._set_bar_visible(False),
                tray=True,
            )
        )
        menu.append(Gtk.SeparatorMenuItem())
        menu.append(
            ui.menu_item(
                "Preferencias...", "settings", lambda *_: self.open_preferences(), tray=True
            )
        )
        menu.append(
            ui.menu_item("Guia de uso", None, lambda *_: self.show_welcome(), tray=True)
        )
        menu.append(ui.menu_item("Acerca de", None, lambda *_: self._about(), tray=True))
        menu.append(Gtk.SeparatorMenuItem())
        menu.append(ui.menu_item("Salir", None, lambda *_: self.quit(), tray=True))
        menu.show_all()
        return menu

    # -------------------------------------------------------------- hotkeys
    def _start_hotkeys(self):
        self.hotkeys.set_callbacks(
            {
                "fullscreen": lambda: self.do_capture("fullscreen"),
                "window": lambda: self.do_capture("window"),
                "region": lambda: self.do_capture("region"),
                "fixed": lambda: self.do_capture("fixed"),
                "freehand": lambda: self.do_capture("freehand"),
                "scrolling": lambda: self.do_capture("scrolling"),
                "delayed": lambda: self.do_capture("delayed"),
                "monitor": lambda: self.do_capture("monitor"),
                "repeat": lambda: self.do_capture("repeat"),
                "editor": self.open_editor_blank,
                "recorder": lambda: self.open_tool("recorder"),
                "record_toggle": self.toggle_recorder,
                "record_cancel": self.cancel_recording,
                "color": lambda: self.open_tool("color"),
                "magnifier": lambda: self.open_tool("magnifier"),
                "ruler": lambda: self.open_tool("ruler"),
                "crosshair": lambda: self.open_tool("crosshair"),
                "protractor": lambda: self.open_tool("protractor"),
                "whiteboard": lambda: self.open_tool("whiteboard"),
                "hide_overlays": self._hide_overlays,
                "favorites": self.open_favorites_menu,
                "preferences": self.open_preferences,
                "welcome": self.show_welcome,
                "show_bar": lambda: self._set_bar_visible(True, force=True),
                "hide_bar": lambda: self._set_bar_visible(False),
                "quit": self.quit,
            }
        )
        if self.config.get("hotkeys_enabled", True):
            self.hotkeys.start(self.config.get("hotkeys", {}))
            for failure in self.hotkeys.failures:
                logger.warning("%s", failure)

    # -------------------------------------------------------------- capture
    def _set_bar_visible(self, visible, force=False):
        if visible and not force and not self.config.get("show_capture_bar", True):
            return
        if visible:
            self.bar.show_all()
            self.bar.present()
        else:
            self.bar.hide()

    def _apply_bar_preference(self):
        self._set_bar_visible(
            self.config.get("show_capture_bar", True), force=True
        )

    def do_capture(self, mode):
        self._set_bar_visible(False)
        GLib.timeout_add(220, self._dispatch_capture, mode)

    def _dispatch_capture(self, mode):
        if mode == "delayed":
            delay = max(1, int(self.config.get("delay_seconds", 3)))
            self._notify("imageWatcher", f"Captura en {delay} segundos...")
            GLib.timeout_add_seconds(delay, self._do_capture, "fullscreen")
            return False
        if mode == "repeat" and self.last_capture:
            self._do_capture(
                self.last_capture["mode"],
                self.last_capture.get("rect"),
                self.last_capture.get("points"),
            )
            return False
        self._do_capture(mode)
        return False

    def _do_capture(self, mode, rect=None, points=None):
        try:
            if mode == "freehand" and points:
                image = extract_freehand(capture.capture_screen(), points)
                if image is None:
                    self._notify("Captura freehand", "El trazo era demasiado pequeno")
                    self._set_bar_visible(True)
                    return False
                self.last_capture = {"mode": "freehand", "rect": rect, "points": list(points)}
                self._finish_capture(image)
                return False
            if mode == "region" and rect is None:
                if capture.is_wayland():
                    image = capture.capture_interactive_region()
                    self.last_capture = {"mode": "region"}
                    self._finish_capture(image)
                    return False
                base = capture.capture_screen()
                selector = RegionSelector(
                    base,
                    self._finish_capture,
                    on_cancel=self._on_capture_cancelled,
                    snap_enabled=self.config.get("snap_enabled", True),
                )

                original_accept = selector._finish_accept

                def accept(r):
                    self.last_capture = {"mode": "region", "rect": selector.rect_to_source(r)}
                    original_accept(r)

                selector._finish_accept = accept
                return False
            if mode == "fixed" and rect is None:
                parent = self.bar if self.bar.get_visible() else None
                size = ask_fixed_size(parent, tuple(self.config.get("fixed_region_size", (360, 360))))
                if not size:
                    self._on_capture_cancelled()
                    return False
                self.config["fixed_region_size"] = list(size)
                self.config.save()
                base = capture.capture_screen()
                selector = RegionSelector(
                    base, self._finish_capture,
                    on_cancel=self._on_capture_cancelled,
                    fixed_size=size,
                    snap_enabled=self.config.get("snap_enabled", True),
                    preview_size=capture.region_preview_size(),
                )

                original_accept = selector._finish_accept

                def accept(r):
                    self.last_capture = {"mode": "fixed", "rect": selector.rect_to_source(r)}
                    original_accept(r)

                selector._finish_accept = accept
                return False
            if mode == "freehand" and points is None:
                base = capture.capture_screen()
                selector = RegionSelector(
                    base, self._finish_capture,
                    on_cancel=self._on_capture_cancelled,
                    freehand=True,
                    snap_enabled=self.config.get("snap_enabled", True),
                    preview_size=capture.region_preview_size(),
                )

                original_freehand = selector._finish_freehand

                def finish_freehand():
                    pts = list(selector._freehand_points)
                    bbox = selector._points_bbox(pts)
                    if len(pts) >= 3 and bbox:
                        self.last_capture = {
                            "mode": "freehand",
                            "rect": selector.rect_to_source(bbox),
                            "points": selector.points_to_source(pts),
                        }
                    original_freehand()

                selector._finish_freehand = finish_freehand
                return False
            if mode == "window":
                if capture.is_wayland() and capture.active_window_geometry() is None:
                    self._notify(
                        "Ventana activa",
                        "Wayland no permite detectarla; selecciona la ventana manualmente.",
                    )
                    image = capture.capture_interactive_region()
                    self.last_capture = {"mode": "region"}
                else:
                    image = capture.capture_window(
                        include_cursor=self.config.get("capture_cursor", False)
                    )
                    self.last_capture = {"mode": "window"}
            elif mode == "scrolling":
                if capture.is_wayland() and not (
                    session.which("ydotool") or session.which("wlrctl")
                ):
                    self._notify(
                        "Ventana con desplazamiento",
                        "En Wayland instala ydotool o wlrctl para simular la rueda.",
                    )
                image = capture.capture_scrolling_window(
                    trim_header=self.config.get("scrolling_trim_header", True)
                )
                self.last_capture = {"mode": "scrolling"}
            elif mode == "monitor":
                image = capture.capture_monitor(
                    0,
                    include_panel=self.config.get("capture_panel", True),
                    include_cursor=self.config.get("capture_cursor", False),
                )
                self.last_capture = {"mode": "monitor"}
            elif mode in ("region", "fixed") and rect:
                base = capture.capture_screen()
                image = base.crop((rect[0], rect[1], rect[0] + rect[2], rect[1] + rect[3]))
            else:
                image = capture.capture_screen(
                    include_cursor=self.config.get("capture_cursor", False),
                    include_panel=self.config.get("capture_panel", True),
                )
                self.last_capture = {"mode": "fullscreen"}
            self._finish_capture(image)
        except capture.CaptureCancelled:
            self._on_capture_cancelled()
        except Exception as exc:
            self._notify("Error de captura", str(exc))
            self._set_bar_visible(True)
        return False

    def _on_capture_cancelled(self):
        self._set_bar_visible(True)

    def _finish_capture(self, image):
        if self.config.get("copy_to_clipboard", True):
            try:
                capture.copy_image_to_clipboard(image)
            except Exception:
                pass
        path = None
        if self.config.get("auto_save", False):
            try:
                path = self._auto_save(image)
            except Exception:
                path = None
        if self.config.get("open_editor", True):
            self._open_editor(image, path=path)
            self._set_bar_visible(True)
        else:
            if path:
                self._notify("Captura guardada", os.path.basename(path))
            else:
                self._notify("Captura", "Imagen copiada al portapapeles")
            self._set_bar_visible(True)

    def _auto_save(self, image):
        path = str(build_auto_save_path(self.config))
        fmt = str(self.config.get("save_format", "png")).strip().lower().lstrip(".")
        if fmt in ("jpg", "jpeg"):
            from PIL import Image

            background = Image.new("RGB", image.size, (255, 255, 255))
            background.paste(image, mask=image.getchannel("A"))
            background.save(path, quality=self.config.get("jpeg_quality", 90))
        elif fmt in ("bmp", "gif"):
            image.convert("RGB").save(path)
        elif fmt == "pdf":
            image.convert("RGB").save(path, "PDF", resolution=100.0)
        else:
            image.save(path)
        return path

    # -------------------------------------------------------------- editor
    def _open_editor(self, image, path=None):
        editor = EditorWindow(image, self.config, capture_callback=lambda: self.do_capture("region"))
        if path:
            editor.current_path = path
        editor.connect("destroy", lambda *_: self._forget_editor(editor))
        self.editors.append(editor)
        editor.present()

    def _forget_editor(self, editor):
        if editor in self.editors:
            self.editors.remove(editor)
        try:
            editor.release_resources()
        except Exception:
            pass
        trim_memory()

    def open_editor_blank(self):
        from PIL import Image

        self._open_editor(Image.new("RGBA", (1000, 650), (255, 255, 255, 255)))

    # -------------------------------------------------------------- tools
    def open_tool(self, name):
        if name == "recorder":
            existing = self.tool_windows.get("recorder")
            if existing is not None:
                try:
                    # Puede estar oculto porque la grabacion se inicio con el
                    # atajo global; no hay que crear una segunda ventana.
                    existing.present()
                    return existing
                except Exception:
                    pass
            window = open_recorder(self.config)
            window.connect("destroy", lambda *_: self.tool_windows.pop("recorder", None))
            window.connect("destroy", lambda *_: trim_memory())
            self.tool_windows["recorder"] = window
            return window
        if name in ("color", "palette"):
            window = color_picker.open_color_picker(
                on_pick=self._remember_color,
                color_format=self.config.get("color_format", "hex"),
                history=self.config.get("color_history", []),
                zoom=self.config.get("color_zoom", 11),
            )
            window.connect("destroy", lambda *_: trim_memory())
            return window
        if name == "whiteboard":
            window = whiteboard.open_whiteboard(self.config)
            window.connect("destroy", lambda *_: trim_memory())
            return window
        if name in OPEN_OVERLAY_MODES:
            return self._toggle_overlay(name)
        return None

    def toggle_recorder(self):
        """Atajo global: inicia o detiene la grabacion de pantalla."""
        window = self.tool_windows.get("recorder")
        if window is None:
            window = self.open_tool("recorder")
        if window is not None:
            window.toggle_recording()

    def cancel_recording(self):
        """Atajo global: cancela la grabacion sin guardar el archivo."""
        window = self.tool_windows.get("recorder")
        if window is not None:
            window.cancel_recording()

    def favorite_tool_ids(self):
        valid = set(FAVORITE_TOOL_MAP)
        result = []
        seen = set()
        for tool_id in self.config.get("favorite_tools", []):
            if tool_id in valid and tool_id not in seen:
                seen.add(tool_id)
                result.append(tool_id)
        return result

    def open_favorite(self, tool_id):
        if tool_id == "editor":
            self.open_editor_blank()
        elif tool_id == "color_history":
            self.open_color_history_menu()
        elif tool_id == "color_format":
            self.open_color_format_menu()
        elif tool_id in FAVORITE_TOOL_MAP:
            self.open_tool(tool_id)

    def _favorites_menu(self, tray=False):
        item = Gtk.MenuItem(label="Favoritos")
        submenu = Gtk.Menu()
        ids = self.favorite_tool_ids()
        if not ids:
            empty = Gtk.MenuItem(label="(sin favoritos)")
            empty.set_sensitive(False)
            submenu.append(empty)
        else:
            for tool_id in ids:
                if tool_id == "color_history":
                    submenu.append(self._color_history_menu(tray=tray))
                elif tool_id == "color_format":
                    submenu.append(self._color_format_menu())
                else:
                    label, kind = FAVORITE_TOOL_MAP[tool_id]
                    submenu.append(
                        ui.menu_item(
                            label,
                            kind,
                            lambda *_, t=tool_id: self.open_favorite(t),
                            tray=tray,
                        )
                    )
        submenu.append(Gtk.SeparatorMenuItem())
        manage = Gtk.MenuItem(label="Configurar favoritos...")
        manage.connect("activate", lambda *_: self.open_preferences())
        submenu.append(manage)
        item.set_submenu(submenu)
        return item

    def _popup_menu_item(self, item):
        menu = item.get_submenu()
        menu.show_all()
        if capture.is_wayland():
            menu.popup_at_pointer(None)
            return menu
        try:
            _, x, y = (
                Gdk.Display.get_default()
                .get_default_seat()
                .get_pointer()
                .get_position()
            )
            menu.popup(
                None,
                None,
                lambda *args: (int(x), int(y), True),
                None,
                0,
                Gtk.get_current_event_time(),
            )
        except Exception:
            menu.popup_at_pointer(None)
        return menu

    def open_favorites_menu(self):
        """Abre las herramientas favoritas en la posicion del raton."""
        return self._popup_menu_item(self._favorites_menu())

    def open_color_history_menu(self):
        return self._popup_menu_item(self._color_history_menu())

    def open_color_format_menu(self):
        return self._popup_menu_item(self._color_format_menu())

    # -------------------------------------------------------- overlays (mouse)
    def _toggle_overlay(self, mode):
        overlay = self._overlays.get(mode)
        if overlay is not None and overlay.get_visible():
            overlay.hide()
            overlay.stop()
            self._sync_escape_grab()
            return overlay
        for other, widget in self._overlays.items():
            if other != mode and widget.get_visible():
                widget.hide()
                widget.stop()
        if overlay is None:
            overlay = DesktopOverlay(
                mode, snap_enabled=self.config.get("snap_enabled", True)
            )
            overlay.connect("hide", lambda *_: self._sync_escape_grab())
            self._overlays[mode] = overlay
        else:
            overlay.set_mode(mode)
            overlay.snap_enabled = bool(self.config.get("snap_enabled", True))
            overlay.reset()
            overlay.show_all()
            if overlay.interactive:
                overlay._make_interactive()
                GLib.timeout_add(60, overlay._grab_focus)
            else:
                overlay._make_click_through()
            overlay.start()
        self._sync_escape_grab()
        return overlay

    def _hide_overlays(self):
        for widget in self._overlays.values():
            if widget.get_visible():
                widget.hide()
            widget.stop()
        self._sync_escape_grab()

    def _sync_escape_grab(self):
        """Graba Escape mientras haya superposiciones para cerrarlas.

        En Wayland no existe captura global de teclas sin el portal; las
        superposiciones interactivas ya cierran con Escape al tener el foco.
        """
        if capture.is_wayland():
            if self._escape_active:
                self._escape_grabber.stop()
                self._escape_active = False
            return
        any_visible = any(w.get_visible() for w in self._overlays.values())
        if any_visible and not self._escape_active:
            self._escape_grabber.set_callbacks({"escape": self._hide_overlays})
            self._escape_grabber.start({"escape": "Escape"})
            self._escape_active = True
        elif not any_visible and self._escape_active:
            self._escape_grabber.stop()
            self._escape_active = False

    def open_tools_menu(self):
        """Muestra el menu de herramientas en la posicion del mouse."""
        menu = Gtk.Menu()
        menu.append(self._favorites_menu())
        menu.append(self._capture_menu())
        menu.append(self._tools_category_menu())
        menu.show_all()
        if capture.is_wayland():
            menu.popup_at_pointer(None)
            return menu
        try:
            _, x, y = Gdk.Display.get_default().get_default_seat().get_pointer().get_position()
            menu.popup(
                None, None,
                lambda *args: (int(x), int(y), True),
                None, 0, Gtk.get_current_event_time(),
            )
        except Exception:
            menu.popup_at_pointer(None)
        return menu

    def _color_format_menu(self):
        item = Gtk.MenuItem(label="Formato de color")
        submenu = Gtk.Menu()
        current = str(self.config.get("color_format", "hex")).lower()
        group = None
        for fmt in ("hex", "rgb", "hsl", "hsv", "html", "c++", "delphi"):
            radio = Gtk.RadioMenuItem(label=fmt.upper())
            if group is None:
                group = radio
            else:
                radio.join_group(group)
            if fmt == current:
                radio.set_active(True)
            radio.connect("toggled", self._on_color_format, fmt)
            submenu.append(radio)
        item.set_submenu(submenu)
        return item

    def _on_color_format(self, widget, fmt):
        if widget.get_active():
            self.config["color_format"] = fmt
            self.config.save()
            if self._last_color is not None:
                value = color_picker.format_color(self._last_color, fmt)
                clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
                clipboard.set_text(value, -1)
                clipboard.store()
                logger.info("Color recopiado en formato %s: %s", fmt.upper(), value)
            self._refresh_tray_menu()

    def _remember_color(self, rgb):
        self._last_color = rgb
        hexv = color_picker.format_color(rgb, "hex")
        history = [hexv] + [h for h in self.config.get("color_history", []) if h != hexv]
        self.config["color_history"] = history[:16]
        self.config.save()
        self._refresh_tray_menu()

    def _refresh_tray_menu(self):
        """Reconstruye el menu de la bandeja (historial/formato al dia)."""
        if self._indicator is not None:
            try:
                self._tray_menu = self._build_menu()
                self._indicator.set_menu(self._tray_menu)
            except Exception:
                pass

    def _swatch_pixbuf(self, hexv, size=16):
        from gi.repository import GdkPixbuf

        r, g, b = color_picker._hex_to_rgb(hexv) or (0, 0, 0)
        data = bytes([r, g, b]) * (size * size)
        pixbuf = GdkPixbuf.Pixbuf.new_from_data(
            data, GdkPixbuf.Colorspace.RGB, False, 8, size, size, size * 3
        )
        return pixbuf.copy()

    def _swatch_dot_pixbuf(self, hexv, size=16):
        """Circulo con el color y un anillo neutro, visible en menus claros y oscuros.

        Se usa en el historial. En la bandeja el pixbuf se exporta por
        DBusMenu como `icon-data`, asi que Cinnamon muestra el color real en
        lugar de un caracter de texto monocromo.
        """
        import cairo
        from gi.repository import Gdk

        r, g, b = color_picker._hex_to_rgb(hexv) or (0, 0, 0)
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
        cr = cairo.Context(surface)
        center = size / 2.0
        radius = max(1.0, center - 1.5)
        cr.arc(center, center, radius, 0, 2 * math.pi)
        cr.set_source_rgb(r / 255.0, g / 255.0, b / 255.0)
        cr.fill_preserve()
        cr.set_source_rgba(0.5, 0.5, 0.5, 0.9)
        cr.set_line_width(1.2)
        cr.stroke()
        return Gdk.pixbuf_get_from_surface(surface, 0, 0, size, size)

    def _format_color_value(self, hexv):
        rgb = color_picker._hex_to_rgb(hexv)
        if rgb is None:
            return hexv
        return color_picker.format_color(rgb, self.config.get("color_format", "hex"))

    def _copy_color_hex(self, hexv):
        rgb = color_picker._hex_to_rgb(hexv)
        if rgb is None:
            return
        value = self._format_color_value(hexv)
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(value, -1)
        clipboard.store()
        self._last_color = rgb
        logger.info("Color del historial copiado: %s", value)

    def _clear_color_history(self):
        self.config["color_history"] = []
        self.config.save()
        self._refresh_tray_menu()

    def _color_history_menu(self, tray=False):
        item = Gtk.MenuItem(label="Historial de colores")
        submenu = Gtk.Menu()
        history = self.config.get("color_history", [])
        if not history:
            empty = Gtk.MenuItem(label="(vacio)")
            empty.set_sensitive(False)
            submenu.append(empty)
        else:
            for hexv in history:
                value = self._format_color_value(hexv)
                swatch = self._swatch_dot_pixbuf(hexv)
                if tray:
                    # DBusMenu exporta el pixbuf como `icon-data`; el anillo
                    # gris mantiene visible el color en menus claros.
                    entry = Gtk.ImageMenuItem(label=value)
                    entry.set_image(Gtk.Image.new_from_pixbuf(swatch))
                    entry.set_always_show_image(True)
                else:
                    entry = Gtk.MenuItem()
                    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                    row.pack_start(
                        Gtk.Image.new_from_pixbuf(swatch),
                        False,
                        False,
                        0,
                    )
                    row.pack_start(
                        Gtk.Label(label=value, xalign=0), False, False, 0
                    )
                    entry.add(row)
                entry.connect("activate", lambda *_, h=hexv: self._copy_color_hex(h))
                submenu.append(entry)
            submenu.append(Gtk.SeparatorMenuItem())
            clear = Gtk.MenuItem(label="Limpiar historial")
            clear.connect("activate", lambda *_: self._clear_color_history())
            submenu.append(clear)
        item.set_submenu(submenu)
        return item

    # -------------------------------------------------------------- prefs
    def open_preferences(self):
        PreferencesDialog(self)

    def show_welcome(self):
        existing = getattr(self, "_welcome", None)
        if existing is not None:
            try:
                if existing.get_visible():
                    existing.present()
                    return existing
            except Exception:
                pass
        self._welcome = WelcomeWindow(self)
        self._welcome.present()
        return self._welcome

    def apply_hotkeys(self):
        self.hotkeys.stop()
        self._start_hotkeys()

    # -------------------------------------------------------------- utils
    def _notify(self, title, body):
        if self.notifier:
            try:
                subprocess.Popen([self.notifier, title, body])
                return
            except Exception:
                pass
        print(f"[{title}] {body}")

    def _about(self):
        dialog = Gtk.AboutDialog()
        dialog.set_program_name(__app_name__)
        dialog.set_version(__version__)
        dialog.set_comments("Clon libre inspirado en PicPick para Linux Mint.")
        dialog.run()
        dialog.destroy()

    def present(self):
        """Muestra la instancia existente cuando se vuelve a abrir la app."""
        self._set_bar_visible(True, force=True)
        for window in list(self.editors) + list(self.tool_windows.values()):
            try:
                if window.get_visible():
                    window.present()
            except Exception:
                pass
        existing = getattr(self, "_welcome", None)
        if existing is not None:
            try:
                if existing.get_visible():
                    existing.present()
            except Exception:
                pass

    def _shutdown_tools(self):
        for window in list(self.tool_windows.values()):
            try:
                if hasattr(window, "shutdown"):
                    window.shutdown()
            except Exception:
                pass

    def quit(self):
        if getattr(self, "_quitting", False):
            return
        self._quitting = True
        self.config.save()
        self.hotkeys.stop()
        self._escape_grabber.stop()
        self._shutdown_tools()
        Gtk.main_quit()


def shutil_which(name):
    from shutil import which

    return which(name)


class PreferencesDialog(Gtk.Dialog):
    def __init__(self, app):
        super().__init__(title="Preferencias", transient_for=app.bar, modal=True)
        ui.apply_dark(self)
        self.app = app
        self.config = app.config
        self.set_default_size(580, 560)
        self.add_buttons("Cancelar", Gtk.ResponseType.CANCEL, "Guardar", Gtk.ResponseType.OK)

        notebook = Gtk.Notebook()
        self.get_content_area().add(notebook)

        notebook.append_page(self._general_page(), Gtk.Label(label="General"))
        notebook.append_page(self._save_page(), Gtk.Label(label="Guardado"))
        notebook.append_page(self._hotkeys_page(), Gtk.Label(label="Atajos"))
        notebook.append_page(self._favorites_page(), Gtk.Label(label="Favoritos"))
        notebook.append_page(self._record_page(), Gtk.Label(label="Grabacion"))

        self.show_all()
        if self.run() == Gtk.ResponseType.OK:
            self._apply()
        self.destroy()

    def _general_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_top(12)
        box.set_border_width(8)

        self.open_editor_check = Gtk.CheckButton(label="Abrir el editor tras capturar")
        self.open_editor_check.set_active(self.config.get("open_editor", True))
        box.pack_start(self.open_editor_check, False, False, 0)

        self.clipboard_check = Gtk.CheckButton(label="Copiar siempre al portapapeles")
        self.clipboard_check.set_active(self.config.get("copy_to_clipboard", True))
        box.pack_start(self.clipboard_check, False, False, 0)

        self.cursor_check = Gtk.CheckButton(
            label="Incluir el cursor del raton en las capturas"
        )
        self.cursor_check.set_active(self.config.get("capture_cursor", False))
        self.cursor_check.set_tooltip_text(
            "Se aplica a Pantalla completa, Monitor principal y Ventana activa. "
            "En Wayland depende del portal o de la herramienta de captura."
        )
        box.pack_start(self.cursor_check, False, False, 0)

        self.panel_check = Gtk.CheckButton(
            label="Incluir el panel (barra de menu) del escritorio"
        )
        self.panel_check.set_active(self.config.get("capture_panel", True))
        self.panel_check.set_tooltip_text(
            "Se aplica a Pantalla completa y Monitor principal. Si lo desactivas, "
            "esas capturas recortan la barra del escritorio. La ventana activa y "
            "la seleccion manual de region no cambian."
        )
        box.pack_start(self.panel_check, False, False, 0)

        self.scrolling_trim_check = Gtk.CheckButton(
            label="Recortar la barra fija superior (navegador)"
        )
        self.scrolling_trim_check.set_active(
            self.config.get("scrolling_trim_header", True)
        )
        self.scrolling_trim_check.set_tooltip_text(
            "En Ventana con desplazamiento, quita de la imagen las pestanas y la "
            "barra de direcciones del navegador, y otras barras que no se mueven "
            "al hacer scroll. Tambien puede recortar cabeceras fijas de la pagina."
        )
        box.pack_start(self.scrolling_trim_check, False, False, 0)

        self.show_bar_check = Gtk.CheckButton(label="Mostrar la barra de captura")
        self.show_bar_check.set_active(self.config.get("show_capture_bar", True))
        self.show_bar_check.set_tooltip_text(
            "Si la desactivas, puedes mostrarla desde la bandeja o con un atajo global."
        )
        box.pack_start(self.show_bar_check, False, False, 0)

        self.snap_check = Gtk.CheckButton(label="Activar imanes (seleccion magnetica)")
        self.snap_check.set_active(self.config.get("snap_enabled", True))
        self.snap_check.set_tooltip_text(
            "Acopla las selecciones a bordes de pantalla, ventanas y texto/UI."
        )
        box.pack_start(self.snap_check, False, False, 0)

        zoom_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        zoom_row.pack_start(
            Gtk.Label(label="Zoom del selector de color:"), False, False, 0
        )
        self.color_zoom_spin = Gtk.SpinButton.new_with_range(4, 24, 1)
        self.color_zoom_spin.set_value(int(self.config.get("color_zoom", 11)))
        self.color_zoom_spin.set_tooltip_text(
            "Tamano de cada pixel en la lupa del selector de color."
        )
        zoom_row.pack_start(self.color_zoom_spin, False, False, 0)
        box.pack_start(zoom_row, False, False, 0)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.pack_start(Gtk.Label(label="Segundos de retardo:"), False, False, 0)
        adj = Gtk.Adjustment(value=self.config.get("delay_seconds", 3), lower=1, upper=60, step_increment=1)
        self.delay_spin = Gtk.SpinButton(adjustment=adj)
        row.pack_start(self.delay_spin, False, False, 0)
        box.pack_start(row, False, False, 0)

        fixed_size = self.config.get("fixed_region_size", [360, 360])
        fixed_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        fixed_row.pack_start(Gtk.Label(label="Region fija (ancho x alto):"), False, False, 0)
        self.fixed_width_spin = Gtk.SpinButton.new_with_range(1, 10000, 1)
        self.fixed_width_spin.set_value(max(1, int(fixed_size[0])))
        fixed_row.pack_start(self.fixed_width_spin, False, False, 0)
        fixed_row.pack_start(Gtk.Label(label="x"), False, False, 0)
        self.fixed_height_spin = Gtk.SpinButton.new_with_range(1, 10000, 1)
        self.fixed_height_spin.set_value(max(1, int(fixed_size[1])))
        fixed_row.pack_start(self.fixed_height_spin, False, False, 0)
        box.pack_start(fixed_row, False, False, 0)

        self.autostart_check = Gtk.CheckButton(label="Iniciar al entrar en sesion")
        self.autostart_check.set_active(self._autostart_enabled())
        box.pack_start(self.autostart_check, False, False, 0)
        return box

    def _save_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_top(12)
        box.set_border_width(8)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.dir_button = Gtk.FileChooserButton(title="Carpeta de guardado", action=Gtk.FileChooserAction.SELECT_FOLDER)
        current = Path(self.config.get("save_dir")).expanduser()
        current.mkdir(parents=True, exist_ok=True)
        self.dir_button.set_filename(str(current))
        row.pack_start(Gtk.Label(label="Carpeta:"), False, False, 0)
        row.pack_start(self.dir_button, True, True, 0)
        box.pack_start(row, False, False, 0)

        fmt_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        fmt_row.pack_start(Gtk.Label(label="Formato:"), False, False, 0)
        self.format_combo = Gtk.ComboBoxText()
        for fmt in ("png", "jpg", "bmp", "gif", "pdf"):
            self.format_combo.append_text(fmt)
        self.format_combo.set_active(["png", "jpg", "bmp", "gif", "pdf"].index(self.config.get("save_format", "png")) if self.config.get("save_format", "png") in ("png", "jpg", "bmp", "gif", "pdf") else 0)
        fmt_row.pack_start(self.format_combo, False, False, 0)
        fmt_row.pack_start(Gtk.Label(label="Calidad JPG:"), False, False, 8)
        adj = Gtk.Adjustment(value=self.config.get("jpeg_quality", 90), lower=1, upper=100, step_increment=1)
        self.quality_spin = Gtk.SpinButton(adjustment=adj)
        fmt_row.pack_start(self.quality_spin, False, False, 0)
        box.pack_start(fmt_row, False, False, 0)

        self.autosave_check = Gtk.CheckButton(label="Guardar automaticamente al capturar")
        self.autosave_check.set_active(self.config.get("auto_save", False))
        box.pack_start(self.autosave_check, False, False, 0)

        folder_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        folder_row.pack_start(Gtk.Label(label="Organizar por fecha:"), False, False, 0)
        self.folder_combo = Gtk.ComboBoxText()
        for preset, label in [
            ("none", "Sin subcarpeta"),
            ("day", "Dia (AAAA-MM-DD)"),
            ("month", "Mes (AAAA-MM)"),
            ("year_month_day", "Ano / mes / dia (AAAA/MM/DD)"),
            ("custom", "Personalizado..."),
        ]:
            self.folder_combo.append(preset, label)
        active_folder = self.config.get("save_folder_preset", "none") or "none"
        if active_folder not in ("none", "day", "month", "year_month_day", "custom"):
            active_folder = "none"
        self.folder_combo.set_active_id(active_folder)
        folder_row.pack_start(self.folder_combo, False, False, 0)
        box.pack_start(folder_row, False, False, 0)

        pattern_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        pattern_row.pack_start(Gtk.Label(label="Subcarpeta personalizada:"), False, False, 0)
        self.folder_pattern_entry = Gtk.Entry()
        self.folder_pattern_entry.set_text(
            self.config.get("save_folder_pattern", "%Y/%m/%d") or "%Y/%m/%d"
        )
        self.folder_pattern_entry.set_placeholder_text("%Y/%m/%d")
        self.folder_pattern_entry.set_tooltip_text(
            "Plantilla de fecha para la subcarpeta: %Y ano, %m mes, %d dia, "
            "%H hora, %M minuto. Usa / para crear niveles de carpetas."
        )
        pattern_row.pack_start(self.folder_pattern_entry, True, True, 0)
        box.pack_start(pattern_row, False, False, 0)

        name_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        name_row.pack_start(Gtk.Label(label="Plantilla del nombre:"), False, False, 0)
        self.filename_pattern_entry = Gtk.Entry()
        self.filename_pattern_entry.set_text(
            self.config.get("save_filename_pattern", "captura_%Y%m%d_%H%M%S")
            or "captura_%Y%m%d_%H%M%S"
        )
        self.filename_pattern_entry.set_placeholder_text("captura_%Y%m%d_%H%M%S")
        self.filename_pattern_entry.set_tooltip_text(
            "Plantilla del nombre del archivo sin extension: %Y ano, %m mes, "
            "%d dia, %H hora, %M minuto, %S segundo, %A dia de la semana."
        )
        name_row.pack_start(self.filename_pattern_entry, True, True, 0)
        box.pack_start(name_row, False, False, 0)

        tokens_label = Gtk.Label(
            label=(
                "Tokens de fecha: %Y ano, %m mes, %d dia, %H hora, %M minuto, "
                "%S segundo. Ejemplo: %Y-%m-%d/captura_%H-%M-%S"
            ),
            xalign=0,
        )
        tokens_label.set_line_wrap(True)
        box.pack_start(tokens_label, False, False, 0)

        self.save_preview_label = Gtk.Label(xalign=0)
        self.save_preview_label.set_line_wrap(True)
        self.save_preview_label.set_selectable(True)
        box.pack_start(self.save_preview_label, False, False, 0)

        self.folder_combo.connect("changed", self._on_folder_preset_changed)
        self.dir_button.connect("file-set", self._update_save_preview)
        self.format_combo.connect("changed", self._update_save_preview)
        self.folder_pattern_entry.connect("changed", self._update_save_preview)
        self.filename_pattern_entry.connect("changed", self._update_save_preview)
        self._on_folder_preset_changed()
        return box

    def _on_folder_preset_changed(self, *_args):
        preset = self.folder_combo.get_active_id()
        self.folder_pattern_entry.set_sensitive(preset == "custom")
        self._update_save_preview()

    def _update_save_preview(self, *_args):
        if not hasattr(self, "save_preview_label"):
            return

        class _PreviewConfig:
            def __init__(self, dialog):
                self.dialog = dialog

            def ensure_save_dir(self):
                folder = self.dialog.dir_button.get_filename()
                if not folder:
                    folder = self.dialog.config.get("save_dir", "")
                return Path(folder).expanduser()

            def get(self, key, default=None):
                values = {
                    "save_folder_preset": self.dialog.folder_combo.get_active_id() or "none",
                    "save_folder_pattern": self.dialog.folder_pattern_entry.get_text(),
                    "save_filename_pattern": self.dialog.filename_pattern_entry.get_text(),
                    "save_format": self.dialog.format_combo.get_active_text() or "png",
                }
                return values.get(key, default)

        try:
            preview = build_auto_save_path(_PreviewConfig(self), create=False)
            self.save_preview_label.set_text(f"Ejemplo: {preview}")
        except Exception as exc:
            self.save_preview_label.set_text(f"Ejemplo no valido: {exc}")

    def _hotkeys_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_top(12)
        box.set_border_width(8)

        self.hotkeys_check = Gtk.CheckButton(label="Activar atajos globales")
        self.hotkeys_check.set_active(self.config.get("hotkeys_enabled", True))
        box.pack_start(self.hotkeys_check, False, False, 0)

        box.pack_start(
            Gtk.Label(
                label=(
                    "Formato: modificadores + tecla, p.ej. 'Ctrl+Alt+1', 'ImpPm' o 'Print'.\n"
                    "Si un atajo falla, desactiva el que use Cinnamon en Preferencias del sistema."
                ),
                xalign=0,
            ),
            False,
            False,
            0,
        )

        print_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.print_full_button = Gtk.Button(
            label="Usar Impr Pant para toda la pantalla"
        )
        self.print_full_button.set_tooltip_text(
            "Asigna la tecla Impr Pant (Print) a 'Pantalla completa', incluyendo "
            "el panel y todos los monitores. Al guardar, imageWatcher pedira "
            "permiso para quitar ese atajo a Cinnamon."
        )
        self.print_full_button.connect("clicked", self._use_print_for, "fullscreen")
        print_box.pack_start(self.print_full_button, False, False, 0)

        self.print_window_button = Gtk.Button(
            label="Usar Impr Pant para la ventana activa"
        )
        self.print_window_button.set_tooltip_text(
            "Asigna la tecla Impr Pant (Print) a 'Ventana activa'. La captura "
            "recorta la ventana, sin el panel ni el resto del escritorio."
        )
        self.print_window_button.connect("clicked", self._use_print_for, "window")
        print_box.pack_start(self.print_window_button, False, False, 0)
        box.pack_start(print_box, False, False, 0)

        if session.is_wayland():
            box.pack_start(
                Gtk.Label(
                    label=(
                        "En Wayland los atajos dependen del portal GlobalShortcuts del "
                        "escritorio. Si no esta disponible, configuralos desde el sistema."
                    ),
                    xalign=0,
                ),
                False,
                False,
                0,
            )

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        content.set_margin_end(8)

        self.hotkey_entries = {}
        current_group = None
        grid = None
        row = 0
        hotkeys = self.config.get("hotkeys", {})
        for action, label, group, default in HOTKEY_ACTIONS:
            if group != current_group:
                current_group = group
                heading = Gtk.Label(xalign=0)
                heading.set_markup(f"<b>{group}</b>")
                content.pack_start(heading, False, False, 4)
                grid = Gtk.Grid(column_spacing=10, row_spacing=6)
                content.pack_start(grid, False, False, 0)
                row = 0
            grid.attach(Gtk.Label(label=label + ":", xalign=0), 0, row, 1, 1)
            entry = Gtk.Entry()
            entry.set_text(hotkeys.get(action, default))
            entry.set_placeholder_text("Sin atajo")
            entry.set_tooltip_text(
                "Escribe el atajo o pulsa la combinacion, por ejemplo Ctrl+Alt+C."
            )
            entry.connect("key-press-event", self._on_hotkey_key_press)
            grid.attach(entry, 1, row, 1, 1)
            self.hotkey_entries[action] = entry
            row += 1

        scroller.add(content)
        box.pack_start(scroller, True, True, 0)
        return box

    def _on_hotkey_key_press(self, entry, event):
        """Captura una combinacion de teclas en el campo de atajo."""
        keyval = event.keyval
        if keyval == Gdk.KEY_Escape:
            entry.set_text("")
            return True

        name = Gdk.keyval_name(keyval)
        if not name:
            return False
        modifier_keys = {
            "Control_L", "Control_R", "Alt_L", "Alt_R", "Shift_L", "Shift_R",
            "Super_L", "Super_R", "Meta_L", "Meta_R", "Caps_Lock", "Num_Lock",
            "ISO_Level3_Shift",
        }
        if name in modifier_keys:
            return True

        modifiers = []
        state = event.state
        if state & Gdk.ModifierType.CONTROL_MASK:
            modifiers.append("Ctrl")
        if state & Gdk.ModifierType.MOD1_MASK:
            modifiers.append("Alt")
        if state & Gdk.ModifierType.SHIFT_MASK:
            modifiers.append("Shift")
        if state & Gdk.ModifierType.SUPER_MASK:
            modifiers.append("Super")

        # Sin modificadores se permite escribir el texto a mano. Print es la
        # excepcion util (Impr Pant se suele querer sin modificadores).
        if not modifiers and name != "Print":
            return False

        if len(name) == 1 and name.isalpha():
            name = name.upper()
        entry.set_text("+".join(modifiers + [name]))
        entry.set_position(-1)
        return True

    def _use_print_for(self, _button=None, action="fullscreen"):
        if not self.hotkey_entries or action not in self.hotkey_entries:
            return
        updated = assign_print_key(
            {name: entry.get_text() for name, entry in self.hotkey_entries.items()},
            action,
        )
        for name, spec in updated.items():
            self.hotkey_entries[name].set_text(spec)
        entry = self.hotkey_entries[action]
        entry.set_position(-1)
        entry.grab_focus()

    def _favorites_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_top(12)
        box.set_border_width(8)

        description = Gtk.Label(
            label=(
                "Herramientas que aparecen en la barra de captura y en el "
                "menu Favoritos."
            ),
            xalign=0,
        )
        description.set_line_wrap(True)
        box.pack_start(description, False, False, 0)
        self.favorite_checks = {}
        selected = set(self.config.get("favorite_tools", []))
        for tool_id, label, _kind in FAVORITE_TOOLS:
            check = Gtk.CheckButton(label=label)
            check.set_active(tool_id in selected)
            box.pack_start(check, False, False, 0)
            self.favorite_checks[tool_id] = check
        return box

    def _record_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_top(12)
        box.set_border_width(8)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.pack_start(Gtk.Label(label="FPS de grabacion:"), False, False, 0)
        adj = Gtk.Adjustment(value=self.config.get("record_fps", 25), lower=5, upper=60, step_increment=1)
        self.fps_spin = Gtk.SpinButton(adjustment=adj)
        row.pack_start(self.fps_spin, False, False, 0)
        box.pack_start(row, False, False, 0)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.pack_start(Gtk.Label(label="Formato:"), False, False, 0)
        self.record_format_combo = Gtk.ComboBoxText()
        self.record_format_combo.append("mp4", "MP4 (video)")
        self.record_format_combo.append("gif", "GIF (animacion)")
        active_format = self.config.get("record_format", "mp4")
        self.record_format_combo.set_active_id(
            active_format if active_format in ("mp4", "gif") else "mp4"
        )
        self.record_format_combo.set_tooltip_text(
            "GIF no incluye audio y se graba a un maximo de 15 FPS."
        )
        row.pack_start(self.record_format_combo, False, False, 0)
        box.pack_start(row, False, False, 0)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.pack_start(Gtk.Label(label="Cuenta regresiva (s):"), False, False, 0)
        adj = Gtk.Adjustment(
            value=self.config.get("record_countdown", 3), lower=0, upper=30, step_increment=1
        )
        self.record_countdown_spin = Gtk.SpinButton(adjustment=adj)
        self.record_countdown_spin.set_tooltip_text(
            "Segundos antes de empezar a grabar. 0 desactiva la cuenta."
        )
        row.pack_start(self.record_countdown_spin, False, False, 0)
        box.pack_start(row, False, False, 0)

        self.audio_check = Gtk.CheckButton(label="Grabar audio del sistema")
        self.audio_check.set_active(self.config.get("record_audio", False))
        box.pack_start(self.audio_check, False, False, 0)

        self.record_cursor_check = Gtk.CheckButton(
            label="Mostrar el cursor del raton en los videos"
        )
        self.record_cursor_check.set_active(self.config.get("record_cursor", True))
        self.record_cursor_check.set_tooltip_text(
            "Disponible con ffmpeg (X11) y GNOME Shell. "
            "wf-recorder no permite controlar el cursor."
        )
        box.pack_start(self.record_cursor_check, False, False, 0)
        return box

    def _apply(self):
        self.config["open_editor"] = self.open_editor_check.get_active()
        self.config["copy_to_clipboard"] = self.clipboard_check.get_active()
        self.config["capture_cursor"] = self.cursor_check.get_active()
        self.config["capture_panel"] = self.panel_check.get_active()
        self.config["scrolling_trim_header"] = self.scrolling_trim_check.get_active()
        self.config["show_capture_bar"] = self.show_bar_check.get_active()
        self.config["snap_enabled"] = self.snap_check.get_active()
        self.config["color_zoom"] = int(self.color_zoom_spin.get_value())
        self.config["delay_seconds"] = int(self.delay_spin.get_value())
        self.config["fixed_region_size"] = [
            int(self.fixed_width_spin.get_value()),
            int(self.fixed_height_spin.get_value()),
        ]
        self.config["save_dir"] = self.dir_button.get_filename()
        self.config["save_format"] = self.format_combo.get_active_text() or "png"
        self.config["jpeg_quality"] = int(self.quality_spin.get_value())
        self.config["auto_save"] = self.autosave_check.get_active()
        self.config["save_folder_preset"] = self.folder_combo.get_active_id() or "none"
        self.config["save_folder_pattern"] = (
            self.folder_pattern_entry.get_text().strip() or "%Y/%m/%d"
        )
        self.config["save_filename_pattern"] = (
            self.filename_pattern_entry.get_text().strip()
            or "captura_%Y%m%d_%H%M%S"
        )
        self.config["hotkeys_enabled"] = self.hotkeys_check.get_active()
        for key, entry in self.hotkey_entries.items():
            self.config.data["hotkeys"][key] = entry.get_text().strip()
        self.config["record_fps"] = int(self.fps_spin.get_value())
        self.config["record_audio"] = self.audio_check.get_active()
        self.config["record_cursor"] = self.record_cursor_check.get_active()
        self.config["record_countdown"] = int(self.record_countdown_spin.get_value())
        self.config["record_format"] = (
            self.record_format_combo.get_active_id() or "mp4"
        )
        self.config["favorite_tools"] = [
            tool_id
            for tool_id, _label, _kind in FAVORITE_TOOLS
            if self.favorite_checks[tool_id].get_active()
        ]
        self.config.save()
        self._set_autostart(self.autostart_check.get_active())
        self._apply_hotkeys()
        self.app._apply_bar_preference()
        bar = getattr(self.app, "bar", None)
        if bar is not None:
            bar._refresh_favorites()
        self.app._refresh_tray_menu()

    def _apply_hotkeys(self):
        conflicts = {}
        if self.config.get("hotkeys_enabled", True):
            specs = [
                spec for spec in self.config.data["hotkeys"].values() if spec
            ]
            conflicts = cinnamon_print_conflicts(specs)
        if conflicts and self._confirm_free_cinnamon(conflicts):
            if free_cinnamon_bindings(conflicts):
                app = self.app

                def _reapply():
                    # Cinnamon tarda un instante en soltar la tecla.
                    app.apply_hotkeys()
                    if app.hotkeys.failures:
                        app._notify(
                            "Atajos globales", "; ".join(app.hotkeys.failures)
                        )
                    return False

                GLib.timeout_add(700, _reapply)
                return
            logger.warning(
                "No se pudieron liberar los atajos de Cinnamon: %s", conflicts
            )
        self.app.apply_hotkeys()
        self._show_hotkey_failures()

    def _show_hotkey_failures(self):
        failures = list(getattr(self.app.hotkeys, "failures", []))
        if not failures:
            return
        dialog = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.OK,
            text="No se pudieron registrar todos los atajos",
        )
        dialog.format_secondary_text(
            "\n".join(failures)
            + "\n\nPrueba con otra combinacion o cierra la aplicacion que "
            "los este usando."
        )
        ui.apply_dark(dialog)
        try:
            dialog.run()
        finally:
            dialog.destroy()

    def _confirm_free_cinnamon(self, conflicts):
        combos = sorted({accel for accels in conflicts.values() for accel in accels})
        dialog = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.NONE,
            text="Ese atajo ya esta en uso por Cinnamon",
        )
        dialog.format_secondary_text(
            "Cinnamon usa "
            + ", ".join(combos)
            + " para sus capturas de pantalla. Para que imageWatcher pueda usar "
            "esa tecla hay que quitar ese atajo de Cinnamon.\n\n"
            "¿Quieres liberarlo? Podras volver a asignarlo en Preferencias del "
            "sistema > Teclado > Atajos."
        )
        dialog.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        dialog.add_button("Liberar atajo", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        ui.apply_dark(dialog)
        try:
            return dialog.run() == Gtk.ResponseType.OK
        finally:
            dialog.destroy()

    def _autostart_path(self):
        if session.is_windows():
            appdata = os.environ.get("APPDATA")
            base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
            return (
                base
                / "Microsoft"
                / "Windows"
                / "Start Menu"
                / "Programs"
                / "Startup"
                / f"{__app_id__}.cmd"
            )
        return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "autostart" / f"{__app_id__}.desktop"

    def _autostart_enabled(self):
        return self._autostart_path().exists()

    def _set_autostart(self, enabled):
        path = self._autostart_path()
        if session.is_windows():
            if enabled:
                path.parent.mkdir(parents=True, exist_ok=True)
                if getattr(sys, "frozen", False):
                    target = f'"{sys.executable}"'
                    cwd = str(Path(sys.executable).resolve().parent)
                else:
                    python = Path(sys.executable)
                    pythonw = python.with_name("pythonw.exe")
                    executable = pythonw if pythonw.exists() else python
                    target = f'"{executable}" -m imagewatcher'
                    cwd = str(Path(__file__).resolve().parent.parent)
                path.write_text(
                    "@echo off\r\n"
                    f'cd /d "{cwd}"\r\n'
                    f'start "" {target}\r\n',
                    encoding="utf-8",
                )
            elif path.exists():
                path.unlink()
            return
        if enabled:
            path.parent.mkdir(parents=True, exist_ok=True)
            project = Path(__file__).resolve().parent.parent
            path.write_text(
                "[Desktop Entry]\n"
                "Type=Application\n"
                f"Name={__app_name__}\n"
                f"Exec={sys.executable} -m imagewatcher\n"
                f"Path={project}\n"
                "X-GNOME-Autostart-enabled=true\n",
                encoding="utf-8",
            )
        elif path.exists():
            path.unlink()


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )
    session.prepare_platform()
    if (
        not session.is_windows()
        and not os.environ.get("DISPLAY")
        and not os.environ.get("WAYLAND_DISPLAY")
    ):
        logger.error("Se requiere una sesion grafica X11 o Wayland.")
        return 1
    instance = SingleInstance()
    if not instance.acquire():
        logger.info("imageWatcher ya esta abierto: mostrando la instancia existente.")
        return 0
    app = Application()
    instance.set_callback(lambda _action: app.present())

    def _on_signal(*_args):
        app.quit()
        return False

    for name in ("SIGTERM", "SIGINT"):
        signum = getattr(signal, name, None)
        if signum is None:
            continue
        try:
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signum, _on_signal)
        except Exception:
            pass

    if app.config.get("show_welcome", True):
        app.show_welcome()
    try:
        Gtk.main()
    except KeyboardInterrupt:
        app.quit()
    finally:
        instance.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
