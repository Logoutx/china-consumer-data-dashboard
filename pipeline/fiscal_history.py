"""Backfill cumulative fiscal observations from checksum-verified MOF releases."""
from __future__ import annotations
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from pipeline.fiscal import FIELDS

TAXES = tuple((k for k in FIELDS if k != 'mof-land-transfer-revenue'))
TOTAL = 'mof-real-estate-tax-total'


class Text(HTMLParser):

    def __init__(self):
        super().__init__()
        self.parts = []
        self.title = []
        self.in_title = False
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.hidden += 1
        if tag == 'title':
            self.in_title = True

    def handle_endtag(self, tag):
        if tag in ('script', 'style') and self.hidden:
            self.hidden -= 1
        if tag == 'title':
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)
        if not self.hidden:
            self.parts.append(data)

def parse_release(raw, period):
    """Extract only values belonging to the report's cumulative revenue period."""
    year, month = map(int, period.split('-'))
    if year < 2018 and month not in (2, 3, 6, 9, 12):
        raise ValueError(f'{period}: monthly-only historical release')
    source = raw.decode('utf-8')
    pub = re.search(
        r'''<meta\s+name=["']PubDate["']\s+content=["'](\d{4})-(\d{2})-\d{2}''',
        source,
        re.I,
    )
    if not pub or not year * 12 + month <= int(pub.group(1)) * 12 + int(pub.group(2)) <= year * 12 + month + 3:
        raise ValueError(f'{period}: invalid publication date')
    p = Text()
    p.feed(source)
    title = ''.join(''.join(p.title).split())
    text = ''.join(''.join(p.parts).split()).replace('—', '-').replace('－', '-')
    span = {2: '1-2月', 3: '一季度', 6: '上半年', 9: '前三季度', 12: ''}.get(month, f'{month}月')
    titles = {f'{year}年{span}财政收支情况', f'{year}年{month}月财政收支情况'}
    if title not in titles:
        raise ValueError(f'{period}: title mismatch: {title}')
    section = text.split('一般公共预算收入情况', 1)[-1].split('一般公共预算支出情况', 1)[0]
    scope = [f'1-{month}月', {3: '一季度', 6: '上半年', 9: '前三季度', 12: f'{year}年'}.get(month, '')]
    scope = [x for x in scope if x]
    tax_at = min(
        (section.find(label) for label in FIELDS.values() if section.find(label) >= 0),
        default=-1,
    )
    if tax_at < 0:
        raise ValueError(f'{period}: no supported fields')
    before = section[:tax_at]
    if not any((s in before for s in scope)):
        raise ValueError(f'{period}: cumulative tax span missing')
    if year < 2018 and month in (3, 6, 9):
        heading = re.search(r'(1-\d+月|\d+月份?)主要收入项目情况', before)
        if not heading or heading.group(1) != f'1-{month}月':
            raise ValueError(f'{period}: cumulative tax heading missing or monthly')
    result = {}
    for key, label in FIELDS.items():
        region = section
        if key not in TAXES:
            land = re.search('政府性基金(?:预算)?收入情况(.*?)政府性基金(?:预算)?支出情况', text)
            if not land:
                continue
            region = land.group(1)
            if not any((s in region for s in scope)):
                continue
        pat = (
            re.escape(label)
            + r'([\d,，]+(?:\.\d+)?)亿元'
            + r'(?:[,，](?:(?:同比|比上年同期|比上年)(增长|下降)(\d+(?:\.\d+)?)%))?'
        )
        matches = set()
        for value, direction, change in re.findall(pat, region):
            amount = float(value.replace(',', '').replace('，', ''))
            growth = (-1 if direction == '下降' else 1) * float(change) if direction else None
            matches.add((amount, growth))
        if key == 'mof-land-transfer-revenue':
            for direction, change in re.findall(re.escape(label) + r'(增长|下降)(\d+(?:\.\d+)?)%', region):
                matches.add((None, (-1 if direction == '下降' else 1) * float(change)))
        if not matches and re.search(re.escape(label) + '[\\d,，]+(?:\\.\\d+)?亿元', region):
            raise ValueError(f'{period}: unsupported value format for {label}')
        if len(matches) > 1:
            raise ValueError(f'{period}: ambiguous {label}: {matches}')
        if matches:
            value, yoy = next(iter(matches))
            if yoy is None and re.search(re.escape(label) + '[\\d,，]+(?:\\.\\d+)?亿元[,，]与(?:去年|上年)同期持平', region):
                yoy = 0.0
            result[key] = (value, yoy)
    return result

