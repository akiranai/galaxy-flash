"""adb wrapper. adb never inherits stdin and its output is always read whole."""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from typing import Literal

from galaxy_flash.firmware import FirmwareError, csc_family_from_config, parse_build, short_model


MAINTENANCE_LINK = "oneui://maintenance-mode"
MAINTENANCE_ACTION = "com.samsung.android.intent.action.ENABLE_MAINTENANCE_MODE"


class PhoneError(Exception):
    pass


@dataclass(frozen=True)
class PhoneInfo:
    model: str
    short_model: str
    ap: str
    bootloader: str
    region: str
    csc_family: str | None
    android: str
    patch: str
    battery: int | None


class Adb:
    def __init__(self, exe: str | None = None, timeout: float = 30):
        self.exe = exe or os.environ.get("ADB", "adb")
        self.timeout = timeout

    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [self.exe, *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=self.timeout,
        )

    def _checked(self, *args: str) -> subprocess.CompletedProcess[str]:
        try:
            return self._run(*args)
        except subprocess.TimeoutExpired as e:
            raise PhoneError("phone did not answer") from e
        except OSError as e:
            raise PhoneError(f"adb not found: {self.exe}") from e

    def state(self) -> Literal["device", "unauthorized", "none", "many"]:
        try:
            out = self._run("devices").stdout
        except (OSError, subprocess.TimeoutExpired):
            return "none"
        states = [
            parts[1]
            for line in out.splitlines()[1:]
            if len(parts := line.split()) >= 2
        ]
        if len(states) > 1:
            return "many"
        if states == ["device"]:
            return "device"
        if states == ["unauthorized"]:
            return "unauthorized"
        return "none"

    def getprop(self, name: str) -> str:
        return self._checked("shell", "getprop", name).stdout.strip()

    def battery(self) -> int | None:
        m = re.search(r"^\s*level:\s*(\d+)", self._checked("shell", "dumpsys", "battery").stdout, re.M)
        return int(m.group(1)) if m else None

    def info(self) -> PhoneInfo:
        model = self.getprop("ro.product.model")
        short = short_model(model)
        ap = self.getprop("ro.build.PDA")
        bootloader = self.getprop("ro.boot.bootloader")
        try:
            parse_build(bootloader, short)
        except FirmwareError:
            bootloader = ap
        try:
            family: str | None = csc_family_from_config(self.getprop("mdc.omc.config_version"))
        except IndexError:
            family = None
        return PhoneInfo(
            model=model,
            short_model=short,
            ap=ap,
            bootloader=bootloader,
            region=self.getprop("ro.csc.sales_code"),
            csc_family=family,
            android=self.getprop("ro.build.version.release"),
            patch=self.getprop("ro.build.version.security_patch"),
            battery=self.battery(),
        )

    def _am_start(self, *intent: str) -> bool:
        """``am start -W`` an intent; True when the phone says it started (whole output read)."""
        r = self._checked("shell", "am", "start", "-W", *intent)
        out = f"{r.stdout or ''}\n{r.stderr or ''}"
        if r.returncode != 0 or re.search(r"^\s*Error", out, re.M):
            return False
        status = re.search(r"^\s*Status:\s*(\S+)", out, re.M)
        return status is None or status.group(1) == "ok"

    def open_maintenance_mode(self) -> bool:
        """Open One UI's Maintenance mode screen. It only opens the screen: turning the mode on
        is the owner's tap on the phone. False when neither the link nor the action started it."""
        for intent in (("-a", "android.intent.action.VIEW", "-d", MAINTENANCE_LINK), ("-a", MAINTENANCE_ACTION)):
            try:
                if self._am_start(*intent):
                    return True
            except PhoneError:
                continue  # a timeout on one way must not skip the other
        return False

    def reboot_download(self) -> None:
        self._checked("reboot", "download")

    def boot_completed(self) -> bool:
        try:
            return self.getprop("sys.boot_completed") == "1"
        except PhoneError:
            return False
