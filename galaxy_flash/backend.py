"""The Qt layer between ``Session`` and the QML UI (context property ``backend``).

Every Session step runs on a ``QThreadPool`` worker, one at a time. Whatever a worker reports
(the outcome, log lines, status text, progress) reaches the GUI thread through queued signals;
the GUI thread alone touches the properties QML binds to, and reads Session state only while
no worker runs. Progress is stored by the worker and published by a 100 ms timer, so QML sees
at most ten progress notifications a second however fast the download reports.

Steps advance by themselves on ``done``. They stop for the owner: an ``ask`` (warnings to
accept, or the press-and-hold before a flash), a block or error (Retry), and three pauses the
UI is built around: before the download (step 3, it is 10-20 GB), the backup reminder before
Download mode (step 6), and the end (step 8). A yes is passed to ``Session.accept`` with the
exact outcome on screen, then the same step runs again.

The flash (Ruling R15): ``awaitingFlash`` is true only while ``flash()`` waits for the hold
and nothing else is asked. ``confirmFlash()`` is ignored otherwise, and it clears
``awaitingFlash`` and sets ``busy`` before returning, so a second hold can't start a second
odin4. ``retry()`` at step 7 only runs the pre-flash checks again. Nothing stops a running
odin4: ``cancel()`` ignores it and ``canClose()`` refuses until it exits. If odin4 prints
nothing for ``ODIN_SILENCE_S`` the message says how long and that the phone's progress bar decides;
the app itself never kills it. odin4's lines also feed ``progress`` (``flash_progress.py``):
percent, stage, current image, elapsed and silent seconds, published by the same timer. While it may run, SIGINT/SIGTERM are deferred and SIGHUP is
ignored (``guard.py``); odin4 itself runs in its own session and writes to a file (``odin.py``).
"""

from __future__ import annotations

import os
import signal
import threading
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Property, QObject, QProcess, QRunnable, Qt, QThreadPool, QTimer, QUrl, Signal, Slot

from galaxy_flash.bridge import Bridge
from galaxy_flash.flash_progress import FlashProgress, parse_line
from galaxy_flash.guard import SignalGuard
from galaxy_flash.odin import Odin
from galaxy_flash.phone import Adb
from galaxy_flash.session import (
    FLASH_CONFIRM,
    OPT_ADB_REBOOT,
    OPT_BUTTONS,
    OPT_MAINTENANCE,
    REDOWNLOAD,
    ManualPhone,
    Outcome,
    Session,
)

BIFROST = "/usr/bin/bifrost"
LOG_LINES = 500
PROGRESS_MS = 100  # at most 10 progress notifications a second
SHUTDOWN_MS = 10_000

# Options the backend offers itself (Session's own options pass through unchanged). The UI
# handles "Pick a file", "Open Bifrost", "Try another region" and "Quit" without answer().
OPT_DOWNLOAD = "Download"
OPT_PICK = "Pick a file"
OPT_QUIT = "Quit"
OPT_REBOOT = OPT_ADB_REBOOT  # step 6: OPT_MAINTENANCE, OPT_REBOOT, OPT_BUTTONS (from Session)
DOWNLOAD_MODE_WAYS = {OPT_MAINTENANCE: "maintenance", OPT_REBOOT: "adb", OPT_BUTTONS: "buttons"}
OPT_CLEANUP = "Delete unpacked files"
OPT_STOP_QUIT = "Stop the download and quit"
OPT_KEEP = "Keep downloading"
OPT_REDOWNLOAD = REDOWNLOAD  # Session offers it for its own damaged download
ACCEPT = frozenset({"Continue anyway", "Reinstall anyway", "Unpack again"})  # a yes to an ask
AGAIN = "Try again"
CHARGE = "Wait and charge"

BACKUP = ("Back up anything you can't lose. Recent Samsung firmware opens Download mode only from "
          "Maintenance mode: the app can open its screen on the phone, you turn it on there, then "
          "use the buttons. To leave Download mode without flashing, hold Vol Down + Power for "
          "about 7 s.")
