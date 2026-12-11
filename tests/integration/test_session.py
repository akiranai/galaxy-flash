"""Session: the eight steps against the fake adb, odin4 and bridge (never the real phone)."""

import errno
import hashlib
import io
import shutil
import tarfile
import threading
import time
import zipfile
from collections import namedtuple
from pathlib import Path

import pytest

import galaxy_flash.session as session_mod
from galaxy_flash.bridge import Bridge
from galaxy_flash.odin import Odin
from galaxy_flash.phone import Adb
from galaxy_flash.session import ManualPhone, Outcome, Session, Step

FAKES = Path(__file__).resolve().parents[1] / "fakes"
NEW = "S998BXXS6EZK1"  # what the fake bridge reports as latest
OLD = "S998BXXS5EZJ1"  # bootloader rev 5, older build


def tar_md5(path: Path, payload: bytes) -> None:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        info = tarfile.TarInfo("a.img")
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))
    data = buf.getvalue()
    path.write_bytes(data + f"{hashlib.md5(data).hexdigest()}  {path.name.removesuffix('.md5')}\n".encode())


def make_zip(path: Path, build=NEW, family="OXE", cp=True, plain_csc=True, subdir="") -> Path:
    src = path.parent / (path.stem + "-src")
    src.mkdir(parents=True)
    names = [f"BL_{build}_CL1_user.tar.md5", f"AP_{build}_CL1_user_low_ship.tar.md5",
             f"HOME_CSC_{family}_{build[:5]}{family}{build[-5:]}_CL1_user.tar.md5"]
    if cp:
        names.append(f"CP_{build}_CP1_user.tar.md5")
    if plain_csc:
        names.append(f"CSC_{family}_{build[:5]}{family}{build[-5:]}_CL1_user.tar.md5")
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for i, name in enumerate(names):
            tar_md5(src / name, bytes([65 + i]) * 50_000)
            z.write(src / name, subdir + name)
    shutil.rmtree(src)
    return path


@pytest.fixture
def fake(tmp_path, monkeypatch):
    d = tmp_path / "fake"
    d.mkdir()
    monkeypatch.setenv("FAKE_DIR", str(d))
    monkeypatch.setenv("FAKE_BRIDGE_MODE", "ok")
    monkeypatch.setenv("GALAXY_FLASH_STATE", str(tmp_path / "state"))
    monkeypatch.delenv("FAKE_ODIN_FAIL", raising=False)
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


@pytest.fixture
def lines():
    return []


@pytest.fixture
def session(fake, tmp_path, udev, lines):
    return Session(
        Adb(str(FAKES / "adb")),
        Odin(str(FAKES / "odin4")),
        Bridge(build_dir=tmp_path / "build", exe=str(FAKES / "bridge"), stall_timeout=5),
        tmp_path / "downloads",
        lines.append,
        udev_dirs=[udev],
        java=shutil.which("python3"),
        poll=0.05,
    )


def progress():
    return lambda *a: None


def ready_for_verify(session, zip_path=None, **zip_kw):
    """Phone detected, update checked, firmware zip in place (reused by download)."""
    assert session.detect_phone(threading.Event()).status == "done"
    assert session.check_update().status == "done"
    if zip_path is None:
        zip_path = make_zip(session.downloads / NEW / f"SM-S998B_{NEW}.zip", **zip_kw)
        assert session.download(progress(), threading.Event()).status == "done"
    else:
        assert session.use_file(zip_path).status == "done"
    return session


def verified(session, **zip_kw):
    ready_for_verify(session, **zip_kw)
    out = session.verify(progress(), threading.Event())
    assert out.status == "done", out
    return session


def in_download_mode(session, **zip_kw):
    verified(session, **zip_kw)
    assert session.enter_download_mode(True, threading.Event()).status == "done"
    return session


# --- happy path --------------------------------------------------------------


def test_step_numbers():
    assert [s.value for s in Step] == list(range(1, 9))
    assert Step.TOOLS == 1 and Step.BOOT == 8


def test_happy_path(session, fake, lines):
    assert session.check_tools().status == "done"
    out = session.detect_phone(threading.Event())
    assert out.status == "done"
    assert session.phone.short_model == "S998B" and session.phone.csc_family == "OXE"
    out = session.check_update()
    assert out.status == "done" and NEW in out.message
    assert session.latest.ap == NEW

    zip_path = make_zip(session.downloads / NEW / f"SM-S998B_{NEW}.zip")
    events = []
    assert session.download(lambda *a: events.append(a), threading.Event()).status == "done"
    assert session.zip_path == zip_path

    events = []
    out = session.verify(lambda *a: events.append(a), threading.Event())
    assert out.status == "done", out
    assert {e[3] for e in events} == {"unpack", "verify"}
    assert session.parts.build_text == NEW and session.parts.cp is not None
    # plain CSC_ (wipes data) is never even unpacked
    assert not list(zip_path.with_suffix("").glob("CSC_*"))

    assert session.enter_download_mode(True, threading.Event()).status == "done"
    assert session.odin_device == "/dev/bus/usb/003/007"

    session.confirmed.add("flash")
    flashed = []
    assert session.flash(flashed.append).status == "done"
    assert any("Close Connection" in l for l in flashed)
    argv = (fake / "argv").read_text().split("\n")
    assert "-s" in argv and Path(argv[argv.index("-s") + 1]).name.startswith("HOME_CSC_")
    assert "-c" in argv

    out = session.wait_boot(threading.Event(), timeout_s=10)
    assert out.status == "done", out
    assert (fake / "pda").read_text() == NEW

    session.cleanup_unpacked()
    assert not zip_path.with_suffix("").exists() and zip_path.exists()

    log = list((Path(session.log_path)).read_text().splitlines())
    assert any("[FLASH] done" in l for l in log)
    assert any("Close Connection" in l for l in log)
    assert any("[BOOT] done" in l for l in lines)


def test_download_through_bridge(session):
    session.detect_phone(threading.Event())
    session.check_update()
    events = []
    out = session.download(lambda *a: events.append(a), threading.Event())
    assert out.status == "done"
    assert session.zip_path.parent == session.downloads / NEW
    assert events and len(events[0]) == 4


def test_download_cancelled_is_retryable(session, monkeypatch):
    monkeypatch.setenv("FAKE_BRIDGE_MODE", "slow")
    session.detect_phone(threading.Event())
    session.check_update()
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    out = session.download(progress(), cancel)
    assert out == Outcome("error", "Download cancelled", retryable=True)


def test_download_error_keeps_retryable(session, monkeypatch):
    session.detect_phone(threading.Event())
    session.check_update()
    monkeypatch.setenv("FAKE_BRIDGE_MODE", "infoerror")
    out = session.download(progress(), threading.Event())
    assert out.status == "error" and out.retryable


def test_download_without_space_blocked(session, monkeypatch):
    session.detect_phone(threading.Event())
    session.check_update()
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: Usage(10**12, 10**12, 100))
    out = session.download(progress(), threading.Event())
    assert out.status == "blocked" and "space" in out.message.lower()


# --- tools ---------------------------------------------------------------------


