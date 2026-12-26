import hashlib
import json
from pathlib import Path
import shutil
import pytest
from pipeline.fiscal import FIELDS, ingest, parse_release

ROOT = Path(__file__).resolve().parents[2]

def test_release_values_and_tax_sums():
    archive = ROOT / 'data/archive/fiscal'
    manifest = json.loads((archive / 'manifest.json').read_text())
    assert [r['period'] for r in manifest[:21]] == [f'2025-{m:02}' for m in range(2, 13)] + [f'2026-{m:02}' for m in range(2, 12)]
    for record in manifest:
        period = record['period']; raw = (archive / record['file']).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == record['sha256']
        values = parse_release(raw, period)
        for key, (value, yoy) in values.items():
            doc = json.loads((ROOT / f'data/series/{key}.json').read_text())
            obs = next(o for o in doc['observations'] if o['period'] == period)
            assert (obs['ytd'], obs['ytd_yoy']) == (value, yoy)
        doc = json.loads((ROOT / 'data/series/mof-real-estate-tax-total.json').read_text())
        obs = next(o for o in doc['observations'] if o['period'] == period)
        assert obs['ytd'] == sum(values[k][0] for k in FIELDS if k != 'mof-land-transfer-revenue')
    assert parse_release((archive / '2026-11.html').read_bytes(), '2026-11')['mof-property-tax'] == (5002, 6.1)
    assert parse_release((archive / '2026-11.html').read_bytes(), '2026-11')['mof-land-transfer-revenue'] == (22557, -22.5)

def test_wrong_date_missing_or_ambiguous_rejected():
    raw = (ROOT / 'data/archive/fiscal/2026-11.html').read_bytes()
    with pytest.raises(ValueError, match='title mismatch'): parse_release(raw, '2026-10')
    with pytest.raises(ValueError, match='missing or ambiguous'): parse_release(raw.replace('房产税'.encode(), '虚拟税'.encode()), '2026-11')
    altered = raw + '房产税123亿元，同比增长2%。'.encode()
    with pytest.raises(ValueError, match='missing or ambiguous'): parse_release(altered, '2026-11')

def test_idempotent_and_checksum_gate(tmp_path):
    shutil.copytree(ROOT / 'data/archive/fiscal', tmp_path / 'data/archive/fiscal')
    (tmp_path / 'data/series').mkdir()
    for file in (ROOT / 'data/series').glob('mof-*.json'): shutil.copy(file, tmp_path / 'data/series')
    file = tmp_path / 'data/series/mof-property-tax.json'; before = file.read_bytes()
    ingest(tmp_path); assert file.read_bytes() == before
    source = tmp_path / 'data/archive/fiscal/2026-11.html'; source.write_bytes(source.read_bytes()+b' ')
    with pytest.raises(ValueError, match='checksum mismatch'): ingest(tmp_path)
    assert file.read_bytes() == before
