import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Offscreen means the software scene graph. Its threaded loop (a shell may export
# QSG_RENDER_LOOP=threaded) paints Shape items from the render thread while the GUI
# thread swaps step views, and segfaults in Qt 6.12; the basic loop has no such race.
os.environ["QSG_RENDER_LOOP"] = "basic"

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QPointF, Qt, QtMsgType, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QTest

sys.path.insert(0, str(Path(__file__).parent))
from qml_stub import LATEST, TARGET, StubBackend  # noqa: E402

from galaxy_flash import main as app_main  # noqa: E402

QML = Path(app_main.__file__).parent / "qml"


@pytest.fixture(scope="module")
def app():
    app = QGuiApplication.instance() or QGuiApplication([])
    app_main.load_fonts()
    return app


@pytest.fixture
def messages():
    seen: list[str] = []

    def handler(kind, context, text):
        if kind != QtMsgType.QtDebugMsg:
            seen.append(f"{context.file}:{context.line}: {text}")

    previous = qInstallMessageHandler(handler)
    yield seen
    qInstallMessageHandler(previous)


def dispose(engine, *windows):
    """Tear the scene down before the next test: nothing may render a dead backend."""
    for window in [*engine.rootObjects(), *windows]:
        window.setProperty("visible", False)
        window.deleteLater()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()


@pytest.fixture
def load(app):
    engines = []

    def make(backend):
        engine = QQmlApplicationEngine()
        engine.backend = backend  # keep the Python object alive as long as the engine
        engine.rootContext().setContextProperty("backend", backend)
        engine.load(str(QML / "Main.qml"))
        engines.append(engine)
        return engine

    yield make
    for engine in engines:
        dispose(engine)


@pytest.mark.parametrize("step", range(1, 9))
def test_qml_loads(load, messages, step):
    backend = StubBackend(step)
    engine = load(backend)
    roots = engine.rootObjects()
    assert roots, messages
    QTest.qWait(250)  # one glitch flash, a few frames of every animation
    assert roots[0].findChild(QObject, f"step{step}") is not None
    assert ("start",) in backend.calls
    assert messages == []


def test_qml_survives_empty_backend_and_step_changes(load, messages):
    backend = StubBackend(1, findings=[], message="")
    engine = load(backend)
    assert engine.rootObjects(), messages
    for step in range(2, 9):
        backend.set_step(step)
        QTest.qWait(60)
    # a backend that knows nothing yet at a late step must not produce binding errors
    backend._phone, backend._latest, backend._progress = {}, {}, {}
    for step_states in (["waiting"] * 8, []):
        backend._states = step_states
        backend.changed.emit()
        QTest.qWait(60)
    assert messages == []


def test_fonts_are_bundled(app):
    from PySide6.QtGui import QFontDatabase
    families = QFontDatabase.families()
    assert "Cormorant" in families and "Manrope" in families


@pytest.fixture
def hold_button(app):
    engine = QQmlApplicationEngine()
    component = QQmlComponent(engine)
    component.setData(
        b'import QtQuick\nimport "components"\n'
        b'Window { id: w; width: 400; height: 120; visible: true; property int confirmedCount: 0\n'
        b' HoldButton { objectName: "hold"; anchors.fill: parent; anchors.margins: 20; text: "HOLD"\n'
        b'  onConfirmed: w.confirmedCount++ } }',
        (QML / "inline.qml").as_uri(),
    )
    window = component.create()
    assert isinstance(window, QQuickWindow), component.errorString()
    QTest.qWaitForWindowExposed(window)
    button = window.findChild(QQuickItem, "hold")
    centre = button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint()
    yield window, button, centre
    dispose(engine, window)


def test_hold_button_needs_full_hold(hold_button, messages):
    window, button, centre = hold_button

    QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, centre)
    QTest.qWait(1000)
    assert 0.3 < button.property("progress") < 0.7
    QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, centre)
    QTest.qWait(1300)  # the released hold must not complete later
    assert window.property("confirmedCount") == 0
    assert button.property("progress") == 0

    QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, centre)
    QTest.qWait(2100)
    assert window.property("confirmedCount") == 1
    QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, centre)
    QTest.qWait(100)
    assert window.property("confirmedCount") == 1  # once per hold
    assert messages == []


