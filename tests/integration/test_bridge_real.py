"""Runs the real Java bridge against the installed Bifrost jars (needs network for `latest`)."""
import pytest

from galaxy_flash.bridge import Bridge

pytestmark = pytest.mark.network


@pytest.fixture(scope="module")
def bridge():
    b = Bridge(exe=None)
    b.ensure_built()
    return b


def test_real_version_check(bridge):
    assert bridge.version_check() == (True, "")


def test_real_latest_for_a_known_model(bridge):
    latest = bridge.latest("SM-S921B", "EUX")
    assert latest.ap.startswith("S921B")
    assert latest.android.isdigit()


def test_real_imei_is_generated(bridge):
    imei = bridge.imei("SM-S921B", "EUX")
    assert len(imei) == 15 and imei.isdigit()
