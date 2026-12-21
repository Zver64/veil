"""PyInstaller entry point for veil.exe."""
import sys

from veil.cli import main

if __name__ == "__main__":
    sys.exit(main())
