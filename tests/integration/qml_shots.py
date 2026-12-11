"""Render the UI against the stub backend and save screenshots.

    python tests/integration/qml_shots.py OUT_DIR [STEP | STEP-VARIANT ...]

Runs on the current Qt platform; with QT_QPA_PLATFORM=offscreen no window is shown.
Each window closes itself after its grab. Uses the stub backend: no phone, no download.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QSize, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow  # noqa: F401  (root objects come back as this type)

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parents[2]))
from qml_stub import VARIANTS, StubBackend  # noqa: E402

from galaxy_flash import main as app_main  # noqa: E402


def shoot(out: Path, names: list[str]) -> None:
    if app_main.software_scene_graph():
        os.environ["QSG_RENDER_LOOP"] = "basic"  # as in main.run(): the threaded loop crashes there
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    app_main.load_fonts()
    for name in names:
        backend = StubBackend(int(name.split("-")[0]), **VARIANTS.get(name, {}))
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("backend", backend)
        engine.load(str(app_main.QML_DIR / "Main.qml"))
        window = engine.rootObjects()[0]
        # a fixed-size window is floated by tiling compositors, so the grab is 520×760
        window.hide()
        window.setMinimumSize(QSize(520, 760))
        window.setMaximumSize(QSize(520, 760))
        window.show()
        if name.endswith("flashing"):
            window.findChild(QObject, "logPanel").setProperty("open", True)

        def grab(window=window, name=name):
            window.grabWindow().save(str(out / f"step-{name}.png"))
            app.quit()

        QTimer.singleShot(900, grab)
        app.exec()
        window.setProperty("visible", False)
        window.deleteLater()
        engine.deleteLater()
        app.processEvents()


if __name__ == "__main__":
    target = Path(sys.argv[1])
    target.mkdir(parents=True, exist_ok=True)
    shoot(target, sys.argv[2:] or [str(n) for n in range(1, 9)])
