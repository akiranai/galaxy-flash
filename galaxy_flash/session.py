"""The eight update steps. Every safety check before a flash lives here.

Each step is a blocking method returning an ``Outcome``; a Qt layer runs them on a worker
thread. Warnings that need the owner's consent come back as ``ask`` with ``warn`` findings;
the owner's yes is recorded with ``accept(outcome)`` (keys in ``confirmed``) and the step is
called again. A yes is bound to its subject (Ruling R14): it only counts for the phone, firmware
and latest build it was given for, and firmware-scoped yeses are dropped when the zip, phone or
region change. ``flash()`` without ``"flash"`` in ``confirmed`` runs every check and then asks
for the press-and-hold (``Outcome.key == "flash_confirm"``, target in ``flash_target()``); with
it, it flashes and uses the confirm up. Every other step drops a pending ``"flash"`` confirm.
"""

from __future__ import annotations

import errno
import os
import shutil
import threading
import time
import traceback
import zipfile
import zlib
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import IntEnum
from pathlib import Path, PurePosixPath
from typing import Callable, Literal, Sequence

from galaxy_flash.bridge import Bridge, BridgeError, Cancelled, LatestResult, NoFirmware
from galaxy_flash.download import DownloadError, download_firmware
from galaxy_flash.firmware import (
    GIB,
    Build,
    ChecksumError,
    Finding,
    FirmwareError,
    Parts,
    compare_builds,
    csc_family_from_home_csc,
    find_parts,
    firmware_findings,
    parse_build,
    short_model,
    space_needed,
    verify_tar_md5,
)
from galaxy_flash.odin import Odin, odin_pids
from galaxy_flash.phone import Adb, PhoneError, PhoneInfo

UDEV_DIRS = (Path("/etc/udev/rules.d"), Path("/usr/lib/udev/rules.d"))
SAMSUNG_VENDOR = "04e8"
MIN_BATTERY = 50
UNPACK_MARGIN = 256 * 1024 * 1024
COPY_CHUNK = 8 * 1024 * 1024
DISCONNECTED = "Phone disconnected — plug it back in"
MARKER = ".galaxy-flash-unpack"  # written into every folder this app unpacks; only those are deleted
FLASH_CONFIRM = "flash_confirm"  # Outcome.key of the flash step waiting for the hold
FIRMWARE_KEYS = frozenset({"family_unknown", "not_latest", "same", "reunpack", "flash"})
REDOWNLOAD = "Delete and download again"  # offered only for the app's own download
LEFT_POLLS = 2  # polls in a row without the phone on adb before it counts as gone after a reboot
REBOOT_RETRY = 15.0  # seconds before `adb reboot download` is sent again while adb still lists the phone
MAX_REBOOT_RESENDS = 3  # then the owner is asked to use the buttons
ODIN_RUNNING = ("odin4 is still running (from an earlier run?) — wait for it to finish, then Try again. "
                "Leave the phone plugged in.")
LEAVE_DOWNLOAD = "To leave Download mode without flashing, hold Vol Down + Power for about 7 s."

# Step 6's ways into Download mode (the backend offers them; Session returns them in outcomes)
OPT_MAINTENANCE = "Open Maintenance mode"
OPT_ADB_REBOOT = "Reboot to Download mode with adb"
OPT_BUTTONS = "I'll use the buttons"
Method = Literal["adb", "buttons", "maintenance"]

BUTTONS_HELP = (
    "The phone ignored `adb reboot download` ({sends} times). Recent Samsung firmware opens "
    "Download mode only from Maintenance mode. Or use the buttons: power the phone off, then hold "
    "Vol Down + Vol Up while plugging in the USB cable (that is the S24; use the button "
    "combination for your model), and press Vol Up on the warning screen."
)
REFUSED = (
    "The phone refused Download mode (it needs Maintenance mode) and restarted into Android. "
    "Open Maintenance mode, or use the buttons."
)
MAINTENANCE_NEXT = (
    "Maintenance mode is open on the phone. Unlock the phone to see it. The app can't turn it on; "
    "you do, on the phone: turn \"Create log\" off, then turn Maintenance mode on. The phone restarts. Then power it off, "
    "hold Volume Up + Volume Down while plugging in the cable, and press Volume Up on the warning. "
    "The app waits for the phone."
)
MAINTENANCE_FAILED = (
    "The phone didn't open Maintenance mode. Open it by hand: Settings → Battery and device care → "
    "Maintenance mode (\"Create log\" off, then turn it on). Then use the buttons."
)
LEAVE_MAINTENANCE = (
    "If the phone started in Maintenance mode, the app can't see it over USB: exit it "
    "(Settings → Battery and device care → Maintenance mode → Exit)."
)
BACK_IN_ANDROID = "The phone is back in Android; reading it over USB…"
MAINTENANCE_NO_ADB = (
    "The app can open Maintenance mode only while the phone is in Android with USB debugging on. "
    "Unlock it and plug it in, then Retry. Or open it by hand: Settings → Battery and device care → "
    "Maintenance mode, then use the buttons."
)

FIX_ADB = "sudo pacman -S android-tools"
FIX_ODIN = "paru -S odin4-cli"
FIX_JAVA = "sudo pacman -S jdk-openjdk"
FIX_BIFROST = "paru -S bifrost-bin"
FIX_UDEV = (
    "echo 'SUBSYSTEM==\"usb\", ATTR{idVendor}==\"04e8\", MODE=\"0666\", GROUP=\"plugdev\"' "
    "| sudo tee /etc/udev/rules.d/60-odin4.rules && sudo udevadm control --reload-rules "
    "&& sudo udevadm trigger"
)

Status = Literal["done", "warn", "ask", "blocked", "error"]
Progress = Callable[[int, int, float, str], None]


class Step(IntEnum):
    TOOLS = 1
    PHONE = 2
    CHECK = 3
    DOWNLOAD = 4
    VERIFY = 5
    DOWNLOAD_MODE = 6
    FLASH = 7
    BOOT = 8