CHARGE_FIRST = "Charge the phone to 50 % or more, then press Retry."
CLOSE_ASK = ("A download is running. Stop it and quit? The partial file is kept and the download "
             "resumes next time.")
FLASHING = "Flashing. Do not unplug the phone."
ODIN_SILENCE_S = 180.0  # odin4 printing nothing this long gets guidance (it is never killed)

EMPTY_TARGET = {"build": "", "android": "", "blFrom": "", "blTo": "", "oneWay": False, "files": []}
STATES = ("waiting", "running", "done", "warn", "blocked")

Fn = Callable[[threading.Event], Outcome]


def silence_text(seconds: float) -> str:
    m, sec = divmod(int(seconds), 60)
    took = f"{m} min {sec} s" if m else f"{sec} s"
    return (f"odin4 has printed nothing for {took}. Look at the phone: while its blue progress bar "
            "moves, keep waiting — a big partition can take a while. Only if the phone's bar has not "
            "moved for 10 minutes, stop odin4 by hand (pkill odin4) and use Try again; never unplug "
            "while it moves.")


def default_downloads() -> Path:
    env = os.environ.get("GALAXY_FLASH_DOWNLOADS")
    return Path(env) if env else Path.home() / "Downloads" / "galaxy-flash"


class _Job(QRunnable):
    def __init__(self, fn: Callable[[], Outcome], done: Callable[[Outcome], None]):
        super().__init__()
        self.setAutoDelete(False)  # the Backend holds it until its result is in
        self._fn, self._done = fn, done

    def run(self) -> None:
        try:
            out = self._fn()
        except Exception as e:  # noqa: BLE001 - Session catches its own; this is the backend's net
            out = Outcome("error", f"Unexpected error: {e}", retryable=True)
        try:
            self._done(out)
        except RuntimeError:  # the Backend is gone (app exit): nobody is left to tell
            pass


