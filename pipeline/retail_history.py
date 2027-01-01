"""Replay reviewed historical NBS retail tables. Dry run unless --apply is set."""
from __future__ import annotations

import argparse
import calendar
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from lxml import html

from pipeline.combined import ALIASES
from pipeline.normalize import dump_series, load_field_map
from pipeline.parsers._util import strip_row_label
from pipeline.reconcile import FIELDS, ONLINE, read, reconcile, sync_catalog

ROOT = Path(__file__).resolve().parents[1]
AUTO = 'nbs-retail-auto'
ENGLISH = {
    'Commodities': 'cat-daily-goods',
    'City': 'urban',
    'AtandBelowCountyLevel': 'rural',
    'OfWhich:OnlineRetailSalesofPhysicalGoods': 'online-goods',
    'TotalRetailSalesofConsumerGoods': 'total',
    'OfWhich:RetailSalesoftheEnterprises(units)aboveDesignatedSize': 'above-quota',
    'CateringServices': 'catering',
    'Ofwhich:IncomeofCateringServicesoftheEnterprises(units)aboveDesignatedSize': 'above-quota-catering',
    'RetailSalesofGoods': 'goods',
    'Ofwhich:IncomeofRetailSalesofGoodsoftheEnterprises(units)aboveDesignatedSize': 'above-quota-goods',
    'Ofwhich:Grain,Oil,Foodstuff': 'cat-grain-food',
    'Beverages,': 'cat-beverage',
    'TobaccoandLiquor': 'cat-tobacco-alcohol',
    'Garments,Footwear,Hats,Knitwear': 'cat-garments',
    'Cosmetics': 'cat-cosmetics',
    'Gold,SilverandJewelry': 'cat-gold-jewelry',
    'SportsandRecreationArticles': 'cat-sports-entertainment',
    'HouseholdAppliancesandAVEquipment': 'cat-household-appliances',
    'TraditionalChineseandWesternMedicines': 'cat-medicine',
    'CulturalandOfficeAppliances': 'cat-cultural-office',
    'Furniture': 'cat-furniture',
    'CommunicationAppliances': 'cat-communication',
    'PetroleumandRelatedProducts': 'cat-petroleum',
    'Automobile': 'auto',
    'BuildingandDecorationMaterials': 'cat-building-materials',
}


def releases(archive):
    history = archive / 'retail-history'
    seen = set()
    for manifest in sorted(history.glob('*.json')):
        for period, record in read(manifest).items():
            if period in seen or not re.fullmatch(r'\d{4}-(?:0[3-9]|1[012])', period):
                raise ValueError(f'duplicate or invalid retail month {period}')
            seen.add(period)
            url = urlsplit(record['url'])
            if url.scheme != 'https' or url.netloc != 'www.stats.gov.cn' or url.query or url.fragment:
                raise ValueError(f'unexpected source {period}')
            path = history / (period + '.html')
            if sha256(path.read_bytes()).hexdigest() != record['sha256']:
                raise ValueError(f'retail checksum mismatch {period}')
            yield period, path, record['url']
    if seen != {p.stem for p in history.glob('*.html')}:
        raise ValueError('unregistered retail release')
    for period, url in read(archive / 'historical-checks/sources.json').items():
        if urlsplit(url).hostname == 'www.stats.gov.cn':
            if period in seen:
                raise ValueError(f'duplicate period {period}')
            yield period, archive / 'historical-checks' / (period + '.html'), url


