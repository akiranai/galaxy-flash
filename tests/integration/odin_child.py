"""A stand-in app for the signal tests: runs one Odin.flash against the fake odin4.

Usage: odin_child.py ODIN_EXE OUTPUT_FILE [STATE_DIR]. With STATE_DIR it first takes the app's
instance lock there (as main.py does) and hands it to odin4. The tests signal or kill this process (which they
started), never anything else."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from galaxy_flash.firmware import Parts  # noqa: E402
from galaxy_flash.odin import Odin  # noqa: E402

build = "S998BXXS6EZK1"
parts = Parts(
    bl=Path(f"BL_{build}_x.tar.md5"), ap=Path(f"AP_{build}_x.tar.md5"), cp=None,
    home_csc=Path(f"HOME_CSC_OXE_S998BOXE6EZK1_x.tar.md5"),
)
lock_fd = None
if len(sys.argv) > 3:
    from galaxy_flash.main import instance_lock  # noqa: E402

    lock_fd = instance_lock(Path(sys.argv[3]))
    assert lock_fd is not None, "the test's lock is taken"
sys.exit(Odin(sys.argv[1]).flash(parts, "/dev/bus/usb/003/007", lambda line: None, output=Path(sys.argv[2]),
                                 lock_fd=lock_fd))
