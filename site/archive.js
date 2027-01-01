// Archive views share the tracker's navigation and CSV serializer. A date filter
// restricts release evidence only. Quarter and legacy records have no such clock.
const arEscape = x => escapeText(String(x ?? ''))
const arTabs = {retail:'历史修订',events:'发布记录',auto:'多方对照',filings:'上市公司',coverage:'收录范围'}
const arPercent = v => v == null ? '—' : (v>0?'+':'') + v.toFixed(2)
const arValue = v => v == null ? '—' : arPercent(v)+'%'
const arCite = r => external(r.url,arEscape(r.locator))
function arFigure(rows,selected,href){
  const values=rows.map(d=>d.v).filter(v=>v!=null)
  const lo=Math.min(0,...values)-.1, hi=Math.max(0,...values)+.1
  const x=i=>rows.length===1?350:55+i*590/(rows.length-1)
  const y=v=>156-(v-lo)/(hi-lo)*116
  let line='', dots=''
  rows.forEach(({release_date:d,v},i)=>{
    if(v==null)return
    line+=(rows[i-1]?.v==null?'M':'L')+x(i)+' '+y(v)
    const current=i===selected
    dots+='<a href="'+href(d)+'" aria-label="'+d+' 发布，'+arValue(v)+'" '+(current?'aria-current="true"':'')+'>'
      +'<circle cx="'+x(i)+'" cy="'+y(v)+'" r="21" fill="transparent"/>'
      +'<circle cx="'+x(i)+'" cy="'+y(v)+'" r="'+(current?8:5)+'" fill="'+(current?orange:blue)+'"/>'
      +'<text class="'+(current?'chosen':'other')+'" x="'+x(i)+'" y="'+(y(v)+(v<0?28:-20))+'" text-anchor="middle">'+arValue(v)+'</text></a>'
  })
  return `<svg class="ar-chart" viewBox="0 0 700 225" role="group" aria-label="选择发布日，逐次查看环比增速">
    <line x1="45" x2="655" y1="${y(0)}" y2="${y(0)}" stroke="#c4c6bd"/>
    <text x="0" y="${y(0)+5}">0%</text>
    <path d="${line}" fill="none" stroke="${blue}" stroke-width="2.7"/>${dots}
    <text x="40" y="211">${rows[0].release_date}</text>
    ${rows.length>1?'<text x="660" y="211" text-anchor="end">'+rows.at(-1).release_date+'</text>':''}
  </svg>`
}

