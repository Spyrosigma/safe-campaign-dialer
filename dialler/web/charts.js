export const icon = (name) => `<svg class="ico" aria-hidden="true"><use href="/assets/icons.svg#${name}"/></svg>`;
export const fmt = n => n.toLocaleString('en-US');
const sum = (rows, k) => rows.reduce((s, row) => s + row[k], 0);
const blue = '#3565f6', teal = '#14b8a6';
const dayFormat = new Intl.DateTimeFormat('en-US',{timeZone:'Asia/Kolkata', month:'short', day:'numeric'});

function period(data, days) {
  const daily = new Map(data.activity.map(a => [a.day, a]));
  const today = new Date(new Date(data.now).getTime() + 19800000);
  // Use completed days before the first call of the day.
  const end = today.getTime() - (daily.has(today.toISOString().slice(0,10)) ? 0 : 86400000);
  return Array.from({length:days}, (_, i) => {
    const d = new Date(end - (days - i - 1) * 86400000);
    const day = d.toISOString().slice(0,10);
    return {label:dayFormat.format(new Date(day + 'T00:00:00Z')),total:0,answered:0,busy:0,no_answer:0,...daily.get(day)};
  });
}

// Horizontal tangents at each sample keep the lines within the measured range.
function curve(values, width, height, max) {
  const step = width/(values.length-1);
  const y = i => height - values[i]*height/max;
  let path = `M0,${y(0)}`;
  for(let i=1;i<values.length;i++){
    path += ` C${(i-.55)*step},${y(i-1)} ${(i-.45)*step},${y(i)} ${i*step},${y(i)}`;
  }
  return path;
}

function wave() {
  const paths = Array.from({length:34},(_,i)=> {
    const t=i/33;
    return `<path d="M-15 ${182-t*42} C82 ${160-t*48} 159 ${44+t*114} 244 ${93+t*59} S340 ${-5+t*96} 435 ${25+t*88}"/>`;
  });
  return `<svg class="wave" viewBox="0 0 400 170" preserveAspectRatio="none" fill="none" aria-hidden="true">
    <defs><linearGradient id="shine"><stop stop-color="white" stop-opacity="0"/><stop offset=".5" stop-color="#8edfff" stop-opacity=".45"/><stop offset="1" stop-color="#d4ffff" stop-opacity=".85"/></linearGradient></defs>
    <g stroke="url(#shine)" stroke-width=".95">${paths.join('')}</g></svg>`;
}

function spark(values, color, id) {
  const min = Math.min(...values)*.86;
  const path = curve(values.map(v=>v-min),100,38,Math.max(1,Math.max(...values)-min));
  return `<svg class="spark" viewBox="-2 -3 104 44" aria-hidden="true">
    <defs><linearGradient id="${id}" x2="0" y2="1"><stop stop-color="${color}" stop-opacity=".2"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></linearGradient></defs>
    <path d="${path} L100,40 H0 Z" fill="url(#${id})"/><path d="${path}" stroke="${color}" stroke-width="2.2" stroke-linecap="round" fill="none"/></svg>`;
}
function metric(iconName,label,value,foot,visual='',tone='blue'){
  return `<article class="card metric ${tone}"><div class="metric-title"><span class="tile">${icon(iconName)}</span>${label}</div>
    <strong>${value}</strong><div class="foot">${foot}</div>${visual}</article>`;
}
export function metrics(data) {
  const w = data.workspace, rows = period(data,14);
  const total = sum(data.activity,'total'), connected = sum(data.activity,'answered');
  const settled = total-w.active_calls;
  const rates = rows.map(r=>r.total ? 100*r.answered/r.total : 0);
  const slots = Array.from({length:Math.min(w.cap,10)},(_,i)=>
    `<i class="${i * Math.max(1,w.cap/10) < w.active_calls ? 'used':''}"></i>`).join('');
  return `<section class="metrics">
    <article class="card balance">${wave()}
      <div class="metric-title">${icon('Wallet')}Available minutes</div>
      <strong>${fmt(w.available_minutes)} <small>min</small></strong>
      <button class="topup" data-action="credits">${icon('Plus')}Add minutes</button>
    </article>
    ${metric('PhoneOutgoing','Total calls',fmt(total),'All campaigns',total?spark(rows.map(r=>r.total),blue,'calls'):'')}
    ${metric('PhoneCall','Answer rate',settled?(connected*100/settled).toFixed(1)+'%':'—',fmt(connected)+' answered',settled?spark(rates,teal,'rates'):'','teal')}
    ${metric('AudioLines','Active calls',`${w.active_calls} <small>/ ${w.cap}</small>`,`${w.reserved_minutes} min reserved`,`<div class="slots" aria-hidden="true">${slots}</div>`,'purple')}
  </section>`;
}

