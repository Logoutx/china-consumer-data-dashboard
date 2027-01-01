from pathlib import Path

from lxml import html
import pytest

from pipeline.audit.checks.archive_independent_sample import _verify_html
from pipeline.audit.html_archive import load_archived_pages
from pipeline.audit.labels import load_labels


ARCHIVE = Path(__file__).resolve().parents[2] / 'data' / 'archive'
LABELS = load_labels()


@pytest.fixture(scope='module')
def archived_pages():
    return load_archived_pages(ARCHIVE)


def audit_field(pages, series, period, field, value, src, *, span=None, label_entry=None):
    series_id = f'nbs-retail-{series}'
    observation = {'period': period, 'src': src, field: value}
    if span is not None:
        observation['span'] = span
    caliber = 'ytd' if field.startswith('ytd') else 'single'
    finding, = _verify_html(
        pages, {'id': series_id, 'tier': 3}, label_entry or LABELS[series_id], observation, caliber, 'retail_challenge'
    )
    return finding


@pytest.mark.parametrize(
    ('series', 'period', 'field', 'value', 'src', 'span', 'expected', 'source', 'column'),
    [
        pytest.param('cat-cosmetics', '2020-10', 'm_yoy', 18.3, 'legacy:2020-10', None,
                     ('pass', 'retail_exact', '18.3'), '2020-10.html', 3, id='identical-table-copies'),
        pytest.param('cat-cosmetics', '2020-10', 'm_yoy', 5.9, 'legacy:2020-10', None,
                     ('warn', 'retail_different', '18.3'), '2020-10.html', 3, id='wrong-scope-in-same-row'),
        pytest.param('cat-cosmetics', '2020-10', 'm_yoy', 10.8, 'legacy:2020-10', None,
                     ('warn', 'retail_different', '18.3'), '2020-10.html', 3, id='rate-from-neighboring-row'),
        pytest.param('cat-building-materials', '2020-10', 'm', 1720, 'legacy:2020-10', None,
                     ('warn', 'retail_different', '172'), '2020-10.html', 2, id='wrong-amount-scale'),
        pytest.param('above-quota-catering', '2020-06', 'm', 684.7, 'natdata:monthly', None,
                     ('pass', 'retail_rounding', '685'), '2020-06.html', 2, id='whole-unit-release-rounding'),
        pytest.param('above-quota-catering', '2020-06', 'm', 685.6, 'natdata:monthly', None,
                     ('warn', 'retail_different', '685'), '2020-06.html', 2, id='outside-rounding-tolerance'),
        pytest.param('cat-furniture', '2018-02', 'ytd_yoy', 8.5, 'rel:20180314', 2,
                     ('pass', 'retail_exact', '8.5'), '2018-03-14_jan-feb.html', 3, id='combined-period-cumulative'),
        pytest.param('cat-furniture', '2018-02', 'm_yoy', 8.5, 'rel:20180314', 1,
                     ('warn', None, None), None, None, id='wrong-combined-period-span'),
        pytest.param('cat-gold-jewelry', '2021-06', 'ytd_yoy', 59.9, 'legacy:2021-06', None,
                     ('pass', 'retail_exact', '59.9'), '2021-06.html', 5, id='earlier-year-in-title'),
        pytest.param('cat-building-materials', '2022-08', 'm_yoy', 9.1, 'legacy:2022-08', None,
                     ('warn', 'retail_different', '-9.1'), '2022-08.html', 3, id='rate-sign'),
        pytest.param('above-quota-catering', '2013-04', 'm_yoy', -2.8, 'natdata:monthly', None,
                     ('pass', 'retail_exact', '-2.8'), '2013-04.html', 3, id='english-release'),
    ],
)
def test_historical_retail_cells(archived_pages, series, period, field, value, src, span, expected, source, column):
    finding = audit_field(archived_pages, series, period, field, value, src, span=span)

    assert (finding.status, finding.rule, finding.expected) == expected
    if source is None:
        assert finding.source is None
        assert 'coverage gap' in finding.note
    else:
        assert Path(finding.source).name == source
        assert f'column {column}:' in finding.evidence


def test_retail_citation_must_cover_the_observation_period(archived_pages):
    correct = audit_field(archived_pages, 'cat-tobacco-alcohol', '2025-02', 'ytd_yoy', 5.5, 'rel:20250317', span=2)
    wrong = audit_field(archived_pages, 'cat-tobacco-alcohol', '2025-02', 'ytd_yoy', 5.5, 'rel:20260316', span=2)

    assert correct.status == 'pass'
    assert wrong.status == 'warn'
    assert wrong.source is None
    assert 'coverage gap' in wrong.note


def test_retail_blank_month_cell_does_not_borrow_the_cumulative_value(archived_pages):
    label_entry = {'label_zh': LABELS['nbs-retail-online-goods']['label_zh']}
    monthly = audit_field(
        archived_pages, 'online-goods', '2026-05', 'm', 52718, 'legacy:2026-05', label_entry=label_entry
    )
    cumulative = audit_field(
        archived_pages, 'online-goods', '2026-05', 'ytd', 52718, 'legacy:2026-05', label_entry=label_entry
    )

    assert cumulative.status == 'pass'
    assert monthly.status == 'warn'
    assert monthly.source is None
    assert 'coverage gap' in monthly.note


def test_conflicting_duplicate_retail_tables_leave_the_cell_unverified(tmp_path):
    period = '2020-10'
    source = ARCHIVE / 'historical-checks' / f'{period}.html'
    document = html.fromstring(source.read_text(encoding='utf-8'))
    rate_cells = document.xpath('//tr[td[contains(string(.), "化妆品类")]]/td[3]')
    assert [''.join(cell.text_content().split()) for cell in rate_cells] == ['18.3', '18.3']
    rate_cells[1].clear()
    rate_cells[1].text = '20.7'
    changed = tmp_path / 'historical-checks' / source.name
    changed.parent.mkdir()
    changed.write_text(html.tostring(document, encoding='unicode'), encoding='utf-8')

    finding = audit_field(load_archived_pages(tmp_path), 'cat-cosmetics', period, 'm_yoy', 18.3, f'legacy:{period}')

    assert finding.status == 'warn'
    assert finding.source is None
    assert 'coverage gap' in finding.note