def test_hold_button_disabled_never_confirms(hold_button, messages):
    window, button, centre = hold_button
    button.setProperty("enabled", False)
    QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, centre)
    QTest.qWait(2200)
    QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, centre)
    assert window.property("confirmedCount") == 0


def test_flash_view_hold_calls_confirm_flash(load, messages):
    backend = StubBackend(7)
    engine = load(backend)
    window = engine.rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(200)
    button = window.findChild(QQuickItem, "holdToFlash")
    assert button is not None and button.isVisible()
    centre = button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint()
    QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, centre)
    QTest.qWait(900)
    QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, centre)
    assert ("confirmFlash",) not in backend.calls
    QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, centre)
    QTest.qWait(2150)
    QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, centre)
    assert backend.calls.count(("confirmFlash",)) == 1
    assert messages == []


def test_close_is_refused_while_backend_says_no(load, messages):
    backend = StubBackend(7, busy=True, state="running")
    backend.can_close = False
    engine = load(backend)
    window = engine.rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    assert window.close() is False
    assert window.isVisible()
    backend.can_close = True
    assert window.close() is True
    assert messages == []


def find_item(parent, name):
    """Search the visual tree: Repeater delegates are not QObject children."""
    for child in parent.childItems():
        if child.objectName() == name:
            return child
        found = find_item(child, name)
        if found is not None:
            return found
    return None


def click(window, name):
    item = find_item(window.contentItem(), name)
    assert item is not None and item.isVisible(), name
    centre = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, centre)


@pytest.mark.parametrize("step, name, call", [
    (3, "option0", ("answer", "Download")),
    (1, "retry", ("retry",)),
    (4, "cancel", ("cancel",)),
])
def test_action_buttons_reach_the_backend(load, messages, step, name, call):
    backend = StubBackend(step)
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(200)
    click(window, name)
    assert call in backend.calls
    assert messages == []


def test_special_options_do_not_go_through_answer(load, messages):
    backend = StubBackend(1, options=["Open Bifrost", "Pick a file"], state="warn")
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(200)
    click(window, "option0")
    assert ("openBifrost",) in backend.calls
    assert not [c for c in backend.calls if c[0] == "answer"]
    assert messages == []


def test_quit_option_closes_the_window_when_allowed(load, messages):
    backend = StubBackend(3)
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(200)
    backend.can_close = False
    click(window, "option1")
    assert window.isVisible() and ("canClose",) in backend.calls
    backend.can_close = True
    click(window, "option1")
    assert not window.isVisible()
    assert messages == []


def test_flashing_hides_the_hold_button_and_opens_the_log(load, messages):
    backend = StubBackend(7, busy=True, state="running", awaitingFlash=False)
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(200)
    assert not window.findChild(QQuickItem, "holdToFlash").isVisible()
    assert window.findChild(QQuickItem, "logPanel").property("open") is True
    assert messages == []


def in_view(window, item):
    top = item.mapToScene(QPointF(0, 0)).y()
    return item.isVisible() and top >= 0 and top + item.height() <= window.height()


def all_text(parent):
    out = []
    for child in parent.childItems():
        if child.isVisible():
            text = child.property("text")
            if isinstance(text, str):
                out.append(text)
            out += all_text(child)
    return out


def test_no_retry_button_when_the_backend_says_so(load, messages):
    backend = StubBackend(4, state="blocked", busy=False, options=["Pick a file"], canRetry=False)
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(100)
    assert not find_item(window.contentItem(), "retry").isVisible()
    backend._can_retry = True
    backend.changed.emit()
    QTest.qWait(50)
    assert find_item(window.contentItem(), "retry").isVisible()
    assert messages == []


def test_one_way_notice_stays_in_view_with_the_hold(load, messages):
    """Finding 1: smallest window, log open, the notice may not scroll away from the hold."""
    backend = StubBackend(7)
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    window.resize(window.minimumWidth(), window.minimumHeight())
    window.findChild(QQuickItem, "logPanel").setProperty("open", True)
    QTest.qWait(200)
    assert (window.width(), window.height()) == (420, 600)
    hold = window.findChild(QQuickItem, "holdToFlash")
    notice = window.findChild(QQuickItem, "oneWayNotice")
    assert in_view(window, hold) and in_view(window, notice)
    # not inside the scrolling step view, and directly above the hold
    assert find_item(window.findChild(QQuickItem, "step7"), "oneWayNotice") is None
    assert notice.parentItem() is hold.parentItem()
    assert "One-way: bootloader 5 → 6, no going back" in all_text(notice)
    assert messages == []


