"""Compile the public archive. Observations, edits and publisher statements stay distinct."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

from lxml import html

from pipeline.evidence import classify, gap
from pipeline.vintages import retail_vintages


def paragraph_hash(text: str) -> str:
    """Fingerprint statement text without template or layout whitespace."""
    return hashlib.sha256(''.join(text.split()).encode()).hexdigest()


def _read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def _source(url):
    parts = urlsplit(url)
    if parts.scheme != 'https' or not parts.hostname or parts.username or parts.password:
        raise ValueError('Expected a public HTTPS source')


def cross_listings(rows):
    """Keep each document. Compare independently reported levels and rates within an event."""
    by_origin = {}
    for r in rows:
        date.fromisoformat(r['date'])
        _source(r['url'])
        prior = by_origin.setdefault(r['origin'], r)
        if prior is r:
            continue
        for field in ('amount', 'yoy'):
            a, b = (dict(c, value=c[field], measure=field) for c in (prior, r))
            if classify(a, b) not in ('agreement', 'duplicate'):
                raise ValueError(f"review required: {r['origin']} {field}")


def coverage(metrics, links):
    """Count visible rows, withholding and period-link availability by year."""
    records = []
    for m in metrics:
        years = defaultdict(lambda: dict(rows=0, linked=0, held=0))
        for r in m['rows']:
            period = r['p']
            year = years[period[:4]]
            year['rows'] += 1
            year['linked'] += int(bool(links.get(m['topic'], {}).get(period)))
        for period in m['held']:
            years[period[:4]]['held'] += 1
        for year, counts in sorted(years.items()):
            records.append(dict(series=m['id'], year=year, **counts))
    return records


def issuer_reports(directory):
    """Preserve both documents while checking the two instances of each claim."""
    reports = []
    for name, other, issuer, basis in [('sales', 'SZSE', '002594', 'ytd'),
                                       ('quarters', 'SEC', '09866', 'quarter')]:
        records = _read(directory / f'issuer-{name}.json')
        slots = {(f'{year}-Q{q}', venue) for year in (2024, 2025)
                 for q in range(1, 5) for venue in ('HKEX', other)}
        seen = {}
        for r in records:
            key = (r['quarter'], r['venue'])
            if key not in slots or not r['locator']:
                raise ValueError('duplicate or invalid filing slot')
            slots.remove(key)
            if r['status'] in ('verified', 'unresolved'):
                _source(r['url'])
                allowed = {'HKEX': ('www1.hkexnews.hk', 'www.hkexnews.hk'),
                           'SZSE': ('static.cninfo.com.cn',),
                           'SEC': ('www.sec.gov',)}
                if urlsplit(r['url']).hostname not in allowed[r['venue']]:
                    raise ValueError('filing host mismatch')
                if type(r['amount']) is not int or r['amount'] < 0:
                    raise ValueError('unknown filing amount')
                if r['status'] == 'unresolved' and not r.get('review_note', '').strip():
                    raise ValueError('unresolved filing requires a review note')
            elif r['status'] != 'unconfirmed' or r['amount'] is not None:
                raise ValueError('invalid filing status')
            prior = seen.setdefault(r['quarter'], r)
            if prior is not r:
                disputed = (prior['amount'] is not None and r['amount'] is not None
                            and prior['amount'] != r['amount'])
                statuses = {prior['status'], r['status']}
                if (disputed and statuses != {'unresolved'}) or (not disputed and 'unresolved' in statuses):
                    raise ValueError(f"review required: {issuer} {r['quarter']}")
            reports.append(dict(**r, issuer=issuer, basis=basis, unit='辆'))
        if slots:
            raise ValueError('missing filing status')
    return reports


def release_events(rows):
    """Compare consecutive appearances of the same month only, never a missing cell."""
    previous, grouped = {}, defaultdict(list)
    for row in rows:
        grouped[row['release_date']].append(row)
    for published, cells in sorted(grouped.items()):
        changed = flips = 0
        for row in cells:
            key = row['reference_month']
            text = row['retail_mom_sa_pct']
            if text in ('-', '—', '–', '－'):
                previous.pop(key, None)
                continue
            value = Decimal(text)
            if key in previous:
                changed += int(previous[key] != value)
                flips += int(previous[key] * value < 0)
            previous[key] = value
        yield dict(id='retail-' + published, date=published, kind='社零发布',
                   title=cells[0]['report_period_end'] + ' · 社零季调环比',
                   note=f'表内共 {len(cells)} 个月。与此前收录的同月数值相比，{changed} 个数值有变化，'
                        f'{flips} 个由正转负或由负转正。只比较两次均有数值的月份。',
                   url=cells[0]['source_url'], locator='国家统计局 · 环比数据修订',
                   period=cells[0]['report_period_end'], series='nbs-retail-total')


def compile_archive(root: Path, metrics, links, series):
    directory = root / 'data/archive'
    catalog = _read(directory / 'reader.json')
    cross_listings(catalog['auto'])
    for source in ('registry', 'method'):
        _source(catalog['survey'][source]['url'])
    events = catalog['events']
    for event in events:
        date.fromisoformat(event['date'])
        _source(event['url'])
        if event.get('comparison_url'):
            _source(event['comparison_url'])
            if not event['id'].isidentifier():
                raise ValueError('invalid comparison identifier')
            raw = (directory / 'statements' / (event['id'] + '.html')).read_bytes()
            if hashlib.sha256(raw).hexdigest() != event['sha256']:
                raise ValueError('comparison file checksum mismatch')
        if event.get('prior_url'):
            _source(event['prior_url'])
        if event.get('series') and event['series'] not in series:
            raise ValueError('unknown event series')
        if event['kind'] == '确认停发' and not (event.get('quote') and event.get('paragraph_sha256')):
            raise ValueError('suspension needs cited evidence')
        if event.get('quote'):
            if not event['id'].isidentifier() or not event.get('xpath'):
                raise ValueError('missing statement anchor')
            raw = (directory / 'statements' / (event['id'] + '.html')).read_bytes()
            if hashlib.sha256(raw).hexdigest() != event['sha256']:
                raise ValueError('statement file checksum mismatch')
            nodes = html.fromstring(raw).xpath(event['xpath'])
            if len(nodes) != 1 or paragraph_hash(nodes[0].text_content()) != event['paragraph_sha256']:
                raise ValueError('statement paragraph mismatch')
            if event['quote'] not in nodes[0].text_content():
                raise ValueError('statement quote mismatch')
        # A later backfill changes the current annotation, never the dated event.
        if event['kind'] == '待核缺期':
            observed = any(o['period'] == event['period'] for o in series[event['series']]['observations'])
            event['now_present'] = gap(True, observed) == 'present'
    vintages = retail_vintages(root)
    events.extend(release_events(vintages))
    events.sort(key=lambda e: (e['date'], e['id']), reverse=True)
    edits = [dict(series=sid, **edit) for sid, item in series.items() for edit in item.get('revisions', [])]
    return dict(**catalog, vintages=vintages, edits=edits, coverage=coverage(metrics, links),
                filings=issuer_reports(directory))


def retail_review(directory, links, series):
    """Recheck the frozen queue and reviewed edits against their archived cells."""
    from pipeline.audit.html_archive import load_archived_pages, pages_for_src
    from pipeline.audit.labels import label_candidates, load_labels
    from pipeline.audit.retail import compare, exact_cell

    pages = load_archived_pages(directory)
    labels = load_labels()
    data = {sid: {o['period']: o for o in s['observations']} for sid, s in series.items()}
    results = []
    checks = _read(directory / 'retail-review.json') + _read(directory / 'retail-edits.json')
    for item in checks:
        sid, period, field = item['series'], item['period'], item['field']
        obs = data[sid][period]
        matched = pages_for_src(pages, obs.get('src'), period, series_id=sid)
        hit = exact_cell(matched, sid, label_candidates(labels[sid]), field)
        if not hit or (period.endswith('-02') and obs.get('span') != 2):
            raise ValueError(f'{sid} {period} missing review evidence')
        page, cell = hit
        status = compare(cell, item['observed'], field)
        if 'status' in item:
            if status != 'different' or Decimal(cell.printed) != Decimal(str(item['printed'])):
                raise ValueError(f'{sid} {period} inconsistent change record')
            status = item['status']
        elif status == 'different':
            raise ValueError(f'{sid} {period} unreviewed discrepancy')
        # Whole-unit precision applies to the publisher comparison only.
        approved = Decimal(cell.printed) if 'status' in item else Decimal(str(item['observed']))
        if obs.get(field) is None or Decimal(str(obs[field])) != approved:
            raise ValueError(f'{sid} {period} unexpected current value')
        results.append(dict(series=sid, period=period, field=field, observed=item['observed'],
                            printed=cell.printed, status=status, url=links['retail'][period],
                            table=cell.table, row=cell.row, column=cell.column,
                            sha256=hashlib.sha256(page.path.read_bytes()).hexdigest()))
    # Only release previously withheld auto rows after checking all four cells.
    sid = 'nbs-retail-auto'
    for period, obs in data[sid].items():
        if period >= '2023-02' or obs.get('span') == 2:
            continue
        matches = pages_for_src(pages, obs.get('src'), period, series_id=sid)
        for field in ('m', 'm_yoy', 'ytd', 'ytd_yoy'):
            hit = exact_cell(matches, sid, label_candidates(labels[sid]), field)
            if not hit or compare(hit[1], obs[field], field) == 'different':
                raise ValueError(f'{period}: unverified historical automobile row')
    return results
