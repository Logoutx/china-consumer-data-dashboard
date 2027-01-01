"""Replay archived retail tables and derive comparable web metrics from the inputs."""
import json
import re
from pathlib import Path

from lxml import html
from pipeline.normalize import dump_series, load_field_map

DATA = Path(__file__).resolve().parents[1] / 'data'
ARCHIVE = DATA / 'archive'
FIELDS = ['m', 'm_yoy', 'ytd', 'ytd_yoy']
ONLINE = 'nbs-retail-online-goods'
SHARE = 'nbs-retail-online-share'


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def extract(path, period):
    doc = html.fromstring(path.read_text())
    year, month = map(int, period.split('-'))
    title = ''.join(doc.xpath('//title/text()|//h1//text()|//h2//text()')).strip()
    mapping = load_field_map()['nbs-retail']
    table = next(t for t in doc.xpath('//table') if '餐饮收入' in t.text_content())
    rows = [[''.join(e.text_content().split()) for e in r.xpath('./td|./th')]
            for r in table.xpath('.//tr')]
    if str(year) not in title or not any(r and r[-1].endswith(f'{month}月') for r in rows[:3]):
        raise ValueError((period, title, rows[0]))
    for row in rows:
        if len(row) != (3 if month == 2 else 5):
            continue
        key = re.sub('^其中[：:]?', '', row[0]).replace('实物商品网上零售额', '网上商品零售额')
        if key in ('商品零售', '限额以上单位商品零售'):
            key += '额'
        if key not in mapping:
            continue
        vals = row[1:] * (2 if month == 2 else 1)
        yield mapping[key], {f: float(v) for f, v in zip(FIELDS, vals) if v not in ('-', '—', '')}


def update(s, period, values, src, replace=False):
    obs = s['observations']
    o = next((r for r in obs if r['period'] == period), None)
    if o is None:
        o = {'period': period}
        obs.append(o)
    for f, v in values.items():
        old = o.get(f)
        if old is not None and old != v:
            if not replace and f in ('m', 'ytd') and abs(old - v) <= .51:
                continue  # retain extra precision when the release rounds to whole units
            if not replace:
                raise ValueError((s['id'], period, f, old, v))
            s['revisions'].append(dict(period=period, measure=f, old=old, new=v,
                                       revised_on=None, source=src))
        o[f] = v
    o['src'] = src
    if period.endswith('-02'):
        o.update(span=2, flags=['jan_feb'])


def reconcile(series, archive=ARCHIVE):
    releases = read(archive / 'retail-tables/earlier.json') | read(archive / 'retail-tables/urls.json')
    for p, url in releases.items():
        rows = dict(extract(archive / 'retail-tables' / (p + '.html'), p))
        if len(rows) != 26:
            raise ValueError((p, len(rows)))
        for sid, fields in rows.items():
            update(series[sid], p, fields, 'rel:' + url.split('/t')[-1][:8], sid == 'nbs-retail-auto')
    goods, share = series[ONLINE], series[SHARE]
    for file in sorted((archive / 'retail-combined').glob('20??-03-*_jan-feb*.html')):
        if file.stem >= '2015-02':
            period = file.name[:4] + '-02'
            fields = dict(extract(file, period))[ONLINE]
            update(goods, period, fields, 'rel:' + file.name[:10].replace('-', ''), True)
    num = {r['period']: r for r in goods['observations']}
    den = {r['period']: r for r in series['nbs-retail-ex-auto']['observations']}
    share.update(unit_zh='%', unit_en='%', decimals=2,
                 coverage_note_zh='网上商品零售额除以同期除汽车以外的消费品零售额。')
    for p, row in sorted(num.items()):
        month = int(p[-2:])
        prev = num.get(p[:5] + f'{month-1:02}', {})
        derived = row.get('src') == 'derived:single_from_ytd'
        if month > 2 and (derived or row.get('m') is None):
            if row.get('ytd') is not None and prev.get('ytd') is not None:
                update(goods, p, {'m': round(row['ytd'] - prev['ytd'], 2)}, 'derived:single_from_ytd', True)
            elif derived:
                raise ValueError(f'{p}: missing input for monthly difference')
        if p not in den:
            continue
        ratios = {k: round(100 * row[k] / den[p][k], 2) for k in ('m', 'ytd')
                  if row.get(k) is not None and den[p].get(k)}
        if ratios:
            update(share, p, ratios, 'derived:ratio', True)
    for s in series.values():
        s['observations'].sort(key=lambda r: r['period'])


def sync_catalog(data=DATA):
    """Keep registry coverage and base units aligned with the actual series files."""
    path = data / 'catalog.json'
    lines = path.read_text().splitlines()
    for i, line in enumerate(lines):
        if '"file": "data/' not in line:
            continue
        entry = json.loads(line.strip().rstrip(','))
        doc = read(data.parent / entry['file'])
        periods = doc.get('periods') or [r['period'] for r in doc['observations']]
        entry.update(start=periods[0], latest=periods[-1])
        if entry['id'] == SHARE:
            entry.update(unit_zh='%', unit_en='%', decimals=2)
        if entry['id'].startswith('nbs-gdp-contribution'):
            entry['unit_en'] = '%'
        lines[i] = '    ' + json.dumps(entry, ensure_ascii=False) + (',' if line.endswith(',') else '')
    path.write_text('\n'.join(lines) + '\n')


def main():
    files = {p.stem: p for p in (DATA / 'series').glob('nbs-retail-*.json')}
    series = {k: read(p) for k, p in files.items()}
    reconcile(series)
    for k, path in files.items():
        if series[k] != read(path):
            path.write_text(dump_series(series[k]))
    sync_catalog()


if __name__ == '__main__':
    main()
