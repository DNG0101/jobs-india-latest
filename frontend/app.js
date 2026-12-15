const el = id => document.getElementById(id);
// The public dashboard is gated for convenience. GitHub authorizes each dispatch.
const vaultName='jobs-india-latest.owner.v1';
const workflow='/repos/DNG0101/jobs-india-latest/actions/workflows/timer.yml/dispatches';
let credential='', signingOut=false;

async function github(path, token, body){
  const controller=new AbortController();
  const timer=setTimeout(()=>controller.abort(),15000);
  try{
    const headers={Accept:'application/vnd.github+json'};
    if(!path.startsWith('/') || path.startsWith('//') || path.includes('\\'))throw Error('Invalid GitHub path');
    if(token)headers.Authorization='Bearer '+token;
    if(path===workflow)headers['X-GitHub-Api-Version']='2026-03-10';
    if(body)headers['Content-Type']='application/json';
    const res=await fetch('https://api.github.com'+path,{
      method:body?'POST':'GET',headers,body:body?JSON.stringify(body):undefined,
      credentials:'omit',referrerPolicy:'no-referrer',redirect:'error',cache:'no-store',signal:controller.signal
    });
    if(!res.ok)throw res.status;
    if(!body || (path===workflow && res.status===200))return await res.json();
  }finally{clearTimeout(timer);}
}

function vault(action){
  return new Promise((resolve,reject)=>{
    const request=indexedDB.open(vaultName,1);
    request.onupgradeneeded=()=>request.result.createObjectStore('keys');
    request.onerror=request.onblocked=()=>reject(Error('Browser storage unavailable'));
    request.onsuccess=()=>{
      const db=request.result;
      try{
        const tx=db.transaction('keys','readwrite');
        const result=action(tx.objectStore('keys'));
        tx.oncomplete=()=>resolve(result.result);
        tx.onabort=()=>reject(Error('Browser storage unavailable'));
      }catch(error){reject(error);}
      finally{db.close();}
    };
  });
}
async function remember(token){
  const key=await crypto.subtle.generateKey({name:'AES-GCM',length:256},false,['encrypt','decrypt']);
  const iv=crypto.getRandomValues(new Uint8Array(12));
  const data=await crypto.subtle.encrypt({name:'AES-GCM',iv},key,new TextEncoder().encode(token));
  await vault(store=>store.put(key,'key'));
  localStorage.setItem(vaultName,JSON.stringify({iv:[...iv],data:[...new Uint8Array(data)]}));
}
async function restore(){
  const saved=JSON.parse(localStorage.getItem(vaultName));
  if(!saved)return '';
  const key=await vault(store=>store.get('key'));
  const bytes=await crypto.subtle.decrypt({name:'AES-GCM',iv:new Uint8Array(saved.iv)},key,new Uint8Array(saved.data));
  return new TextDecoder().decode(bytes);
}
// Only public date partitions. The current network manifest is always authoritative.
const cacheName='jobs-india-latest.public-dates.v1';
function dateCache(version,parts){
  return new Promise(resolve=>{
    let stopped=false;
    const finish=value=>{stopped=true;clearTimeout(timer);resolve(value);};
    const timer=setTimeout(()=>finish(null),parts?1500:250);
    try{
      const open=indexedDB.open(cacheName,1);
      open.onupgradeneeded=()=>open.result.createObjectStore('dates');
      open.onerror=open.onblocked=()=>finish(null);
      open.onsuccess=()=>{
        const db=open.result;
        try{
          if(stopped || signingOut)return finish(null);
          const tx=db.transaction('dates',parts?'readwrite':'readonly');
          const store=tx.objectStore('dates');
          let request;
          if(parts){
            store.clear();
            store.put(parts,version);
          }else request=store.get(version);
          tx.oncomplete=()=>finish(request?.result);
          tx.onabort=()=>finish(null);
        }catch{finish(null);}
        finally{db.close();}
      };
    }catch{finish(null);}
  });
}
function forget(){
  try{localStorage.removeItem(vaultName);indexedDB.deleteDatabase(vaultName);indexedDB.deleteDatabase(cacheName);}
  catch{el('loginStatus').textContent='Clear site data to remove the saved session.';}
}
function lock(message){
  signingOut=true;
  credential='';
  el('dashboard').hidden=true;
  el('login').hidden=false;
  el('loginStatus').textContent=message;
  location.reload();
}
el('logout').onclick=()=>{forget();lock('Signing out…');};
window.addEventListener('storage',e=>{
  if(e.key===vaultName || e.key===null)lock('Session changed.');
});
window.addEventListener('pageshow',e=>{if(e.persisted)lock('Rechecking account…');});

async function verifyOwner(token){
  const user=await github('/user',token);
  if(user?.id!==98210183 || user.login!=='DNG0101')throw 401;
}
const actions='/repos/DNG0101/jobs-india-latest/actions';
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const issues=new Map();
function reportIssue(key,message){
  if((issues.get(key)||'')===(message||''))return;
  if(message)issues.set(key,message);else issues.delete(key);
  el('issueCount').hidden=!issues.size;
  el('issueCount').textContent=issues.size;
  el('issueList').replaceChildren(...(issues.size?[...issues.values()]:['No recent issues.']).map(message=>{
    const li=document.createElement('li');li.textContent=message;return li;
  }));
}
let checkingIssues=false;
async function recentIssues(){
  if(checkingIssues || signingOut || !credential || document.hidden)return;
  checkingIssues=true;
  try{
    const data=await github(actions+'/runs?branch=main&per_page=20',credential);
    for(const key of [...issues.keys()])if(key.startsWith('run:'))issues.delete(key);
    for(const run of data.workflow_runs){
      if(['failure','cancelled','timed_out','action_required','startup_failure','stale'].includes(run.conclusion))
        reportIssue('run:'+run.id,run.name+' #'+run.run_number+' · '+run.conclusion+' · '+new Date(run.created_at).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})+' IST');
    }
    reportIssue('history','');
  }catch(error){
    if(error===401){forget();lock('Sign in again.');return;}
    reportIssue('history','Could not read recent workflow issues. Check GitHub Actions access.');
  }finally{checkingIssues=false;}
}
el('notifications').onclick=()=>{el('issues').showModal();void recentIssues();};
el('closeIssues').onclick=()=>el('issues').close();
function setupTracking(refresh,version){
  const button=el('scrape'),status=el('runStatus'),panel=el('tracking');
  function progress(n,message){
    panel.hidden=false;el('percent').textContent=n+'%';el('progress').value=n;status.textContent=message;
  }
  async function update(before){
    for(const delay of [0,2000,5000,10000,15000]){
      if(delay)await wait(delay);
      if(signingOut)return false;
      await refresh();
      if(version() && version()!==before)return true;
    }
    return false;
  }
  button.onclick=async()=>{
    if(!credential || button.disabled)return;
    const before=version();
    button.disabled=true;
    reportIssue('manual','');
    progress(0,'Requesting a manual scrape…');
    let accepted=false;
    try{
      await verifyOwner(credential);
      if(signingOut)return;
      const result=await github(workflow,credential,{ref:'main',inputs:{mode:'immediate'}});
      accepted=true;
      progress(0,'GitHub accepted the request. Waiting for a runner…');
      const id=result?.workflow_run_id;
      if(!Number.isSafeInteger(id))throw Error();
      for(let attempt=0;attempt<180 && !signingOut;attempt++){
        await wait(attempt?8000:2500);
        if(signingOut)return;
        let data;
        try{data=await github(actions+'/runs/'+id+'/jobs',credential);}
        catch(error){if(error===404 && attempt<4)continue;throw error;}
        const job=data.jobs[0];
        if(!job)continue;
        const steps=job.steps??[];
        const done=steps.filter(step=>step.status==='completed').length;
        const active=steps.find(step=>step.status==='in_progress');
        progress(Math.min(99,Math.floor(100*done/Math.max(1,steps.length))),active?.name || 'Waiting for workflow completion…');
        if(job.status!=='completed')continue;
        const failed=job.conclusion!=='success';
        const deployed=steps.some(step=>step.name==='Record deployment result' && step.conclusion==='success');
        if(failed){
          const bad=steps.find(step=>step.conclusion==='failure');
          reportIssue('manual','Manual run #'+id+' · '+job.conclusion+(bad?' · '+bad.name:''));
        }
        progress(100,'Workflow steps complete. Checking the published jobs…');
        const changed=deployed?await update(before):(await refresh(),version()!==before);
        status.textContent=failed?'Workflow '+job.conclusion+'. Check notifications and View runs.':
          changed?'100% · Latest published jobs loaded.':deployed?'Workflow complete. Waiting for the new Pages snapshot. Automatic refresh is on.':
          '100% · No new publication. Check View runs for skipped requests or unchanged jobs.';
        return;
      }
      throw Error();
    }catch(error){
      if(error===401){forget();lock('Sign in again.');return;}
      status.textContent=accepted?'Run accepted. Live progress unavailable. Check View runs. Automatic refresh is on.':
        error===403 || error===404?'Check Actions write access and rate limits.':'Run unconfirmed. Check View runs before retrying.';
      reportIssue('manual',status.textContent);
    }finally{
      panel.hidden=true;
      setTimeout(()=>{button.disabled=false;},accepted?3000:0);
    }
  };
}
async function unlock(){
  const form=el('login'), input=el('pat'), status=el('loginStatus');
  // Refuse cross-origin frames that could conceal the dispatch button.
  if(window.top!==window){
    try{if(window.top.location.origin!==location.origin)throw Error();}
    catch{form.hidden=true;return;}
  }
  let checking=false;
  async function authenticate(token,saved){
    if(!token || checking || signingOut)return;
    checking=true;
    input.disabled=el('submitPat').disabled=true;
    input.value='';
    status.textContent='Checking GitHub account…';
    try{
      await verifyOwner(token);
      if(signingOut)return;
      if(!saved){
        try{await remember(token);}
        catch{el('sessionNotice').textContent='Browser storage unavailable. Sign in again after closing this page.';}
      }
      if(signingOut)return;
      credential=token;
      form.hidden=true;
      el('dashboard').hidden=false;
    }catch(error){
      if(error===401 && saved)forget();
      status.textContent=error===401?'Use a valid token belonging to DNG0101.':'GitHub verification unavailable. Try again later.';
    }finally{
      checking=false;
      input.disabled=el('submitPat').disabled=false;
    }
    if(credential)await startDashboard();
  }
  form.onsubmit=event=>{event.preventDefault();return authenticate(input.value.trim(),false);};
  let token;
  input.disabled=el('submitPat').disabled=true;
  try{token=await restore();}
  catch{status.textContent='Saved session unavailable. Enter your token again.';}
  if(token)await authenticate(token,true);
  else input.disabled=el('submitPat').disabled=false;
}

