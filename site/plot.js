// A calendar axis shared by the large plots, miniatures and export tables.
const blue = '#204fc2', orange = '#dc581e', colors = [blue, orange]
const number = (v, places = 1) => v == null ? '—' : v.toLocaleString('en-US', {
  minimumFractionDigits: places, maximumFractionDigits: Math.max(places, 2)
})
const fmt = (v, unit = '%') => v == null ? '—' : number(v, unit === '%' ? 1 : 0) + (unit === '%' ? '%' : ' ' + unit)
const month = p => +p.slice(0,4)*12 + (p.length===4 ? 12 : p[5]==='Q' ? +p[6]*3 : +p.slice(5))
const period = (p, pair=false) => p.length===4 ? p+' 年全年' : p.slice(0,4)+' 年 '+(p[5]==='Q' ? '第 '+p[6]+' 季度' : (pair?'1-2':+p.slice(5))+' 月')
const escapeText = s => String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const tooltip = document.getElementById('tip')
function showTip(x,y,html) {
  tooltip.innerHTML=html
  tooltip.hidden=false
  tooltip.style.left=Math.max(6,Math.min(x+14,innerWidth-tooltip.offsetWidth-8))+'px'
  tooltip.style.top=Math.max(6, y > tooltip.offsetHeight+22 ? y-tooltip.offsetHeight-12 : y+16)+'px'
}
function hideTip(){ tooltip.hidden=true }
function points(metric,field,years=0,end=Infinity) {
  const data=metric.rows.filter(r=>r[field]!=null && month(r.p)<=end)
  if (!data.length) return []
  const until=Number.isFinite(end)?end:month(data.at(-1).p)
  return data.filter(r=>!years||month(r.p)>until-years*12).map(r=>({...r,v:r[field],t:month(r.p)}))
}
function segments(series,field,rows) {
  const pieces=[]
  rows.forEach((r,i)=>{
    const prev=rows[i-1]
    const skip=series.freq==='Q'?3:r.pair?2:1
    // A two-month sum has no single-month counterpart on either side.
    const combinedAmount=field==='m' && series.fields[field][1]!=='%' && (r.pair || prev?.pair)
    const separated=prev && (combinedAmount || r.t-prev.t!==skip || series.breaks.some(p=>month(p)>prev.t && month(p)<=r.t)
      || (field==='ytd' && series.fields[field][1]!=='%' && r.p.slice(0,4)!==prev.p.slice(0,4)))
    if(!i || separated) pieces.push([])
    pieces.at(-1).push(r)
  })
  return pieces
}
function linePaths(item,x,y,small=false) {
  const {metric,field,rows,color}=item
  return segments(metric,field,rows).map(piece=>piece.length===1 ?
    `<circle cx="${x(piece[0].t)}" cy="${y(piece[0].v)}" r="${small?1.6:3}" fill="${color}"/>` :
    `<path d="${piece.map((r,i)=>(i?'L':'M')+x(r.t).toFixed(2)+' '+y(r.v).toFixed(2)).join(' ')}" stroke="${color}" stroke-width="${small?1.7:2.6}" stroke-linejoin="round" stroke-linecap="round" fill="none"/>`
  ).join('')
}
function spark(metric,field,end,years=2) {
  const rows=points(metric,field,years,end)
  if(!rows.length) return ''
  const vals=rows.map(r=>r.v), min=Math.min(...vals), max=Math.max(...vals)
  const x=t=>3+120*(t-(end-years*12+1))/(years*12-1), y=v=>min===max?19:34-29*(v-min)/(max-min)
  return `<svg class="spark" viewBox="0 0 127 39" aria-hidden="true">${min<0&&max>0?`<path stroke="#c6c7c5" stroke-dasharray="3 3" d="M0 ${y(0)}h125"/>`:''}
  ${linePaths({metric,field,rows,color:blue},x,y,true)}<circle cx="${x(rows.at(-1).t)}" cy="${y(rows.at(-1).v)}" r="2.6" fill="${blue}"/></svg>`
}
function draw(el,items) {
  const rows=items.flatMap(i=>i.rows)
  if(!rows.length){el.innerHTML='<p>所选时段暂无数据。</p>';return}
  const times=[...new Set(rows.map(d=>d.t))].sort((a,b)=>a-b)
  const unit=items[0].metric.fields[items[0].field][1]
  const w=el.clientWidth,h=el.clientHeight, right=w-18,bottom=h-36,top=18
  const vals=rows.map(d=>d.v)
  let low=Math.min(...vals),high=Math.max(...vals)
  if(unit==='%' && low>=0 && low<high*.55) low=0
  const raw=(high-low||1)/4.5,base=10**Math.floor(Math.log10(raw))
  const step=[1,2,2.5,5,10].find(k=>k*base>=raw)*base
  low=Math.floor(low/step)*step;high=Math.ceil(high/step)*step
  if(low===high){low-=step;high+=step}
  const label=n=>number(Math.abs(n)<1e-8?0:n,0)+(unit==='%'?'%':'')
  const left=12+Math.max(label(low).length,label(high).length)*7
  const x=t=>times.length===1?(left+right)/2:left+(right-left)*(t-times[0])/(times.at(-1)-times[0])
  const y=v=>bottom-(bottom-top)*(v-low)/(high-low)
  let grid=''
  for(let i=0;i<=Math.round((high-low)/step);i++){
    const n=low+i*step,zero=Math.abs(n)<1e-8
    grid+=`<line x1="${left}" x2="${right}" y1="${y(n)}" y2="${y(n)}" stroke="${zero?'#9da3ad':'#dadcd9'}" ${zero?'':'stroke-dasharray="3 4"'}/><text x="${left-10}" y="${y(n)+4}" text-anchor="end">${label(n)}</text>`
  }
  const count=Math.max(2,Math.min(times.length,Math.floor((right-left)/116)+1))
  const ticks=[...new Set(Array.from({length:count},(_,i)=>times[Math.round(i*(times.length-1)/(count-1))]))]
  let last=-Infinity
  ticks.forEach((t,i)=>{
    if(i<ticks.length-1 && (x(t)-last<86 || right-x(t)<90))return
    last=x(t)
    const tick=rows.find(r=>r.t===t)
    const label=tick.pair?tick.p.slice(0,4)+'.1-2':tick.p.replace('-','.')
    grid+=`<text x="${x(t)}" y="${h-9}" text-anchor="${i===0?'start':i===ticks.length-1?'end':'middle'}">${label}</text>`
  })
  const markup=items.map(item=>{
    const last=item.rows.at(-1)
    return !last?'':linePaths(item,x,y)+`<circle cx="${x(last.t)}" cy="${y(last.v)}" r="4.5" fill="${item.color}" stroke="white" stroke-width="1.5"/>`
  }).join('')
  el.innerHTML=`<svg width="${w}" height="${h}" aria-hidden="true">${grid}${markup}<g class="cursor"></g></svg>`
  el.tabIndex=0
  el.setAttribute('role','group')
  el.setAttribute('aria-label',items.map(i=>i.metric.name+' '+i.metric.fields[i.field][0]).join('、')+'。用左右方向键查看各期。')
  let i=times.length-1
  function focusAt(idx){
    i=Math.min(times.length-1,Math.max(0,idx))
    const t=times[i], row=rows.find(d=>d.t===t)
    const box=el.getBoundingClientRect()
    let msg='<b>'+period(row.p,row.pair)+'</b>', dots=''
    items.forEach(item=>{
      const r=item.rows.find(d=>d.t===t)
      msg+=`<div><i style="background:${item.color}"></i>${item.label||item.metric.name}　<strong>${fmt(r?.v,unit)}</strong></div>`
      if(r) dots+=`<circle cx="${x(t)}" cy="${y(r.v)}" r="5" fill="${item.color}" stroke="white" stroke-width="2"/>`
    })
    el.querySelector('.cursor').innerHTML=`<path d="M${x(t)} ${top}V${bottom}" stroke="#848991" stroke-dasharray="4 3"/>${dots}`
    showTip(box.left+x(t),box.top+y(row.v),msg)
  }
  el.onpointermove=el.onpointerdown=e=>{
    const dx=e.clientX-el.getBoundingClientRect().left
    focusAt(times.reduce((n,t,j)=>Math.abs(dx-x(t))<Math.abs(dx-x(times[n]))?j:n,0))
  }
  el.onkeydown=e=>{
    if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){
      e.preventDefault();focusAt(e.key==='Home'?0:e.key==='End'?times.length-1:i+(e.key==='ArrowLeft'?-1:1))
    }else if(e.key==='Escape')el.onblur()
  }
  el.onpointerleave=el.onblur=()=>{hideTip();el.querySelector('.cursor').innerHTML=''}
}
