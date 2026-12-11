"""Runs the Java bridge (bridge/BifrostBridge.java) that drives Bifrost's engine headlessly.

The bridge prints one JSON object per stdout line: ``progress`` events, then a final
``result`` or ``error``. One process per command.
"""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

BIFROST_APP = "/usr/lib/bifrost/lib/app"
BIFROST_RUNTIME_LIB = "/usr/lib/bifrost/lib/runtime/lib"
BIFROST_VERSION = "2.1.4"  # the Bifrost release this bridge was written against
SOURCE = Path(__file__).resolve().parent.parent / "bridge" / "BifrostBridge.java"
MAIN_CLASS = "BifrostBridge"
DEFAULT_BUILD_DIR = Path.home() / ".local/share/galaxy-flash/bridge"
TERMINATE_GRACE_S = 20  # the bridge pauses Bifrost's download task on SIGTERM so it can resume
STALL_TIMEOUT_S = 120.0
RESTART_SLACK = 1024 * 1024  # a download-phase "done" this far below its best means Bifrost restarted

ProgressCallback = Callable[[int, int, float, str], None]

_FROM_ENV = object()


class BridgeError(Exception):
    """A bridge failure; ``code`` names known cases ("no_firmware", "stalled", "restarted", ...)."""

    default_code: str | None = None

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.code = code if code is not None else self.default_code


class NoFirmware(BridgeError):
    default_code = "no_firmware"


class Cancelled(BridgeError):
    default_code = "cancelled"


@dataclass(frozen=True)
class LatestResult:
    ap: str
    csc: str
    cp: str
    android: str
    version: str = ""  # the raw 4-part code AP/CSC/CP/AP that download() needs


