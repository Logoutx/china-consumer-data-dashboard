"""Extract the archived NBS seasonally adjusted retail revision history.

The historical baseline starts with the curated June 2024 release. New dated
fetches are discovered automatically; a malformed candidate raises ValueError.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path

from lxml import html

from pipeline.parsers.nbs_retail import _TITLE_PERIOD_RE

_URL = re.compile(r'https?://www\.stats\.gov\.cn/[^\s"\'<>]*?/t\d{8}_\d+\.html')
_VALUE = re.compile(r'[+-]?(?:\d+(?:\.\d+)?|\.\d+)|[-—–－]')


def _parse(path: Path, fallback_url: str | None = None):
    raw = path.read_bytes()
    doc = html.fromstring(raw)
    dates = doc.xpath('//meta[translate(@name,"ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz")="pubdate"]/@content')
    if len(dates) != 1:
        raise ValueError(f'{path}: missing or ambiguous PubDate')
    try:
        published = date.fromisoformat(dates[0].strip()[:10].replace('/', '-')).isoformat()
    except ValueError as exc:
        raise ValueError(f'{path}: invalid PubDate') from exc
    titles = doc.xpath('//meta[@name="ArticleTitle"]/@content') or doc.xpath('//title/text()')
    match = _TITLE_PERIOD_RE.search(''.join(titles))
    if not match:
        raise ValueError(f'{path}: unrecognized retail title')
    year = int(match.group(1))
    month = 6 if match.group(4) else int(match.group(2) or match.group(3))
    if not 1 <= month <= 12:
        raise ValueError(f'{path}: invalid report month')
    period = f'{year:04d}-{month:02d}'
    if published[:7] <= period:
        raise ValueError(f'{path}: publication date precedes report period')
    canonical = doc.xpath('//link[translate(@rel,"ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz")="canonical"]/@href | //meta[@property="og:url"]/@content')
    embedded = _URL.findall(raw.decode('utf-8', errors='replace'))
    source = canonical[0] if canonical else fallback_url or (embedded[0] if embedded else None)
    if not source or not _URL.fullmatch(source):
        raise ValueError(f'{path}: missing or invalid source URL')
    tables = []
    for number, table in enumerate(doc.xpath('//table'), 1):
        if '环比增速' not in ''.join(table.itertext()):
            continue
        rows = table.xpath('.//tr')
        values = []
        current_year = None
        for row_number, row in enumerate(rows[1:], 2):
            cells = [''.join(''.join(c.itertext()).split()) for c in row.xpath('./td|./th')]
            if len(cells) not in (2, 3):
                raise ValueError(f'{path}: unexpected table row {row_number}: {cells}')
            if len(cells) == 3:
                if cells[0]:
                    ym = re.fullmatch(r'(\d{4})年?', cells[0])
                    if not ym:
                        raise ValueError(f'{path}: invalid year {cells[0]}')
                    current_year = int(ym.group(1))
                cells = cells[1:]
            mm = re.fullmatch(r'(\d{1,2})月', cells[0])
            if current_year is None or not mm or not 1 <= int(mm.group(1)) <= 12 or not _VALUE.fullmatch(cells[1]):
                raise ValueError(f'{path}: invalid table row {row_number}: {cells}')
            reference = f'{current_year:04d}-{int(mm.group(1)):02d}'
            values.append((reference, cells[1], row_number))
        if not values:
            raise ValueError(f'{path}: empty revision table')
        indices = [int(k[:4]) * 12 + int(k[5:]) for k, _, _ in values]
        if indices != list(range(indices[0], indices[0] + len(indices))) or values[-1][0] != period:
            raise ValueError(f'{path}: revision months are duplicated, nonconsecutive, or inconsistent with title')
        tables.append((number, values))
    if not tables:
        raise ValueError(f'{path}: missing revision table')
    if any([(k, v) for k, v, _ in vals] != [(k, v) for k, v, _ in tables[0][1]] for _, vals in tables[1:]):
        raise ValueError(f'{path}: revision tables disagree')
    return published, period, source, hashlib.sha256(raw).hexdigest(), tables[0]


def retail_vintages(root: Path) -> list[dict]:
    """Return one row per reference month and release, preserving raw values."""
    root = Path(root)
    archive = root / 'data/archive'
    urls = json.loads((archive / 'retail-tables/urls.json').read_text(encoding='utf-8'))
    combined = json.loads((archive / 'retail-combined/sources.json').read_text(encoding='utf-8'))
    candidates = [(archive / 'retail-tables' / f'{period}.html', url)
                  for period, url in sorted(urls.items()) if period >= '2024-06']
    for period, info in sorted(combined.items()):
        if period < '2025-02':
            continue
        files = sorted((archive / 'retail-combined').glob(f'{info["published_on"]}_*.html'))
        if len(files) != 1:
            raise ValueError(f'{period}: expected one combined release, found {len(files)}')
        candidates.append((files[0], info['url']))
    candidates.extend((p, None) for p in sorted((archive / 'nbs-retail').glob('????-??-??_*.html')))
    releases = {}
    for path, url in candidates:
        published, period, source, digest, (table, values) = _parse(path, url)
        identity = (published, period, source)
        if published in releases:
            prior = releases[published]
            if identity != prior[0] or [(k, v) for k, v, _ in values] != [(k, v) for k, v, _ in prior[4]]:
                raise ValueError(f'{path}: conflicting copies for publication {published}')
            continue
        releases[published] = (identity, path, digest, table, values)
    result = []
    for published, (identity, path, digest, table, values) in sorted(releases.items()):
        _, period, source = identity
        for reference, value, row in values:
            result.append(dict(reference_month=reference, release_date=published,
                retail_mom_sa_pct=value, report_period_end=period, source_url=source,
                archive_path=str(path.relative_to(root)), sha256=digest,
                html_table=table, table_row_including_header=row))
    return result
