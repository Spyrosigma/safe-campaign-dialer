import {icon, fmt, metrics, charts} from './charts.js';

const $ = s => document.querySelector(s);
const page = $('#page'), modal = $('#modal');
const safe = value => String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const key = () => crypto.randomUUID();
const date = (value, options={month:'short', day:'numeric', year:'numeric'}) =>
  value ? new Date(value).toLocaleString('en-US',{timeZone:'Asia/Kolkata',...options}) : '—';
const when = value => date(value,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'})+' IST';
const store = 'dialtone.';
let spaces = JSON.parse(localStorage.getItem(store+'spaces')||'[]');
let current = localStorage.getItem(store+'current');
let data, fingerprint, requestNumber=0, period=14, search='', filter='', toastTimer;
let detailId, loadingDetails=false;
const root=()=>'/workspaces/'+current;
const space=()=>spaces.find(s=>s.id===current);
const title=c=>c.name||'Campaign '+c.id.slice(0,8);
const slotName=s=>s.name.trim().split(/\s+/).slice(0,2).map(w=>w[0]).join('').toUpperCase();
function message(text){
  $('#toast').textContent=text;
  $('#toast').hidden=false;
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>$('#toast').hidden=true,3500);
}

async function api(path,body,token,method=body===undefined?'GET':'POST'){
  const headers={};
  if(method==='POST') headers['Idempotency-Key']=token||key();
  if(body!==undefined && !(body instanceof FormData)){
    headers['Content-Type']='application/json';
    body=JSON.stringify(body);
  }
  const res=await fetch(path,{method,body,headers,cache:'no-store'});
  const info=await res.json().catch(()=>({}));
  if(!res.ok){
    const detail=info.detail;
    const msg=Array.isArray(detail)?detail.map(i=>i.msg).join(' '):detail;
    throw Object.assign(new Error(msg||'Request failed. Try again.'),{status:res.status});
  }
  return info;
}

function route(){
  return ['campaigns','blocked'].includes(location.hash.slice(1))?location.hash.slice(1):'overview';
}
function remember(id,name){
  if(!spaces.some(s=>s.id===id))spaces.push({id,name});
  localStorage.setItem(store+'spaces',JSON.stringify(spaces));
  localStorage.setItem(store+'current',id);
  current=id;
}
async function boot(){
  try{
    // Leave previous demo data intact. Start clean once, then remember the selection.
    if(!space() || !localStorage.getItem(store+'initial')){
      const token=localStorage.getItem(store+'initial')||key();
      const initial=await api('/workspaces',{minutes:0,cap:2},token);
      remember(initial.workspace_id,'My workspace');
      localStorage.setItem(store+'initial',token);
    }
    await refresh(true);
  }catch(err){offline(err);}
}
function offline(err){
  $('#warning').hidden=false;
  $('#warning').innerHTML=`${safe(err.message)} <button data-action="refresh">Try again</button>`;
}
async function refresh(force=false){
  if(!space())return;
  const seq=++requestNumber;
  try{
    const snap=await api(root());
    if(seq!==requestNumber)return;
    $('#warning').hidden=true;
    const signature=JSON.stringify({...snap,now:null});
    data=snap;
    if(force||fingerprint!==signature){
      fingerprint=signature;
      render();
    }
    if(detailId)await refreshDetail();
  }catch(err){
    if(seq!==requestNumber)return;
    if(err.status===404){
      spaces=spaces.filter(s=>s.id!==current);
      localStorage.removeItem(store+'initial');
      localStorage.setItem(store+'spaces',JSON.stringify(spaces));
      current=spaces[0]?.id;
      return boot();
    }
    offline(err);
  }
}

