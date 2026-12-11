"""Backend: the Qt layer over Session, driven against the fake adb, odin4 and bridge.

Never the real phone: every executable is a fake from tests/fakes, passed in or set by env.
"""
import os
import shutil
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QSG_RENDER_LOOP"] = "basic"  # see test_qml_loads.py: the threaded loop segfaults offscreen

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer, QtMsgType, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication

sys.path.insert(0, str(Path(__file__).parent))
from test_session import NEW, OLD, make_zip  # noqa: E402

from galaxy_flash import backend as backend_mod  # noqa: E402
from galaxy_flash.backend import (  # noqa: E402
    OPT_BUTTONS, OPT_CLEANUP, OPT_DOWNLOAD, OPT_KEEP, OPT_REBOOT, OPT_STOP_QUIT, Backend,
)
from galaxy_flash.bridge import Bridge  # noqa: E402
from galaxy_flash.odin import Odin  # noqa: E402
from galaxy_flash.phone import Adb  # noqa: E402
from galaxy_flash.session import Outcome  # noqa: E402

FAKES = Path(__file__).resolve().parents[1] / "fakes"
TARGET_KEYS = {"build", "android", "blFrom", "blTo", "oneWay", "files"}


@pytest.fixture(scope="module")
def app():
    # QGuiApplication, not QCoreApplication: the QML tests in this process need a GUI app
    return QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture
def fake(tmp_path, monkeypatch):
    d = tmp_path / "fake"
    d.mkdir()
    monkeypatch.setenv("FAKE_DIR", str(d))
    monkeypatch.setenv("FAKE_BRIDGE_MODE", "ok")
    monkeypatch.setenv("GALAXY_FLASH_STATE", str(tmp_path / "state"))
    for name in ("FAKE_ODIN_FAIL", "FAKE_ODIN_SLOW", "FAKE_ODIN_BADBYTE"):
        monkeypatch.delenv(name, raising=False)
    (d / "state").write_text("normal")
    (d / "pda").write_text(OLD)
    (d / "battery").write_text("87")
    (d / "model").write_text("SM-S998B")
    return d


@pytest.fixture
def udev(tmp_path):
    rules = tmp_path / "udev"
    rules.mkdir()
    (rules / "60-odin4.rules").write_text('SUBSYSTEM=="usb", ATTR{idVendor}=="04e8", MODE="0666"\n')
    return rules


def pump(ms=10):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait_for(pred, timeout=15.0, what=""):
    deadline = time.monotonic() + timeout
    while not pred():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what or pred}")
        pump()


@pytest.fixture
def make(app, fake, udev, tmp_path):
    made = []

    def build(**kw):
        b = Backend(
            adb=Adb(str(FAKES / "adb")),
            odin=Odin(str(FAKES / "odin4")),
            bridge=Bridge(build_dir=tmp_path / "build", exe=str(FAKES / "bridge"), stall_timeout=5),
            downloads=tmp_path / "downloads",
            udev_dirs=[udev],
            java=shutil.which("python3"),
            poll=0.05,
            **kw,
        )
        made.append(b)
        return b

    yield build
    for b in made:
        b.shutdown(10_000)
    QCoreApplication.sendPostedEvents(None, 0)
    QCoreApplication.processEvents()


def zip_in_place(b):
    return make_zip(b.session.downloads / NEW / f"SM-S998B_{NEW}.zip")


def idle(b):
    return not b.busy


def to_update_check(b):
    b.start()
    wait_for(lambda: idle(b) and OPT_DOWNLOAD in b.options, what="the update check pause")
    assert b.step == 3


def to_hold(b):
    zip_in_place(b)
    to_update_check(b)
    b.answer(OPT_DOWNLOAD)
    wait_for(lambda: idle(b) and b.step == 6 and OPT_REBOOT in b.options, what="the Download mode pause")
    b.answer(OPT_REBOOT)
    wait_for(lambda: b.awaitingFlash, what="the hold")


def count_odin(b):
    calls = []
    real = b.session.odin.flash

    def flash(*a, **kw):
        calls.append(a)
        return real(*a, **kw)

    b.session.odin.flash = flash
    return calls


# --- the brief's tests -----------------------------------------------------------


def test_happy_path_reaches_boot_done(make, fake):
    b = make()
    odin = count_odin(b)
    assert b.stepStates == ["waiting"] * 8
    to_hold(b)
    assert b.step == 7 and b.stepStates[:6] == ["done"] * 6 and b.stepStates[6] == "warn"
    assert b.phone["model"] == "SM-S998B" and b.phone["ap"] == OLD and b.phone["csc_family"] == "OXE"
    assert b.latest == {"ap": NEW, "csc": "S998BOXE6EZK1", "cp": NEW, "android": "17"}
    assert b.options == [] and odin == []
    b.confirmFlash()
    wait_for(lambda: b.step == 8 and idle(b), what="first boot")
    assert b.stepStates == ["done"] * 8, (b.stepStates, b.message)
    assert len(odin) == 1 and (fake / "pda").read_text() == NEW
    assert b.phone["ap"] == NEW
    assert b.options == [OPT_CLEANUP, "Quit"]
    unpacked = b.session.zip_path.with_suffix("")
    assert unpacked.is_dir()
    b.answer(OPT_CLEANUP)
    wait_for(lambda: idle(b) and b.options == ["Quit"], what="cleanup")
    assert not unpacked.exists() and b.session.zip_path.exists()
    assert any("[FLASH] done" in line for line in b.logLines)