def test_missing_udev_rule_blocked_with_fix(session, udev):
    (udev / "60-odin4.rules").write_text("# nothing for samsung\n")
    out = session.check_tools()
    assert out.status == "blocked"
    assert "sudo tee /etc/udev/rules.d/60-odin4.rules" in out.message
    assert '04e8' in out.message


def test_missing_tools_blocked_with_fix(session):
    session.adb.exe = "/nonexistent/adb"
    session.odin.exe = "/nonexistent/odin4"
    session.java = "/nonexistent/java"
    out = session.check_tools()
    assert out.status == "blocked"
    assert "sudo pacman -S android-tools" in out.message
    assert "paru -S odin4-cli" in out.message
    assert "sudo pacman -S jdk-openjdk" in out.message


def test_bridge_mismatch_warns(session, monkeypatch):
    monkeypatch.setattr(session.bridge, "version_check", lambda: (False, "missing in Bifrost: X"))
    out = session.check_tools()
    assert out.status == "warn"
    assert out.options == ["Open Bifrost", "Pick a file"]


# --- phone -----------------------------------------------------------------


def test_low_battery_asks(session, fake):
    (fake / "battery").write_text("30")
    out = session.detect_phone(threading.Event())
    assert out.status == "ask" and [f.key for f in out.findings] == ["battery"]
    session.accept(out)
    assert "battery" in session.confirmed
    assert session.detect_phone(threading.Event()).status == "done"


def test_unauthorized_asks_to_allow(session, fake):
    (fake / "state").write_text("unauthorized")
    out = session.detect_phone(threading.Event())
    assert out.status == "ask" and "Allow USB debugging" in out.message


def test_two_devices_asks_to_unplug(session, fake):
    (fake / "state").write_text("two")
    out = session.detect_phone(threading.Event())
    assert out.status == "ask" and "unplug" in out.message.lower()


def test_detect_waits_until_plugged(session, fake):
    (fake / "state").write_text("gone")
    threading.Timer(0.3, lambda: (fake / "state").write_text("normal")).start()
    assert session.detect_phone(threading.Event()).status == "done"


def test_detect_cancel(session, fake):
    (fake / "state").write_text("gone")
    cancel = threading.Event()
    threading.Timer(0.2, cancel.set).start()
    out = session.detect_phone(cancel)
    assert out.status == "error" and out.retryable


def test_manual_phone(session, tmp_path):
    out = session.detect_phone(threading.Event(), ManualPhone("SM-S998B", "DBT", OLD))
    assert out.status == "done"
    assert session.phone.short_model == "S998B" and session.phone.csc_family is None
    bad = session.detect_phone(threading.Event(), ManualPhone("SM-S998B", "DBT", "S921BXXS1AAA1"))
    assert bad.status == "blocked"


def test_manual_phone_family_unknown_asks(session, tmp_path):
    session.detect_phone(threading.Event(), ManualPhone("SM-S998B", "DBT", OLD))
    session.check_update()
    zip_path = make_zip(tmp_path / "mine" / "fw.zip")
    session.use_file(zip_path)
    out = session.verify(progress(), threading.Event())
    assert out.status == "ask" and "family_unknown" in [f.key for f in out.findings if f.level == "warn"]
    session.accept(out)
    assert session.verify(progress(), threading.Event()).status == "done"


# --- update check ----------------------------------------------------------


def test_no_firmware_blocks_with_region_option(session, monkeypatch):
    session.detect_phone(threading.Event())
    monkeypatch.setenv("FAKE_BRIDGE_MODE", "nofw")
    out = session.check_update()
    assert out.status == "blocked"
    assert "SM-S998B/DBT" in out.message
    assert out.options == ["Try another region"]


def test_region_override(session, monkeypatch):
    session.detect_phone(threading.Event())
    monkeypatch.setenv("FAKE_BRIDGE_MODE", "nofw")
    session.region = "XEF"
    assert "SM-S998B/XEF" in session.check_update().message


def test_up_to_date_asks(session, fake):
    (fake / "pda").write_text(NEW)
    session.detect_phone(threading.Event())
    out = session.check_update()
    assert out.status == "ask" and "up to date" in out.message.lower()
    assert out.options == ["Reinstall anyway", "Quit"]
    assert [f.key for f in out.findings if f.level == "warn"] == ["same"]
    session.accept(out)
    assert session.check_update().status == "done"


def test_latest_bootloader_lower_blocks(session, fake):
    (fake / "pda").write_text("S998BXXS7FAA1")
    session.detect_phone(threading.Event())
    assert session.check_update().status == "blocked"


# --- firmware checks ---------------------------------------------------------


def test_wrong_model_blocks(session, tmp_path):
    zip_path = make_zip(tmp_path / "mine" / "fw.zip", build="S921BXXS6EZK1")
    ready_for_verify(session, zip_path)
    out = session.verify(progress(), threading.Event())
    assert out.status == "blocked"
    assert "model" in [f.key for f in out.findings if f.level == "block"]
    assert session.parts is None


def test_bootloader_downgrade_blocks(session, fake, tmp_path):
    (fake / "pda").write_text("S998BXXS7FAA1")
    session.detect_phone(threading.Event())
    session.use_file(make_zip(tmp_path / "mine" / "fw.zip"))
    out = session.verify(progress(), threading.Event())
    assert out.status == "blocked"
    assert "bootloader" in [f.key for f in out.findings if f.level == "block"]


def test_older_build_blocks(session, fake, tmp_path):
    (fake / "pda").write_text("S998BXXS6FAA1")
    session.detect_phone(threading.Event())
    session.use_file(make_zip(tmp_path / "mine" / "fw.zip"))
    out = session.verify(progress(), threading.Event())
    assert out.status == "blocked"
    assert "older" in [f.key for f in out.findings if f.level == "block"]


def test_other_family_blocks(session, tmp_path):
    ready_for_verify(session, make_zip(tmp_path / "mine" / "fw.zip", family="ITV"))
    out = session.verify(progress(), threading.Event())
    assert out.status == "blocked"
    assert "family" in [f.key for f in out.findings if f.level == "block"]


def test_mixed_bl_and_ap_blocks(session, tmp_path):
    zip_path = make_zip(tmp_path / "mine" / "fw.zip")
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
    # rename BL to a different build
    rebuilt = tmp_path / "mine2" / "fw.zip"
    rebuilt.parent.mkdir()
    with zipfile.ZipFile(zip_path) as src, zipfile.ZipFile(rebuilt, "w") as dst:
        for n in names:
            dst.writestr(n.replace(f"BL_{NEW}", "BL_S998BXXS5EZJ1"), src.read(n))
    ready_for_verify(session, rebuilt)
    out = session.verify(progress(), threading.Event())
    assert out.status == "blocked"


def test_not_a_zip_blocked(session, tmp_path):
    p = tmp_path / "junk.zip"
    p.write_bytes(b"nope")
    assert session.use_file(p).status == "blocked"


def test_nested_zip_layout(session):
    verified(session, subdir="SM-S998B_DBT/")


def test_unsafe_zip_paths_refused(session, tmp_path):
    zip_path = make_zip(tmp_path / "mine" / "fw.zip")
    with zipfile.ZipFile(zip_path, "a") as z:
        z.writestr("../../evil.tar.md5", b"x")
    ready_for_verify(session, zip_path)
    out = session.verify(progress(), threading.Event())
    assert out.status == "blocked"
    assert not (tmp_path / "evil.tar.md5").exists()


