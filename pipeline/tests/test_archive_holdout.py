"""Independent fiscal challenge. Rotate this disclosed case for the next cycle."""
import json
from pathlib import Path
import shutil

import pytest

from pipeline.fiscal import ingest
from pipeline.fiscal_replay import missing_periods, replay

ROOT = Path(__file__).resolve().parents[2]
OMITTED_PERIOD = '2025-06'
SOURCE_URL = 'https://gks.mof.gov.cn/tongjishuju/202507/t20250725_3968635.htm'
FISCAL_AMOUNTS = {
    'mof-deed-tax': (2368, -14.8),
    'mof-property-tax': (2618, 12.0),
    'mof-urban-land-use-tax': (1372, 5.8),
    'mof-land-vat': (2535, -17.6),
    'mof-farmland-occupation-tax': (860, 2.4),
    'mof-land-transfer-revenue': (14271, -6.5),
    'mof-real-estate-tax-total': (9753, None),
}


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')


def without_observations(path, periods):
    lines = path.read_text(encoding='utf-8').splitlines(keepends=True)
    kept = [line for line in lines if not any(f'"period": "{p}"' in line for p in periods)]
    for index, line in enumerate(kept):
        if line.strip() == '],' and kept[index - 1].rstrip().endswith('},'):
            kept[index - 1] = kept[index - 1].rstrip()[:-1] + '\n'
    path.write_text(''.join(kept), encoding='utf-8')


def test_independent_fiscal_replay_then_live_append(tmp_path):
    archive = tmp_path / 'data/archive/fiscal'
    shutil.copytree(ROOT / 'data/archive/fiscal', archive)
    series = tmp_path / 'data/series'
    series.mkdir(parents=True)
    paths = {key: series / f'{key}.json' for key in FISCAL_AMOUNTS}
    for path in paths.values():
        shutil.copyfile(ROOT / 'data/series' / path.name, path)
    original_docs = {key: read(path) for key, path in paths.items()}
    manifest_path = archive / 'manifest.json'
    manifest = read(manifest_path)
    release = next(row for row in manifest if row['period'] == OMITTED_PERIOD)
    append_release = max(manifest, key=lambda row: row['period'])
    append_period = append_release['period']
    assert release['url'] == SOURCE_URL
    assert 'content="2025-07-25 14:29:00"' in (archive / release['file']).read_text(encoding='utf-8')
    release['published_at'] = '2025-07-25 14:29:00'
    before_append = [row for row in manifest if row['period'] != append_period]
    write(manifest_path, before_append)
    previous = max(before_append, key=lambda row: row['period'])
    for path in paths.values():
        without_observations(path, {OMITTED_PERIOD, append_period})

    known_periods = ('2025-02', '2025-03', '2025-04', '2025-05', '2025-06', '2025-07')
    observed = (row['period'] for row in read(paths['mof-deed-tax'])['observations'])
    assert missing_periods(known_periods, observed) == [OMITTED_PERIOD]

    index_path = archive / 'historical-index.json'
    index = read(index_path)
    assert OMITTED_PERIOD not in {row['period'] for row in index}
    before_replay = {key: path.read_bytes() for key, path in paths.items()}
    with pytest.raises(ValueError, match=f'{OMITTED_PERIOD}: non-append series'):
        replay(tmp_path)
    assert all(path.read_bytes() == before_replay[key] for key, path in paths.items())

    write(index_path, [*index, {'period': OMITTED_PERIOD, 'url': SOURCE_URL}])
    replay(tmp_path)
    for key, path in paths.items():
        doc = read(path)
        rows = doc['observations']
        restored = [row for row in rows if row['period'] == OMITTED_PERIOD]
        assert len(restored) == 1
        ytd, ytd_yoy = FISCAL_AMOUNTS[key]
        assert restored[0]['ytd'] == ytd
        assert restored[0].get('ytd_yoy') == ytd_yoy
        assert 'value' not in restored[0]
        assert [row for row in rows if row['period'] != OMITTED_PERIOD] == [
            row for row in original_docs[key]['observations']
            if row['period'] not in {OMITTED_PERIOD, append_period}
        ]
        assert doc['source']['url'] == previous['url']
        assert all(row['period'] != '2025-01' for row in rows)
    replayed = {key: path.read_bytes() for key, path in paths.items()}
    replay(tmp_path)
    assert all(path.read_bytes() == replayed[key] for key, path in paths.items())

    write(manifest_path, [*before_append, append_release])
    ingest(tmp_path)
    for key, path in paths.items():
        doc = read(path)
        assert doc['source']['url'] == append_release['url']
        assert doc['observations'][-1] == original_docs[key]['observations'][-1]
        assert missing_periods(known_periods, (row['period'] for row in doc['observations'])) == []
