"""SignalGuard: handlers swapped and restored, in-process (no signal is sent here)."""
import signal
import threading

from galaxy_flash.guard import SignalGuard


def test_hold_and_release_restore_handlers():
    before = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    g = SignalGuard()
    assert g.hold() and g.held
    for s in before:
        assert signal.getsignal(s) == g._caught
    g._caught(signal.SIGHUP, None)
    g._caught(signal.SIGTERM, None)
    assert g.release() == [signal.SIGTERM]  # SIGHUP is ignored, not deferred
    assert not g.held
    assert {s: signal.getsignal(s) for s in before} == before


def test_hold_off_the_main_thread_does_nothing():
    g = SignalGuard()
    result = []
    t = threading.Thread(target=lambda: result.append(g.hold()))
    t.start()
    t.join()
    assert result == [False] and not g.held
    assert g.release() == []
