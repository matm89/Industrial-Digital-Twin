"""Punto de entrada de PyInstaller: el código vive en ``backend/app/desktop.py``."""

import sys

from app.desktop import main

if __name__ == "__main__":
    sys.exit(main())
