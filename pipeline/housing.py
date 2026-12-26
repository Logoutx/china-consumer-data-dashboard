"""Ingest archived NBS 70-city releases: python -m pipeline.housing [repository]."""
from __future__ import annotations
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from decimal import Decimal

class Tables(HTMLParser):
    def __init__(self):
        super().__init__(); self.tables = []; self.depth = 0; self.cell = None
    def handle_starttag(self, tag, attrs):
        if tag == 'table':
            self.depth += 1
            if self.depth == 1: self.rows = []
        if self.depth == 1 and tag == 'tr': self.row = []
        if self.depth == 1 and tag in ('td', 'th'): self.cell = []
    def handle_data(self, data):
        if self.cell is not None: self.cell.append(data)
    def handle_endtag(self, tag):
        if self.depth == 1 and tag in ('td', 'th') and self.cell is not None:
            self.row.append(''.join(self.cell).strip()); self.cell = None
        if self.depth == 1 and tag == 'tr': self.rows.append(self.row)
        if tag == 'table':
            if self.depth == 1: self.tables.append(self.rows)
            self.depth -= 1

def parse_release(raw, period, cities):
    html = raw.decode('utf-8')
    year, month = map(int, period.split('-'))
    if not re.search(fr'{year}年{month}月份70个大中城市商品住宅销售价格变动情况', html):
        raise ValueError(f'{period}: title mismatch')
    parser = Tables(); parser.feed(html)
    if len(parser.tables) < 2: raise ValueError('missing price tables')
    result = {}
    for metric, table in zip(('new_home', 'resale_home'), parser.tables[:2]):
        if len(table) != 37 or len(table[0]) != 8 or table[0][0] != '城市' or table[0][4] != '城市':
            raise ValueError(f'{period}: unexpected table shape')
        values = {}
        for row in table[2:]:
            if len(row) != 8: raise ValueError(f'{period}: malformed row')
            for offset in (0, 4):
                city = ''.join(row[offset].split())
                if city not in cities or city in values: raise ValueError(f'{period}: unexpected or duplicate city {city}')
                vals = [Decimal(row[offset + k]) - 100 for k in (1, 2)]
                if not all(v.is_finite() and -20 <= v <= 20 for v in vals): raise ValueError('invalid index')
                values[city] = tuple(float(v) for v in vals)
        if set(values) != set(cities): raise ValueError(f'{period}: incomplete city set')
        result[metric] = values
    return result

def write_json(path, obj):
    text = json.dumps(obj, ensure_ascii=False, indent=2) + '\n'
    # Preserve the repository's compact scalar arrays and observation rows.
    text = re.sub(r'\[\n\s+((?:(?:-?\d+(?:\.\d+)?|null|"[^"\n]*")\s*,?\s*)+)\]', lambda m: '[' + ' '.join(m.group(1).split()) + ']', text)
    text = re.sub(r'\{\n\s+"period": "([^"]+)",\n\s+"m": ([^,\n]+),(?:\n\s+"m_yoy": ([^,\n]+),)?\n\s+"src": "([^"]+)"\n\s+\}', lambda m: '{"period": "%s", "m": %s,%s "src": "%s"}' % (m[1], m[2], ' "m_yoy": '+m[3]+',' if m[3] else '', m[4]), text)
    path.write_text(text, encoding='utf-8')

def ingest(root):
    archive = root / 'data/archive/housing'
    manifest = json.loads((archive / 'manifest.json').read_text())
    panel_path = root / 'data/panels/nbs-70city-price.json'
    panel = json.loads(panel_path.read_text()); cities = panel['dimensions']['city']
    if len(cities) != 70 or len(set(cities)) != 70: raise ValueError('invalid panel city set')
    series = {}
    for kind in ('newhome', 'resale'):
        for typ in ('mom', 'up-count'):
            path = root / f'data/series/nbs-70city-{kind}-{typ}.json'
            series[(kind, typ)] = (path, json.loads(path.read_text()))
    for record in manifest:
        period = record['period']; raw = (archive / record['file']).read_bytes()
        if hashlib.sha256(raw).hexdigest() != record['sha256']: raise ValueError(f'{period}: checksum mismatch')
        parsed = parse_release(raw, period, cities)
        if period in panel['periods']:
            index = panel['periods'].index(period)
            for city in cities:
                for metric in ('new_home', 'resale_home'):
                    if tuple(panel['cells'][city][metric][k][index] for k in ('m','m_yoy')) != parsed[metric][city]:
                        raise ValueError(f'{period}: existing panel value differs')
        else:
            if period <= panel['periods'][-1]: raise ValueError(f'{period}: non-append period')
            panel['periods'].append(period)
            for city in cities:
                for metric in ('new_home', 'resale_home'):
                    for key, value in zip(('m', 'm_yoy'), parsed[metric][city]): panel['cells'][city][metric][key].append(value)
        for kind, metric in (('newhome','new_home'), ('resale','resale_home')):
            for typ in ('mom','up-count'):
                data = series[(kind,typ)][1]; obs = data['observations']
                vals = list(parsed[metric].values())
                if typ == 'mom':
                    row = {'period':period,'m':round(sum(v[0] for v in vals)/70,2),'m_yoy':round(sum(v[1] for v in vals)/70,2),'src':f'derived:mean:{period}'}
                else: row = {'period':period,'m':sum(v[0] > 0 for v in vals),'src':f'derived:count:{period}'}
                existing = next((o for o in obs if o['period'] == period), None)
                if existing is not None and existing != row: raise ValueError(f'{period}: existing series differs')
                if existing is None:
                    if period <= obs[-1]['period']: raise ValueError(f'{period}: non-append series')
                    obs.append(row)
    write_json(panel_path, panel)
    for path, data in series.values(): write_json(path, data)

if __name__ == '__main__': ingest(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1])