def test_answer_accepts_warning_and_continues(make, fake):
    (fake / "battery").write_text("30")
    b = make()
    b.start()
    wait_for(lambda: idle(b) and "Continue anyway" in b.options, what="the battery ask")
    assert b.step == 2 and b.stepStates[1] == "warn"
    assert {"level": "warn", "key": "battery"}.items() <= b.findings[0].items()
    assert set(b.findings[0]) == {"level", "key", "message"}
    b.answer("Continue anyway")
    wait_for(lambda: idle(b) and OPT_DOWNLOAD in b.options, what="the update check")
    assert b.step == 3 and b.stepStates[1] == "warn"
    assert "battery" in b.session.confirmed


def test_wait_and_charge_blocks_until_retry(make, fake):
    (fake / "battery").write_text("30")
    b = make()
    b.start()
    wait_for(lambda: idle(b) and "Wait and charge" in b.options)
    b.answer("Wait and charge")
    assert b.stepStates[1] == "blocked" and "battery" not in b.session.confirmed
    (fake / "battery").write_text("80")
    b.retry()
    wait_for(lambda: idle(b) and b.step == 3, what="phone done after charging")
    assert b.stepStates[1] == "done"


def test_answer_ignores_options_not_on_screen(make):
    b = make()
    to_update_check(b)
    b.answer("Continue anyway")
    b.answer(OPT_REBOOT)
    assert idle(b) and b.step == 3


def test_cancel_download_keeps_partial(make, monkeypatch):
    monkeypatch.setenv("FAKE_BRIDGE_MODE", "slow")
    b = make()
    to_update_check(b)
    b.answer(OPT_DOWNLOAD)
    wait_for(lambda: b.progress.get("done", 0) > 0, what="download progress")
    assert b.step == 4 and b.busy
    b.cancel()
    wait_for(lambda: idle(b), what="the cancelled download")
    assert b.stepStates[3] == "blocked" and b.message == "Download cancelled"
    partial = b.session.downloads / NEW / "fake.zip.enc4"
    assert partial.stat().st_size > 0
    size = partial.stat().st_size
    b.retry()  # resumes from the partial file
    wait_for(lambda: b.progress.get("done", 0) > size, what="resumed progress")
    b.cancel()
    wait_for(lambda: idle(b))


def test_close_during_download_asks_then_cancels_keeping_partial(make, monkeypatch):
    monkeypatch.setenv("FAKE_BRIDGE_MODE", "slow")
    b = make()
    quits = []
    b.quitRequested.connect(lambda: quits.append(1))
    to_update_check(b)
    b.answer(OPT_DOWNLOAD)
    wait_for(lambda: b.progress.get("done", 0) > 0)
    assert b.canClose() is False
    assert b.options == [OPT_STOP_QUIT, OPT_KEEP] and b.busy
    b.answer(OPT_KEEP)
    assert b.options == [] and b.busy
    assert b.canClose() is False
    b.answer(OPT_STOP_QUIT)
    wait_for(lambda: quits, what="quitRequested")
    assert idle(b) and b.canClose() is True
    assert (b.session.downloads / NEW / "fake.zip.enc4").stat().st_size > 0


def test_close_during_flash_is_refused(make, fake, monkeypatch):
    b = make()
    to_hold(b)
    assert b.canClose() is True  # waiting for the hold: nothing runs yet
    monkeypatch.setenv("FAKE_ODIN_SLOW", "1.5")
    b.confirmFlash()
    assert b.busy and b.canClose() is False
    pump(300)
    b.cancel()  # never stops odin4
    assert b.canClose() is False
    wait_for(lambda: b.step == 8, what="the flash to end")
    assert (fake / "pda").read_text() == NEW
    assert b.canClose() is True