def test_no_one_way_notice_when_the_target_is_not_one_way(load, messages):
    backend = StubBackend(7, target={**TARGET, "blFrom": "6", "oneWay": False})
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(100)
    assert window.findChild(QQuickItem, "holdToFlash").isVisible()
    assert not window.findChild(QQuickItem, "oneWayNotice").isVisible()
    assert messages == []


def test_try_again_at_step_7_never_confirms_the_flash(load, messages):
    """Finding 2: after a failed flash one click only asks the backend to re-arm."""
    backend = StubBackend(7, state="blocked", awaitingFlash=False)
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(200)
    retry = find_item(window.contentItem(), "retry")
    assert retry.property("text") == "Try again"
    assert not window.findChild(QQuickItem, "holdToFlash").isVisible()
    click(window, "retry")
    QTest.qWait(50)
    assert ("retry",) in backend.calls
    assert ("confirmFlash",) not in backend.calls
    # the backend re-arms: the hold comes back and is still the only way to flash
    backend._awaiting_flash, backend._states = True, ["done"] * 6 + ["warn", "waiting"]
    backend.changed.emit()
    QTest.qWait(50)
    assert window.findChild(QQuickItem, "holdToFlash").isVisible()
    assert find_item(window.contentItem(), "retry").isVisible() is False
    assert ("confirmFlash",) not in backend.calls
    assert messages == []


def test_flash_summary_shows_the_target_not_the_latest(load, messages):
    """Finding 3: a picked file that is not the latest build is what the screen names."""
    target = {"build": "S998BXXS5DZK9", "android": "16", "blFrom": "5", "blTo": "5",
              "oneWay": False, "files": ["BL_S998BXXS5DZK9.tar.md5", "AP_S998BXXS5DZK9.tar.md5",
                                         "HOME_CSC_OXE_S998BOXE5DZK9.tar.md5"]}
    backend = StubBackend(7, target=target)
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(100)
    shown = all_text(window.findChild(QQuickItem, "step7"))
    assert "S998BXXS5DZK9" in shown
    assert LATEST["ap"] not in " ".join(shown)
    assert "16 → 16" in shown and "5 → 5" in shown
    for name in target["files"]:
        assert name in shown
    assert messages == []


@pytest.mark.parametrize("overrides", [
    dict(awaitingFlash=False, state="warn"),                 # idle, but the backend has not asked
    dict(awaitingFlash=False, state="waiting"),
    dict(awaitingFlash=False, state="blocked"),
    dict(awaitingFlash=False, state="running", busy=True),
])
def test_hold_only_shows_when_the_backend_awaits_it(load, messages, overrides):
    """Finding 4."""
    backend = StubBackend(7, **overrides)
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(100)
    assert not window.findChild(QQuickItem, "holdToFlash").isVisible()
    assert not window.findChild(QQuickItem, "oneWayNotice").isVisible()
    backend._awaiting_flash = True
    backend.changed.emit()
    QTest.qWait(50)
    assert window.findChild(QQuickItem, "holdToFlash").isVisible()
    assert messages == []


def test_hold_button_sliding_off_cancels(hold_button, messages):
    window, button, centre = hold_button
    QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, centre)
    QTest.qWait(600)
    assert button.property("progress") > 0.1
    QTest.mouseMove(window, QPoint(centre.x(), 2))  # above the button, still pressed
    QTest.qWait(1700)
    assert button.property("progress") == 0
    QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, QPoint(centre.x(), 2))
    assert window.property("confirmedCount") == 0
    assert messages == []


def test_run_shows_the_window_with_a_given_backend(app, messages, tmp_path, monkeypatch):
    from PySide6.QtCore import QTimer

    monkeypatch.setenv("GALAXY_FLASH_STATE", str(tmp_path / "state"))  # its lock, not the owner's

    backend = StubBackend(3)
    QTimer.singleShot(300, app.quit)
    assert app_main.run(backend) == 0
    assert ("start",) in backend.calls
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert messages == []


# --- I3: one instance at a time ----------------------------------------------------


