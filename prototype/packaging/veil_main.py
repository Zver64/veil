"""PyInstaller entry point for Veil.exe: the window, or the veil CLI when given arguments."""
import sys

from veil.app.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
