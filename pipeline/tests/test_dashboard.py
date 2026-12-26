"""Regression checks against the actual published schema and source tables."""
import json
import re
import pytest
from pipeline import dashboard, households, loans
from pipeline.dashboard import read, ARCHIVE, DATA
from pipeline.parsers import nbs_retail


@pytest.fixture(scope="module")
def metrics():
    return {m["id"]:m for m in dashboard.dataset()["metrics"]}


def test_publication_roundtrip(tmp_path, metrics):
    dashboard.build(tmp_path)
    text = (tmp_path / "index.html").read_text()
    payload = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>',text).group(1))
    assert len(payload["cities"]) == 70
    assert len(metrics) == len(list((DATA / "series").glob("*.json")))
    for m in payload["metrics"]:
        assert metrics[m["id"]] == m
        assert not set(m['held']) & {r['p'] for r in m['rows']}
        for k in m['fields']:
            assert any(k in r for r in m['rows'])
    assert "/*DATA*/" not in text and "FONTDATA" not in text
    for group in dashboard.GROUPS:
        assert '#library?group=' + group in (tmp_path / (group+'.html')).read_text()


def test_retail_matrix(metrics):
    expected = {f"{y}-{m:02}" for y in range(2023,2027) for m in range(2,13)} - {'2026-12'}
    for m in metrics.values():
        if m['group']!='consumption':
            continue
        rows = [r for r in m["rows"] if r["p"] in expected]
        assert {r['p'] for r in rows} == expected
        assert all(all(f in r for f in m['fields']) for r in rows)
        assert all(bool(r.get('pair')) == r['p'].endswith('-02') for r in rows)
    assert metrics[dashboard.SHARE]['fields']['m'][1] == '%'
    assert 'm_yoy' not in metrics[dashboard.ONLINE]['fields']
    assert metrics['nbs-retail-auto']['rows'][-1]['p'] >= '2026-11'


def test_combined_release_goes_through_the_live_parser():
    path = ARCHIVE / 'retail-combined/2026-03-16_jan-feb.html'
    rows = nbs_retail.parse(path.read_text()).rows
    assert all(r.span==2 and r.flags == ['jan_feb'] and r.period=='2026-02' for r in rows)
    assert {r.caliber_hint:r.value for r in rows if r.source_field=='社会消费品零售总额'} == {
        'm':86079, 'm_yoy':2.8, 'ytd':86079, 'ytd_yoy':2.8}


def test_original_release_values(metrics):
    for path in (ARCHIVE / 'households').glob('*manifest.json'):
        for record in read(path)['releases']:
            p = record['period']
            values = households.parse_release((path.parent / record['file']).read_bytes(),p)
            for key, expected in values.items():
                point = next(r for r in metrics[key]['rows'] if r['p']==p)
                assert tuple(point.get(k) for k in ['ytd','ytd_yoy','real_yoy']) == expected
    for p in read(ARCHIVE / 'loans/urls.json'):
        for key, fields in loans.parse(ARCHIVE / 'loans' / (p+'.html'),p).items():
            point = next(r for r in metrics[key]['rows'] if r['p']==p)
            assert fields.items() <= point.items()


def test_series_fail_closed_on_duplicate_or_nonfinite():
    entry = read(DATA/'catalog.json')['series'][0]
    s = read(DATA.parent / entry['file'])
    s['observations'].append(s['observations'][-1])
    with pytest.raises(ValueError,match='duplicate'):
        dashboard.prepare(entry,s)
    s['observations'].pop()
    s['observations'][-1]['m'] = float('nan')
    with pytest.raises(ValueError):
        dashboard.prepare(entry,s)


def test_december_headline_checks_month_not_cumulative():
    from pipeline import ParseError
    page = (ARCHIVE / 'retail-tables/2025-12.html').read_text().replace('实物商品网上零售额','网上商品零售额')
    data = nbs_retail.parse(page)
    assert data.period_hint == '2025-12'
    assert next(r.value for r in data.rows if r.source_field=='社会消费品零售总额' and r.caliber_hint=='m_yoy') == 0.9
    with pytest.raises(ParseError):
        nbs_retail.parse(page.replace('增长0.9%', '增长3.7%'))


def test_revision_recomputes_adjacent_monthly_difference_and_share():
    series = {p.stem: read(p) for p in (DATA/'series').glob('nbs-retail-*.json')}
    def row(sid,p):
        return next(r for r in series[sid]['observations'] if r['period']==p)
    goods = dashboard.ONLINE
    row(goods,'2026-10')['ytd'] += 100
    dashboard.reconcile(series)
    assert row(goods,'2026-10')['m'] == 12314
    assert row(goods,'2026-11')['m'] == 11336
    assert row(dashboard.SHARE,'2026-11')['m'] == round(11336/40625*100,2)
    assert any(v['old']==11436 and v['new']==11336 for v in series[goods]['revisions'])


def test_duplicate_early_cpi_field_is_excluded_only_for_monthly_change(metrics):
    rows = metrics['nbs-cpi-yoy']['rows']
    assert next(r['p'] for r in rows if 'mom' in r)=='2001-01'
    assert next(r['p'] for r in rows if 'm_yoy' in r)=='1998-01'
    assert next(r['m_yoy'] for r in rows if r['p']=='1999-12')==-1


def test_midyear_revision_recomputes_months_with_cumulative_only_releases():
    series = {p.stem: read(p) for p in (DATA/'series').glob('nbs-retail-*.json')}
    goods = {r['period']: r for r in series[dashboard.ONLINE]['observations']}
    goods['2026-06']['ytd'] += 100
    dashboard.reconcile(series)
    assert [goods[f'2026-0{m}']['m'] for m in (5, 6, 7)] == [11533, 11678, 9569]
    assert all(goods[f'2026-0{m}']['src'] == 'derived:single_from_ytd' for m in (5, 6, 7))


def test_historical_archive_checks_against_exact_period_columns():
    from lxml import html
    from pipeline.audit.html_archive import load_archived_pages, pages_for_src
    from pipeline.reconcile import load_field_map, FIELDS
    root = ARCHIVE/'historical-checks'
    pages = load_archived_pages(ARCHIVE)
    mapping = load_field_map()['nbs-retail']
    series = {p.stem:{o['period']:o for o in read(p)['observations']}
              for p in (DATA/'series').glob('*.json')}
    checked = 0
    for p, url in read(root/'sources.json').items():
        path = root/(p+'.html')
        key = 'mof-land-transfer-revenue' if 'gks.mof.gov.cn' in url else 'nbs-retail-total'
        assert [a.path for a in pages_for_src(pages, 'natdata:monthly', p, series_id=key)] == [path]
        assert path not in [a.path for a in pages_for_src(pages, None, p, series_id='nbs-cpi-yoy')]
        doc = html.fromstring(path.read_text())
        if 'gks.mof.gov.cn' in url:
            text = ''.join(doc.text_content().split())
            assert f'{p[:4]}年{int(p[5:])}月财政收支情况' in text
            amount, rate = re.search(r'国有土地使用权出让收入(\d+)亿元，同比下降([\d.]+)%',text).groups()
            row = series['mof-land-transfer-revenue'][p]
            assert (row['ytd'],row['ytd_yoy']) == (float(amount),-float(rate))
            checked += 2
            continue
        assert 'www.stats.gov.cn' in url
        assert p[:4]+'年' in doc.text_content()
        for tr in doc.xpath('//tr'):
            cells = [''.join(td.text_content().split()) for td in tr.xpath('./td')]
            if len(cells) != 5:
                continue
            sid = mapping.get(cells[0].removeprefix('其中：'))
            if sid not in {'nbs-retail-'+name for name in ('total','ex-auto','urban','rural','catering')}:
                continue
            obs = series[sid].get(p, {})
            for key, value in zip(FIELDS, cells[1:]):
                if obs.get(key) is not None:
                    tolerance = .5 if key in ('m','ytd') else 0
                    assert abs(obs[key]-float(value)) <= tolerance, (sid,p,key)
                    checked += 1
    assert checked >= 100


def test_historical_retail_gate_rounds_only_amounts_and_checks_the_right_column():
    from pipeline.audit.checks.archive_independent_sample import _verify_html
    from pipeline.audit.html_archive import load_archived_pages
    pages = load_archived_pages(ARCHIVE)
    entry = {'id':'nbs-retail-rural', 'tier':2}
    obs = {'period':'2021-07', 'src':'legacy:2021-07', 'm':4546.5, 'm_yoy':8.8}
    def check():
        return [r.status for r in _verify_html(pages, entry, {'label_zh':'乡村消费品零售额'}, obs, 'single', 'test')]
    assert check() == ['pass','pass']
    obs.update(m=4546.4, m_yoy=19.4)  # wrong rounding and the cumulative rate
    assert check() == ['block','block']
