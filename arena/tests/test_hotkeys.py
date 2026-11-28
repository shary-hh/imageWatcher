"""Pruebas de los atajos globales."""
import pytest

from imagewatcher.actions import HOTKEY_ACTIONS, HOTKEY_DEFAULTS
from imagewatcher.hotkeys import HotkeyManager


def test_actions_registry_is_complete():
    names = [action for action, _label, _group, _default in HOTKEY_ACTIONS]
    assert len(names) >= 20
    assert len(names) == len(set(names))
    assert set(names) == set(HOTKEY_DEFAULTS)
    for action in (
        "fullscreen", "window", "region", "fixed", "freehand", "scrolling",
        "delayed", "monitor", "repeat", "editor", "recorder", "color",
        "magnifier", "ruler", "crosshair", "protractor", "whiteboard",
        "hide_overlays", "favorites", "preferences", "welcome", "show_bar",
        "hide_bar", "quit",
    ):
        assert action in HOTKEY_DEFAULTS


def test_parse_modifiers_and_key():
    manager = HotkeyManager()
    assert manager._parse("Ctrl+Alt+1") == (0x0004 | 0x0008, "1")
    assert manager._parse("Print") == (0, "Print")
    assert manager._parse("ImpPm") == (0, "Print")
    assert manager._parse("Shift+Impr Pant") == (0x0001, "Print")
    assert manager._parse("Shift+Alt+P") == (0x0001 | 0x0008, "p")
    assert manager._parse("") is None


def test_windows_hotkey_mapping():
    from imagewatcher.hotkeys import windows_hotkey

    assert windows_hotkey("Ctrl+Alt+1") == (0x0002 | 0x0001, 0x31)
    assert windows_hotkey("Print") == (0, 0x2C)
    assert windows_hotkey("Shift+F2") == (0x0004, 0x71)
    assert windows_hotkey("") is None


def test_parse_cinnamon_accelerator():
    from imagewatcher.hotkeys import parse_accelerator, parse_hotkey

    assert parse_hotkey("ImpPm") == (0, "Print")
    assert parse_accelerator("Print") == (0, "Print")
    assert parse_accelerator("<Alt>Print") == (0x0008, "Print")
    assert parse_accelerator("<Control><Shift>Print") == (0x0004 | 0x0001, "Print")


def test_assign_print_key_moves_between_actions():
    from imagewatcher.hotkeys import assign_print_key

    specs = {"fullscreen": "Ctrl+Alt+1", "window": "Print", "region": "Ctrl+Alt+2"}
    updated = assign_print_key(specs, "fullscreen")
    assert updated["fullscreen"] == "Print"
    assert updated["window"] == ""
    assert updated["region"] == "Ctrl+Alt+2"
    # No muta el diccionario original.
    assert specs["window"] == "Print"


def test_assign_print_key_keeps_modified_variants():
    from imagewatcher.hotkeys import assign_print_key

    specs = {"fullscreen": "", "window": "", "region": "Shift+Print"}
    updated = assign_print_key(specs, "fullscreen")
    assert updated == {
        "fullscreen": "Print",
        "window": "",
        "region": "Shift+Print",
    }


def test_cinnamon_conflicts_only_apply_to_cinnamon(monkeypatch):
    from imagewatcher import hotkeys as hotkeys_module

    monkeypatch.setattr(hotkeys_module.session, "is_cinnamon", lambda: False)
    assert hotkeys_module.cinnamon_print_conflicts(["Print"]) == {}


class _FakeSettings:
    def __init__(self, values):
        self.values = values
        self.synced = False

    def get_strv(self, key):
        return list(self.values.get(key, []))

    def set_strv(self, key, value):
        self.values[key] = list(value)

    def sync(self):
        self.synced = True


def test_detect_and_free_cinnamon_print(monkeypatch):
    from imagewatcher import hotkeys as hotkeys_module

    fake = _FakeSettings(
        {
            "screenshot": ["Print", "<Super>s"],
            "window-screenshot": ["<Alt>Print"],
        }
    )
    monkeypatch.setattr(hotkeys_module, "cinnamon_settings", lambda: fake)

    conflicts = hotkeys_module.cinnamon_print_conflicts(["ImpPm"])
    assert conflicts == {"screenshot": ["Print"]}

    assert hotkeys_module.free_cinnamon_bindings(conflicts) is True
    assert fake.values["screenshot"] == ["<Super>s"]
    assert fake.values["window-screenshot"] == ["<Alt>Print"]
    assert fake.synced is True


def test_preferences_lists_every_hotkey_action(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from gi.repository import Gtk

    from imagewatcher import app as app_module
    from imagewatcher import config as config_module
    from imagewatcher.config import Config

    monkeypatch.setattr(config_module, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config_module, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(
        app_module.Gtk.Dialog, "run", lambda self: Gtk.ResponseType.CANCEL
    )

    dialog = app_module.PreferencesDialog(SimpleNamespace(config=Config(), bar=None))
    expected = {action for action, _label, _group, _default in HOTKEY_ACTIONS}
    assert set(dialog.hotkey_entries) == expected
    assert dialog.show_bar_check.get_active() is True
    assert dialog.snap_check.get_active() is True
    assert dialog.color_zoom_spin.get_value() == 11
    assert dialog.favorite_checks["color"].get_active() is True
    assert dialog.favorite_checks["magnifier"].get_active() is True
    assert dialog.favorite_checks["protractor"].get_active() is False
    assert "color_history" in dialog.favorite_checks
    assert "color_format" in dialog.favorite_checks
    assert dialog.favorite_checks["color_history"].get_active() is False
    assert dialog.favorite_checks["color_format"].get_active() is False


def test_hotkey_entry_records_key_combination(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from gi.repository import Gdk, Gtk

    from imagewatcher import app as app_module
    from imagewatcher import config as config_module
    from imagewatcher.config import Config

    monkeypatch.setattr(config_module, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config_module, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(
        app_module.Gtk.Dialog, "run", lambda self: Gtk.ResponseType.CANCEL
    )
    dialog = app_module.PreferencesDialog(SimpleNamespace(config=Config(), bar=None))
    entry = dialog.hotkey_entries["color"]
    event = SimpleNamespace(
        keyval=Gdk.KEY_c,
        state=Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK,
    )
    assert dialog._on_hotkey_key_press(entry, event) is True
    assert entry.get_text() == "Ctrl+Alt+C"
    dialog.destroy()


def test_grab_and_release():
    manager = HotkeyManager()
    manager.set_callbacks({"fullscreen": lambda: None})
    manager.start(
        {
            "fullscreen": "Ctrl+Alt+1",
            "region": "Ctrl+Alt+2",
            "window": "Ctrl+Alt+3",
            "repeat": "Ctrl+Alt+4",
        }
    )
    manager.stop()
    assert isinstance(manager.failures, list)


def test_reports_conflict_without_crashing():
    first = HotkeyManager()
    first.start({"fullscreen": "Ctrl+Alt+8"})
    second = HotkeyManager()
    second.start({"fullscreen": "Ctrl+Alt+8"})
    try:
        # La segunda instancia no debe reventar; puede reportar conflicto.
        assert isinstance(second.failures, list)
    finally:
        first.stop()
        second.stop()
