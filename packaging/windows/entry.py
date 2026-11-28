"""Punto de entrada para el empaquetado con PyInstaller (Windows)."""
import os
import sys

if os.name == "nt":
    try:
        from imagewatcher import win32

        win32.prepare()
    except Exception:
        pass

from imagewatcher import session  # noqa: E402

session.prepare_platform()

from imagewatcher.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