def test_progress_updates_are_throttled(make):
    b = make()
    to_update_check(b)
    sent = {}

    def burst(on_progress, cancel):
        start = time.monotonic()
        n = 0
        while time.monotonic() - start < 1.0:
            n += 1
            on_progress(n, 10_000_000, 1000.0, "download")
            time.sleep(0.0005)
        sent["n"] = n
        return Outcome("error", "stopped", retryable=True)

    b.session.download = burst
    seen = []
    b.progressChanged.connect(lambda: seen.append((time.monotonic(), dict(b.progress))))
    b.answer(OPT_DOWNLOAD)
    wait_for(lambda: idle(b), what="the burst")
    updates = [p for _, p in seen if p]
    assert sent["n"] > 200
    assert 3 <= len(updates) <= 12, len(updates)  # 1 s at <= 10/s, plus the final flush
    last = b.progress
    assert last["done"] == sent["n"] and last["total"] == 10_000_000 and last["label"] == "download"
    assert last["eta"] == pytest.approx((10_000_000 - sent["n"]) / 1000.0)
    assert set(last) == {"done", "total", "speed", "eta", "label"}


# --- Ruling R15 ------------------------------------------------------------------


def test_confirm_flash_ignored_unless_awaiting(make):
    b = make()
    odin = count_odin(b)
    b.confirmFlash()
    assert "flash" not in b.session.confirmed and idle(b)
    zip_in_place(b)
    to_update_check(b)
    b.answer(OPT_DOWNLOAD)
    wait_for(lambda: idle(b) and b.step == 6)
    assert not b.awaitingFlash
    b.confirmFlash()
    assert "flash" not in b.session.confirmed and idle(b) and b.step == 6
    b.answer(OPT_BUTTONS)  # the fake phone is still in Android: waits for Download mode
    wait_for(lambda: b.busy)
    b.confirmFlash()
    assert "flash" not in b.session.confirmed
    b.cancel()
    wait_for(lambda: idle(b))
    assert odin == [] and not b.awaitingFlash


def test_double_confirm_starts_one_odin(make, monkeypatch):
    b = make()
    odin = count_odin(b)
    to_hold(b)
    monkeypatch.setenv("FAKE_ODIN_SLOW", "0.3")
    b.confirmFlash()
    b.confirmFlash()
    assert not b.awaitingFlash
    pump(50)
    b.confirmFlash()  # while odin4 runs
    wait_for(lambda: b.step == 8 and idle(b))
    assert len(odin) == 1
    assert "flash" not in b.session.confirmed  # no hold left over for a later flash()


def test_retry_at_flash_never_runs_odin(make, monkeypatch):
    b = make()
    odin = count_odin(b)
    to_hold(b)
    monkeypatch.setenv("FAKE_ODIN_FAIL", "1")
    b.confirmFlash()
    wait_for(lambda: idle(b), what="the failed flash")
    assert b.step == 7 and b.stepStates[6] == "blocked" and not b.awaitingFlash
    assert len(odin) == 1
    monkeypatch.delenv("FAKE_ODIN_FAIL")
    b.retry()
    wait_for(lambda: idle(b), what="the pre-flash checks")
    assert b.awaitingFlash and len(odin) == 1 and "flash" not in b.session.confirmed
    b.retry()  # also while the hold is armed: re-checks only
    wait_for(lambda: idle(b))
    assert b.awaitingFlash and len(odin) == 1
    b.session.confirmed.add("flash")  # even a stale confirm: retry is never a flash
    b.retry()
    wait_for(lambda: idle(b))
    assert b.awaitingFlash and len(odin) == 1


def test_target_always_a_dict(make):
    b = make()
    assert isinstance(b.target, dict) and set(b.target) == TARGET_KEYS
    assert b.target["oneWay"] is False and b.target["files"] == [] and b.oneWay is False
    to_hold(b)
    t = b.target
    assert set(t) == TARGET_KEYS
    assert t["build"] == NEW and t["android"] == "17" and (t["blFrom"], t["blTo"]) == ("5", "6")
    assert t["oneWay"] is True and b.oneWay is True
    assert [n.split("_")[0] for n in t["files"]] == ["BL", "AP", "CP", "HOME"]


# --- the other slots -------------------------------------------------------------


def test_pick_file_skips_the_download(make, tmp_path):
    b = make()
    to_update_check(b)
    zip_path = make_zip(tmp_path / "mine" / f"SM-S998B_{NEW}.zip")
    b.pickFile(zip_path.as_uri())
    wait_for(lambda: idle(b) and b.step == 6, what="verify of the picked file")
    assert b.session.zip_path == zip_path and b.stepStates[3:5] == ["done", "done"]


def test_set_region_reruns_the_update_check(make, monkeypatch):
    monkeypatch.setenv("FAKE_BRIDGE_MODE", "nofw")
    b = make()
    b.start()
    wait_for(lambda: idle(b) and b.step == 3 and "Try another region" in b.options)
    assert b.stepStates[2] == "blocked"
    monkeypatch.setenv("FAKE_BRIDGE_MODE", "ok")
    b.setRegion("bte")
    wait_for(lambda: idle(b) and OPT_DOWNLOAD in b.options)
    assert b.session.region == "BTE" and b.stepStates[2] == "done"