def test_corrupt_part_in_fresh_unpack_blocked(session, tmp_path):
    zip_path = make_zip(tmp_path / "mine" / "fw.zip")
    rebuilt = tmp_path / "mine2" / "fw.zip"
    rebuilt.parent.mkdir()
    with zipfile.ZipFile(zip_path) as src, zipfile.ZipFile(rebuilt, "w") as dst:
        for n in src.namelist():
            data = bytearray(src.read(n))
            if n.startswith("AP_"):
                data[600] ^= 0xFF
            dst.writestr(n, bytes(data))
    ready_for_verify(session, rebuilt)
    out = session.verify(progress(), threading.Event())
    assert out.status == "blocked" and "download" in out.message.lower()
    assert session.parts is None


def test_truncated_unpack_offers_reunpack(session):
    verified(session)
    ap = session.parts.ap
    size = ap.stat().st_size
    with ap.open("r+b") as f:
        f.truncate(size // 2)
    session.parts = None
    out = session.verify(progress(), threading.Event())
    assert out.status == "ask" and [f.key for f in out.findings if f.level == "warn"] == ["reunpack"]
    session.accept(out)
    out = session.verify(progress(), threading.Event())
    assert out.status == "done", out
    assert session.parts.ap.stat().st_size == size
    assert "reunpack" not in session.confirmed


def test_unpack_disk_full_cleans_up(session, monkeypatch):
    ready_for_verify(session)
    folder = session.zip_path.with_suffix("")
    Usage = namedtuple("Usage", "total used free")
    real = shutil.disk_usage
    monkeypatch.setattr(shutil, "disk_usage", lambda p: Usage(10**12, 10**12, 1000))
    out = session.verify(progress(), threading.Event())
    assert out.status == "blocked" and "space" in out.message.lower()
    assert not folder.exists()

    monkeypatch.setattr(shutil, "disk_usage", real)
    calls = []

    def full(src, dst, on_chunk):
        calls.append(1)
        if len(calls) == 2:
            dst.write(b"partial")
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_copy(src, dst, on_chunk)

    real_copy = session_mod._copy_member
    monkeypatch.setattr(session_mod, "_copy_member", full)
    out = session.verify(progress(), threading.Event())
    assert out.status == "blocked" and "space" in out.message.lower()
    assert not folder.exists()


def test_verify_cancel_removes_fresh_unpack(session):
    ready_for_verify(session)
    cancel = threading.Event()
    cancel.set()
    out = session.verify(progress(), cancel)
    assert out.status == "error" and out.retryable
    assert not session.zip_path.with_suffix("").exists()


# --- download mode -------------------------------------------------------------


def test_phone_lost_then_back(session, fake):
    verified(session)
    (fake / "state").write_text("gone")
    statuses = []
    session.on_status = statuses.append
    threading.Timer(0.4, lambda: (fake / "state").write_text("normal")).start()
    out = session.enter_download_mode(True, threading.Event())
    assert out.status == "done", out
    assert session.odin_device
    assert any("plug it back in" in s for s in statuses)


def test_download_mode_by_buttons(session, fake):
    verified(session)
    threading.Timer(0.3, lambda: (fake / "state").write_text("download")).start()
    assert session.enter_download_mode(False, threading.Event()).status == "done"


def test_download_mode_other_phone_blocked(session, fake):
    verified(session)
    (fake / "model").write_text("SM-S921B")
    out = session.enter_download_mode(True, threading.Event())
    assert out.status == "blocked"
    assert (fake / "state").read_text() == "normal"


def test_download_mode_cancel(session, fake):
    verified(session)
    cancel = threading.Event()
    threading.Timer(0.2, cancel.set).start()
    out = session.enter_download_mode(False, cancel)
    assert out.status == "error" and out.retryable


# --- flash -----------------------------------------------------------------


def test_flash_without_confirm_refused(session, fake):
    in_download_mode(session)
    out = session.flash(lambda l: None)
    # Ruling R15: without the hold, flash() runs no odin4 and asks for the hold
    assert out.status == "ask" and out.key == "flash_confirm"
    assert not (fake / "argv").exists()


def test_flash_confirm_is_one_shot(session, fake):
    in_download_mode(session)
    session.confirmed.add("flash")
    session.flash(lambda l: None)
    assert "flash" not in session.confirmed


def test_flash_rechecks_findings(session, fake):
    in_download_mode(session)
    session.confirmed.add("flash")
    session.phone = session.phone.__class__(**{**session.phone.__dict__, "csc_family": "ITV"})
    out = session.flash(lambda l: None)
    assert out.status == "blocked"
    assert not (fake / "argv").exists()


def test_flash_refuses_unconfirmed_warning(session, fake):
    in_download_mode(session)
    session.confirmed.add("flash")
    session.phone = session.phone.__class__(**{**session.phone.__dict__, "csc_family": None})
    out = session.flash(lambda l: None)
    assert out.status == "blocked"
    assert not (fake / "argv").exists()


def test_flash_without_device_in_download_mode(session, fake):
    in_download_mode(session)
    (fake / "state").write_text("normal")
    session.confirmed.add("flash")
    out = session.flash(lambda l: None)
    assert out.status == "error" and out.retryable
    assert not (fake / "argv").exists()


def test_odin_failure_is_retryable_error(session, fake, monkeypatch):
    in_download_mode(session)
    monkeypatch.setenv("FAKE_ODIN_FAIL", "1")
    session.confirmed.add("flash")
    out = session.flash(lambda l: None)
    assert out.status == "error" and out.retryable
    assert "Download mode" in out.message


def test_tablet_without_cp_flashes(session, fake):
    in_download_mode(session, cp=False)
    assert session.parts.cp is None
    session.confirmed.add("flash")
    assert session.flash(lambda l: None).status == "done"
    assert "-c" not in (fake / "argv").read_text().split("\n")


# --- first boot ----------------------------------------------------------------


def test_wait_boot_through_disconnect(session, fake):
    in_download_mode(session)
    session.confirmed.add("flash")
    session.flash(lambda l: None)
    (fake / "state").write_text("gone")
    threading.Timer(0.3, lambda: (fake / "state").write_text("normal")).start()
    assert session.wait_boot(threading.Event(), timeout_s=10).status == "done"


def test_wait_boot_mismatch(session, fake):
    in_download_mode(session)
    session.confirmed.add("flash")
    session.flash(lambda l: None)
    (fake / "pda").write_text(OLD)
    out = session.wait_boot(threading.Event(), timeout_s=10)
    assert out.status == "error" and OLD in out.message


def test_wait_boot_timeout(session, fake):
    in_download_mode(session)
    (fake / "state").write_text("gone")
    t0 = time.monotonic()
    out = session.wait_boot(threading.Event(), timeout_s=0.3)
    assert out.status == "error" and out.retryable
    assert time.monotonic() - t0 < 5


# --- errors ----------------------------------------------------------------------


def test_phone_error_mid_step_is_disconnected(session, fake):
    from galaxy_flash.phone import PhoneError

    session.detect_phone(threading.Event())

    def boom():
        raise PhoneError("phone did not answer")

    session.adb.getprop = lambda name: boom()
    session.adb.reboot_download = boom
    assert session.check_update().status == "done"  # bridge only, no adb
    out = session._run_step(Step.CHECK, boom)
    assert out == Outcome("error", "Phone disconnected — plug it back in", retryable=True)


def test_unexpected_error_is_reported(session):
    def boom():
        raise RuntimeError("kaboom")

    out = session._run_step(Step.TOOLS, boom)
    assert out.status == "error" and "kaboom" in out.message


def test_log_file_location(session, tmp_path):
    session.check_tools()
    assert Path(session.log_path).parent == tmp_path / "state"
    assert "[TOOLS]" in Path(session.log_path).read_text()


# --- fix round 1 -------------------------------------------------------------------
# 1. accepted warnings are bound to their subject (Ruling R14)


def test_family_unknown_accept_does_not_carry_to_other_firmware(session, tmp_path):
    session.detect_phone(threading.Event(), ManualPhone("SM-S998B", "DBT", OLD))
    session.check_update()
    session.use_file(make_zip(tmp_path / "mine" / "fw.zip"))
    out = session.verify(progress(), threading.Event())
    unknown = [f for f in out.findings if f.key == "family_unknown"]
    assert out.status == "ask" and unknown and "OXE" in unknown[0].message
    session.accept(out)
    assert session.verify(progress(), threading.Event()).status == "done"

    session.use_file(make_zip(tmp_path / "other" / "fw.zip", family="XSA"))
    out = session.verify(progress(), threading.Event())
    unknown = [f for f in out.findings if f.key == "family_unknown"]
    assert out.status == "ask", out
    assert unknown and "XSA" in unknown[0].message


def test_not_latest_accept_does_not_carry_to_other_firmware(session, tmp_path):
    between = "S998BXXS6EZJ5"
    ready_for_verify(session, make_zip(tmp_path / "a" / "fw.zip", build=between))
    out = session.verify(progress(), threading.Event())
    assert out.status == "ask" and "not_latest" in [f.key for f in out.findings if f.level == "warn"]
    session.accept(out)
    assert session.verify(progress(), threading.Event()).status == "done"

    session.use_file(make_zip(tmp_path / "b" / "fw.zip", build="S998BXXS6EZJ7"))
    out = session.verify(progress(), threading.Event())
    assert out.status == "ask" and "not_latest" in [f.key for f in out.findings if f.level == "warn"]


def test_region_change_forgets_firmware_confirms(session, tmp_path):
    ready_for_verify(session, make_zip(tmp_path / "a" / "fw.zip", build="S998BXXS6EZJ5"))
    session.accept(session.verify(progress(), threading.Event()))
    assert "not_latest" in session.confirmed
    session.confirmed.add("flash")
    session.region = "XEF"
    assert "not_latest" not in session.confirmed and "flash" not in session.confirmed


def test_battery_accept_does_not_carry_to_other_phone(session, fake):
    (fake / "battery").write_text("30")
    out = session.detect_phone(threading.Event())
    session.accept(out)
    assert session.detect_phone(threading.Event()).status == "done"  # same phone, same level
    (fake / "pda").write_text("S998BXXS5EZJ3")  # another S998B, also low
    out = session.detect_phone(threading.Event())
    assert out.status == "ask" and [f.key for f in out.findings] == ["battery"]


def test_same_accept_does_not_carry_to_other_phone(session, fake, tmp_path):
    (fake / "pda").write_text(NEW)
    session.detect_phone(threading.Event())
    session.accept(session.check_update())
    assert session.check_update().status == "done"
    session.detect_phone(threading.Event())  # the same phone again: the yes stays
    assert session.check_update().status == "done"
    # the yes covers reinstalling NEW on this phone, so its zip doesn't ask "same" again
    make_zip(session.downloads / NEW / f"SM-S998B_{NEW}.zip")
    assert session.download(progress(), threading.Event()).status == "done"
    assert session.verify(progress(), threading.Event()).status == "done"

    (fake / "omc").write_text("SAOMC_SM-S998B_ITV_DBT_16_0072")  # other phone, same build
    session.detect_phone(threading.Event())
    assert "same" not in session.confirmed
    out = session.check_update()
    assert out.status == "ask" and [f.key for f in out.findings] == ["same"]


# 2. a stale "flash" confirm never survives a change


@pytest.mark.parametrize("step", ["use_file", "download", "verify", "detect_phone", "enter_download_mode",
                                  "check_update"])
def test_flash_confirm_dropped_by_other_steps(session, fake, tmp_path, step):
    in_download_mode(session)
    session.confirmed.add("flash")
    if step == "use_file":
        session.use_file(make_zip(tmp_path / "x" / "fw.zip"))
    elif step == "download":
        session.download(progress(), threading.Event())
    elif step == "verify":
        session.verify(progress(), threading.Event())
    elif step == "detect_phone":
        (fake / "state").write_text("normal")
        session.detect_phone(threading.Event())
    elif step == "enter_download_mode":
        session.enter_download_mode(False, threading.Event())
    else:
        session.check_update()
    assert "flash" not in session.confirmed


# 3. a raising callback never abandons a running odin4


def test_raising_line_callback_waits_for_odin(session, fake, monkeypatch):
    in_download_mode(session)
    monkeypatch.setenv("FAKE_ODIN_SLOW", "1")
    session.confirmed.add("flash")

    def bad(line):
        raise RuntimeError("UI went away")

    out = session.flash(bad)
    # odin4 ran to the end before flash returned, and its result is what counts
    assert (fake / "pda").read_text() == NEW
    assert out.status == "done", out
    assert "UI went away" in Path(session.log_path).read_text()


def test_raising_log_and_status_callbacks_are_contained(session, fake, monkeypatch):
    in_download_mode(session)
    monkeypatch.setenv("FAKE_ODIN_SLOW", "0.5")

    def bad(text):
        raise RuntimeError("log sink broken")

    session._log_cb = bad
    session.on_status = bad
    session.confirmed.add("flash")
    out = session.flash(lambda l: None)
    assert (fake / "pda").read_text() == NEW
    assert out.status == "done", out


# 4. enter_download_mode: never fail open, retry the reboot until the phone leaves adb


def test_download_mode_empty_model_is_not_ready(session, fake):
    verified(session)
    (fake / "model").write_text("")  # phone dropping: getprop answers nothing
    threading.Timer(0.4, lambda: (fake / "model").write_text("SM-S921B")).start()
    cancel = threading.Event()
    threading.Timer(5, cancel.set).start()
    out = session.enter_download_mode(True, cancel)
    assert out.status == "blocked", out
    assert (fake / "state").read_text() == "normal"


def test_download_mode_reissues_ignored_reboot(session, fake):
    verified(session)
    (fake / "reboot_ignored").write_text("2")
    session.reboot_retry = 0.2
    cancel = threading.Event()
    threading.Timer(5, cancel.set).start()
    out = session.enter_download_mode(True, cancel)
    assert out.status == "done", out
    assert (fake / "reboot_ignored").read_text() == "0"


@pytest.mark.parametrize("what,value", [("pda", "S998BXXS7FAA1"),
                                        ("omc", "SAOMC_SM-S998B_ITV_DBT_16_0072")])
def test_download_mode_other_phone_same_model_blocked(session, fake, what, value):
    verified(session)
    (fake / what).write_text(value)
    out = session.enter_download_mode(True, threading.Event())
    assert out.status == "blocked", out
    assert (fake / "state").read_text() == "normal"


# 5. verify only ever deletes folders it unpacked itself


def test_verify_keeps_unrelated_folder(session, tmp_path):
    zip_path = make_zip(tmp_path / "mine" / "fw.zip")
    mine = tmp_path / "mine" / "fw"
    mine.mkdir()
    (mine / "notes.txt").write_text("keep me")
    ready_for_verify(session, zip_path)
    out = session.verify(progress(), threading.Event())
    assert out.status == "blocked" and "in the way" in out.message and str(mine) in out.message
    assert (mine / "notes.txt").read_text() == "keep me"
    session.cleanup_unpacked()
    assert (mine / "notes.txt").exists()


def test_verify_keeps_foreign_unpack_with_bad_part(session, tmp_path):
    verified(session)
    folder = session.zip_path.with_suffix("")
    (folder / ".galaxy-flash-unpack").unlink()  # as if the owner unpacked it by hand
    session.parts = None
    out = session.verify(progress(), threading.Event())
    assert out.status == "blocked" and "in the way" in out.message
    assert folder.is_dir() and any(folder.iterdir())


def test_verify_reuses_own_unpack(session):
    verified(session)
    folder = session.zip_path.with_suffix("")
    assert (folder / ".galaxy-flash-unpack").is_file()
    session.parts = None
    assert session.verify(progress(), threading.Event()).status == "done"


# Ruling R15: the hold and the target


def test_flash_without_confirm_asks_for_the_hold(session, fake):
    in_download_mode(session)
    out = session.flash(lambda l: None)
    assert out.status == "ask" and out.key == "flash_confirm"
    assert not [f for f in out.findings if f.level == "warn"]
    session.accept(out)  # a generic "yes" is never the hold
    assert "flash" not in session.confirmed
    assert session.flash(lambda l: None).status == "ask"
    assert not (fake / "argv").exists()


def test_flash_ask_only_when_ready(session, fake):
    in_download_mode(session)
    (fake / "state").write_text("normal")  # left Download mode
    out = session.flash(lambda l: None)
    assert out.status == "error" and out.key != "flash_confirm"


def test_flash_target(session):
    assert session.flash_target() is None
    in_download_mode(session)
    t = session.flash_target()
    assert t.build == NEW and t.android == "17"
    assert (t.bl_from, t.bl_to, t.one_way) == (5, 6, True)
    assert t.files == [p.name for p in (session.parts.bl, session.parts.ap, session.parts.cp,
                                        session.parts.home_csc)]


# --- fix round 2 -------------------------------------------------------------------


def test_battery_accept_does_not_carry_to_lower_level(session, fake):
    (fake / "battery").write_text("45")
    session.accept(session.detect_phone(threading.Event()))
    (fake / "battery").write_text("47")
    assert session.detect_phone(threading.Event()).status == "done"  # charging: still fine
    (fake / "battery").write_text("10")
    out = session.detect_phone(threading.Event())
    assert out.status == "ask" and [f.key for f in out.findings] == ["battery"] and "10" in out.message


def test_download_mode_rechecks_battery(session, fake):
    verified(session)
    (fake / "battery").write_text("20")  # drained during the download
    out = session.enter_download_mode(True, threading.Event())
    assert out.status == "ask" and [f.key for f in out.findings] == ["battery"]
    assert (fake / "state").read_text() == "normal"
    session.accept(out)
    assert session.enter_download_mode(True, threading.Event()).status == "done"


def test_download_mode_battery_accepted_higher_asks_again(session, fake):
    (fake / "battery").write_text("40")
    session.accept(session.detect_phone(threading.Event()))
    session.check_update()
    make_zip(session.downloads / NEW / f"SM-S998B_{NEW}.zip")
    session.download(progress(), threading.Event())
    assert session.verify(progress(), threading.Event()).status == "done"
    (fake / "battery").write_text("15")
    out = session.enter_download_mode(True, threading.Event())
    assert out.status == "ask" and [f.key for f in out.findings] == ["battery"]
    assert (fake / "state").read_text() == "normal"


def test_stale_outcome_cannot_confirm_newer_ask(session, tmp_path):
    ready_for_verify(session, make_zip(tmp_path / "a" / "fw.zip", build="S998BXXS6EZJ5"))
    out_a = session.verify(progress(), threading.Event())
    assert out_a.status == "ask"
    session.use_file(make_zip(tmp_path / "b" / "fw.zip", build="S998BXXS6EZJ7"))
    out_b = session.verify(progress(), threading.Event())
    assert out_b.status == "ask"
    session.accept(out_a)  # a late click on the old question
    assert session.verify(progress(), threading.Event()).status == "ask"
    session.accept(out_b)
    assert session.verify(progress(), threading.Event()).status == "done"


# --- fix round 3: an unknown battery level fails closed ---------------------------


def test_unknown_battery_asks_at_detect(session, fake):
    (fake / "battery").write_text("")  # dumpsys without a level
    out = session.detect_phone(threading.Event())
    assert out.status == "ask" and [f.key for f in out.findings] == ["battery"]
    assert "unknown" in out.message.lower()


def test_unknown_battery_accept_holds_for_unknown_only(session, fake):
    (fake / "battery").write_text("")
    session.accept(session.detect_phone(threading.Event()))
    assert session.detect_phone(threading.Event()).status == "done"  # still unknown: the yes holds
    (fake / "battery").write_text("30")
    out = session.detect_phone(threading.Event())
    assert out.status == "ask" and [f.key for f in out.findings] == ["battery"]
    (fake / "battery").write_text("80")
    assert session.detect_phone(threading.Event()).status == "done"


def test_download_mode_unknown_battery_asks_before_reboot(session, fake):
    verified(session)
    (fake / "battery").write_text("")
    out = session.enter_download_mode(True, threading.Event())
    assert out.status == "ask" and [f.key for f in out.findings] == ["battery"]
    assert (fake / "state").read_text() == "normal"
    session.accept(out)
    assert session.enter_download_mode(True, threading.Event()).status == "done"


# --- I2: a re-seated cable after a failed flash ----------------------------------


def failed_flash(session, fake, monkeypatch):
    in_download_mode(session)
    monkeypatch.setenv("FAKE_ODIN_FAIL", "1")
    session.confirmed.add("flash")
    assert session.flash(lambda l: None).status == "error"
    monkeypatch.delenv("FAKE_ODIN_FAIL")
    (fake / "argv").unlink()


def test_flash_adopts_the_one_reseated_device(session, fake, monkeypatch):
    failed_flash(session, fake, monkeypatch)
    (fake / "odin_devices").write_text("/dev/bus/usb/003/011\n")  # same phone, other USB path
    out = session.flash(lambda l: None)
    assert out.status == "ask" and out.key == "flash_confirm", out  # a fresh hold is still needed
    assert session.odin_device == "/dev/bus/usb/003/011"
    assert "/dev/bus/usb/003/007 -> /dev/bus/usb/003/011" in Path(session.log_path).read_text()
    assert not (fake / "argv").exists()
    session.confirmed.add("flash")
    assert session.flash(lambda l: None).status == "done"
    argv = (fake / "argv").read_text().split("\n")
    assert argv[argv.index("-d") + 1] == "/dev/bus/usb/003/011"


def test_flash_hold_for_the_old_device_does_not_flash_the_new_one(session, fake, monkeypatch):
    failed_flash(session, fake, monkeypatch)
    (fake / "odin_devices").write_text("/dev/bus/usb/003/011\n")
    session.confirmed.add("flash")  # a hold given while the old path was stored
    out = session.flash(lambda l: None)
    assert out.status == "ask" and out.key == "flash_confirm", out
    assert not (fake / "argv").exists() and "flash" not in session.confirmed


def test_flash_with_several_devices_blocks(session, fake, monkeypatch):
    failed_flash(session, fake, monkeypatch)
    (fake / "odin_devices").write_text("/dev/bus/usb/003/011\n/dev/bus/usb/003/012\n")
    out = session.flash(lambda l: None)
    assert out.status == "blocked" and "unplug" in out.message.lower(), out
    assert session.odin_device == "/dev/bus/usb/003/007"
    assert not (fake / "argv").exists()


def test_flash_with_no_device_says_how_to_get_back(session, fake, monkeypatch):
    failed_flash(session, fake, monkeypatch)
    (fake / "state").write_text("normal")
    out = session.flash(lambda l: None)
    assert out.status == "error" and out.retryable
    assert "Download mode" in out.message and "plug it in" in out.message, out


# --- I3: the flashed files are the verified files ----------------------------------


@pytest.mark.parametrize("change", ["mtime", "size", "replaced"])
@pytest.mark.parametrize("held", [False, True])
def test_flash_refuses_files_changed_since_verify(session, fake, change, held):
    import os

    in_download_mode(session)
    ap = session.parts.ap
    st = ap.stat()
    if change == "mtime":
        os.utime(ap, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    elif change == "size":
        with ap.open("ab") as f:
            f.write(b"x")
    else:
        tmp = ap.with_name("other")
        tmp.write_bytes(ap.read_bytes())
        os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns + 5))
        tmp.replace(ap)
    if held:
        session.confirmed.add("flash")
    out = session.flash(lambda l: None)
    assert out.status == "blocked", out
    assert "changed since they were verified" in out.message and "verify again" in out.message.lower()
    assert ap.name in out.message
    assert not (fake / "argv").exists()


