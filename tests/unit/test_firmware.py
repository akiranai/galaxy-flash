import hashlib
import io
import tarfile
from pathlib import Path

import pytest

from galaxy_flash.firmware import (
    ChecksumError,
    FirmwareError,
    compare_builds,
    csc_family_from_config,
    csc_family_from_home_csc,
    find_parts,
    firmware_findings,
    parse_build,
    short_model,
    space_needed,
    verify_tar_md5,
)

M = "S998B"


def b(text):
    return parse_build(text, M)


def test_short_model():
    assert short_model("SM-S998B") == "S998B"
    assert short_model("SM-X710") == "X710"


def test_parse_build_and_rev():
    assert parse_build(" s998bxxu5dzdp ", "S998B").bootloader_rev == 5
    assert parse_build("S998BXXS6EZK1", "S998B").bootloader_rev == 6
    assert parse_build("S998BXXUAAAA1", "S998B").bootloader_rev == 10
    assert b("S998BXXU5DZDP").iteration == "DZDP"


def test_parse_build_rejects_other_model():
    with pytest.raises(FirmwareError):
        parse_build("S921BXXU5DZDP", "S998B")


def test_compare_builds():
    assert compare_builds(b("S998BXXU5DZDP"), b("S998BXXS6EZK1")) == -1
    assert compare_builds(b("S998BXXU5DZDP"), b("S998BXXU5DZDQ")) == -1
    assert compare_builds(b("S998BXXU5EAA1"), b("S998BXXU5DZZ9")) == 1
    assert compare_builds(b("S998BXXU5DZDP"), b("S998BXXU5DZDP")) == 0


def test_csc_family():
    assert csc_family_from_config("SAOMC_SM-S998B_OXE_DBT_16_0072") == "OXE"
    assert csc_family_from_home_csc("HOME_CSC_OXE_S998BOXE6EZK1_CL1_user.tar.md5") == "OXE"


def touch_set(folder: Path, cp=True, home=True, extra_ap=False):
    folder.mkdir(parents=True, exist_ok=True)
    names = [
        "BL_S998BXXS6EZK1_CL1_user.tar.md5",
        "AP_S998BXXS6EZK1_CL1_user.tar.md5",
        "CSC_OXE_S998BOXE6EZK1_CL1_user.tar.md5",
    ]
    if cp:
        names.append("CP_S998BXXS6EZK1_CL1_user.tar.md5")
    if home:
        names.append("HOME_CSC_OXE_S998BOXE6EZK1_CL1_user.tar.md5")
    if extra_ap:
        names.append("AP_S998BXXS6EZK2_CL1_user.tar.md5")
    for n in names:
        (folder / n).write_bytes(b"x")


def test_find_parts_phone(tmp_path):
    touch_set(tmp_path / "sub")
    p = find_parts(tmp_path)
    assert p.cp is not None
    assert p.home_csc.name.startswith("HOME_CSC_")
    assert p.build_text == "S998BXXS6EZK1"


def test_find_parts_tablet_without_cp(tmp_path):
    touch_set(tmp_path, cp=False)
    assert find_parts(tmp_path).cp is None


def test_find_parts_missing_home_csc(tmp_path):
    touch_set(tmp_path, home=False)
    with pytest.raises(FirmwareError, match="HOME_CSC"):
        find_parts(tmp_path)


def test_find_parts_two_ap(tmp_path):
    touch_set(tmp_path, extra_ap=True)
    with pytest.raises(FirmwareError, match="AP_"):
        find_parts(tmp_path)


def make_tar_md5(path: Path, payload=b"hello world" * 1000, trailer=True):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        info = tarfile.TarInfo("a.bin")
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))
    data = buf.getvalue()
    if trailer:
        data += f"{hashlib.md5(data).hexdigest()}  {path.name}\n".encode()
    path.write_bytes(data)
    return data


def test_verify_tar_md5_ok(tmp_path):
    p = tmp_path / "AP_x.tar.md5"
    make_tar_md5(p)
    verify_tar_md5(p)


def test_verify_tar_md5_corrupt(tmp_path):
    p = tmp_path / "AP_x.tar.md5"
    data = bytearray(make_tar_md5(p))
    data[600] ^= 0xFF
    p.write_bytes(bytes(data))
    with pytest.raises(ChecksumError):
        verify_tar_md5(p)


def test_verify_tar_md5_no_trailer(tmp_path):
    p = tmp_path / "AP_x.tar.md5"
    make_tar_md5(p, trailer=False)
    with pytest.raises(ChecksumError):
        verify_tar_md5(p)


def test_verify_reports_progress(tmp_path):
    p = tmp_path / "AP_x.tar.md5"
    make_tar_md5(p)
    calls = []
    verify_tar_md5(p, lambda done, total: calls.append((done, total)))
    assert calls
    assert calls[-1][0] == calls[-1][1]


def test_space_needed():
    assert space_needed(10) == 20 + 1024**3


def levels(findings):
    return {f.key: f.level for f in findings}


def run(fw="S998BXXS6EZK1", phone="S998BXXU5DZDP", boot=None, pf="OXE", ff="OXE", latest=None):
    return firmware_findings(
        short_model=M,
        phone_build=b(phone),
        phone_bootloader=b(boot or phone),
        phone_family=pf,
        fw_build=b(fw),
        fw_family=ff,
        latest=b(latest) if latest else None,
    )


def test_findings_model():
    f = firmware_findings(
        short_model=M,
        phone_build=b("S998BXXU5DZDP"),
        phone_bootloader=b("S998BXXU5DZDP"),
        phone_family="OXE",
        fw_build=b("S998BXXS6EZK1"),
        fw_family="OXE",
        latest=None,
    )
    assert levels(f)["model"] == "ok"
    # other model build: construct directly
    from galaxy_flash.firmware import Build
    other = Build("S921BXXS6EZK1", "S921B")
    f = firmware_findings(
        short_model=M, phone_build=b("S998BXXU5DZDP"), phone_bootloader=b("S998BXXU5DZDP"),
        phone_family="OXE", fw_build=other, fw_family="OXE", latest=None,
    )
    assert levels(f)["model"] == "block"


def test_findings_bootloader():
    f = run(fw="S998BXXU5EZK1", phone="S998BXXS6DZDP")
    assert levels(f)["bootloader"] == "block"


def test_findings_bootloader_uses_phone_bootloader():
    f = run(fw="S998BXXS6EZK1", phone="S998BXXU5DZDP", boot="S998BXXS7DZDP")
    assert levels(f)["bootloader"] == "block"


def test_findings_older():
    f = run(fw="S998BXXU5DZDA", phone="S998BXXU5DZDP")
    assert levels(f)["older"] == "block"


def test_findings_family():
    assert levels(run(ff="XSA"))["family"] == "block"


def test_findings_same():
    f = run(fw="S998BXXU5DZDP", phone="S998BXXU5DZDP")
    assert levels(f)["same"] == "warn"


def test_findings_not_latest():
    f = run(latest="S998BXXS6EZK9")
    assert levels(f)["not_latest"] == "warn"


def test_findings_good_update():
    f = run(latest="S998BXXS6EZK1")
    assert f and all(x.level == "ok" for x in f)


def test_findings_family_unknown_warns():
    f = levels(run(pf=None))
    assert f["family_unknown"] == "warn"
    assert "family" not in f