function arRetail(a,cutoff){
  const all=a.vintages.filter(r=>!cutoff||r.release_date<=cutoff)
  const months=[...new Set(all.map(r=>r.reference_month))].sort().reverse()
  const sample=!val('ref')&&!cutoff&&months.includes('2025-09')
  const ref=a.vintages.some(r=>r.reference_month===val('ref'))?val('ref'):(sample?'2025-09':months[0])
  const rows=all.filter(r=>r.reference_month===ref).map(r=>({...r,
    v:Number.isFinite(Number(r.retail_mom_sa_pct))?Number(r.retail_mom_sa_pct):null}))
  if(!rows.length)return '<p>截至所选日期，档案还没有收录'+(ref?period(ref)+'的':'')+'社零环比发布稿。</p>'+
    (months.length?'<p class="sub"><a class="external" href="'+url('archive',{asof:cutoff})+'">查看当时已收录的月份 →</a></p>':'')
  const preferred=val('release')||(sample?'2026-03-16':'')
  const found=rows.findIndex(r=>r.release_date===preferred), idx=found<0?rows.length-1:found
  const r=rows[idx], dates=Object.fromEntries(rows.map(d=>[d.release_date,d.release_date]))
  const delta=i=>rows[i].v==null||rows[i-1]?.v==null?null:rows[i].v-rows[i-1].v
  const href=release=>url('archive',{ref,release,...(cutoff?{asof:cutoff}:{})})
  download=()=>save('社零环比修订-'+ref,[['统计月份','发布日期','季调环比（%）','所选发布','来源','表','行','文件 SHA-256'],
    ...rows.map((d,i)=>[ref,d.release_date,d.retail_mom_sa_pct,i===idx?'是':'',d.source_url,d.html_table,d.table_row_including_header,d.sha256])])
  return `<div class="ar-heading"><div><h2>社会消费品零售总额 · 季调环比</h2>
    <p>同一个月的增速在不同发布稿中如何变化？</p></div>
    <label>统计月份 ${select('ref','统计月份',Object.fromEntries(months.map(m=>[m,period(m)])),ref)}</label></div>
    <div class="ar-metrics" aria-live="polite">
      <div><small>该次公布值</small><strong>${arValue(r.v)}</strong><small>${r.release_date} 发布</small></div>
      <div><small>与上次公布值之差</small><strong class="ar-orange">${arPercent(delta(idx))}</strong><small>百分点</small></div>
      <div><small>收录次数</small><strong>${rows.length} 次</strong><small>同一统计月份</small></div>
    </div>
    <div class="ar-layout"><div><h3>历次公布值</h3><p>每个点代表一份发布稿，按发布先后等距排列。选择数据点可查看原稿。</p>
      ${arFigure(rows,idx,href)}
      <div class="meta"><label>发布日期 ${select('release','发布日期',dates,r.release_date)}</label>
        ${external(r.source_url,'原稿 · 表 '+r.html_table+' 第 '+r.table_row_including_header+' 行')}</div>
      </div>
      <div class="ar-note"><h3>为什么会修订？</h3>
        <p>季节调整模型会根据新增数据重新估计此前各月的增速。国家统计局在发布稿的附表中列出修订值。</p>
        <p>这里比较同一个月的历次估计。零售额通常在年初合并发布，附表仍可能列出 1 月和 2 月各自的环比增速。</p>
        <p>本次筛选覆盖 ${new Set(all.map(d=>d.release_date)).size} 份发布稿、${months.length} 个统计月份。最早收录的数值可能已经过修订。表号与行号从 1 开始，含表头。</p>
        <a class="external" href="${href(r.release_date)}">固定到此次发布 ↗</a>
      </div></div>
    <h3 class="ar-table-title">发布记录</h3>
    ${table(['发布日期','季调环比','修订（百分点）','原稿'],rows.map((d,j)=>[
      '<a class="external" href="'+href(d.release_date)+'">'+d.release_date+'</a>'+(j===idx?' · 选中':''),
      arValue(d.v),arPercent(delta(j)),external(d.source_url,'表 '+d.html_table+' · 行 '+d.table_row_including_header)]))}`
}

function arEvents(a,cutoff){
  const visible=a.events.filter(e=>!cutoff||e.date<=cutoff)
  const kinds=[...new Set(visible.map(r=>r.kind))], kind=val('kind')||'key'
  if(!['all','key',...kinds].includes(kind))kinds.push(kind)
  const rows=visible.filter(e=>kind==='key'?e.kind!=='社零发布':kind==='all'||kind===e.kind)
  if(rows.length)download=()=>save('发布记录',[['记录日期','类型','标题','原文摘录','编辑说明','来源定位','网址','另见','段落 XPath','段落 SHA-256','当前状态'],
    ...rows.map(e=>[e.date,e.kind,e.title,e.quote,e.note,e.locator,e.url,e.comparison_url||e.prior_url,e.xpath,e.paragraph_sha256,!cutoff&&e.now_present?'已补录':''])])
  return `<div class="ar-heading"><div><h2>停发、缺期与更新</h2>
    <p>发布稿按发布日期排列，档案补录与待核记录按核查日期排列。未找到原文不等于停发。原文链接需联网打开。</p></div>
    <label>类型 ${select('kind','事件类型',{key:'重点记录',all:'全部',...Object.fromEntries(kinds.map(k=>[k,k]))},kind)}</label></div>
    <div class="ar-cards">${rows.map(e=>`<article><small>${e.date} · ${arEscape(e.kind)}</small>
      <h3>${arEscape(e.title)}</h3>
      ${e.quote?'<blockquote>“'+arEscape(e.quote)+'”</blockquote>':''}
      <p>${arEscape(e.note)}</p>${!cutoff&&e.now_present?'<p>以上为核查当日记录，当前版本已收录该期。</p>':''}${arCite(e)}
      ${e.comparison_url?external(e.comparison_url,'对照中文原表'):''}
      ${e.prior_url?external(e.prior_url,'上年原稿'):''}
      ${e.kind==='社零发布'?'<a class="external" href="'+url('archive',{ref:e.period,release:e.date,asof:e.date})+'">查看当时数据 →</a>':''}
    </article>`).join('')||'<p>没有符合条件的记录。</p>'}</div>`
}

