import os
import shutil
import threading
import time
from pathlib import Path

import pytest

from galaxy_flash.bridge import Bridge, BridgeError, Cancelled, LatestResult, NoFirmware

FAKE = str(Path(__file__).resolve().parents[1] / "fakes" / "bridge")


@pytest.fixture
def bridge(tmp_path):
    return Bridge(build_dir=tmp_path / "build", exe=FAKE)


@pytest.fixture
def mode(monkeypatch):
    def set_mode(value):
        monkeypatch.setenv("FAKE_BRIDGE_MODE", value)

    set_mode("ok")
    return set_mode


def test_exe_defaults_to_BRIDGE_env(monkeypatch, tmp_path):
    monkeypatch.setenv("BRIDGE", FAKE)
    assert Bridge(build_dir=tmp_path).exe == FAKE


def test_ensure_built_is_skipped_with_exe(bridge):
    bridge.ensure_built()
    assert not bridge.build_dir.exists()


def test_version_check_ok(bridge, mode):
    assert bridge.version_check() == (True, "")


def test_version_check_reports_error(bridge, mode):
    mode("error")
    ok, message = bridge.version_check()
    assert ok is False
    assert "408" in message


def test_latest_parses(bridge, mode):
    assert bridge.latest("SM-S998B", "DBT") == LatestResult(
        ap="S998BXXS6EZK1", csc="S998BOXE6EZK1", cp="S998BXXS6EZK1", android="17",
        version="S998BXXS6EZK1/S998BOXE6EZK1/S998BXXS6EZK1/S998BXXS6EZK1",
    )


def test_latest_no_firmware_raises_NoFirmware(bridge, mode):
    mode("nofw")
    with pytest.raises(NoFirmware, match="no firmware for SM-S998B/DBT") as err:
        bridge.latest("SM-S998B", "DBT")
    assert err.value.code == "no_firmware"


def test_error_line_raises_BridgeError_with_message(bridge, mode):
    mode("error")
    with pytest.raises(BridgeError, match="FUS said 408: bad request") as err:
        bridge.latest("SM-S998B", "DBT")
    assert not isinstance(err.value, NoFirmware)


def test_imei(bridge, mode):
    imei = bridge.imei("SM-S998B", "DBT")
    assert len(imei) == 15 and imei.isdigit()


def test_missing_result_raises_BridgeError(tmp_path):
    script = tmp_path / "silent"
    script.write_text("#!/bin/sh\necho 'engine noise'\necho 'oops' >&2\nexit 3\n")
    script.chmod(0o755)
    with pytest.raises(BridgeError, match="oops"):
        Bridge(build_dir=tmp_path, exe=str(script)).latest("SM-S998B", "DBT")


def test_download_reports_progress_and_returns_path(bridge, mode, tmp_path):
    seen = []
    path = bridge.download(
        "SM-S998B",
        "DBT",
        "S998BXXS6EZK1/S998BOXE6EZK1/S998BXXS6EZK1/S998BXXS6EZK1",
        tmp_path / "out",
        lambda done, total, speed, phase: seen.append((done, total, speed, phase)),
        threading.Event(),
    )
    assert path == tmp_path / "out" / "SM-S998B_S998BXXS6EZK1.zip"
    assert path.is_file()
    assert seen[0] == (0, 1000, 123.0, "download")
    assert seen[-1] == (1000, 1000, 123.0, "decrypt")


def test_download_reports_phases(bridge, mode, tmp_path):
    phases = []
    bridge.download(
        "SM-S998B", "DBT", "V/V/V/V", tmp_path / "out",
        lambda done, total, speed, phase: phases.append(phase), threading.Event(),
    )
    assert list(dict.fromkeys(phases)) == ["download", "verify", "decrypt"]
    assert phases.count("verify") == 4