@dataclass
class Outcome:
    status: Status
    message: str
    findings: list[Finding] = field(default_factory=list)
    options: list[str] = field(default_factory=list)
    retryable: bool = False
    key: str = ""  # reserved question keys: "flash_confirm" (the flash step waits for the hold)
    # warn key -> what this ask is about; accept() binds the yes to it, so a stale outcome
    # can't confirm a newer question
    subjects: dict[str, object] = field(default_factory=dict, compare=False, repr=False)


@dataclass(frozen=True)
class FlashTarget:
    """What a flash would install, for the hold screen (Ruling R15)."""

    build: str  # AP build of the parts
    android: str  # "" when unknown (a picked file that isn't the latest)
    bl_from: int  # the phone's bootloader revision
    bl_to: int  # the firmware's bootloader revision
    one_way: bool  # bl_to > bl_from: no way back to the older firmware
    files: list[str]  # basenames: BL, AP, CP (if any), HOME_CSC


@dataclass
class ManualPhone:
    model: str
    region: str
    ap: str


class _Stop(Exception):
    """Internal: the owner cancelled a long copy or checksum."""


def _cancelled() -> Outcome:
    return Outcome("error", "Cancelled", retryable=True)


def _gb(n: int) -> str:
    return f"{n / GIB:.1f} GB"


def _free_bytes(path: Path) -> int:
    path = Path(path)
    while not path.exists() and path != path.parent:
        path = path.parent
    return shutil.disk_usage(path).free


def _copy_member(src, dst, on_chunk: Callable[[int], None]) -> None:
    while chunk := src.read(COPY_CHUNK):
        dst.write(chunk)
        on_chunk(len(chunk))


def _phone_id(info: PhoneInfo) -> tuple:
    """Everything that makes a phone this phone for the safety checks (not the battery)."""
    return (short_model(info.model), info.ap, info.bootloader, info.csc_family, info.region)


def _stamp(path: Path) -> tuple[int, int, int]:
    """What says a file is still the one that was verified: size, mtime_ns, inode."""
    st = path.stat()
    return (st.st_size, st.st_mtime_ns, st.st_ino)


def state_dir() -> Path:
    env = os.environ.get("GALAXY_FLASH_STATE")
    return Path(env) if env else Path.home() / ".local/state/galaxy-flash"


