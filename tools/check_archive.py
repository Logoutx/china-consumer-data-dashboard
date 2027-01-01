"""Run the archive reader against a local build or a deployed URL."""
import csv
from collections import Counter
from pathlib import Path
import sys

from playwright.sync_api import sync_playwright


def check(page, width):
    page.set_viewport_size({"width": width, "height": 874})
    page.locator('nav [href="#archive"]').click()
    page.wait_for_selector('.ar-chart')
    assert page.locator('.ar-metrics strong').all_text_contents()[:2] == ['+0.19%', '+0.46']
    page.locator('select[data-key=release]').select_option('2025-10-20')
    page.wait_for_function("document.querySelector('.ar-metrics strong').textContent==='-0.18%'")
    page.locator('.ar-chart a[aria-label^="2026-03-16"]').click()
    page.wait_for_function("document.querySelector('.ar-metrics strong').textContent==='+0.19%'")
    page.locator('input[data-key=asof]').fill('2026-01-19')
    page.wait_for_function("document.querySelector('.ar-metrics strong')?.textContent==='-0.27%'")
    assert page.locator('[data-key=ref]').input_value() == '2025-09'
    assert '2026-03-16' not in page.locator('main').inner_text()
    with page.expect_download() as export:
        page.locator('[data-action=export]').click()
    with open(export.value.path(), encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 4 and {r['统计月份'] for r in rows} == {'2025-09'}
    assert max(r['发布日期'] for r in rows) == '2026-01-19'
    assert rows[-1]['季调环比（%）'] == '-0.27' and rows[-1]['所选发布'] == '是'
    assert rows[-1]['来源'] == page.locator('.ar-layout .meta a').get_attribute('href')
    page.locator('select[data-key=ref]').select_option('2025-02')
    page.wait_for_function("val('ref')==='2025-02'")
    page.locator('input[data-key=asof]').fill('2024-01-01')
    page.wait_for_selector('button[data-action=export]:disabled')
    page.locator('button[value=events]').click()
    page.wait_for_selector('.ar-cards blockquote')
    assert '目前暂停发布' in page.locator('main').inner_text()
    assert '14.9%' not in page.locator('main').inner_text()
    page.locator('button[data-key=asof]').click()
    page.wait_for_function("document.querySelector('main').innerText.includes('14.9%')")
    page.locator('select[data-key=kind]').select_option('中英文差异')
    page.wait_for_selector('article a[href*="1691653"]')
    assert page.locator('article a[href*="1900417"]').count() == 1
    page.locator('select[data-key=kind]').select_option('确认停发')
    page.wait_for_function("val('kind')==='确认停发'")
    assert page.locator('article').count() >= 1
    page.locator('button[value=auto]').click()
    page.wait_for_selector('article strong')
    assert page.locator('article').count() == 7
    assert page.locator('article a').count() == 9
    page.locator('button[value=filings]').click()
    page.wait_for_selector('tbody')
    assert page.locator('tbody tr').count() == 16
    assert page.locator('tbody a').count() == 32
    page.locator('button[value=coverage]').click()
    page.wait_for_selector('.ar-edits summary')
    page.locator('.ar-proof > summary').click()
    panel = page.locator('.ar-proof')
    assert panel.locator('article').count() == 40
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    with page.expect_download() as export:
        panel.locator('.ar-proof-export').click()
    with open(export.value.path(), encoding='utf-8-sig') as f:
        proof = list(csv.DictReader(f))
    assert len(proof) == 3207
    assert Counter(r['状态'] for r in proof) == {'一致':3081,'精度不同':4,'单月口径更正':110,'未单独发布':12}
    assert all(len(r['SHA-256']) == 64 and r['来源网址'].startswith('https://') for r in proof)
    panel.locator('.ar-proof-mode').select_option('tax')
    panel.locator('.ar-proof-next').click()
    assert panel.locator('article').count() == 26
    with page.expect_download() as export:
        panel.locator('.ar-proof-export').click()
    with open(export.value.path(), encoding='utf-8-sig') as f:
        tax = list(csv.DictReader(f))
    assert len(tax) == 66 and sum(r['是否计算合计']=='是' for r in tax) == 11
    panel.locator('.ar-proof-series').select_option('mof-deed-tax')
    assert panel.locator('article').count() == 11
    assert '315' in panel.locator('article').first.inner_text()
    panel.locator('.ar-proof-mode').select_option('absent')
    assert panel.locator('article').count() == 12
    page.locator('.ar-proof > summary').click()
    page.locator('.ar-review summary').click()
    review = page.locator('.ar-review')
    assert review.locator('tbody a').count() == 103
    assert review.locator('.scroll').evaluate('el=>el.scrollWidth<=el.clientWidth')
    with page.expect_download() as export:
        review.locator('button').click()
    with open(export.value.path(), encoding='utf-8-sig') as f:
        cases = list(csv.DictReader(f))
    assert Counter(c['状态'] for c in cases) == {'一致':84, '精度不同':4, '已在库内更正':14, '来源有差异':1}
    assert all(len(c['SHA-256']) == 64 and c['来源网址'].startswith('https://www.stats.gov.cn/')
               and all(int(c[k]) > 0 for k in ('表','行','列')) for c in cases)
    assert cases[0]['复核前'] == '2502.6' and cases[0]['发布稿'] == '2502'
    page.locator('[data-key=series]').select_option('mof-deed-tax')
    page.wait_for_function("val('series')==='mof-deed-tax'")
    assert '2023' in page.locator('main').inner_text()
    assert page.locator('[data-key=series] option').count() >= 90
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")


with sync_playwright() as pw:
    browser = pw.chromium.launch(channel='chrome', headless=True)
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(sys.argv[1] if len(sys.argv) > 1 else Path('_site/index.html').resolve().as_uri())
    for width in (1366, 402):
        check(page, width)
    for width in (360, 402, 810, 1366):
        page.set_viewport_size({"width": width, "height": 874})
        assert page.evaluate("""() => Object.keys(arTabs).every(tab=>{
            history.replaceState(null,'','#archive?tab='+tab)
            render()
            return document.documentElement.scrollWidth<=innerWidth
        })"""), width
    verified = page.evaluate("""() => {
        function show(q){
            history.replaceState(null,'','#archive?'+q)
            render()
        }
        show('asof=2025-02-30')
        if(!main.querySelector('button[disabled]')) throw Error('invalid date accepted')
        for(const r of db.archive.vintages){
            show('ref='+r.reference_month+'&release='+r.release_date)
            const v=Number(r.retail_mom_sa_pct)
            const expected=Number.isFinite(v)?(v>0?'+':'')+v.toFixed(2)+'%':'—'
            if(main.querySelector('.ar-metrics strong').textContent!==expected ||
               main.querySelector('.meta a').getAttribute('href')!==r.source_url ||
               main.querySelector('select[data-key=release]').value!==r.release_date)
                throw Error(JSON.stringify(r))
        }
        return db.archive.vintages.length
    }""")
    assert verified >= 365
    assert not errors, errors
    print(f'Archive OK: {verified} values and citations, 5 views, desktop and phone, dated CSV')
    browser.close()
