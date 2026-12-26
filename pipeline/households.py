"""Import the first household table in archived NBS releases, without revisions.

Usage: .venv/bin/python -m pipeline.households [manifest.json]
The manifest must identify period, publication date, source URL, file and SHA-256.
"""
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'data/archive/households'
SERIES = ROOT / 'data/series'
# Exact row labels and positions disambiguate repeated urban/rural labels.
ROWS = [
 ('nbs-income-disposable', '（一）全国居民人均可支配收入'),
 ('nbs-income-disposable-urban', '城镇居民'), ('nbs-income-disposable-rural', '农村居民'),
 ('nbs-income-wage', '工资性收入'), ('nbs-income-business', '经营净收入'),
 ('nbs-income-property', '财产净收入'), ('nbs-income-transfer', '转移净收入'),
 ('nbs-income-median', '（二）全国居民人均可支配收入中位数'),
 ('nbs-income-median-urban', '城镇居民'), ('nbs-income-median-rural', '农村居民'),
 ('nbs-consumption-expenditure', '（三）全国居民人均消费支出'),
 ('nbs-consumption-expenditure-urban', '城镇居民'), ('nbs-consumption-expenditure-rural', '农村居民'),
 ('nbs-consumption-food-tobacco-alcohol', '食品烟酒'), ('nbs-consumption-clothing', '衣着'),
 ('nbs-consumption-housing', '居住'), ('nbs-consumption-household-services', '生活用品及服务'),
 ('nbs-consumption-transport-communication', '交通通信'), ('nbs-consumption-education-culture', '教育文化娱乐'),
 ('nbs-consumption-healthcare', '医疗保健'), ('nbs-consumption-other', '其他用品及服务'),
]

class FirstTable(HTMLParser):
    def __init__(self):
        super().__init__(); self.tables = 0; self.active = False; self.row = None; self.cell = None; self.rows = []
    def handle_starttag(self, tag, attrs):
        if tag == 'table':
            self.tables += 1
            if self.tables == 1: self.active = True
        if self.active and tag == 'tr': self.row = []
        if self.active and tag in ('td', 'th'): self.cell = []
    def handle_data(self, data):
        if self.cell is not None: self.cell.append(data)
    def handle_endtag(self, tag):
        if self.active and tag in ('td', 'th') and self.cell is not None:
            self.row.append(''.join(self.cell).strip()); self.cell = None
        if self.active and tag == 'tr' and self.row is not None:
            self.rows.append(self.row); self.row = None
        if self.active and tag == 'table': self.active = False

def parse_release(raw, period):
    html = raw.decode('utf-8')
    year, quarter = period.split('-Q')
    label = {'1': '一季度', '2': '上半年', '3': '前三季度', '4': ''}[quarter]
    text = re.sub(r'<[^>]+>', '', html)
    if not re.search(year + r'\s*年\s*' + label + r'\s*居民收入和消费支出情况', text) and not (period == '2017-Q1' and '一季度居民收入和消费支出情况' in text and '2017年04月17' in text):
        raise ValueError(f'release title does not match {period}')
    parser = FirstTable(); parser.feed(html)
    if not any(len(r) == 3 and r[0] == '指标' and ('绝对量' in r[1] or '水平' in r[1]) for r in parser.rows[:3]): raise ValueError('unexpected table header')
    numeric_rows = [r for r in parser.rows[1:] if len(r) == 3 and re.fullmatch(r'\d+', r[1])]
    if len(numeric_rows) != len(ROWS): raise ValueError('unexpected household table length')
    result = {}
    for (series, expected), row in zip(ROWS, numeric_rows):
        if re.sub(r'\s+', '', row[0]).replace('(', '（').replace(')', '）').replace('教育文化和娱乐', '教育文化娱乐').replace('交通和通信', '交通通信').replace('其他用品和服务', '其他用品及服务') != expected: raise ValueError(f'unexpected row {row[0]} for {series}')
        match = re.fullmatch(r'(-?\d+(?:\.\d+)?)(?:[（(](-?\d+(?:\.\d+)?)[）)])?', re.sub(r'\s+', '', row[2]))
        if not match: raise ValueError(f'unexpected growth rate: {row}')
        result[series] = (float(row[1]), float(match[1]), float(match[2]) if match[2] is not None else None)
    return result