def _hold_lock(state):
    import fcntl

    state.mkdir(parents=True, exist_ok=True)
    f = open(state / app_main.LOCK_NAME, "a+")
    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return f


def test_second_instance_tells_and_exits(app, tmp_path, monkeypatch):
    monkeypatch.setenv("GALAXY_FLASH_STATE", str(tmp_path / "state"))
    held = _hold_lock(tmp_path / "state")  # the first instance
    told = []
    monkeypatch.setattr(app_main, "already_running", lambda a: told.append(a) or 3)

    class NoBackend:
        def __init__(self):
            raise AssertionError("a second instance must not build a backend")

    from galaxy_flash import backend as backend_mod

    monkeypatch.setattr(backend_mod, "Backend", NoBackend)
    try:
        assert app_main.run() == 3
        assert told == [app]
    finally:
        held.close()


def test_run_hands_the_lock_to_the_backend(app, messages, tmp_path, monkeypatch):
    from PySide6.QtCore import QTimer

    from galaxy_flash import backend as backend_mod

    monkeypatch.setenv("GALAXY_FLASH_STATE", str(tmp_path / "state"))
    made = []

    def backend(**kw):
        made.append(kw)
        return StubBackend(3)

    monkeypatch.setattr(backend_mod, "Backend", backend)
    QTimer.singleShot(300, app.quit)
    assert app_main.run() == 0
    assert len(made) == 1 and isinstance(made[0].get("lock_fd"), int)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert messages == []


