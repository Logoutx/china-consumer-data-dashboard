"""Compile a deterministic, offline-capable consumption tracker from the source registry."""
import argparse
import base64
import json
from copy import deepcopy
import math
import re
from pathlib import Path

from pipeline.reconcile import ARCHIVE, DATA, ONLINE, SHARE, read, reconcile
from pipeline.archive import compile_archive, retail_review
from pipeline.audit.recovery import compile_proof
from pipeline.retail_history import releases
from pipeline.edition import write_edition

ROOT = DATA.parent
GROUPS = {'consumption':'消费零售', 'income-confidence':'居民收支', 'prices':'物价',
          'employment':'就业', 'property':'房地产', 'money-credit':'货币',
          'macro':'宏观经济', 'high-frequency':'快递'}
NAMES = {
    'nbs-retail-auto': '汽车类', 'nbs-retail-total': '社会消费品零售总额',
    'nbs-retail-ex-auto': '除汽车以外的消费品零售额',
    'nbs-cpi-yoy':'居民消费价格指数（CPI）', 'nbs-cpi-core-yoy':'核心 CPI',
    'nbs-ppi-yoy':'工业生产者出厂价格指数（PPI）',
    'nbs-urban-unemp-youth-1624':'16-24 岁城镇调查失业率（含在校生，旧口径）',
    'nbs-urban-unemp-youth-1624-exstudent':'16-24 岁城镇调查失业率（不含在校生）',
    'nbs-industrial-va':'规模以上工业增加值', 'nbs-fai':'固定资产投资（不含农户）',
    'nbs-gdp':'国内生产总值（GDP）', 'pbc-m1':'狭义货币（M1）', 'pbc-m2':'广义货币（M2）',
    'pbc-m0':'流通中现金（M0）', SHARE:'网上商品零售额占非汽车零售额比重',
}


def release_urls():
    links = {k:{} for k in ['retail','households','housing','fiscal','loans','prices','money']}
    for r in read(ROOT / 'retail_release_archive.json')['records']:
        if 'www.stats.gov.cn' in r.get('url',''):
            links['retail'][r['period']] = r['url']
    for r in read(ROOT / 'income_release_archive.json')['records']:
        if r['period'] < '2017':
            key = r['period'][:4] + ('' if r['month'] == 12 else f"-Q{int(r['month'])//3}")
            links['households'][key] = r['url']
    links['housing']['2026-05'] = 'https://www.stats.gov.cn/sj/zxfb/202606/t20260616_1963946.html'
    for name in ['earlier','urls']:
        f = ARCHIVE / 'retail-tables' / (name + '.json')
        if f.exists():
            links['retail'].update(read(f))
    for p, r in read(ARCHIVE / 'retail-combined/sources.json').items():
        links['retail'][p] = r['url']
    for period, _, url in releases(ARCHIVE):
        if period != '2018-04':  # The archived English page has conflicting month headers.
            links['retail'][period] = url
    for record in read(ARCHIVE / 'fiscal-history/manifest.json'):
        links['fiscal'][record['period']] = record['url']
    for period, url in read(ARCHIVE / 'historical-checks/sources.json').items():
        if url.startswith('https://gks.mof.gov.cn/'):
            links['fiscal'][period] = url
    for folder, key in [('nbs-retail','retail'),('nbs-cpi','prices')]:
        for f in sorted((ARCHIVE / folder).glob('*.html')):
            page = f.read_text()
            match = re.search(r'https://www.stats.gov.cn/sj/zxfb/(\d{4})(\d\d)/t\d+_\d+.html', page)
            if match:
                y,m = map(int,match.groups())
                links[key][f'{y-int(m==1)}-{(m-2)%12+1:02}'] = match[0]
    for folder in ['households','housing','fiscal']:
        for path in sorted((ARCHIVE / folder).glob('*manifest.json')):
            data = read(path)
            for r in (data['releases'] if isinstance(data,dict) else data):
                links[folder][r['period']] = r['url']
    links['loans'] = read(ARCHIVE / 'loans/urls.json')
    for f in sorted((ARCHIVE / 'pbc-money').glob('*.html')):
        match = re.search(r'https?://www.pbc.gov.cn/goutongjiaoliu/113456/113469/(\d{4})(\d\d)\d+/index.html',f.read_text())
        if match:
            y,m = map(int,match.groups())
            links['money'][f'{y-int(m==1)}-{(m-2)%12+1:02}'] = match[0]
    for period, record in read(ARCHIVE / 'retail-recovery/manifest.json').items():
        links['retail'][period] = record['url']
    for record in read(ARCHIVE / 'loan-history/manifest.json'):
        links['loans'][record['period']] = record['url']
    for record in read(ARCHIVE / 'fiscal-scope/manifest.json')['releases']:
        links['fiscal'][record['period']] = record['url']
    return links


