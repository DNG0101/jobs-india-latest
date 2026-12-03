const el = id => document.getElementById(id);
const text = value => Array.isArray(value) ? value.join(', ') : String(value ?? '');
let data, windowDays, shown = [], signature = '';

function dayAt(ms) {
  return new Intl.DateTimeFormat('en-CA', {timeZone: data.timezone, year:'numeric', month:'2-digit', day:'2-digit'}).format(ms);
}
function render(reset = false) {
  const now = Date.now();
  const key = el('source').value;
  const source = data[key];
  document.querySelector("h1").textContent = key === "saved" ? "Remote jobs in India" : source.name;
  const today = dayAt(now);
  const active = source.records.filter(r => {
    if (r.expires * 1000 <= now) return false;
    if (key !== 'saved') return true;
    const age = (Date.parse(today) - Date.parse(text(r.fields.discovered_on).slice(0,10))) / 86400000;
    return age >= 0 && age < windowDays;
  });
  const days = [...new Set(active.map(r => r.day))].sort().reverse();
  const day = reset && days.includes(today) ? today : days.includes(el('day').value) ? el('day').value : days[0];
  shown = active.filter(r => r.day === day);
  const next = JSON.stringify([key,days,day,shown.map(r => r.serial)]);
  if (!reset && signature === next) return;
  signature = next;
  el('feedback').textContent = '';
  el('fallback').hidden = true;
  el('day').replaceChildren(...days.map(d => new Option(d,d,false,d===day)));
  el('status').textContent = shown.length + ' records' + (day ? ' for ' + day : ' available');
  el('list').replaceChildren();
  for (const r of shown) {
    const item = document.createElement('li');
    item.value = r.serial;
    for (const [name,value] of Object.entries(r.fields)) {
      if (!text(value)) continue;
      if (name === 'url' && /^https?:\/\//i.test(value)) {
        const a = document.createElement('a'); a.href=value; a.textContent=value; item.append(a);
      } else {
        const line=document.createElement(name==='title'?'h2':'p');
        line.textContent=name==='title'?text(value):name.replaceAll('_',' ')+': '+text(value);
        item.append(line);
      }
    }
    el('list').append(item);
  }
  el('first').value = shown[0]?.serial ?? '';
  el('last').value = shown.at(-1)?.serial ?? '';
  el('copy').disabled = !shown.length;
  el('credit').textContent = key==='saved'?'Saved search results from Remotive':source.attribution || '';
}
function format(record, template) {
  return template.replace(/\{(\w+)\}/g, (_,key) => key==='serial'?String(record.serial):text(record.fields[key]));
}
el('copy').onclick = async () => {
  const lo = el('first').valueAsNumber, hi = el('last').valueAsNumber;
  const now = Date.now();
  const selected = shown.filter(r=>r.serial>=lo && r.serial<=hi && now<r.expires*1000);
  if (!Number.isSafeInteger(lo)||!Number.isSafeInteger(hi)||lo<1||hi<lo||!selected.length) {
    el('feedback').textContent='Enter a valid serial range containing visible records.';return;
  }
  const content = selected.map(r=>format(r,data[el('source').value].template)).join('\n\n');
  try {
    await navigator.clipboard.writeText(content);
    el('feedback').textContent='Copied '+selected.length+' records.';
  } catch {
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
  render(true);setInterval(()=>render(),1000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)render();});
} catch { el('status').textContent='Records could not be loaded. Refresh to try again.'; }
