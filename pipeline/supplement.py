"""Append new official supplemental releases. Use --check to validate without writing."""
from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import warnings
from urllib.parse import urljoin, urlsplit

from lxml import html
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from pipeline import combined, fiscal, households, housing, loans
from pipeline.fetch import DEFAULT_HEADERS
from pipeline.captures import save_capture
from pipeline.reconcile import dump_series, read, update

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = Path("data/archive")
SERIES = Path("data/series")
PANEL = Path("data/panels/nbs-70city-price.json")
NBS = "www.stats.gov.cn"
MOF = "gks.mof.gov.cn"
PBC = "www.pbc.gov.cn"


@dataclass(frozen=True)
class Source:
    host: str
    article_path: str
    listings: tuple[str, ...]


SOURCES = (
    Source(NBS, r"/sj/(?:zxfb|zxfbhjd)/\d{6}/t(\d{8})_\d+\.html", (
        "/sj/zxfb/", "/sj/zxfb/index_1.html", "/sj/zxfbhjd/",
    )),
    Source(MOF, r"/tongjishuju/\d{6}/t(\d{8})_\d+\.htm", ("/tongjishuju/",)),
    Source(PBC, r"/goutongjiaoliu/113456/113469/(\d{8})\d+/index\.html", (
        "/goutongjiaoliu/113456/113469/index.html",
        "/goutongjiaoliu/113456/113469/11040-2.html",
    )),
)

TITLE_PATTERNS = (
    (NBS, "housing", r"(\d{4})年(\d{1,2})月份70个大中城市商品住宅销售价格变动情况"),
    (NBS, "households", r"(\d{4})年(一季度|上半年|前三季度)?居民收入和消费支出情况"),
    (NBS, "retail-combined", r"(\d{4})" + combined.PERIOD_TITLE + r"(?:(?:增长|下降)\d+(?:\.\d+)?%|持平)?"),
    (MOF, "fiscal", r"(\d{4})年(?:1[-—－–](\d{1,2})月|(一季度|上半年|前三季度))?财政收支情况"),
    (PBC, "loans", r"(\d{4})年([一二三四])季度金融机构贷款投向统计报告"),
)
QUARTERS = {"一季度": 1, "上半年": 2, "前三季度": 3, None: 4}
MANIFEST_NAMES = {"loans": "urls.json", "retail-combined": "sources.json"}


@dataclass(frozen=True)
class Release:
    group: str
    period: str
    published: str
    url: str


def _title_period(host: str, title: str) -> tuple[str, str] | None:
    title = "".join(title.split())
    if host == NBS:
        title = title.removesuffix("-国家统计局")
    for title_host, group, pattern in TITLE_PATTERNS:
        if host != title_host or (match := re.fullmatch(pattern, title)) is None:
            continue
        year = match[1]
        if group == "households":
            return group, f"{year}-Q{QUARTERS[match[2]]}"
        if group == "loans":
            month = 3 * ("一二三四".index(match[2]) + 1)
        elif group == "fiscal":
            month = int(match[2]) if match[2] else 3 * QUARTERS[match[3]]
        elif group == "retail-combined":
            month = 2
        else:
            month = int(match[2])
        if 1 <= month <= 12:
            return group, f"{year}-{month:02d}"
    return None


def _official_url(url: str, host: str) -> bool:
    try:
        parts = urlsplit(url)
        return parts.scheme == "https" and parts.netloc == host and not (parts.query or parts.fragment)
    except ValueError:
        return False


def _get(session: requests.Session, url: str, host: str, allowed_paths: str, *, capture_root: Path | None = None) -> bytes:
    requested_url = url
    # Check any redirect before sending a request to its destination.
    for _ in range(4):
        if not _official_url(url, host) or re.fullmatch(allowed_paths, urlsplit(url).path) is None:
            raise ValueError(f"unexpected official URL: {url}")
        response = session.get(url, headers=DEFAULT_HEADERS, timeout=(10, 30), allow_redirects=False)
        if response.is_redirect:
            url = urljoin(url, response.headers["Location"])
            continue
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError(f"unexpected HTTP {response.status_code}: {url}")
        if capture_root is not None:
            save_capture(capture_root, body=response.content, requested_url=requested_url,
                         final_url=url, fetched_at=datetime.now(timezone.utc).isoformat(),
                         encoding=getattr(response, "encoding", None) or "utf-8",
                         status=response.status_code)
        return response.content
    raise ValueError(f"too many redirects: {url}")