const states={
  draft:'Draft',scheduled:'Scheduled',running:'Running',completed:'Completed',waiting:'Waiting for credit',
  answered:'Answered',busy:'Busy',no_answer:'No answer',active:'Active'
};
const badge=status=>`<span class="badge ${status}">${states[status]}</span>`;
function state(c){
  if(!c.started)return 'draft';
  if(!c.pending&&!c.active)return 'completed';
  if(c.active)return 'running';
  if(data.next_opening)return 'scheduled';
  if(!data.workspace.available_minutes&&!data.workspace.active_calls)return 'waiting';
  return 'running';
}
function progress(c){
  const done=c.total-c.pending-c.active;
  const pct=c.total?Math.floor(done*100/c.total):0;
  return `<div class="progress"><div class="track"><div style="width:${pct}%"></div></div>${pct}%</div>`;
}
function campaignTable(all){
  const list=data.campaigns.filter(c=>(!filter||filter===state(c))&&title(c).toLowerCase().includes(search.toLowerCase()));
  if(!list.length)return `<div class="empty">${data.campaigns.length?'No campaigns match these filters.':'Upload a CSV to create your first campaign.'}</div>`;
  const rows=(all?list:list.slice(0,5)).map(c=>{
    const i=data.campaigns.indexOf(c)%5;
    return `<tr data-action="details" data-id="${c.id}">
      <td><button class="plain name" data-action="details" data-id="${c.id}"><span class="tile ${['blue','purple','teal','amber','pink'][i]}">${icon(['Megaphone','Phone','RefreshCw','CalendarDays','Users'][i])}</span><span>${safe(title(c))}</span></button></td>
      <td>${badge(state(c))}</td><td>${fmt(c.total)}</td><td>${progress(c)}</td><td>${fmt(c.answered)}</td>
      <td class="muted">${date(c.created_at)}</td><td>${icon('ChevronRight')}</td></tr>`;
  }).join('');
  return `<table><thead><tr>${['Campaign name','Status','Leads','Progress','Answered','Created',''].map(v=>'<th>'+v+'</th>').join('')}</tr></thead><tbody>${rows}</tbody></table>`;
}
function campaignSection(all){
  if(!data.campaigns.length)return `<section class="card first">
    <span class="tile blue">${icon('FileSpreadsheet')}</span>
    <h2>No campaigns yet</h2>
    <p>Upload a lead list or try the sample CSV. You can review it before calling.</p>
    <button data-action="new">${icon('Upload')}Create your first campaign</button>
  </section>`;
  return `<section class="card table-card">
   <div class="table-head line">${all?`<label class="finder">${icon('Search')}<input aria-label="Search campaigns" id="search" placeholder="Search campaigns" value="${safe(search)}"></label>
   <label class="select">${icon('ListFilter')}<select id="filter" aria-label="Filter by status"><option value="">All statuses</option>${Object.keys(states).slice(0,5).map(s=>`<option value="${s}" ${filter===s?'selected':''}>${states[s]}</option>`).join('')}</select>${icon('ChevronDown')}</label>`:
   `<h2>Recent campaigns</h2><a class="link" href="#campaigns">View all ${icon('ArrowRight')}</a>`}</div>
   <div class="table-wrap" id="rows">${campaignTable(all)}</div></section>`;
}
function blockedList(){
  return `<section class="card table-card"><div class="line table-head"><h2>Blocked numbers (${data.blocked.length})</h2>${icon('ShieldCheck')}</div>
  ${data.blocked.map(n=>`<div class="blocked-row">${icon('PhoneOff')} +91 ${safe(n.slice(3,8))} ${safe(n.slice(8))}</div>`).join('')||'<div class="empty">No numbers have been blocked.</div>'}</section>`;
}
function render(){
  const section=route(), overview=section==='overview',blocked=section==='blocked';
  const heading=overview?'Campaign overview':blocked?'Do not call':'Campaigns';
  document.title=heading+' · Dialtone';
  document.querySelectorAll('nav a').forEach(a=>a.setAttribute('aria-current',a.hash==='#'+section?'page':'false'));
  $('.switch').innerHTML=`<span class="avatar">${safe(slotName(space()))}</span><b>${safe(space().name)}</b>${icon('ChevronDown')}`;
  const focused=document.activeElement.id, position=$('#search')?.selectionStart, scroll=$('#rows')?.scrollLeft;
  page.innerHTML=`<div class="page-header line">
    <div><h1>${heading}</h1>
    <div class="sub">${blocked?'Blocked numbers are skipped before every new attempt across this workspace.':
      `${icon('Clock3')} Calling hours <b>9:00 AM – 9:00 PM IST</b><span class="separator">·</span>${data.next_opening?'Closed until '+when(data.next_opening):'Open now'}`}</div></div>
    <div class="actions">${overview?`<button data-action="race">${icon('Play')}Run demo</button>`:''}
    ${blocked?`<button data-action="block" class="primary">${icon('Plus')}Block number</button>`:
      `<button data-action="new" class="primary">${icon('Plus')}New campaign</button>`}</div></div>
    ${overview?metrics(data)+(data.activity.length ? charts(data,period) : ''):''}
    ${blocked?blockedList():campaignSection(!overview)}
    <footer>${icon('ShieldCheck')} Simulated calls and credits only. Use synthetic numbers.</footer>`;
  if(scroll&&$('#rows'))$('#rows').scrollLeft=scroll;
  if(['search','filter','period'].includes(focused))document.getElementById(focused)?.focus();
  if(focused==='search'&&position!=null)$('#search')?.setSelectionRange(position,position);
}
function show(title,body,kind=''){
  detailId=null;
  modal.className=kind;
  modal.innerHTML=`<div class="line modal-top"><h2 id="modal-title">${safe(title)}</h2><button class="plain close" aria-label="Close" data-action="close">${icon('X')}</button></div>
      ${body}<div class="error" role="alert" hidden></div>`;
  if(!modal.open)modal.showModal();
}
function report(err){
  if(!modal.open)return message(err.message);
  const box=$('.error');
  box.hidden=false;
  box.textContent=err.message;
}
function form(name,fields,submit,onSubmit){
  show(name,`<form>${fields}<div class="form-end"><button type="button" data-action="close">Cancel</button><button type="submit" class="primary">${submit}</button></div></form>`);
  const el=modal.querySelector('form');
  let token=key();
  el.oninput=()=>{token=key()};
  el.onsubmit=async event=>{
    event.preventDefault();
    const submitter=el.querySelector('[type=submit]');
    if(submitter.disabled)return;
    submitter.disabled=true;
    $('.error').hidden=true;
    try{await onSubmit(new FormData(el),token);}
    catch(err){report(err);}
    finally{submitter.disabled=false;}
  };
  el.querySelector('input')?.focus();
}
function input(label,name,type='text',attrs=''){
  return `<label class="field">${label}<input type="${type}" name="${name}" required ${attrs}></label>`;
}
const amount=input('Minutes','minutes','number','min="1" max="1000000" value="3"');
function credits(){
  const w=data.workspace;
  form('Add minutes',`<p>${fmt(w.available_minutes)} available · ${fmt(w.spent_minutes)} spent · ${w.reserved_minutes} reserved</p>
  ${amount}<p>These are simulated credits. No payment is required.</p>`,'Add minutes',async(f,t)=>{
    await api(root()+'/credits',{minutes:+f.get('minutes')},t);
    modal.close(); await refresh(true);message('Minutes added to your workspace.');
  });
}
function block(){
  form('Block number',`<p>This blocks all future attempts for this number in ${safe(space().name)}. Active calls can finish.</p>
    ${input('Indian mobile number','phone','tel','placeholder="+91 98765 43210" maxlength="40"')}`,'Block number',async f=>{
    await api(root()+'/do-not-call',{phone:f.get('phone')},null,'PUT');
    modal.close();await refresh(true);message('Number added to the do-not-call list.');
  });
}
function switcher(){
  show('Workspaces',`<p>Workspaces saved in this browser</p>
    ${spaces.map(s=>`<button class="space plain" data-action="select" data-id="${s.id}"><span class="avatar">${safe(slotName(s))}</span>${safe(s.name)}${s.id===current?icon('Check'):''}</button>`).join('')}
    <button class="wide" data-action="create">${icon('Plus')}Create workspace</button>
    <button class="wide plain" data-action="connect">Open by workspace ID</button>
    <div class="small-id">Current ID<br>${current}</div>`);
}
function workspace(connect=false){
  form(connect?'Open workspace':'Create workspace',input('Workspace name','name','text','maxlength="40" placeholder="Sales team" pattern=".*\\S.*"')+
    (connect?input('Workspace ID','wid','text','minlength="36" maxlength="36"'):
    input('Prepaid minutes','minutes','number','value="3" min="0" max="1000000"')+
    input('Max simultaneous calls','cap','number','value="2" min="1" max="100"')),'Continue',async(f,t)=>{
      let id;
      if(connect){
        id=f.get('wid').trim().toLowerCase();
        if(!/^[0-9a-f-]{36}$/.test(id))throw Error('Enter a valid workspace ID.');
        await api('/workspaces/'+id);
      }else id=(await api('/workspaces',{minutes:+f.get('minutes'),cap:+f.get('cap')},t)).workspace_id;
      remember(id,f.get('name').trim());
      await selectSpace(id);
    });
}
async function selectSpace(id){
  if(!spaces.some(s=>s.id===id))return;
  current=id;
  localStorage.setItem(store+'current',id);
  modal.close();data=null;page.innerHTML='';
  location.hash='overview';
  await refresh(true);
}
function newCampaign(){
  form('New campaign',`${input('Campaign name','name','text','maxlength="80" placeholder="Customer follow-up"')}
    <label class="drop">${icon('Upload')}<b id="filename">Choose a CSV or drop it here</b>
    <span>Up to 5,000 rows · 1 MiB max</span><input type="file" accept=".csv,text/csv" name="file" required aria-label="Lead list CSV"></label>
    <div class="line"><button type="button" id="sample">Use sample CSV</button>
    <a class="link" download="leads.csv" href="/assets/sample.csv">${icon('Download')}Download CSV</a></div>
    <p>Use synthetic Indian numbers in the phone column. You can review the draft before starting.</p>`,'Create draft',async(f,t)=>{
      if(!f.get('name').trim())throw Error('Give this campaign a name.');
      if(f.get('file').size>1048576)throw Error('Choose a file smaller than 1 MiB.');
      const res=await api(root()+'/campaigns',f,t);
      search='';filter='';
      await refresh(true);
      details(res.campaign_id);
      message(`${res.accepted} leads imported · ${res.duplicates} duplicates removed`);
    });
  const file=modal.querySelector('[type=file]');
  $('#sample').onclick=async()=>{
    try{
      const sample=await fetch('/assets/sample.csv');
      if(!sample.ok)throw Error('Sample unavailable. Please select a CSV.');
      const transfer=new DataTransfer();
      transfer.items.add(new File([await sample.blob()],'leads.csv',{type:'text/csv'}));
      file.files=transfer.files;
      file.dispatchEvent(new Event('input',{bubbles:true}));
      file.onchange();
      const name=modal.querySelector('[name=name]');
      if(!name.value.trim())name.value='Customer follow-up';
    } catch(err){report(err);}
  };
  file.onchange=()=>{$('#filename').textContent=file.files[0]?.name||'Choose a CSV or drop it here'};
}


