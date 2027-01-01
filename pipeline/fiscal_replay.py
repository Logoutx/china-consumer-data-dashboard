"""Replay reviewed fiscal captures already preserved in the archive.

The index is a reviewed URL queue, not a publication calendar. Callers supply
expected periods explicitly, including any combined-period exceptions.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys

from pipeline.fiscal import FIELDS, ingest


def missing_periods(expected, observed):
    def validate(periods):
        result = set(periods)
        if any(not isinstance(p, str) or not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', p) for p in result):
            raise ValueError('periods must be YYYY-MM strings')
        return result
    return sorted(validate(expected) - validate(observed))


def replay(root):
    archive = root / 'data/archive/fiscal'
    index = json.loads((archive / 'historical-index.json').read_text(encoding='utf-8'))
    manifest = json.loads((archive / 'manifest.json').read_text(encoding='utf-8'))
    indexed = set()
    if len({r['period'] for r in manifest}) != len(manifest):
        raise ValueError('duplicate manifest period')
    for item in index:
        period, url = item['period'], item['url']
        missing_periods([period], [])
        if not re.fullmatch(r'https://gks\.mof\.gov\.cn/tongjishuju/\d{6}/t\d{8}_\d+\.htm', url):
            raise ValueError(f'{period}: URL is not an official fiscal release')
        if period in indexed:
            raise ValueError(f'{period}: duplicate historical index entry')
        indexed.add(period)
        captures = [record for record in manifest if record['period'] == period]
        if len(captures) != 1 or captures[0]['url'] != url:
            raise ValueError(f'{period}: reviewed URL does not match archived capture')
        record = captures[0]
        if Path(record['file']).name != record['file']:
            raise ValueError(f'{period}: invalid archive filename')
        html = (archive / record['file']).read_text(encoding='utf-8')
        published = record.get('published_at', '')
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}', published) or f'content="{published}"' not in html:
            raise ValueError(f'{period}: publication time mismatch')
    missing = set(missing_periods(indexed, (r['period'] for r in manifest)))
    if missing:
        raise ValueError(f'missing archived periods: {sorted(missing)}')
    needed = set()
    for key in (*FIELDS, 'mof-real-estate-tax-total'):
        doc = json.loads((root / f'data/series/{key}.json').read_text(encoding='utf-8'))
        needed.update(missing_periods(indexed, (row['period'] for row in doc['observations'])))
    ingest(root, historical_periods=needed)


if __name__ == '__main__':
    replay(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1])
