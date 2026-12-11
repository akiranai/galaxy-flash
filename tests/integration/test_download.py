import threading
import zipfile
from pathlib import Path

import pytest

from galaxy_flash.bridge import Bridge, Cancelled
from galaxy_flash.download import DownloadError, download_firmware

FAKE = str(Path(__file__).resolve().parents[1] / "fakes" / "bridge")
VERSION = "S998BXXS6EZK1/S998BOXE6EZK1/S998BXXS6EZK1/S998BXXS6EZK1"


@pytest.fixture
def bridge(tmp_path):
    return Bridge(build_dir=tmp_path / "build", exe=FAKE, stall_timeout=5)


@pytest.fixture
def mode(monkeypatch):
    def set_mode(value):
        monkeypatch.setenv("FAKE_BRIDGE_MODE", value)

    set_mode("ok")
    return set_mode


def run(bridge, outdir, events=None, cancel=None):
    events = events if events is not None else []
    return download_firmware(
        bridge, "SM-S998B", "DBT", VERSION, outdir,
        lambda *a: events.append(a), cancel or threading.Event(),
    )


def test_download_returns_zip(bridge, mode, tmp_path):
    events = []
    out = tmp_path / "build"
    zip_path = run(bridge, out, events)
    assert zip_path.suffix == ".zip" and zipfile.is_zipfile(zip_path)
    assert {e[3] for e in events} == {"download", "verify", "decrypt"}


def test_existing_complete_zip_is_reused(bridge, mode, tmp_path):
    out = tmp_path / "build"
    out.mkdir()
    existing = out / "SM-S998B_x.zip"
    with zipfile.ZipFile(existing, "w") as z:
        z.writestr("AP_S998BXXS6EZK1_x.tar.md5", b"ap")
    mode("error")  # any bridge call would fail
    events = []
    assert run(bridge, out, events) == existing
    assert events == []


def test_incomplete_zip_is_not_reused(bridge, mode, tmp_path):
    out = tmp_path / "build"
    out.mkdir()
    (out / "junk.zip").write_bytes(b"not a zip")
    zip_path = run(bridge, out)
    assert zip_path.name != "junk.zip"


def test_download_resumes_partial(bridge, mode, tmp_path):
    mode("flaky")
    out = tmp_path / "build"
    with pytest.raises(DownloadError) as err:
        run(bridge, out)
    assert err.value.retryable is True
    zip_path = run(bridge, out)
    assert zipfile.is_zipfile(zip_path)
    assert (out / "resume.txt").read_text() == "400"


def test_cancel_keeps_partial(bridge, mode, tmp_path):
    mode("slow")
    out = tmp_path / "build"
    cancel = threading.Event()
    with pytest.raises(Cancelled):
        download_firmware(bridge, "SM-S998B", "DBT", VERSION, out, lambda *a: cancel.set(), cancel)
    assert (out / "fake.zip.enc4").stat().st_size > 0


def test_network_error_is_retryable(bridge, mode, tmp_path):
    mode("infoerror")
    with pytest.raises(DownloadError) as err:
        run(bridge, tmp_path / "build")
    assert err.value.retryable is True
    assert "timed out" in str(err.value)


def test_stall_is_retryable(mode, tmp_path):
    mode("stall")
    b = Bridge(build_dir=tmp_path / "b", exe=FAKE, stall_timeout=0.5)
    with pytest.raises(DownloadError) as err:
        run(b, tmp_path / "build")
    assert err.value.retryable is True


def test_crc_is_retryable_with_start_over_message(bridge, mode, tmp_path):
    mode("crc")
    with pytest.raises(DownloadError, match="corrupt") as err:
        run(bridge, tmp_path / "build")
    assert err.value.retryable is True


def test_no_firmware_is_not_retryable(bridge, mode, tmp_path):
    mode("nofw")
    # fake only emits no_firmware on latest; use a stub bridge raising it from download
    from galaxy_flash.bridge import NoFirmware

    class B:
        def download(self, *a):
            raise NoFirmware("no firmware for SM-S998B/DBT")

    with pytest.raises(DownloadError) as err:
        run(B(), tmp_path / "build")
    assert err.value.retryable is False


def test_zip_of_other_build_is_not_reused(bridge, mode, tmp_path):
    out = tmp_path / "build"
    out.mkdir()
    old = out / "old.zip"
    with zipfile.ZipFile(old, "w") as z:
        z.writestr("AP_S998BXXS5AAA1_x.tar.md5", b"ap")
    events = []
    zip_path = run(bridge, out, events)
    assert zip_path != old and events  # the bridge ran
    assert old.exists()


def test_newest_matching_zip_is_picked(bridge, mode, tmp_path):
    import os

    out = tmp_path / "build"
    out.mkdir()
    for name, t in (("a.zip", 1000), ("b.zip", 2000)):
        with zipfile.ZipFile(out / name, "w") as z:
            z.writestr("AP_S998BXXS6EZK1_x.tar.md5", b"ap")
        os.utime(out / name, (t, t))
    mode("error")
    assert run(bridge, out).name == "b.zip"


def test_three_part_version_is_rejected(bridge, mode, tmp_path):
    with pytest.raises(DownloadError, match="bad firmware version format") as err:
        download_firmware(bridge, "SM-S998B", "DBT", "A/B/C", tmp_path / "b", lambda *a: None, threading.Event())
    assert err.value.retryable is False


def test_unexpected_fus_file_name_is_not_retryable(bridge, mode, tmp_path):
    mode("badname")
    with pytest.raises(DownloadError) as e:
        run(bridge, tmp_path / "out")
    assert e.value.retryable is False
    assert "fw.zip.exe" in str(e.value) and ".enc2" in str(e.value)
