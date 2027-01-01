from collections import Counter
from pathlib import Path
import shutil

import pytest

from pipeline.fiscal_scope import LAND, TAXES, TOTAL, parse, replay

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "data/archive/fiscal-scope"


def test_replay_all_periods_and_preserves_source_values():
    results = replay(ROOT)
    assert len(results) == 154
    assert Counter((v["scope"], v["supported"]) for v in results.values()) == {
        ("ytd", True): 88,
        ("month", False): 66,
    }
    for (sid, period), ev in results.items():
        assert Path(ev["path"]).is_file()
        if ev["scope"] == "month":
            assert sid != LAND
            assert ev["monthly_supported"]
            assert ev["existing"].get("m", ev["existing"].get("ytd")) == ev["amount"]
            if sid != TOTAL:
                assert ev["existing"].get("m_yoy", ev["existing"].get("ytd_yoy")) == ev["rate"]
    for period in ("2017-03", "2017-06", "2017-09", "2017-11"):
        assert all(results[sid, period]["supported"] for sid in (*TAXES, LAND, TOTAL))


def test_source_scope_is_independent_of_stored_field_name():
    raw = (ARCHIVE / "2016-04.html").read_bytes()
    values = parse(raw, "2016-04")
    assert values["mof-deed-tax"]["scope"] == "month"
    assert (values["mof-deed-tax"]["amount"], values["mof-deed-tax"]["rate"]) == (315, 13.2)
    assert values[LAND]["scope"] == "ytd"
    assert (values[LAND]["amount"], values[LAND]["rate"]) == (9536, 5.8)
    assert parse((ARCHIVE / "2017-11.html").read_bytes(), "2017-11")["mof-deed-tax"]["scope"] == "ytd"


def test_wrong_period_and_changed_capture_fail():
    raw = (ARCHIVE / "2016-04.html").read_bytes()
    with pytest.raises(ValueError):
        parse(raw, "2016-06")


def test_archive_tampering_fails(tmp_path):
    shutil.copytree(ARCHIVE, tmp_path / "data/archive/fiscal-scope")
    shutil.copytree(ROOT / "data/archive/fiscal-history", tmp_path / "data/archive/fiscal-history")
    shutil.copytree(ROOT / "data/series", tmp_path / "data/series")
    path = tmp_path / "data/archive/fiscal-scope/2016-04.html"
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="checksum"):
        replay(tmp_path)


def test_migrated_month_fields_and_conflicting_value(tmp_path):
    import json

    shutil.copytree(ARCHIVE, tmp_path / "data/archive/fiscal-scope")
    shutil.copytree(ROOT / "data/archive/fiscal-history", tmp_path / "data/archive/fiscal-history")
    shutil.copytree(ROOT / "data/series", tmp_path / "data/series")
    path = tmp_path / "data/series/mof-deed-tax.json"
    doc = json.loads(path.read_text())
    row = next(r for r in doc["observations"] if r["period"] == "2016-04")
    assert row["m"] == 315 and row["m_yoy"] == 13.2 and "ytd" not in row
    assert replay(tmp_path)["mof-deed-tax", "2016-04"]["monthly_supported"]
    row["m"] += 1
    path.write_text(json.dumps(doc))
    assert not replay(tmp_path)["mof-deed-tax", "2016-04"]["monthly_supported"]
    assert not replay(tmp_path)[TOTAL, "2016-04"]["monthly_supported"]
