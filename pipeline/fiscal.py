"""Restore fiscal series from the checksum-verified archived official releases."""
from __future__ import annotations
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys

FIELDS = {
    'mof-deed-tax': '契税',
    'mof-property-tax': '房产税',
    'mof-urban-land-use-tax': '城镇土地使用税',
    'mof-land-vat': '土地增值税',
    'mof-farmland-occupation-tax': '耕地占用税',
    'mof-land-transfer-revenue': '国有土地使用权出让收入',
}

class Text(HTMLParser):
    def __init__(self): super().__init__(); self.parts = []
    def handle_data(self, data): self.parts.append(data)

def parse_release(raw, period):
    text = Text(); text.feed(raw.decode('utf-8')); text = ''.join(''.join(text.parts).split())
    year, month = map(int, period.split('-'))
    title = f'{year}年' + ('一季度' if month == 3 else '上半年' if month == 6 else '前三季度' if month == 9 else '' if month == 12 else f'1-{month}月') + '财政收支情况'
    if title not in text: raise ValueError(f'{period}: title mismatch')
    result = {}
    for key, label in FIELDS.items():
        matches = re.findall(re.escape(label) + r'(\d+(?:\.\d+)?)亿元，(?:同比|比上年)(增长|下降)(\d+(?:\.\d+)?)%', text)
        # Some pages contain the same complete article twice. Identical matches are safe.
        unique = set(matches)
        if len(unique) != 1: raise ValueError(f'{period}: missing or ambiguous {label}: {unique}')
        value, direction, change = next(iter(unique))
        result[key] = (float(value), float(change) * (-1 if direction == '下降' else 1))
    return result

def ingest(root, *, historical_periods=frozenset()):
    archive = root / 'data/archive/fiscal'
    manifest = json.loads((archive / 'manifest.json').read_text())
    files = {key: root / f'data/series/{key}.json' for key in (*FIELDS, 'mof-real-estate-tax-total')}
    texts = {key: path.read_text() for key,path in files.items()}
    docs = {key: json.loads(value) for key,value in texts.items()}
    additions = {key: [] for key in files}
    for record in manifest:
        period = record['period']; raw = (archive / record['file']).read_bytes()
        if hashlib.sha256(raw).hexdigest() != record['sha256']: raise ValueError(f'{period}: checksum mismatch')
        values = parse_release(raw, period)
        rows = {key: {'period': period, 'ytd': value, 'ytd_yoy': yoy, 'src': f'mof:fiscal:{period}'} for key,(value,yoy) in values.items()}
        rows['mof-real-estate-tax-total'] = {'period':period, 'ytd':sum(v[0] for k,v in values.items() if k != 'mof-land-transfer-revenue'), 'src':f'derived:sum:{period}'}
        for key, row in rows.items():
            obs = docs[key]['observations']; existing = next((o for o in obs if o['period'] == period), None)
            if existing is not None and any(existing.get(field) != value for field, value in row.items() if field not in ('src',)): raise ValueError(f'{period}: existing {key} differs')
            if existing is None:
                if period not in historical_periods and period <= obs[-1]['period']: raise ValueError(f'{period}: non-append series')
                obs.append(row); obs.sort(key=lambda o: o['period']); additions[key].append(row)
    # Stage all changes in memory before touching any file; preserve historical formatting.
    latest_url = max(manifest, key=lambda record: record['period'])['url']
    for key, rows in additions.items():
        old_url = docs[key]['source']['url']
        texts[key] = texts[key].replace(json.dumps(old_url), json.dumps(latest_url), 1)
        if not rows: continue
        old = texts[key]; match = re.search(r'(\n\s*\],\n\s*"revisions")', old)
        if not match: raise ValueError(f'{key}: unexpected file layout')
        for row in sorted(rows, key=lambda row: row['period']):
            serialized = json.dumps(row, ensure_ascii=False)
            # Locate the first later observation, preserving all existing row bytes.
            candidates = list(re.finditer(r'(?m)^(\s*)\{"period": "(\d{4}-\d{2})"', old))
            target = next ( (m for m in candidates if m.group(2) > row['period']), None )
            if target:
                old = old[:target.start()] + target.group(1) + serialized + ',\n' + old[target.start():]
            else:
                end = re.search(r'(\n\s*\],\n\s*"revisions")', old)
                old = old[:end.start()] + ',\n    ' + serialized + old[end.start():]
        texts[key] = old
        json.loads(texts[key])
    for key in files:
        if files[key].read_text() != texts[key]: files[key].write_text(texts[key], encoding='utf-8')

if __name__ == '__main__': ingest(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1])