def topic(sid):
    for start, key in [('nbs-retail-', 'retail'), ('nbs-income-', 'households'),
                       ('nbs-consumption-', 'households'), ('nbs-70city-', 'housing'),
                       ('mof-', 'fiscal'), ('nbs-cpi-', 'prices'), ('pbc-m', 'money')]:
        if sid.endswith('-balance'):
            return 'loans'
        if sid.startswith(start):
            return key
    return ''


def measures(sid, s):
    """Each field is a distinct chart. Do not infer a rate from the series' level unit."""
    unit = s['unit_zh']
    q = s['freq'] == 'Q'
    result = {'m_yoy':['当季同比' if q else '当期同比','%'], 'ytd_yoy':['累计同比','%'],
              'real_yoy':['当季实际同比' if sid=='nbs-gdp' else '累计实际同比','%'],
              'mom':['环比','%'], 'm':['当季值' if q else '当期值',unit], 'ytd':['累计值',unit]}
    if sid.startswith(('nbs-cpi-', 'nbs-ppi-')):
        result['m'] = ['上年同月为 100','点']
    if sid.endswith('home-mom') or sid.endswith('resale-mom'):
        result = {'m':['平均环比','%'],'m_yoy':['平均同比','%']}
    if sid.startswith('cflp-'):
        result = {'m':['扩散指数','%']}
    if sid.startswith('nbs-gdp-contribution'):
        result = {'m':['当季贡献率','%'], 'ytd':['累计贡献率','%']}
    if sid.endswith('-balance') or sid in {'pbc-m1','pbc-m2','pbc-m0'}:
        result['m'] = ['期末余额',unit]
    if sid == 'nbs-industrial-va':
        result = {'m':['当期同比','%'], 'ytd':['累计同比','%']}
    if sid == SHARE:
        result = {'ytd':['累计占比','%'], 'm':['当期占比','%']}
    if sid == ONLINE:
        result = {k:result[k] for k in ['ytd_yoy','ytd','m']}
        result['m'] = ['当期估算',unit]
    if sid.startswith('mof-'):
        result = {k: result[k] for k in ('ytd_yoy','ytd','m_yoy','m')}
        result['m'] = ['当月值',unit]
        result['m_yoy'] = ['当月同比','%']
    return result


def prepare(entry, s):
    sid = s['id']
    group = entry['section']
    source = entry['source']
    name = NAMES.get(sid, s['name_zh']).replace('70城','70 城').replace('31个','31 个')
    if sid.startswith('nbs-retail-cat-') or sid == 'nbs-retail-auto':
        name = '限额以上 · ' + name
    notes = []
    if sid == 'nbs-cpi-yoy':
        notes.append('1990-2000 年的环比字段疑似混入同比，暂不展示。同比保留从 1998 年开始的独立记录。')
    if sid == ONLINE:
        notes.append('累计值和累计同比分别取自发布稿或历史数据库。当期金额由累计值差分估算，可能受统计修订影响。')
    if sid == SHARE:
        notes.append('计算值。网上商品零售额 ÷ 除汽车以外的消费品零售额 × 100%。当期分子为估算值。')
    if sid.endswith('-balance'):
        notes.append('按季度末余额统计。')
    if group == 'income-confidence':
        notes.append('住户调查数据按年初至报告期末累计。实际增速已扣除价格因素。')
    if group == 'consumption':
        notes.append('零售额按现价统计，1-2 月合并发布的年份按一期显示。')
    if sid.startswith('nbs-70city-'):
        notes.append('按有数据的城市计算。各城市权重相同，上涨城市数按环比大于 0 统计。')
    if sid.startswith('mof-') and sid != 'mof-land-transfer-revenue':
        notes.append('2016-2017 年有 11 期只公布当月税额，单列当月值，累计图表保留缺口。')
    if sid == 'pbc-property-development-loan-balance':
        notes.append('2022 年一季度原文使用“下降 0.4 个百分点”，未作为同比百分比录入。')
    if sid == 'nbs-cpi-food-yoy':
        notes.append('2016-2025 年为食品烟酒类，2026 年起为食品烟酒及在外餐饮类。')
    if sid == 'mof-real-estate-tax-total':
        notes.append('契税、房产税、城镇土地使用税、土地增值税和耕地占用税之和。')
    if sid == 'nbs-retail-rural':
        notes.append('2013 年 5 月按发布稿列示 2502 亿元。国家数据同期为 2502.6 亿元，差异原因待核。')
    if sid == 'nbs-retail-auto':
        notes.append('按限额以上单位汽车类原表核对。旧库的 13 条当月同比和 1 条金额已更正，旧值见发布档案。')
    if sid.startswith('nbs-gdp-contribution'):
        notes.append('该项对 GDP 增长的拉动幅度除以同期 GDP 增速。')
    if sid.startswith('cflp-'):
        notes.append('指数高于 50 代表扩张，低于 50 代表收缩。')
    breaks = [b['effective'] for b in s.get('breaks',[])]
    if sid.startswith(('nbs-cpi-', 'nbs-ppi-')) and '2026-01' not in breaks:
        breaks.append('2026-01')
    if sid in [ONLINE, SHARE]:
        breaks.append('2026-02')
    rows, held = [], []
    spec = measures(sid,s)
    for r in s['observations']:
        p = r['period']
        point = {'p':p}
        if r.get('span') == 2:
            point['pair'] = True
        for k in spec:
            if sid == 'nbs-cpi-yoy' and k == 'mom' and p < '2001-01':
                continue
            value = r.get(k)
            if value is not None:
                if type(value) not in (int,float) or not math.isfinite(value):
                    raise ValueError((sid,p,k,value))
                point[k] = value
        if any(k in point for k in spec):
            rows.append(point)
    def month(p):
        if len(p) == 4:
            return p+'-12'
        if '-Q' in p:
            return p[:5]+f'{int(p[-1])*3:02}'
        return p
    rows.sort(key=lambda r: month(r['p']))
    if not rows or len({month(r['p']) for r in rows}) != len(rows):
        raise ValueError(f'empty or duplicate period in {sid}')
    spec = {k:v for k,v in spec.items() if any(k in r for r in rows)}
    if held:
        notes.append(f'有 {len(held)} 期历史数据口径待核，未纳入图表和下载。')
    fallback = {'fiscal':'https://gks.mof.gov.cn/tongjishuju/',
                'housing':'https://data.stats.gov.cn/dg/website/page.html',
                'loans':'https://www.pbc.gov.cn/goutongjiaoliu/113456/113469/index.html'}
    return dict(id=sid, name=name, group=group, topic=topic(sid), freq=s['freq'], fields=spec,
                rows=rows, agency=source.get('agency_zh') or s['source']['agency'],
                url=fallback.get(topic(sid), source['url']), notes=''.join(notes), breaks=breaks, held=held,
                retired=bool(s.get('end')), revisions=len(s.get('revisions',[])))


