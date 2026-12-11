"""Firmware download: reuse a complete zip, else delegate to the bridge (which resumes)."""

from __future__ import annotations

import threading
import zipfile
from pathlib import Path
from typing import Callable

from galaxy_flash.bridge import Bridge, BridgeError, Cancelled, NoFirmware


class DownloadError(Exception):
    def __init__(self, message: str, retryable: bool):
        super().__init__(message)
        self.retryable = retryable


def _is_complete_zip(path: Path, ap: str) -> bool:
    """Opens as a zip and holds an AP_*.tar.md5 of the requested AP build (checksums come later)."""
    try:
        with zipfile.ZipFile(path) as z:
            return any(
                n.rsplit("/", 1)[-1].startswith("AP_") and n.endswith(".tar.md5") and ap in n
                for n in z.namelist()
            )
    except (zipfile.BadZipFile, OSError):
        return False


def find_complete_zip(outdir: Path, ap: str) -> Path | None:
    """Newest complete zip in outdir for the AP build; other builds' zips are ignored."""
    outdir = Path(outdir)
    if not outdir.is_dir():
        return None
    found = [p for p in outdir.glob("*.zip") if _is_complete_zip(p, ap)]
    return max(found, key=lambda p: p.stat().st_mtime, default=None)


def download_firmware(
    bridge: Bridge,
    model: str,
    region: str,
    version: str,
    outdir: Path,
    on_progress: Callable[[int, int, float, str], None],
    cancel: threading.Event,
) -> Path:
    """Return the decrypted firmware zip in outdir, downloading (and resuming) if needed.

    Raises Cancelled on user cancel (partial data kept), DownloadError otherwise.
    """
    if version.count("/") != 3:
        raise DownloadError(f"bad firmware version format: {version}", retryable=False)
    existing = find_complete_zip(outdir, version.split("/")[0])
    if existing is not None:
        return existing
    try:
        return bridge.download(model, region, version, Path(outdir), on_progress, cancel)
    except Cancelled:
        raise
    except NoFirmware as e:
        raise DownloadError(str(e), retryable=False) from e
    except BridgeError as e:
        if e.code == "bad_file_name":  # the server's answer won't change on a retry
            raise DownloadError(str(e), retryable=False) from e
        if e.code == "crc":
            raise DownloadError(
                "The download was corrupt and will start over.", retryable=True
            ) from e
        raise DownloadError(str(e), retryable=True) from e
