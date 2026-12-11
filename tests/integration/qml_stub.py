"""A stand-in for galaxy_flash.backend.Backend (Task 6) with the same QML surface.

Used by the QML load test and by qml_shots.py; it does no work, it only holds state.
"""
from __future__ import annotations

from PySide6.QtCore import Property, QObject, Signal, Slot

from galaxy_flash.backend import BACKUP
from galaxy_flash.session import MAINTENANCE_NEXT, OPT_ADB_REBOOT, OPT_BUTTONS, OPT_MAINTENANCE, REFUSED

PHONE = {
    "model": "SM-S998B", "short_model": "S998B", "ap": "S998BXXU5DZDP",
    "bootloader": "S998BXXU5DZDP", "region": "DBT", "csc_family": "OXE",
    "android": "16", "patch": "2026-10-01", "battery": 66,
}
LATEST = {"ap": "S998BXXS6EZK1", "csc": "S998BOXE6EZK1", "cp": "S998BXXS6EZK1", "android": "17"}
TARGET = {
    "build": "S998BXXS6EZK1", "android": "17", "blFrom": "5", "blTo": "6", "oneWay": True,
    "files": ["BL_S998BXXS6EZK1.tar.md5", "AP_S998BXXS6EZK1.tar.md5",
              "CP_S998BXXS6EZK1.tar.md5", "HOME_CSC_OXE_S998BOXE6EZK1.tar.md5"],
}
GB = 1024 ** 3

SCENES: dict[int, dict] = {
    1: dict(message="udev rule missing. Run:\nsudo pacman -S android-udev", busy=False,
            options=[], findings=[
                {"level": "ok", "key": "adb", "message": "adb 36.0.0"},
                {"level": "ok", "key": "odin4", "message": "odin4 1.2.1"},
                {"level": "ok", "key": "java", "message": "openjdk 27"},
                {"level": "warn", "key": "bridge", "message": "Bifrost 2.1.5, built against 2.1.4"},
                {"level": "block", "key": "udev", "message": "no rule for 04e8"},
            ], state="blocked"),
    2: dict(message="Battery is 46 %. Charge it, or continue anyway.",
            options=["Continue", "Quit"], state="warn", phone={**PHONE, "battery": 46}),
    3: dict(message="", options=["Download", "Quit"], state="warn"),
    4: dict(message="", busy=True, state="running",
            progress={"done": 6.2 * GB, "total": 10.4 * GB, "speed": 38.5 * 1024 ** 2,
                      "eta": 112, "label": "Downloading S998BXXS6EZK1"}),
    5: dict(message="Checking AP_S998BXXS6EZK1.tar.md5", busy=True, state="running",
            progress={"done": 3.1 * GB, "total": 9.8 * GB, "speed": 0, "eta": 0,
                      "label": "Verifying AP"},
            findings=[
                {"level": "ok", "key": "model", "message": "built for S998B"},
                {"level": "ok", "key": "bootloader", "message": "revision 5 → 6"},
                {"level": "ok", "key": "family", "message": "HOME_CSC is OXE"},
            ]),
    6: dict(message=BACKUP, options=[OPT_MAINTENANCE, OPT_ADB_REBOOT, OPT_BUTTONS], state="warn"),
    7: dict(message="BL, AP, CP and HOME_CSC are verified. Your data is kept.",
            options=[], state="warn", oneWay=True, awaitingFlash=True),
    8: dict(message="Update complete. The phone is on S998BXXS6EZK1.",
            options=["Delete unpacked files", "Quit"], state="done",
            phone={**PHONE, "ap": "S998BXXS6EZK1", "bootloader": "S998BXXS6EZK1",
                   "android": "17", "patch": "2026-12-01"}),
}

FLASHING = {"done": 57.0, "total": 100.0, "speed": 0.0, "eta": 0.0, "label": "Writing · super.img.lz4",
            "stage": "writing", "stageText": "Writing", "image": "super.img.lz4", "images": 38, "written": 37,
            "elapsed": 312, "silent": 1}

