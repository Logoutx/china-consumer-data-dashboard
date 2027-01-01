import hashlib
import json
from pathlib import Path
import shutil

import pytest

from pipeline.audit.loan_history import load_loans

ARCHIVE = Path(__file__).resolve().parents[2] / "data/archive"


def test_real_reports():
    evidence = load_loans(ARCHIVE)
    assert len(evidence) == 137
    row = evidence["pbc-real-estate-loan-balance", "2026-06", "m"]
    assert row["value"] == 507400
    assert row["published"] == "2026-07-28"
    assert "50.74万亿元" in row["locator"]
    assert evidence["pbc-property-development-loan-balance", "2026-09", "m_yoy"]["value"] == -9.1


def test_tampering_and_mismatched_source_rejected(tmp_path):
    shutil.copytree(ARCHIVE / "loans", tmp_path / "loans")
    shutil.copytree(ARCHIVE / "loan-history", tmp_path / "loan-history")
    manifest_path = tmp_path / "loan-history/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    target = tmp_path / next(r["file"] for r in manifest if r["period"] == "2026-06")
    target.write_bytes(target.read_bytes() + b" ")
    with pytest.raises(ValueError, match="hash mismatch"):
        load_loans(tmp_path)
    next(r for r in manifest if r["period"] == "2026-06")["sha256"] = hashlib.sha256(
        target.read_bytes()
    ).hexdigest()
    next(r for r in manifest if r["period"] == "2026-06")["url"] = manifest[2]["url"]
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="source URL mismatch"):
        load_loans(tmp_path)


@pytest.mark.parametrize(
    "old,new,error",
    [
        ("2026年二季度金融机构贷款投向统计报告", "2026年三季度金融机构贷款投向统计报告", "period/title"),
        ("50.74万亿元，同比下降4.9%", "50.74美元，同比下降4.9%", "expected one balance"),
        ("50.74万亿元，同比下降4.9%", "50.74万亿元，同比4.9%", "expected one balance"),
    ],
)
def test_rejects_bad_period_unit_or_unsigned_rate(tmp_path, old, new, error):
    shutil.copytree(ARCHIVE / "loans", tmp_path / "loans")
    shutil.copytree(ARCHIVE / "loan-history", tmp_path / "loan-history")
    manifest_path = tmp_path / "loan-history/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    target = tmp_path / next(r["file"] for r in manifest if r["period"] == "2026-06")
    content = target.read_text()
    assert old in content
    target.write_text(content.replace(old, new))
    next(r for r in manifest if r["period"] == "2026-06")["sha256"] = hashlib.sha256(
        target.read_bytes()
    ).hexdigest()
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match=error):
        load_loans(tmp_path)