export function charts(data, days) {
  const rows=period(data,days);
  const parts=[['Answered','answered',blue],['No answer','no_answer',teal],['Busy','busy','#ffaf45']];
  const total=sum(rows,'total'), settled=parts.reduce((n,[,key])=>n+sum(rows,key),0);
  if (total>settled) parts.push(['Active','active','#9360ec']);
  const max=Math.max(4,...rows.map(r=>r.total));
  const unit=10**Math.floor(Math.log10(max/4));
  const step=Math.ceil(max/4/unit)*unit;
  const grid=Array.from({length:5},(_,i)=>`<div class="level" style="top:${i*25}%"><span>${fmt(step*(4-i))}</span></div>`);
  const dates=rows.map((row,i)=> i%(days===7?1:days===14?2:5)===0 || i===days-1 ?
    `<span style="left:${i*100/(days-1)}%">${row.label}</span>`:'');
  const series=(key,color)=>{
    const line=curve(rows.map(d=>d[key]),700,180,4*step);
    return `<linearGradient id="fill-${key}" x2="0" y2="1"><stop stop-color="${color}" stop-opacity=".17"/><stop offset="1" stop-color="${color}" stop-opacity=".008"/></linearGradient>
      <path d="${line} L700 180H0Z" fill="url(#fill-${key})"/><path d="${line}" fill="none" vector-effect="non-scaling-stroke" stroke-width="2.6" stroke-linecap="round" stroke="${color}"/>`;
  };
  const hits = rows.map((r,i)=>`<button class="hit" style="left:${i*100/(days-1)}%;width:${100/(days-1)}%;--a:${100-r.total*25/step}%;--b:${100-r.answered*25/step}%" aria-label="${r.label}, ${r.total} calls, ${r.answered} answered">
    <i></i><i></i><span class="tip ${i>rows.length/2?'flip':''}">${r.label}<br>${r.total} total calls<br>${r.answered} answered</span></button>`).join('');
  let offset=0, segments='',labels='';
  for(const [name,k,color] of parts){
    const n=k==='active'?total-settled:sum(rows,k), pct=total?n*100/total:0;
    const gap = n===total?0:Math.min(.65,pct*.2);
    if(n) segments+=`<circle cx="100" cy="100" r="85" fill="none" stroke="${color}" stroke-width="27" pathLength="100" stroke-dasharray="${pct-gap} 100" stroke-dashoffset="${-offset}" transform="rotate(-90 100 100)"/>`;
    offset+=pct;
    labels+=`<div><span class="legend"><i style="background:${color}"></i>${name}</span><b>${fmt(n)}</b><span>${pct.toFixed(1)}%</span></div>`;
  }
  return `<section class="charts">
   <article class="card activity">
    <div class="line"><h2>Call activity</h2><label class="select">${icon('CalendarDays')}
      <select id="period" aria-label="Time range for both charts">${[7,14,30].map(n=>`<option value="${n}" ${n===days?'selected':''}>Last ${n} days</option>`).join('')}</select>${icon('ChevronDown')}</label></div>
    <div class="legends"><span class="legend"><i></i>Total calls</span><span class="legend"><i style="background:${teal}"></i>Answered</span></div>
    <div class="plot">${grid.join('')}<svg viewBox="0 0 700 180" aria-hidden="true" preserveAspectRatio="none">${series('total',blue)}${series('answered',teal)}</svg>
    <div class="dates">${dates.join('')}</div>${hits}</div>
   </article>
   <article class="card outcomes">
    <div class="line"><h2>Call outcomes</h2><span class="muted range">${rows[0].label} – ${rows.at(-1).label}</span></div>
    <div class="distribution">
      <div class="ring"><svg viewBox="0 0 200 200" aria-hidden="true">${segments||'<circle cx="100" cy="100" r="85" fill="none" stroke="#edf1f8" stroke-width="27"/>'}</svg>
      <div><strong>${fmt(total)}</strong><span>Total calls</span></div></div>
      <div class="breakdown">${labels}</div>
    </div>
   </article></section>`;
}