class Backend(QObject):
    stepChanged = Signal()
    stepStatesChanged = Signal()
    phoneChanged = Signal()
    latestChanged = Signal()
    messageChanged = Signal()
    optionsChanged = Signal()
    findingsChanged = Signal()
    progressChanged = Signal()
    busyChanged = Signal()
    oneWayChanged = Signal()
    awaitingFlashChanged = Signal()
    canRetryChanged = Signal()
    targetChanged = Signal()
    logLinesChanged = Signal()
    quitRequested = Signal()  # the owner chose to stop the download and quit; main.py quits

    # worker thread -> GUI thread (queued)
    _jobDone = Signal(int, object)
    _logged = Signal(str)
    _statused = Signal(str)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        adb: Adb | None = None,
        odin: Odin | None = None,
        bridge: Bridge | None = None,
        downloads: Path | None = None,
        bifrost: str = BIFROST,
        **session_kw,
    ):
        super().__init__(parent)
        self._step = 1
        self._states = ["waiting"] * 8
        self._phone: dict = {}
        self._latest: dict = {}
        self._message = ""
        self._options: list[str] = []
        self._findings: list[dict] = []
        self._progress: dict = {}
        self._busy = False
        self._awaiting = False
        self._can_retry = True
        self._target: dict = dict(EMPTY_TARGET, files=[])
        self._log: list[str] = []

        self._bifrost = bifrost
        self._started = False
        self._closing = False  # shutting down: start nothing new
        self._job: _Job | None = None
        self._job_id = 0
        self._kind = ""  # what the running/last job was: tools, phone, check, download, file, ...
        self._cancel = threading.Event()
        self._last: dict[int, tuple[str, Fn]] = {}  # step -> its last job, for Retry
        self._ask: Outcome | None = None  # the question on screen, passed as-is to accept()
        self._accepted: set[int] = set()  # steps that went on after an accepted warning
        self._file: Path | None = None  # a firmware zip the owner picked
        self._next: Callable[[], None] | None = None  # run instead of handling a cancelled job
        self._close_ask = False
        self._saved: tuple[str, list[str]] = ("", [])
        self._quit_after = False
        self._guard = SignalGuard()  # held while odin4 may run (confirmFlash to the job's end)

        self._plock = threading.Lock()
        self._pending: tuple[int, int, float, str] | None = None
        self._ticker = QTimer(self)
        self._ticker.setInterval(PROGRESS_MS)
        self._ticker.timeout.connect(self._flush_progress)
        self._ticker.timeout.connect(self._check_silence)
        self._odin_may_run = False  # from the hold until that flash job ends
        self._odin_at = 0.0  # monotonic time of odin4's last line (or of the hold), under _plock
        self._flash: FlashProgress | None = None  # odin4's output so far, under _plock (None: no flash)
        self._flash_at = 0.0  # monotonic time of the hold that started this flash

        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)

        queued = Qt.ConnectionType.QueuedConnection
        self._jobDone.connect(self._on_job_done, queued)
        self._logged.connect(self._append_log, queued)
        self._statused.connect(self._on_status, queued)

        self.session = Session(
            adb or Adb(), odin or Odin(), bridge or Bridge(),
            Path(downloads) if downloads is not None else default_downloads(),
            self._logged.emit, on_status=self._statused.emit, **session_kw,
        )

    # --- properties ------------------------------------------------------------

    def _get_step(self) -> int: return self._step
    def _get_states(self) -> list: return list(self._states)
    def _get_phone(self) -> dict: return dict(self._phone)
    def _get_latest(self) -> dict: return dict(self._latest)
    def _get_message(self) -> str: return self._message
    def _get_options(self) -> list: return list(self._options)
    def _get_findings(self) -> list: return [dict(f) for f in self._findings]
    def _get_progress(self) -> dict: return dict(self._progress)
    def _get_busy(self) -> bool: return self._busy
    def _get_one_way(self) -> bool: return bool(self._target["oneWay"])
    def _get_awaiting(self) -> bool: return self._awaiting
    def _get_can_retry(self) -> bool: return self._can_retry
    def _get_target(self) -> dict: return dict(self._target, files=list(self._target["files"]))
    def _get_log(self) -> list: return list(self._log)

    step = Property(int, _get_step, notify=stepChanged)
    stepStates = Property(list, _get_states, notify=stepStatesChanged)
    phone = Property("QVariantMap", _get_phone, notify=phoneChanged)
    latest = Property("QVariantMap", _get_latest, notify=latestChanged)
    message = Property(str, _get_message, notify=messageChanged)
    options = Property(list, _get_options, notify=optionsChanged)
    findings = Property(list, _get_findings, notify=findingsChanged)
    progress = Property("QVariantMap", _get_progress, notify=progressChanged)
    busy = Property(bool, _get_busy, notify=busyChanged)
    oneWay = Property(bool, _get_one_way, notify=oneWayChanged)
    awaitingFlash = Property(bool, _get_awaiting, notify=awaitingFlashChanged)
    canRetry = Property(bool, _get_can_retry, notify=canRetryChanged)  # false after a non-retryable error
    target = Property("QVariantMap", _get_target, notify=targetChanged)
    logLines = Property(list, _get_log, notify=logLinesChanged)

    def _set(self, attr: str, value, signal) -> None:
        if getattr(self, attr) != value:
            setattr(self, attr, value)
            signal.emit()

    def _set_step(self, step: int) -> None:
        self._set("_step", step, self.stepChanged)

    def _set_state(self, step: int, state: str) -> None:
        assert state in STATES
        if self._states[step - 1] != state:
            self._states[step - 1] = state
            self.stepStatesChanged.emit()

    def _set_busy(self, busy: bool) -> None:
        self._set("_busy", busy, self.busyChanged)
        self._sync_awaiting()

    def _show(self, message: str, options: list[str], findings: list[dict] | None = None) -> None:
        self._set("_message", message, self.messageChanged)
        self._set("_options", list(options), self.optionsChanged)
        if findings is not None:
            self._set("_findings", findings, self.findingsChanged)

    def _sync_awaiting(self) -> None:
        ask = self._ask
        awaiting = (
            self._step == 7 and ask is not None and ask.key == FLASH_CONFIRM
            and not self._busy and self._job is None and not self._close_ask
        )
        self._set("_awaiting", awaiting, self.awaitingFlashChanged)

    def _refresh(self) -> None:
        """Copy what QML shows from the Session. GUI thread, only while no worker runs."""
        s = self.session
        phone = {} if s.phone is None else {k: v for k, v in asdict(s.phone).items() if v is not None}
        self._set("_phone", phone, self.phoneChanged)
        latest = {} if s.latest is None else {
            "ap": s.latest.ap, "csc": s.latest.csc, "cp": s.latest.cp, "android": s.latest.android}
        self._set("_latest", latest, self.latestChanged)
        t = s.flash_target()
        target = dict(EMPTY_TARGET, files=[]) if t is None else {
            "build": t.build, "android": t.android, "blFrom": str(t.bl_from), "blTo": str(t.bl_to),
            "oneWay": bool(t.one_way), "files": list(t.files),
        }
        one_way = self._target["oneWay"]
        self._set("_target", target, self.targetChanged)
        if one_way != target["oneWay"]:
            self.oneWayChanged.emit()

    # --- worker plumbing ---------------------------------------------------------

    def _append_log(self, text: str) -> None:
        stamp = f"{datetime.now():%H:%M:%S}"
        self._log.extend(f"{stamp} {line}" for line in (text.splitlines() or [""]))
        del self._log[:-LOG_LINES]
        self.logLinesChanged.emit()

    def _on_status(self, text: str) -> None:
        if self._job is not None and not self._close_ask:
            self._set("_message", text, self.messageChanged)

    def _on_progress(self, done: int, total: int, speed: float, phase: str) -> None:
        """Worker thread: keep only the newest report; the ticker publishes it."""
        with self._plock:
            self._pending = (done, total, speed, phase)

    def _on_odin_line(self, line: str) -> None:
        """Worker thread: odin4 said something (Session logs the line itself). Never raises."""
        with self._plock:
            self._odin_at = time.monotonic()
            if self._flash is not None:
                try:
                    self._flash = parse_line(self._flash, line)
                except Exception:  # noqa: BLE001 - a parser slip must not cost odin4's line
                    pass

    def _check_silence(self) -> None:
        if not self._odin_may_run:
            return
        with self._plock:
            silent = time.monotonic() - self._odin_at
        if silent >= ODIN_SILENCE_S:
            self._set("_message", silence_text(silent), self.messageChanged)
        elif self._message != FLASHING:
            self._set("_message", FLASHING, self.messageChanged)

    def _flush_progress(self) -> None:
        with self._plock:
            pending, self._pending = self._pending, None
            flash, since, silent_since = self._flash, self._flash_at, self._odin_at
        if flash is not None:
            now = time.monotonic()
            self._set("_progress", {
                "done": float(flash.percent), "total": 100.0, "speed": 0.0, "eta": 0.0,
                "label": flash.label, "stage": flash.stage, "stageText": flash.stage_text,
                "image": flash.image, "images": flash.images, "written": flash.written,
                "elapsed": int(now - since), "silent": int(now - silent_since),
            }, self.progressChanged)
            return
        if pending is None:
            return
        done, total, speed, phase = pending
        eta = (total - done) / speed if speed > 0 and total > done else 0.0
        self._set("_progress", {"done": float(done), "total": float(total), "speed": float(speed),
                                "eta": float(eta), "label": phase}, self.progressChanged)

    def _run(self, step: int, kind: str, fn: Fn) -> None:
        if self._closing or self._job is not None:
            return
        self._last[step] = (kind, fn)
        self._kind = kind
        self._set("_can_retry", True, self.canRetryChanged)
        self._ask = None
        self._cancel = threading.Event()
        self._set_step(step)
        for i in range(step, 8):  # later steps start over
            self._states[i] = "waiting"
        self._states[step - 1] = "running"
        self.stepStatesChanged.emit()
        self._accepted = {s for s in self._accepted if s <= step}
        self._show("", [], [] if kind not in ("flash", "cleanup") else None)
        with self._plock:
            self._pending = None
        if kind in ("download", "file", "verify", "flash"):
            self._set("_progress", {}, self.progressChanged)

        self._job_id += 1
        job_id, cancel = self._job_id, self._cancel
        self._job = _Job(lambda: fn(cancel), lambda out: self._jobDone.emit(job_id, out))
        self._set_busy(True)
        self._ticker.start()
        self._pool.start(self._job)

    def _on_job_done(self, job_id: int, out: Outcome) -> None:
        if job_id != self._job_id:
            return
        self._ticker.stop()
        with self._plock:
            flash = self._flash
            if flash is not None and flash.stage != "starting" and out.status != "done":
                self._flash = flash.failed()  # whatever odin4 printed last, this flash did not finish
            elif flash is not None and flash.stage != "starting":
                self._flash = flash.finished()  # odin4 exited 0: whatever it printed, it finished
        self._flush_progress()
        with self._plock:
            self._flash = None  # the last flash progress stays on screen until the next step
        if flash is not None and flash.stage == "starting":
            # odin4 never printed (a hold for an old USB path, odin4 already running, no phone,
            # odin4 missing): nothing was written, so no "0 %" next to the hold or Retry
            self._set("_progress", {}, self.progressChanged)
        self._job = None
        self._odin_may_run = False
        self._set_busy(False)
        self._release_guard()
        self._refresh()
        if self._close_ask:  # finished while the close question was open: the question is moot
            self._close_ask = False
        nxt, self._next = self._next, None
        if nxt is not None and not self._closing:
            nxt()
            return
        self._handle(self._kind, self._step, out)
        if self._quit_after:
            self._quit_after = False
            self.quitRequested.emit()

    def _handle(self, kind: str, step: int, out: Outcome) -> None:
        findings = [asdict(f) for f in out.findings]
        self._set("_can_retry", out.status != "error" or out.retryable, self.canRetryChanged)
        if out.status == "done":
            self._set_state(step, "warn" if step in self._accepted else "done")
            self._show(out.message, [], findings)
            if not self._closing:
                self._advance(kind, out)
        elif out.status == "ask":
            self._set_state(step, "warn")
            self._ask = out
            self._show(out.message, [] if out.key == FLASH_CONFIRM else list(out.options), findings)
        elif out.status == "warn":
            self._set_state(step, "warn")
            self._show(out.message, list(out.options), findings)
        else:  # blocked or error: Retry
            self._set_state(step, "blocked")
            options = list(out.options)
            if step in (4, 5) and self.session.latest is not None:
                # a picked file (or a damaged download) failed: the download is the way back
                self._file = None
                if OPT_DOWNLOAD not in options and OPT_REDOWNLOAD not in options:
                    options.insert(0, OPT_DOWNLOAD)
            if step in (3, 4, 5) and OPT_PICK not in options:
                options.append(OPT_PICK)
            self._show(out.message, options, findings)
        self._sync_awaiting()

    def _advance(self, kind: str, out: Outcome) -> None:
        if kind == "tools":
            self._run_phone()
        elif kind == "phone":
            if self._file is not None:  # the owner brought the firmware: no update check
                self._set_state(3, "warn")
                self._run_file()
            else:
                self._run(3, "check", lambda c: self.session.check_update())
        elif kind == "check":
            self._show(out.message, [OPT_DOWNLOAD, OPT_PICK, OPT_QUIT])  # a 10-20 GB download: ask
        elif kind in ("download", "file"):
            self._run(5, "verify", lambda c: self.session.verify(self._on_progress, c))
        elif kind == "verify":
            self._set_step(6)
            self._set_state(6, "warn")
            self._show(BACKUP, [OPT_MAINTENANCE, OPT_REBOOT, OPT_BUTTONS], [])
        elif kind == "dlmode":
            self._run_flash()
        elif kind == "flash":
            self._run(8, "boot", lambda c: self.session.wait_boot(c))
        elif kind == "boot":
            self._show(out.message, [OPT_CLEANUP, OPT_QUIT])
        elif kind == "cleanup":
            self._show(out.message, [OPT_QUIT])

    def _run_phone(self, manual: ManualPhone | None = None) -> None:
        self._run(2, "phone", lambda c: self.session.detect_phone(c, manual))

    def _run_file(self) -> None:
        path = self._file
        assert path is not None
        self._run(4, "file", lambda c: self.session.use_file(path))

    def _run_flash(self) -> None:
        """The pre-flash checks: never odin4, since "flash" is not confirmed."""
        self.session.confirmed.discard("flash")
        self._run(7, "flash", lambda c: self.session.flash(lambda line: None))  # Session logs odin4

    def _cleanup(self, cancel: threading.Event) -> Outcome:
        self.session.cleanup_unpacked()
        return Outcome("done", "The unpacked files are deleted; the zip is kept.")

    # --- slots -------------------------------------------------------------------

    @Slot()
    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._run(1, "tools", lambda c: self.session.check_tools())

    @Slot(str)
    def answer(self, option: str) -> None:
        if self._job is not None:
            self._answer_close(option)
            return
        if option not in self._options:
            self._append_log(f"ignored answer {option!r}: not on screen")
            return
        step, ask = self._step, self._ask
        if ask is not None and option in ask.options and (option in ACCEPT or option in (AGAIN, CHARGE)):
            if option in ACCEPT:
                self.session.accept(ask)  # the outcome on screen, never an older one
                self._accepted.add(step)
                self._rerun(step)
            elif option == AGAIN:
                self._rerun(step)
            elif option == CHARGE:
                self._ask = None
                self._set_state(step, "blocked")
                self._show(CHARGE_FIRST, [])
            return
        if step in (3, 4, 5) and option == OPT_DOWNLOAD:
            self._file = None
            self._run(4, "download", lambda c: self.session.download(self._on_progress, c))
        elif step in (4, 5) and option == OPT_REDOWNLOAD:
            self._file = None
            self._run(4, "download", lambda c: self.session.redownload(self._on_progress, c))
        elif step == 6 and option in DOWNLOAD_MODE_WAYS:  # also the answers to step 6's own asks
            method = DOWNLOAD_MODE_WAYS[option]
            self._run(6, "dlmode", lambda c: self.session.enter_download_mode(method, c))
        elif step == 8 and option == OPT_CLEANUP:
            self._run(8, "cleanup", self._cleanup)

    def _answer_close(self, option: str) -> None:
        if not self._close_ask or option not in (OPT_STOP_QUIT, OPT_KEEP):
            return
        self._close_ask = False
        message, options = self._saved
        if option == OPT_KEEP:
            self._show(message, options)
        else:
            self._quit_after = True
            self._cancel.set()
            self._show("Stopping the download…", [])
        self._sync_awaiting()

    def _rerun(self, step: int) -> None:
        if step == 7:
            self._run_flash()
        elif step in self._last:
            kind, fn = self._last[step]
            self._run(step, kind, fn)

    @Slot()
    def retry(self) -> None:
        if self._job is not None or not self._started:
            return
        if not self._can_retry:
            self._append_log("ignored retry: this failure can't be retried")
            return
        self._rerun(self._step)

    @Slot()
    def cancel(self) -> None:
        if self._job is not None and self._kind != "flash":  # odin4 is never stopped
            self._cancel.set()

    @Slot()
    def confirmFlash(self) -> None:
        if not self._awaiting:
            self._append_log("ignored the hold: the flash is not waiting for it")
            return
        self.session.confirmed.add("flash")
        with self._plock:
            self._odin_at = self._flash_at = time.monotonic()
            self._flash = FlashProgress()  # before the job starts: no odin4 line may be missed
        self._run(7, "flash", lambda c: self.session.flash(self._on_odin_line))
        if self._job is None:  # could not start (shutting down): no confirm may linger
            self.session.confirmed.discard("flash")
            with self._plock:
                self._flash = None
            return
        self._flush_progress()
        self._odin_may_run = True
        self._set("_message", FLASHING, self.messageChanged)
        if not self._guard.hold():
            self._append_log("signals are not deferred during this flash (not the main thread)")

    def _release_guard(self) -> None:
        if not self._guard.held:
            return
        names = [signal.Signals(s).name for s in self._guard.received]
        deferred = self._guard.release()
        if names:
            self.session._log(f"received {', '.join(names)} while odin4 ran; it was left to finish")
        if deferred:
            self.session._log("quitting now that odin4 has exited, as the signal asked")
            self._quit_after = True

    @Slot(str)
    def pickFile(self, url: str) -> None:
        if not url:
            return
        path = Path(QUrl(url).toLocalFile() if url.startswith("file:") else url)
        if self._job is not None:
            if self._kind == "download":  # stop it (the partial file stays), then use the file
                self._file = path
                self._append_log(f"picked {path}; stopping the download")
                self._next = self._run_file
                self._cancel.set()
            else:
                self._append_log(f"ignored picked file {path}: a step is running")
            return
        self._file = path
        self._append_log(f"picked {path}")
        step = self._step
        if step == 1:
            if self._states[0] == "warn":  # tools are fine but Bifrost's engine is not
                self._run_phone()
        elif step in (3, 4, 5) and self.session.phone is not None:
            if self._states[2] not in ("done", "warn"):
                self._set_state(3, "warn")
            self._run_file()

    @Slot()
    def openBifrost(self) -> None:
        started = QProcess.startDetached(self._bifrost, [])
        ok = started[0] if isinstance(started, tuple) else bool(started)
        self._append_log(f"opened {self._bifrost}" if ok else f"could not start {self._bifrost}")

    @Slot(str, str, str)
    def setManualPhone(self, model: str, region: str, ap: str) -> None:
        manual = ManualPhone(model, region, ap)
        if self._job is not None:
            if self._kind == "phone":  # stop waiting for USB, then use the entry
                self._next = lambda: self._run_phone(manual)
                self._cancel.set()
            return
        if self._started and self._step <= 3:
            self._run_phone(manual)

    @Slot(str)
    def setRegion(self, region: str) -> None:
        region = region.strip().upper()
        if not region or self._job is not None or self.session.phone is None or self._step not in (3, 4):
            self._append_log(f"ignored region {region!r}: only at the update check")
            return
        self.session.region = region
        self._run(3, "check", lambda c: self.session.check_update())

    @Slot(result=bool)
    def canClose(self) -> bool:
        if self._job is None:
            return True
        if self._kind == "flash":
            return False  # odin4 runs: the window stays until it exits
        if self._kind == "download":
            if not self._close_ask:
                self._close_ask = True
                self._saved = (self._message, list(self._options))
                self._show(CLOSE_ASK, [OPT_STOP_QUIT, OPT_KEEP])
                self._sync_awaiting()
            return False
        self._cancel.set()  # waits, checks and unpacking stop cleanly
        return True

    def shutdown(self, timeout_ms: int = SHUTDOWN_MS) -> None:
        """Before the app exits: start nothing new, stop what can stop, wait for the worker.
        A running flash is waited for without a time limit: odin4 is never abandoned."""
        self._closing = True
        flashing = self._job is not None and self._kind == "flash"
        if not flashing:
            self._cancel.set()
        self._pool.waitForDone(-1 if flashing else timeout_ms)
