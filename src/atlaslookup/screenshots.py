"""Viewer captures from the camera button, saved as PNGs named by date and time
(each with an anatomy-only twin, <name>_anat.png)."""
from __future__ import annotations

import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_BYTES = 20 * 1024 * 1024


def save_png(data: bytes, folder: Path, now: datetime | None = None) -> Path:
    """Write data to folder/YYYY-MM-DD_HH-MM-SS.png (a _2, _3 ... suffix if that
    second is taken). The name comes from the clock, never from the request."""
    if not data.startswith(PNG_MAGIC):
        raise ValueError("Not a PNG image")
    folder.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H-%M-%S")
    path, n = folder / f"{stamp}.png", 2
    while path.exists():
        path, n = folder / f"{stamp}_{n}.png", n + 1
    path.write_bytes(data)
    return path


STEM = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}(_\d+)?$")


def save_pair(data: bytes, folder: Path, stem: str) -> Path:
    """Write the anatomy-only twin of capture <stem>.png as <stem>_anat.png. The stem
    must name a capture already in folder, so a request can't choose any other path."""
    if not data.startswith(PNG_MAGIC):
        raise ValueError("Not a PNG image")
    if not STEM.match(stem) or not (folder / f"{stem}.png").is_file():
        raise ValueError("No such capture")
    path = folder / f"{stem}_anat.png"
    path.write_bytes(data)
    return path


def reveal(path: Path) -> None:
    """Show the saved file in the file manager (the server runs on the user's own
    machine, bound to 127.0.0.1). Best effort: a missing tool is not an error."""
    if sys.platform == "darwin":
        cmd = ["open", "-R", str(path)]  # Finder, with the file selected
    elif sys.platform == "win32":
        cmd = ["explorer", f"/select,{path}"]
    else:
        cmd = ["xdg-open", str(path.parent)]
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass
