"""Independent, read-only replay of 2016–17 fiscal reporting scopes.

Returns evidence keyed by (series_id, period); no series data are modified.
"""

from __future__ import annotations

import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urljoin

from pipeline.fiscal import FIELDS

TOTAL = "mof-real-estate-tax-total"
LAND = "mof-land-transfer-revenue"
TAXES = tuple(k for k in FIELDS if k != LAND)


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.title = []
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        self.parts.append(data)
        if self.in_title:
            self.title.append(data)


def checked(path, digest):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"checksum mismatch: {path}")
    return raw


def parse(raw, period):
    year, month = map(int, period.split("-"))
    html = raw.decode("utf-8")
    p = Text()
    p.feed(html)
    title = "".join("".join(p.title).split())
    valid = {f"{year}年{month}月财政收支情况", f"{year}年1-{month}月财政收支情况"}
    if month == 3:
        valid.add(f"{year}年一季度财政收支情况")
    if month == 6:
        valid.add(f"{year}年上半年财政收支情况")
    if month == 9:
        valid.add(f"{year}年前三季度财政收支情况")
    if month == 12:
        valid.add(f"{year}年财政收支情况")
    if title not in valid:
        raise ValueError(f"{period}: unexpected title {title}")
    pub = re.search(r'<meta\s+name=["\']PubDate["\']\s+content=["\'](\d{4}-\d\d-\d\d)', html, re.I)
    if not pub or not 0 <= ((int(pub[1][:4]) - year) * 12 + int(pub[1][5:7]) - month) <= 3:
        raise ValueError(f"{period}: invalid publication date")
    text = "".join("".join(p.parts).split()).replace("—", "-").replace("－", "-")
    try:
        revenue = text.split("一般公共预算收入情况", 1)[1].split("一般公共预算支出情况", 1)[0]
        before, taxes = re.split(r"主要(?:收入项目)?情况如下[：:]?", revenue, maxsplit=1)
        land = re.search(r"政府性基金(?:预算)?收入情况(.*?)政府性基金(?:预算)?支出情况", text).group(1)
    except (IndexError, AttributeError):
        raise ValueError(f"{period}: missing fiscal section")
    # Identify the last explicit national-revenue period before the tax list;
    # an unqualified tax list inherits this scope. Explicit list headings win.
    periods = list(re.finditer(r"(1-\d+月(?:累计)?|\d+月份?|本月)[，,。]?全国一般公共预算收入", before))
    heading = re.search(r"(1-\d+月|\d+月份?|本月)$", before)
    marker = heading.group(1) if heading else (periods[-1].group(1) if periods else "")
    tax_scope = (
        "ytd"
        if marker.startswith(f"1-{month}月")
        else "month"
        if marker in (f"{month}月", f"{month}月份", "本月")
        else "unknown"
    )
    land_scope = "ytd" if re.search(rf"1-{month}月(?:累计)?[，,。]?全国政府性基金", land) else "unknown"
    result = {}
    for sid, label in FIELDS.items():
        region = land if sid == LAND else taxes
        scope = land_scope if sid == LAND else tax_scope
        pattern = (
            re.escape(label)
            + r"([\d,，]+(?:\.\d+)?)亿元[，,](?:(?:同比|比上年|比去年同期)(增长|下降)(\d+(?:\.\d+)?)%|与去年同期持平)"
        )
        matches = list(re.finditer(pattern, region))
        values = {
            (
                float(m[1].replace(",", "").replace("，", "")),
                0.0 if not m[2] else float(m[3]) * (-1 if m[2] == "下降" else 1),
            )
            for m in matches
        }
        if len(values) == 1:
            amount, rate = next(iter(values))
            clause = matches[0].group(0)
        else:
            amount = rate = None
            clause = None
        result[sid] = {
            "scope": scope,
            "amount": amount,
            "rate": rate,
            "clause": clause,
            "scope_marker": marker if sid != LAND else f"1-{month}月累计",
            "published_at": pub[1],
        }
    return result


