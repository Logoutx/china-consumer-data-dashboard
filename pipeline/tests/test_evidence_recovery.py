"""Frozen queue, deliberate scope errors, and publication safeguards."""

from hashlib import sha256
import json
from pathlib import Path
import sqlite3

import pytest

from pipeline import dashboard
from pipeline.audit.national import load_national
from pipeline.audit.recovery import compare, load_evidence
from pipeline.build import _build_series_entry
from datetime import date

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "data/archive"


@pytest.fixture(scope="module")
def evidence():
    return load_evidence(ARCHIVE)


def test_edition_cohort_and_monthly_totals(tmp_path):
    dashboard.build(tmp_path)
    with sqlite3.connect(tmp_path / "edition.sqlite") as db:
        assert dict(db.execute("select status,count(*) from evidence_review group by status")) == {
            "exact": 3081,
            "precision": 4,
            "monthly": 110,
            "absent": 12,
        }
        assert (
            db.execute("select count(*) from evidence_review where verified is null").fetchone()[0] == 12
        )
        assert db.execute("select count(*) from fiscal_monthly").fetchone()[0] == 66
        assert db.execute("select count(indicator) from evidence_review").fetchone()[0] == 2309
        grouped = db.execute("""select period, count(*), sum(derived), count(rate),
                         sum(case when derived then -amount else amount end)
                         from fiscal_monthly group by period""").fetchall()
        assert len(grouped) == 11
        assert all(row[1:] == (6, 1, 5, 0) for row in grouped)
        for path, digest in db.execute("select distinct archive_path,sha256 from evidence_review"):
            assert sha256((ROOT / path).read_bytes()).hexdigest() == digest


def test_fiscal_scope_and_latest_anchor():
    entry = next(
        s for s in dashboard.read(ROOT / "data/catalog.json")["series"] if s["id"] == "mof-deed-tax"
    )
    doc = dashboard.read(ROOT / entry["file"])
    section = _build_series_entry(entry, doc, {}, date(2027, 1, 1))
    assert section["headline"]["caliber"] == "ytd"
    assert section["latest"]["period"] == doc["observations"][-1]["period"]
    old = next(r for r in doc["observations"] if r["period"] == "2016-04")
    assert old["m"] == 315 and "ytd" not in old


def test_monthly_not_cumulative_and_loan_growth_gap(evidence):
    assert ("mof-deed-tax", "2016-04", "ytd") not in evidence
    assert evidence["mof-land-transfer-revenue", "2016-04", "ytd"]["value"] == 9536
    assert evidence["pbc-property-development-loan-balance", "2022-03", "m"]["value"] == 125600
    assert ("pbc-property-development-loan-balance", "2022-03", "m_yoy") not in evidence
    assert evidence["pbc-mortgage-balance", "2021-12", "m"]["value"] == 383200


def test_challenge_wrong_id_precision_and_span(evidence):
    key = ("nbs-cpi-food-yoy", "2016-01", "m")
    assert (
        compare(key, dict(m=103.6, src="dg:42c2d9b5d1b749c4b68c2cbd2e3d4a42"), evidence[key])
        == "conflict"
    )
    key = ("nbs-retail-total", "2013-10", "ytd")
    assert compare(key, dict(ytd=190308), evidence[key]) == "precision"
    for obs in [dict(ytd=190308.1), dict(ytd=190308, span=2), dict(ytd=190309)]:
        assert compare(key, obs, evidence[key]) == "conflict"
    assert evidence["nbs-industrial-va", "2026-02", "m"]["value"] is None
    assert evidence["nbs-industrial-va", "2026-02", "ytd"]["value"] == 6.3


@pytest.mark.parametrize("mutation", ["wrong_region", "wrong_date", "wrong_unit", "damaged_file"])
def test_national_challenge(tmp_path, mutation):
    sources = json.loads((ARCHIVE / "national-sources.json").read_text())
    files = {
        k: v
        for k, v in sources.items()
        if k.startswith(("retail-dg/indicators_d0cb", "retail-dg/values_1142"))
    }
    (tmp_path / "retail-dg").mkdir()
    for name in files:
        raw = (ARCHIVE / name).read_bytes()
        if "/values_" in name:
            v = json.loads(raw)
            row = v["response"]["data"][0]
            if mutation == "wrong_region":
                row["code"] = "110000000000"
            if mutation == "wrong_date":
                row["dt"] = "210001MM"
            if mutation == "wrong_unit":
                row["unit"] = "元"
            raw = json.dumps(v).encode()
            if mutation != "damaged_file":
                files[name] = sha256(raw).hexdigest()
        (tmp_path / name).write_bytes(raw)
    (tmp_path / "national-sources.json").write_text(json.dumps(files))
    with pytest.raises(ValueError):
        load_national(tmp_path)


def test_cumulative_tax_screening_survives_monthly_history(tmp_path):
    from pipeline.tests._validate_helpers import make_context, make_batch, touch
    from pipeline.validate.checks.statistics import _seasonal_z_for_period
    from pipeline.validate.checks.structural import check_unit_magnitude

    sid = "mof-real-estate-tax-total"
    doc = dashboard.read(ROOT / f"data/series/{sid}.json")
    period = "2026-11"
    score = _seasonal_z_for_period(doc, period, shock_periods=set())
    assert score[1] == "cohort_log_change"
    assert score == _seasonal_z_for_period(dict(doc, calibers=["ytd"]), period, shock_periods=set())
    row = next(r for r in doc["observations"] if r["period"] == period)
    row["ytd"] *= 100
    ctx = make_context(
        tmp_path, staged_overrides={sid: doc}, batch=make_batch([touch(sid, period, ytd=row["ytd"])])
    )
    result = check_unit_magnitude(ctx)
    assert result.status == "block" and result.findings[0].measure == "ytd"


def test_cpi_mismatch_identifies_the_rate():
    from pipeline.audit.dg_archive import load_dg_archive, verify_observation

    result = verify_observation(
        load_dg_archive(ARCHIVE / "dg"),
        {"id": "nbs-cpi-food-yoy"},
        None,
        dict(period="2016-01", m=103.6, m_yoy=-3.6),
        check_id="challenge",
    )
    assert (result.status, result.field, result.expected, result.observed) == (
        "block",
        "m_yoy",
        3.6,
        -3.6,
    )
