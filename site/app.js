const db=JSON.parse(document.getElementById('data').textContent)
const metrics=Object.fromEntries(db.metrics.map(m=>[m.id,m]))
const retail=id=>metrics['nbs-retail-'+id]
const main=document.getElementById('main')
const headline=retail('total'), latest=headline.rows.at(-1).p
const categories=db.metrics.filter(m=>m.id.startsWith('nbs-retail-cat-')||m.id==='nbs-retail-auto')
const fieldOf=m=>Object.keys(m.fields)[0]
const abbr=m=>m.name.replace('限额以上 · ','').replace('家用电器和音像器材类','家电和音像器材').replace('服装、鞋帽、针纺织品类','服装鞋帽和针纺织品')
const csvIcon='<svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M10 2v11M5 8l5 5 5-5M2 13v4h16v-4"/></svg>'
const viewIcon='<svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M2 3h16v14H2zM2 8h16M2 12h16M8 8v9"/></svg>'
let route, args, plot, download, clickRow
const val=k=>args.get(k)
const url=(page,params={})=>'#'+page+(Object.keys(params).length?'?'+new URLSearchParams(params):'')
function change(changes){
  const next=new URLSearchParams(args)
  for(const [k,v] of Object.entries(changes))v==null?next.delete(k):next.set(k,v)
  location.hash=route+'?'+next
}
const options=(map,active)=>Object.entries(map).map(([v,label])=>`<option value="${escapeText(v)}" ${v===active?'selected':''}>${escapeText(label)}</option>`).join('')
const select=(k,label,map,active)=>`<select aria-label="${label}" data-key="${k}">${options(map,active)}</select>`
const tabs=(k,map,active)=>`<div class="tabs">${Object.entries(map).map(([id,t])=>`<button data-key="${k}" value="${id}" aria-pressed="${id===active}">${t}</button>`).join('')}</div>`
const years=()=>['1','3','5','all'].includes(val('years'))?val('years'):'3'
const ranges=()=>tabs('years',{'1':'近 1 年','3':'近 3 年','5':'近 5 年',all:'全部'},years())
const link=(metric,field,opts={})=>url('detail',{id:metric.id,field:field||fieldOf(metric),...opts})
const source=(m,p)=>db.links[m.topic]?.[p]||m.url
const external=(u,t)=>`<a class="external" href="${escapeText(u)}" target="_blank" rel="noopener noreferrer">${t} ↗</a>`
const section=(title,extra='')=>`<div class="section"><h2>${title}</h2>${extra}</div>`
const getRow=(m,p)=>m.rows.find(r=>r.p===p)
function save(name,rows) {
  const text=rows.map(row=>row.map(v=>'"'+String(v??'').replaceAll('"','""')+'"').join(',')).join('\r\n')
  const a=document.createElement('a')
  a.download=name+'.csv'
  a.href=URL.createObjectURL(new Blob(['\ufeff'+text],{type:'text/csv;charset=utf-8'}))
  a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500)
}
function seriesCSV(items) {
  save(items.map(i=>i.metric.name).join('-'),[['指标','期间','合并月数','口径','数值','单位','来源','网址','说明'],
    ...items.flatMap(({metric:m,field:f,rows})=>rows.map(r=>[m.name,r.p,r.pair?2:m.freq==='M'?1:'',m.fields[f][0],r.v,m.fields[f][1],m.agency,source(m,r.p),m.notes]))])
}
function table(headers,rows) {
  return `<div class="scroll"><table><thead><tr>${headers.map(t=>'<th scope="col">'+t+'</th>').join('')}</tr></thead>
    <tbody>${rows.map(row=>'<tr>'+row.map((v,i)=>i?'<td>'+v+'</td>':'<th scope="row">'+v+'</th>').join('')+'</tr>').join('')}</tbody></table></div>`
}
const toolButtons=()=>`<div class="tools"><button data-key="view" value="${val('view')==='table'?'chart':'table'}">${viewIcon}${val('view')==='table'?'看图表':'看数据'}</button><button data-action="export">${csvIcon} CSV</button></div>`
function chart(items) {
  download=()=>seriesCSV(items)
  if(val('view')==='table'){
    const ts=[...new Set(items.flatMap(i=>i.rows.map(r=>r.t)))].sort((a,b)=>b-a)
    return '<div class="gridTable">'+table(['报告期',...items.map(i=>i.label||i.metric.name)],ts.map(t=>{
      const rr=items.map(item=>item.rows.find(r=>r.t===t)),r=rr.find(Boolean)
      return [period(r.p,r.pair),...rr.map((r,i)=>fmt(r?.v,items[i].metric.fields[items[i].field][1]))]
    }))+'</div>'
  }
  plot=()=>draw(document.querySelector('.plot'),items)
  return '<div class="plot"></div>'
}
function item(metric,field,i,until,yrs=years(),label){
  return {metric,field,color:colors[i],rows:points(metric,field,+yrs||0,until),label}
}
function reading(it,end) {
  const {metric:m,field:f,color,rows}=it
  const r=rows.at(-1), unit=m.fields[f][1]
  const text=fmt(r?.v,unit)
  const html=`<span class="legend"><i style="background:${color}"></i>${it.label||m.name}</span>
    <strong style="color:${color}">${text}</strong>
    ${r && (end==null||r.t!==end)?'<small>'+period(r.p,r.pair)+'</small>':''}`
  return route==='home'?`<a class="reading" href="${link(m,f,{end:r?.p||latest})}">${html}</a>`:'<div class="reading">'+html+'</div>'
}
const ytd=()=>val('mode')==='ytd'
const mode=()=>tabs('mode',{m:'当期同比',ytd:'累计同比'},ytd()?'ytd':'m')
function home() {
  const f=ytd()?'ytd_yoy':'m_yoy',amount=ytd()?'ytd':'m'
  const dates=headline.rows.filter(r=>r.p>='2023-02'&&r[f]!=null).reverse()
  const r=dates.find(r=>r.p===val('p'))||dates[0], t=month(r.p)
  const items=[item(headline,f,0,t,years(),'社会消费品零售总额'),item(retail('ex-auto'),f,1,t,years(),'除汽车以外')]
  const side=[['goods','商品零售'],['catering','餐饮收入'],['urban','城镇零售'],['rural','乡村零售']]
  const dateControl=select('p','报告期',Object.fromEntries(dates.map(r=>[r.p,period(r.p,r.pair)])),r.p)
  const mini=side.map(([id,name])=>{
    const m=retail(id),current=getRow(m,r.p)
    return `<a class="sideRow" href="${link(m,f,{end:r.p})}"><div>${name}<small>${fmt(current?.[amount],'亿元')}</small></div>${spark(m,f,t)}<strong>${fmt(current?.[f])}</strong><b>›</b></a>`
  }).join('')
  main.innerHTML=`<div class="pageHead"><div><h1>消费概览</h1><span class="date">${dateControl}</span></div>${mode()}</div>
    <div class="lead">
      <article class="primary"><div class="titleRow"><h2>社零增速</h2>${ranges()}</div>
        <div class="readings">${items.map(it=>reading(it,t)).join('')}</div>
        ${chart(items)}
        <div class="meta"><span>${external(source(headline,r.p),'国家统计局')}　1-2 月合并发布</span><a class="external" href="#archive">追踪环比修订 →</a>${toolButtons()}</div>
      </article>
      <aside><div class="titleRow"><h2>零售分项</h2><small>近两年 · ${ytd()?'累计':'当期'}同比</small></div>
       <a class="total" href="${link(headline,amount,{end:r.p})}"><span>${ytd()?'年初至本期':'当期'}社零总额</span><strong>${number(r[amount],0)} <em>亿元</em></strong></a>
       ${mini}</aside>
    </div>
    ${heatmap(r.p,f)}
    ${section('居民收支与消费环境','<a class="external" href="#library">全部指标 →</a>')}
    <div class="context">${['nbs-income-disposable','nbs-consumption-expenditure','nbs-cpi-yoy','nbs-urban-unemp','nbs-70city-resale-mom','spb-express-volume'].map(id=>{
      const m=metrics[id],k=fieldOf(m),d=points(m,k,0,t).at(-1)
      return !d?'':`<a href="${link(m,k,{end:d.p})}"><div>${m.name}<small>${period(d.p,d.pair)} · ${m.fields[k][0]}</small></div><div class="spread"><strong>${fmt(d.v,m.fields[k][1])}</strong>${spark(m,k,d.t,3)}</div></a>`
    }).join('')}</div>`
}
function heatmap(p,f){
  const months=headline.rows.filter(r=>r.p<=p&&r.p>='2023-02'&&r[f]!=null).slice(-12)
  const rows=categories.map(m=>({m,v:getRow(m,p)?.[f]})).sort((a,b)=>(b.v??-Infinity)-(a.v??-Infinity))
  const shade=v=>v==null?'#edede9':v<0?['#fce4d5','#f7be9e','#ed8958','#bd4815'][bucket(v)]:v===0?'#efefed':['#e4ecfc','#c0d3fa','#7da2ef','#315fc6'][bucket(v)]
  function bucket(v){return +(Math.abs(v)>=3)+ +(Math.abs(v)>=6)+ +(Math.abs(v)>=10)}
  const heat=rows.map(({m,v})=>`<tr><th scope="row"><a href="${link(m,f,{end:p})}">${abbr(m)}</a></th>
    ${months.map(r=>{
      const n=getRow(m,r.p)?.[f]
      return `<td style="background:${shade(n)};color:${Math.abs(n)>=10?'white':'#202934'}"><a title="${abbr(m)} · ${period(r.p,r.pair)} · ${fmt(n)}" href="${link(m,f,{end:r.p})}">${number(n)}</a></td>`
    }).join('')}<td class="rank">${fmt(v)}</td></tr>`).join('')
  clickRow=()=>save('限额以上商品零售同比',[['商品类别',...months.map(r=>period(r.p,r.pair)+' '+headline.fields[f][0]+'（%）')],...rows.map(({m})=>[m.name,...months.map(r=>getRow(m,r.p)?.[f])])])
  const key=[-11,-7,-4,-1,0,1,4,7,11].map(v=>`<i style="background:${shade(v)}"></i>`).join('')
  return `${section('商品零售热力图',`<div class="heatKey">≤ −10% <span>${key}</span> ≥ 10% <button data-action="rows">${csvIcon} CSV</button></div>`)}
  <p class="sub">限额以上单位 · ${ytd()?'累计':'当期'}同比（%） · 按所选报告期增速排序</p>
  <div class="heatScroll"><table class="heat"><thead><tr><th>商品类别</th>${months.map(r=>'<th>'+r.p.slice(2,4)+'.'+(r.pair?'1-2':r.p.slice(5))+'</th>').join('')}<th>本期</th></tr></thead><tbody>${heat}</tbody></table></div>`
}
function library(){
  const group=Object.hasOwn(db.groups,val('group'))?val('group'):''
  const all={'':'全部指标',...db.groups}
  main.innerHTML=`<div class="pageHead"><h1>指标库</h1><button class="border" data-action="export">${csvIcon} 导出筛选结果</button></div>
   <div class="filters"><input type="search" placeholder="搜索指标、机构或关键词" aria-label="搜索指标" value="${escapeText(val('q')||'')}">
   ${select('group','主题',all,group)}${select('freq','频率',{'':'全部频率',M:'月度',Q:'季度'},val('freq'))}</div>
   <div class="result"></div>`
  const input=main.querySelector('input')
  function filter(){
    const q=input.value.trim().toLowerCase()
    const matches=db.metrics.filter(m=>(!group||m.group===group)&&(!['M','Q'].includes(val('freq'))||m.freq===val('freq'))&&
      (m.name+' '+m.id+' '+m.agency+' '+db.groups[m.group]+(m===headline?' 社零':'')).toLowerCase().includes(q))
    const listing=Object.keys(db.groups).map(k=>matches.filter(m=>m.group===k)).flat()
    download=()=>seriesCSV(listing.flatMap(m=>Object.keys(m.fields).map(f=>item(m,f,0,Infinity,0))))
    main.querySelector('[data-action=export]').disabled=!listing.length
    main.querySelector('.result').innerHTML=`<p class="sub">共 ${listing.length} 项 · 趋势线显示各指标末期往前的三年</p>`+
      listing.map(m=>{
        const f=fieldOf(m),r=points(m,f).at(-1)
        return `<a class="libraryRow" href="${link(m,f)}"><small>${db.groups[m.group]}</small><div>${m.name}<small>${m.agency} · ${m.fields[f][0]} ${m.retired?'· 已停更':''}</small></div>${spark(m,f,r.t,3)}<strong>${fmt(r.v,m.fields[f][1])}</strong><time>${period(r.p,r.pair)}</time><b>›</b></a>`
      }).join('')+(listing.length?'':'<p>没有匹配的指标。<a class="external" href="#library">清除筛选</a></p>')
  }
  input.oninput=()=>{
    args.set('q',input.value)
    history.replaceState(null,'','#library?'+args)
    filter()
  }
  filter()
  if(val('search'))input.focus()
}
function detail(){
  const m=Object.hasOwn(metrics,val('id'))?metrics[val('id')]:headline
  const f=Object.hasOwn(m.fields,val('field'))?val('field'):fieldOf(m)
  const available=points(m,f).reverse()
  const end=available.find(r=>r.p===val('end'))||available[0]
  const basis=new Map(available.map(r=>[r.t,!!r.pair]))
  const peers=db.metrics.filter(n=>n!==m&&n.group===m.group&&n.freq===m.freq&&n.fields[f]?.join()===m.fields[f].join()&&
    points(n,f,+years()||0,end.t).some(d=>basis.has(d.t))&&
    points(n,f,+years()||0,end.t).every(d=>!basis.has(d.t)||basis.get(d.t)===!!d.pair))
  const compare=peers.find(n=>n.id===val('compare'))
  const items=[item(m,f,0,end.t)]
  if(compare)items.push(item(compare,f,1,end.t))
  const notes=items.map(({metric:n,rows})=>{
    const p=rows.at(-1).p
    const breaks=n.breaks.filter(b=>month(b)>rows[0].t&&month(b)<=end.t)
    return `<div class="source"><h3>${n.name} · ${external(source(n,p),n.agency)}</h3>
       <p>${n.freq==='M'?'月度':'季度'} · ${n.fields[f][0]}（${n.fields[f][1]}） · 所选区间共 ${rows.length} 期 · ${db.links[n.topic]?.[p]?'对应发布稿':'来源目录'}${n.retired?' · 已停更':''}</p>
       <p>${n.notes}${breaks.map(b=>period(b)+' 起统计口径调整，图中断开。').join('')}</p></div>`
  }).join('')
  main.innerHTML=`<div class="back"><a href="${url('library',{group:m.group})}">指标库 / ${db.groups[m.group]}</a></div>
    <h1>${m.name}</h1><div class="filters">
    ${select('field','口径',Object.fromEntries(Object.entries(m.fields).map(([k,a])=>[k,a[0]+'（'+a[1]+'）'])),f)}
    ${select('end','截止期',Object.fromEntries(available.map(r=>[r.p,'截至 '+period(r.p,r.pair)])),end.p)}
    ${peers.length?select('compare','对比指标',{'':'＋ 对比同口径指标',...Object.fromEntries(peers.map(n=>[n.id,n.name]))},compare?.id||''):''}</div>
    <article class="detail"><div class="titleRow">${ranges()}${toolButtons()}</div><div class="readings">${items.map(i=>reading(i)).join('')}</div>
    ${chart(items)}</article>${notes}`
}
function cities(){
  const market=val('market')==='new_home'?'new_home':'resale_home'
  const field=val('field')==='m_yoy'?'m_yoy':'m'
  const city=Object.hasOwn(db.cities,val('city'))?val('city'):'上海'
  const p=db.periods.includes(val('p'))?val('p'):db.periods.at(-1), pos=db.periods.indexOf(p)
  const names={new_home:'新房',resale_home:'二手房'}
  const cityItems=Object.keys(names).map((k,i)=>{
    const rows=db.periods.map((p,j)=>({p,[field]:db.cities[city][k][field][j]}))
    const m={name:city+' · '+names[k],rows,fields:{[field]:[field==='m'?'环比':'同比','%']},agency:'国家统计局',topic:'housing',url:'https://data.stats.gov.cn/',freq:'M',breaks:[]}
    return item(m,field,i,month(p))
  })
  const ranked=Object.keys(db.cities).map(name=>({name,v:db.cities[name][market][field][pos]})).sort((a,b)=>(b.v??-Infinity)-(a.v??-Infinity))
  const key=field==='m'?'环比':'同比', max=Math.max(.1,...ranked.map(d=>Math.abs(d.v)))
  clickRow=()=>save('城市房价-'+p,[['城市','期间','住宅类型',key+'（%）','来源'],...ranked.map(d=>[d.name,p,names[market],d.v,source(cityItems[0].metric,p)])])
  main.innerHTML=`<div class="pageHead"><div><h1>70 城房价</h1><span class="date">${select('p','报告期',Object.fromEntries([...db.periods].reverse().map(p=>[p,period(p)])),p)}</span></div>${tabs('field',{m:'环比',m_yoy:'同比'},field)}</div>
    <article class="detail"><div class="titleRow">${select('city','城市',Object.fromEntries(Object.keys(db.cities).map(k=>[k,k])),city)}${ranges()}</div>
    <div class="readings">${cityItems.map(it=>it.rows.at(-1)?.p===p?reading(it,month(p)):`<div class="reading">${it.metric.name}<strong>—</strong></div>`).join('')}</div>
    ${chart(cityItems)}
    <div class="meta">${external(source(cityItems[0].metric,p),'国家统计局 · 住宅销售价格指数')}${toolButtons()}</div></article>
    ${section('城市涨跌',tabs('market',names,market))}
    <div class="meta"><span>${names[market]}${key} · 上涨 ${ranked.filter(d=>d.v>0).length} 城　持平 ${ranked.filter(d=>d.v===0).length} 城　下跌 ${ranked.filter(d=>d.v<0).length} 城</span><button data-action="rows">${csvIcon} CSV</button></div>
    <div class="ranks">${ranked.map(d=>`<a href="${url('cities',{city:d.name,market,field,p,years:years()})}" class="${city===d.name?'selected':''}">${d.name}<span><i style="width:${Math.abs(d.v)/max*50}%;${d.v<0?'right':'left'}:50%;background:${d.v<0?orange:blue}"></i></span><strong>${fmt(d.v)}</strong></a>`).join('')}</div>`
}
function methods(){
  const rows=db.metrics.map(m=>{
    const a=m.rows[0],b=m.rows.at(-1)
    return [`<a class="external" href="${link(m)}">${m.name}</a>`,m.freq==='Q'?'季度':'月度',a.p,b.p,m.rows.length,
      m.retired?'已停更':m.id==='nbs-cpi-yoy'?'2001 年前环比待核':m.held.length?`<details><summary>${m.held.length} 期待核</summary>${m.held.join('、')}</details>`:'—',external(source(m,b.p),m.agency)]
  })
  main.innerHTML=`<div class="pageHead"><h1>数据说明</h1></div>
   <div class="notes">
   <article><h2>零售额和居民消费支出</h2><p>社零统计售给个人和社会集团的实物商品及餐饮收入。教育、医疗等服务支出可查住户调查。住户调查按人均统计，两组金额不能直接相加。</p></article>
   <article><h2>当期和累计</h2><p>当期同比与上年同一报告期相比，累计同比从年初算起。社零通常将 1-2 月合并，保留公布的增速。每年累计金额重新起算。年度数据保留全年标签，缺失值不补零。</p></article>
   <article><h2>如何读图</h2><p>折线按日历间隔绘制。合并期的零售金额单独标点。断线表示数据缺失、口径调整或累计金额跨年。热力图蓝色表示增长，橙色表示下降，颜色在 3%、6%、10% 处分档。点击单元格可查截至该期的历史。</p></article>
   <article><h2>来源和修订</h2><p>来源链接优先指向所选期发布稿，无法定位时指向数据库或机构来源页。历史记录可能含后续修订。<a href="#archive?tab=coverage&proof=1">查看历史证据核查</a>。财政部部分报告只列当月税额，<a href="#archive?tab=coverage&proof=tax">单独查看当月数据</a>。<a href="#archive?tab=coverage&review=1">查看社零原表复核与更正记录</a>。网上商品当期估算不展示未经核实的同比。</p></article>
   </div>${section('数据覆盖','<span>'+rows.length+' 项指标 · 另含 <a class="external" href="#cities">70 城房价</a></span>')}
   ${table(['指标','频率','起始期','末期','期数','状态','来源'],rows)}`
}
function render(){
  const [page,q]=location.hash.slice(1).split('?')
  const old=route, prev=args
  route=['library','detail','cities','methods','archive'].includes(page)?page:'home'
  args=new URLSearchParams(q)
  plot=download=clickRow=null
  hideTip()
  document.querySelectorAll('nav a').forEach(el=>{
    const selected=el.hash==='#'+(route==='detail'?'library':route)
    if(selected)el.setAttribute('aria-current','page');else el.removeAttribute('aria-current')
  })
  ;({home,library,detail,cities,methods,archive})[route]()
  document.title=main.querySelector('h1').textContent+' · 中国消费追踪'
  if(old!==route||prev?.get('city')!==val('city'))window.scrollTo(0,0)
  plot?.()
  const heat=main.querySelector('.heatScroll')
  if(heat) heat.scrollLeft=heat.scrollWidth
}
main.addEventListener('change',event=>{
  const el=event.target
  if(el.matches('input[data-key=asof]'))change({asof:el.value||null,release:null,ref:main.querySelector('select[data-key=ref]')?.value||val('ref')})
  if(el.matches('select[data-key]'))change({[el.dataset.key]:el.value,...(el.dataset.key==='field'?{end:null}:{}),...(el.dataset.key==='ref'?{release:null}:{}),search:null})
})
main.addEventListener('click',event=>{
  const b=event.target.closest('button')
  if(!b)return
  if(b.dataset.key)change({[b.dataset.key]:b.value})
  if(b.dataset.action==='export')download()
  if(b.dataset.action==='rows')clickRow()
})
window.addEventListener('hashchange',render)
window.addEventListener('resize',()=>{hideTip();plot?.()})
window.addEventListener('scroll',hideTip,{passive:true})
document.addEventListener('keydown',e=>{
  if(e.key==='/'&&!e.metaKey&&!e.ctrlKey&&e.target.tagName!=='INPUT'){
    e.preventDefault()
    if(route==='library')main.querySelector('input').focus()
    else location.hash='library?search=1'
  }
})
render()
