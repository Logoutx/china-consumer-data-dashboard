"""Read exact household cells from checksum-verified NBS release tables."""

import hashlib
import json
import re
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

# Table sections are explicit: urban and rural labels recur in each section.
SECTIONS = {
    "（一）全国居民人均可支配收入": [
        ("nbs-income-disposable", None),
        ("nbs-income-disposable-urban", "城镇居民"),
        ("nbs-income-disposable-rural", "农村居民"),
        ("nbs-income-wage", "工资性收入"),
        ("nbs-income-business", "经营净收入"),
        ("nbs-income-property", "财产净收入"),
        ("nbs-income-transfer", "转移净收入"),
    ],
    "（二）全国居民人均可支配收入中位数": [
        ("nbs-income-median", None),
        ("nbs-income-median-urban", "城镇居民"),
        ("nbs-income-median-rural", "农村居民"),
    ],
    "（三）全国居民人均消费支出": [
        ("nbs-consumption-expenditure", None),
        ("nbs-consumption-expenditure-urban", "城镇居民"),
        ("nbs-consumption-expenditure-rural", "农村居民"),
        ("nbs-consumption-food-tobacco-alcohol", "食品烟酒"),
        ("nbs-consumption-clothing", "衣着"),
        ("nbs-consumption-housing", "居住"),
        ("nbs-consumption-household-services", "生活用品及服务"),
        ("nbs-consumption-transport-communication", "交通通信"),
        ("nbs-consumption-education-culture", "教育文化娱乐"),
        ("nbs-consumption-healthcare", "医疗保健"),
        ("nbs-consumption-other", "其他用品及服务"),
    ],
}


class Document(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text = []
        self.tables = []
        self.table = None
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table" and self.table is None:
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        if tag == "meta" and dict(attrs).get("name", "").lower() == "pubdate":
            self.text.append(dict(attrs).get("content", ""))

    def handle_data(self, data):
        self.text.append(data)
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.row.append("".join(self.cell))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            self.tables.append(self.table)
            self.table = None


def clean(s):
    return (
        re.sub(r"\s+", "", s)
        .replace("(", "（")
        .replace(")", "）")
        .replace("教育文化和娱乐", "教育文化娱乐")
        .replace("交通和通信", "交通通信")
        .replace("其他用品和服务", "其他用品及服务")
    )


def load_households(archive: Path):
    folder = Path(archive) / "households"
    out = {}
    seen = {}
    for manifest in sorted(folder.glob("*manifest.json")):
        for release in json.loads(manifest.read_text())["releases"]:
            period = release["period"]
            published = release["published"]
            url = release["url"]
            name = release["file"]
            if not re.fullmatch(r"\d{4}-Q[1-4]", period):
                raise ValueError("invalid period")
            date.fromisoformat(published)
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", published):
                raise ValueError("invalid publication date")
            u = urlsplit(url)
            if u.scheme != "https" or u.netloc != "www.stats.gov.cn":
                raise ValueError("invalid source")
            if name != period.lower() + ".html":
                raise ValueError("invalid file path")
            path = folder / name
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != release["sha256"]:
                raise ValueError("checksum mismatch")
            identity = (published, url, name, release["sha256"])
            if period in seen:
                if seen[period] != identity:
                    raise ValueError("conflicting release")
                continue
            seen[period] = identity
            doc = Document()
            doc.feed(raw.decode("utf-8"))
            text = clean("".join(doc.text))
            year, q = period.split("-Q")
            label = {"1": "一季度", "2": "上半年", "3": "前三季度", "4": ""}[q]
            if year + "年" + label + "居民收入和消费支出情况" not in text and not (
                period == "2017-Q1"
                and "一季度居民收入和消费支出情况" in text
                and "2017年04月17日" in text
            ):
                raise ValueError("release period mismatch")
            y, m, d = published.split("-")
            dates = (published, f"{y}/{m}/{d}", f"{y}年{m}月{d}日", f"{y}年{int(m)}月{int(d)}日")
            if not any(x in text for x in dates):
                raise ValueError("publication date mismatch")
            tables = [
                t
                for t in doc.tables
                if any(
                    len(r) == 3
                    and clean(r[0]) == "指标"
                    and clean(r[1]) in ("绝对量（元）", "水平（元）")
                    and clean(r[2]) in ("名义增速（%）", "增长率（%）", "比上年增长（%）",
                                        "同比增长（%）（括号内为实际增速）", "比上年增长（%）（括号内为实际增速）")
                    for r in t[:3]
                )
                and any(r and clean(r[0]) == "（一）全国居民人均可支配收入" for r in t)
            ]
            if not tables or tables[0] is not doc.tables[0]:
                raise ValueError("household first table missing")
            rows = [
                list(map(clean, r))
                for r in tables[0]
                if len(r) == 3 and re.fullmatch(r"\d+", clean(r[1]))
            ]
            expected = [
                (sid, section, label or section)
                for section, entries in SECTIONS.items()
                for sid, label in entries
            ]
            if len(rows) != len(expected):
                raise ValueError("unexpected household rows")
            for index, ((sid, section, label), row) in enumerate(zip(expected, rows), 1):
                if row[0] != label:
                    raise ValueError("unexpected household section or label")
                rate = re.fullmatch(r"(-?\d+(?:\.\d+)?)(?:（(-?\d+(?:\.\d+)?)）)?", row[2])
                if not rate:
                    raise ValueError("invalid growth rate")
                values = {"ytd": float(row[1]), "ytd_yoy": float(rate[1])}
                if rate[2] is not None:
                    values["real_yoy"] = float(rate[2])
                for field, value in values.items():
                    out[(sid, period, field)] = {
                        "value": value,
                        "url": url,
                        "path": path,
                        "locator": f"表 1 / {section} / {label} / "
                        + {"ytd": "绝对量", "ytd_yoy": "名义增长率", "real_yoy": "实际增长率（括号内）"}[
                            field
                        ],
                        "published": published,
                    }
    return out
