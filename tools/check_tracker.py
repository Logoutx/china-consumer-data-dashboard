"""Browser acceptance tests, including the real CSV emitted by the static application."""
import csv
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch(channel='chrome', headless=True)
    page = browser.new_page(viewport={'width':1366,'height':900})
    errors = []
    page.on('pageerror',lambda err: errors.append(str(err)))
    page.goto(sys.argv[1] if len(sys.argv)>1 else Path('_site/index.html').resolve().as_uri())
    page.wait_for_selector('.primary .plot svg')
    initial = page.locator('.plot path').first.get_attribute('d')
    page.locator('[data-key=mode][value=ytd]').click()
    page.wait_for_selector('[data-key=mode][value=ytd][aria-pressed=true]')
    assert initial != page.locator('.plot path').first.get_attribute('d')
    page.locator('select[data-key=p]').select_option('2026-11')
    page.wait_for_function("document.querySelector('.reading strong').textContent === '1.0%'")
    page.locator('.plot').focus()
    page.keyboard.press('End')
    assert '2026 年 11 月' in page.locator('#tip').inner_text()
    page.keyboard.press('Escape')
    page.locator('button[value=table]').click()
    page.wait_for_selector('.gridTable tr')
    assert page.locator('.gridTable tbody tr').first.locator('td').all_text_contents() == ['1.0%', '2.8%']
    with page.expect_download() as export:
        page.locator('[data-action=export]').click()
    with open(export.value.path(),encoding='utf-8-sig') as f:
        data = list(csv.DictReader(f))
    assert {r['指标']:float(r['数值']) for r in data if r['期间']=='2026-11'} == {
        '社会消费品零售总额':1, '除汽车以外的消费品零售额':2.8}
    assert all(r['口径']=='累计同比' for r in data)
    assert page.locator('.heat tbody tr').count() == 16
    page.locator('nav [href="#library"]').click()
    page.wait_for_selector('.libraryRow')
    page.fill('input','社零')
    assert page.locator('.libraryRow').count()==1
    page.locator('.libraryRow').click()
    page.wait_for_selector('.detail .plot svg')
    page.locator('select[data-key=compare]').select_option('nbs-retail-catering')
    page.wait_for_selector('.reading:nth-child(2)')
    # Avoid hundreds of file navigations while exercising the identical renderer.
    stats=page.evaluate("""() => {
      let count=0, cityCount=0
      const levels=segments(headline,'m',points(headline,'m'))
      if(!levels.some(line=>line.length===1 && line[0].p==='2026-02'))
        throw Error('Combined sales must be isolated from monthly amounts')
      function check(path) {
        history.replaceState(null,'','#'+path)
        render()
        const svg=main.querySelector('.plot svg')
        if (!svg || !svg.querySelector('path,circle') || /NaN|Infinity/.test(svg.innerHTML))
          throw new Error(path)
      }
      for(const m of db.metrics)for(const field of Object.keys(m.fields)){
        check('detail?id='+m.id+'&field='+field+'&years=all')
        const last=points(m,field).at(-1)
        if(main.querySelector('.reading strong').textContent!==fmt(last.v,m.fields[field][1]))throw Error(m.id)
        count++
      }
      for(const c of Object.keys(db.cities))for(const field of ['m','m_yoy']){
        check('cities?city='+encodeURIComponent(c)+'&field='+field)
        if(main.querySelectorAll('.ranks a').length!==70)throw Error(c)
        cityCount++
      }
      return {charts:count,cityViews:cityCount}
    }""")
    print(stats)
    for w,h in [(402,874),(360,800),(810,1080),(1366,900)]:
        page.set_viewport_size({'width':w,'height':h})
        for route in ['home','home?mode=ytd','library','cities','methods','detail?id=nbs-retail-cat-household-appliances&compare=nbs-retail-cat-cultural-office']:
            page.evaluate("route => {history.replaceState(null,'','#'+route);render()}",route)
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),(w,route)
    assert not errors,errors
    print('Chart switch, table, CSV, search, comparison, keyboard and responsive layouts passed')
    browser.close()
