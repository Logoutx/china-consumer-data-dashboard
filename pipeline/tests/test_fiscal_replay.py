import hashlib
import json
import shutil

import pytest

from pipeline.fiscal import FIELDS, ingest, parse_release
from pipeline.fiscal_replay import missing_periods, replay

ROOT = __import__('pathlib').Path(__file__).resolve().parents[2]


def copy_data(tmp_path):
    shutil.copytree(ROOT / 'data/archive/fiscal', tmp_path / 'data/archive/fiscal')
    shutil.copytree(ROOT / 'data/series', tmp_path / 'data/series')


def test_real_capture():
    archive = ROOT / 'data/archive/fiscal'
    raw = (archive / '2023-09.html').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == '8886cfc400e5006b857c0384c6687c80f12483d48a497535bfc1a2c532052fd0'
    html = raw.decode('utf-8')
    assert '2023年前三季度财政收支情况' in html
    assert '2023-10-24 15:57:00' in html
    assert parse_release(raw, '2023-09') == dict(zip(FIELDS, [(4491, 2.2), (2600, 7.5), (1547, -3.1), (4337, -16), (887, -16), (30875, -19.8)]))


def test_gap_finder_combined_period():
    assert missing_periods(iter(['2023-02', '2023-03', '2023-09']), iter(['2023-02', '2023-03'])) == ['2023-09']
    assert missing_periods(['2023-02'], ['2023-02']) == []
    with pytest.raises(ValueError): missing_periods(['2023-13'], [])


def test_replay_order_idempotence_and_normal_refresh(tmp_path):
    copy_data(tmp_path)
    files = list((tmp_path / 'data/series').glob('mof-*.json'))
    for path in files:
        text = path.read_text()
        text = '\n'.join(line for line in text.split('\n') if '"period": "2023-09"' not in line)
        path.write_text(text)
    before = {p: json.loads(p.read_text()) for p in files}
    with pytest.raises(ValueError, match='non-append'): ingest(tmp_path)
    replay(tmp_path)
    for path in files:
        doc = json.loads(path.read_text())
        observations = doc['observations']
        assert [o['period'] for o in observations] == sorted(o['period'] for o in observations)
        row = next(o for o in observations if o['period'] == '2023-09')
        assert 'value' not in row
        if path.stem == 'mof-real-estate-tax-total': assert row['ytd'] == 13862
        assert [o for o in observations if o['period'] != '2023-09'] == before[path]['observations']
        assert doc['source']['url'] == before[path]['source']['url']
    snapshot = {p: p.read_bytes() for p in files}
    replay(tmp_path); ingest(tmp_path)
    assert all(p.read_bytes() == snapshot[p] for p in files)


def test_replay_rejects_conflicts_and_unreviewed_url(tmp_path):
    copy_data(tmp_path)
    path = tmp_path / 'data/series/mof-deed-tax.json'
    path.write_text(path.read_text().replace('"ytd": 4491.0', '"ytd": 4492.0'))
    before = {p: p.read_bytes() for p in (tmp_path / 'data/series').glob('mof-*.json')}
    with pytest.raises(ValueError, match='existing .* differs'): replay(tmp_path)
    assert all(p.read_bytes() == b for p, b in before.items())
    index = tmp_path / 'data/archive/fiscal/historical-index.json'
    index.write_text(index.read_text().replace('3912883', '3912884'))
    with pytest.raises(ValueError, match='reviewed URL'): replay(tmp_path)


def test_index_finds_second_omission(tmp_path):
    copy_data(tmp_path)
    archive = tmp_path / 'data/archive/fiscal'
    manifest_path = archive / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    record = next(r for r in manifest if r['period'] == '2025-03')
    record['published_at'] = '2025-04-18 14:12:00'
    manifest_path.write_text(json.dumps(manifest))
    index_path = archive / 'historical-index.json'
    index = json.loads(index_path.read_text())
    index.append({'period': record['period'], 'url': record['url']})
    index_path.write_text(json.dumps(index))
    path = tmp_path / 'data/series/mof-property-tax.json'
    path.write_text('\n'.join(line for line in path.read_text().split('\n') if '"period": "2025-03"' not in line))
    replay(tmp_path)
    row = next(o for o in json.loads(path.read_text())['observations'] if o['period'] == '2025-03')
    assert (row['ytd'], row['ytd_yoy']) == parse_release((archive / record['file']).read_bytes(), '2025-03')['mof-property-tax']
