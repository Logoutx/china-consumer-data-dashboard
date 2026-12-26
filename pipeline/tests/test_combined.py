import json
import shutil

import pytest

from pipeline.combined import ROOT, SOURCE_DIR, import_releases, parse_release
from pipeline.normalize import load_field_map


@pytest.mark.parametrize(
    ("period", "release", "expected"),
    [
        ("2012-02", "2012-03-09_jan-feb_table", {"nbs-retail-total": (33669, 14.7), "nbs-retail-above-quota-catering": (1184, 14)}),
        ("2016-02", "2016-03-12_jan-feb", {"nbs-retail-total": (52910, 10.2), "nbs-retail-cat-garments": (2451, 8.4)}),
        ("2020-02", "2020-03-16_jan-feb", {"nbs-retail-total": (52130, -20.5), "nbs-retail-ex-auto": (48476, -18.9)}),
        ("2024-02", "2024-03-18_jan-feb", {"nbs-retail-auto": (7112, 8.7), "nbs-retail-above-quota-goods": (27545, 6.2)}),
        ("2026-02", "2026-03-16_jan-feb", {"nbs-retail-total": (86079, 2.8), "nbs-retail-cat-sports-entertainment": (265, 4.1)}),
    ],
)
def test_parse_retail_releases(period, release, expected):
    text = (ROOT / SOURCE_DIR / f"{release}.html").read_text(encoding="utf-8")
    rows = parse_release(text, period, load_field_map()["nbs-retail"])
    for series, values in expected.items():
        assert rows[series] == values
    assert "nbs-retail-online-goods" not in rows


def test_parser_rejects_wrong_year_and_monthly_release():
    fields = load_field_map()["nbs-retail"]
    combined = (ROOT / SOURCE_DIR / "2026-03-16_jan-feb.html").read_text(encoding="utf-8")
    monthly = (ROOT / "pipeline/fixtures/raw/nbs_activity/2026-05_retail.html").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="title does not match period"):
        parse_release(combined, "2025-02", fields)
    with pytest.raises(ValueError, match="title does not match period"):
        parse_release(monthly, "2026-02", fields)


def test_import_is_idempotent_and_guards_against_period_overlap(tmp_path):
    archive = tmp_path / SOURCE_DIR
    archive.mkdir(parents=True)
    source_dir = ROOT / SOURCE_DIR
    filename = "2026-03-16_jan-feb.html"
    shutil.copyfile(source_dir / filename, archive / filename)
    source = json.loads((source_dir / "sources.json").read_text(encoding="utf-8"))
    (archive / "sources.json").write_text(json.dumps({"2026-02": source["2026-02"]}), encoding="utf-8")
    series_dir = tmp_path / "data/series"
    series_dir.mkdir()
    for path in (ROOT / "data/series").glob("nbs-retail-*.json"):
        (series_dir / path.name).write_text('{"observations": []}', encoding="utf-8")
    total_path = series_dir / "nbs-retail-total.json"

    assert import_releases(tmp_path) == 25
    assert json.loads(total_path.read_text())["observations"] == []
    assert import_releases(tmp_path, apply=True) == 25
    assert json.loads(total_path.read_text())["observations"] == [
        {
            "period": "2026-02", "span": 2, "flags": ["jan_feb"],
            "m": 86079, "m_yoy": 2.8, "ytd": 86079, "ytd_yoy": 2.8, "src": "rel:20260316",
        }
    ]
    assert import_releases(tmp_path, apply=True) == 0

    total_path.write_text('{"observations": [{"period": "2026-01", "m": 1}]}', encoding="utf-8")
    with pytest.raises(ValueError, match="overlaps existing monthly data"):
        import_releases(tmp_path, apply=True)
