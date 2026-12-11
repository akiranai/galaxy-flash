from pathlib import Path

import pytest

from galaxy_flash.firmware import Parts
from galaxy_flash.odin import Odin

FAKES = Path(__file__).parent.parent / "fakes"


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DIR", str(tmp_path))
    monkeypatch.delenv("FAKE_ODIN_FAIL", raising=False)
    (tmp_path / "state").write_text("download")
    (tmp_path / "pda").write_text("S998BXXS5DZDP")
    return tmp_path


@pytest.fixture
def odin(fake):
    return Odin(str(FAKES / "odin4"))


def parts(cp=True):
    return Parts(
        bl=Path("BL_S998BXXS6EZK1_x.tar.md5"),
        ap=Path("AP_S998BXXS6EZK1_x.tar.md5"),
        cp=Path("CP_S998BXXS6EZK1_x.tar.md5") if cp else None,
        home_csc=Path("HOME_CSC_OXE_S998BOXE6EZK1_x.tar.md5"),
    )


def test_odin_devices_only_in_download(fake, odin):
    assert odin.devices() == ["/dev/bus/usb/003/007"]
    (fake / "state").write_text("normal")
    assert odin.devices() == []


def test_flash_command_line(fake, odin):
    assert odin.flash(parts(), "/dev/bus/usb/003/007", lambda _l: None) == 0
    argv = (fake / "argv").read_text().split("\n")
    assert argv[argv.index("-s") + 1] == "HOME_CSC_OXE_S998BOXE6EZK1_x.tar.md5"
    assert "--reboot" in argv
    assert argv[argv.index("-d") + 1] == "/dev/bus/usb/003/007"
    assert "-c" in argv
    assert (fake / "pda").read_text() == "S998BXXS6EZK1"
    assert (fake / "state").read_text() == "normal"


def test_flash_without_cp(fake, odin):
    odin.flash(parts(cp=False), "/dev/x", lambda _l: None)
    assert "-c" not in (fake / "argv").read_text().split("\n")


def test_flash_failure_exit_code(fake, odin, monkeypatch):
    monkeypatch.setenv("FAKE_ODIN_FAIL", "1")
    assert odin.flash(parts(), "/dev/x", lambda _l: None) == 1
    assert (fake / "pda").read_text() == "S998BXXS5DZDP"


def test_flash_streams_lines(odin):
    lines: list[str] = []
    odin.flash(parts(), "/dev/x", lines.append)
    assert "Setup Connection" in lines
    assert lines[-1] == "Close Connection"


def test_flash_missing_binary_returns_127(tmp_path):
    lines: list[str] = []
    assert Odin(str(tmp_path / "nope")).flash(parts(), "/dev/x", lines.append) == 127
    assert lines and lines[0].startswith("odin4 not found")


def test_flash_survives_non_utf8_output(fake, odin, monkeypatch):
    monkeypatch.setenv("FAKE_ODIN_BADBYTE", "1")
    lines = []
    assert odin.flash(parts(), "/dev/bus/usb/003/007", lines.append) == 0
    assert any(l.startswith("Upload ") for l in lines)
    assert "Close Connection" in lines
    monkeypatch.setenv("FAKE_ODIN_FAIL", "1")
    assert odin.flash(parts(), "/dev/bus/usb/003/007", lambda l: None) == 1


# --- I1: odin4 outlives the app ------------------------------------------------


def wait_file(path, timeout=10.0):
    import time

    deadline = time.monotonic() + timeout
    while not path.exists():
        assert time.monotonic() < deadline, f"timed out waiting for {path}"
        time.sleep(0.02)


@pytest.fixture
def reap_fake(fake):
    """Kill a fake odin4 a failed test left behind (a process this test started, via the child)."""
    import os
    import signal

    yield
    pid_file = fake / "odin.pid"
    if pid_file.exists() and not (fake / "completed").exists():
        try:
            os.kill(int(pid_file.read_text().split()[0]), signal.SIGKILL)
        except (ProcessLookupError, ValueError):
            pass


