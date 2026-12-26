#!/usr/bin/env python3
"""Root-level CLI entry point used by Sprites 2 scheduled automations.

Usage from any working directory:
    /usr/bin/python3 /home/sprite/tinsel/tinsel.py morning
"""

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.agent import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