function arAuto(a,cutoff){
  const rows=a.auto.filter(r=>!cutoff||r.date<=cutoff)
  if(!rows.length)return '<p>截至所选日期，档案还没有收录这组汽车数据。</p>'
  const groups=[...new Set(rows.map(r=>r.origin))]
  download=()=>save('汽车对照-2025-02',[['统计期','发布日期','名称','来源组','数值','单位','同比（%）','来源定位','网址'],
    ...rows.map(r=>['2025 年 1-2 月',r.date,r.label,r.origin,r.amount,r.unit,r.yoy,r.locator,r.url])])
  return `<div class="ar-heading"><div><h2>2025 年 1-2 月 · 汽车零售、销量与交付</h2>
    <p>${rows.length} 份文件，${groups.length} 组来源。同一发行人在两地披露的数字只计一次。来源链接需联网打开。</p>
    <p>零售额衡量金额，销量与交付量衡量数量。北京仅列新能源汽车，上海与全国的统计范围也不同。增速方向相反可以同时成立。</p>
    ${!cutoff||cutoff>='2025-03-17'?'<p><a class="external" href="'+url('archive',{tab:'events',kind:'发布解读',asof:cutoff})+'">对照国家统计局同期解读 →</a></p>':''}</div></div>
    <div class="ar-cards">${groups.map(origin=>{
      const copies=rows.filter(r=>r.origin===origin), r=copies[0]
      return `<article><small>${arEscape(origin)} · 同比</small>
        <h3>${arEscape(copies.length>1?r.scope:r.label)}</h3>
        <strong>${Number(r.yoy)>0?'+':''}${arEscape(r.yoy)}%</strong>
        <p>${arEscape(r.amount)} ${arEscape(r.unit)}</p>
        ${copies.map(c=>'<p>'+c.date+' · '+arCite(c)+'</p>').join('')}</article>`
    }).join('')}</div>
    <div class="ar-note"><h3>行业统计的范围</h3><p>汽车流通调查采用重点调查，由中国汽车流通协会组织实施。
    ${external(a.survey.method.url,'调查制度')} · ${external(a.survey.registry.url,'审批目录')}（有效期至 2027 年 5 月）。审批对象是调查项目，各期数字仍需逐表核实。</p></div>`
}

function arFilings(a){
  const labels={'002594':'002594 / 01211 · 新能源汽车销量，年初至季末累计','09866':'09866 / CIK 1736541 · 汽车交付量，单季'}
  const venue={HKEX:'港交所',SEC:'美国证交会',SZSE:'深交所披露平台'}
  download=()=>save('发行人两地披露',[['发行人及口径','季度','来源','数值（辆）','定位','网址','状态','核查说明'],
    ...a.filings.map(r=>[labels[r.issuer],r.quarter,venue[r.venue],r.amount,r.locator,r.url,r.status,r.review_note])])
  return '<div class="ar-heading"><div><h2>同一发行人，两地披露</h2><p>按报告期核对同一指标，单位为辆。每行只计一次。原件由披露平台提供，查看需联网。经营快报可能调整，不能代替审计报告。此处不按发布日期回溯。</p></div></div>'+
    Object.entries(labels).map(([id,label])=>{
      const rows=a.filings.filter(r=>r.issuer===id), venues=[...new Set(rows.map(r=>r.venue))]
      return '<h3 class="ar-table-title">'+label+'</h3>'+table(['季度',...venues.map(v=>venue[v]),'核对'],
        [...new Set(rows.map(r=>r.quarter))].sort().reverse().map(q=>{
          const pair=venues.map(v=>rows.find(r=>r.quarter===q&&r.venue===v))
          return [period(q),...pair.map(r=>r.amount==null?'待核':external(r.url,number(r.amount,0))),
            pair[0].status==='unresolved'?'<details><summary>数值不一致</summary>'+pair.map(r=>arEscape(r.review_note)).join(' · ')+'</details>':pair.every(r=>r.amount!=null)?'一致':'待核']
        }))
    }).join('')
}