def test_flash_after_reverify_of_changed_files(session, fake):
    import os

    in_download_mode(session)
    ap = session.parts.ap
    st = ap.stat()
    os.utime(ap, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    assert session.flash(lambda l: None).status == "blocked"
    assert session.verify(progress(), threading.Event()).status == "done"
    assert session.enter_download_mode(False, threading.Event()).status == "done"
    out = session.flash(lambda l: None)
    assert out.status == "ask" and out.key == "flash_confirm", out


# --- M1 / M2: Download mode ----------------------------------------------------------


@pytest.mark.parametrize("use_adb", [True, False])
def test_download_mode_two_phones_blocked(session, fake, use_adb):
    verified(session)
    (fake / "odin_devices").write_text("/dev/bus/usb/003/009\n")  # another phone, in Download mode
    cancel = threading.Event()
    threading.Timer(5, cancel.set).start()
    out = session.enter_download_mode(use_adb, cancel)
    assert out.status == "blocked", out
    assert "Two phones" in out.message and "unplug the other one" in out.message.lower()
    assert session.odin_device is None
    assert (fake / "state").read_text() == "normal"  # no reboot sent


def test_download_mode_reboot_resent_at_most_three_times(session, fake):
    verified(session)
    (fake / "reboot_ignored").write_text("10")
    session.reboot_retry = 0.05
    cancel = threading.Event()
    threading.Timer(10, cancel.set).start()
    out = session.enter_download_mode(True, cancel)
    assert out.status == "blocked", out
    assert (fake / "reboot_ignored").read_text() == "6"  # sent once, re-sent 3 times
    assert "Vol Down + Vol Up" in out.message and "the button combination for your model" in out.message
    assert session_mod.OPT_BUTTONS in out.options


# --- M7: how to leave Download mode ----------------------------------------------------

LEAVE = "hold Vol Down + Power for about 7 s"


def test_download_mode_done_says_how_to_leave(session, fake):
    verified(session)
    out = session.enter_download_mode(True, threading.Event())
    assert out.status == "done" and LEAVE in out.message


def test_failed_flash_says_stay_in_download_mode(session, fake, monkeypatch):
    """odin4 ran and failed: the phone must stay in Download mode for Try again, so no hint
    on how to leave it."""
    in_download_mode(session)
    monkeypatch.setenv("FAKE_ODIN_FAIL", "1")
    session.confirmed.add("flash")
    out = session.flash(lambda l: None)
    assert out.status == "error" and out.retryable
    assert "Flash failed (odin4 exit 1)" in out.message
    assert "Leave the phone in Download mode and plugged in, then Try again" in out.message
    assert LEAVE not in out.message and "leave Download mode" not in out.message


def test_odin_that_never_started_says_how_to_leave(session, fake, monkeypatch):
    in_download_mode(session)
    monkeypatch.setattr(session.odin, "flash", lambda *a, **kw: 127)
    session.confirmed.add("flash")
    out = session.flash(lambda l: None)
    assert out.status == "error" and "odin4 could not start" in out.message and LEAVE in out.message


def test_boot_timeout_says_how_to_leave(session, fake):
    in_download_mode(session)
    session.confirmed.add("flash")
    assert session.flash(lambda l: None).status == "done"
    (fake / "state").write_text("gone")
    out = session.wait_boot(threading.Event(), timeout_s=0.2)
    assert out.status == "error" and LEAVE in out.message


# --- M4: a bridge that doesn't compile ----------------------------------------------


def test_bridge_compile_failure_offers_bifrost_and_logs_javac(session, monkeypatch):
    from galaxy_flash.bridge import BridgeError

    stderr = "BifrostBridge.java:361: error: cannot find symbol\n  symbol: method getFileName()"

    def broken():
        raise BridgeError(f"bridge does not compile against Bifrost: {stderr}", code="compile")

    monkeypatch.setattr(session.bridge, "ensure_built", broken)
    out = session.check_tools()
    assert out.status == "warn"
    assert out.options == ["Open Bifrost", "Pick a file"]
    assert "cannot find symbol" not in out.message and len(out.message) < 200
    assert "cannot find symbol" in Path(session.log_path).read_text()


# --- M5: a damaged zip of our own download --------------------------------------------


def corrupt(zip_path: Path) -> None:
    """Flip a byte inside the first member's data: its CRC no longer matches."""
    with zipfile.ZipFile(zip_path) as z:
        info = z.infolist()[0]
    start = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra)
    with zip_path.open("r+b") as f:
        f.seek(start + 1000)
        byte = f.read(1)
        f.seek(start + 1000)
        f.write(bytes([byte[0] ^ 0xFF]))