def test_manual_phone_replaces_the_wait(make, fake):
    (fake / "state").write_text("none")
    b = make()
    b.start()
    wait_for(lambda: b.step == 2 and b.busy and b.message.startswith("Waiting"), what="the USB wait")
    b.setManualPhone("SM-S998B", "DBT", OLD)
    wait_for(lambda: idle(b) and b.step >= 3)
    assert b.phone["model"] == "SM-S998B" and b.phone["ap"] == OLD and "battery" not in b.phone


def test_open_bifrost_starts_detached(make, tmp_path):
    marker = tmp_path / "bifrost-ran"
    script = tmp_path / "bifrost"
    script.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
    script.chmod(0o755)
    b = make(bifrost=str(script))
    b.openBifrost()
    wait_for(marker.exists, timeout=5)


def test_log_lines_are_capped(make):
    b = make()
    for i in range(600):
        b.session._log(f"line {i}")
    wait_for(lambda: b.logLines and b.logLines[-1].endswith("line 599"))
    assert len(b.logLines) == 500


# --- fix round 1 ------------------------------------------------------------------


def test_failed_picked_file_offers_download_again(make, tmp_path):
    b = make()
    zip_in_place(b)
    to_update_check(b)
    notes = tmp_path / "notes.txt"
    notes.write_text("not firmware")
    b.pickFile(notes.as_uri())
    wait_for(lambda: idle(b), what="the picked file")
    assert b.step == 4 and b.stepStates[3] == "blocked"
    assert OPT_DOWNLOAD in b.options and "Pick a file" in b.options
    b.answer(OPT_DOWNLOAD)
    wait_for(lambda: idle(b) and b.step == 6, what="download + verify")
    assert b.session.zip_path.name == f"SM-S998B_{NEW}.zip"


def test_verify_block_of_picked_zip_offers_download(make, tmp_path):
    b = make()
    zip_in_place(b)
    to_update_check(b)
    other = make_zip(tmp_path / "mine" / "other.zip", build="S918BXXS6EZK1")  # another model
    b.pickFile(other.as_uri())
    wait_for(lambda: idle(b) and b.step == 5, what="verify of the wrong zip")
    assert b.stepStates[4] == "blocked" and OPT_DOWNLOAD in b.options
    b.answer(OPT_DOWNLOAD)
    wait_for(lambda: idle(b) and b.step == 6, what="download + verify")
    assert b.session.zip_path.parent == b.session.downloads / NEW