def extract(path, period, mapping):
    """Read only printed monthly and YTD data with an explicit four-column header."""
    doc = html.fromstring(path.read_text(encoding='utf8'))
    year, month = map(int, period.split('-'))
    title = ''.join(''.join(node.text_content().split()) for node in doc.xpath('//title|//h1|//h2'))
    english_title = ''.join(doc.findtext('.//title', '').split())
    period_names = {3:'theFirstThreeMonthsof', 5:'theFirstFiveMonthsof', 6:'FirstHalfof',
                    9:'theFirstNineMonthsof', 12:'thefirsttwelvemonth'}
    names = {calendar.month_name[month], period_names.get(month)} - {None}
    english = any(re.fullmatch(r'TotalRetailSalesofConsumerGoods(?:upby[0-9.]+percent)?in'
                               + name + str(year), english_title) for name in names)
    if english and period == '2018-04':
        # The document says April but its cumulative header says Jan–Mar.
        return {}
    if not english and (f'{year}年' not in title or not ('社会消费品零售总额' in title or '消费品市场情况' in title)):
        raise ValueError(f'{path}: wrong title')
    copies = []
    for table in doc.xpath('//table'):
        rows = [[''.join(c.text_content().split()) for c in row.xpath('./td|./th')]
                for row in table.xpath('.//tr')]
        header = next((i for i, r in enumerate(rows[:-1]) if len(r) == 3 and r[0] == '指标'
                       and r[1] == f'{month}月' and re.fullmatch(f'1[-—－–]{month}月', r[2])), None)
        if english:
            rows = [r[:-1] if r and not r[-1] else r for r in rows]
            header = next((i for i, r in enumerate(rows[:-1]) if len(r) == 3 and r[0] == 'Item'
                           and r[1] in (calendar.month_name[month], calendar.month_abbr[month])
                           and r[2] == 'Jan-' + calendar.month_abbr[month]), None)
        if header is None:
            continue
        units = rows[header + 1]
        if english:
            if units != ['AbsoluteValue(100millionyuan)', 'Y/Y(%)'] * 2:
                raise ValueError(f'{path}: unrecognized English heading')
        elif units[:3] != ['绝对量（亿元）', '同比增长（%）', '绝对量（亿元）'] or len(units) != 4 or (
                units[3] != '同比增长（%）' and not (month == 12 and units[3] == '比上年增长（%）')):
            raise ValueError(f'{path}: unrecognized measure order')
        values = {}
        for row in rows[header+2:]:
            if len(row) != 5:
                continue
            name = strip_row_label(row[0])
            name = ALIASES.get(name, name)
            sid = mapping.get(name) or mapping.get(name + '类')
            if english:
                sid = 'nbs-retail-' + ENGLISH[name] if name in ENGLISH else None
            if name in ('实物商品网上零售额', '网上商品零售额'):
                sid = ONLINE
            if not sid:
                continue
            fields, numbers = FIELDS, row[1:]
            if sid == ONLINE:
                if numbers[:2] not in (['-', '-'], ['—', '—']):
                    raise ValueError(f'{path}: unexpected online monthly fields')
                fields, numbers = FIELDS[2:], numbers[2:]
            if sid in values or any(not re.fullmatch(r'-?\d+(?:\.\d+)?', cell) for cell in numbers):
                raise ValueError(f'{path}: invalid or duplicate {name} row {row}')
            values[sid] = dict(zip(fields, map(float, numbers)))
        copies.append(values)
    if not copies or any(c != copies[0] for c in copies) or not {AUTO, 'nbs-retail-total'} <= copies[0].keys():
        raise ValueError(f'{path}: incomplete or inconsistent retail tables')
    return copies[0]


def backfill(root=ROOT, *, apply=False):
    data = root / 'data'
    paths = {p.stem: p for p in (data / 'series').glob('nbs-retail-*.json')}
    docs = {sid: read(p) for sid, p in paths.items()}
    index = {sid: {r['period']: r for r in doc['observations']} for sid, doc in docs.items()}
    mapping = load_field_map()['nbs-retail']
    counts = Counter()
    edits = {(r['series'], r['period'], r['field']): r for r in read(data / 'archive/retail-edits.json')}
    for period, path, url in sorted(releases(data / 'archive')):
        for sid, fields in extract(path, period, mapping).items():
            row = index[sid].get(period)
            if row is None:
                row = dict(period=period, src='nbs:retail:' + period)
                docs[sid]['observations'].append(row)
                counts['rows'] += 1
            prior_source = row.get('src')
            for field, value in fields.items():
                old = row.get(field)
                if old is None:
                    counts['fields'] += 1
                    row[field] = value
                elif old != value:
                    if field in ('m', 'ytd') and value.is_integer() and abs(Decimal(str(old)) - Decimal(str(value))) <= Decimal('.5'):
                        continue
                    # A direct release is the source of record for these historical
                    # cells. Retain the old observation and its origin for review.
                    edit = edits.get((sid, period, field))
                    if not edit or (old, value, prior_source) != (edit['observed'], edit['printed'], edit['source']):
                        raise ValueError(f'{sid} {period} {field}: {old} disagrees with {value}')
                    note = ('原库记录标为国家数据，差异原因待核。现按当期发布稿列示。' if edit['status'] == 'unresolved'
                            else '按限额以上单位汽车类当月原表更正库内记录。')
                    docs[sid]['revisions'].append(dict(period=period, measure=field, old=old, new=value,
                        revised_on='2027-01-01', source=url, previous_src=prior_source, note=note))
                    row[field] = value
                    row['src'] = 'nbs:retail:' + period
                    counts['corrections'] += 1
    # Validate the entire batch before writing. This also recomputes dependent shares.
    reconcile(docs, data / 'archive')
    if apply:
        for sid, path in paths.items():
            if docs[sid] != read(path):
                path.write_text(dump_series(docs[sid]), encoding='utf8')
        sync_catalog(data)
    return counts


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    print(dict(backfill(apply=parser.parse_args().apply)))