def test_flash_runs_in_its_own_session(fake, odin, tmp_path):
    import os

    assert odin.flash(parts(), "/dev/x", lambda _l: None, output=tmp_path / "odin4.log") == 0
    pid, pgid, sid = (int(x) for x in (fake / "odin.pid").read_text().split())
    assert pgid == pid and sid == pid  # its own session and process group: no group signal reaches it
    assert pgid != os.getpgrp()


def test_flash_output_goes_to_a_file(fake, odin, tmp_path):
    out = tmp_path / "odin4.log"
    out.write_text("an earlier attempt\n")
    lines = []
    assert odin.flash(parts(), "/dev/x", lines.append, output=out) == 0
    assert lines[0].startswith("Check file") and lines[-1] == "Close Connection"
    assert "an earlier attempt" not in lines  # only this attempt's lines are streamed
    text = out.read_text()
    assert text.startswith("an earlier attempt\n") and "Close Connection" in text


def test_flash_without_output_file_leaves_no_temp(fake, odin, tmp_path, monkeypatch):
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    lines = []
    assert odin.flash(parts(), "/dev/x", lines.append) == 0
    assert lines[-1] == "Close Connection"
    assert not list(tmp_path.glob("odin4-*"))


@pytest.mark.parametrize("how", ["kill_app", "group_int_hup", "term_app"])
def test_odin_survives_the_app(fake, tmp_path, monkeypatch, reap_fake, how):
    """The app is killed or signalled mid-flash: the fake odin4 still finishes."""
    import os
    import signal
    import subprocess
    import sys
    import time

    monkeypatch.setenv("FAKE_ODIN_SLOW", "1.5")  # prints a line every 0.1 s: a pipe would break
    child = subprocess.Popen(
        [sys.executable, str(Path(__file__).parent / "odin_child.py"), str(FAKES / "odin4"),
         str(tmp_path / "odin4.log")],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,  # its own group, so killpg below reaches only it (and what shares it)
    )
    try:
        wait_file(fake / "odin.pid")
        time.sleep(0.3)
        if how == "kill_app":
            child.kill()
        elif how == "group_int_hup":
            os.killpg(child.pid, signal.SIGINT)
            os.killpg(child.pid, signal.SIGHUP)
        else:
            child.terminate()
        child.wait(timeout=10)
        wait_file(fake / "completed", timeout=10)
        assert (fake / "pda").read_text() == "S998BXXS6EZK1"
        assert "Close Connection" in (tmp_path / "odin4.log").read_text()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


def test_raising_callback_keeps_draining(fake, odin, monkeypatch):
    monkeypatch.setenv("FAKE_ODIN_SLOW", "0.5")
    seen = []

    def boom(line):
        seen.append(line)
        raise RuntimeError("reader broke")

    assert odin.flash(parts(), "/dev/bus/usb/003/007", boom) == 0  # never killed, never raised
    assert (fake / "completed").exists() and (fake / "pda").read_text() == "S998BXXS6EZK1"
    assert seen[-1] == "Close Connection"  # every line still offered


# --- R1: odin4 holds the app's instance lock until it exits -------------------------


def _lock_free(state):
    from galaxy_flash.main import instance_lock, release_lock

    fd = instance_lock(state)
    if fd is None:
        return False
    release_lock(fd)
    return True


