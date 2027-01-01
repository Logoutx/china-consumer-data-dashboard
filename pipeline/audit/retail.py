"""Independent column-level evidence for NBS retail releases."""
from __future__ import annotations

import calendar
import json
from dataclasses import dataclass
from decimal import Decimal
import re

from lxml import html


@dataclass(frozen=True)
class Cell:
    label: str
    printed: str
    table: int
    row: int
    column: int


def _clean(node):
    return ''.join(node.text_content().split())


def _normalize(label):
    label = ''.join(label.split())
    label = re.sub('^其中[：:]?', '', label).replace('企业（单位）', '单位')
    return label.replace('服装鞋帽', '服装、鞋帽')


def _trim_padding(cells, width):
    """Discard surplus blank cells while preserving blank values in declared columns."""
    return cells[:width] if not any(cells[width:]) else cells


def parse_table(path):
    """Validate title year/month and both header rows before indexing any cells."""
    doc = html.fromstring(path.read_text(encoding='utf-8'))
    title = ' '.join(_clean(e) for e in doc.xpath('//title|//h1|//h2'))
    if path.parent.name == 'retail-recovery' and path.stem in ('2011-07', '2011-08'):
        month = int(path.stem[-2:])
        if (f'{month}月份消费品市场情况' in title and
                f'2011年{month}月份' in _clean(doc)):
            title = f'2011年{month}月份消费品市场情况'
    match = re.search(r'(\d{4})年(?:(?:1[-—－–])?(\d{1,2})月份?|(上半年|一季度|前三季度))?(?:社会消费品零售总额|消费品市场情况)', title)
    english = re.search(r'TotalRetailSalesofConsumerGoods(?:upby[0-9.]+percent)?in([A-Za-z]+)(\d{4})', title)
    if match:
        year, month = match[1], int(match[2] or {'一季度':3,'上半年':6,'前三季度':9,None:12}[match[3]])
    elif english:
        months = {name: i for i, name in enumerate(calendar.month_name) if i}
        months.update(theFirstThreeMonthsof=3, theFirstFiveMonthsof=5, FirstHalfof=6,
                      theFirstNineMonthsof=9, thefirsttwelvemonth=12)
        if english[1] not in months:
            return None, {}, None
        year, month = english[2], months[english[1]]
    else:
        return None, {}, None
    period = f'{year}-{month:02}'
    combined = month == 2
    expected = ('指标', f'1-{month}月') if combined else ('指标', f'{month}月', f'1-{month}月')
    expected_headers = {expected}
    measures = ['绝对量（亿元）', '同比增长（%）'] * (1 if combined else 2)
    english_edition = not match and english is not None
    if english_edition:
        month_name = calendar.month_name[month]
        abbreviation = month_name[:3]
        expected_headers = {('Item', name, f'Jan-{abbreviation}') for name in (month_name, abbreviation)}
        measures = ['AbsoluteValue(100millionyuan)', 'Y/Y(%)'] * 2
    cells = {}
    for t, table in enumerate(doc.xpath('//table'), 1):
        rows = [[_clean(c) for c in tr.xpath('./td|./th')] for tr in table.xpath('.//tr')]
        for index, header in enumerate(rows[:-1]):
            if english_edition:
                header = _trim_padding(header, 3)
            # A wrong cumulative end month invalidates the table, including its monthly columns.
            if tuple(re.sub('[—－–]', '-', c) for c in header) not in expected_headers:
                continue
            headings = rows[index+1]
            if english_edition:
                headings = _trim_padding(headings, len(measures))
            if month == 12 and headings[-1:] == ['比上年增长（%）']:
                headings = headings[:-1] + ['同比增长（%）']
            if headings != measures:
                continue
            for row, values in enumerate(rows[index+2:], index+3):
                if english_edition:
                    values = _trim_padding(values, 1 + len(measures))
                if path.parent.name == 'retail-recovery' and len(values) == 6 and not values[0]:
                    values = values[1:]
                if len(values) != 1 + len(measures):
                    continue
                label = _normalize(values[0])
                if not label:
                    continue
                for offset, field in enumerate(('m', 'm_yoy', 'ytd', 'ytd_yoy')):
                    col = 2 + (offset % 2 if combined else offset)
                    text = values[col-1]
                    key = label, field
                    cell = Cell(values[0], text, t, row, col)
                    old = cells.setdefault(key, cell)
                    if old is None or old.printed != text:
                        cells[key] = None  # Ambiguous copies cannot verify a figure.
    dates = doc.xpath('//meta[@name="PubDate"]/@content')
    publication = re.sub(r'[^0-9]', '', dates[0][:10]) if dates else None
    if path.parent.name == 'retail-combined':
        source = json.loads((path.parent / 'sources.json').read_text())[period]
        expected_date = source['published_on'].replace('-', '')
        if not path.name.startswith(source['published_on']) or (publication and publication != expected_date):
            raise ValueError(f'{path}: inconsistent January–February date')
        publication = expected_date
    if path.parent.name == 'retail-tables' and not publication:
        sources = json.loads((path.parent / 'earlier.json').read_text())
        citation = re.search(r'/t(\d{8})_', sources.get(period, ''))
        publication = citation[1] if citation else None
    return period, cells, publication


def exact_cell(pages, series, labels, field):
    aliases = {_normalize(label) for label in labels}
    if series in ('nbs-retail-urban', 'nbs-retail-rural'):
        aliases.add('城镇' if series.endswith('-urban') else '乡村')
    if series.startswith('nbs-retail-cat-') or series == 'nbs-retail-auto':
        aliases.update(_normalize(label).removesuffix('类') for label in labels)
    matches = []
    for page in pages:
        for label in aliases:
            key = label, field
            if key in page.retail_cells:
                cell = page.retail_cells[key]
                if cell is None or not re.fullmatch(r'[+-]?\d+(?:\.\d+)?', cell.printed):
                    return None
                matches.append((page, cell))
    if len({c.printed for _, c in matches}) != 1:
        return None
    return matches[0]


def compare(cell, value, field):
    delta = abs(Decimal(str(value)) - Decimal(cell.printed))
    if not delta:
        return 'exact'
    if field in ('m', 'ytd') and cell.printed.isdigit() and delta <= Decimal('0.5'):
        return 'rounding'
    return 'different'