const arReviewFields={m:'当期（亿元）',m_yoy:'当期同比（%）',ytd:'累计（亿元）',ytd_yoy:'累计同比（%）'}
const arReviewStatus={unresolved:'来源有差异',corrected:'已在库内更正',rounding:'精度不同',exact:'一致'}
const arReviewOrder={unresolved:0,corrected:1,rounding:2,exact:3}
function arReviewRows(a){
  return (Array.isArray(a.review)?a.review:[]).slice().sort((x,y)=>(arReviewOrder[x.status]??4)-(arReviewOrder[y.status]??4))
}
function arReview(a){
  const rows=arReviewRows(a), counts=Object.keys(arReviewStatus).map(k=>arReviewStatus[k]+' '+rows.filter(r=>r.status===k).length+' 条').join(' · ')
  return `<details class="ar-review" ${val('review')==='1'?'open':''}><summary>发布表逐值复核 · ${rows.length} 条</summary>
    <p>${counts}</p><p>原先待核的 88 条数据均与发布稿相符，其中 4 条只能核到整数位。另有 14 条汽车类数据已按原表更正。2013 年 5 月乡村零售额采用发布稿的 2502 亿元，国家数据为 2502.6 亿元，差异原因待查。</p>
    <button type="button" class="ar-review-export" ${rows.length?'':'disabled'}>导出复核 CSV</button>
    ${rows.length?table(['状态','指标','统计期','字段','复核前','发布稿','原稿'],rows.map(r=>[
      arEscape(arReviewStatus[r.status]||r.status),arEscape(metrics[r.series]?.name||r.series),arEscape(r.period.replace(/-02$/, ' 年 1-2 月')),arEscape(arReviewFields[r.field]||r.field),arEscape(r.observed),arEscape(r.printed),
      /^https?:\/\//i.test(r.url||'')?external(r.url,'表 '+arEscape(r.table)+' · 行 '+arEscape(r.row)+' · 列 '+arEscape(r.column)):'—'])):'<p>暂无复核记录。</p>'}</details>`
}
const arProofStatus={exact:'一致',precision:'精度不同',monthly:'单月口径更正',absent:'未单独发布',gap:'缺少证据',conflict:'数值有差异'}
const arProofFields={m:'当期',m_yoy:'当期同比',ytd:'累计',ytd_yoy:'累计同比'}
function arProof(a){
  const proof=Array.isArray(a.proof)?a.proof:[], monthly=Array.isArray(a.monthly)?a.monthly:[]
  const counts=Object.entries(arProofStatus).filter(([key])=>proof.some(r=>r.status===key)).map(([key,label])=>label+' '+proof.filter(r=>r.status===key).length+' 条').join(' · ')
  return `<details class="ar-proof" ${['1','tax'].includes(val('proof'))?'open':''}><summary>历史证据核查 · ${proof.length} 项</summary>
    <p>${counts}</p><p>国家统计局合并发布 1-2 月工业数据。2015-2026 年没有单列 2 月增速。财政部有 11 期按单月公布税额，已将 55 笔税额和 55 个同比增速移出累计栏。<a href="#archive?tab=coverage&proof=tax">查看 55 笔税额和 11 个合计</a>。</p>
    <div class="ar-proof-ui"></div></details>`
}
function arInitProof(a){
  const host=main.querySelector('.ar-proof-ui'); if(!host)return
  const state={mode:val('proof')==='tax'?'tax':'all',series:'all',page:0}
  const proof=Array.isArray(a.proof)?a.proof:[], monthly=Array.isArray(a.monthly)?a.monthly:[]
  const data=()=>state.mode==='tax'?monthly:proof.filter(r=>state.mode==='all'||r.status===state.mode)
  const filtered=()=>data().filter(r=>state.series==='all'||r.series===state.series)
  const label=id=>id==='nbs-cpi-food-yoy'?'食品烟酒类居民消费价格指数（2016-2025 年）':metrics[id]?.name||id
  const field=r=>{
    const f=r.status==='monthly'?({ytd:'m',ytd_yoy:'m_yoy'}[r.field]||r.field):r.field
    const spec=metrics[r.series]?.fields?.[f]
    if(spec)return spec[0]+'（'+spec[1]+'）'
    return arProofFields[f]||f
  }
  const source=r=>/^https?:\/\//i.test(r.url||'')?external(r.url,arEscape(r.locator||'查看原稿')):arEscape(r.locator||'无来源链接')
  function render(){
    const available=data(), ids=[...new Set(available.map(r=>r.series))].sort((x,y)=>label(x).localeCompare(label(y),'zh-CN'))
    if(state.series!=='all'&&!ids.includes(state.series))state.series='all'
    const rows=filtered(), pages=Math.max(1,Math.ceil(rows.length/40)); state.page=Math.min(state.page,pages-1)
    const shown=rows.slice(state.page*40,state.page*40+40)
    host.innerHTML=`<div class="ar-proof-controls"><label>记录类型 <select class="ar-proof-mode">${options({all:'全部核查',...arProofStatus,tax:'全部财政单月'},state.mode)}</select></label>
      <label>指标 <select class="ar-proof-series">${options({all:'全部指标',...Object.fromEntries(ids.map(id=>[id,label(id)]))},state.series)}</select></label>
      <button type="button" class="ar-proof-export" ${rows.length?'':'disabled'}>导出筛选结果 CSV</button></div>
      <p class="ar-proof-count" aria-live="polite">符合条件 ${rows.length} 条 · 第 ${state.page+1} / ${pages} 页 · 每页最多 40 条</p>
      <div class="ar-proof-list">${shown.map(r=>`<article><div class="ar-proof-row"><strong>${arEscape(label(r.series))}</strong><span>${arEscape(r.period)} · ${state.mode==='tax'?(r.derived?'计算合计':'财政单月'):arEscape(arProofStatus[r.status]||r.status)}</span></div>
        <p>${state.mode==='tax'?'单月金额'+(metrics[r.series]?.fields?.m?.[1]?'（'+arEscape(metrics[r.series].fields.m[1])+'）':'')+'：'+arEscape(r.m??'—')+' · 单月同比：'+(r.m_yoy==null?'—':arEscape(r.m_yoy)+'%'):(r.status==='monthly'?'原字段 '+arEscape(arProofFields[r.field]||r.field)+' → ':'')+arEscape(field(r))+' · 原值：'+arEscape(r.observed??'—')+' · 核对值：'+arEscape(r.value??'—')}</p>
        <p>${source(r)}</p><details><summary>归档文件与校验值</summary><p>${arEscape(r.path||'—')}</p><p>SHA-256 · ${arEscape(r.sha256||'—')}</p></details></article>`).join('')||'<p>没有符合条件的记录。</p>'}</div>
      <div class="ar-proof-pages"><button type="button" class="ar-proof-prev" ${state.page===0?'disabled':''}>上一页</button><button type="button" class="ar-proof-next" ${state.page>=pages-1?'disabled':''}>下一页</button></div>`
    host.querySelector('.ar-proof-mode').onchange=e=>{state.mode=e.target.value;state.series='all';state.page=0;render()}
    host.querySelector('.ar-proof-series').onchange=e=>{state.series=e.target.value;state.page=0;render()}
    host.querySelector('.ar-proof-prev').onclick=()=>{state.page--;render();host.scrollIntoView()}
    host.querySelector('.ar-proof-next').onclick=()=>{state.page++;render();host.scrollIntoView()}
    host.querySelector('.ar-proof-export').onclick=()=>state.mode==='tax'?save('财政单月证据',[['指标','指标 ID','统计期','单月金额（亿元）','单月同比（%）','是否计算合计','来源网址','来源定位','归档文件','SHA-256'],...rows.map(r=>[label(r.series),r.series,r.period,r.m,r.m_yoy,r.derived?'是':'否',r.url,r.locator,r.path,r.sha256])]):save('逐项核查证据',[['状态','指标','指标 ID','统计期','原字段','核对字段','原值','核对值','来源网址','来源定位','归档文件','SHA-256','国家数据指标 ID'],...rows.map(r=>[arProofStatus[r.status]||r.status,label(r.series),r.series,r.period,r.field,field(r),r.observed,r.value,r.url,r.locator,r.path,r.sha256,r.indicator||''])])
  }
  render()
}
function arCoverage(a){
  const m=Object.hasOwn(metrics,val('series'))?metrics[val('series')]:headline
  const rows=a.coverage.filter(r=>r.series===m.id).reverse(), edits=a.edits.filter(r=>r.series===m.id)
  download=()=>save(m.name+'-覆盖',[['年份','指标','收录期数','有分期链接','暂缓展示'],...rows.map(r=>[r.year,m.name,r.rows,r.linked,r.held])])
  return `${arProof(a)}${arReview(a)}<div class="ar-heading"><div><h2>收录范围与库内改动</h2><p>覆盖当前版本的 ${db.metrics.length} 项指标。分期链接不代表已逐值核验，未列出的年份可能尚未采集。</p></div>
    ${select('series','指标',Object.fromEntries(db.metrics.map(m=>[m.id,m.name])),m.id)}</div>
    <p class="sub"><a class="external" href="${link(m)}">查看${m.name} →</a></p>
    <details class="ar-edits"><summary>库内改动 · ${edits.length} 条</summary>
    <p>这些改动包括数据迁移、纠错与重算，不能据此判定发布机构曾修订。未记录的日期保留为空。</p>
    ${edits.length?table(['统计期','字段','原记录','更新后','处理日期'],edits.map(r=>[r.period,arEscape(m.fields[r.measure]?.[0]||r.measure),arEscape(r.old),arEscape(r.new),arEscape(r.revised_on)||'—'])):''}</details>
    ${table(['年份','收录期数','有分期链接','暂缓展示'],rows.map(r=>[r.year,r.rows,r.linked,r.held]))}`
}