def replay(root):
    root = Path(root).resolve()
    archive = root / "data/archive/fiscal-scope"
    manifest = json.loads((archive / "manifest.json").read_text())
    indexes = {}
    for item in manifest["indexes"]:
        if (
            not re.fullmatch(r"https://gks\.mof\.gov\.cn/tongjishuju/index_\d+\.htm", item["url"])
            or Path(item["file"]).name != item["file"]
        ):
            raise ValueError("invalid index")
        indexes[item["file"]] = (
            item["url"],
            checked(archive / item["file"], item["sha256"]).decode("utf-8"),
        )
    series = {
        sid: {
            r["period"]: r
            for r in json.loads((root / f"data/series/{sid}.json").read_text())["observations"]
        }
        for sid in (*FIELDS, TOTAL)
    }
    result = {}
    seen = set()
    for item in manifest["releases"]:
        period = item["period"]
        url = item["url"]
        if (
            period in seen
            or not re.fullmatch(r"201[67]-(?:0[2-9]|1[0-2])", period)
            or item["file"] not in (period + ".html", "../fiscal-history/" + period + ".html")
        ):
            raise ValueError("invalid or duplicate release")
        seen.add(period)
        if not re.fullmatch(r"https://gks\.mof\.gov\.cn/tongjishuju/\d{6}/t\d{8}_\d+\.htm", url):
            raise ValueError("invalid release URL")
        index_url, index = indexes[item["index_file"]]
        if item["index_url"] != index_url:
            raise ValueError("index mismatch")
        links = re.findall(
            r'<a\s+href="([^"]+)"[^>]*title="([^"]+)"[^>]*>[^<]*</a><span>(\d{4}-\d\d-\d\d)</span>', index
        )
        links = [(title, date) for href, title, date in links if urljoin(index_url, href) == url]
        if len(links) != 1:
            raise ValueError(f"{period}: missing or duplicate index link")
        raw = checked(archive / item["file"], item["sha256"])
        values = parse(raw, period)
        if (
            links[0][0] not in raw.decode("utf-8")
            or links[0][1] != next(iter(values.values()))["published_at"]
        ):
            raise ValueError(f"{period}: index date mismatch")
        for sid, ev in values.items():
            row = series[sid].get(period)
            ev.update(
                url=url,
                sha256=item["sha256"],
                index_url=index_url,
                path=str((archive / item["file"]).resolve()),
            )
            ev["supported"] = bool(
                row
                and ev["scope"] == "ytd"
                and ev["amount"] is not None
                and row.get("ytd") == ev["amount"]
                and row.get("ytd_yoy") == ev["rate"]
            )
            ev["monthly_supported"] = bool(
                row
                and ev["scope"] == "month"
                and ev["amount"] is not None
                and row.get("m", row.get("ytd")) == ev["amount"]
                and row.get("m_yoy", row.get("ytd_yoy")) == ev["rate"]
            )
            ev["existing"] = row
            result[sid, period] = ev
        parts = [result[k, period] for k in TAXES]
        row = series[TOTAL].get(period)
        result[TOTAL, period] = {
            "scope": parts[0]["scope"],
            "amount": sum(v["amount"] for v in parts)
            if all(v["amount"] is not None for v in parts)
            else None,
            "rate": None,
            "supported": bool(
                row
                and all(v["supported"] for v in parts)
                and row.get("ytd") == sum(v["amount"] for v in parts)
            ),
            "monthly_supported": bool(
                row
                and all(v["monthly_supported"] for v in parts)
                and row.get("m", row.get("ytd")) == sum(v["amount"] for v in parts)
            ),
            "existing": row,
            "url": url,
            "sha256": item["sha256"],
            "path": str((archive / item["file"]).resolve()),
            "components": list(TAXES),
        }
    return result
