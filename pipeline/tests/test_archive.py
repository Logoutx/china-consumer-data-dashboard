import hashlib
import json
from pathlib import Path
import shutil

import pytest

from pipeline.archive import compile_archive, cross_listings, issuer_reports, paragraph_hash, release_events

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / 'data/archive'


@pytest.fixture
def issuer_directory(tmp_path):
    for name in ('issuer-sales.json', 'issuer-quarters.json'):
        shutil.copyfile(ARCHIVE / name, tmp_path / name)
    return tmp_path


def test_cross_listings_keep_matching_documents_from_one_origin():
    claim = dict(origin='sample-issuer', date='2026-03-02', period='2026-02',
                 basis='ytd', scope='group', definition='consolidated',
                 unit='vehicles', span=2, amount='12000', yoy='5.0',
                 url='https://provenance.example/announcement')
    second = dict(claim, date='2026-03-04', url='https://filing.example/exhibit')
    unrelated = dict(second, origin='sample-registry', scope='national', amount='18000')
    cross_listings([claim, second, unrelated])
    assert claim['url'] != second['url']


@pytest.mark.parametrize(('field', 'value', 'finding'), [
    ('amount', '12001', 'amount'),
    ('yoy', '5.1', 'yoy'),
    ('scope', 'domestic', 'amount'),
])
def test_cross_listings_requires_review_when_one_origin_disagrees(field, value, finding):
    first = dict(origin='sample-issuer', date='2026-03-02', period='2026-02',
                 basis='ytd', scope='group', definition='consolidated',
                 unit='vehicles', span=2, amount='12000', yoy='5.0',
                 url='https://provenance.example/announcement')
    second = dict(first, date='2026-03-04', url='https://filing.example/exhibit')
    second[field] = value
    with pytest.raises(ValueError, match=f'review required: sample-issuer {finding}'):
        cross_listings([first, second])


def test_issuer_reports_preserve_each_venue_and_its_source(issuer_directory):
    records = issuer_reports(issuer_directory)
    assert len({(row['issuer'], row['quarter'], row['venue']) for row in records}) == len(records) == 32
    for group, basis, issuer in (('sales', 'ytd', '002594'), ('quarters', 'quarter', '09866')):
        originals = json.loads((issuer_directory / f'issuer-{group}.json').read_text())
        compiled = [row for row in records if row['issuer'] == issuer]
        assert compiled == [dict(row, issuer=issuer, basis=basis, unit='辆') for row in originals]


@pytest.mark.parametrize(('mutation', 'error'), [
    ('missing', 'missing filing status'),
    ('duplicate', 'duplicate or invalid filing slot'),
    ('tamper', 'review required'),
    ('host', 'filing host mismatch'),
])
def test_issuer_reports_rejects_incomplete_or_inconsistent_filing_sets(issuer_directory, mutation, error):
    path = issuer_directory / 'issuer-quarters.json'
    rows = json.loads(path.read_text())
    if mutation == 'missing':
        rows.pop()
    elif mutation == 'duplicate':
        rows.append(rows[0].copy())
    elif mutation == 'tamper':
        rows[0]['amount'] += 1
    else:
        rows[0]['url'] = rows[1]['url']
    path.write_text(json.dumps(rows), encoding='utf-8')
    with pytest.raises(ValueError, match=error):
        issuer_reports(issuer_directory)


def test_paragraph_hash_ignores_line_wrap_and_detects_changed_statement():
    text = 'The agency paused publication for one series.'
    wrapped = '\n  The agency paused\r\n publication\tfor one series.\u00a0  '
    changed = 'The agency paused publication for two series.'
    assert paragraph_hash(text) == paragraph_hash(wrapped)
    assert paragraph_hash(text) != paragraph_hash(changed)


def test_release_events_compare_previous_usable_observations_of_the_same_month():
    def cell(month, published, value):
        return dict(reference_month=month, release_date=published, retail_mom_sa_pct=value,
                    report_period_end=month, source_url='https://stats.example/' + published)

    first, second, third = '2026-02-15', '2026-03-15', '2026-04-15'
    events = list(release_events([
        cell('2026-01', third, '-0.2'),
        cell('2026-01', first, '0.2'),
        cell('2025-12', first, '-0.3'),
        cell('2026-01', second, '—'),
        cell('2025-12', third, '0.3'),
    ]))
    assert [event['date'] for event in events] == [first, second, third]
    assert '0 个数值有变化，0 个由正转负或由负转正' in events[1]['note']
    assert '1 个数值有变化，1 个由正转负或由负转正' in events[2]['note']
    assert events[2]['id'] == f'retail-{third}'
    assert events[2]['url'] == f'https://stats.example/{third}'


@pytest.mark.parametrize('missing_field', [None, 'quote', 'paragraph_sha256'])
def test_confirmed_suspension_requires_cited_paragraph(tmp_path, monkeypatch, missing_field):
    directory = tmp_path / 'data/archive'
    directory.mkdir(parents=True)
    quote = 'The agency suspended the indicator.'
    body = f'<html><body><p>{quote}</p></body></html>'.encode()
    (directory / 'statements').mkdir()
    (directory / 'statements/paused.html').write_bytes(body)
    event = dict(id='paused', date='2026-03-15', kind='确认停发',
                 sha256=hashlib.sha256(body).hexdigest(), xpath='/html/body/p',
                 url='https://stats.example/notice', quote=quote, paragraph_sha256=paragraph_hash(quote))
    if missing_field:
        event.pop(missing_field)
    surveys = {'registry': {'url': 'https://stats.example/registry'},
               'method': {'url': 'https://stats.example/method'}}
    (directory / 'reader.json').write_text(
        json.dumps({'auto': [], 'survey': surveys, 'events': [event]}), encoding='utf-8',
    )
    monkeypatch.setattr('pipeline.archive.retail_vintages', lambda _: [])
    monkeypatch.setattr('pipeline.archive.issuer_reports', lambda _: [])
    if missing_field:
        with pytest.raises(ValueError, match='suspension needs cited evidence'):
            compile_archive(tmp_path, [], {}, {})
    else:
        assert compile_archive(tmp_path, [], {}, {})['events'] == [event]
        (directory / 'statements/paused.html').write_bytes(body + b' ')
        with pytest.raises(ValueError, match='checksum mismatch'):
            compile_archive(tmp_path, [], {}, {})


def test_disagreement_requires_explicit_review_of_both_documents(issuer_directory):
    path = issuer_directory / 'issuer-quarters.json'
    rows = json.loads(path.read_text())
    rows[0]['amount'] += 1
    for row in rows:
        if row['quarter'] == rows[0]['quarter']:
            row.update(status='unresolved', review_note='Two source amounts differ.')
    path.write_text(json.dumps(rows))
    open_items = [r for r in issuer_reports(issuer_directory) if r['status'] == 'unresolved']
    assert len({r['amount'] for r in open_items}) == 2


def test_backfill_retains_the_dated_gap_event(monkeypatch):
    catalog = json.loads((ARCHIVE / 'reader.json').read_text())
    series = {e['series']: {'observations': []} for e in catalog['events'] if e.get('series')}
    monkeypatch.setattr('pipeline.archive.retail_vintages', lambda _: [])

    def event():
        return next(e for e in compile_archive(ROOT, [], {}, series)['events'] if e['id'] == 'express')

    before = event()
    assert not before['now_present']
    series[before['series']]['observations'].append({'period': before['period']})
    assert event() == dict(before, now_present=True)
