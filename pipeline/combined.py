"""Load the original NBS January–February retail releases from the local archive.

Run `python -m pipeline.combined --apply` after archiving an official release
as YYYY-MM-DD_jan-feb.html and recording its period, date and URL in sources.json.
The default run checks and counts the proposed additions without writing.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date
import json
from pathlib import Path
import re

from lxml import html

from pipeline.normalize import dump_series, load_field_map
from pipeline.parsers._util import node_text, strip_row_label

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = Path("data/archive/retail-combined")
PERIOD_TITLE = r"年1[-—－–]2月份(?:社会消费品零售总额|消费品市场情况)"
COMBINED_HEADER = re.compile(r"1[-—－–]2月")
GROWTH_TITLE = re.compile(r"社会消费品零售总额(增长|下降)(\d+(?:\.\d+)?)%")
NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
ALIASES = {
    "商品零售": "商品零售额",
    "限额以上单位商品零售": "限额以上单位商品零售额",
    "限额以上企业（单位）消费品零售额": "限额以上单位消费品零售额",
    "限额以上企业（单位）商品零售额": "限额以上单位商品零售额",
    "限额以上企业（单位）商品零售": "限额以上单位商品零售额",
    "限额以上企业（单位）餐饮收入": "限额以上单位餐饮收入",
    "服装鞋帽、针纺织品": "服装、鞋帽、针纺织品类",
    "服装鞋帽、针纺织品类": "服装、鞋帽、针纺织品类",
}
REQUIRED_LABELS = {"社会消费品零售总额", "城镇", "乡村", "餐饮收入", "商品零售额"}


def _retail_table(doc):
    for table in doc.xpath("//table"):
        rows = [[node_text(cell) for cell in row.xpath("./td|./th")] for row in table.xpath(".//tr")]
        for index, cells in enumerate(rows[:-1]):
            if not any(COMBINED_HEADER.fullmatch(cell) for cell in cells):
                continue
            header = rows[index + 1]
            if len(header) >= 2 and "绝对量" in header[-2] and "同比" in header[-1]:
                return rows[index + 2:]
    raise ValueError("missing a January–February retail table with amount and YoY columns")


def parse_release(html_text: str, period: str, field_map: dict[str, str]) -> dict:
    """Read the two published measures for each recognized retail series."""
    if not re.fullmatch(r"\d{4}-02", period):
        raise ValueError(f"January–February period must be YYYY-02: {period}")
    doc = html.fromstring(html_text)
    headings = [node_text(node) for node in doc.xpath("//title|//h1|//h2")]
    pattern = re.compile(period[:4] + PERIOD_TITLE)
    title = next((heading for heading in headings if pattern.search(heading)), None)
    if title is None:
        raise ValueError(f"{period}: retail release title does not match period")

    values = {}
    seen = set()
    for cells in _retail_table(doc):
        if len(cells) != 3:
            continue
        label, amount, yoy = cells
        label = strip_row_label(label)
        label = ALIASES.get(label, label)
        if label not in field_map and label + "类" in field_map:
            label += "类"
        series_id = field_map.get(label)
        if series_id is None or series_id.startswith("nbs-retail-online-"):
            continue
        if label in seen:
            raise ValueError(f"{period}: duplicate retail row {label}")
        if NUMBER.fullmatch(amount) is None or NUMBER.fullmatch(yoy) is None:
            raise ValueError(f"{period}: invalid value for {label}: {amount!r}, {yoy!r}")
        values[series_id] = (float(amount), float(yoy))
        seen.add(label)

    if missing := REQUIRED_LABELS - seen:
        raise ValueError(f"{period}: missing retail rows {sorted(missing)}")
    if match := GROWTH_TITLE.search(title):
        direction, yoy = match.groups()
        title_yoy = float(yoy) * (-1 if direction == "下降" else 1)
        if title_yoy != values[field_map["社会消费品零售总额"]][1]:
            raise ValueError(f"{period}: headline YoY differs from the table")
    return values


def import_releases(root: Path, *, apply: bool = False) -> int:
    """Backfill missing observations. Retain any existing chosen release vintage."""
    archive = root / SOURCE_DIR
    series_dir = root / "data/series"
    field_map = load_field_map()["nbs-retail"]
    new_by_series = defaultdict(list)
    sources = json.loads((archive / "sources.json").read_text(encoding="utf-8"))
    for period, source in sorted(sources.items()):
        published = date.fromisoformat(source["published_on"])
        if published.year != int(period[:4]) or published.month != 3:
            raise ValueError(f"{period}: unexpected release date {published}")
        release_id = f"rel:{published:%Y%m%d}"
        suffix = "_table" if source.get("archive_format") == "table_excerpt" else ""
        page = archive / f"{published}_jan-feb{suffix}.html"
        for series_id, (value, yoy) in parse_release(page.read_text(encoding="utf-8"), period, field_map).items():
            new_by_series[series_id].append({
                "period": period,
                "span": 2,
                "flags": ["jan_feb"],
                "m": value,
                "m_yoy": yoy,
                "ytd": value,
                "ytd_yoy": yoy,
                "src": release_id,
            })

    pending = {}
    count = 0
    for series_id, updates in new_by_series.items():
        path = series_dir / f"{series_id}.json"
        series = json.loads(path.read_text(encoding="utf-8"))
        observations = series["observations"]
        by_period = {obs["period"]: obs for obs in observations}
        additions = []
        for obs in updates:
            period = obs["period"]
            jan = period[:4] + "-01"
            existing = by_period.get(period)
            if jan in by_period or (existing is not None and existing.get("span", 1) != 2):
                raise ValueError(f"{series_id}: combined release overlaps existing monthly data in {period}")
            if existing is None:
                additions.append(obs)
        if additions:
            series["observations"] = sorted(observations + additions, key=lambda obs: obs["period"])
            pending[path] = dump_series(series)
            count += len(additions)

    if apply:
        for path, content in pending.items():
            path.write_text(content, encoding="utf-8")
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write missing observations to the series files")
    args = parser.parse_args()
    count = import_releases(ROOT, apply=args.apply)
    print(f"{'Added' if args.apply else 'Would add'} {count} observations")


if __name__ == "__main__":
    main()