def test_damaged_download_offers_delete_and_download_again(session):
    ready_for_verify(session)
    zip_path = session.zip_path
    corrupt(zip_path)
    out = session.verify(progress(), threading.Event())
    assert out.status == "blocked", out
    assert str(zip_path) in out.message and "damaged" in out.message
    assert out.options == ["Delete and download again"]
    out = session.redownload(progress(), threading.Event())
    assert out.status == "done", out
    with zipfile.ZipFile(session.zip_path) as z:  # the fake bridge's fresh download, same name
        assert z.namelist() == ["AP_fake.tar.md5"]


def test_damaged_picked_zip_is_never_deleted(session, tmp_path):
    picked = make_zip(tmp_path / "mine" / "fw.zip")
    corrupt(picked)
    ready_for_verify(session, picked)
    out = session.verify(progress(), threading.Event())
    assert out.status == "blocked" and str(picked) in out.message, out
    assert "Delete and download again" not in out.options
    out = session.redownload(progress(), threading.Event())
    assert out.status == "blocked" and picked.is_file()


def test_bad_checksum_in_own_download_offers_delete(session):
    ready_for_verify(session)
    zip_path = session.zip_path
    rebuilt = zip_path.with_name("rebuilt.zip")
    with zipfile.ZipFile(zip_path) as src, zipfile.ZipFile(rebuilt, "w") as dst:
        for n in src.namelist():
            data = bytearray(src.read(n))
            if n.startswith("AP_"):
                data[600] ^= 0xFF
            dst.writestr(n, bytes(data))
    rebuilt.replace(zip_path)
    out = session.verify(progress(), threading.Event())
    assert out.status == "blocked" and str(zip_path) in out.message, out
    assert out.options == ["Delete and download again"]