def test_pick_file_during_download_cancels_and_uses_it(make, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_BRIDGE_MODE", "slow")
    b = make()
    to_update_check(b)
    b.answer(OPT_DOWNLOAD)
    wait_for(lambda: b.progress.get("done", 0) > 0, what="download progress")
    zip_path = make_zip(tmp_path / "mine" / f"SM-S998B_{NEW}.zip")
    b.pickFile(zip_path.as_uri())
    wait_for(lambda: idle(b) and b.step == 6, what="verify of the picked file")
    assert b.session.zip_path == zip_path
    assert (b.session.downloads / NEW / "fake.zip.enc4").stat().st_size > 0  # partial kept
    assert any(f"picked {zip_path}" in line for line in b.logLines)


def test_set_region_only_at_the_update_check(make):
    b = make()
    b.setRegion("BTE")
    assert b.session.region is None and idle(b)
    to_hold(b)
    b.setRegion("BTE")
    assert b.session.region is None and b.awaitingFlash
    assert any("ignored region" in line for line in b.logLines)


def test_non_retryable_error_has_no_retry(make):
    b = make()
    to_update_check(b)
    calls = []

    def fail(on_progress, cancel):
        calls.append(1)
        return Outcome("error", "This build can't be downloaded.", retryable=False)

    b.session.download = fail
    assert b.canRetry is True
    b.answer(OPT_DOWNLOAD)
    wait_for(lambda: idle(b))
    assert b.stepStates[3] == "blocked" and b.canRetry is False
    b.retry()
    assert idle(b) and calls == [1]
    b.session.download = lambda p, c: Outcome("error", "Network down", retryable=True)
    b.answer(OPT_DOWNLOAD)
    wait_for(lambda: idle(b))
    assert b.canRetry is True


def test_job_survives_a_deleted_backend():
    from galaxy_flash.backend import _Job

    def gone(out):
        raise RuntimeError("Signal source has been deleted")

    _Job(lambda: Outcome("done", "x"), gone).run()  # must not raise


# --- main.py with the real Backend (Task 7, deferred step 6) ---------------------


def test_main_runs_with_the_real_backend(app, fake, tmp_path, monkeypatch):
    from galaxy_flash import main as app_main

    for env, name in (("ADB", "adb"), ("ODIN", "odin4"), ("BRIDGE", "bridge")):
        monkeypatch.setenv(env, str(FAKES / name))
    monkeypatch.setenv("GALAXY_FLASH_DOWNLOADS", str(tmp_path / "downloads"))
    made = []

    class Recorded(Backend):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            made.append(self)

    monkeypatch.setattr(backend_mod, "Backend", Recorded)
    seen: list[str] = []

    def handler(kind, context, text):
        if kind != QtMsgType.QtDebugMsg:
            seen.append(f"{context.file}:{context.line}: {text}")

    previous = qInstallMessageHandler(handler)
    # Stoppable timers and exit(0): nothing may fire into a later test's event loop.
    poll, guard = QTimer(), QTimer()
    guard.setSingleShot(True)

    def quit_when_settled():
        if made and not made[0].busy and made[0].stepStates[0] != "waiting":
            poll.stop()
            guard.stop()
            QCoreApplication.exit(0)

    poll.timeout.connect(quit_when_settled)
    guard.timeout.connect(lambda: QCoreApplication.exit(0))  # never hang the suite
    try:
        poll.start(50)
        guard.start(20_000)
        assert app_main.run() == 0
    finally:
        poll.stop()
        guard.stop()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qInstallMessageHandler(previous)
    assert not poll.isActive() and not guard.isActive()
    assert len(made) == 1
    b = made[0]
    assert b.stepStates[0] in ("done", "blocked")  # the host's udev rule decides, not the test
    assert b.session.downloads == tmp_path / "downloads"
    assert os.environ["QSG_RENDER_LOOP"] == "basic"
    assert seen == []


# --- I1: the app survives signals while odin4 flashes ----------------------------


def _child(fake, tmp_path, slow):
    import subprocess

    env = dict(os.environ, FAKE_DIR=str(fake), GALAXY_FLASH_STATE=str(tmp_path / "state"),
               FAKE_BRIDGE_MODE="ok", FAKE_ODIN_SLOW=slow, CHILD_TMP=str(tmp_path))
    return subprocess.Popen(
        [sys.executable, str(Path(__file__).parent / "backend_child.py")],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env,
        start_new_session=True,  # its own process group: killpg reaches the child, nothing of ours
    )


def _wait_file(path, timeout=30.0):
    deadline = time.monotonic() + timeout
    while not path.exists():
        assert time.monotonic() < deadline, f"timed out waiting for {path}"
        time.sleep(0.02)


def _reap(child, fake):
    import signal

    if child.poll() is None:
        child.kill()
        child.wait()
    pid_file = fake / "odin.pid"
    if pid_file.exists() and not (fake / "completed").exists():
        try:
            os.kill(int(pid_file.read_text().split()[0]), signal.SIGKILL)  # our test's fake odin4
        except (ProcessLookupError, ValueError):
            pass


def test_signals_mid_flash_wait_for_odin_then_quit(fake, tmp_path):
    import signal

    child = _child(fake, tmp_path, "2")
    try:
        _wait_file(fake / "odin.pid")
        time.sleep(0.3)
        child.send_signal(signal.SIGTERM)
        os.killpg(child.pid, signal.SIGINT)  # Ctrl-C in the terminal it was started from
        child.send_signal(signal.SIGHUP)  # the terminal closed
        time.sleep(0.5)
        assert child.poll() is None, child.stdout.read()  # the app stays while odin4 runs
        assert not (fake / "completed").exists()
        out, _ = child.communicate(timeout=30)
        assert (fake / "completed").exists() and (fake / "pda").read_text() == NEW
        assert "FLASHING" in out
        end = [line for line in out.splitlines() if line.startswith("END ")]
        assert end, out
        _, step, states, log = end[0].split(" ", 3)
        assert states.split(",")[6] == "done", out  # the flash finished and was reported
        assert child.returncode == 0  # then it quit cleanly, as asked
        log_text = Path(log).read_text()
        assert "[FLASH] done" in log_text and "SIGTERM" in log_text
    finally:
        _reap(child, fake)


def test_killed_app_mid_flash_leaves_odin_running(fake, tmp_path):
    child = _child(fake, tmp_path, "1.5")
    try:
        _wait_file(fake / "odin.pid")
        time.sleep(0.3)
        child.kill()
        child.wait(timeout=10)
        _wait_file(fake / "completed", timeout=15)
        assert (fake / "pda").read_text() == NEW
        logs = list((tmp_path / "state").glob("*-odin4.log"))
        assert len(logs) == 1 and "Close Connection" in logs[0].read_text()
    finally:
        _reap(child, fake)


def test_try_again_after_reseat_rearms_the_hold(make, fake, monkeypatch):
    b = make()
    odin = count_odin(b)
    to_hold(b)
    monkeypatch.setenv("FAKE_ODIN_FAIL", "1")
    b.confirmFlash()
    wait_for(lambda: idle(b), what="the failed flash")
    monkeypatch.delenv("FAKE_ODIN_FAIL")
    (fake / "odin_devices").write_text("/dev/bus/usb/003/011\n")  # cable re-seated
    b.retry()
    wait_for(lambda: idle(b), what="the pre-flash checks")
    assert b.awaitingFlash and len(odin) == 1, b.message
    b.confirmFlash()
    wait_for(lambda: b.step == 8 and idle(b), what="first boot")
    assert len(odin) == 2 and odin[1][1] == "/dev/bus/usb/003/011"


# --- I4: a silent odin4 gets guidance, never a kill --------------------------------


def test_silent_odin_shows_how_long_and_what_to_do(make, fake, monkeypatch):
    monkeypatch.setattr(backend_mod, "ODIN_SILENCE_S", 0.5)
    b = make()
    to_hold(b)
    monkeypatch.setenv("FAKE_ODIN_SILENT", "1.5")
    monkeypatch.setenv("FAKE_ODIN_SLOW", "1")  # then it talks again
    b.confirmFlash()
    wait_for(lambda: "pkill odin4" in b.message, timeout=10, what="the silence guidance")
    assert "printed nothing for" in b.message and "Look at the phone" in b.message
    assert "Try again" in b.message
    assert b.busy and b.canClose() is False  # never killed, the window still stays
    wait_for(lambda: b.message == backend_mod.FLASHING, timeout=10, what="odin4 talking again")
    wait_for(lambda: b.step == 8 and idle(b), what="first boot")
    assert (fake / "completed").exists()


def test_silence_text_counts_minutes():
    assert backend_mod.silence_text(185).startswith("odin4 has printed nothing for 3 min 5 s.")
    assert backend_mod.silence_text(42).startswith("odin4 has printed nothing for 42 s.")


def test_silence_text_makes_the_phone_the_arbiter():
    text = backend_mod.silence_text(185)
    wait = text.index("while its blue progress bar moves, keep waiting")
    stop = text.index("pkill odin4")
    assert wait < stop  # waiting comes first; the kill only after the bar stopped
    assert "Only if the phone's bar has not moved for 10 minutes" in text
    assert "a big partition can take a while" in text
    assert "never unplug while it moves" in text
    assert "if it stays silent" not in text  # odin4's silence alone is no reason to stop it


def test_readme_makes_the_phone_the_arbiter():
    readme = (Path(backend_mod.__file__).parents[1] / "README.md").read_text()
    assert "if it stays silent, stop" not in readme
    assert "blue progress bar" in readme and "10 minutes" in readme


def test_ignored_reboots_offer_the_buttons(make, fake):
    (fake / "reboot_ignored").write_text("10")
    b = make()
    b.session.reboot_retry = 0.05
    zip_in_place(b)
    to_update_check(b)
    b.answer(OPT_DOWNLOAD)
    wait_for(lambda: idle(b) and b.step == 6 and OPT_REBOOT in b.options)
    b.answer(OPT_REBOOT)
    wait_for(lambda: idle(b) and OPT_BUTTONS in b.options, what="the buttons fallback")
    assert b.step == 6 and b.stepStates[5] == "blocked" and "Vol Down + Vol Up" in b.message
    (fake / "state").write_text("download")  # the owner used the buttons
    b.answer(OPT_BUTTONS)
    wait_for(lambda: b.awaitingFlash, what="the hold")


def test_backup_reminder_says_how_to_leave_download_mode(make):
    b = make()
    zip_in_place(b)
    to_update_check(b)
    b.answer(OPT_DOWNLOAD)
    wait_for(lambda: idle(b) and b.step == 6 and OPT_REBOOT in b.options)
    assert "hold Vol Down + Power for about 7 s" in b.message


def test_damaged_download_delete_and_download_again(make):
    sys.path.insert(0, str(Path(__file__).parent))
    from test_session import corrupt

    b = make()
    corrupt(zip_in_place(b))
    to_update_check(b)
    b.answer(OPT_DOWNLOAD)
    wait_for(lambda: idle(b) and b.step == 5, what="the damaged verify")
    assert b.stepStates[4] == "blocked"
    assert b.options[0] == backend_mod.OPT_REDOWNLOAD and OPT_DOWNLOAD not in b.options
    b.answer(backend_mod.OPT_REDOWNLOAD)
    wait_for(lambda: idle(b) and b.step == 5 and b.stepStates[3] == "done", what="the new download")


# --- R1: odin4 inherits the instance lock ----------------------------------------


def test_backend_hands_its_lock_to_odin4(make, fake, tmp_path):
    from galaxy_flash.main import instance_lock, release_lock

    fd = instance_lock(tmp_path / "lockstate")
    try:
        b = make(lock_fd=fd)
        to_hold(b)
        b.confirmFlash()
        wait_for(lambda: b.step == 8 and idle(b), what="first boot")
        lock_file = str((tmp_path / "lockstate" / "galaxy-flash.lock").resolve())
        assert lock_file in [line.split(" ", 1)[1] for line in (fake / "odin.fds").read_text().splitlines()]
    finally:
        release_lock(fd)


# --- R3: a \r progress bar keeps the silence timer quiet ---------------------------


def test_carriage_return_progress_is_not_silence(make, fake, monkeypatch):
    monkeypatch.setattr(backend_mod, "ODIN_SILENCE_S", 0.5)
    b = make()
    to_hold(b)
    monkeypatch.setenv("FAKE_ODIN_CR", "20")  # 2 s of \r-only progress, never 0.5 s quiet
    b.confirmFlash()
    seen = []
    wait_for(lambda: seen.append(b.message) or (b.step == 8 and idle(b)), what="first boot")
    assert not any("printed nothing" in m for m in seen), [m for m in seen if "printed" in m]
    log = b.session.log_path.read_text()
    assert "odin4: Upload 1%" in log and "odin4: Upload 20%" in log


# --- B: the flash progress bar ---------------------------------------------------

ODIN_LOG = Path(__file__).resolve().parents[1] / "fixtures" / "odin4-real.log"
FLASH_KEYS = {"done", "total", "speed", "eta", "label", "stage", "stageText", "image", "images", "written",
              "elapsed", "silent"}


def test_flash_progress_follows_odin4_throttled(make, fake, monkeypatch):
    b = make()
    to_hold(b)
    monkeypatch.setenv("FAKE_ODIN_REPLAY", str(ODIN_LOG))
    monkeypatch.setenv("FAKE_ODIN_REPLAY_S", "1.5")
    seen = []
    b.progressChanged.connect(lambda: seen.append(dict(b.progress)))
    started = time.monotonic()
    b.confirmFlash()
    first = b.progress
    assert set(first) == FLASH_KEYS
    assert first["done"] == 0 and first["total"] == 100 and first["stage"] == "starting"
    wait_for(lambda: b.step == 7 and not b.busy or b.step == 8, what="the flash to end")
    took = time.monotonic() - started
    flash = [p for p in seen if p.get("stage")]
    assert 4 <= len(flash) <= took * 10 + 4, (len(flash), took)  # odin4 printed 140+ lines
    dones = [p["done"] for p in flash]
    assert dones == sorted(dones)
    stages = []
    for p in flash:
        if not stages or stages[-1] != p["stage"]:
            stages.append(p["stage"])
    order = ["starting", "checking", "connecting", "partitions", "writing", "finishing", "done"]
    assert stages == [s for s in order if s in stages] and stages[-1] == "done"
    assert "writing" in stages
    assert any(p["stage"] == "writing" and p["image"] and p["label"] == f"Writing · {p['image']}"
               for p in flash)
    last = flash[-1]
    assert set(last) == FLASH_KEYS
    assert last["done"] == 100 and last["total"] == 100 and last["images"] == last["written"] == 42
    assert last["image"] == "optics.img.lz4" and last["stageText"] == "Done"
    assert last["elapsed"] >= 1 and last["silent"] >= 0
    wait_for(lambda: b.step == 8 and idle(b), what="first boot")


def test_flash_progress_is_cleared_by_the_pre_flash_checks(make, fake, monkeypatch):
    b = make()
    to_hold(b)
    monkeypatch.setenv("FAKE_ODIN_FAIL", "1")
    b.confirmFlash()
    wait_for(lambda: idle(b), what="the failed flash")
    assert b.progress.get("stage")  # what odin4 got to stays on screen after a failure
    monkeypatch.delenv("FAKE_ODIN_FAIL")
    b.retry()
    wait_for(lambda: idle(b) and b.awaitingFlash, what="the hold again")
    assert b.progress == {}


# --- A: Maintenance mode at step 6 ---------------------------------------------------


def to_download_mode_pause(b):
    zip_in_place(b)
    to_update_check(b)
    b.answer(OPT_DOWNLOAD)
    wait_for(lambda: idle(b) and b.step == 6 and OPT_REBOOT in b.options, what="the Download mode pause")


def test_download_mode_pause_offers_maintenance_mode_first(make):
    b = make()
    to_download_mode_pause(b)
    assert b.options == [backend_mod.OPT_MAINTENANCE, OPT_REBOOT, OPT_BUTTONS]
    assert "only from Maintenance mode" in b.message
    assert "can open" in b.message and "you turn it on" in b.message


def test_maintenance_option_opens_the_screen_then_waits(make, fake):
    b = make()
    to_download_mode_pause(b)
    b.answer(backend_mod.OPT_MAINTENANCE)
    wait_for(lambda: "Create log" in b.message, what="what to do on the phone")
    assert b.busy and b.step == 6
    assert "oneui://maintenance-mode" in (fake / "am_start").read_text()
    (fake / "state").write_text("gone")  # the phone restarts into Maintenance mode: adb is gone
    pump(300)
    assert b.busy and "Create log" in b.message  # still waiting, not "phone lost"
    (fake / "state").write_text("download")
    wait_for(lambda: b.awaitingFlash, what="the hold")
    assert not (fake / "reboot_count").exists()


def test_refused_reboot_asks_for_maintenance_mode(make, fake):
    (fake / "reboot_refused").write_text("4")
    b = make()
    to_download_mode_pause(b)
    b.answer(OPT_REBOOT)
    wait_for(lambda: idle(b) and backend_mod.OPT_MAINTENANCE in b.options, what="the refusal")
    assert b.step == 6 and b.stepStates[5] == "warn"
    assert "refused Download mode" in b.message
    assert b.options == [backend_mod.OPT_MAINTENANCE, OPT_BUTTONS]
    assert (fake / "reboot_count").read_text() == "1"
    b.answer(backend_mod.OPT_MAINTENANCE)
    wait_for(lambda: "Create log" in b.message, what="Maintenance mode opened")
    (fake / "state").write_text("download")
    wait_for(lambda: b.awaitingFlash, what="the hold")
    assert (fake / "reboot_count").read_text() == "1"


def test_refusal_buttons_option_waits_for_the_buttons(make, fake):
    (fake / "reboot_refused").write_text("4")
    b = make()
    to_download_mode_pause(b)
    b.answer(OPT_REBOOT)
    wait_for(lambda: idle(b) and OPT_BUTTONS in b.options, what="the refusal")
    (fake / "state").write_text("download")
    b.answer(OPT_BUTTONS)
    wait_for(lambda: b.awaitingFlash, what="the hold")
    assert not (fake / "am_start").exists() and (fake / "reboot_count").read_text() == "1"


def test_readme_explains_maintenance_mode():
    readme = (Path(backend_mod.__file__).parents[1] / "README.md").read_text()
    assert "## Download mode needs Maintenance mode" in readme
    section = readme.split("## Download mode needs Maintenance mode", 1)[1].split("\n## ", 1)[0]
    for words in ("Battery and device care", "Create log", "Vol Up + Vol Down", backend_mod.OPT_MAINTENANCE,
                  "Maintenance mode → Exit"):
        assert words in section, words


# --- review 1 ------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["reseat", "odin_running", "no_device"])
def test_hold_that_never_reaches_odin4_leaves_no_progress(make, fake, monkeypatch, how):
    b = make()
    odin = count_odin(b)
    to_hold(b)
    if how == "reseat":
        (fake / "odin_devices").write_text("/dev/bus/usb/003/011\n")  # the hold was for the old path
    elif how == "odin_running":
        monkeypatch.setattr("galaxy_flash.session.odin_pids", lambda: [4242])
    else:
        (fake / "state").write_text("gone")
    b.confirmFlash()
    wait_for(lambda: idle(b), what="the refused flash")
    assert odin == []
    assert b.progress == {}, b.progress  # never "0 % STARTING ODIN4" next to the hold or Retry


def test_failed_flash_progress_says_stopped_not_done(make, fake, monkeypatch):
    """odin4 wrote part of the firmware, closed the connection and failed (no FAIL line)."""
    b = make()
    to_hold(b)
    monkeypatch.setattr(b.session, "flash", lambda on_line: (
        [on_line(x) for x in ("Upload Binaries", "super.img.lz4", "(45%)", "Close Connection")],
        Outcome("error", "Flash failed (odin4 exit 1).", retryable=True))[1])
    b.confirmFlash()
    wait_for(lambda: idle(b), what="the failed flash")
    assert b.progress["stage"] == "failed" and b.progress["done"] == 45, b.progress
    assert b.progress["stageText"] != "Done"


def test_successful_flash_progress_ends_done_even_after_a_fail_line(make, fake, monkeypatch):
    """odin4 exited 0, so the bar ends on Done at 100 % whatever text it printed on the way."""
    b = make()
    to_hold(b)
    monkeypatch.setattr(b.session, "flash", lambda on_line: (
        [on_line(x) for x in ("Upload Binaries", "super.img.lz4", "(98%)", "Fail to read something", "Close Connection")],
        Outcome("done", "Flashed."))[1])
    b.confirmFlash()
    wait_for(lambda: b.progress.get("stage") == "done", what="Done at the end of the flash")
    assert b.progress["stage"] == "done" and b.progress["done"] == 100, b.progress


def test_retry_after_refusal_never_reboots_again(make, fake):
    (fake / "reboot_refused").write_text("4")
    b = make()
    to_download_mode_pause(b)
    b.answer(OPT_REBOOT)
    wait_for(lambda: idle(b) and backend_mod.OPT_MAINTENANCE in b.options, what="the refusal")
    assert (fake / "reboot_count").read_text() == "1"
    b.retry()
    wait_for(lambda: idle(b), what="the retry")
    pump(200)
    assert (fake / "reboot_count").read_text() == "1"
    assert "refused Download mode" in b.message and backend_mod.OPT_MAINTENANCE in b.options
