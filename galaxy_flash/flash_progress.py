"""Read odin4's output into a progress state for the flash screen. Pure: no I/O, no Qt.

odin4 prints (one item per line, lines split at \\n and \\r, see ``odin.split_lines``):
``Check file : <path>`` for each part, ``Setup Connection`` / ``initializeConnection``,
``Receive PIT Info`` / ``success getpit``, ``Upload Binaries``, then the name of each image it
writes interleaved with the overall ``(N%)``, and ``Close Connection`` at the end. A percent can
share a line with a name when no \\r separates them. Anything else is ignored.

"done" needs 100 %: odin4 also closes the connection after a failure. A line starting with
``FAIL`` / ``Fail`` is "failed", which no later line undoes; the backend also marks a flash
"failed" when its outcome is not done (``FlashProgress.failed``).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

STAGES = ("starting", "checking", "connecting", "partitions", "writing", "finishing", "done")
STAGE_TEXT = {
    "starting": "Starting odin4",
    "checking": "Checking the files",
    "connecting": "Connecting to the phone",
    "partitions": "Reading the partition table",
    "writing": "Writing",
    "finishing": "Finishing",
    "done": "Done",
    "failed": "Stopped",
}
_PERCENT = re.compile(r"\((\d{1,3})%\)")
# one firmware image name (no path, no spaces), e.g. super.img.lz4, xbl_s.melf.lz4, quest.fv.lz4
_IMAGE = re.compile(r"^[A-Za-z0-9][\w.+-]*\.(?:lz4|img|bin|mbn|elf|melf|fv)$")
_MARKERS = (
    ("Check file", "checking"),
    ("Setup Connection", "connecting"),
    ("initializeConnection", "connecting"),
    ("Receive PIT Info", "partitions"),
    ("success getpit", "partitions"),
    ("Upload Binaries", "writing"),
    ("Close Connection", "done"),  # only at 100 %: see _advance
)


@dataclass(frozen=True)
class FlashProgress:
    stage: str = "starting"
    percent: int = 0  # odin4's overall percent, never goes back
    image: str = ""  # the image odin4 is writing now
    images: int = 0  # images started so far
    _names: frozenset[str] = frozenset()

    @property
    def stage_text(self) -> str:
        return STAGE_TEXT[self.stage]

    @property
    def label(self) -> str:
        if self.stage in ("writing", "failed") and self.image:
            return f"{self.stage_text} · {self.image}"
        return self.stage_text

    @property
    def written(self) -> int:
        """Images odin4 has finished: the one it is on counts once it moved on, or at the end."""
        return self.images if self.stage in ("finishing", "done") else max(0, self.images - 1)

    def failed(self) -> FlashProgress:
        return replace(self, stage="failed")

    def finished(self) -> FlashProgress:
        return replace(self, stage="done", percent=100)


def _advance(state: FlashProgress, stage: str) -> FlashProgress:
    if state.stage == "failed" or (stage == "done" and state.percent < 100):
        return state
    if STAGES.index(stage) > STAGES.index(state.stage):
        return replace(state, stage=stage)
    return state


def parse_line(state: FlashProgress, line: str) -> FlashProgress:
    """The state after one line of odin4 output."""
    found = _PERCENT.findall(line)
    if found:
        percent = max(state.percent, min(100, max(int(n) for n in found)))
        state = replace(state, percent=percent)
        if percent >= 100:
            state = _advance(state, "finishing")
        line = _PERCENT.sub("", line)
    text = line.strip()
    if not text:
        return state
    if text.startswith(("FAIL", "Fail")):
        return state.failed()
    for marker, stage in _MARKERS:
        if text.startswith(marker):
            return _advance(state, stage)
    if state.stage == "writing" and _IMAGE.match(text):
        if text in state._names:
            return replace(state, image=text)
        return replace(state, image=text, images=state.images + 1, _names=state._names | {text})
    return state