class Bridge:
    def __init__(
        self,
        build_dir: Path = DEFAULT_BUILD_DIR,
        exe: str | None = _FROM_ENV,  # type: ignore[assignment]
        stall_timeout: float = STALL_TIMEOUT_S,
    ):
        self.build_dir = Path(build_dir)
        self.exe = os.environ.get("BRIDGE") if exe is _FROM_ENV else exe
        self.stall_timeout = stall_timeout

    # --- build -------------------------------------------------------------

    def _stamp(self) -> str:
        try:
            pkg = subprocess.run(
                ["pacman", "-Q", "bifrost-bin"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
        except (OSError, subprocess.CalledProcessError) as e:
            raise BridgeError(f"Bifrost is not installed (pacman -Q bifrost-bin failed: {e})") from e
        source_hash = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
        return f"{pkg}\n{source_hash}\n"

    def ensure_built(self) -> None:
        """Compile the bridge unless an executable is set or the stamp still matches."""
        if self.exe:
            return
        stamp = self._stamp()
        stamp_file = self.build_dir / "stamp"
        if (
            stamp_file.is_file()
            and stamp_file.read_text() == stamp
            and (self.build_dir / f"{MAIN_CLASS}.class").is_file()
        ):
            return
        self.build_dir.mkdir(parents=True, exist_ok=True)
        stamp_file.unlink(missing_ok=True)
        for old in self.build_dir.glob("*.class"):
            old.unlink()
        try:
            done = subprocess.run(
                ["javac", "-nowarn", "-d", str(self.build_dir), "-cp", f"{BIFROST_APP}/*", str(SOURCE)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
            )
        except OSError as e:
            raise BridgeError(f"cannot run javac: {e}") from e
        if done.returncode != 0:
            raise BridgeError(f"bridge does not compile against Bifrost: {done.stderr.strip()}", code="compile")
        stamp_file.write_text(stamp)

    def _command(self, args: list[str]) -> list[str]:
        if self.exe:
            return [self.exe, *args]
        self.ensure_built()
        return [
            "java",
            "--enable-native-access=ALL-UNNAMED",
            f"-Dorg.sqlite.lib.path={BIFROST_RUNTIME_LIB}",
            "-Dorg.sqlite.lib.name=libsqlitejdbc.so",
            "-cp",
            f"{BIFROST_APP}/*:{self.build_dir}",
            MAIN_CLASS,
            *args,
        ]

    # --- protocol ----------------------------------------------------------

    def _run(
        self,
        args: list[str],
        on_progress: ProgressCallback | None = None,
        cancel: threading.Event | None = None,
        stall_timeout: float | None = None,
    ) -> dict:
        """Run one bridge command. With stall_timeout, a silence that long stops the bridge."""
        try:
            proc = subprocess.Popen(
                self._command(args),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        except OSError as e:
            raise BridgeError(f"cannot start the bridge: {e}") from e

        stderr_tail: deque[str] = deque(maxlen=20)
        err_reader = threading.Thread(target=lambda: stderr_tail.extend(proc.stderr), daemon=True)
        err_reader.start()

        # Why we stopped the bridge ourselves: a BridgeError, set once by the watcher or reader.
        stop: list[BridgeError] = []
        stop_lock = threading.Lock()
        stop_requested = threading.Event()
        finished = threading.Event()
        last_line_at = [time.monotonic()]

        def request_stop(reason: BridgeError) -> None:
            with stop_lock:
                if not stop:
                    stop.append(reason)
                    stop_requested.set()

        def watch() -> None:
            # The stdout reader keeps draining while the bridge pauses and exits.
            while not finished.is_set():
                if cancel is not None and cancel.is_set():
                    request_stop(Cancelled("cancelled"))
                elif stall_timeout is not None and time.monotonic() - last_line_at[0] > stall_timeout:
                    request_stop(
                        BridgeError(f"download stalled: no data for {stall_timeout:g} s", code="stalled")
                    )
                if stop_requested.is_set():
                    _stop(proc)
                    return
                finished.wait(0.1)

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()

        last: dict | None = None
        best_download = 0
        try:
            for line in proc.stdout:
                last_line_at[0] = time.monotonic()
                try:
                    event = json.loads(line)
                except ValueError:
                    continue  # engine noise that slipped onto stdout
                if not isinstance(event, dict):
                    continue
                kind = event.get("event")
                if kind == "progress":
                    done, total = int(event["done"]), int(event["total"])
                    phase = str(event.get("phase") or "download")
                    if phase == "download":
                        if done < best_download - RESTART_SLACK:
                            request_stop(
                                BridgeError("Bifrost restarted the download from zero", code="restarted")
                            )
                        best_download = max(best_download, done)
                    if on_progress is not None and not stop_requested.is_set():
                        on_progress(done, total, float(event["speed"]), phase)
                elif kind in ("result", "error"):
                    last = event
            proc.wait()
        except BaseException:
            _stop(proc)
            raise
        finally:
            finished.set()
            watcher.join()
            err_reader.join(timeout=5)

        finished_anyway = last is not None and last["event"] == "result" and proc.returncode == 0
        if stop and not finished_anyway:
            raise stop[0]
        if last is not None and last["event"] == "error":
            message = str(last.get("message", "bridge error"))
            code = last.get("code")
            if code == "no_firmware" or (code is None and message.startswith("no firmware")):
                raise NoFirmware(message)
            raise BridgeError(message, code=code)
        if last is None or proc.returncode != 0:
            tail = "".join(stderr_tail).strip()
            raise BridgeError(f"bridge exited with {proc.returncode} and no result: {tail}")
        return last

    # --- commands ----------------------------------------------------------

    def version_check(self) -> tuple[bool, str]:
        try:
            self.ensure_built()
            result = self._run(["version-check"])
        except BridgeError as e:
            return False, str(e)
        if result.get("ok") is True:
            return True, ""
        return False, "missing in Bifrost: " + ", ".join(result.get("missing", []))

    def latest(self, model: str, region: str) -> LatestResult:
        r = self._run(["latest", model, region])
        return LatestResult(ap=r["ap"], csc=r["csc"], cp=r["cp"], android=r["android"], version=r.get("version", ""))

    def imei(self, model: str, region: str) -> str:
        return str(self._run(["imei", model, region])["imei"])

    def download(
        self,
        model: str,
        region: str,
        version: str,
        outdir: Path,
        on_progress: ProgressCallback,
        cancel: threading.Event,
    ) -> Path:
        """Download and decrypt the firmware zip into outdir; cancel keeps the partial file.

        on_progress(done, total, speed, phase) with phase "download", "verify" or "decrypt".
        Raises Cancelled, NoFirmware, or BridgeError (code "stalled" after stall_timeout s
        without a line, "restarted" if Bifrost starts over from zero; both pause first).
        """
        Path(outdir).mkdir(parents=True, exist_ok=True)
        r = self._run(
            ["download", model, region, version, str(outdir)], on_progress, cancel, self.stall_timeout
        )
        return Path(r["path"])


def _stop(proc: subprocess.Popen) -> None:
    """SIGTERM (the bridge pauses its download task and exits), SIGKILL if it hangs."""
    if proc.poll() is not None:
        return
    try:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=TERMINATE_GRACE_S)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    except ProcessLookupError:
        pass
