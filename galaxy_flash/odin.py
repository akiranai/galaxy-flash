"""odin4 wrapper."""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from galaxy_flash.firmware import Parts

TAIL_POLL_S = 0.1
PROC = Path("/proc")
_EOL = re.compile(rb"\r\n|\r|\n")


def split_lines(data: bytes, after_cr: bool) -> tuple[list[bytes], bytes, bool]:
    """Split odin4's output into lines at \n, \r\n or a lone \r (a progress bar rewriting its
    line): every update is a line, for on_line and the silence timer. ``after_cr`` says the last
    read ended with \r, so a \n opening this one finishes that \r\n. Returns the lines, the
    unfinished rest and the new ``after_cr``."""
    if after_cr and data.startswith(b"\n"):
        data = data[1:]
    *lines, rest = _EOL.split(data)
    return lines, rest, data.endswith(b"\r")


def odin_pids(proc: Path = PROC) -> list[int]:
    """Pids of live processes named odin4 (``/proc/<pid>/comm``; a zombie is not flashing)."""
    found: list[int] = []
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if (entry / "comm").read_text().strip() != "odin4":
                continue
            stat = (entry / "stat").read_text()
        except OSError:
            continue  # it ended while we looked
        if stat[stat.rfind(")") + 2:][:1] in ("Z", "X"):
            continue
        found.append(int(entry.name))
    return sorted(found)


class Odin:
    def __init__(self, exe: str | None = None):
        self.exe = exe or os.environ.get("ODIN", "odin4")
        self.callback_error: Exception | None = None  # the first on_line failure of the last flash

    def devices(self) -> list[str]:
        try:
            out = subprocess.run(
                [self.exe, "-l"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=30,
            ).stdout
        except (OSError, subprocess.TimeoutExpired):
            return []
        return [line.strip() for line in out.splitlines() if line.strip()]

    def flash(
        self,
        parts: Parts,
        device: str,
        on_line: Callable[[str], None],
        output: Path | None = None,
        lock_fd: int | None = None,
    ) -> int:
        """Run odin4 to the end and return its exit code.

        odin4 is cut off from the app so nothing the app suffers can stop a flash halfway: it
        runs in its own session (no signal sent to the app's process group or terminal reaches
        it) and writes to ``output`` (appended; a temporary file if None), not to a pipe, so a
        dead reader can't break it. That file is tailed for ``on_line``; a callback that raises
        is skipped, never a reason to stop reading or to stop odin4.

        ``lock_fd`` (the app's single-instance flock, main.py) is inherited by odin4, so the lock
        stays held until odin4 exits even if the app dies first: a restarted app can't start a
        second odin4 on the same phone."""
        cmd = [self.exe, "-b", str(parts.bl), "-a", str(parts.ap)]
        if parts.cp is not None:
            cmd += ["-c", str(parts.cp)]
        cmd += ["-s", str(parts.home_csc), "-d", device, "--reboot"]
        self.callback_error = None
        temp = output is None
        if output is None:
            fd, name = tempfile.mkstemp(prefix="odin4-", suffix=".log")
            os.close(fd)
            output = Path(name)
        try:
            with open(output, "ab") as sink:
                start = sink.tell()
                try:
                    proc = subprocess.Popen(
                        cmd,
                        stdin=subprocess.DEVNULL,
                        stdout=sink,
                        stderr=subprocess.STDOUT,
                        start_new_session=True,
                        pass_fds=() if lock_fd is None else (lock_fd,),
                    )
                except OSError:
                    self._line(on_line, f"odin4 not found: {self.exe}")
                    return 127
            with open(output, "rb") as src:
                src.seek(start)
                rest = b""
                after_cr = False
                while True:
                    exited = proc.poll() is not None  # before reading: what it wrote is in the file
                    chunk = src.read()
                    if chunk:
                        lines, rest, after_cr = split_lines(rest + chunk, after_cr)
                        for raw in lines:
                            self._line(on_line, raw)
                        continue
                    if exited:
                        break
                    time.sleep(TAIL_POLL_S)
                if rest:
                    self._line(on_line, rest)
            return proc.returncode
        finally:
            if temp:
                output.unlink(missing_ok=True)

    def _line(self, on_line: Callable[[str], None], raw: bytes | str) -> None:
        # odin4 output is not always UTF-8; never die mid-flash on it
        text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
        try:
            on_line(text.rstrip("\r"))
        except Exception as e:  # noqa: BLE001 - odin4 runs: nothing here may stop the flash
            if self.callback_error is None:
                self.callback_error = e