def test_redownload_retry_after_failed_download_downloads(session, monkeypatch):
    ready_for_verify(session)
    corrupt(session.zip_path)
    session.verify(progress(), threading.Event())
    monkeypatch.setenv("FAKE_BRIDGE_MODE", "infoerror")
    out = session.redownload(progress(), threading.Event())
    assert out.status == "error" and out.retryable and session.zip_path is None
    monkeypatch.setenv("FAKE_BRIDGE_MODE", "ok")
    assert session.redownload(progress(), threading.Event()).status == "done"


# --- R1: a second odin4 never starts while one runs ---------------------------------


@pytest.fixture
def named_odin4():
    """A process of this test named odin4 (an odin4 left from an earlier run); killed after."""
    import subprocess
    import sys

    child = subprocess.Popen([sys.executable, str(Path(__file__).parent / "named_odin4.py")], stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, text=True)
    assert child.stdout.readline().strip() == "named"
    yield child
    child.kill()
    child.wait()


ODIN_RUNNING = "odin4 is still running (from an earlier run?) — wait for it to finish"


def test_flash_refuses_while_an_odin4_runs(session, fake, named_odin4):
    in_download_mode(session)
    out = session.flash(lambda l: None)  # before the hold: no hold is asked for
    assert out.status == "blocked" and ODIN_RUNNING in out.message, out.message
    session.confirmed.add("flash")
    out = session.flash(lambda l: None)  # with a hold: still refused, and the hold is used up
    assert out.status == "blocked" and ODIN_RUNNING in out.message
    assert "flash" not in session.confirmed
    assert not (fake / "argv").exists()
    named_odin4.kill()
    named_odin4.wait()
    out = session.flash(lambda l: None)  # it has ended: the hold is asked for again
    assert out.status == "ask" and out.key == "flash_confirm"


