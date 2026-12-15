"""The compiled application's entry point (ADR-0009); ``installer/build.py`` gives it to Nuitka."""

from __future__ import annotations

from stokes.app.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
