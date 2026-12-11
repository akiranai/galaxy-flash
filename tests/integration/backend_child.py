"""A stand-in app for the signal tests: the real Backend against the fakes, driven to the hold
and through a flash. Prints FLASHING once confirmFlash ran, and `END <step> <states>` when the
app quits. The tests signal only this process (which they start) and its process group.

Env: FAKE_DIR, GALAXY_FLASH_STATE, FAKE_ODIN_SLOW as for the other fakes; CHILD_TMP is a
scratch folder for downloads, udev rule and the bridge build dir."""
import os
import shutil
import sys
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QSG_RENDER_LOOP"] = "basic"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from galaxy_flash.backend import OPT_DOWNLOAD, OPT_REBOOT, Backend  # noqa: E402
from galaxy_flash.bridge import Bridge  # noqa: E402
from galaxy_flash.odin import Odin  # noqa: E402
from galaxy_flash.phone import Adb  # noqa: E402
from test_session import NEW, make_zip  # noqa: E402

FAKES = HERE.parent / "fakes"
tmp = Path(os.environ["CHILD_TMP"])
udev = tmp / "udev"
udev.mkdir(exist_ok=True)
(udev / "60-odin4.rules").write_text('SUBSYSTEM=="usb", ATTR{idVendor}=="04e8"\n')
slow = os.environ.pop("FAKE_ODIN_SLOW", "0")  # only for the flash, set again below

app = QGuiApplication([])
b = Backend(
    adb=Adb(str(FAKES / "adb")), odin=Odin(str(FAKES / "odin4")),
    bridge=Bridge(build_dir=tmp / "build", exe=str(FAKES / "bridge"), stall_timeout=5),
    downloads=tmp / "downloads", udev_dirs=[udev], java=shutil.which("python3"), poll=0.05,
)
make_zip(b.session.downloads / NEW / f"SM-S998B_{NEW}.zip")
b.quitRequested.connect(app.quit)
said = set()


def drive():
    if b.busy:
        return
    if b.step == 3 and OPT_DOWNLOAD in b.options and "dl" not in said:
        said.add("dl")
        b.answer(OPT_DOWNLOAD)
    elif b.step == 6 and OPT_REBOOT in b.options and "dm" not in said:
        said.add("dm")
        b.answer(OPT_REBOOT)
    elif b.awaitingFlash and "flash" not in said:
        said.add("flash")
        os.environ["FAKE_ODIN_SLOW"] = slow
        b.confirmFlash()
        print("FLASHING", flush=True)


ticker = QTimer()
ticker.timeout.connect(drive)
ticker.start(20)
QTimer.singleShot(60_000, app.quit)  # never outlive the test
b.start()
rc = app.exec()
ticker.stop()
b.shutdown()
print(f"END {b.step} {','.join(b.stepStates)} {b.session.log_path}", flush=True)
sys.exit(rc)
