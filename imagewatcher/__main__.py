"""Punto de entrada del paquete: python3 -m imagewatcher"""
import os
import sys

if os.name == "nt":
    try:
        from . import win32

        win32.prepare()
    except Exception:
        pass

from . import session  # noqa: E402

session.prepare_platform()

from .app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