def dataset():
    cat = read(DATA / 'catalog.json')['series']
    series = {e['id']:read(ROOT / e['file']) for e in cat if not e.get('panel')}
    if set(series) != {p.stem for p in (DATA/'series').glob('*.json')} or len(series)+1 != len(cat):
        raise ValueError('catalog coverage mismatch')
    for sid, s in series.items():
        if s['id'] != sid:
            raise ValueError(f'wrong file for {sid}')
    retail = {k:s for k,s in series.items() if k.startswith('nbs-retail-')}
    before = {k:deepcopy(s['observations']) for k,s in retail.items()}
    reconcile(retail)
    for k,s in retail.items():
        if before[k] != s['observations']:
            raise ValueError(f'{k}: reconcile retail inputs before publishing')
    metrics = [prepare(e,series[e['id']]) for e in cat if not e.get('panel')]
    panel = read(DATA/'panels/nbs-70city-price.json')
    periods, cells = panel['periods'], panel['cells']
    if len(cells) != 70 or periods != sorted(set(periods)):
        raise ValueError('invalid city roster or periods')
    for city, data in cells.items():
        for kind in ('new_home','resale_home'):
            for field in ('m','m_yoy'):
                if len(data[kind][field]) != len(periods):
                    raise ValueError((city,kind,field))
    links = release_urls()
    archive = compile_archive(ROOT, metrics, links, series)
    archive['proof'], archive['monthly'] = compile_proof(ARCHIVE, series)
    archive['backfill'] = read(ARCHIVE / 'backfill.json')
    archive['review'] = retail_review(ARCHIVE, links, series)
    return dict(groups=GROUPS, metrics=metrics, periods=periods, cities=cells, links=links, archive=archive)


def build(out):
    site = ROOT / 'site'
    out.mkdir(exist_ok=True,parents=True)
    data = dataset()
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',',':')).replace('<',r'\u003c')
    page = (site/'index.html').read_text()
    for marker, filename in [('STYLE','style.css'),('PLOT','plot.js'),('APP','app.js'),
                             ('ARCHIVE_STYLE','archive.css'),('ARCHIVE','archive.js')]:
        page = page.replace('/*'+marker+'*/', (site/filename).read_text())
    page = page.replace('FONTDATA', base64.b64encode((site/'archivo.woff2').read_bytes()).decode())
    page = page.replace('</head>', '<!--\n' + (site/'OFL.txt').read_text() + '\n-->\n</head>')
    page = page.replace('/*DATA*/', payload)
    (out/'index.html').write_text(page)
    write_edition(ROOT, out, data)
    for key in GROUPS:
        url = './index.html#library?group=' + key
        (out/(key+'.html')).write_text(f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url={url}"><a href="{url}">{GROUPS[key]}</a>')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=ROOT/'_site')
    build(parser.parse_args().out)