def test_odin4_keeps_the_instance_lock_after_the_app_dies(fake, tmp_path, monkeypatch, reap_fake):
    """The app is SIGKILLed mid-flash; the odin4 it started still holds the lock, so a restarted
    app can't start a second odin4. The lock frees when odin4 exits."""
    import subprocess
    import sys
    import time

    state = tmp_path / "lockstate"
    monkeypatch.setenv("FAKE_ODIN_SLOW", "1.5")
    child = subprocess.Popen(
        [sys.executable, str(Path(__file__).parent / "odin_child.py"), str(FAKES / "odin4"),
         str(tmp_path / "odin4.log"), str(state)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        wait_file(fake / "odin.pid")
        child.kill()
        child.wait(timeout=10)
        assert not (fake / "completed").exists()
        assert not _lock_free(state)  # the app is gone, its odin4 still holds the lock
        lock_file = str((state / "galaxy-flash.lock").resolve())
        assert any(line.split(" ", 1)[1] == lock_file for line in (fake / "odin.fds").read_text().splitlines())
        wait_file(fake / "completed", timeout=10)
        deadline = time.monotonic() + 10
        while not _lock_free(state):  # odin4 exits right after `completed`
            assert time.monotonic() < deadline, "the lock was not freed after odin4 exited"
            time.sleep(0.05)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


def test_flash_without_a_lock_passes_no_extra_fd(fake, odin):
    assert odin.flash(parts(), "/dev/x", lambda _l: None) == 0
    targets = [line.split(" ", 1)[1] for line in (fake / "odin.fds").read_text().splitlines()]
    assert not any(t.endswith("galaxy-flash.lock") for t in targets)


# --- R1, second layer: a running odin4 is seen by name --------------------------------


def _proc_entry(root, pid, comm, state="S"):
    d = root / str(pid)
    d.mkdir(parents=True)
    (d / "comm").write_text(comm + "\n")
    (d / "stat").write_text(f"{pid} ({comm}) {state} 1 {pid} {pid} 0 -1\n")


def test_odin_pids_finds_live_odin4_only(tmp_path):
    from galaxy_flash.odin import odin_pids

    proc = tmp_path / "proc"
    _proc_entry(proc, 101, "odin4")
    _proc_entry(proc, 102, "odin4", state="Z")  # exited, not reaped yet: not flashing
    _proc_entry(proc, 103, "bash")
    _proc_entry(proc, 104, "odin4x")
    (proc / "self").mkdir()
    (proc / "105").mkdir()  # vanished between listing and reading
    assert odin_pids(proc) == [101]


def test_odin_pids_sees_a_real_process_named_odin4():
    import subprocess
    import sys

    from galaxy_flash.odin import odin_pids

    child = subprocess.Popen(
        [sys.executable, str(Path(__file__).parent / "named_odin4.py")], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True,
    )
    try:
        assert child.stdout.readline().strip() == "named"
        assert child.pid in odin_pids()
    finally:
        child.kill()
        child.wait()
    assert child.pid not in odin_pids()



# --- R3: \r-only progress counts as lines ---------------------------------------------


def test_carriage_return_progress_is_streamed_line_by_line(fake, odin, monkeypatch):
    import time

    monkeypatch.setenv("FAKE_ODIN_CR", "8")
    seen = []
    assert odin.flash(parts(), "/dev/x", lambda l: seen.append((time.monotonic(), l))) == 0
    end = time.monotonic()
    lines = [l for _, l in seen]
    assert [l for l in lines if l.startswith("Upload ")] == [f"Upload {k}%" for k in range(1, 9)]
    assert not any("\r" in l for l in lines)
    assert "" not in lines  # the closing \r\n is one line end, not two
    assert lines[-1] == "Close Connection"
    first = next(t for t, l in seen if l == "Upload 1%")
    assert end - first > 0.4  # it arrived while odin4 still ran, not at the end


@pytest.mark.parametrize("reads,expected", [
    ([b"a\rb\rc\n"], ["a", "b", "c"]),
    ([b"a\r", b"\nb\n"], ["a", "b"]),  # \r\n split across two reads
    ([b"a\r", b"b\r", b"\r\n"], ["a", "b", ""]),
    ([b"a\r\n\r\nb\n"], ["a", "", "b"]),  # a real blank line survives
    ([b"part", b"ial\r"], ["partial"]),
])
def test_split_lines_across_reads(reads, expected):
    from galaxy_flash.odin import split_lines

    out, rest, after_cr = [], b"", False
    for chunk in reads:
        lines, rest, after_cr = split_lines(rest + chunk, after_cr)
        out += [l.decode() for l in lines]
    assert out == expected and rest == b""
