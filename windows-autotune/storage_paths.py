r"""Persistent controller data path across source and PyInstaller launches.

Source runs retain the existing windows-autotune/data directory. Windows
bundles use %LOCALAPPDATA%\NerdQAxeController\data so installation upgrades,
temporary extraction, and read-only program folders do not erase baselines.
"""
import os
from pathlib import Path
import sys


def data_dir():
    if getattr(sys, "frozen", False):
        base = os.environ.get("LOCALAPPDATA")
        if not base:
            # This path is a fallback only for unusual installations.
            base = str(Path.home() / ".nerdqaxe")
        root = Path(base) / "NerdQAxeController" / "data"
    else:
        root = Path(__file__).resolve().parent / "data"
    root.mkdir(parents=True, exist_ok=True)
    return root