def test_flash_hands_the_lock_fd_to_odin(fake, tmp_path, udev, lines):
    from galaxy_flash.main import instance_lock, release_lock

    fd = instance_lock(tmp_path / "lockstate")
    try:
        s = Session(
            Adb(str(FAKES / "adb")), Odin(str(FAKES / "odin4")),
            Bridge(build_dir=tmp_path / "build", exe=str(FAKES / "bridge"), stall_timeout=5),
            tmp_path / "downloads", lines.append, udev_dirs=[udev], java=shutil.which("python3"),
            poll=0.05, lock_fd=fd,
        )
        in_download_mode(s)
        s.confirmed.add("flash")
        assert s.flash(lambda l: None).status == "done"
        lock_file = str((tmp_path / "lockstate" / "galaxy-flash.lock").resolve())
        assert lock_file in [line.split(" ", 1)[1] for line in (fake / "odin.fds").read_text().splitlines()]
    finally:
        release_lock(fd)


# --- A: Maintenance mode at step 6 ---------------------------------------------------

LINK_ARGS = "start -W -a android.intent.action.VIEW -d oneui://maintenance-mode"


def am_starts(fake):
    p = fake / "am_start"
    return p.read_text().splitlines() if p.exists() else []


def reboots(fake):
    p = fake / "reboot_count"
    return int(p.read_text()) if p.exists() else 0


def test_maintenance_opens_the_screen_then_waits_for_download_mode(session, fake):
    verified(session)
    statuses = []
    session.on_status = statuses.append
    # the owner turns it on (the phone restarts into its own profile: adb gone), then uses the buttons
    threading.Timer(0.3, lambda: (fake / "state").write_text("gone")).start()
    threading.Timer(0.8, lambda: (fake / "state").write_text("download")).start()
    cancel = threading.Event()
    threading.Timer(10, cancel.set).start()
    out = session.enter_download_mode("maintenance", cancel)
    cancel.set()
    assert out.status == "done", out
    assert session.odin_device
    assert am_starts(fake) == [LINK_ARGS]
    assert reboots(fake) == 0  # never `adb reboot download` on this path
    told = " ".join(statuses)
    assert "Create log" in told and "Volume Up + Volume Down" in told
    assert "Unlock the phone" in told  # the screen opens behind the lock screen
    assert session_mod.DISCONNECTED not in statuses  # adb leaving is expected here


def test_maintenance_falls_back_to_the_action(session, fake):
    verified(session)
    (fake / "am_fail").write_text("link")
    threading.Timer(0.3, lambda: (fake / "state").write_text("download")).start()
    out = session.enter_download_mode("maintenance", threading.Event())
    assert out.status == "done", out
    assert len(am_starts(fake)) == 2 and "ENABLE_MAINTENANCE_MODE" in am_starts(fake)[1]


def test_maintenance_that_will_not_open_offers_the_buttons(session, fake):
    verified(session)
    (fake / "am_fail").write_text("link action")
    out = session.enter_download_mode("maintenance", threading.Event())
    assert out.status == "blocked", out
    assert "Battery and device care" in out.message
    assert out.options == [session_mod.OPT_BUTTONS]
    assert session.odin_device is None and reboots(fake) == 0


def test_maintenance_needs_the_phone_in_android(session, fake):
    verified(session)
    (fake / "state").write_text("gone")
    out = session.enter_download_mode("maintenance", threading.Event())
    assert out.status == "blocked", out
    assert out.options == [session_mod.OPT_BUTTONS]
    assert am_starts(fake) == []


