"""Best-effort discovery of a mounted Cardputer wardriving volume."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path


USB_DEVICE_ID = "303a:1001"
WARDIVING_DIR_NAME = "BruceWardriving"


def usb_device_present() -> bool:
    """Return whether lsusb sees the known Cardputer USB mode.

    This is only a hint. Filesystem discovery works even without lsusb or on
    systems where a firmware revision exposes another USB identifier.
    """
    lsusb = shutil.which("lsusb")
    if not lsusb:
        return False
    try:
        result = subprocess.run(
            [lsusb, "-d", USB_DEVICE_ID],
            capture_output=True,
            text=True,
            check=False,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(result.stdout.strip())


def _mount_candidates() -> list[Path]:
    configured = os.environ.get("SMARTWDRIVER_MOUNT_ROOT")
    if configured:
        return [Path(configured).expanduser()]

    candidates = []
    if sys.platform.startswith("linux"):
        user = os.environ.get("USER", "")
        if user:
            candidates.extend((Path("/run/media") / user,
                               Path("/media") / user))
        candidates.extend((Path("/run/media"), Path("/media"), Path("/mnt")))
    elif sys.platform == "darwin":
        candidates.append(Path("/Volumes"))
    elif sys.platform.startswith("win"):
        candidates.extend(Path(f"{letter}:/") for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    return candidates


def _volume_roots(candidate: Path) -> list[Path]:
    if not candidate.exists() or not candidate.is_dir():
        return []
    if (candidate / WARDIVING_DIR_NAME).is_dir():
        return [candidate]
    if candidate.name == WARDIVING_DIR_NAME:
        return [candidate]
    try:
        return [entry for entry in candidate.iterdir() if entry.is_dir()]
    except OSError:
        return []


def find_wardriving_directories() -> list[Path]:
    """Find mounted volumes containing BruceWardriving."""
    configured_dir = os.environ.get("SMARTWDRIVER_WARDRIVING_DIR")
    if configured_dir:
        directory = Path(configured_dir).expanduser()
        return [directory] if directory.is_dir() else []

    found = []
    seen = set()
    for candidate in _mount_candidates():
        for volume in _volume_roots(candidate):
            wardriving = volume / WARDIVING_DIR_NAME
            if wardriving.is_dir():
                resolved = wardriving.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    found.append(resolved)
    return sorted(found)


def _scan_wardriving_files() -> list[Path]:
    """Find WiGLE CSV sessions on mounted wardriving volumes."""
    files = []
    for directory in find_wardriving_directories():
        try:
            files.extend(path for path in directory.glob("*_wardriving.csv")
                         if path.is_file())
        except OSError:
            continue
    return sorted(files)


def find_wardriving_files(timeout: float | None = None) -> list[Path]:
    """Find WiGLE CSV sessions on mounted wardriving volumes.

    Volume discovery may block for a long time when a removable drive is slow,
    sleeping or reconnecting (a stuck FUSE mount can block indefinitely).
    ``timeout`` bounds the scan: if it does not finish in time the call returns
    ``[]`` and the scan continues in the background (daemon thread).
    """
    if timeout is None:
        return _scan_wardriving_files()

    collected = []
    finished = threading.Event()

    def worker() -> None:
        collected.extend(_scan_wardriving_files())
        finished.set()

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    if not finished.wait(timeout):
        print("[device] Volume scan timed out; "
              "skipping Cardputer auto-import this run.",
              file=sys.stderr, flush=True)
        return []
    return collected