def prepare(manifest_path, series_dir=SERIES):
    manifest = json.loads(Path(manifest_path).read_text())
    prepared = {}
    for release in manifest['releases']:
        period = release['period']; date = release['published']
        if not re.fullmatch(r'\d{4}-Q[1-4]', period) or not re.fullmatch(r'\d{4}-\d\d-\d\d', date): raise ValueError('invalid period/date')
        if not release['url'].startswith('https://www.stats.gov.cn/'): raise ValueError('not an NBS URL')
        path = Path(manifest_path).parent / release['file']
        if path.parent.resolve() != Path(manifest_path).parent.resolve(): raise ValueError('invalid archive path')
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != release['sha256']: raise ValueError(f'hash mismatch: {path}')
        for name, (value, nominal, real) in parse_release(raw, period).items():
            if name not in prepared:
                path = series_dir / (name + '.json'); original = path.read_text(); doc = json.loads(original)
                if doc['id'] != name: raise ValueError('series ID mismatch')
                prepared[name] = [path, original, doc, []]
            path, original, doc, additions = prepared[name]
            obs = {'period': period, 'ytd': value, 'ytd_yoy': nominal}
            # Preserve field shape of the series, including nullable real growth.
            if 'real_yoy' in doc['observations'][-1]: obs['real_yoy'] = real
            elif real is not None: raise ValueError(f'unexpected real growth in {name}')
            obs['src'] = 'rel:' + date.replace('-', '')
            existing = [o for o in doc['observations'] + additions if o['period'] == period]
            if existing:
                if len(existing) != 1 or existing[0] != obs: raise ValueError(f'conflicting existing observation: {name} {period}')
            else:
                additions.append(obs)
    return prepared

def import_manifest(path, series_dir=SERIES):
    prepared = prepare(path, series_dir)
    changes = []
    for name, (file, original, doc, additions) in prepared.items():
        if not additions: continue
        if any(o['period'] <= doc['observations'][-1]['period'] for o in additions): raise ValueError(f'non-append import: {name}')
        marker = '\n  ],\n  "revisions"'
        if original.count(marker) != 1: raise ValueError(f'unexpected JSON format: {name}')
        rows = ',\n' + ',\n'.join('    ' + json.dumps(o, ensure_ascii=False) for o in additions)
        changes.append((file, original.replace(marker, rows + marker)))
    # All releases and series are validated before the first write.
    for file, content in changes: file.write_text(content)
    return len(changes)

def reconcile(manifest_path, series_dir=SERIES, log_path=None):
    """Explicitly replace conflicting published values and record every replacement."""
    manifest = json.loads(Path(manifest_path).read_text())
    docs = {}
    changes = []
    for release in manifest['releases']:
        file = Path(manifest_path).parent / release['file']; raw = file.read_bytes()
        if hashlib.sha256(raw).hexdigest() != release['sha256']: raise ValueError(f'hash mismatch: {file}')
        if not release['url'].startswith('https://www.stats.gov.cn/'): raise ValueError('not an NBS URL')
        for name, (value, nominal, real) in parse_release(raw, release['period']).items():
            if name not in docs:
                path = series_dir / (name + '.json'); content = path.read_text(); docs[name] = [path, content, json.loads(content)]
            path, content, doc = docs[name]
            matches = [o for o in doc['observations'] if o['period'] == release['period']]
            if len(matches) > 1: raise ValueError(f'duplicate observation: {name} {release["period"]}')
            if not matches:
                new = {'period': release['period'], 'ytd': value, 'ytd_yoy': nominal}
                if 'real_yoy' in doc['observations'][-1]: new['real_yoy'] = real
                new['src'] = 'rel:' + release['published'].replace('-', '')
                later = next((o for o in doc['observations'] if o['period'] > release['period']), None)
                if later is None: raise ValueError(f'no insertion point: {name} {release["period"]}')
                pattern = r'(?m)^    \{[^\n]*"period": "' + re.escape(later['period']) + r'"[^\n]*\}'
                content, count = re.subn(pattern, lambda m: '    ' + json.dumps(new, ensure_ascii=False) + ',\n' + m.group(), content)
                if count != 1: raise ValueError('cannot insert historical row')
                doc['observations'].insert(doc['observations'].index(later), new)
                docs[name][1] = content
                changes.append({'series': name, 'period': release['period'], 'source': release['url'], 'before': None, 'after': new.copy()})
                continue
            old = matches[0]; new = old.copy()
            new['ytd'] = value; new['ytd_yoy'] = nominal
            if 'real_yoy' in old and real is not None: new['real_yoy'] = real
            if new == old: continue
            new['src'] = 'rel:' + release['published'].replace('-', '')
            changes.append({'series': name, 'period': release['period'], 'source': release['url'], 'before': old.copy(), 'after': new.copy()})
            old.update(new)
            pattern = r'(?m)^    \{[^\n]*"period": "' + re.escape(release['period']) + r'"[^\n]*\}'
            row = '    ' + json.dumps(new, ensure_ascii=False)
            content, count = re.subn(pattern, lambda _: row, content)
            if count != 1: raise ValueError(f'cannot locate row: {name} {release["period"]}')
            docs[name][1] = content
    if log_path is None: raise ValueError('correction log required')
    log = Path(log_path)
    if log.exists(): raise ValueError('correction log already exists')
    # Validate every source and replacement before writing anything.
    log.write_text(json.dumps({'corrections': changes}, ensure_ascii=False, indent=2) + '\n')
    for path, content, doc in docs.values(): path.write_text(content)
    return len(changes)

if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--reconcile':
        print(f'Recorded {reconcile(Path(sys.argv[2]), log_path=Path(sys.argv[3]))} corrections')
    else:
        print(f'Updated {import_manifest(Path(sys.argv[1]) if len(sys.argv) > 1 else ARCHIVE / "manifest.json")} series')