function details(id){
  const c=data.campaigns.find(c=>c.id===id);
  if(!c)return;
  show(title(c),'<div id="detail">Loading campaign…</div>','details');
  detailId=id;
  refreshDetail();
}
async function refreshDetail(){
  if(loadingDetails||!detailId)return;
  const id=detailId;
  loadingDetails=true;
  try{
    const info=await api(root()+'/campaigns/'+id);
    if(detailId!==id)return;
    const lead=info.leads, w=info.workspace;
    const c={...data.campaigns.find(c=>c.id===id),active:lead.active||0,pending:lead.pending||0,started:info.status!=='draft'};
    const status=state(c);
    let note='';
    if(status==='draft')note=data.next_opening?'Starting now schedules calls for '+when(data.next_opening)+'.':'Calls can start as soon as a slot and credit are available.';
    else if(status==='waiting')note='No available minutes. Add credits to resume.';
    else if(status==='scheduled')note='Calling hours resume '+when(data.next_opening)+'.';
    else if(info.next_retry&&new Date(info.next_retry)>new Date(data.now))note='Next retry scheduled for '+when(info.next_retry)+'.';
    const entries=info.recent_attempts.map(a=>`<div class="attempt"><b>•••• ${safe(a.phone_suffix)}</b>Try ${a.number}<span>${date(a.started_at,{hour:'numeric',minute:'2-digit',second:'2-digit'})}</span>${badge(a.result)}</div>`).join('');
    $('#detail').innerHTML=`<div class="line">${badge(status)}<span>${fmt(c.total)} ${c.total===1?'lead':'leads'}</span></div>
      <div class="counts">${['pending','active','answered','blocked','exhausted'].map(k=>`<div><b>${lead[k]||0}</b>${k}</div>`).join('')}</div>
      <p>${fmt(w.available_minutes)} min available · ${w.reserved_minutes} reserved · ${w.active_calls}/${w.cap} slots in use</p>
      ${note?`<p class="notice">${note}</p>`:''}
      ${status==='draft'?`<button class="primary wide" data-action="start" data-id="${id}">${icon('Play')}Start campaign</button>`:''}
      ${status==='waiting'?'<button class="wide" data-action="credits">Add minutes</button>':''}
      <h3>Recent attempts · IST</h3>${entries||'<p>No calls yet.</p>'}`;
  }catch(err){if(id===detailId)report(err);}
  finally{loadingDetails=false;if(detailId&&id!==detailId)refreshDetail();}
}

