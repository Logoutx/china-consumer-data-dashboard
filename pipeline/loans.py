"""Replay the central bank's quarterly loan reports. Balances are in 100 million yuan."""
import re
from lxml import html
from pipeline.reconcile import ARCHIVE, DATA, read, update, dump_series

LABELS = {'人民币房地产贷款余额': 'real-estate-loan', '房地产开发贷款余额': 'property-development-loan',
          '个人住房贷款余额': 'mortgage'}


def parse(path, period):
    year, month = map(int, period.split('-'))
    if month not in (3, 6, 9, 12):
        raise ValueError(period)
    quarter = '一二三四'[month // 3 - 1]
    text = ''.join(html.fromstring(path.read_text()).text_content().split())
    if f'{year}年{quarter}季度末' not in text:
        raise ValueError(period)
    result = {}
    for label, name in LABELS.items():
        [(balance, direction, pct)] = re.findall(label + r'([\d.]+)万亿元，同比(增长|下降)([\d.]+)%', text)
        result['pbc-' + name + '-balance'] = dict(m=round(float(balance) * 10000, 2),
                                                  m_yoy=float(pct) * (1 if direction == '增长' else -1))
    return result


if __name__ == '__main__':
    publication = {r['period']:r['published'].replace('-', '') for r in read(ARCHIVE / 'loan-history/manifest.json')}
    for period, url in read(ARCHIVE / 'loans/urls.json').items():
        for sid, values in parse(ARCHIVE / 'loans' / (period + '.html'), period).items():
            file = DATA / 'series' / (sid + '.json')
            data = read(file)
            update(data, period, values, 'rel:' + (publication.get(period) or url.split('/')[-2][:8]))
            data['observations'].sort(key=lambda r: r['period'])
            file.write_text(dump_series(data))
