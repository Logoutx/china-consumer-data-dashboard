from collections import defaultdict
from decimal import Decimal
from pathlib import Path

import pytest

from pipeline.vintages import _parse, retail_vintages

ROOT = Path(__file__).resolve().parents[2]
URL = 'https://www.stats.gov.cn/sj/zxfb/202703/t20270315_123.html'


def page(rows, *, title='2027年1—2月份社会消费品零售总额增长', tables=1):
    body = '<table><tr><td>年份</td><td>月份</td><td>环比增速（%）</td></tr>' + rows + '</table>'
    return f'<meta charset="utf-8"><meta name="PubDate" content="2027/03/15 10:00"><meta name="ArticleTitle" content="{title}"><link rel="canonical" href="{URL}">' + body * tables


def row(year, month, value):
    return f'<tr>{f"<td>{year}年</td>" if year else ""}<td>{month}月</td><td>{value}</td></tr>'


def test_archive_totals_and_revision_changes():
    rows = [r for r in retail_vintages(ROOT) if r['release_date'] <= '2026-12-15']
    assert len(rows) == 365
    assert len({r['release_date'] for r in rows}) == 28
    assert len({r['reference_month'] for r in rows}) == 42
    by_month = defaultdict(list)
    for r in rows:
        assert isinstance(r['html_table'], int) and isinstance(r['table_row_including_header'], int)
        assert all(isinstance(v, str) for k, v in r.items() if k not in ('html_table', 'table_row_including_header'))
        by_month[r['reference_month']].append(Decimal(r['retail_mom_sa_pct']))
    flips = [(month, a, b) for month, values in by_month.items() for a, b in zip(values, values[1:]) if a * b < 0]
    assert len(flips) == 15 and len({f[0] for f in flips}) == 9
    assert rows[0]['retail_mom_sa_pct'] == '0.01'


def test_parse_variable_window_missing_and_canonical(tmp_path):
    path = tmp_path / 'release.html'
    path.write_text(page(row(2026, 12, '0.10') + row(2027, 1, '—') + row(None, 2, '-0.00'), tables=2))
    published, period, source, _, (number, values) = _parse(path, 'https://www.stats.gov.cn/sj/zxfb/202703/t20270315_999.html')
    assert (published, period, source, number) == ('2027-03-15', '2027-02', URL, 1)
    assert values == [('2026-12', '0.10', 2), ('2027-01', '—', 3), ('2027-02', '-0.00', 4)]


@pytest.mark.parametrize('rows', [
    row(2027, 1, '0.1') + row(None, 1, '0.2'),
    row(2026, 12, '0.1') + row(None, 2, '0.2'),
    row(2026, 1, '0.1') + row(None, 2, '0.2'),
    row(2027, 1, 'unknown') + row(None, 2, '0.2'),
    row(None, 1, '0.1') + row(None, 2, '0.2'),
])
def test_malformed_rows_fail(tmp_path, rows):
    path = tmp_path / 'release.html'
    path.write_text(page(rows))
    with pytest.raises(ValueError):
        _parse(path)


def test_disagreeing_tables_fail(tmp_path):
    path = tmp_path / 'release.html'
    a = page(row(2027, 1, '0.1') + row(None, 2, '0.2'))
    b = page(row(2027, 1, '0.1') + row(None, 2, '0.3'))
    path.write_text(a + b[b.index('<table>'):])
    with pytest.raises(ValueError, match='disagree'):
        _parse(path)


def test_discovery_deduplicates_fetches_and_rejects_conflicts(tmp_path):
    import json

    archive = tmp_path / 'data/archive'
    for name in ('retail-tables', 'retail-combined', 'nbs-retail'):
        (archive / name).mkdir(parents=True)
    (archive / 'retail-tables/urls.json').write_text(json.dumps({}))
    (archive / 'retail-combined/sources.json').write_text(json.dumps({}))
    folder = archive / 'nbs-retail'
    content = page(row(2027, 1, '0.1') + row(None, 2, '0.20'))
    (folder / '2027-03-15_first.html').write_text(content)
    second = folder / '2027-03-20_copy_abcdef.html'
    second.write_text(content)
    assert len(retail_vintages(tmp_path)) == 2
    second.write_text(content.replace('0.20', '0.21'))
    with pytest.raises(ValueError, match='conflicting copies'):
        retail_vintages(tmp_path)
    second.write_text('<html>broken</html>')
    with pytest.raises(ValueError, match='PubDate'):
        retail_vintages(tmp_path)