function race(){
  show('20 workers, one shared balance',`<p>Run the real worker code against two campaigns in an isolated database schema. The demo uses noon IST and leaves your balance untouched.</p>
  <div class="scenarios"><button class="chosen" data-action="scenario" data-type="minute">1 minute · 10 slots</button><button data-action="scenario" data-type="cap">20 minutes · 2 slots</button></div>
  <div id="race-result"></div>
  <button class="primary wide" data-action="run">${icon('Play')}Run 20 workers</button>`,'race');
  raceResult();
}
function raceResult(result){
  $('#race-result').innerHTML=`<div class="workers">${Array.from({length:20},(_,i)=>`<div class="${result?.started[i]?'win':''}">${i+1}</div>`).join('')}</div>
     ${result?`<h3>${result.active_calls} started · ${result.pending} pending</h3><p>${result.reserved_minutes} min reserved · ${result.available_minutes} available. Green marks the workers that started a call.</p>`:
       '<p>Each square represents a worker with its own database connection.</p>'}`;
}
async function runRace(btn){
  const cap=$('.chosen').dataset.type==='cap';
  const panel=$('#race-result');
  modal.querySelectorAll('.scenarios button').forEach(b=>b.disabled=true);
  btn.textContent='Running…';
  try{
    const result=await api('/demo/race',cap?{minutes:20,cap:2}:{minutes:1,cap:10});
    if(panel===$('#race-result'))raceResult(result);
  }finally{
    btn.innerHTML=icon('RotateCcw')+'Run again';
    if(panel===$('#race-result'))modal.querySelectorAll('.scenarios button').forEach(b=>b.disabled=false);
  }
}
const actions={
  close:()=>modal.close(),switch:switcher,select:btn=>selectSpace(btn.dataset.id),
  connect:()=>workspace(true),create:()=>workspace(),refresh:boot,credits,block,new:newCampaign,
  details:btn=>details(btn.dataset.id),race,run:runRace,
  scenario:btn=>{$('.chosen').classList.remove('chosen');btn.classList.add('chosen');raceResult()},
  start:async btn=>{
    const id=btn.dataset.id;
    await api(root()+'/campaigns/'+id+'/start',undefined,'start-'+id,'POST');
    await refresh(true);
    clearTimeout(pollTimer);
    pollTimer=setTimeout(poll,450);
    message('Campaign started.');
  }
};
document.addEventListener('click',async e=>{
  const btn=e.target.closest('[data-action]');
  if(!btn||btn.disabled)return;
  btn.disabled=true;
  try{await actions[btn.dataset.action](btn);}
  catch(err){report(err);}
  finally{btn.disabled=false;}
});
document.addEventListener('change',e=>{
  if(e.target.id==='period'){period=Number(e.target.value);render();}
  if(e.target.id==='filter'){filter=e.target.value;$('#rows').innerHTML=campaignTable(true);}
});
document.addEventListener('input',e=>{
  if(e.target.id==='search'){search=e.target.value;$('#rows').innerHTML=campaignTable(true);}
});
modal.addEventListener('close',()=>{detailId=null});
modal.addEventListener('click',e=>{
  const box=modal.getBoundingClientRect();
  if(e.target===modal&&(e.clientX<box.left||e.clientX>box.right||e.clientY<box.top||e.clientY>box.bottom))modal.close();
});
window.addEventListener('hashchange',()=>{
  search='';filter='';
  if(modal.open)modal.close();
  if(data)render();
  window.scrollTo(0,0);
});
let pollTimer;
async function poll(){
  if(!document.hidden&&data)await refresh();
  const running=data?.campaigns.some(c=>c.started&&(c.pending||c.active));
  clearTimeout(pollTimer);
  pollTimer=setTimeout(poll,running&&!data.next_opening?950:9000);
}
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&data)refresh()});
boot().then(poll);