# Named variations of a step, for screenshots: "7-flashing" → step 7 with these overrides.
VARIANTS: dict[str, dict] = {
    "2-waiting": dict(phone={}, message="Plug the phone in and allow USB debugging.",
                      options=[], busy=True, state="running"),
    "3-same": dict(latest={**LATEST, "ap": PHONE["ap"], "android": "16"},
                   message="This phone already has the latest build.",
                   options=["Reinstall anyway", "Quit"], state="warn"),
    "7-flashing": dict(busy=True, state="running", message="Flashing. Do not unplug the phone.",
                       awaitingFlash=False, progress=FLASHING,
                       logLines=["odin4: Receive PIT Info", "odin4: success getpit",
                                 "odin4: Upload Binaries", "odin4: abl.elf.lz4",
                                 "odin4: (3%)", "odin4: init_boot.img.lz4",
                                 "odin4: vbmeta_system.img.lz4", "odin4: super.img.lz4",
                                 "odin4: (56%)", "odin4: (57%)"]),
    "6-maintenance": dict(message=MAINTENANCE_NEXT, options=[], busy=True, state="running"),
    "6-refused": dict(message=REFUSED, options=[OPT_MAINTENANCE, OPT_BUTTONS], state="warn"),
    "7-failed": dict(state="blocked", options=[], awaitingFlash=False,
                     message="odin4 stopped with an error. The phone stays in Download mode."),
}


class StubBackend(QObject):
    changed = Signal()

    def __init__(self, step: int = 1, **overrides) -> None:
        super().__init__()
        scene = {**SCENES.get(step, {}), **overrides}
        self._step = step
        state = scene.get("state", "running")
        self._states = ["done"] * (step - 1) + [state] + ["waiting"] * (8 - step)
        self._phone = scene.get("phone", {} if step < 2 else dict(PHONE))
        self._latest = scene.get("latest", {} if step < 3 else dict(LATEST))
        self._message = scene.get("message", "")
        self._options = list(scene.get("options", []))
        self._findings = list(scene.get("findings", []))
        self._progress = dict(scene.get("progress", {}))
        self._busy = bool(scene.get("busy", False))
        self._one_way = bool(scene.get("oneWay", False))
        self._awaiting_flash = bool(scene.get("awaitingFlash", False))
        self._can_retry = bool(scene.get("canRetry", True))
        self._target = scene.get("target", {} if step < 5 else dict(TARGET))
        self._log = list(scene.get("logLines", [
            "12:00:01 tools ok", "12:00:02 phone SM-S998B (DBT/OXE)",
            "12:00:04 latest S998BXXS6EZK1 · Android 17"]))
        self.can_close = True
        self.calls: list[tuple] = []

    step = Property(int, lambda self: self._step, notify=changed)
    stepStates = Property(list, lambda self: self._states, notify=changed)
    phone = Property("QVariantMap", lambda self: self._phone, notify=changed)
    latest = Property("QVariantMap", lambda self: self._latest, notify=changed)
    message = Property(str, lambda self: self._message, notify=changed)
    options = Property(list, lambda self: self._options, notify=changed)
    findings = Property(list, lambda self: self._findings, notify=changed)
    progress = Property("QVariantMap", lambda self: self._progress, notify=changed)
    busy = Property(bool, lambda self: self._busy, notify=changed)
    oneWay = Property(bool, lambda self: self._one_way, notify=changed)
    awaitingFlash = Property(bool, lambda self: self._awaiting_flash, notify=changed)
    canRetry = Property(bool, lambda self: self._can_retry, notify=changed)
    target = Property("QVariantMap", lambda self: self._target, notify=changed)
    logLines = Property(list, lambda self: self._log, notify=changed)

    def set_step(self, step: int) -> None:
        other = StubBackend(step)
        for name, value in vars(other).items():
            if name.startswith("_"):
                setattr(self, name, value)
        self.changed.emit()

    @Slot()
    def start(self) -> None: self.calls.append(("start",))
    @Slot(str)
    def answer(self, option: str) -> None: self.calls.append(("answer", option))
    @Slot()
    def retry(self) -> None: self.calls.append(("retry",))
    @Slot()
    def cancel(self) -> None: self.calls.append(("cancel",))
    @Slot()
    def confirmFlash(self) -> None: self.calls.append(("confirmFlash",))
    @Slot(str)
    def pickFile(self, url: str) -> None: self.calls.append(("pickFile", url))
    @Slot()
    def openBifrost(self) -> None: self.calls.append(("openBifrost",))
    @Slot(str, str, str)
    def setManualPhone(self, model: str, region: str, ap: str) -> None:
        self.calls.append(("setManualPhone", model, region, ap))
    @Slot(str)
    def setRegion(self, region: str) -> None: self.calls.append(("setRegion", region))
    @Slot(result=bool)
    def canClose(self) -> bool:
        self.calls.append(("canClose",))
        return self.can_close
