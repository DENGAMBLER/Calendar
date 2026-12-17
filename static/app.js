const tg = window.Telegram?.WebApp;
if (tg) { tg.ready(); tg.expand(); }
const headers = {'Content-Type':'application/json','X-Telegram-Init-Data':tg?.initData || ''};
const $ = id => document.getElementById(id);
const monthNames = ['январь','февраль','март','апрель','май','июнь','июль','август','сентябрь','октябрь','ноябрь','декабрь'];
let view = new Date(); view.setDate(1);
let selected = new Date(); let events = []; let editing = null;

function dateKey(d){return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`}
function pretty(d){return d.toLocaleDateString('ru-RU',{weekday:'long',day:'numeric',month:'long'})}
function toast(msg){$('toast').textContent=msg;$('toast').classList.add('show');setTimeout(()=>$('toast').classList.remove('show'),2300)}
async function api(url, opts={}){const r=await fetch(url,{...opts,headers:{...headers,...opts.headers}});if(!r.ok){let x={};try{x=await r.json()}catch{};throw new Error(x.error||'Ошибка соединения')}return r.json()}
async function loadMonth(){
  const first=new Date(view.getFullYear(),view.getMonth(),1), last=new Date(view.getFullYear(),view.getMonth()+1,0);
  const start=new Date(first);start.setDate(start.getDate()-((start.getDay()+6)%7));
  const end=new Date(last);end.setDate(end.getDate()+(6-((end.getDay()+6)%7)));
  try{events=await api(`/api/events?start=${dateKey(start)}&end=${dateKey(end)}`);render()}catch(e){toast(e.message)}
}
function render(){
  $('monthTitle').textContent=`${monthNames[view.getMonth()]} ${view.getFullYear()}`;
  $('selectedDate').textContent=pretty(selected);
  const first=new Date(view.getFullYear(),view.getMonth(),1), offset=(first.getDay()+6)%7;
  const start=new Date(first);start.setDate(1-offset);
  const today=dateKey(new Date()), sel=dateKey(selected), days=$('days');days.innerHTML='';
  for(let i=0;i<42;i++){
    const d=new Date(start);d.setDate(start.getDate()+i);const key=dateKey(d);
    const cell=document.createElement('button');cell.className='day'+(d.getMonth()!==view.getMonth()?' muted':'')+(key===today?' today':'')+(key===sel?' selected':'');
    const num=document.createElement('span');num.className='num';num.textContent=d.getDate();cell.append(num);
    const dots=document.createElement('span');dots.className='dots';
    events.filter(e=>e.event_date===key).slice(0,3).forEach(()=>{const dot=document.createElement('i');dot.className='dot';dots.append(dot)});
    cell.append(dots);cell.onclick=()=>{selected=d; if(d.getMonth()!==view.getMonth()){view=new Date(d.getFullYear(),d.getMonth(),1);loadMonth()}else render()};
    days.append(cell);
  }
  renderEvents();
}
function renderEvents(){
  const list=$('eventList');list.innerHTML='';const items=events.filter(e=>e.event_date===dateKey(selected));
  if(!items.length){list.innerHTML='<div class="empty">Пока нет записей на этот день.<br>Нажми «＋ Запись», чтобы добавить план.</div>';return}
  items.forEach(e=>{
    const card=document.createElement('div');card.className='event-card';
    const mark=document.createElement('i');mark.className='event-mark';
    const content=document.createElement('div');content.className='event-content';
    const title=document.createElement('div');title.className='event-title';title.textContent=e.short_text||'Запись без названия';
    const meta=document.createElement('div');meta.className='event-meta';meta.textContent=[e.event_time||'',e.reminder_minutes>=0?`напоминание: ${reminderLabel(e.reminder_minutes)}`:''].filter(Boolean).join(' · ');
    content.append(title,meta);
    if(e.description){const desc=document.createElement('div');desc.className='event-desc';desc.textContent=e.description;content.append(desc)}
    card.append(mark,content);card.onclick=()=>openEditor(e);list.append(card);
  });
}
function reminderLabel(v){return v===0?'в момент события':v===1440?'за 1 день':v===60?'за 1 час':v===120?'за 2 часа':`за ${v} мин.`}
function openEditor(e=null){
  editing=e;$('modalTitle').textContent=e?'Редактировать запись':'Новая запись';
  $('shortText').value=e?.short_text||'';$('description').value=e?.description||'';
  $('eventTime').value=e?.event_time||'';$('reminder').value=e?.reminder_minutes??'-1';
  $('deleteBtn').classList.toggle('hidden',!e);$('eventModal').classList.remove('hidden');
}
$('addBtn').onclick=()=>openEditor();
$('saveBtn').onclick=async()=>{
  const data={id:editing?.id,event_date:dateKey(selected),short_text:$('shortText').value,description:$('description').value,event_time:$('eventTime').value,reminder_minutes:Number($('reminder').value)};
  try{await api('/api/events',{method:'POST',body:JSON.stringify(data)});$('eventModal').classList.add('hidden');await loadMonth();toast('Запись сохранена')}catch(e){toast(e.message)}
};
$('deleteBtn').onclick=async()=>{if(!editing)return;try{await api(`/api/events/${editing.id}`,{method:'DELETE'});$('eventModal').classList.add('hidden');await loadMonth();toast('Запись удалена')}catch(e){toast(e.message)}};
$('prevMonth').onclick=()=>{view.setMonth(view.getMonth()-1);loadMonth()};
$('nextMonth').onclick=()=>{view.setMonth(view.getMonth()+1);loadMonth()};
$('settingsBtn').onclick=()=>$('settingsModal').classList.remove('hidden');
document.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>$ (b.dataset.close).classList.add('hidden'));
document.querySelectorAll('[data-theme]').forEach(b=>b.onclick=async()=>{const theme=b.dataset.theme;document.body.dataset.theme=theme;try{await api('/api/preferences',{method:'POST',body:JSON.stringify({theme})});toast('Тема сохранена')}catch(e){toast(e.message)}});
async function init(){
  try{const p=await api('/api/preferences');document.body.dataset.theme=p.theme||'lavender'}catch(e){/* Telegram auth required */}
  await loadMonth();
}
init();
