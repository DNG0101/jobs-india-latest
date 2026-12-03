const el = id => document.getElementById(id);
const text = value => Array.isArray(value) ? value.map(text).join(', ') :
  value !== null && typeof value === 'object' ? JSON.stringify(value) : String(value ?? '');
let data, windowDays, shown = [], signature = '', previousToday = '', busy = false;

function columns(record) {
  const configured = data[el('source').value].columns || Object.keys(record.fields);
  return configured.filter(name => Object.hasOwn(record.fields, name));
}
function dayAt(ms) {
  return new Intl.DateTimeFormat('en-CA', {timeZone: data.timezone, year:'numeric', month:'2-digit', day:'2-digit'}).format(ms);
}
function render(reset = false) {
  const now = Date.now();
  const key = el('source').value;
  const source = data[key];
  const d=data.display, p=data.pagination;
  document.title=data.application.name;
  document.querySelector("h1").textContent = key==="saved" ? data.application.name : source.name;
  const today = dayAt(now);
  const active = source.records.filter(r => {
    if (r.expires * 1000 <= now) return false;
    if (key !== 'saved') return true;
    const age = (Date.parse(today) - Date.parse(text(r.fields.discovered_on).slice(0,10))) / 86400000;
    return age >= 0 && age < windowDays;
  });
  const days = [...new Set(active.map(r=>r.day).filter(day=>day<=today))];
  if(p.show_today_when_empty && !days.includes(today)) days.push(today);
  days.sort();
  if(p.date_order==='descending') days.reverse();
  if(p.auto_switch_at_midnight && previousToday && previousToday!==today) reset=true;
  previousToday=today;
  const selectedDay=el('day').value;
  const day=(!reset && days.includes(selectedDay)) ? selectedDay : days.includes(today) ? today : days[0];
  shown=active.filter(r=>r.day===day).sort((a,b)=>a.serial-b.serial);
  const low=shown[0]?.serial, high=shown.at(-1)?.serial;
  if(d.row_order==='serial_descending') shown.reverse();
  const next=JSON.stringify([key,days,day,shown.map(r=>r.serial),active.length]);
  if (!reset && signature === next) return;
  signature = next;
  el('feedback').textContent = '';
  el('fallback').hidden = true;
  el('day').replaceChildren(...days.map(d => new Option(d,d,false,d===day)));
  const parts=[];
  if(d.show_total_records) parts.push(active.length+' '+(active.length===1?data.application.record_name:data.application.record_name_plural)+' total');
  if(d.show_date_wise_count && day) parts.push(shown.length+' on '+day);
  if(d.show_available_serial_range && shown.length) parts.push('Serials '+low+'–'+high);
  if(d.show_last_successful_update && data.last_success) parts.push('Last source update '+stamp(data.last_success));
  if(d.show_partial_update_status && data.partial) parts.push('Partial update');
  el('status').textContent=parts.join(' · ');
  el('list').style.listStyle=d.show_serial_number?'decimal':'none';
  el('copy').parentElement.hidden=!data.copy.enabled;
  for(const id of ['first','last']) el(id).parentElement.hidden=!data.copy.range_selection;
  el('list').replaceChildren();
  for (const r of shown) {
    const item = document.createElement('li');
    item.value = r.serial;
    if(r.legacy_slot){
      const label=document.createElement('small');
      label.textContent=source.name+' · '+r.day+' · #'+r.serial;
      item.append(label);
    }
    for (const name of columns(r)) {
      const value = r.fields[name];
      if (!text(value)) continue;
      if ((name === 'url' || name.endsWith('_url')) && /^https?:\/\//i.test(value)) {
        const a = document.createElement('a'); a.href=value; a.textContent=value; item.append(a);
      } else {
        const line=document.createElement(name==='title'?'h2':'p');
        line.textContent=name==='title'?text(value):name.replaceAll('_',' ')+': '+text(value);
        item.append(line);
      }
    }
    for (const [visible,label,value] of [[d.show_scraped_time,'Scraped',r.first_seen],[d.show_expiry_time,'Expires',r.expires]]) {
      if(visible && value){const line=document.createElement('p');line.textContent=label+' '+stamp(value);item.append(line);}
    }
    el('list').append(item);
  }
  el('first').value = low ?? '';
  el('last').value = high ?? '';
  el('copy').disabled = !shown.length;
  el('credit').textContent = key==='saved' ? 'Saved search results from Remotive' :
    [source.attribution, 'Each scrape reads one API response. Additional pages are outside that run.'].filter(Boolean).join(' · ');
}
function stamp(seconds) {
  return new Intl.DateTimeFormat(undefined,{timeZone:data.timezone,dateStyle:'medium',timeStyle:'short'}).format(seconds*1000);
}
function format(record, c) {
  const values=columns(record).map(key=>{
    const v=record.fields[key];
    let val=text(v);
    if(c.normalize_embedded_newlines) val=val.replace(/[\r\n]+/g,' ');
    return c.include_column_names?key+c.key_value_separator+val:val;
  });
  return (c.include_serial_number?(record.legacy_slot?data[el('source').value].name+' ': '')+record.serial+c.serial_separator:'')+values.join(c.field_separator);
}
el('copy').onclick = async () => {
  const c=data.copy;
  if(!c.enabled) return;
  const lo=el('first').valueAsNumber,hi=el('last').valueAsNumber,now=Date.now();
  const selected=shown.filter(r=>(!c.range_selection || (r.serial>=lo && r.serial<=hi)) && now<r.expires*1000);
  if ((c.range_selection && (!Number.isSafeInteger(lo)||!Number.isSafeInteger(hi)||lo<1||hi<lo))||!selected.length) {
    el('feedback').textContent='Enter a valid serial range containing visible records.';return;
  }
  const lines=selected.map(r=>format(r,c));
  if(c.include_separate_header) lines.unshift(columns(selected[0]).join(c.field_separator));
  if(c.include_date_heading) lines.unshift(el('day').value);
  const content=lines.join(c.record_separator);
  try {
    await navigator.clipboard.writeText(content);
    el('feedback').textContent='Copied '+selected.length+' records.';
  } catch {
    if(!c.clipboard_fallback){el('feedback').textContent='Clipboard unavailable.';return;}
    el('fallback').value=content;el('fallback').hidden=false;el('fallback').select();
    el('feedback').textContent='Select and copy the text below.';
  }
};
async function read(path) {
  const response=await fetch(path,{cache:'no-store'});
  if(!response.ok) throw new Error();
  return response.json();
}
try {
  const [records,config]=await Promise.all([read('./records.json'),read('./date-window.json')]);
  data=records;windowDays=config.discovered_on;
  for (const key of ['saved','live']) el('source').add(new Option(data[key].name,key));
  el('source').value=data.default_dataset || 'saved';
  el('source').onchange=()=>render(true);
  el('day').onchange=()=>{signature='';render();};
  render(true);setInterval(()=>render(),data.display.expiry_check_seconds*1000);
  setInterval(async ()=>{
    if(busy || document.hidden)return;
    busy=true;
    try {
      const [fresh,window]=await Promise.all([read('./records.json'),read('./date-window.json')]);
      if(JSON.stringify(data)!==JSON.stringify(fresh) || windowDays!==window.discovered_on){
        data=fresh;windowDays=window.discovered_on;signature='';
        for(const opt of el('source').options)opt.textContent=data[opt.value].name;
        render();
      }
    } catch { /* Keep the last readable publication and retry at the next refresh. */ }
    finally {busy=false;}
  },data.display.auto_refresh_seconds*1000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)render();});
} catch { el('status').textContent='Records could not be loaded. Refresh to try again.'; }
