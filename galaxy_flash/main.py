"""Entry point: fonts, QML engine, window."""
from __future__ import annotations

import fcntl
import os
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QFontDatabase, QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine

HERE = Path(__file__).resolve().parent
QML_DIR = HERE / "qml"
ASSETS = HERE / "assets"
LOCK_NAME = "galaxy-flash.lock"


def load_fonts() -> list[str]:
    """Register the bundled fonts; returns the families that loaded."""
    families: list[str] = []
    for font in sorted((ASSETS / "fonts").glob("*.ttf")):
        font_id = QFontDatabase.addApplicationFont(str(font))
        if font_id >= 0:
            families += QFontDatabase.applicationFontFamilies(font_id)
    return families


def software_scene_graph() -> bool:
    """True when Qt Quick will render in software: the offscreen/minimal platforms or an
    explicit software backend. Qt's own fallback on a machine without a GPU can't be seen
    before the first window exists; a desktop with a GPU has one."""
    platform = os.environ.get("QT_QPA_PLATFORM", "").split(":")[0].split(";")[0]
    return (
        platform in ("offscreen", "minimal")
        or os.environ.get("QT_QUICK_BACKEND", "") == "software"
        or os.environ.get("QSG_RHI_BACKEND", "") == "software"
    )


def instance_lock(state_dir: Path) -> int | None:
    """Take the single-instance lock (flock on a file in the state folder): the fd, or None
    when another instance holds it. The kernel drops it once every holder has ended: the app
    and any odin4 it started (odin4 inherits the fd, so a restarted app waits for it)."""
    state_dir.mkdir(parents=True, exist_ok=True)
    fd = os.open(state_dir / LOCK_NAME, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def release_lock(fd: int) -> None:
    os.close(fd)  # closing the only fd releases the flock


def already_running(app: QGuiApplication) -> int:
    """Tell the owner another instance runs (it may be flashing) and exit without touching it."""
    print("galaxy-flash is already running, or an odin4 it started is still flashing; "
          "wait for it to end.", file=sys.stderr)
    engine = QQmlApplicationEngine()
    try:
        engine.load(QUrl.fromLocalFile(str(QML_DIR / "AlreadyRunning.qml")))
        if engine.rootObjects():
            app.exec()
    finally:
        del engine
    return 1


def run(backend: QObject | None = None, argv: list[str] | None = None) -> int:
    if software_scene_graph():
        # The software scene graph's threaded loop paints Shape items from the render thread
        # while the GUI thread swaps step views, and segfaults (Qt 6.12). Read when the first
        # window is created, so setting it here works even if the app already exists.
        os.environ["QSG_RENDER_LOOP"] = "basic"
    app = QGuiApplication.instance() or QGuiApplication(sys.argv if argv is None else argv)
    app.setApplicationName("galaxy-flash")
    app.setApplicationDisplayName("Galaxy Flash")
    app.setDesktopFileName("galaxy-flash")
    app.setWindowIcon(QIcon(str(ASSETS / "icon.svg")))
    load_fonts()

    from galaxy_flash.session import state_dir  # imported late: the UI loads without it

    lock = instance_lock(state_dir())
    if lock is None:
        return already_running(app)
    try:
        return _run(app, backend, lock)
    finally:
        release_lock(lock)


def _run(app: QGuiApplication, backend: QObject | None, lock: int) -> int:
    if backend is None:
        from galaxy_flash.backend import Backend  # imported late: the UI loads without it

        backend = Backend(lock_fd=lock)  # odin4 inherits the lock (odin.py)

    quit_requested = getattr(backend, "quitRequested", None)  # "stop the download and quit"
    if quit_requested is not None:
        quit_requested.connect(app.quit)
    engine = QQmlApplicationEngine()
    try:
        engine.rootContext().setContextProperty("backend", backend)
        engine.load(QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
        if not engine.rootObjects():
            return 1
        return app.exec()
    finally:
        del engine  # the QML tree goes before the backend it binds to
        if quit_requested is not None:
            quit_requested.disconnect(app.quit)
        shutdown = getattr(backend, "shutdown", None)
        if callable(shutdown):
            shutdown()  # waits for the worker; for a running odin4, as long as it takes


if __name__ == "__main__":
    sys.exit(run())
