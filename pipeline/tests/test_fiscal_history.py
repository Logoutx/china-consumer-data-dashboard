import hashlib
import json
from pathlib import Path
import re
import shutil

import pytest

from pipeline.fiscal_history import FIELDS, TOTAL, ingest, parse_release

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / 'data/archive/fiscal-history'

def test_real_releases_and_partial_report():

    def release(period):
        return parse_release((ARCHIVE / f'{period}.html').read_bytes(), period)
    assert release('2018-10')['mof-deed-tax'] == (4848.0, 19.3)
    assert release('2019-06')['mof-land-transfer-revenue'] == (None, -0.8)
    assert release('2019-12')['mof-land-transfer-revenue'] == (None, 11.4)
    raw = (ARCHIVE / '2019-06.html').read_bytes()
    no_revenue = raw.replace('出让收入下降'.encode(), '出让收入安排的支出下降'.encode())
    assert 'mof-land-transfer-revenue' not in parse_release(no_revenue, '2019-06')
    assert release('2024-02')['mof-land-transfer-revenue'] == (5625.0, 0.0)
    assert release('2023-03')['mof-land-transfer-revenue'] == (8728.0, -27.0)
    raw = (ARCHIVE / '2023-03.html').read_bytes()
    altered = raw.replace(b'>1614</span>', b'>1,614</span>', 1).replace('同比增长'.encode(), '比上年同期增长'.encode())
    assert altered != raw
    assert parse_release(altered, '2023-03')['mof-deed-tax'] == (1614.0, 2.1)
    with pytest.raises(ValueError):
        parse_release((ARCHIVE / '2018-10.html').read_bytes(), '2018-11')
    with pytest.raises(ValueError):
        parse_release((ARCHIVE / '2016-12.html').read_bytes(), '2016-11')

def test_idempotence_and_tamper(tmp_path):
    for folder in ('data/archive/fiscal-history', 'data/series'):
        (tmp_path / folder).mkdir(parents=True)
    manifest = json.loads((ARCHIVE / 'manifest.json').read_text())
    chosen = [x for x in manifest if x['period'] == '2018-10']
    (tmp_path / 'data/archive/fiscal-history/manifest.json').write_text(json.dumps(chosen))
    shutil.copy(ARCHIVE / chosen[0]['file'], tmp_path / 'data/archive/fiscal-history')
    for key in (*FIELDS, TOTAL):
        text = (ROOT / f'data/series/{key}.json').read_text()
        text = re.sub('(?m)^    \\{"period": "2018-10"[^\\n]*\\},?\\n', '', text)
        (tmp_path / f'data/series/{key}.json').write_text(text)
    additions, conflicts = ingest(tmp_path)
    assert not conflicts and additions['mof-deed-tax'] == 1
    assert additions['mof-land-transfer-revenue'] == 0
    before = {k: (tmp_path / f'data/series/{k}.json').read_bytes() for k in (*FIELDS, TOTAL)}
    assert not any(ingest(tmp_path)[0].values())
    assert before == {k: (tmp_path / f'data/series/{k}.json').read_bytes() for k in before}
    deed = tmp_path / 'data/series/mof-deed-tax.json'
    text = deed.read_text()
    deed.write_text(text.replace('"ytd": 4848.0', '"ytd": 4849.0', 1))
    changed = {k: (tmp_path / f'data/series/{k}.json').read_bytes() for k in before}
    with pytest.raises(ValueError, match='existing values differ'):
        ingest(tmp_path)
    assert changed == {k: (tmp_path / f'data/series/{k}.json').read_bytes() for k in before}
    deed.write_text(text)
    target = tmp_path / 'data/archive/fiscal-history' / chosen[0]['file']
    target.write_bytes(target.read_bytes() + b'tamper')
    with pytest.raises(ValueError, match='checksum mismatch'):
        ingest(tmp_path)
    assert before == {k: (tmp_path / f'data/series/{k}.json').read_bytes() for k in before}

def test_manifest_checksums():
    records = json.loads((ARCHIVE / 'manifest.json').read_text())
    assert len({r['period'] for r in records}) == len(records) == 81
    for row in records:
        assert hashlib.sha256((ARCHIVE / row['file']).read_bytes()).hexdigest() == row['sha256']
        parse_release((ARCHIVE / row['file']).read_bytes(), row['period'])


def test_2016_tax_heading_is_explicitly_cumulative():
    for month, amount in [('03', 1012.0), ('06', 2163.0), ('09', 3158.0)]:
        period = '2016-' + month
        raw = (ARCHIVE / f'{period}.html').read_bytes()
        assert parse_release(raw, period)['mof-deed-tax'][0] == amount
    raw = (ARCHIVE / '2016-03.html').read_bytes()
    heading = '1-3月主要收入项目情况'.encode()
    changed = raw.replace(heading, '3月主要收入项目情况'.encode())
    assert changed != raw
    with pytest.raises(ValueError, match='cumulative tax heading'):
        parse_release(changed, '2016-03')