def ingest(root):
    root = Path(root)
    archive = root / 'data/archive/fiscal-history'
    manifest = json.loads((archive / 'manifest.json').read_text(encoding='utf-8'))
    if len({x['period'] for x in manifest}) != len(manifest):
        raise ValueError('duplicate period')
    files = {k: root / f'data/series/{k}.json' for k in (*FIELDS, TOTAL)}
    docs = {k: json.loads(p.read_text(encoding='utf-8')) for k, p in files.items()}
    additions = {k: 0 for k in files}
    mismatches = []
    for item in manifest:
        period = item['period']
        name = item['file']
        url = item['url']
        if not re.fullmatch('\\d{4}-(?:0[1-9]|1[0-2])', period) or name != period + '.html':
            raise ValueError('invalid period or file')
        if not re.fullmatch('https://gks\\.mof\\.gov\\.cn/tongjishuju/\\d{6}/t\\d{8}_\\d+\\.htm', url):
            raise ValueError('invalid source URL')
        raw = (archive / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != item['sha256']:
            raise ValueError(f'{period}: checksum mismatch')
        vals = parse_release(raw, period)
        rows = {}
        for key, (value, yoy) in vals.items():
            row = {'period': period}
            if value is not None:
                row['ytd'] = value
            if yoy is not None:
                row['ytd_yoy'] = yoy
            row['src'] = f'mof:fiscal-history:{period}'
            rows[key] = row
        if all(k in vals for k in TAXES):
            rows[TOTAL] = {
                'period': period,
                'ytd': sum(vals[k][0] for k in TAXES),
                'src': f'derived:sum:{period}',
            }
        for k, row in rows.items():
            old = next((x for x in docs[k]['observations'] if x['period'] == period), None)
            if old is None:
                docs[k]['observations'].append(row)
                additions[k] += 1
            else:
                for f in ('ytd', 'ytd_yoy'):
                    if f in row and f in old and (old[f] is not None) and (abs(old[f] - row[f]) > 1e-08):
                        mismatches.append((period, k, f, old[f], row[f]))
    if mismatches:
        raise ValueError(f'existing values differ: {mismatches}')
    for k, doc in docs.items():
        if additions[k]:
            doc['observations'].sort(key=lambda x: x['period'])
            # dump_series changes pre-existing formatting, so preserve existing lines.
            old = files[k].read_text(encoding='utf-8')
            periods = {item['period'] for item in manifest}
            for row in doc['observations']:
                source = row.get('src', '')
                is_history = source.startswith('mof:fiscal-history:')
                is_derived = source.startswith('derived:sum:') and row['period'] in periods
                if not (is_history or is_derived):
                    continue
                if re.search('"period":\\s*"' + re.escape(row['period']) + '"', old):
                    continue
                line = '    ' + json.dumps(row, ensure_ascii=False)
                matches = list(re.finditer('(?m)^    \\{"period": "(\\d{4}-\\d{2})"', old))
                target = next((m for m in matches if m.group(1) > row['period']), None)
                if target:
                    old = old[:target.start()] + line + ',\n' + old[target.start():]
                else:
                    end = re.search('\\n\\s*\\],\\n\\s*"revisions"', old)
                    if not end:
                        raise ValueError(f'{k}: unexpected series layout')
                    old = old[:end.start()] + ',\n' + line + old[end.start():]
            json.loads(old)
            files[k].write_text(old, encoding='utf-8')
    return (additions, mismatches)
if __name__ == '__main__':
    a, m = ingest(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1])
    print('additions', a)
    print('mismatches', len(m))
    for mismatch in m:
        print(*mismatch)