@pytest.mark.parametrize("what,value", [("model", "SM-S921B"), ("pda", "S998BXXS7FAA1")])
def test_maintenance_only_for_the_checked_phone(session, fake, what, value):
    verified(session)
    (fake / what).write_text(value)
    out = session.enter_download_mode("maintenance", threading.Event())
    assert out.status == "blocked", out
    assert am_starts(fake) == []


def test_maintenance_rechecks_the_battery(session, fake):
    verified(session)
    (fake / "battery").write_text("30")
    out = session.enter_download_mode("maintenance", threading.Event())
    assert out.status == "ask" and out.findings[0].key == "battery", out
    assert am_starts(fake) == []


def test_maintenance_two_phones_blocked(session, fake):
    verified(session)
    (fake / "odin_devices").write_text("/dev/bus/usb/003/009\n")
    cancel = threading.Event()
    threading.Timer(5, cancel.set).start()
    out = session.enter_download_mode("maintenance", cancel)
    cancel.set()
    assert out.status == "blocked" and "Two phones" in out.message, out
    assert am_starts(fake) == []


def test_maintenance_does_not_flash_by_itself(session, fake):
    """Opening Maintenance mode is no gate: the flash still needs its checks and the hold."""
    verified(session)
    threading.Timer(0.3, lambda: (fake / "state").write_text("download")).start()
    assert session.enter_download_mode("maintenance", threading.Event()).status == "done"
    out = session.flash(lambda line: None)
    assert out.status == "ask" and out.key == session_mod.FLASH_CONFIRM
    assert not (fake / "argv").exists()  # odin4 never ran


def test_refused_download_mode_asks_for_maintenance_mode(session, fake):
    verified(session)
    (fake / "reboot_refused").write_text("4")  # off USB for a few polls, then back in Android
    session.reboot_retry = 0.05
    cancel = threading.Event()
    threading.Timer(10, cancel.set).start()
    out = session.enter_download_mode(True, cancel)
    cancel.set()
    assert out.status == "ask", out
    assert "refused Download mode" in out.message and "Maintenance mode" in out.message
    assert out.options == [session_mod.OPT_MAINTENANCE, session_mod.OPT_BUTTONS]
    assert reboots(fake) == 1  # never re-sent once the phone came back in Android
    assert session.odin_device is None


def test_refused_download_mode_and_another_phone_comes_back(session, fake):
    verified(session)
    (fake / "reboot_refused").write_text("6")

    def swap():  # another phone is plugged in while ours is off USB
        deadline = time.monotonic() + 8
        while not (fake / "reboot_count").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        (fake / "model").write_text("SM-S921B")

    threading.Thread(target=swap, daemon=True).start()
    cancel = threading.Event()
    threading.Timer(10, cancel.set).start()
    out = session.enter_download_mode(True, cancel)
    cancel.set()
    assert out.status == "blocked" and "different phone" in out.message, out
    assert reboots(fake) == 1


def test_ignored_reboot_fallback_offers_the_button_option(session, fake):
    verified(session)
    (fake / "reboot_ignored").write_text("10")
    session.reboot_retry = 0.05
    out = session.enter_download_mode(True, threading.Event())
    assert out.status == "blocked"
    assert out.options == [session_mod.OPT_MAINTENANCE, session_mod.OPT_BUTTONS]
    assert reboots(fake) == 4


def test_first_boot_wait_mentions_maintenance_mode(session, fake):
    in_download_mode(session)
    session.confirmed.add("flash")
    assert session.flash(lambda l: None).status == "done"
    (fake / "state").write_text("gone")  # back in Maintenance mode: USB debugging is off
    statuses = []
    session.on_status = statuses.append
    out = session.wait_boot(threading.Event(), timeout_s=0.2)
    for text in (" ".join(statuses), out.message):
        assert "Maintenance mode" in text and "Exit" in text, text


# --- review 1 ------------------------------------------------------------------------


def test_refusal_is_remembered_until_the_phone_is_detected_again(session, fake):
    verified(session)
    (fake / "reboot_refused").write_text("4")
    cancel = threading.Event()
    threading.Timer(10, cancel.set).start()
    assert session.enter_download_mode(True, cancel).status == "ask"
    out = session.enter_download_mode(True, cancel)  # Retry, or the adb option again
    assert out.status == "ask" and "refused Download mode" in out.message
    assert reboots(fake) == 1
    assert session.detect_phone(threading.Event()).status == "done"
    (fake / "reboot_refused").unlink()
    out = session.enter_download_mode(True, cancel)
    cancel.set()
    assert out.status == "done" and reboots(fake) == 2, out


def test_refused_then_other_phone_then_retry_does_not_reboot(session, fake):
    verified(session)
    (fake / "reboot_refused").write_text("4")
    cancel = threading.Event()
    threading.Timer(10, cancel.set).start()
    assert session.enter_download_mode(True, cancel).status == "ask"
    (fake / "model").write_text("SM-S921B")
    out = session.enter_download_mode(True, cancel)
    cancel.set()
    assert out.status != "done" and reboots(fake) == 1


def test_one_missed_adb_poll_is_not_a_refusal(session, fake):
    """A single adb hiccup after the reboot (one poll without the phone) is not the phone
    leaving: it is the ignored-reboot path, never "refused"."""
    verified(session)
    (fake / "reboot_refused").write_text("2")  # off adb for exactly one poll each time
    session.reboot_retry = 0.05
    cancel = threading.Event()
    threading.Timer(10, cancel.set).start()
    out = session.enter_download_mode(True, cancel)
    cancel.set()
    assert out.status == "blocked" and "ignored" in out.message, out
    assert "refused" not in out.message


def test_back_in_android_but_unreadable_says_so(session, fake):
    verified(session)
    (fake / "reboot_refused").write_text("4")

    def unreadable():  # back in Android, but getprop answers nothing for now
        deadline = time.monotonic() + 8
        while not (fake / "reboot_count").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        (fake / "model").write_text("")

    threading.Thread(target=unreadable, daemon=True).start()
    statuses = []
    session.on_status = statuses.append
    cancel = threading.Event()
    threading.Timer(1.5, cancel.set).start()
    out = session.enter_download_mode(True, cancel)
    assert out.status == "error"  # cancelled while it waited
    assert any("back in Android" in s for s in statuses), statuses


def test_try_again_after_maintenance_opened_keeps_waiting(session, fake):
    """"More than one device" → Try again, with the phone already gone from adb into
    Maintenance mode: wait for Download mode, don't ask for adb."""
    verified(session)

    def owner():  # turns Maintenance mode on (adb goes), then a second device shows up
        deadline = time.monotonic() + 8
        while not (fake / "am_start").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        (fake / "state").write_text("gone")
        time.sleep(0.2)
        (fake / "odin_devices").write_text("/dev/bus/usb/1\n/dev/bus/usb/2\n")

    threading.Thread(target=owner, daemon=True).start()
    out = session.enter_download_mode("maintenance", threading.Event())
    assert out.status == "ask" and "More than one" in out.message, out
    (fake / "odin_devices").unlink()
    threading.Timer(0.3, lambda: (fake / "state").write_text("download")).start()
    out = session.enter_download_mode("maintenance", threading.Event())
    assert out.status == "done", out
    assert len(am_starts(fake)) == 1
