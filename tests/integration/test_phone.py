from pathlib import Path

import pytest

from galaxy_flash.phone import Adb, PhoneError

FAKES = Path(__file__).parent.parent / "fakes"


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DIR", str(tmp_path))
    (tmp_path / "state").write_text("normal")
    (tmp_path / "pda").write_text("S998BXXS6EZK1")
    (tmp_path / "battery").write_text("87")
    (tmp_path / "model").write_text("SM-S998B")
    return tmp_path


@pytest.fixture
def adb(fake):
    return Adb(str(FAKES / "adb"))


@pytest.mark.parametrize(
    "state,expected",
    [("normal", "device"), ("unauthorized", "unauthorized"), ("gone", "none"),
     ("download", "none"), ("two", "many")],
)
def test_state_each_value(fake, adb, state, expected):
    (fake / "state").write_text(state)
    assert adb.state() == expected


def test_info_reads_props(adb):
    info = adb.info()
    assert info.model == "SM-S998B"
    assert info.short_model == "S998B"
    assert info.ap == "S998BXXS6EZK1"
    assert info.bootloader == "S998BXXS6EZK1"
    assert info.region == "DBT"
    assert info.csc_family == "OXE"
    assert info.android == "16"
    assert info.patch == "2026-11-01"
    assert info.battery == 87


def test_battery_with_long_output(fake, adb):
    (fake / "battery").write_text("42")
    assert adb.battery() == 42


def test_adb_gets_no_stdin(adb):
    # the fake exits 3 if its stdin is a tty or has content
    assert adb.state() == "device"


def test_missing_adb_is_none(tmp_path):
    assert Adb(str(tmp_path / "no-such-adb")).state() == "none"


def test_reboot_download_and_boot_completed(fake, adb):
    assert adb.boot_completed() is True
    adb.reboot_download()
    assert (fake / "state").read_text() == "download"


def test_info_raises_phone_error_on_timeout(fake, monkeypatch):
    monkeypatch.setenv("FAKE_ADB_SLEEP", "2")
    with pytest.raises(PhoneError, match="did not answer"):
        Adb(str(FAKES / "adb"), timeout=0.3).info()


def test_getprop_raises_phone_error_when_adb_missing(tmp_path):
    with pytest.raises(PhoneError, match="adb not found"):
        Adb(str(tmp_path / "nope")).getprop("ro.product.model")


# --- A: Maintenance mode ------------------------------------------------------------

LINK = "start -W -a android.intent.action.VIEW -d oneui://maintenance-mode"
ACTION = "start -W -a com.samsung.android.intent.action.ENABLE_MAINTENANCE_MODE"


def test_open_maintenance_mode_uses_the_oneui_link(fake, adb):
    assert adb.open_maintenance_mode() is True
    assert (fake / "am_start").read_text().splitlines() == [LINK]
    assert (fake / "state").read_text() == "normal"  # it only opens a screen


def test_open_maintenance_mode_falls_back_to_the_action(fake, adb):
    (fake / "am_fail").write_text("link")
    assert adb.open_maintenance_mode() is True
    assert (fake / "am_start").read_text().splitlines() == [LINK, ACTION]


@pytest.mark.parametrize("rc", ["0", "1"])  # older adb shells report am's error with exit 0
def test_open_maintenance_mode_reports_failure(fake, adb, rc):
    (fake / "am_fail").write_text("link action")
    (fake / "am_fail_rc").write_text(rc)
    assert adb.open_maintenance_mode() is False
    assert (fake / "am_start").read_text().splitlines() == [LINK, ACTION]


def test_fake_reboot_refused_comes_back_in_android(fake, adb):
    (fake / "reboot_refused").write_text("2")
    adb.reboot_download()
    assert (fake / "reboot_count").read_text() == "1"
    assert adb.state() == "none"  # the blue "Reboot device" screen: off USB
    assert adb.state() == "device"  # back in Android


def test_open_maintenance_mode_falls_back_when_the_link_times_out(fake):
    (fake / "am_hang").write_text("link")
    adb = Adb(str(FAKES / "adb"), timeout=0.5)
    assert adb.open_maintenance_mode() is True
    assert (fake / "am_start").read_text().splitlines() == [LINK, ACTION]


def test_open_maintenance_mode_false_when_both_time_out(fake):
    (fake / "am_hang").write_text("link action")
    adb = Adb(str(FAKES / "adb"), timeout=0.5)
    assert adb.open_maintenance_mode() is False