def discover(session: requests.Session, covered: dict[str, str]) -> list[Release]:
    releases = {}
    for source in SOURCES:
        paths = "|".join(re.escape(path) for path in source.listings)
        paths += r"|/sj/(?:zxfb|zxfbhjd)/index\.html|/tongjishuju/index\.htm(?:l)?"
        for index, path in enumerate(source.listings):
            url = f"https://{source.host}{path}"
            try:
                raw = _get(session, url, source.host, paths)
            except requests.RequestException as error:
                if index == 0:
                    raise
                warnings.warn(f"supplemental listing unavailable: {url} ({error})", stacklevel=2)
                continue
            links = html.fromstring(raw.decode("utf-8")).xpath("//a[@href]")
            official_articles = 0
            for link in links:
                href = urljoin(url, link.get("href"))
                if not _official_url(href, source.host):
                    continue
                article = re.fullmatch(source.article_path, urlsplit(href).path)
                if article is None:
                    continue
                official_articles += 1
                classified = _title_period(source.host, link.get("title") or link.text_content())
                if classified is None:
                    continue
                group, period = classified
                if period <= covered[group]:
                    continue
                published = datetime.strptime(article[1], "%Y%m%d").date().isoformat()
                release = Release(group, period, published, href)
                key = group, period
                if key in releases and releases[key] != release:
                    # NBS publishes mirrors in two sections; prefer the main release URL.
                    urls = {releases[key].url.replace("/sj/zxfbhjd/", "/sj/zxfb/"),
                            href.replace("/sj/zxfbhjd/", "/sj/zxfb/")}
                    if len(urls) != 1:
                        raise ValueError(f"ambiguous official URLs for {group} {period}")
                    if "/sj/zxfbhjd/" in href:
                        continue
                releases[key] = release
            if not official_articles:
                message = f"listing contains no official article links: {url}"
                if index == 0:
                    raise ValueError(message)
                warnings.warn(message, stacklevel=2)
    return [releases[key] for key in sorted(releases)]


GROUP_SERIES = {
    "housing": [f"nbs-70city-{kind}-{value}" for kind in ("newhome", "resale") for value in ("mom", "up-count")],
    "households": [sid for sid, _ in households.ROWS],
    "fiscal": [*fiscal.FIELDS, "mof-real-estate-tax-total"],
    "loans": [f"pbc-{name}-balance" for name in loans.LABELS.values()],
    "retail-combined": ["nbs-retail-total"],
}


def _covered(root: Path) -> dict[str, str]:
    cutoffs = {}
    for group, series in GROUP_SERIES.items():
        path = root / ARCHIVE / group / MANIFEST_NAMES.get(group, "manifest.json")
        manifest = read(path)
        if group == "households":
            manifest = manifest["releases"]
        periods = list(manifest) if isinstance(manifest, dict) else [row["period"] for row in manifest]
        for sid in series:
            periods.extend(row["period"] for row in read(root / SERIES / f"{sid}.json")["observations"])
        if group == "housing":
            periods.extend(read(root / PANEL)["periods"])
        cutoffs[group] = max(periods, default="")
    return cutoffs


def _json(path: Path, payload) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _archive(stage: Path, release: Release, raw: bytes) -> Path:
    text = raw.decode("utf-8")
    host = urlsplit(release.url).hostname
    doc = html.fromstring(text)
    titles = [node.text_content() for node in doc.xpath("//title|//h1|//h2|//h3")]
    titles.extend(doc.xpath('//meta[@name="ArticleTitle" or @property="og:title"]/@content'))
    if not any(_title_period(host, title) == (release.group, release.period) for title in titles):
        raise ValueError(f"release title does not match {release.group} {release.period}: {release.url}")
    period = release.period
    group = release.group
    archive = stage / ARCHIVE / group
    manifest_path = archive / MANIFEST_NAMES.get(group, "manifest.json")
    manifest = read(manifest_path)
    filename = f"{period.lower()}.html"
    if group == "retail-combined":
        filename = f"{release.published}_jan-feb.html"
        manifest[period] = {"published_on": release.published, "url": release.url}
    elif group == "loans":
        manifest[period] = release.url
    else:
        record = {"period": period, "url": release.url, "file": filename, "sha256": hashlib.sha256(raw).hexdigest()}
        if group == "households":
            record["published"] = release.published
            manifest["releases"].append(record)
        else:
            manifest.append(record)
    file = archive / filename
    with file.open("xb") as output:
        output.write(raw)
    _json(manifest_path, manifest)
    return file