def test_second_instance_refused_while_its_odin4_still_flashes(app, tmp_path, monkeypatch):
    """The first app was SIGKILLed mid-flash; its odin4 still runs and holds the lock."""
    import subprocess
    import time

    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "state").write_text("download")
    state = tmp_path / "state"
    monkeypatch.setenv("GALAXY_FLASH_STATE", str(state))
    env = dict(os.environ, FAKE_DIR=str(fake), FAKE_ODIN_SLOW="1.5")
    env.pop("FAKE_ODIN_FAIL", None)
    first = subprocess.Popen(
        [sys.executable, str(Path(__file__).parent / "odin_child.py"),
         str(Path(__file__).parents[1] / "fakes" / "odin4"), str(tmp_path / "odin4.log"), str(state)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
        start_new_session=True,
    )
    told = []
    monkeypatch.setattr(app_main, "already_running", lambda a: told.append(a) or 3)
    try:
        deadline = time.monotonic() + 15
        while not (fake / "odin.pid").exists():
            assert time.monotonic() < deadline, "the fake odin4 did not start"
            time.sleep(0.02)
        first.kill()
        first.wait(timeout=10)
        assert not (fake / "completed").exists()
        assert app_main.run() == 3 and told == [app]  # refused: no backend, no second odin4
        deadline = time.monotonic() + 15
        while not (fake / "completed").exists():
            assert time.monotonic() < deadline, "the fake odin4 did not finish"
            time.sleep(0.05)
    finally:
        if first.poll() is None:
            first.kill()
            first.wait()
        pid_file = fake / "odin.pid"
        if pid_file.exists() and not (fake / "completed").exists():
            import signal

            try:
                os.kill(int(pid_file.read_text().split()[0]), signal.SIGKILL)  # our test's fake odin4
            except (ProcessLookupError, ValueError):
                pass


def test_instance_lock_is_released_when_the_app_ends(tmp_path):
    fd = app_main.instance_lock(tmp_path / "state")
    assert fd is not None
    assert app_main.instance_lock(tmp_path / "state") is None  # a second open file can't get it
    app_main.release_lock(fd)
    again = app_main.instance_lock(tmp_path / "state")
    assert again is not None
    app_main.release_lock(again)


def test_already_running_window_loads(app, messages):
    engine = QQmlApplicationEngine()
    engine.load(str(QML / "AlreadyRunning.qml"))
    try:
        roots = engine.rootObjects()
        assert roots, messages
        text = roots[0].findChild(QObject, "alreadyRunningText")
        assert text is not None and "already running" in text.property("text")
        assert "an odin4 it started is still flashing; wait for it to end" in text.property("text")
        QTest.qWait(50)
        assert messages == []
    finally:
        dispose(engine)


@pytest.mark.parametrize("family,shown_as", [("OXE", "DBT / OXE"), (None, "DBT")])
def test_update_check_shows_region_and_csc_family(load, messages, family, shown_as):
    from qml_stub import PHONE

    phone = {k: v for k, v in {**PHONE, "csc_family": family}.items() if v is not None}
    backend = StubBackend(3, phone=phone)
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(100)
    shown = all_text(window.findChild(QQuickItem, "step3"))
    assert shown_as in shown, shown
    assert messages == []


# --- B: the flash progress bar ---------------------------------------------------


def test_flashing_shows_the_progress_bar(load, messages):
    from qml_stub import VARIANTS

    backend = StubBackend(7, **VARIANTS["7-flashing"])
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(200)
    bar = window.findChild(QQuickItem, "flashBar")
    assert bar is not None and in_view(window, bar)
    assert abs(bar.property("value") - 0.57) < 1e-6
    shown = all_text(window.findChild(QQuickItem, "flashProgress"))
    assert "57%" in shown
    assert "Writing" in shown and "super.img.lz4" in shown
    assert any("5 min 12 s" in t for t in shown), shown
    assert "37 images written" in shown, shown
    assert "Flashing. Do not unplug the phone." in all_text(window.contentItem())
    assert messages == []


def test_no_progress_bar_while_waiting_for_the_hold(load, messages):
    backend = StubBackend(7)
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(100)
    assert not window.findChild(QQuickItem, "flashProgress").isVisible()
    assert window.findChild(QQuickItem, "flashFiles").isVisible()
    assert messages == []


def test_a_failed_flash_keeps_where_odin4_stopped(load, messages):
    from qml_stub import FLASHING

    backend = StubBackend(7, state="blocked", busy=False, awaitingFlash=False,
                          progress=dict(FLASHING, stage="writing"), message="Flash failed (odin4 exit 1).")
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(100)
    assert window.findChild(QQuickItem, "flashProgress").isVisible()
    assert messages == []


# --- A: Maintenance mode at step 6 ---------------------------------------------------


def test_download_mode_offers_maintenance_mode(load, messages):
    from galaxy_flash.session import OPT_ADB_REBOOT, OPT_BUTTONS, OPT_MAINTENANCE

    backend = StubBackend(6)
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(150)
    for i, option in enumerate([OPT_MAINTENANCE, OPT_ADB_REBOOT, OPT_BUTTONS]):
        button = find_item(window.contentItem(), f"option{i}")
        assert button is not None and in_view(window, button), option
        assert button.property("text") == option
    how = window.findChild(QQuickItem, "maintenanceSteps")
    assert how is not None and how.isVisible()
    text = " ".join(all_text(how))
    assert "Create log" in text and "VOL UP + VOL DOWN" in text
    assert "only from Maintenance mode" in " ".join(all_text(window.contentItem()))
    click(window, "option0")
    assert ("answer", OPT_MAINTENANCE) in backend.calls
    assert messages == []


@pytest.mark.parametrize("variant", ["6-maintenance", "6-refused"])
def test_download_mode_variants_load(load, messages, variant):
    from qml_stub import VARIANTS

    backend = StubBackend(6, **VARIANTS[variant])
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(150)
    assert backend._message in all_text(window.contentItem())
    assert messages == []


# --- review 1 ------------------------------------------------------------------------


def test_download_mode_steps_are_instructions_not_claims(load, messages):
    backend = StubBackend(6)
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(100)
    text = " ".join(all_text(window.findChild(QQuickItem, "maintenanceSteps")))
    assert "The app opens" not in text  # not true after the adb or button way was chosen
    assert "Battery and device care" in text and "Create log" in text
    assert messages == []


@pytest.mark.parametrize("variant,label", [("6", "Back up first"), ("6-refused", "Action needed"),
                                           ("6-maintenance", "Waiting for the phone")])
def test_download_mode_header_fits_the_moment(load, messages, variant, label):
    from qml_stub import VARIANTS

    backend = StubBackend(6, **VARIANTS.get(variant, {}))
    window = load(backend).rootObjects()[0]
    QTest.qWaitForWindowExposed(window)
    QTest.qWait(100)
    shown = all_text(window.findChild(QQuickItem, "step6"))
    assert any(label in t for t in shown), shown
    if label != "Back up first":
        assert not any("Back up first" in t for t in shown)
    assert messages == []