def test_download_cancel_terminates(bridge, mode, tmp_path):
    mode("slow")
    out = tmp_path / "out"
    cancel = threading.Event()
    seen = []

    def on_progress(done, total, speed, phase):
        seen.append(done)
        if len(seen) == 3:
            cancel.set()

    started = time.monotonic()
    with pytest.raises(Cancelled):
        bridge.download("SM-S998B", "DBT", "V/V/V/V", out, on_progress, cancel)
    assert time.monotonic() - started < 10
    pid = int((out / "bridge.pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert (out / "fake.zip.enc4").stat().st_size >= 30


def _download(bridge, tmp_path, seen=None):
    return bridge.download(
        "SM-S998B", "DBT", "V/V/V/V", tmp_path / "out",
        lambda *a: seen.append(a) if seen is not None else None, threading.Event(),
    )


def test_download_stall_raises_stalled(mode, tmp_path):
    mode("stall")
    bridge = Bridge(build_dir=tmp_path / "build", exe=FAKE, stall_timeout=0.5)
    started = time.monotonic()
    with pytest.raises(BridgeError, match="download stalled: no data for 0.5 s") as err:
        _download(bridge, tmp_path)
    assert err.value.code == "stalled"
    assert time.monotonic() - started < 10
    pid = int((tmp_path / "out" / "bridge.pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_download_restart_raises_restarted(bridge, mode, tmp_path):
    mode("restart")
    seen = []
    with pytest.raises(BridgeError, match="Bifrost restarted the download from zero") as err:
        _download(bridge, tmp_path, seen)
    assert err.value.code == "restarted"
    assert [s[0] for s in seen] == [5_000_000]


def test_download_info_failure_is_not_NoFirmware(bridge, mode, tmp_path):
    mode("infoerror")
    with pytest.raises(BridgeError, match="ConnectException") as err:
        _download(bridge, tmp_path)
    assert not isinstance(err.value, NoFirmware)
    assert err.value.code is None


def test_error_code_is_passed_through(tmp_path):
    script = tmp_path / "crc"
    script.write_text("#!/bin/sh\necho '{\"event\":\"error\",\"code\":\"crc\",\"message\":\"bad crc\"}'\nexit 1\n")
    script.chmod(0o755)
    with pytest.raises(BridgeError, match="bad crc") as err:
        Bridge(build_dir=tmp_path, exe=str(script)).latest("SM-S998B", "DBT")
    assert err.value.code == "crc"


def test_compile_failure_has_its_own_code(tmp_path, monkeypatch):
    import subprocess

    import galaxy_flash.bridge as bridge_mod
    from galaxy_flash.bridge import BridgeError

    b = Bridge(build_dir=tmp_path / "build", exe=None)
    monkeypatch.setattr(Bridge, "_stamp", lambda self: "stamp\n")

    def javac(cmd, **kw):  # never the real javac here
        return subprocess.CompletedProcess(cmd, 1, "", "X.java:1: error: cannot find symbol\n")

    monkeypatch.setattr(bridge_mod.subprocess, "run", javac)
    with pytest.raises(BridgeError) as e:
        b.ensure_built()
    assert e.value.code == "compile" and "cannot find symbol" in str(e.value)


# --- R5: the FUS file-name check, without the network ---------------------------------

NAME_CHECK = """
public class NameCheck {
    public static void main(String[] args) {
        for (String name : args) {
            String n = name.equals("<null>") ? null : name;
            System.out.println(name + " " + BifrostBridge.encryptedFirmwareName(n));
        }
        System.out.println("<null> " + BifrostBridge.encryptedFirmwareName(null));
    }
}
"""


@pytest.mark.skipif(not (Path("/usr/lib/bifrost/lib/app").is_dir() and shutil.which("javac")
                         and shutil.which("pacman")),
                    reason="needs Bifrost and a JDK to compile the bridge")
def test_bridge_accepts_only_enc2_and_enc4_file_names(tmp_path):
    import subprocess

    from galaxy_flash.bridge import BIFROST_APP

    b = Bridge(build_dir=tmp_path / "build", exe=None)
    b.ensure_built()  # compiles the real BifrostBridge.java (no network)
    (tmp_path / "NameCheck.java").write_text(NAME_CHECK)
    cp = f"{BIFROST_APP}/*:{b.build_dir}"
    subprocess.run(["javac", "-nowarn", "-d", str(tmp_path), "-cp", cp, str(tmp_path / "NameCheck.java")],
                   check=True, stdin=subprocess.DEVNULL, capture_output=True)
    names = ["SM-S998B_1_x.zip.enc4", "SM-S998B_1_x.zip.enc2", "SM-S998B_1_x.zip", "x.enc3",
             "x.enc4.zip", "../x.enc4", ".enc4", ""]
    out = subprocess.run(["java", "-cp", f"{cp}:{tmp_path}", "NameCheck", *names], check=True,
                         stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout
    got = dict(line.rsplit(" ", 1) for line in out.splitlines())
    assert got == {
        "SM-S998B_1_x.zip.enc4": "true", "SM-S998B_1_x.zip.enc2": "true", "SM-S998B_1_x.zip": "false",
        "x.enc3": "false", "x.enc4.zip": "false", "../x.enc4": "false", ".enc4": "false", "": "false",
        "<null>": "false",
    }
