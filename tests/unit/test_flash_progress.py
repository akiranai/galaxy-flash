"""The odin4 output parser, against the real output of the first update."""
from pathlib import Path

from galaxy_flash.flash_progress import STAGES, FlashProgress, parse_line
from galaxy_flash.odin import split_lines

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "odin4-real.log"


def fixture_lines() -> list[str]:
    lines, rest, _ = split_lines(FIXTURE.read_bytes(), False)
    return [raw.decode() for raw in lines] + ([rest.decode()] if rest else [])


def replay(lines):
    state = FlashProgress()
    seen = [state]
    for line in lines:
        state = parse_line(state, line)
        seen.append(state)
    return seen


def test_fixture_ends_at_100_and_done():
    final = replay(fixture_lines())[-1]
    assert final.percent == 100
    assert final.stage == "done"
    assert final.images == 42
    assert final.image == "optics.img.lz4"


def test_fixture_stages_in_order():
    stages = []
    for s in replay(fixture_lines()):
        if not stages or stages[-1] != s.stage:
            stages.append(s.stage)
    assert stages == ["starting", "checking", "connecting", "partitions", "writing", "finishing", "done"]
    assert tuple(stages) == STAGES


def test_percent_is_monotonic_and_only_from_odin():
    seen = replay(fixture_lines())
    percents = [s.percent for s in seen]
    assert percents == sorted(percents)
    assert percents[0] == 0
    # nothing moves before odin4 writes: checking and connecting stay at 0
    assert all(s.percent == 0 for s in seen if s.stage in ("starting", "checking", "connecting", "partitions"))


def test_percent_never_goes_back():
    s = parse_line(FlashProgress(stage="writing"), "(40%)")
    s = parse_line(s, "(12%)")
    assert s.percent == 40


def test_stage_never_goes_back():
    s = parse_line(FlashProgress(), "Upload Binaries")
    s = parse_line(s, "Setup Connection")
    assert s.stage == "writing"


def test_image_names_counted_once_and_only_while_writing():
    s = parse_line(FlashProgress(), "meta-data/download-list.txt")  # checking files: not an image
    assert s.images == 0 and s.image == ""
    s = parse_line(s, "Upload Binaries")
    s = parse_line(s, "boot.img.lz4")
    s = parse_line(s, "boot.img.lz4")
    s = parse_line(s, "(3%)dtbo.img.lz4")  # a percent glued to a name (no \r in between)
    assert s.images == 2 and s.image == "dtbo.img.lz4" and s.percent == 3


def test_noise_is_ignored():
    s = FlashProgress(stage="writing", percent=7, image="a.img", images=1)
    for line in ("", "   ", "/dev/bus/usb/006/018", "Reboot into normal mode", "\x00� garbage here"):
        assert parse_line(s, line) == s


def test_label_names_the_stage_and_image():
    s = FlashProgress(stage="writing", percent=50, image="super.img.lz4", images=37)
    assert s.label == "Writing · super.img.lz4"
    assert FlashProgress(stage="connecting").label == "Connecting to the phone"
    assert FlashProgress().label == "Starting odin4"


def test_reaching_100_is_finishing_until_close():
    s = parse_line(FlashProgress(stage="writing"), "(100%)")
    assert s.stage == "finishing" and s.percent == 100
    assert parse_line(s, "Close Connection").stage == "done"


def test_odd_percent_values_are_clamped():
    assert parse_line(FlashProgress(stage="writing"), "(250%)").percent == 100


# --- review 1 ------------------------------------------------------------------------


def test_close_connection_before_100_is_not_done():
    seen = replay(["Upload Binaries", "super.img.lz4", "(45%)", "Close Connection"])
    assert seen[-1].stage == "writing" and seen[-1].percent == 45


def test_fail_line_is_failed_and_stays_failed():
    s = replay(["Upload Binaries", "super.img.lz4", "(45%)",
                "FAIL! Complete(Write) operation failed", "Close Connection", "(100%)"])[-1]
    assert s.stage == "failed" and s.stage_text == "Stopped"
    assert parse_line(FlashProgress(stage="writing"), "Fail request receive").stage == "failed"


def test_failed_marks_any_state():
    s = FlashProgress(stage="writing", percent=45, image="super.img.lz4", images=37).failed()
    assert s.stage == "failed" and s.percent == 45 and s.label == "Stopped · super.img.lz4"
    assert FlashProgress(stage="done", percent=100).failed().stage == "failed"


def test_only_firmware_image_names_count():
    s = parse_line(FlashProgress(), "Upload Binaries")
    for junk in ("version.txt", "foo.bar", "x.lz4x", "123.456"):
        s = parse_line(s, junk)
    assert s.images == 0 and s.image == ""
    for name in ("abl.elf.lz4", "super.img", "modem.bin", "tz.mbn", "xbl_s.melf", "quest.fv", "a.elf"):
        s = parse_line(s, name)
    assert s.images == 7


def test_written_leaves_out_the_image_in_progress():
    s = replay(["Upload Binaries", "abl.elf.lz4", "boot.img.lz4"])[-1]
    assert s.images == 2 and s.written == 1
    assert replay(fixture_lines())[-1].written == 42
    assert FlashProgress(stage="writing").written == 0