function setupSearchEditor(dayAt,digest,openHistory){
  const panel=el('urlPanel'), form=el('urlEditor'), field=el('urlInput'), status=el('urlStatus');
  const configPath='/repos/DNG0101/jobs-india-latest/contents/config.json?ref=main';
  const dispatch='/repos/DNG0101/jobs-india-latest/actions/workflows/search-urls.yml/dispatches';
  let current=null, editing=null, busy=false;
  function pending(value){
    busy=value;
    for(const control of panel.querySelectorAll('button:not(#closeUrls),textarea'))control.disabled=value;
  }
  function select(index){
    editing=index;
    field.value=index===null?'':current.urls[index];
    el('urlLabel').textContent=index===null?'New browser URL':'Edit URL '+(index+1);
    el('saveUrl').textContent=index===null?'Add URL':'Save changes';
    el('cancelUrl').hidden=index===null;
    status.textContent='';
    if(index!==null)field.focus();
  }
  function inspect(value){
    try{
      if(!/^https:\/\/(?:www\.)?remotive\.com\//i.test(value) || /[\s#\\]|%(?![\da-f]{2})/i.test(value))return false;
      const url=new URL(value),q=url.searchParams,path=value.slice(value.indexOf('/',8)).split('?')[0];
      if(path!==url.pathname || /github_pat_|gh[pousr]_/i.test(decodeURIComponent(value)))return false;
      const job=/^\/(?:remote\/jobs|remote-jobs)\/(?:[a-zA-Z0-9._%~-]+\/)*([a-zA-Z0-9._%~-]+?)-([1-9][0-9]{0,19})\/?$/.exec(path);
      if(!job && !/^\/remote-jobs\/?$/.test(path))return false;
      if(job && (!decodeURIComponent(job[1]).replaceAll('-',' ').trim() || /[\x00-\x1f]/.test(decodeURIComponent(job[1]))))return false;
      if(url.search && url.search.slice(1).split('&').some(v=>!v))return false;
      const inferred=[],parts=new Map([['skillsOperator','or']]);
      for(const [key,raw] of q){
        if(!/^[a-zA-Z][a-zA-Z0-9_-]{0,63}$/.test(key) || /token|secret|passw|auth|cookie|session|signature|credential|api[-_]?key|^key$|^sig$/i.test(key))return false;
        if(/^(utm_.*|gclid|fbclid|msclkid)$/i.test(key))continue;
        if(q.getAll(key).length!==1 || !raw.trim() || /[\x00-\x1f]/.test(raw))return false;
        if(job){
          if(!['ref','source','via'].includes(key))return false;
        }else if(['q','query','search'].includes(key)){
          if(parts.has('query'))return false;
          parts.set('query',raw.trim());
        }else if(key==='skillsOperator'){
          if(!['or','and'].includes(raw.toLowerCase()))return false;
          parts.set(key,raw.toLowerCase());
        }else{
          const values=[...new Set(raw.split(',').map(v=>v.trim()))];
          if(values.includes(''))return false;
          if(!['skills','experience','employment-type','industry','location','lang'].includes(key))inferred.push(key);
          parts.set(key,values);
        }
      }
      return {job:job?.[2],key:job?'job:'+job[2]:JSON.stringify([...parts].sort()),inferred};
    }catch{return false;}
  }
  let checks={},revisionId=0,history=new Map();
  function drawHistory(box,key){
    const dates=history.get(key);
    if(!dates){box.textContent='No recorded matches in the current window.';return;}
    box.replaceChildren(...Array.from(dates,([date,numbers])=>{
      const button=document.createElement('button');
      button.type='button';
      button.textContent=date+' · S.No. '+numbers.join(', ');
      button.onclick=()=>{
        panel.close();
        openHistory(key,date);
      };
      return button;
    }));
  }
  function refreshChecks(data=checks){
    checks=data;
    const rev=++revisionId;
    if(!current)return;
    const labels={working:'✓ Working',filtered:'○ Filtered',partial:'△ Partial',error:'✕ Invalid response',
      failed:'✕ Batch failed',denied:'✕ Access denied',limited:'△ Rate limited',timeout:'✕ Timeout',
      interrupted:'△ Interrupted',unconfirmed:'△ Unconfirmed'};
    el('urlList').querySelectorAll('.urlCheck').forEach(async (badge,i)=>{
      const url=current.urls[i],info=inspect(url);
      try{
        const key=badge.urlKey??=await digest(new TextEncoder().encode(url));
        if(rev!==revisionId)return;
        drawHistory(badge.parentElement.querySelector('.urlHistory'),key);
        const row=checks[key];
        const label=row?.state==='empty'?(info.job?'○ No exact match':'○ No results'):labels[row?.state];
        const parts=[info.job?'Job '+info.job:'Search',label||'○ Not checked'];
        if(label){
          if(Number.isInteger(row.hits))parts.push(row.valid+' of '+row.hits+' eligible');
          if(row.invalid)parts.push(row.invalid+' invalid');
          parts.push(new Date(row.at*1000).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',dateStyle:'medium',timeStyle:'short'})+' IST');
        }
        if(info.inferred?.length)parts.push('Unverified filters: '+info.inferred.join(', '));
        badge.textContent=parts.join(' · ');
        badge.dataset.tone=!label?'pending':label.startsWith('✕')?'bad':row.state==='working'&&!info.inferred?.length?'ok':'warn';
      }catch{if(rev===revisionId)badge.textContent='Status unavailable';}
    });
  }
  async function readConfig(){
    const file=await github(configPath,null);
    if(file.encoding!=='base64' || !/^[a-f0-9]{40}$/.test(file.sha))throw Error();
    const data=Uint8Array.from(atob(file.content),c=>c.charCodeAt(0));
    const {source,scraping}=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(data));
    const urls=[source.search_url].flat();
    if(!urls.length || !urls.every(v=>typeof v==='string'))throw Error();
    return {urls,sha:file.sha,scraping};
  }
  const settings=el('settings'),schedule=el('scheduleForm'),info=el('settingsStatus');
  let revision, saving=false;
  function settingStatus(message,issue=false){
    info.textContent=message;
    reportIssue('settings',issue?message:'');
  }
  const discovery=el('discoverTime'),start=el('discoveredFrom');
  function syncDiscovery(){
    el('discoveryDate').hidden=!discovery.checked;
    start.disabled=!discovery.checked;
    start.required=discovery.checked;
    start.max=dayAt(Date.now());
  }
  discovery.onchange=syncDiscovery;
  el('closeSettings').onclick=()=>settings.close();
  el('openSettings').onclick=async()=>{
    settings.showModal();
    if(saving)return;
    saving=true;schedule.hidden=true;
    settingStatus('Loading settings…');
    try{
      const data=await readConfig(),s=data.scraping;
      revision=data.sha;
      el('automatic').value=String(s.enabled);
      el('interval').value=s.interval_minutes/60;
      el('cadence').value=s.eligibility_minutes??30;
      el('daily').value=s.maximum_automatic_per_day??4;
      el('lastJobDays').value=s.last_job_days??'';
      discovery.checked=!!s.discovered_from;
      start.value=s.discovered_from??'';
      syncDiscovery();
      schedule.hidden=false;settingStatus('');
    }catch{settingStatus('Could not load settings from GitHub.',true);}
    finally{saving=false;}
  };
  schedule.onsubmit=async event=>{
    event.preventDefault();
    if(saving || !credential || !schedule.reportValidity())return;
    const changes={enabled:el('automatic').value==='true',interval_minutes:el('interval').valueAsNumber*60,
      eligibility_minutes:el('cadence').valueAsNumber,maximum_automatic_per_day:el('daily').valueAsNumber,
      last_job_days:el('lastJobDays').value===''?null:el('lastJobDays').valueAsNumber,
      discovered_from:discovery.checked?start.value:null};
    const matches=data=>Object.entries(changes).every(([key,value])=>(data.scraping[key]??null)===value);
    saving=true;
    for(const input of schedule.elements)input.disabled=true;
    settingStatus('Checking the latest configuration…');
    try{
      await verifyOwner(credential);
      const latest=await readConfig();
      if(signingOut)return;
      if(latest.sha!==revision){settingStatus('Configuration changed. Reopen Settings to reload.',true);return;}
      if(matches(latest)){settingStatus('Settings already saved.');return;}
      await github(dispatch,credential,{ref:'main',inputs:{revision,operation:'settings',position:'0',settings:JSON.stringify(changes)}});
      settingStatus('Saving on GitHub…');
      for(const ms of [2000,4000,6000,8000,10000,15000,20000,20000]){
        await wait(ms);
        if(signingOut)return;
        const next=await readConfig();
        if(next.sha===revision)continue;
        if(!matches(next)){settingStatus('Configuration changed. Reopen Settings to reload.',true);return;}
        revision=next.sha;
        settingStatus('Saved to config.json on main. Applies on the next run.');
        el('pub').textContent=changes.enabled?'Automatic scraping enabled':'Scraping paused';
        return;
      }
      settingStatus('Save unconfirmed. Check configuration updates before retrying.',true);
    }catch(error){
      if(error===401){forget();lock('Sign in again.');return;}
      settingStatus('Could not confirm settings. Check configuration updates and Actions permissions.',true);
    }finally{saving=false;for(const input of schedule.elements)input.disabled=false;syncDiscovery();}
  };
  function show(data){
    current=data;
    el('urlList').replaceChildren(...data.urls.map((url,index)=>{
      const item=document.createElement('li'),link=document.createElement('a'),actions=document.createElement('div');
      link.textContent=url;
      if(inspect(url)){link.href=url;link.target='_blank';link.rel='noopener noreferrer';}
      actions.className='actions';
      for(const name of ['Edit','Delete']){
        const button=document.createElement('button');
        button.textContent=name;
        button.setAttribute('aria-label',name+' URL '+(index+1));
        button.onclick=()=>{
          if(name==='Edit'){select(index);return;}
          if(data.urls.length===1){status.textContent='Keep at least one URL. Edit this one to replace it.';return;}
          if(confirm('Delete URL '+(index+1)+' from config.json on main?'))void save('delete',index,'');
        };
        actions.append(button);
      }
      const badge=document.createElement('span');
      badge.className='urlCheck';
      badge.textContent='Checking status…';
      const box=document.createElement('div');
      box.className='urlHistory';
      item.append(badge,link,actions,box);
      return item;
    }));
    refreshChecks();
    form.hidden=false;
    select(null);
  }
  async function load(){
    if(busy || !credential)return;
    pending(true);
    status.textContent='Reading config.json from GitHub…';
    try{show(await readConfig());}
    catch{status.textContent='Unable to read config.json. Check GitHub availability and reload.';}
    finally{pending(false);}
  }
  async function save(operation,index,url){
    if(busy || !credential || !current)return;
    const expected=current.urls.slice();
    if(operation==='delete')expected.splice(index,1);
    else{
      const info=inspect(url);
      if(!info){status.textContent='Paste a public HTTPS Remotive search or job page ending in a numeric job ID. Remove private, repeated or blank parameters.';return;}
      if(expected.includes(url) || expected.some((old,i)=>i!==index && inspect(old).key===info.key)){status.textContent='This URL is already in the list.';return;}
      expected[index]=url;
    }
    pending(true);
    status.textContent='Checking for newer changes…';
    try{
      await verifyOwner(credential);
      const latest=await readConfig();
      if(latest.sha!==current.sha){status.textContent='The list changed on GitHub. Reload before editing.';return;}
      if(signingOut)return;
      await github(dispatch,credential,{ref:'main',inputs:{revision:current.sha,operation,position:String(index),url}});
      status.textContent='Update queued. Waiting for GitHub to confirm the change…';
      for(const delay of [2000,4000,6000,8000,10000,15000,15000,20000,20000]){
        await new Promise(resolve=>setTimeout(resolve,delay));
        if(signingOut)return;
        const next=await readConfig();
        if(next.sha===current.sha)continue;
        if(JSON.stringify(next.urls)!==JSON.stringify(expected)){
          status.textContent='A different change was saved. Reload and check the latest list.';return;
        }
        show(next);
        status.textContent='Saved to main. Use Scrape now or wait for the next scheduled scrape.';
        return;
      }
      status.textContent='Update still unconfirmed. View URL updates, then reload the list.';
    }catch(error){
      if(error===401){forget();lock('Sign in again.');return;}
      status.textContent=error===403 || error===404?'Check Actions write permission and GitHub rate limits.':'Update unconfirmed. Check View URL updates before retrying.';
    }finally{pending(false);}
  }
  el('manageUrls').onclick=()=>{
    panel.showModal();
    el('manageUrls').setAttribute('aria-expanded','true');
    if(!field.value)void load();
  };
  el('closeUrls').onclick=()=>panel.close();
  panel.addEventListener('close',()=>el('manageUrls').setAttribute('aria-expanded','false'));
  el('reloadUrls').onclick=load;
  el('cancelUrl').onclick=()=>select(null);
  form.onsubmit=event=>{
    event.preventDefault();
    void save(editing===null?'add':'edit',editing??current.urls.length,field.value.trim().split('#')[0]);
  };
  return (data,index)=>{
    if(history===index)return;
    history=index;
    refreshChecks(data);
  };
}

async function startDashboard(){
const dateFmt = new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'});
const fullFmt = new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',dateStyle:'long'});
const shortFmt = new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short'});
const timeFmt = new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',dateStyle:'medium',timeStyle:'short'});
const dayAt = ms => dateFmt.format(ms);

const text = v => v==null?'':Array.isArray(v)?v.map(text).join(', '):typeof v==='object'?JSON.stringify(v):String(v);
const dayNumber = day => Date.parse(day+'T00:00:00Z')/86400000;
let today=dayAt(Date.now()), day=today, model=null, dataset='saved', shown=[], signature='', busy=false, refreshAt=0;
let expiryTimer, reconcileAt=0, nextExpiry=Infinity, serialIndex=[],isSelected=()=>false;
let loadError='', rangeContext='', selectionRevision=0;

async function read(name, query='', signal) {
  const response=await fetch('./data/'+name+'.json'+query,{cache:'no-store',credentials:'omit',referrerPolicy:'no-referrer',redirect:'error',signal});
  if(!response.ok) throw Error('Unavailable '+name);
  return response.arrayBuffer();
}
const decode = bytes => JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(bytes));
const encoder=new TextEncoder();
const digest=async bytes=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),
  b=>b.toString(16).padStart(2,'0')).join('');
