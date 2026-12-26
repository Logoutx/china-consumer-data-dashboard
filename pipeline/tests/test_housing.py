import copy
import json
from pathlib import Path
import shutil
import pytest
from pipeline.housing import ingest, parse_release

ROOT = Path(__file__).resolve().parents[2]

def test_archived_releases_match_panel_and_derived_series():
    panel = json.loads((ROOT / 'data/panels/nbs-70city-price.json').read_text())
    cities = panel['dimensions']['city']
    archive = ROOT / 'data/archive/housing'
    manifest = json.loads((archive / 'manifest.json').read_text())
    assert [x['period'] for x in manifest[:6]] == [f'2026-{m:02}' for m in range(6, 12)]
    for record in manifest:
        p = record['period']; i = panel['periods'].index(p)
        values = parse_release((archive / record['file']).read_bytes(), p, cities)
        for kind, metric in [('newhome','new_home'),('resale','resale_home')]:
            for city in cities:
                assert tuple(panel['cells'][city][metric][k][i] for k in ('m','m_yoy')) == values[metric][city]
            for typ in ('mom','up-count'):
                data = json.loads((ROOT / f'data/series/nbs-70city-{kind}-{typ}.json').read_text())
                obs = next(o for o in data['observations'] if o['period'] == p)
                vals = list(values[metric].values())
                assert obs['m'] == (round(sum(v[0] for v in vals)/70,2) if typ == 'mom' else sum(v[0] > 0 for v in vals))
                if typ == 'mom': assert obs['m_yoy'] == round(sum(v[1] for v in vals)/70,2)

def test_wrong_period_and_duplicate_city_rejected():
    panel = json.loads((ROOT / 'data/panels/nbs-70city-price.json').read_text())
    raw = (ROOT / 'data/archive/housing/2026-11.html').read_bytes()
    with pytest.raises(ValueError, match='title mismatch'): parse_release(raw, '2026-10', panel['dimensions']['city'])
    cities = copy.copy(panel['dimensions']['city']); cities.remove('北京'); cities.append('未知城市')
    with pytest.raises(ValueError, match='unexpected or duplicate city'): parse_release(raw, '2026-11', cities)

def test_reingestion_is_idempotent_and_checksum_enforced(tmp_path):
    shutil.copytree(ROOT / 'data/archive/housing', tmp_path / 'data/archive/housing')
    shutil.copytree(ROOT / 'data/panels', tmp_path / 'data/panels')
    (tmp_path / 'data/series').mkdir()
    for path in (ROOT / 'data/series').glob('nbs-70city-*.json'): shutil.copy(path, tmp_path / 'data/series')
    panel_path = tmp_path / 'data/panels/nbs-70city-price.json'
    before = json.loads(panel_path.read_text()); ingest(tmp_path)
    assert json.loads(panel_path.read_text()) == before
    source = tmp_path / 'data/archive/housing/2026-11.html'; source.write_bytes(source.read_bytes()+b' ')
    with pytest.raises(ValueError, match='checksum mismatch'): ingest(tmp_path)