function archive(){
  const tab=Object.hasOwn(arTabs,val('tab'))?val('tab'):'retail'
  const dated=['retail','events','auto'].includes(tab)
  const cutoff=dated?val('asof')||'':''
  const valid=!cutoff||(/^\d{4}-\d\d-\d\d$/.test(cutoff)&&Number.isFinite(Date.parse(cutoff))&&new Date(cutoff).toISOString().startsWith(cutoff))
  const body=valid?({retail:arRetail,events:arEvents,auto:arAuto,filings:arFilings,coverage:arCoverage})[tab](db.archive,cutoff):'<p>日期无效，请重新选择。</p>'
  main.innerHTML=`<div class="ar-head"><h1>发布档案</h1><span>RELEASE ARCHIVE</span></div>
    <div class="ar-tabs">${tabs('tab',arTabs,tab)}</div>
    <div class="ar-controls">${dated?`<label>截至日期 <input type="date" data-key="asof" value="${valid?cutoff:''}"></label>
      ${cutoff?'<button data-key="asof" value="">重置</button>':''}`:'<small>按当前收录范围展示</small>'}
      <button data-action="export" ${download?'':'disabled'}>${csvIcon} ${tab==='coverage'?'导出年度覆盖 CSV':'导出 CSV'}</button></div>${body}
      <div class="ar-files"><span>下载本版全部数据（不受筛选影响）</span>
        <a href="edition.sqlite" download>SQLite 数据库</a>
        <a href="vintages.csv" download>社零修订 CSV</a>
        <a href="edition-manifest.json" download>文件校验清单</a></div>`
  if(tab==='coverage')arInitProof(db.archive)
  main.querySelector('.ar-review-export')?.addEventListener('click',()=>save('发布表逐值复核',[
    ['状态','指标','指标 ID','统计期','字段','口径与单位','复核前','发布稿','来源网址','表','行','列','SHA-256'],
    ...arReviewRows(db.archive).map(r=>[arReviewStatus[r.status]||r.status,metrics[r.series]?.name||r.series,r.series,r.period,r.field,(r.period.endsWith('-02')?'1-2 月合计 · ':'')+arReviewFields[r.field],r.observed,r.printed,r.url,r.table,r.row,r.column,r.sha256])]))
}
