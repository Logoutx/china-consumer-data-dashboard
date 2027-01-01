"""Replay the accepted historical cohort and challenge it independently."""
from collections import Counter
import json
from pathlib import Path
import shutil

import pytest

from pipeline.audit.checks.archive_independent_sample import _verify_html
from pipeline.audit.html_archive import load_archived_pages
from pipeline.audit.labels import load_labels
from pipeline.dashboard import dataset
from pipeline.fiscal_history import ingest
from pipeline.retail_history import ROOT, backfill, read

ARCHIVE = ROOT / 'data/archive'


def test_frozen_review_and_edit_trail():
    queue = read(ARCHIVE / 'retail-review.json')
    assert len(queue) == len({(r['series'], r['period'], r['field']) for r in queue}) == 88
    review = dataset()['archive']['review']
    assert Counter(r['status'] for r in review) == dict(exact=84, rounding=4, corrected=14, unresolved=1)
    for item in read(ARCHIVE / 'retail-edits.json'):
        changes = read(ROOT / 'data/series' / (item['series'] + '.json'))['revisions']
        assert any(c['period'] == item['period'] and c['measure'] == item['field']
                   and c['old'] == item['observed'] and c['new'] == item['printed']
                   and c.get('previous_src') == item['source'] for c in changes)


def test_backfill_against_independent_reader():
    pages = load_archived_pages(ARCHIVE)
    labels = load_labels()
    data = {}
    counts = Counter()
    for path, additions in read(ARCHIVE / 'backfill.json').items():
        period = Path(path).stem
        for sid, fields in additions.items():
            if sid not in data:
                series = read(ROOT / 'data/series' / (sid + '.json'))
                data[sid] = {r['period']: r for r in series['observations']}
            obs = data[sid][period]
            checks = {r.field: r for cal in ('single', 'ytd')
                      for r in _verify_html(pages, {'id': sid, 'tier': 3}, labels[sid], obs, cal, 'backfill')}
            for field in fields:
                hit = checks[field]
                assert hit.status == 'pass' and Path(hit.source) == ROOT / path, (path, sid, field)
                counts[sid.split('-')[0]] += 1
    assert counts == {'nbs': 5114, 'mof': 139}


def test_replay_and_refuse_unreviewed_changes(tmp_path):
    data = tmp_path / 'data'
    shutil.copytree(ROOT / 'data/series', data / 'series')
    shutil.copytree(ROOT / 'data/panels', data / 'panels')
    shutil.copy(ROOT / 'data/catalog.json', data)
    for name in ('retail-history', 'retail-combined', 'retail-tables', 'historical-checks', 'fiscal-history'):
        shutil.copytree(ARCHIVE / name, data / 'archive' / name)
    shutil.copy(ARCHIVE / 'retail-edits.json', data / 'archive')
    assert not backfill(tmp_path)
    assert not any(ingest(tmp_path)[0].values())
    p = data / 'series/nbs-retail-total.json'
    original = p.read_bytes()
    doc = read(p)
    row = next(r for r in doc['observations'] if r['period'] == '2019-08')
    row['ytd'] = None
    p.write_text(json.dumps(doc))
    assert backfill(tmp_path, apply=True) == {'fields': 1}
    assert read(p) == json.loads(original)
    row['ytd'] = 0
    p.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match='disagrees'):
        backfill(tmp_path, apply=True)
    assert read(p) == doc
    p.write_bytes(original)
    (data / 'archive/retail-history/2019-08.html').write_bytes(b'changed')
    with pytest.raises(ValueError, match='checksum'):
        backfill(tmp_path, apply=True)
    assert p.read_bytes() == original


@pytest.mark.parametrize('sid,period,changed', [
    ('nbs-retail-rural', '2013-05', 2502.5),
    ('nbs-retail-above-quota-catering', '2020-03', 390),
])
def test_review_rejects_drift_even_within_published_precision(sid, period, changed):
    from pipeline.archive import retail_review
    from pipeline.dashboard import release_urls

    series = {p.stem: read(p) for p in (ROOT / 'data/series').glob('nbs-retail-*.json')}
    row = next(r for r in series[sid]['observations'] if r['period'] == period)
    row['m'] = changed
    with pytest.raises(ValueError, match='unexpected current value'):
        retail_review(ARCHIVE, release_urls(), series)


def test_bilingual_daily_goods_and_conflicting_captions():
    from lxml import html
    from pipeline.dashboard import release_urls

    event = next(r for r in read(ARCHIVE / 'reader.json')['events'] if r['id'] == 'retail_labels')
    assert event['comparison_url'] == release_urls()['retail']['2019-07']

    def cells(path, label):
        root = html.fromstring(path.read_text())
        rows = [[''.join(c.text_content().split()) for c in row.xpath('./td|./th')]
                for row in root.xpath('//table//tr')]
        return {tuple(r[1:5]) for r in rows if r and r[0] == label}

    en = ARCHIVE / 'statements/retail_labels.html'
    zh = ARCHIVE / 'retail-history/2019-07.html'
    assert cells(en, 'Commodities') == cells(zh, '日用品类') == {('462', '13.0', '3294', '13.9')}
    prefix = 'OfWhich:RetailSalesoftheEnterprises(units)'
    assert cells(en, prefix + 'aboveDesignatedSize') == cells(zh, '其中：除汽车以外的消费品零售额') == {
        ('30017', '8.8', '206136', '9.2')}
    assert cells(en, prefix + 'excludingautomobiles') == cells(zh, '其中：限额以上单位消费品零售额') == {
        ('11412', '2.9', '82446', '4.6')}
