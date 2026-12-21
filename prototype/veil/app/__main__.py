"""Start the app: `python -m veil.app`. With arguments, the same executable runs the veil CLI
(`Veil.exe proxy ...`), which the build's smoke test uses."""

from __future__ import annotations

import os
import sys


def _log_to_file() -> None:
    """A windowed Windows executable has no console: veil's messages go to app.log."""
    if sys.stderr is None or sys.stdout is None:
        from .. import state
        f = open(os.path.join(state.home(), "app.log"), "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or f
        sys.stderr = sys.stderr or f


def main() -> int:
    _log_to_file()
    if len(sys.argv) > 1:
        from ..cli import main as cli
        return cli()
    from .core import Core
    from .window import Window
    Window(Core()).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