const serials=el('serials');
let pinned=null,originKey=null;
function clearSerials(){
  serials.value='';
  pinned=originKey=null;
}
serials.oninput=()=>{pinned=originKey=null;render(true);};
el('clearSerials').onclick=()=>{clearSerials();render(true);};
const updateChecks=setupSearchEditor(dayAt,digest,(key,date)=>{
  dataset='live';
  el('source').value=dataset;
  day=date;
  filters.clear();sortOrder='serial_ascending';
  clearSerials();originKey=key;
  render(true);
  serials.focus();
});
let historyCache;
function indexOrigins(now){
  if(historyCache?.version===model.version && historyCache.today===today && now<historyCache.until)return historyCache.index;
  let until=Infinity;
  const index=new Map();
  for(const d of [...model.records.keys()].sort().reverse()){
    let n=0;
    for(const row of model.records.get(d)){
      if(row.dataset!=='live'||!eligible(row,now))continue;
      until=Math.min(until,row.deadline);
      n++;
      for(const key of row.origins||[]){
        if(!index.has(key))index.set(key,new Map());
        const dates=index.get(key);
        if(!dates.has(d))dates.set(d,[]);
        dates.get(d).push(n);
      }
    }
  }
  historyCache={version:model.version,today,until,index};
  return index;
}
function serialFilter(rows,history){
  if(originKey)serials.value=history.get(originKey)?.get(day)?.join(', ')||'';
  const raw=serials.value.trim(),active=!!(raw||originKey||pinned);
  el('clearSerials').hidden=!active;
  serials.removeAttribute('aria-invalid');
  const hint=el('serialHint');
  if(!active){
    hint.textContent='Enter numbers separated by commas for this date.';
    return rows;
  }
  const parts=raw.split(',').map(s=>s.trim());
  if(!originKey && !pinned && parts.some(s=>!/^\d+$/.test(s)||!Number.isSafeInteger(Number(s))||Number(s)<1)){
    hint.textContent='Use positive whole numbers separated by commas.';
    serials.setAttribute('aria-invalid','true');
    return [];
  }
  const wanted=new Set(parts.map(Number));
  // Sparse requests use direct offsets in the dense daily display sequence.
  // Refresh a pinned selection by durable serial instead of shifting it.
  let matches;
  if(pinned)matches=rows.filter(r=>pinned.has(r.serial_number));
  else if(wanted.size*8<rows.length)matches=[...wanted].filter(n=>n>=1 && n<=rows.length)
    .sort((a,b)=>a-b).map(n=>rows[n-1]);
  else matches=rows.filter(r=>wanted.has(r.displaySerial));
  if(pinned){
    const current=matches.map(r=>r.displaySerial).join(', ');
    if(current!==serials.value && document.activeElement!==serials)serials.value=current;
  }else if(!originKey && matches.length===wanted.size){
    pinned=new Set(matches.map(r=>r.serial_number));
  }
  const missing=!pinned&&!originKey?wanted.size-matches.length:0;
  hint.textContent=matches.length+' shown'+(missing?' · '+missing+' unavailable':'')+(originKey?' · Browser URL':'');
  return matches;
}
async function decodePart(bytes,signal){
  if(bytes.byteLength<256*1024 || typeof Worker==='undefined')return decode(bytes);
  let worker,timer,abort;
  try{
    worker=new Worker('./parse.js?v=1');
    return await new Promise((resolve,reject)=>{
      abort=()=>reject(Error('Cancelled'));
      signal.addEventListener('abort',abort,{once:true});
      timer=setTimeout(abort,5000);
      worker.onerror=e=>{e.preventDefault();reject(Error('Worker unavailable'));};
      worker.onmessage=e=>resolve(e.data);
      worker.postMessage(bytes);
    });
  }catch(error){
    if(signal.aborted)throw error;
    return decode(bytes);
  }finally{
    clearTimeout(timer);
    worker?.terminate();
    if(abort)signal.removeEventListener('abort',abort);
  }
}
async function loadSnapshot(signal) {
  const index=decode(await read('dates','?t='+Date.now(),signal));
  if(index.schema_version!==1 || !/^[a-f0-9]{64}$/.test(index.snapshot) || !Array.isArray(index.dates) ||
     index.dates.length>30 || index.dates.some(d=>typeof d!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(d)) ||
     new Set(index.dates).size!==index.dates.length) throw Error('Invalid index');
  if(model?.version===index.snapshot) return model;
  // Cache only the last verified generation. Reuse a partition only when
  // its exact bytes with the new envelope pass the new manifest's SHA-256.
  const cache=new Map(),prefix='{"schema_version":1,"snapshot":"';
  let remaining=8*1024*1024;
  // Read in parallel with small metadata files. Never trust stored hashes.
  const restored=model?null:dateCache(index.snapshot);
  let disk;
  const snapshotBytes=encoder.encode(index.snapshot);
  async function part(name){
    const expected=index.hashes?.[name];
    if(!/^[a-f0-9]{64}$/.test(expected))throw Error('Bad manifest');
    const prior=model?.cache.get(name);
    if(prior){
      const candidate=prior.bytes.slice(0);
      new Uint8Array(candidate).set(snapshotBytes,prefix.length);
      if(await digest(candidate)===expected){
        const data={...prior.data,snapshot:index.snapshot};
        if(candidate.byteLength<=remaining){
          remaining-=candidate.byteLength;
          cache.set(name,{bytes:candidate,data});
        }
        return data;
      }
    }
    let bytes=disk?.[name];
    if(!(bytes instanceof ArrayBuffer) || bytes.byteLength>8*1024*1024 || await digest(bytes)!==expected){
      bytes=await read(name,'?v='+index.snapshot,signal);
      if(await digest(bytes)!==expected)throw Error('Mismatched public file');
    }
    const data=await decodePart(bytes,signal);
    if(data.schema_version!==1 || data.snapshot!==index.snapshot)throw Error('Mixed publication');
    if(bytes.byteLength<=remaining && new TextDecoder().decode(bytes.slice(0,prefix.length+64))===prefix+index.snapshot){
      remaining-=bytes.byteLength;
      cache.set(name,{bytes,data});
    }
    return data;
  }
  const [cfg,status]=await Promise.all(['public_config','status'].map(part));
  const days=cfg.last_job_days??null;
  if((days!==null && (!Number.isInteger(days)||days<1||days>30)) || index.dates.length>(days??3))
    throw Error('Invalid retention window');
  disk=await restored;
  const pages=[];
  for(let i=0;i<index.dates.length;i+=4)
    pages.push(...await Promise.all(index.dates.slice(i,i+4).map(part)));
  // Verify the metadata before replacing the last working model, even with no pages.
  if(!['live','saved'].includes(cfg.default_dataset) ||
     !['live','saved'].every(k=>{
       const meta=cfg.datasets?.[k];
       return typeof meta?.name==='string' && Array.isArray(meta.columns) && meta.columns.length &&
         meta.columns.every(c=>typeof c==='string' && c.trim()) && new Set(meta.columns).size===meta.columns.length;
     }) || !['name','record_name','record_name_plural'].every(k=>typeof cfg.application?.[k]==='string' && cfg.application[k].trim()) ||
     !['ascending','descending'].includes(cfg.pagination?.date_order) || typeof cfg.copy?.enabled!=='boolean' ||
     ![cfg.display?.auto_refresh_seconds,cfg.display?.expiry_check_seconds].every(v=>Number.isSafeInteger(v)&&v>0) ||
     status.publication!=='published' || typeof status.partial!=='boolean' ||
     !index.counts || Object.keys(index.counts).length!==index.dates.length)
    throw Error('Invalid dashboard metadata');
  const records=new Map();
  pages.forEach((page,i)=>{
    if(page.date!==index.dates[i] || !Array.isArray(page.records))throw Error('Invalid date partition');
    if(model?.records.get(page.date)===page.records && model.cache.get('public_config')?.data.datasets===cfg.datasets){
      if(index.counts && index.counts[page.date]!==page.records.length)throw Error('Invalid count');
      records.set(page.date,page.records);
      return;
    }
    let lastSerial=0,previousTime,previousDay;
    const midnight=Date.parse(page.date+'T00:00:00+05:30');
    for(const row of page.records){
      const key=row.serial_number;
      row.deadline=Date.parse(row.expires_at);
      const first=Date.parse(row.first_scraped_at);
      if(first!==previousTime){
        previousTime=first;
        previousDay=Number.isFinite(first)?dayAt(first):null;
      }
      if(row.date!==page.date || !Object.hasOwn(cfg.datasets,row.dataset) ||
         previousDay!==page.date ||
         row.deadline!==(days===null ? first+48*3600000 : midnight+days*86400000) ||
         !Number.isSafeInteger(row.serial_number) || row.serial_number<1 || key<=lastSerial ||
         (row.origins!==undefined && (!Array.isArray(row.origins) || new Set(row.origins).size!==row.origins.length ||
           row.origins.some(k=>typeof k!=='string'||!/^[a-f0-9]{64}$/.test(k)))) ||
         !row.fields || typeof row.fields!=='object' || Array.isArray(row.fields))
        throw Error('Invalid public record');
      lastSerial=key;
    }
    if(index.counts && index.counts[page.date]!==page.records.length)throw Error('Invalid count');
    records.set(page.date,page.records);
  });
  if(!signal.aborted && !signingOut){
    const parts=Object.fromEntries(index.dates.filter(d=>cache.has(d)).map(d=>[d,cache.get(d).bytes]));
    if(!disk || Object.keys(parts).length!==Object.keys(disk).length ||
       Object.keys(parts).some(d=>parts[d]!==disk[d]))void dateCache(index.snapshot,parts);
  }
  return {version:index.snapshot,cfg,status,records,cache};
}
function notice(){
  const s=model?.status, messages=[];
  if(loadError) messages.push(model?'Stale data · Showing the last verified publication. Refresh will retry.':'Could not load a verified publication. Retrying automatically.');
  if(s?.awaiting_search && !s.source_failures) messages.push('Waiting for the first successful search response. Check the Jobs scraper timer summary in GitHub Actions.');
  if(s?.source_failures) messages.push('Stale data · The latest source attempt failed.');
  else if(s?.scraping_enabled && s.last_successful_scrape && Date.now()-Date.parse(s.last_successful_scrape)>s.interval_minutes*120000)
    messages.push('Source update overdue.');
  reportIssue('data',messages.join(' '));
  reportIssue('partial',s?.partial?'Partial source update. Check the latest scraper run.':'');
  const alert=el('alert'),value=messages.join(' ');
  if(alert.textContent!==value)alert.textContent=value;
  if(alert.hidden!==!value)alert.hidden=!value;
}
async function refresh(){
  if(busy)return;
  busy=true;
  const controller=new AbortController();
  const timeout=setTimeout(()=>controller.abort(),20000);
  try {
    const next=await loadSnapshot(controller.signal);
    if(next!==model){
      if(!model)dataset=next.cfg.default_dataset;
      if(controller.signal.aborted || signingOut)return;
      model=next;

      reconcileAt=Date.now()+model.cfg.display.expiry_check_seconds*1000;
      el('source').replaceChildren(...Object.entries(model.cfg.datasets).map(([k,v])=>new Option(v.name,k)));
      if(model.cfg.live_discovery_filter)dataset='live';
      el('source').parentElement.hidden=!!model.cfg.live_discovery_filter;
      el('source').value=dataset;el('source').disabled=false;
      signature='';
    }
    loadError='';
  } catch{ controller.abort();if(!loadError)console.warn('PUBLISH_INVALID: verified dashboard refresh failed; retrying.');loadError='PUBLISH_INVALID'; }
  finally {
    clearTimeout(timeout);controller.abort();busy=false;
    refreshAt=Date.now()+(loadError || !model?5:model.cfg.display.auto_refresh_seconds)*1000;
    render();notice();
  }
}
function eligible(r,now){
  if(r.deadline<=now || r.date>today)return false;
  if(model.cfg.last_job_days!=null)return true;
  if(r.dataset!=='saved' && !model.cfg.live_discovery_filter)return true;
  const age=dayNumber(today)-dayNumber(String(r.fields.discovered_on||'').slice(0,10));
  return age>=0 && ((r.dataset==='live' && r.fixed_discovery===true) || age<model.cfg.discovery_days);
}
function safeUrl(value){
  if(typeof value!=='string'||!/^https?:\/\//i.test(value)||/[\u0000-\u0020\\]/.test(value))return null;
  try{const u=new URL(value);return u.hostname&&!u.username&&!u.password?u:null;}catch{return null;}
}
function cell(row,tag,value,url=false){
  const c=document.createElement(tag),u=url?safeUrl(value):null;
  if(u){const a=document.createElement('a');a.href=u.href;a.target='_blank';a.textContent=value;a.rel='noopener noreferrer';c.append(a);}
  else c.textContent=text(value);
  row.append(c);
}
const filters=new Map();
let available=[], filterColumn='', sortOrder='';
const filterTitles={seniority:'Seniority',job_type:'Job type'};
const filterValues=new WeakMap();
function fieldValue(row,key){
  let values=filterValues.get(row);
  if(!values){values=new Map();filterValues.set(row,values);}
  if(!values.has(key))values.set(key,text(row.fields[key]).trim()||'(Blank)');
  return values.get(key);
}
function optionsSearch(){
  const query=el('filterSearch').value.trim().toLowerCase();
  for(const label of el('options').children)label.hidden=!label.textContent.toLowerCase().includes(query);
}
function tableHead(meta,display){
  const row=document.createElement('tr');
  function heading(key,title,sortKey){
    const th=document.createElement('th');
    th.scope='col';
    th.dataset.label=title;
    row.append(th);
    if(!sortKey && !Object.hasOwn(filterTitles,key)){
      th.textContent=title;return;
    }
    const button=document.createElement('button');
    button.type='button';
    button.className='columnAction';
    th.append(button);
    if(sortKey){
      const order=sortOrder||display.row_order;
      const active=order.startsWith(sortKey+'_');
      const descending=order.endsWith('_descending');
      const next=active?(descending?'ascending':'descending'):(sortKey==='date'?'descending':'ascending');
      if(active)th.setAttribute('aria-sort',descending?'descending':'ascending');
      button.id='sort-'+sortKey;
      button.textContent=title+' '+(active?(descending?'↓':'↑'):'↕');
      button.title='Sort '+title+' '+next;
      button.setAttribute('aria-label',button.title);
      button.onclick=()=>{
        sortOrder=sortKey+'_'+next;
        signature='';
        render();
        el(button.id).focus({preventScroll:true});
      };
    }else{
      const selected=filters.get(key);
      button.id=key;
      button.textContent=title+(selected?' ('+selected.size+')':'')+' ▾';
      button.title='Filter '+title;
      button.setAttribute('aria-haspopup','dialog');
      button.setAttribute('aria-pressed',String(!!selected));
      button.onclick=()=>openFilter(key,title);
    }
  }
  if(display.show_serial_number)heading(null,'S.No.','serial');
  for(const col of meta.columns){
    if(col==='discovered_on')heading(col,'Discovered on','date');
    else heading(col,Object.hasOwn(filterTitles,col)?filterTitles[col]:col.replaceAll('_',' '));
  }
  if(display.show_scraped_time)heading(null,'Scraped · IST');
  if(display.show_expiry_time)heading(null,'Expires · IST');
  return row;
}
function openFilter(key,title){
  filterColumn=key;
  el('filterName').textContent=title;
  const values=new Set(available.map(row=>fieldValue(row,key)));
  const chosen=filters.get(key);
  el('options').replaceChildren(...[...values].sort((a,b)=>a.localeCompare(b)).map(value=>{
    const label=document.createElement('label'),box=document.createElement('input');
    box.type='checkbox';box.value=value;box.checked=!chosen || chosen.has(value);
    label.append(box,document.createTextNode(value));return label;
  }));
  el('filterSearch').value='';
  el('choices').showModal();
  el('filterSearch').focus();
}
let searchTimer;
el('filterSearch').oninput=()=>{
  clearTimeout(searchTimer);
  if(el('options').childElementCount<100)optionsSearch();
  else searchTimer=setTimeout(optionsSearch,100);
};
el('closeChoices').onclick=()=>el('choices').close();
for(const id of ['checkAll','uncheckAll'])el(id).onclick=()=>{
  clearTimeout(searchTimer);optionsSearch();
  for(const label of el('options').children)if(!label.hidden)label.firstChild.checked=id==='checkAll';
};
el('applyFilter').onclick=()=>{
  const boxes=[...el('options').querySelectorAll('input')];
  const chosen=boxes.filter(box=>box.checked).map(box=>box.value);
  if(chosen.length===boxes.length)filters.delete(filterColumn);
  else filters.set(filterColumn,new Set(chosen));
  clearSerials();el('choices').close();render(true);
  el(filterColumn)?.focus({preventScroll:true});
};
el('clearFilters').onclick=()=>{clearSerials();filters.clear();sortOrder='';render(true);};
let numberedCache;
function filterRows(rows,columns){
  available=rows;
  for(const key of filters.keys())if(!columns.includes(key))filters.delete(key);
  if(!columns.includes('discovered_on') && sortOrder.startsWith('date'))sortOrder='';
  el('filters').hidden=!filters.size && !sortOrder;
  const key=JSON.stringify([...filters].map(([k,values])=>[k,[...values]]));
  if(numberedCache?.rows===rows && numberedCache.key===key)return numberedCache.list;
  const result=filters.size?rows.filter(row=>{
    for(const [key,values] of filters)if(!values.has(fieldValue(row,key)))return false;
    return true;
  }):rows;
  el('matching').textContent=filters.size?result.length+' of '+rows.length+' shown':'';
  const list=result.map((row,i)=>({...row,displaySerial:i+1}));
  numberedCache={rows,key,list};
  return list;
}
function orderRows(list,order){
  if(order==='serial_ascending')return list;
  if(order==='serial_descending')return [...list].reverse();
  const direction=order==='date_ascending'?1:-1;
  return [...list].sort((a,b)=>{
    const left=a.fields.discovered_on,right=b.fields.discovered_on;
    if(!left || !right)return Number(!left)-Number(!right)||a.displaySerial-b.displaySerial;
    return direction*String(left).localeCompare(String(right))||a.displaySerial-b.displaySerial;
  });
}
function selected(countOnly=false){
  const c=model.cfg.copy,lo=el('first').valueAsNumber,hi=el('last').valueAsNumber;
  if(c.range_selection && (![el('first'),el('last')].every(input=>/^[0-9]+$/.test(input.value))||!Number.isSafeInteger(lo)||!Number.isSafeInteger(hi)||lo<Number(el('first').min)||hi>Number(el('last').max)||lo>hi))return countOnly?0:[];
  const now=Date.now();
  // The unsorted selection index is always ascending, even in discovery order.
  if(!countOnly && sortOrder.startsWith('date'))return shown.filter(r=>(!c.range_selection || (r.displaySerial>=lo && r.displaySerial<=hi)) && eligible(r,now));
  const items=countOnly?serialIndex:shown;
  const descending=!countOnly && (sortOrder||model.cfg.display.row_order)==='serial_descending';
  function boundary(value,after){
    let start=0,end=items.length;
    while(start<end){
      const mid=Math.floor((start+end)/2),serial=items[mid].displaySerial;
      if((descending?serial>value:serial<value)||(after&&serial===value))start=mid+1;
      else end=mid;
    }
    return start;
  }
  const start=c.range_selection?boundary(descending?hi:lo,false):0;
  const end=c.range_selection?boundary(descending?lo:hi,true):items.length;
  if(countOnly && now<nextExpiry)return end-start;
  const active=items.slice(start,end).filter(r=>eligible(r,now));
  return countOnly?active.length:active;
}
function selection(){
  selectionRevision++;
  const n=selected(true);
  const lo=el('first').valueAsNumber,hi=el('last').valueAsNumber;
  isSelected=serial=>n>0 && (!model.cfg.copy.range_selection || (serial>=lo && serial<=hi));
  for(const row of el('rows').rows)row.classList.toggle('selected',isSelected(Number(row.dataset.serial)));
  el('fallback').hidden=true;el('fallback').value='';el('feedback').textContent='';
  el('selection').textContent=n+' selected'+(!n && shown.length && model.cfg.copy.range_selection ? ' · Enter a whole-number range containing an available serial.' : '');el('whatsapp').disabled=el('copy').disabled=!model.cfg.copy.enabled||n===0;
}
let redrawViewport=null;
function mountRows(body,records,makeRow,threshold,reset){
  const viewport=body.closest('div');
  const virtual=threshold && records.length>=threshold;
  const labels=Array.from(body.closest('table').tHead.rows[0].cells,th=>th.dataset.label);
  const height=108;
  viewport.classList.toggle('virtual',!!virtual);
  if(reset)viewport.scrollTop=0;
  let previous=-1;
  const pool=new Map();
  function draw(){
    const start=virtual?Math.max(0,Math.min(records.length-1,Math.floor(viewport.scrollTop/height))-8):0;
    if(start===previous)return;
    previous=start;
    const end=virtual?Math.min(records.length,start+Math.ceil(innerHeight/height)+20):records.length;
    for(const i of pool.keys())if(i<start || i>=end)pool.delete(i);
    const fragment=document.createDocumentFragment();
    function space(size){
      if(!size)return;
      const tr=document.createElement('tr');
      tr.setAttribute('aria-hidden','true');
      const td=tr.insertCell();
      td.style.cssText='padding:0;border:0;height:'+size*height+'px';
      fragment.append(tr);
    }
    space(start);
    for(let i=start;i<end;i++){
      if(pool.has(i)){
        fragment.append(pool.get(i));
        continue;
      }
      const tr=makeRow(records[i]);
      if(!virtual){
        for(const td of tr.cells)td.dataset.label=labels[td.cellIndex];
      }
      if(virtual){
        for(const td of tr.cells){
          const content=document.createElement('div');
          content.append(...td.childNodes);
          td.append(content);
        }
        pool.set(i,tr);
        tr.setAttribute('aria-rowindex',i+2);
      }
      if(body.id==='rows' && isSelected(records[i].displaySerial))tr.classList.add('selected');
      fragment.append(tr);
    }
    space(records.length-end);
    body.replaceChildren(fragment);
  }
  body.closest('table').setAttribute('aria-rowcount',records.length+1);
  redrawViewport=virtual?()=>{previous=-1;draw();}:null;
  viewport.onscroll=virtual?draw:null;
  draw();
}
let viewCache;
function activeView(now,cfg){
  if(viewCache?.model===model && viewCache.dataset===dataset && viewCache.today===today && now<viewCache.until)
    return viewCache;
  let until=Infinity, outsideWindow=0,feedCount=0,lastSaved=0;
  const byDay=new Map([[today,[]]]);
  for(const [d,records] of model.records){
    const active=[];
    for(const r of records){
      if(r.deadline<=now)continue;
      if(cfg.public_feed && dataset==='saved' && r.dataset==='live' && d<=today){
        feedCount++;
        until=Math.min(until,r.deadline);
      }
      if(r.dataset!==dataset)continue;
      until=Math.min(until,r.deadline);
      if(eligible(r,now)){
        active.push(r);
        if(dataset==='saved')lastSaved=Math.max(lastSaved,Date.parse(r.first_scraped_at));
      }
      else if(d<=today)outsideWindow++;
    }
    if(active.length)byDay.set(d,active);
  }
  viewCache={model,dataset,today,byDay,until,outsideWindow,feedCount,lastSaved};
  return viewCache;
}
function render(reset=false){
  const now=Date.now(),clockDay=dayAt(now);
  if(clockDay!==today){today=clockDay;day=today;clearSerials();reset=true;}
  if(model && !reset && signature && now<nextExpiry)return;
  el('dateTitle').textContent=fullFmt.format(Date.parse(day+'T12:00:00Z'));el('today').hidden=day!==today;
  if(!model){
    el('days').replaceChildren(Object.assign(document.createElement('button'),{textContent:shortFmt.format(now)+' (—)',disabled:true}));
    el('empty').textContent=loadError?'Data unavailable.':'Loading records…';return;
  }
  nextExpiry=Infinity;
  const {cfg,status}=model,display=cfg.display;
  const meta=cfg.datasets[dataset];
  const {byDay,until,outsideWindow,feedCount,lastSaved}=activeView(now,cfg);
  nextExpiry=until;
  const history=indexOrigins(now);
  nextExpiry=Math.min(nextExpiry,historyCache.until);
  updateChecks(status.search_checks??{},history);
  clearTimeout(expiryTimer);
  if(Number.isFinite(nextExpiry))expiryTimer=setTimeout(tick,Math.min(2147483647,Math.max(1,nextExpiry-Date.now())));
  if(!byDay.has(day)){clearSerials();day=today;reset=true;el('dateTitle').textContent=fullFmt.format(now);el('today').hidden=false;}
  const days=[...byDay.keys()].sort();
  if(cfg.pagination.date_order==='descending')days.reverse();
  if(rangeContext!==dataset+day){
    filters.clear();
    sortOrder='';
    reset=true;
    el('choices').close();
    el('phoneDialog').close();
    el('scroll').scrollLeft=0;
  }
  // Number only visible jobs before sorting. Never modify the verified snapshot.
  const numbered=filterRows(byDay.get(day),meta.columns);
  const list=serialFilter(numbered,history);
  const lo=list[0]?.displaySerial,hi=list.at(-1)?.displaySerial;
  const key=JSON.stringify([model.version,dataset,today,day,list.length,outsideWindow,feedCount,days.map(d=>[d,byDay.get(d).length]),lo,hi]);
  if(!reset && signature===key)return;
  const fullRange=el('first').value===el('first').min && el('last').value===el('last').max;
  // A refresh can move a custom range to unrelated jobs. Keep its original
  // members if they remain contiguous, otherwise require a new selection.
  let adjusted=null;
  if(!reset && !fullRange && rangeContext===dataset+day && serialIndex.length){
    const from=el('first').valueAsNumber,to=el('last').valueAsNumber;
    if(Number.isSafeInteger(from) && Number.isSafeInteger(to) && from>=serialIndex[0].displaySerial && from<=to && to<=serialIndex.at(-1).displaySerial){
      const ids=new Set(serialIndex.filter(r=>r.displaySerial>=from && r.displaySerial<=to).map(r=>r.serial_number));
      const kept=list.filter(r=>ids.has(r.serial_number));
      adjusted=kept.length && list.indexOf(kept.at(-1))-list.indexOf(kept[0])+1===kept.length
        ? [kept[0].displaySerial,kept.at(-1).displaySerial] : ['',''];
    }else adjusted=['',''];
  }
  serialIndex=list;
  shown=orderRows(list,sortOrder||display.row_order);
  signature=key;
  const noun=cfg.application.record_name_plural.toLocaleLowerCase('en');
  el('title').textContent=cfg.application.name;document.title=cfg.application.name;
  el('totalLabel').textContent='Total available '+noun+' · '+shortFmt.format(Date.parse(day+'T12:00:00Z'));
  el('allDates').textContent=[...byDay.values()].reduce((n,rows)=>n+rows.length,0)+' across all dates';
  el('total').textContent=list.length;el('range').textContent=list.length?lo+'–'+hi:'—';
  el('total').parentElement.hidden=!display.show_total_records;
  el('range').parentElement.hidden=!display.show_available_serial_range;
  el('lastUpdate').parentElement.hidden=!display.show_last_successful_update;
  el('updateLabel').textContent=dataset==='saved'?'Latest direct listing collected · IST':'Last successful API scrape · IST';
  let last=dataset==='live' && status.last_successful_scrape ? Date.parse(status.last_successful_scrape) : 0;
  if(dataset==='saved')last=lastSaved;
  el('lastUpdate').textContent=last?timeFmt.format(last):'—';
  el('pub').textContent=['Published',!status.scraping_enabled?'Scraping paused':'',display.show_partial_update_status&&status.partial?'Partial source update':''].filter(Boolean).join(' · ');
  const navKey=JSON.stringify([day,display.show_date_wise_count,days.map(d=>[d,byDay.get(d).length])]);
  if(el('days').navKey!==navKey)el('days').replaceChildren(...days.map(d=>{
    const b=document.createElement('button');b.type='button';b.dataset.date=d;
    b.textContent=shortFmt.format(Date.parse(d+'T12:00:00Z'))+(display.show_date_wise_count?' ('+byDay.get(d).length+')':'');
    if(d===day)b.setAttribute('aria-current','date');
    b.onclick=()=>{clearSerials();day=d;render(true);};return b;
  }));
  const headerKey=JSON.stringify([model.version,dataset,sortOrder,numberedCache.key]);
  if(el('head').headerKey!==headerKey){
    el('head').replaceChildren(tableHead(meta,display));
    el('head').headerKey=headerKey;
  }
  el('days').navKey=navKey;
  function recordRow(r){
    const tr=document.createElement('tr');tr.dataset.serial=r.displaySerial;
    if(display.show_serial_number)cell(tr,'td',r.displaySerial);
    for(const col of meta.columns)cell(tr,'td',r.fields[col],true);
    if(display.show_scraped_time)cell(tr,'td',timeFmt.format(Date.parse(r.first_scraped_at)));
    if(display.show_expiry_time)cell(tr,'td',timeFmt.format(Date.parse(r.expires_at)));
    return tr;
  }
  mountRows(el('rows'),shown,recordRow,cfg.virtualize_after,reset);
  el('empty').textContent=available.length?'No jobs match these filters.':day===today?'No '+noun+' available for today yet.':'No '+noun+' available for this date.';
  const note=el('visibilityNote');
  note.textContent=outsideWindow ? outsideWindow+' unexpired saved '+noun+' outside the '+cfg.discovery_days+'-day discovery window. This dataset reads website/search-response.json.' : '';
  if(dataset==='live' && cfg.live_discovery_filter && outsideWindow)
    note.textContent=outsideWindow+' unexpired '+noun+' outside the '+cfg.discovery_days+'-day discovery window.';
  if(dataset==='live' && !outsideWindow && status.repeated_matches && day===today && !list.length){
    const count=status.repeated_matches;
    note.textContent=count===1 ? 'The last scrape matched one previously seen record.' :
      'All '+count+' matches in the last scrape were previously seen. Duplicates keep their original expiry.';
  }
  if(cfg.public_feed && day===today && !list.length && !outsideWindow){
    const detail=dataset==='saved' ? 'No eligible employer links in the saved search response. The public feed is separate.' :
      'The public feed can contain fewer jobs than the website search.';
    note.textContent=[note.textContent,detail].filter(Boolean).join(' ');
  }
  const feed=el('showFeed');
  feed.hidden=!feedCount || !!list.length;
  feed.textContent='View Remotive public feed ('+feedCount+')';
  feed.onclick=()=>{el('source').value='live';el('source').onchange();};
  const link=safeUrl(cfg.browse_link);
  const canBrowse=(cfg.public_feed || cfg.live_discovery_filter) && link?.origin==='https://remotive.com' && (link.pathname==='/remote-jobs'||/^\/(?:remote\/jobs|remote-jobs)\/.+-\d+\/?$/.test(link.pathname));
  el('browse').hidden=!canBrowse || !!available.length;
  if(canBrowse)el('searchLink').href=link.href;
  else el('searchLink').removeAttribute('href');
  note.hidden=!!list.length || !note.textContent;
  el('empty').hidden=!!list.length;el('scroll').hidden=!available.length && !filters.size;
  el('tools').hidden=!cfg.copy.enabled;
  for(const id of ['first','last']){
    const input=el(id);input.parentElement.hidden=!cfg.copy.range_selection;
    const wasDisabled=input.disabled;
    input.min=lo??1;input.max=hi??'';input.disabled=!list.length;
    if(reset || fullRange || rangeContext!==dataset+day || !list.length || wasDisabled)input.value=(id==='first'?lo:hi)??'';
    else if(adjusted)input.value=adjusted[id==='first'?0:1];
  }
  rangeContext=dataset+day;el('feedback').textContent='';el('fallback').hidden=true;selection();
  const sourceNote=dataset==='saved' ? 'Saved search response · Direct employer links' :
    cfg.public_feed ? 'Public feed · Remotive listing links' :
    cfg.live_discovery_filter ? 'Search response · Direct employer links' : 'One source response per scrape';
  el('credit').textContent=meta.attribution+' · '+sourceNote;
}
el('source').onchange=()=>{clearSerials();dataset=el('source').value;day=today;filters.clear();sortOrder='';render(true);};
for(const id of ['first','last'])el(id).oninput=selection;
function formatCopy(rows, columns, cfg){
  const c=cfg.copy, details=c.layout==='details';
  const keys=columns.filter(k=>!['discovered_on','first_scraped_at','scraped_at','scraped_ist'].includes(k));
  const labels=keys.map(k=>{
    if(!details)return k;
    return k.split('_').map(word=>word==='url'?'URL':word.charAt(0).toUpperCase()+word.slice(1)).join(' ');
  });
  const prefixes=keys.map((k,i)=>{
    const sep=Object.hasOwn(c.field_key_value_separators??{},k)
      ? c.field_key_value_separators[k] : (details?': ':c.key_value_separator);
    return c.include_column_names?labels[i]+sep:'';
  });
  const lines=rows.map(r=>{
    const values=keys.map((k,i)=>{
      const value=text(r.fields[k]).replace(/[\r\n\u2028\u2029]+/g,' ');
      return prefixes[i]+value;
    });
    if(details){
      if(c.include_serial_number)values.unshift(cfg.application.record_name+' '+r.displaySerial);
      return values.join('\n');
    }
    return (c.include_serial_number?r.displaySerial+c.serial_separator:'')+values.join(c.field_separator);
  });
  return lines.join(details?'\n\n':c.record_separator);
}

function selectedMessage(){
  if(!model || signingOut || !credential)return;
  const requestedDay=day;
  render();
  if(day!==requestedDay || !model.cfg.copy.enabled)return;
  const rows=selected();
  if(!rows.length)return;
  return {rows,content:formatCopy(rows,model.cfg.datasets[dataset].columns,model.cfg)};
}

function setupWhatsApp(){
  const key='jobs-india-latest.whatsapp.v1';
  const dialog=el('phoneDialog'), input=el('mobile'), change=el('changeNumber');
  let opening=false;
  function normalize(value){
    const phone=value.trim().replace(/[ ()-]/g,'');
    if(/^[6-9]\d{9}$/.test(phone))return '91'+phone;
    if(!/^\+?[1-9]\d{7,14}$/.test(phone))return '';
    const digits=phone.replace(/^\+/,'');
    if(digits.startsWith('91') && !/^91[6-9]\d{9}$/.test(digits))return '';
    return digits;
  }
  function saved(){
    try{
      const digits=localStorage.getItem(key);
      return digits && normalize('+'+digits)===digits ? digits : '';
    }catch{return '';}
  }
  function update(){
    const number=saved();
    change.hidden=!number;
    change.textContent='Change number · •••• '+number.slice(-4);
  }
  function ask(number){
    opening=!number;
    input.value=number?'+'+number:'';
    el('phoneError').textContent='';
    el('forgetPhone').hidden=!number;
    el('savePhone').textContent=opening?'Save and open WhatsApp':'Save number';
    dialog.showModal();
    input.focus();
  }
  function share(number){
    const message=selectedMessage();
    if(!message){el('feedback').textContent='Select an available range again.';return;}
    const link=document.createElement('a');
    link.href='https://wa.me/'+number+'?text='+encodeURIComponent(message.content);
    link.target='_blank';
    link.rel='noopener noreferrer';
    document.body.append(link);
    link.click();
    link.remove();
    el('feedback').textContent='Review the draft in WhatsApp before sending. If the link is too long, select fewer jobs or use Copy.';
  }
  el('whatsapp').onclick=()=>{
    const number=saved();
    if(number)share(number);
    else ask('');
  };
  change.onclick=()=>ask(saved());
  el('closePhone').onclick=()=>dialog.close();
  el('forgetPhone').onclick=()=>{
    try{localStorage.removeItem(key);}
    catch{el('phoneError').textContent='Clear site data to remove the saved number.';return;}
    dialog.close();update();
  };
  el('phoneForm').onsubmit=event=>{
    event.preventDefault();
    const number=normalize(input.value);
    if(!number){
      el('phoneError').textContent='Enter a 10-digit Indian mobile number or a full international number with country code.';
      input.focus();return;
    }
    try{localStorage.setItem(key,number);}
    catch{el('phoneError').textContent='Storage unavailable. Allow site storage to save your number.';return;}
    dialog.close();update();
    if(opening)share(number);
  };
  dialog.addEventListener('close',()=>{input.value='';});
  window.addEventListener('storage',event=>{if(event.key===key)update();});
  update();
}
setupWhatsApp();
el('copy').onclick=async()=>{
  const message=selectedMessage();
  if(!message)return;
  const {rows,content}=message;
  const c=model.cfg.copy,revision=selectionRevision;
  try{await navigator.clipboard.writeText(content);if(revision!==selectionRevision)return;el('feedback').textContent='Copied '+rows.length+' records.';}
  catch{
    if(revision!==selectionRevision || rows.some(r=>!eligible(r,Date.now())))return;
    if(c.clipboard_fallback){el('fallback').value=content;el('fallback').hidden=false;el('fallback').select();el('feedback').textContent='Select and copy the text.';}
    else el('feedback').textContent='Clipboard unavailable.';
  }
};
function tick(){render();notice();if(Date.now()>=refreshAt&&!document.hidden)void refresh();}
setupTracking(refresh,()=>model?.version);
void recentIssues();
setInterval(recentIssues,300000);
render();await refresh();
// Refresh retries and IST midnight must still run with a long expiry fallback.
setInterval(()=>{
  const now=Date.now();
  if(now>=reconcileAt || dayAt(now)!==today || now>=refreshAt){
    reconcileAt=now+(model?.cfg.display.expiry_check_seconds??1)*1000;
    tick();
  }
},1000);
let resizeFrame;
window.addEventListener('resize',()=>{
  cancelAnimationFrame(resizeFrame);
  resizeFrame=requestAnimationFrame(()=>redrawViewport?.());
});
document.addEventListener('visibilitychange',()=>{if(!document.hidden)tick();});
}
await unlock();
