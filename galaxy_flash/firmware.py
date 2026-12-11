"""Pure rules for Samsung firmware: build strings, file sets, checksums, safety checks."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

CHUNK = 8 * 1024 * 1024
GIB = 1024**3


class FirmwareError(Exception):
    pass


class ChecksumError(FirmwareError):
    pass


def short_model(model: str) -> str:
    return model.strip().upper().removeprefix("SM-")


def _b36(ch: str) -> int:
    return int(ch, 36)


@dataclass(frozen=True)
class Build:
    text: str
    short_model: str

    @property
    def bootloader_rev(self) -> int:
        return _b36(self.text[len(self.short_model) + 3])

    @property
    def iteration(self) -> str:
        return self.text[len(self.short_model) + 4 :]


def parse_build(text: str, short_model: str) -> Build:
    cleaned = text.strip().upper()
    if not re.fullmatch(rf"{re.escape(short_model)}[A-Z0-9]{{8}}", cleaned):
        raise FirmwareError(f"{text.strip()!r} is not a {short_model} build string")
    return Build(cleaned, short_model)


def compare_builds(a: Build, b: Build) -> int:
    if a.bootloader_rev != b.bootloader_rev:
        return -1 if a.bootloader_rev < b.bootloader_rev else 1
    for x, y in zip(a.iteration, b.iteration):
        if x != y:
            return -1 if _b36(x) < _b36(y) else 1
    return 0


def csc_family_from_config(config_version: str) -> str:
    return config_version.split("_")[2]


def csc_family_from_home_csc(name: str) -> str:
    return name.split("_")[2]


@dataclass(frozen=True)
class Parts:
    bl: Path
    ap: Path
    cp: Path | None
    home_csc: Path

    @property
    def build_text(self) -> str:
        return self.ap.name.split("_")[1]


def _candidates(folder: Path) -> list[Path]:
    found = []
    for path in folder.rglob("*.tar.md5"):
        if len(path.relative_to(folder).parts) <= 3 and path.is_file():
            found.append(path)
    return sorted(found)


def find_parts(folder: Path) -> Parts:
    files = _candidates(folder)

    def pick(prefix: str, required: bool) -> Path | None:
        hits = [f for f in files if f.name.startswith(prefix)]
        if len(hits) > 1:
            raise FirmwareError(f"More than one {prefix} file found: {', '.join(h.name for h in hits)}")
        if not hits and required:
            raise FirmwareError(f"No {prefix} file found in {folder}")
        return hits[0] if hits else None

    bl = pick("BL_", True)
    ap = pick("AP_", True)
    home = pick("HOME_CSC_", True)
    cp = pick("CP_", False)
    assert bl and ap and home
    return Parts(bl=bl, ap=ap, cp=cp, home_csc=home)


def verify_tar_md5(path: Path, on_progress: Callable[[int, int], None] | None = None) -> None:
    size = path.stat().st_size
    with path.open("rb") as f:
        f.seek(max(0, size - 200))
        tail = f.read().replace(b"\x00", b"")
        stripped = tail.rstrip(b"\n")
        nl = stripped.rfind(b"\n")
        line = stripped[nl + 1 :]
        m = re.fullmatch(rb"([0-9a-fA-F]{32})  (.+)", line)
        if not tail.endswith(b"\n") or not m:
            raise ChecksumError(f"{path.name}: no MD5 trailer found")
        expected = m.group(1).decode().lower()
        # The MD5 covers every byte before the trailer line (tar NUL padding included).
        raw_trailer_len = len(line) + 1
        body_len = size - raw_trailer_len
        f.seek(0)
        md5 = hashlib.md5()
        done = 0
        while done < body_len:
            chunk = f.read(min(CHUNK, body_len - done))
            if not chunk:
                break
            md5.update(chunk)
            done += len(chunk)
            if on_progress:
                on_progress(done, body_len)
        if on_progress and body_len == 0:
            on_progress(0, 0)
    if md5.hexdigest() != expected:
        raise ChecksumError(f"{path.name}: checksum mismatch (file is corrupt or incomplete)")


def space_needed(download_bytes: int) -> int:
    return 2 * download_bytes + GIB


@dataclass(frozen=True)
class Finding:
    level: Literal["ok", "warn", "block"]
    key: str
    message: str


def firmware_findings(
    *,
    short_model: str,
    phone_build: Build,
    phone_bootloader: Build,
    phone_family: str | None,
    fw_build: Build,
    fw_family: str,
    latest: Build | None,
) -> list[Finding]:
    out: list[Finding] = []

    if fw_build.short_model != short_model:
        out.append(Finding("block", "model", f"This firmware is for {fw_build.short_model}, not {short_model}."))
        return out
    out.append(Finding("ok", "model", f"Firmware matches model {short_model}."))

    if fw_build.bootloader_rev < phone_bootloader.bootloader_rev:
        out.append(Finding(
            "block", "bootloader",
            f"Firmware bootloader revision {fw_build.bootloader_rev} is older than the phone's "
            f"{phone_bootloader.bootloader_rev}; flashing it would be refused or brick the phone.",
        ))
    else:
        out.append(Finding("ok", "bootloader", "Bootloader revision is not downgraded."))

    cmp_phone = compare_builds(fw_build, phone_build)
    if cmp_phone < 0 and fw_build.bootloader_rev >= phone_bootloader.bootloader_rev:
        out.append(Finding("block", "older", "This firmware is older than what is on the phone."))
    else:
        out.append(Finding("ok", "older", "Firmware is not older than the phone's."))

    if phone_family is None:
        out.append(Finding(
            "warn", "family_unknown",
            "Phone's CSC family is unknown; can't confirm the firmware matches it.",
        ))
    elif phone_family != fw_family:
        out.append(Finding(
            "block", "family",
            f"Firmware is for CSC family {fw_family}, the phone is {phone_family}.",
        ))
    else:
        out.append(Finding("ok", "family", "CSC family matches."))

    if cmp_phone == 0:
        out.append(Finding("warn", "same", "The phone already runs this exact build."))
    else:
        out.append(Finding("ok", "same", "Firmware differs from the installed build."))

    if latest is not None:
        if compare_builds(fw_build, latest) < 0:
            out.append(Finding("warn", "not_latest", f"A newer build exists: {latest.text}."))
        else:
            out.append(Finding("ok", "not_latest", "This is the latest known build."))
    return out
