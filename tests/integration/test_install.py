import configparser
import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
INSTALL = REPO / "install.sh"
LAUNCHER = REPO / "bin" / "galaxy-flash"
ICON = REPO / "galaxy_flash" / "assets" / "icon.svg"


def run_install(home: Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "HOME": str(home)}
    env.pop("XDG_DATA_HOME", None)
    return subprocess.run(
        ["bash", str(INSTALL)], env=env, stdin=subprocess.DEVNULL,
        capture_output=True, text=True, timeout=60,
    )


def desktop_entry(home: Path) -> configparser.SectionProxy:
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    parser.optionxform = str  # keys are case-sensitive in .desktop files
    parser.read(home / ".local/share/applications/galaxy-flash.desktop", encoding="utf-8")
    return parser["Desktop Entry"]


def test_launcher_is_executable():
    assert LAUNCHER.is_file()
    assert os.access(LAUNCHER, os.X_OK)


def test_install_links_launcher_and_writes_desktop_file(tmp_path):
    result = run_install(tmp_path)
    assert result.returncode == 0, result.stderr

    link = tmp_path / ".local/bin/galaxy-flash"
    assert link.is_symlink()
    assert link.resolve() == LAUNCHER.resolve()

    entry = desktop_entry(tmp_path)
    assert entry["Type"] == "Application"
    assert entry["Name"]
    assert entry["Exec"] == str(link)
    assert entry["Icon"] == str(ICON)
    assert Path(entry["Icon"]).is_file()
    assert entry["Categories"] == "Utility;"
    assert entry["Terminal"] == "false"


def test_install_is_idempotent(tmp_path):
    assert run_install(tmp_path).returncode == 0
    second = run_install(tmp_path)
    assert second.returncode == 0, second.stderr
    assert (tmp_path / ".local/bin/galaxy-flash").resolve() == LAUNCHER.resolve()
    desktop_entry(tmp_path)


def test_install_never_uses_sudo():
    assert "sudo" not in INSTALL.read_text()


def test_launcher_resolves_repo_through_symlink(tmp_path):
    # Reached through ~/.local/bin/galaxy-flash, it must still put the repo on PYTHONPATH.
    # A stand-in python3 on PATH prints what it was given instead of starting the app.
    fakebin = tmp_path / "fakebin"
    fakebin.mkdir()
    fake = fakebin / "python3"
    fake.write_text('#!/bin/sh\nprintf "%s\\n" "$PYTHONPATH" "$@"\n')
    fake.chmod(0o755)
    link = tmp_path / "galaxy-flash"
    link.symlink_to(LAUNCHER)
    env = {**os.environ, "PATH": f"{fakebin}:{os.environ['PATH']}"}
    env.pop("PYTHONPATH", None)
    out = subprocess.run(
        [str(link), "--extra"], env=env, cwd=tmp_path, stdin=subprocess.DEVNULL,
        capture_output=True, text=True, timeout=30,
    )
    assert out.returncode == 0, out.stderr
    pythonpath, *args = out.stdout.splitlines()
    assert pythonpath.split(":")[0] == str(REPO)
    assert args == ["-m", "galaxy_flash.main", "--extra"]