def _import_group(stage: Path, group: str, new_releases: list[tuple[Release, Path]]) -> None:
    if group == "housing":
        housing.ingest(stage)
    elif group == "households":
        households.import_manifest(stage / ARCHIVE / group / "manifest.json", stage / SERIES)
    elif group == "fiscal":
        fiscal.ingest(stage)
    elif group == "retail-combined":
        field_map = combined.load_field_map()["nbs-retail"]
        expected = {sid for sid in field_map.values() if not sid.startswith("nbs-retail-online-")}
        for release, page in new_releases:
            values = combined.parse_release(page.read_text(encoding="utf-8"), release.period, field_map)
            if missing := expected - values.keys():
                raise ValueError(f"{release.period}: missing retail series {sorted(missing)}")
            if any(not math.isfinite(value) for measures in values.values() for value in measures):
                raise ValueError(f"{release.period}: non-finite retail value")
        if not combined.import_releases(stage, apply=True):
            raise ValueError("new combined retail release added no observations")
    elif group == "loans":
        for release, page in new_releases:
            for sid, values in loans.parse(page, release.period).items():
                if not all(math.isfinite(value) for value in values.values()) or values["m"] <= 0:
                    raise ValueError(f"invalid balance or growth rate: {sid} {release.period}")
                path = stage / SERIES / f"{sid}.json"
                series = read(path)
                update(series, release.period, values, f"rel:{release.published.replace('-', '')}")
                series["source"]["url"] = release.url
                path.write_text(dump_series(series), encoding="utf-8")


def _publish(root: Path, stage: Path) -> None:
    changes = []
    for file in sorted((stage / "data").rglob("*")):
        if not file.is_file():
            continue
        relative = file.relative_to(stage)
        target = root / relative
        backup = stage / "backups" / relative if target.exists() else None
        if backup is not None:
            if target.read_bytes() == file.read_bytes():
                continue
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, backup)
        changes.append((file, target, backup))

    applied = []
    try:
        for file, target, backup in changes:
            os.replace(file, target)
            applied.append((target, backup))
    except BaseException:
        for target, backup in reversed(applied):
            if backup is None:
                target.unlink()
            else:
                os.replace(backup, target)
        raise


def refresh(root: Path, session: requests.Session, *, apply: bool = True) -> list[Release]:
    """Discover, verify and stage all releases before replacing any tracked file."""
    lock = os.open(root, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        releases = discover(session, _covered(root))
        if not releases:
            return []
        with tempfile.TemporaryDirectory(prefix=".supplement-", dir=root) as name:
            stage = Path(name)
            shutil.copytree(root / SERIES, stage / SERIES)
            groups = defaultdict(list)
            by_host = {source.host: source for source in SOURCES}
            for release in releases:
                group = release.group
                if group not in groups:
                    shutil.copytree(root / ARCHIVE / group, stage / ARCHIVE / group)
                    if group == "housing":
                        (stage / PANEL.parent).mkdir()
                        shutil.copy2(root / PANEL, stage / PANEL)
                source = by_host[urlsplit(release.url).hostname]
                raw = _get(session, release.url, source.host, source.article_path,
                           capture_root=(root / ARCHIVE) if apply else None)
                groups[group].append((release, _archive(stage, release, raw)))
            for group, new_releases in groups.items():
                _import_group(stage, group, new_releases)
            if apply:
                _publish(root, stage)
        return releases
    finally:
        os.close(lock)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    with requests.Session() as session:
        retry = Retry(total=2, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504),
                      respect_retry_after_header=False)
        session.mount("https://", HTTPAdapter(max_retries=retry))
        releases = refresh(args.root, session, apply=not args.check)
    if not releases:
        print("No new supplemental releases")
    for release in releases:
        print(f"{'Verified' if args.check else 'Imported'} {release.group} {release.period} — {release.url}")


if __name__ == "__main__":
    main()