class Session:
    def __init__(
        self,
        adb: Adb,
        odin: Odin,
        bridge: Bridge,
        downloads: Path,
        log: Callable[[str], None],
        *,
        udev_dirs: Sequence[Path] = UDEV_DIRS,
        java: str | None = "java",
        poll: float = 1.0,
        on_status: Callable[[str], None] | None = None,
        lock_fd: int | None = None,
    ):
        self.adb = adb
        self.odin = odin
        self.bridge = bridge
        self.downloads = Path(downloads)
        self._log_cb = log
        self.udev_dirs = list(udev_dirs)
        self.java = java
        self.poll = poll
        self.on_status = on_status
        self.lock_fd = lock_fd  # the instance lock (main.py); odin4 inherits it (odin.py)

        self.phone: PhoneInfo | None = None
        self._region: str | None = None  # owner's override for the update query (see .region)
        self.latest: LatestResult | None = None
        self.zip_path: Path | None = None
        self._zip_ours = False  # zip_path came from download() (the app's own file to delete)
        self.parts: Parts | None = None
        self.odin_device: str | None = None
        self._verified: dict[Path, tuple[int, int, int]] = {}  # part -> _stamp() taken at verify
        self.confirmed: set[str] = set()
        self.reboot_retry = REBOOT_RETRY
        self._subjects: dict[str, object] = {}  # key -> subject the owner said yes to
        self._manual = False
        self._refused = False  # the phone refused `reboot download` (until it is detected again)
        self._maintenance_opened = False  # the app opened the Maintenance mode screen (same)

        state = state_dir()
        state.mkdir(parents=True, exist_ok=True)
        stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
        self.log_path = state / f"{stamp}.log"
        self.odin_log_path = state / f"{stamp}-odin4.log"  # odin4 writes here, not to a pipe (odin.py)
        self._log_lock = threading.Lock()

    # --- plumbing ----------------------------------------------------------

    def _write_log(self, text: str) -> None:
        with self._log_lock:
            try:
                with self.log_path.open("a", encoding="utf-8") as f:
                    for line in text.splitlines() or [""]:
                        f.write(f"{datetime.now():%H:%M:%S} {line}\n")
            except OSError:
                pass  # a full disk must not take the steps down with it

    def _log(self, text: str) -> None:
        """Never raises: a broken UI callback must not abandon a step (or a running odin4)."""
        self._write_log(text)
        try:
            self._log_cb(text)
        except Exception as e:  # noqa: BLE001
            self._write_log(f"log callback failed: {e!r}")

    def _status(self, text: str) -> None:
        self._log(text)
        if self.on_status is not None:
            try:
                self.on_status(text)
            except Exception as e:  # noqa: BLE001
                self._write_log(f"status callback failed: {e!r}")

    # --- consent (Ruling R14) ------------------------------------------------

    @property
    def region(self) -> str | None:
        return self._region

    @region.setter
    def region(self, value: str | None) -> None:
        if getattr(self, "_region", None) != value:
            self._forget(FIRMWARE_KEYS)
        self._region = value

    def _forget(self, keys) -> None:
        for key in keys:
            if key in self.confirmed:
                self._log(f"forgot accepted warning: {key}")
            self.confirmed.discard(key)
            self._subjects.pop(key, None)

    def _is_confirmed(self, key: str, subject: object) -> bool:
        if key not in self.confirmed:
            return False
        held = self._subjects.get(key)
        if key == "battery":
            # (phone, level): the yes holds for this phone while the level is not lower than accepted;
            # a yes to an unknown level holds only for unknown reads (a known low level asks anew)
            if not (isinstance(held, tuple) and isinstance(subject, tuple) and held[0] == subject[0]):
                return False
            if held[1] is None or subject[1] is None:
                return held[1] is None and subject[1] is None
            return subject[1] >= held[1]
        return held == subject

    def _battery_ask(self, info: PhoneInfo) -> Outcome | None:
        if info.battery is None:  # dumpsys gave no level: fail closed
            return self._ask(
                [Finding("warn", "battery", "Battery level unknown — make sure the phone is charged above "
                                            "50 %; a flash that dies halfway can brick the phone.")],
                "Battery level unknown — make sure the phone is charged above 50 %",
                ["Continue anyway", "Wait and charge"],
                lambda key: (_phone_id(info), None),
            )
        if info.battery >= MIN_BATTERY:
            return None
        return self._ask(
            [Finding("warn", "battery", f"Battery is at {info.battery} %. Charge to 50 % or more "
                                        "first; a flash that dies halfway can brick the phone.")],
            f"Battery is low ({info.battery} %).",
            ["Continue anyway", "Wait and charge"],
            lambda key: (_phone_id(info), info.battery),
        )

    def _run_step(self, step: Step, fn: Callable[[], Outcome]) -> Outcome:
        """Log the outcome; PhoneError → disconnected; nothing escapes silently."""
        try:
            out = fn()
        except PhoneError as e:
            self._log(f"[{step.name}] adb: {e}")
            out = Outcome("error", DISCONNECTED, retryable=True)
        except Exception as e:  # noqa: BLE001 - every failure must reach the owner
            self._log(traceback.format_exc().rstrip())
            out = Outcome("error", f"Unexpected error: {e}", retryable=True)
        self._log(f"[{step.name}] {out.status}: {out.message}")
        for f in out.findings:
            self._log(f"[{step.name}]   {f.level} {f.key}: {f.message}")
        return out

    def accept(self, outcome: Outcome) -> None:
        """Record the owner's yes to every warning in an ``ask``, for the subject it was asked about.

        Never the hold: ``"flash"`` is only set by the press-and-hold itself."""
        for f in outcome.findings:
            if f.level == "warn" and f.key not in ("flash", FLASH_CONFIRM):
                self.confirmed.add(f.key)
                self._subjects[f.key] = outcome.subjects.get(f.key)
                self._log(f"accepted warning: {f.key}")

    def _ask(
        self, findings: list[Finding], message: str, options: list[str], subject: Callable[[str], object],
    ) -> Outcome | None:
        warns = [f for f in findings if f.level == "warn"]
        pending = [f for f in warns if not self._is_confirmed(f.key, subject(f.key))]
        if not pending:
            return None
        return Outcome("ask", message, findings, options, subjects={f.key: subject(f.key) for f in warns})

    # --- 1. tools ----------------------------------------------------------

    def check_tools(self) -> Outcome:
        return self._run_step(Step.TOOLS, self._check_tools)

    def _udev_ok(self) -> bool:
        for folder in self.udev_dirs:
            if not Path(folder).is_dir():
                continue
            for rule in sorted(Path(folder).glob("*.rules")):
                try:
                    if SAMSUNG_VENDOR in rule.read_text(errors="replace").lower():
                        return True
                except OSError:
                    continue
        return False

    def _check_tools(self) -> Outcome:
        missing: list[Finding] = []
        if not shutil.which(self.adb.exe):
            missing.append(Finding("block", "adb", f"adb is missing. Run: {FIX_ADB}"))
        if not shutil.which(self.odin.exe):
            missing.append(Finding("block", "odin4", f"odin4 is missing. Run: {FIX_ODIN}"))
        if not self.java or not shutil.which(self.java):
            missing.append(Finding("block", "java", f"Java is missing. Run: {FIX_JAVA}"))
        if not self._udev_ok():
            missing.append(Finding(
                "block", "udev",
                f"No udev rule for Samsung USB (vendor {SAMSUNG_VENDOR}), odin4 can't reach the "
                f"phone. Run: {FIX_UDEV}",
            ))
        if missing:
            return Outcome("blocked", "\n".join(f.message for f in missing), missing)

        try:
            self.bridge.ensure_built()
        except BridgeError as e:
            if e.code == "compile":  # javac's output is for the log, not the screen
                self._log(str(e))
                return Outcome(
                    "warn",
                    "This Bifrost version doesn't fit the bridge (it doesn't compile; details in the "
                    "log). Download with Bifrost itself, then pick the file.",
                    options=["Open Bifrost", "Pick a file"],
                )
            return Outcome(
                "warn",
                f"Bifrost's engine can't be used ({e}). Install or repair Bifrost ({FIX_BIFROST}), "
                "or pick a firmware file you already have.",
                options=["Pick a file"],
            )
        ok, why = self.bridge.version_check()
        if not ok:
            return Outcome(
                "warn",
                f"This Bifrost version doesn't match the bridge ({why}). Download with Bifrost "
                "itself, then pick the file.",
                options=["Open Bifrost", "Pick a file"],
            )
        return Outcome("done", "All tools are ready.")

    # --- 2. phone ----------------------------------------------------------

    def detect_phone(self, cancel: threading.Event, manual: ManualPhone | None = None) -> Outcome:
        return self._run_step(Step.PHONE, lambda: self._detect_phone(cancel, manual))

    def _manual_phone(self, manual: ManualPhone) -> Outcome:
        short = short_model(manual.model)
        region = manual.region.strip().upper()
        try:
            parse_build(manual.ap, short)
        except FirmwareError:
            return Outcome(
                "blocked",
                f"{manual.ap.strip()!r} is not a build for SM-{short}. Check the AP line in *#1234#.",
            )
        if not (len(region) == 3 and region.isalnum()):
            return Outcome("blocked", f"{manual.region!r} is not a region code (three letters, e.g. DBT).")
        ap = manual.ap.strip().upper()
        self._set_phone(PhoneInfo(
            model=f"SM-{short}", short_model=short, ap=ap, bootloader=ap, region=region,
            csc_family=None, android="", patch="", battery=None,
        ), manual=True)
        return Outcome("done", f"Using SM-{short} on {ap} (entered by hand).")

    def _set_phone(self, info: PhoneInfo, manual: bool) -> None:
        """Another phone than before: every yes, the checked firmware and the update check go."""
        if self.phone is None or _phone_id(self.phone) != _phone_id(info) or self._manual != manual:
            if self.phone is not None:
                self._log(f"phone changed: {self.phone.model} {self.phone.ap} -> {info.model} {info.ap}")
            self._forget(list(self.confirmed))
            self.latest = None
            self.parts = None
            self.odin_device = None
        self.phone = info
        self._manual = manual

    def _detect_phone(self, cancel: threading.Event, manual: ManualPhone | None) -> Outcome:
        self._forget(["flash"])
        self._refused = self._maintenance_opened = False
        if manual is not None:
            return self._manual_phone(manual)
        info: PhoneInfo | None = None
        told = False
        while info is None:
            if cancel.is_set():
                return _cancelled()
            state = self.adb.state()
            if state == "unauthorized":
                return Outcome(
                    "ask",
                    "Allow USB debugging: unlock the phone and tap Allow on the prompt.",
                    options=["Try again"],
                )
            if state == "many":
                return Outcome("ask", "More than one device is connected: unplug the others.",
                               options=["Try again"])
            if state == "device":
                try:
                    info = self.adb.info()
                    break
                except PhoneError as e:
                    self._log(f"adb: {e}")
            if not told:
                self._status("Waiting for the phone over USB (USB debugging on)…")
                told = True
            cancel.wait(self.poll)

        try:
            parse_build(info.ap, info.short_model)
        except FirmwareError:
            return Outcome("blocked", f"{info.model} reports build {info.ap!r}, which isn't a Samsung "
                                      "build string; this phone can't be updated here.")
        self._set_phone(info, manual=False)
        asked = self._battery_ask(info)
        if asked:
            return asked
        return Outcome("done", f"{info.model} on {info.ap}, Android {info.android}, region {info.region}.")

    # --- 3. update check ---------------------------------------------------

    def check_update(self) -> Outcome:
        return self._run_step(Step.CHECK, self._check_update)

    def _check_update(self) -> Outcome:
        self._forget(["flash"])
        phone = self.phone
        if phone is None:
            return Outcome("error", "Connect the phone first.")
        region = (self.region or phone.region).strip().upper()
        try:
            latest = self.bridge.latest(phone.model, region)
        except NoFirmware:
            return Outcome(
                "blocked",
                f"No firmware for {phone.model}/{region} on Samsung's server.",
                options=["Try another region"],
            )
        except BridgeError as e:
            return Outcome("error", f"Update check failed: {e}", retryable=True)
        if self.latest is not None and self.latest.ap != latest.ap:
            self._forget(["not_latest"])
        self.latest = latest
        try:
            new = parse_build(latest.ap, phone.short_model)
        except FirmwareError:
            return Outcome("blocked", f"The server answered with {latest.ap!r}, not a {phone.model} build.")
        current = parse_build(phone.ap, phone.short_model)
        boot = parse_build(phone.bootloader, phone.short_model)
        step = f"{phone.ap} → {new.text} (Android {phone.android or '?'} → {latest.android})"
        if new.bootloader_rev < boot.bootloader_rev:
            return Outcome(
                "blocked",
                f"The latest build {new.text} has bootloader revision {new.bootloader_rev}, lower than "
                f"the phone's {boot.bootloader_rev}; it can't be installed.",
            )
        cmp = compare_builds(new, current)
        if cmp < 0:
            return Outcome(
                "blocked",
                f"The phone runs {phone.ap}, newer than the latest build for {region} ({new.text}).",
                options=["Try another region"],
            )
        if cmp == 0:
            asked = self._ask(
                [Finding("warn", "same", f"The phone already runs {new.text}, the latest build.")],
                f"Up to date: {phone.ap} is the latest build.",
                ["Reinstall anyway", "Quit"],
                lambda key: self._subject(key, new.text),
            )
            if asked:
                return asked
            return Outcome("done", f"Reinstalling {new.text}.")
        return Outcome("done", f"Update available: {step}.")

    # --- 4. download -------------------------------------------------------

    def download(self, on_progress: Progress, cancel: threading.Event) -> Outcome:
        return self._run_step(Step.DOWNLOAD, lambda: self._download(on_progress, cancel))

    def _set_zip(self, path: Path, ours: bool) -> None:
        if self.zip_path != path:
            # "same" stays: it is bound to (phone, build), which a new zip of that build can't change
            self._forget(FIRMWARE_KEYS - {"same"})
        self.zip_path = path
        self._zip_ours = ours
        self.parts = None

    def _download(self, on_progress: Progress, cancel: threading.Event) -> Outcome:
        self._forget(["flash"])
        if self.phone is None or self.latest is None:
            return Outcome("error", "Check for the update first.")
        outdir = self.downloads / self.latest.ap
        free = _free_bytes(outdir)
        if free < space_needed(0):
            return Outcome("blocked", f"Not enough free space in {self.downloads}: {_gb(free)} free.")

        inner = threading.Event()  # set by the owner's cancel or by the space check
        short: list[str] = []
        finished = threading.Event()

        def mirror() -> None:
            while not finished.is_set():
                if cancel.wait(0.1):
                    inner.set()
                    return

        def progress(done: int, total: int, speed: float, phase: str) -> None:
            if phase == "download" and total > 0 and not short and not inner.is_set():
                need = space_needed(total) - done
                have = _free_bytes(outdir)
                if have < need:
                    short.append(
                        f"Not enough free space: the firmware needs about {_gb(need)} more "
                        f"(download + unpack), {_gb(have)} free in {self.downloads}."
                    )
                    inner.set()
                    return
                short.append("")  # checked once
            on_progress(done, total, speed, phase)

        watcher = threading.Thread(target=mirror, daemon=True)
        watcher.start()
        try:
            path = download_firmware(
                self.bridge, self.phone.model, (self.region or self.phone.region).upper(),
                self.latest.version, outdir, progress, inner,
            )
        except Cancelled:
            if short and short[0]:
                return Outcome("blocked", short[0])
            return Outcome("error", "Download cancelled", retryable=True)
        except DownloadError as e:
            return Outcome("error", str(e), retryable=e.retryable)
        except OSError as e:
            if e.errno == errno.ENOSPC:
                return Outcome("blocked", f"The disk is full ({self.downloads}). Free some space and retry.")
            return Outcome("error", f"Download failed: {e}", retryable=True)
        finally:
            finished.set()
            watcher.join()
        self._set_zip(Path(path), ours=True)
        return Outcome("done", f"Firmware ready: {self.zip_path.name}.")

    def redownload(self, on_progress: Progress, cancel: threading.Event) -> Outcome:
        """Delete the app's own damaged download (that zip only), then download again."""
        return self._run_step(Step.DOWNLOAD, lambda: self._redownload(on_progress, cancel))

    def _redownload(self, on_progress: Progress, cancel: threading.Event) -> Outcome:
        self._forget(["flash"])
        zip_path = self.zip_path
        if zip_path is None:  # already deleted (a retry after the new download failed)
            return self._download(on_progress, cancel)
        if not self._zip_ours or not zip_path.resolve().is_relative_to(self.downloads.resolve()):
            return Outcome("blocked", "Only a firmware zip this app downloaded is deleted; this one is "
                                      "yours. Pick another file or download.")
        zip_path.unlink(missing_ok=True)
        self._log(f"deleted the damaged download {zip_path}")
        self.zip_path, self._zip_ours, self.parts = None, False, None
        return self._download(on_progress, cancel)

    def use_file(self, path: Path) -> Outcome:
        return self._run_step(Step.DOWNLOAD, lambda: self._use_file(Path(path)))

    def _use_file(self, path: Path) -> Outcome:
        self._forget(["flash"])
        if not path.is_file() or not zipfile.is_zipfile(path):
            return Outcome("blocked", f"{path.name} is not a firmware zip.")
        self._set_zip(path, ours=False)
        return Outcome("done", f"Using {path.name}.")

    # --- 5. firmware checks ------------------------------------------------

    def verify(self, on_progress: Progress, cancel: threading.Event) -> Outcome:
        return self._run_step(Step.VERIFY, lambda: self._verify(on_progress, cancel))

    def _unpack_dir(self) -> Path:
        assert self.zip_path is not None
        return self.zip_path.parent / self.zip_path.stem

    def _subject(self, key: str, build: str, fw_family: str | None = None) -> object:
        """What a yes to ``key`` is about. "same" is "reinstall build X on this phone" (so the yes
        from the update check carries to that build's zip); the others are bound to the zip too."""
        assert self.phone is not None
        phone = _phone_id(self.phone)
        if key == "same":
            return ("same", phone, build)
        zip_ = str(self.zip_path)
        if key == "family_unknown":
            return (key, phone, zip_, build, fw_family)
        if key == "not_latest":
            return (key, phone, zip_, build, self.latest.ap if self.latest else None)
        return (key, phone, zip_, build)

    def _fw_subject(self, parts: Parts) -> Callable[[str], object]:
        try:
            fw_family: str | None = csc_family_from_home_csc(parts.home_csc.name)
        except IndexError:
            fw_family = None
        return lambda key: self._subject(key, parts.build_text, fw_family)

    def findings(self, parts: Parts, phone: PhoneInfo | None = None) -> list[Finding]:
        """Every firmware safety rule for these parts against the phone (blocks and warnings)."""
        phone = phone or self.phone
        assert phone is not None
        short = phone.short_model
        builds: dict[str, Build] = {}
        for label, path, index in (
            ("BL", parts.bl, 1), ("AP", parts.ap, 1), ("CP", parts.cp, 1), ("HOME_CSC", parts.home_csc, 3),
        ):
            if path is None:
                continue
            text = path.name.split("_")[index] if len(path.name.split("_")) > index else path.name
            try:
                builds[label] = parse_build(text, short)
            except FirmwareError:
                return [Finding("block", "model", f"{path.name} is not firmware for {phone.model}.")]
        if not parts.home_csc.name.startswith("HOME_CSC_"):
            return [Finding("block", "home_csc", "Only HOME_CSC keeps data; refusing another CSC file.")]
        if builds["BL"].text != builds["AP"].text:
            return [Finding("block", "mixed", f"BL ({builds['BL'].text}) and AP ({builds['AP'].text}) "
                                              "come from different builds.")]
        try:
            fw_family = csc_family_from_home_csc(parts.home_csc.name)
        except IndexError:
            return [Finding("block", "family", f"Can't read the CSC family of {parts.home_csc.name}.")]
        latest = None
        if self.latest is not None:
            try:
                latest = parse_build(self.latest.ap, short)
            except FirmwareError:
                latest = None
        out = firmware_findings(
            short_model=short,
            phone_build=parse_build(phone.ap, short),
            phone_bootloader=parse_build(phone.bootloader, short),
            phone_family=phone.csc_family,
            fw_build=builds["AP"],
            fw_family=fw_family,
            latest=latest,
        )
        return [
            replace(f, message=(
                f"The phone's CSC family is unknown, so it can't be checked against this firmware: "
                f"{builds['AP'].text} is for CSC family {fw_family}. Continue only if the phone's "
                f"CSC is {fw_family} (*#06# / Settings → About phone → Software information)."
            )) if f.key == "family_unknown" else f
            for f in out
        ]

    def _remove_unpack(self, folder: Path) -> None:
        """Delete an unpack folder only if this app made it (marker), or it is empty."""
        if (folder / MARKER).is_file():
            shutil.rmtree(folder, ignore_errors=True)
        else:
            try:
                folder.rmdir()
            except OSError:
                pass

    def _members(self, z: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
        """The .tar.md5 entries to unpack; plain CSC_ (a wiping flash) is never unpacked."""
        out = []
        for info in z.infolist():
            if info.is_dir() or not info.filename.endswith(".tar.md5"):
                continue
            rel = PurePosixPath(info.filename.replace("\\", "/"))
            if rel.is_absolute() or ".." in rel.parts or ":" in info.filename:
                raise FirmwareError(f"unsafe path in the zip: {info.filename}")
            if rel.name.startswith("CSC_"):
                continue
            out.append(info)
        return out

    def _unpack(self, folder: Path, on_progress: Progress, cancel: threading.Event) -> Outcome | None:
        """Unpack into folder. Returns an Outcome on failure (folder removed), None on success."""
        assert self.zip_path is not None
        try:
            with zipfile.ZipFile(self.zip_path) as z:
                members = self._members(z)
                total = sum(m.file_size for m in members)
                free = _free_bytes(folder.parent)
                if free < total + UNPACK_MARGIN:
                    return Outcome(
                        "blocked",
                        f"Not enough space to unpack: needs {_gb(total + UNPACK_MARGIN)}, "
                        f"{_gb(free)} free in {folder.parent}.",
                    )
                folder.mkdir()
                (folder / MARKER).write_text(f"unpacked by galaxy-flash from {self.zip_path.name}\n")
                done = 0
                start = time.monotonic()

                def chunk(n: int) -> None:
                    nonlocal done
                    if cancel.is_set():
                        raise _Stop()
                    done += n
                    elapsed = max(time.monotonic() - start, 1e-6)
                    on_progress(done, total, done / elapsed, "unpack")

                for m in members:
                    target = folder.joinpath(*PurePosixPath(m.filename.replace("\\", "/")).parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(m) as src, target.open("wb") as dst:
                        _copy_member(src, dst, chunk)
                if cancel.is_set():
                    raise _Stop()
        except _Stop:
            self._remove_unpack(folder)
            return _cancelled()
        except FirmwareError as e:
            self._remove_unpack(folder)
            return Outcome("blocked", str(e))
        except (zipfile.BadZipFile, EOFError, zlib.error) as e:
            self._remove_unpack(folder)
            return self._damaged(str(e))
        except OSError as e:
            self._remove_unpack(folder)
            if e.errno == errno.ENOSPC:
                return Outcome("blocked", f"Not enough space to unpack in {folder.parent}: the disk is full. "
                                          "The half-unpacked folder was removed.")
            return Outcome("error", f"Unpacking failed: {e}", retryable=True)
        return None

    def _damaged(self, why: str) -> Outcome:
        assert self.zip_path is not None
        if self._zip_ours:
            return Outcome("blocked", f"The firmware zip {self.zip_path} is damaged ({why}).",
                           options=[REDOWNLOAD])
        return Outcome("blocked", f"The firmware zip {self.zip_path} is damaged ({why}). Pick another file "
                                  "or download the firmware.")

    def _verify(self, on_progress: Progress, cancel: threading.Event) -> Outcome:
        self._forget(["flash"])
        if self.phone is None:
            return Outcome("error", "Connect the phone first.")
        if self.zip_path is None:
            return Outcome("error", "Download or pick the firmware first.")
        self.parts = None
        folder = self._unpack_dir()

        if (folder.exists() or folder.is_symlink()) and not (folder / MARKER).is_file():
            return Outcome(
                "blocked",
                f"The folder {folder} is in the way: it has the zip's name but galaxy-flash didn't "
                "unpack it, so it won't touch it. Move or rename it, then verify again.",
            )
        if "reunpack" in self.confirmed:
            ok = self._is_confirmed("reunpack", str(folder))
            self._forget(["reunpack"])  # used once either way
            if ok:
                self._remove_unpack(folder)
        existing = False
        if folder.exists():
            try:
                find_parts(folder)
                existing = True
            except FirmwareError:
                self._remove_unpack(folder)  # a partial unpack from an earlier run
        if not existing:
            failed = self._unpack(folder, on_progress, cancel)
            if failed is not None:
                return failed

        try:
            parts = find_parts(folder)
        except FirmwareError as e:
            self._remove_unpack(folder)
            return Outcome("blocked", f"This isn't a complete firmware package: {e}")

        findings = self.findings(parts)
        blocks = [f for f in findings if f.level == "block"]
        if blocks:
            return Outcome("blocked", " ".join(f.message for f in blocks), findings)
        asked = self._ask(findings, "Check these warnings before going on.", ["Continue anyway", "Quit"],
                          self._fw_subject(parts))
        if asked:
            return asked

        files = [p for p in (parts.bl, parts.ap, parts.cp, parts.home_csc) if p is not None]
        total = sum(p.stat().st_size for p in files)
        base = 0
        start = time.monotonic()

        def checked(done: int, _total: int) -> None:
            if cancel.is_set():
                raise _Stop()
            elapsed = max(time.monotonic() - start, 1e-6)
            on_progress(base + done, total, (base + done) / elapsed, "verify")

        stamps: dict[Path, tuple[int, int, int]] = {}
        for path in files:
            stamps[path] = _stamp(path)  # before reading: a change while checksumming shows later
            try:
                verify_tar_md5(path, checked)
            except _Stop:
                return _cancelled()
            except ChecksumError as e:
                if existing:
                    return Outcome(
                        "ask",
                        f"{e}. The unpacked files from an earlier run look cut short.",
                        [Finding("warn", "reunpack", "Delete the unpacked folder and unpack the zip again.")],
                        ["Unpack again", "Quit"],
                        subjects={"reunpack": str(folder)},
                    )
                self._remove_unpack(folder)
                return self._damaged(str(e))
            base += path.stat().st_size
        self.parts = parts
        self._verified = stamps
        names = ", ".join(p.name.split("_")[0] if not p.name.startswith("HOME_") else "HOME_CSC" for p in files)
        return Outcome("done", f"{parts.build_text}: {names} verified.", findings)

    # --- 6. download mode --------------------------------------------------

    def enter_download_mode(self, method: Method | bool, cancel: threading.Event) -> Outcome:
        """``method``: "adb" (True) sends ``reboot download``, "buttons" (False) waits for the
        owner, "maintenance" opens the Maintenance mode screen and then waits like "buttons"."""
        if method is True or method is False:
            method = "adb" if method else "buttons"
        return self._run_step(Step.DOWNLOAD_MODE, lambda: self._enter_download_mode(method, cancel))

    def _read_phone(self) -> PhoneInfo | None:
        """The phone as adb sees it now; None when it doesn't answer properly (never "same")."""
        try:
            info = self.adb.info()
        except PhoneError as e:
            self._log(f"adb: {e}")
            return None
        if not info.model.strip() or not info.ap.strip():
            self._log("adb: the phone answered without a model/build; not ready yet")
            return None  # dropping off the bus: never treat silence as "same phone"
        return info

    def _other_phone(self, info: PhoneInfo) -> Outcome | None:
        """A refusal when ``info`` is not the phone checked in step 2, else None."""
        assert self.phone is not None
        if short_model(info.model) != self.phone.short_model:
            return Outcome("blocked", f"A different phone ({info.model}) is connected; plug in "
                                      f"the {self.phone.model}.")
        mine, now = _phone_id(self.phone), _phone_id(info)
        same = (mine[:2] == now[:2]) if self._manual else (mine == now)
        if not same:
            return Outcome(
                "blocked",
                f"The connected {info.model} (build {info.ap}, bootloader {info.bootloader}, CSC "
                f"{info.csc_family or '?'}) isn't the phone checked in step 2 ({self.phone.ap}, "
                f"bootloader {self.phone.bootloader}, CSC {self.phone.csc_family or '?'}). "
                "Detect the phone again.",
            )
        return None

    def _recheck_phone(self) -> Outcome | bool:
        """Before the app last acts on the phone over adb (``reboot download``, or opening
        Maintenance mode, after which adb is gone): the same phone, no firmware block, battery.
        True = go, False = not ready yet (retry), Outcome = refuse or ask."""
        assert self.phone is not None and self.parts is not None
        info = self._read_phone()
        if info is None:
            return False
        refused = self._other_phone(info)
        if refused:
            return refused
        blocks = [f for f in self.findings(self.parts, info) if f.level == "block"]
        if blocks:
            return Outcome("blocked", "Refusing: " + " ".join(f.message for f in blocks), blocks)
        asked = self._battery_ask(info)  # a long download can drain it
        if asked:
            return asked
        return True

    def _same_phone_reboot(self) -> Outcome | bool:
        """Re-check the phone; if it is the phone the firmware was checked against, send
        ``reboot download``. True = sent, False = not ready yet (retry), Outcome = refuse."""
        ready = self._recheck_phone()
        if ready is not True:
            return ready
        try:
            self.adb.reboot_download()
        except PhoneError as e:
            self._log(f"adb: {e}")
            return False
        return True

    def _open_maintenance(self) -> Outcome | bool:
        """Re-check the phone, then open the Maintenance mode screen on it. True = opened,
        False = not ready yet (retry), Outcome = refuse, ask, or say how to do it by hand."""
        if self.adb.state() != "device":
            if self._maintenance_opened:
                return True  # opened earlier (say before "Try again"): the phone left adb for it
            return Outcome("blocked", MAINTENANCE_NO_ADB, options=[OPT_BUTTONS])
        ready = self._recheck_phone()
        if ready is not True:
            return ready
        try:
            opened = self.adb.open_maintenance_mode()
        except PhoneError as e:
            self._log(f"adb: {e}")
            opened = False
        if not opened:
            return Outcome("blocked", MAINTENANCE_FAILED, options=[OPT_BUTTONS])
        self._log("opened the Maintenance mode screen on the phone")
        self._maintenance_opened = True
        return True

    def _enter_download_mode(self, method: Method, cancel: threading.Event) -> Outcome:
        self._forget(["flash"])
        if self.phone is None or self.parts is None:
            return Outcome("error", "Verify the firmware first.")
        self.odin_device = None
        sent_at: float | None = None  # last `reboot download`; resent while adb still lists the phone
        sends = 0
        told = False
        lost = False
        left = False  # the phone left adb after a `reboot download` (LEFT_POLLS polls in a row)
        absent = 0  # polls in a row without the phone on adb since the last reboot sent
        reading = False  # told the owner it is back in Android while it can't be read yet
        opened = method != "maintenance"  # the Maintenance mode screen is open (or not needed)
        while True:
            if cancel.is_set():
                return _cancelled()
            devices = self.odin.devices()
            if devices and sent_at is None and self.adb.state() == "device":
                # nothing was rebooted, yet odin4 sees a phone while adb still sees one in Android
                return Outcome("blocked", "Two phones are connected: one in Android and one in Download "
                                          "mode. Unplug the other one, then Try again.")
            if len(devices) == 1:
                self.odin_device = devices[0]
                return Outcome("done", f"Phone in Download mode ({devices[0]}). {LEAVE_DOWNLOAD}")
            if len(devices) > 1:
                return Outcome("ask", "More than one device is in Download mode: unplug the others.",
                               options=["Try again"])
            if not opened:
                done = self._open_maintenance()
                if isinstance(done, Outcome):
                    return done
                if done:
                    opened = True
                    self._status(MAINTENANCE_NEXT)  # adb goes away from here on: that is expected
            elif method == "adb" and self._refused:
                # Retry (or the adb option again) after a refusal: the firmware will refuse again
                return Outcome("ask", REFUSED, options=[OPT_MAINTENANCE, OPT_BUTTONS])
            elif method == "adb":
                state = self.adb.state()
                if state == "device" and left:
                    # It left adb after our reboot and came back in Android: recent firmware shows
                    # a "Reboot device" screen instead of Download mode. Never send it again.
                    info = self._read_phone()
                    if info is None and not reading:
                        reading = True
                        self._status(BACK_IN_ANDROID)
                    if info is not None:
                        refused = self._other_phone(info)
                        if refused:
                            return refused
                        self._log("the phone came back in Android after reboot download: refused")
                        self._refused = True
                        return Outcome("ask", REFUSED, options=[OPT_MAINTENANCE, OPT_BUTTONS])
                elif state == "device":
                    absent = 0  # a blip, not the phone leaving
                    # Still (or again) in Android: the reboot hasn't happened yet. Send it, or
                    # send it again once reboot_retry has passed (adb can drop it silently).
                    if sent_at is None or time.monotonic() - sent_at >= self.reboot_retry:
                        if sends > MAX_REBOOT_RESENDS:
                            self._log(f"the phone ignored reboot download {sends} times; asking for the buttons")
                            return Outcome("blocked", BUTTONS_HELP.format(sends=sends),
                                           options=[OPT_MAINTENANCE, OPT_BUTTONS])
                        sent = self._same_phone_reboot()
                        if isinstance(sent, Outcome):
                            return sent
                        if sent:
                            if sent_at is not None:
                                self._log("the phone is still in Android; sent reboot download again")
                            sent_at = time.monotonic()
                            sends += 1
                elif sent_at is not None:
                    absent += 1
                    left = left or absent >= LEFT_POLLS
                    if left and not told:  # it left adb after our reboot
                        told = True
                        self._status("Rebooting into Download mode…")
                elif not lost:
                    lost = True
                    self._status(DISCONNECTED)
            cancel.wait(self.poll)

    # --- 7. flash ------------------------------------------------------------

    def flash(self, on_line: Callable[[str], None]) -> Outcome:
        return self._run_step(Step.FLASH, lambda: self._flash(on_line))

    def flash_target(self) -> FlashTarget | None:
        """What flash() would install (None until the firmware is verified)."""
        phone, parts = self.phone, self.parts
        if phone is None or parts is None:
            return None
        try:
            to = parse_build(parts.build_text, phone.short_model)
            frm = parse_build(phone.bootloader, phone.short_model)
        except FirmwareError:
            return None
        android = self.latest.android if self.latest is not None and self.latest.ap == to.text else ""
        return FlashTarget(
            build=to.text, android=android, bl_from=frm.bootloader_rev, bl_to=to.bootloader_rev,
            one_way=to.bootloader_rev > frm.bootloader_rev,
            files=[p.name for p in (parts.bl, parts.ap, parts.cp, parts.home_csc) if p is not None],
        )

    def _flash(self, on_line: Callable[[str], None]) -> Outcome:
        held = "flash" in self.confirmed
        self._forget(["flash"])  # one hold, one flash
        if self.phone is None or self.parts is None or self.odin_device is None:
            return Outcome("blocked", "Not ready to flash: verify the firmware and enter Download mode first.")
        parts = self.parts
        for path in (parts.bl, parts.ap, parts.cp, parts.home_csc):
            if path is not None and not path.is_file():
                return Outcome("blocked", f"{path.name} is gone; verify the firmware again.")
        changed = [p.name for p in (parts.bl, parts.ap, parts.cp, parts.home_csc)
                   if p is not None and self._verified.get(p) != _stamp(p)]
        if changed:
            return Outcome("blocked", f"Files changed since they were verified ({', '.join(changed)}). "
                                      "Verify again.")
        findings = self.findings(parts)
        blocks = [f for f in findings if f.level == "block"]
        if blocks:
            return Outcome("blocked", "Refusing to flash: " + " ".join(f.message for f in blocks), findings)
        subject = self._fw_subject(parts)
        unconfirmed = [f for f in findings if f.level == "warn" and not self._is_confirmed(f.key, subject(f.key))]
        if unconfirmed:
            return Outcome("blocked", "Refusing to flash: warnings not accepted.", findings)
        if odin_pids():
            return Outcome("blocked", ODIN_RUNNING)
        devices = self.odin.devices()
        if self.odin_device not in devices:
            if not devices:
                return Outcome(
                    "error",
                    "No phone in Download mode. Put the phone in Download mode and plug it in, "
                    "then Try again.",
                    retryable=True,
                )
            if len(devices) > 1:
                return Outcome("blocked", f"{len(devices)} devices are in Download mode: unplug the other "
                                          "devices, then Try again.")
            # The cable was re-seated (say after a failed flash): the same phone on another USB
            # path. Adopt it; a hold given for the old path doesn't count for it.
            self._log(f"odin4 device changed: {self.odin_device} -> {devices[0]} (adopted; needs a new hold)")
            self.odin_device = devices[0]
            held = False

        if not held:
            target = self.flash_target()
            one_way = " This raises the bootloader: there is no way back." if target and target.one_way else ""
            return Outcome("ask", f"Hold FLASH to install {parts.build_text}.{one_way}",
                           options=["Hold to flash"], key=FLASH_CONFIRM)

        broken: list[Exception] = []

        def line(text: str) -> None:
            # odin4 is running: nothing raised here may stop us reading it to the end.
            self._log(f"odin4: {text}")
            try:
                on_line(text)
            except Exception as e:  # noqa: BLE001
                if not broken:
                    broken.append(e)
                    self._log(f"odin4 line callback failed (flash goes on): {e!r}")

        self._log(f"flashing {parts.build_text} to {self.odin_device}")
        rc = self.odin.flash(parts, self.odin_device, line, output=self.odin_log_path, lock_fd=self.lock_fd)
        if rc == 127:
            return Outcome("error", f"odin4 could not start. Run: {FIX_ODIN}. The phone stays in Download "
                                    f"mode. {LEAVE_DOWNLOAD}", retryable=True)
        if rc != 0:
            return Outcome(
                "error",
                # odin4 ran: the phone must stay in Download mode for Try again, so no hint on
                # how to leave it here (only when odin4 never started, above, or at steps 6 and 8)
                f"Flash failed (odin4 exit {rc}). Leave the phone in Download mode and plugged in, "
                "then Try again; it flashes after a new hold.",
                retryable=True,
            )
        return Outcome("done", f"Flashed {parts.build_text}. The phone is rebooting.")

    # --- 8. first boot ---------------------------------------------------------

    def wait_boot(self, cancel: threading.Event, timeout_s: float = 900) -> Outcome:
        return self._run_step(Step.BOOT, lambda: self._wait_boot(cancel, timeout_s))

    def _wait_boot(self, cancel: threading.Event, timeout_s: float) -> Outcome:
        if self.parts is None:
            return Outcome("error", "Nothing was flashed in this session.")
        expected = self.parts.build_text
        deadline = time.monotonic() + timeout_s
        self._status(f"Waiting for the first boot (can take 15 minutes)… {LEAVE_MAINTENANCE}")
        while time.monotonic() < deadline:
            if cancel.is_set():
                return _cancelled()
            if self.adb.state() == "device" and self.adb.boot_completed():
                try:
                    info = self.adb.info()
                except PhoneError as e:
                    self._log(f"adb: {e}")
                else:
                    if info.ap == expected:
                        self.phone = info
                        return Outcome("done", f"Updated to {info.ap}: Android {info.android}, "
                                               f"security patch {info.patch}.")
                    return Outcome("error", f"The phone booted {info.ap}, not {expected}.", retryable=True)
            cancel.wait(min(self.poll, max(0.0, deadline - time.monotonic())))
        return Outcome(
            "error",
            f"The phone did not finish booting in {timeout_s / 60:g} min. Check it; first boot after an "
            "update can be slow. If it shows the Download mode screen, hold Vol Down + Power for about "
            f"7 s to restart it. {LEAVE_MAINTENANCE}",
            retryable=True,
        )

    def cleanup_unpacked(self) -> None:
        if self.zip_path is None:
            return
        folder = self._unpack_dir()
        if folder.is_dir() and folder != self.zip_path.parent and (folder / MARKER).is_file():
            shutil.rmtree(folder)
            self._log(f"removed {folder}")
        self.parts = None
