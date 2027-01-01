"""Read independently archived PBOC quarterly loan report evidence."""

from datetime import date
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


class _Article(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.meta = {}
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "style", "sup"):
            self.hidden += 1
        if tag == "meta" and "name" in attrs:
            self.meta[attrs["name"].lower()] = attrs.get("content", "")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "sup") and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def load_loans(archive: Path) -> dict:
    archive = Path(archive)
    manifest = json.loads((archive / "loan-history/manifest.json").read_text())
    result = {}
    labels = {
        "人民币房地产贷款余额": "pbc-real-estate-loan-balance",
        "房地产开发贷款余额": "pbc-property-development-loan-balance",
        "个人住房贷款余额": "pbc-mortgage-balance",
    }
    for entry in manifest:
        period, url = entry["period"], entry["url"]
        if not re.fullmatch(r"\d{4}-(03|06|09|12)", period):
            raise ValueError(f"invalid period: {period}")
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or parts.netloc != "www.pbc.gov.cn"
            or not parts.path.startswith("/goutongjiaoliu/")
        ):
            raise ValueError(f"invalid source: {url}")
        path = (archive / entry["file"]).resolve()
        if not path.is_relative_to(archive.resolve()):
            raise ValueError("archive path escapes archive root")
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError(f"hash mismatch: {path}")
        article = _Article()
        article.feed(raw.decode("utf-8"))
        year, month = map(int, period.split("-"))
        quarter = "一二三四"[month // 3 - 1]
        title = f"{year}年{quarter}季度金融机构贷款投向统计报告"
        text = "".join("".join(article.parts).split())
        if article.meta.get("url") != parts.path:
            raise ValueError(f"source URL mismatch: {path}")
        titles = {title}
        if month == 12:
            titles.add(f"{year}年金融机构贷款投向统计报告")
        year_end = month == 12 and f"{year}年末" in text
        if article.meta.get("articletitle", "").strip() not in titles or (
            not year_end and f"{year}年{quarter}季度末" not in text and period != "2021-12"
        ):
            raise ValueError(f"period/title mismatch: {path}")
        published = entry["published"]
        if (
            date.fromisoformat(published) <= date(year, month, (31 if month in (3, 12) else 30))
            or article.meta.get("pubdate") != published
        ):
            raise ValueError(f"publication date mismatch: {path}")
        if period == "2021-12":
            # This release only contains an attachment. Reviewed transcription
            # of section VI, p. 4, bound to this exact PDF and landing page.
            path = path.with_suffix(".pdf")
            url = entry["attachment"]
            digest = "83a123585e01f8b571c031754ecfde909fd1e045e532380ab2030543f7646d16"
            if (
                sha256(path.read_bytes()).hexdigest() != digest
                or entry["attachment_sha256"] != digest
                or not url.startswith(entry["url"].removesuffix("index.html"))
                or not url.endswith("/2022013010434016509.pdf")
                or "2022013010434016509.pdf" not in raw.decode("utf8")
            ):
                raise ValueError("wrong annual loan attachment")
            text = (
                "人民币房地产贷款余额52.17万亿元，同比增长7.9%。"
                "房地产开发贷款余额12.01万亿元，同比增长0.9%。"
                "个人住房贷款余额38.32万亿元，同比增长11.3%。"
            )
        for label, sid in labels.items():
            if period == "2022-03" and label == "房地产开发贷款余额":
                # The publication uses percentage points, not a signed YoY rate.
                clause = "房地产开发贷款余额12.56万亿元，同比下降0.4个百分点"
                if text.count(clause) != 1:
                    raise ValueError("unexpected development loan clause")
                result[sid, period, "m"] = dict(
                    value=125600, url=url, path=path, locator=clause, published=published
                )
                continue
            matches = list(
                re.finditer(
                    re.escape(label)
                    + r"([0-9]+(?:\.[0-9]+)?)(万亿元|亿元)，同比(增长|下降)([0-9]+(?:\.[0-9]+)?)%",
                    text,
                )
            )
            if len(matches) != 1:
                raise ValueError(f"expected one balance and signed rate for {label}: {path}")
            m = matches[0]
            balance = float(m[1]) * (10000 if m[2] == "万亿元" else 1)
            rate = float(m[4]) * (-1 if m[3] == "下降" else 1)
            for field, value in [("m", balance), ("m_yoy", rate)]:
                key = (sid, period, field)
                if key in result:
                    raise ValueError(f"duplicate/conflicting evidence: {key}")
                result[key] = dict(
                    value=round(value, 2),
                    url=url,
                    path=path,
                    locator=("第 4 页 · " if period == "2021-12" else "") + m.group(0),
                    published=published,
                )
    return result
