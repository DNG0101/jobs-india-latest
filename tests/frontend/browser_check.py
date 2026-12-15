"""Exercise IST date navigation, expiry, copying, and mixed-version recovery in Firefox."""
import functools
import json
import os
import subprocess
import sys
import tempfile
import threading
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from src.config import load_config
from src.publisher import publish
from src.state import write_json


def row(day,clock,serial,title,url):
    at=int(datetime.fromisoformat(day+"T"+clock+"+05:30").timestamp())
    return dict(date=day,serial_number=serial,first_scraped_at=at,expires_at=at+172800,
                fields={"title":title,"url":url,"discovered_on":day+" 00:00:00"})


with tempfile.TemporaryDirectory() as temp:
    base=Path(temp);root=base/"dist"
    cfg=load_config("tests/fixtures/remotive-config.json")
    cfg["display"]["auto_refresh_seconds"]=5
    cfg["display"]["expiry_check_seconds"]=2
    cfg["extraction"]["fields"]={"title":"title","url":"url"}
    src=dict(default_dataset="live",partial=False,last_success=None,
             saved={"records":[row("2026-12-02","23:50:00",2,"Saved","https://example.org/s")]},
             live={"records":[row("2026-12-01","23:59:00",1,"Earlier","https://example.org/e"),
                              row("2026-12-02","22:00:00",1,"Yesterday","https://example.org/y"),
                              row("2026-12-03","00:00:00",1,"A","https://example.org/a"),
                              row("2026-12-03","00:00:01",3,"B","javascript:alert(1)")]})
    src["saved"]["records"][0]["fields"]["title"]="Saved <strong>టీమ్</strong>"
    src["live"]["records"][-1]["legacy_slot"]=True
    src["live"]["records"][-2]["fields"]["title"]="A\nline"
    cfg["copy"]["field_key_value_separators"]={"title":": "}
    old = row("2026-12-02","23:55:00",4,"Older discovery","https://example.org/older")
    old["fields"]["discovered_on"]="2026-12-01 10:00:00"
    src["saved"]["records"].append(old)
    write_json(base/"build/records.json",src)
    publication_time=int(datetime.fromisoformat("2026-12-03T00:10:00+05:30").timestamp())
    publish(Path("frontend"),base/"build",root,now=publication_time,config=cfg,runtime={"consecutive_failures":0})
    cfg["optimization"]["frontend_virtualization"]=True
    src["default_dataset"]="live"
    src["saved"]["records"].extend(row("2026-12-03","00:02:00",i,"Job "+str(i),"https://example.org/"+str(i))
                                    for i in range(501,2001))
    for item in src["saved"]["records"][-2:]:
        item["fields"].update(company="Example",location="India",skills="Python, SQL",seniority="Senior",job_type="Full-time")
    src["saved"]["records"][-3]["fields"].update(seniority="Junior",job_type="Contract")
    src["saved"]["records"][-2]["fields"]["discovered_on"]="2026-12-03 00:01:00"
    cfg["application"]["name"]="New snapshot"
    cfg["copy"]["layout"]="details"
    src["partial"]=True
    src["live"]["records"].append(row("2026-12-03","00:01:00",500,"New job","https://example.org/new"))
    write_json(base/"build/records.json",src)
    publish(Path("frontend"),base/"build",root/"next",now=publication_time,config=cfg,runtime={"consecutive_failures":0})
    cfg["source"]["adapter"]="direct_jobs"
    cfg["extraction"]["fields"]["discovered_on"]="discovered_on"
    src["saved"]["records"]=[]
    src["live"]["records"]=[row("2026-12-05","00:00:00",n,"Older "+str(n),"https://example.org/"+str(n)) for n in (1,2,3,4)]
    for record in src["live"]["records"]:
        record["fields"]["discovered_on"]="2026-11-30 00:00:00"
    src["live"]["records"][3]["fixed_discovery"]=True
    publish(Path("frontend"),destination=root/"fixed",source=src,now=publication_time+172800,
            config=cfg,runtime={"consecutive_failures":0})
    from src.retention import expiry
    cfg["scraping"]["last_job_days"]=4
    src["live"]["records"]=[row("2026-12-0"+str(n),"00:00:00",1,"Calendar "+str(n),"https://example.org/"+str(n)) for n in range(2,6)]
    for record in src["live"]["records"]:
        record["expires_at"]=expiry(record["first_scraped_at"],4)
        record["fields"]["discovered_on"]="2026-11-30 00:00:00"
    publish(Path("frontend"),destination=root/"calendar",source=src,now=publication_time+172800,
            config=cfg,runtime={"consecutive_failures":0})
    # A correctly hashed but unusable empty snapshot must not replace the working dashboard.
    from hashlib import sha256
    from src.search_status import url_id
    data=root/"next"/"data"
    status=json.loads((data/"status.json").read_text())
    key=url_id("https://remotive.com/remote-jobs?location=India&lang=en&skills=sql")
    status["search_checks"]={key:dict(state="working",at=1796200000,hits=35,valid=30,invalid=0)}
    raw=json.dumps(status).encode()
    (data/"status.json").write_bytes(raw)
    index=json.loads((data/"dates.json").read_text())
    index["hashes"]["status"]=sha256(raw).hexdigest()
    for date in ("2026-12-02","2026-12-03"):
        path=data/(date+".json")
        page=json.loads(path.read_text())
        for record in page["records"]:
            if record["dataset"]=="live" and record["serial_number"] in (1,500):
                record["origins"]=[key]
        raw=json.dumps(page,separators=(",",":")).encode()
        path.write_bytes(raw)
        index["hashes"][date]=sha256(raw).hexdigest()
    (data/"dates.json").write_text(json.dumps(index))
    broken=root/"broken"/"data"
    broken.mkdir(parents=True)
    index=dict(schema_version=1,snapshot="a"*64,counts={},dates=[],hashes={})
    for name in ("public_config","status"):
        part=json.loads((root/"data"/(name+".json")).read_text())
        part["snapshot"]=index["snapshot"]
        if name=="public_config":
            del part["display"]
        payload=json.dumps(part).encode()
        (broken/(name+".json")).write_bytes(payload)
        index["hashes"][name]=sha256(payload).hexdigest()
    (broken/"dates.json").write_text(json.dumps(index))
    bundle, = root.glob("app.*.js")
    html=(root/"index.html").read_text().replace(f'<script type="module" src="./{bundle.name}"></script>', '')
    test="""
    const get=id=>document.getElementById(id), days=()=>[...get('days').children].map(b=>b.dataset.date);
    const check=(b,msg)=>{if(!b)throw Error(msg)};
    function checkLinks(){
      const links=[...document.querySelectorAll('a[href]')];
      check(links.length>0 && links.every(a=>a.target==='_blank' && a.relList.contains('noopener') &&
        a.relList.contains('noreferrer')),'every link opens separately without opener or referrer');
    }
    function counts(expected,total,range){
      const buttons=[...get('days').children];
      check([...get('rows').rows].every((row,i)=>row.dataset.serial===String(i+1) &&
        row.cells[0].textContent===String(i+1)), 'consecutive visible S.No. for '+range);
      check(buttons.length===Object.keys(expected).length && buttons.every(b=>
        b.textContent.endsWith(' ('+expected[b.dataset.date]+')')), 'date navigation counts');
      check(get('total').textContent===String(total) && get('range').textContent===range &&
        get('rows').children.length===total, 'selected count, range and table disagree');
    }
    const pause=ms=>new Promise(r=>setTimeout(r,ms));
    let now=Date.parse('2026-12-03T00:10:00+05:30'), stage=sessionStorage.directChecked?'old':'new';
    Date.now=()=>now;
    const native=window.fetch.bind(window);
    const account='test-owner-credential';
    let apiChecks=0,dataReads=0,dispatches=0,badRequest=false;
    const original='https://remotive.com/remote-jobs?location=India&lang=en&skills=sql';
    const extra='https://remotive.com/remote-jobs?location=India&experience=entry-level%2Cintern&industry=Cybersecurity', edited='https://remotive.com/remote/jobs/software-development/software-engineer-1-6855025';
    let urls=[original],writes=0,rev=1,jobPolls=0;
    let scraping={enabled:true,interval_minutes:180,eligibility_minutes:30,maximum_automatic_per_day:4};
    let indexRequests=0,unchangedDownloads=0,repairDownloads=0;
    window.fetch=async(url,args)=>{
      if(typeof url==='string' && url.startsWith('https://api.github.com/')){
        const owner=args.headers.Authorization==='Bearer '+account;
        if(args.redirect!=='error'||args.credentials!=='omit')badRequest=true;
        if(url==='https://api.github.com/user'){
          apiChecks++;
          if(args.headers.Authorization==='Bearer invalid')return {ok:false,status:401};
          return {ok:true,json:async()=>({login:owner?'DNG0101':'Other',id:owner?98210183:1})};
        }
        if(url.includes('/actions/runs?'))return {ok:true,json:async()=>({workflow_runs:[
          {name:'Test failure',id:88,run_number:12,created_at:'2026-12-01T00:00:00Z',conclusion:'failure'}]})};
        if(url.endsWith('/actions/runs/777/jobs')){
          const done=++jobPolls>1;
          return {ok:true,json:async()=>({jobs:[{status:done?'completed':'in_progress',conclusion:done?'success':null,
            steps:[{status:'completed'},{name:'Record deployment result',status:done?'completed':'in_progress',conclusion:done?'success':null}]}]})};
        }
        if(url==='https://api.github.com/repos/DNG0101/jobs-india-latest/contents/config.json?ref=main'){
          if(args.headers.Authorization || args.method!=='GET')badRequest=true;
          return {ok:true,json:async()=>({sha:String(rev).repeat(40),encoding:'base64',content:btoa(JSON.stringify({source:{search_url:urls},scraping}))})};
        }
        if(url==='https://api.github.com/repos/DNG0101/jobs-india-latest/actions/workflows/search-urls.yml/dispatches'){
          const {ref,inputs}=JSON.parse(args.body);
          if(!owner || ref!=='main' || args.method!=='POST' || inputs.revision!==String(rev).repeat(40))badRequest=true;
          if(inputs.operation==='settings'){scraping=JSON.parse(inputs.settings);rev++;return {ok:true,status:204};}
          if(inputs.operation==='delete')urls.splice(Number(inputs.position),1);
          else urls[Number(inputs.position)]=inputs.url;
          rev++;writes++;return {ok:true,status:204};
        }
        dispatches++;
        if(!owner || url!=='https://api.github.com/repos/DNG0101/jobs-india-latest/actions/workflows/timer.yml/dispatches'
          || args.method!=='POST' || args.body!==JSON.stringify({ref:'main',inputs:{mode:'immediate'}}))badRequest=true;
        return {ok:true,status:200,json:async()=>({workflow_run_id:777})};
      }
      if(typeof url==='string' && url.startsWith('./data/')){
        dataReads++;
        if(url.includes('2026-12-01.json'))unchangedDownloads++;
        if(url.includes('2026-12-02.json'))repairDownloads++;
        if(args?.headers?.Authorization)badRequest=true;
        if(stage==='offline') throw Error('offline');
        if(stage==='slow' && url.includes('dates.json')){
          indexRequests++;
          await pause(2200);
        }
      }
      if(typeof url==='string' && url.startsWith('./data/') && stage!=='old'){
        if(stage==='broken')return native('./broken/'+url.slice(2),args);
        if(stage==='calendar')return native('./calendar/'+url.slice(2),args);
        if(stage==='fixed')return native('./fixed/'+url.slice(2),args);
        if(stage==='mixed' && url.includes('2026-12-03.json'))return native(url,args);
        return native('./next/'+url.slice(2),args);
      }
      return native(url,args);
    };
    try{
      const fits=id=>{
        const box=get(id);
        check(box.clientWidth>0 && box.scrollWidth<=box.clientWidth+2,id+' overflow at '+innerWidth);
      };
      fits('login');
      check(get('dashboard').hidden,'dashboard hidden before verification');
      await import('./app.js');
      if(!sessionStorage.directChecked){
        check(!dataReads && !apiChecks,'no initial data fetch');
        for(const token of ['invalid','other-account']){
          get('pat').value=token;
          get('submitPat').click();await pause(50);
          check(get('dashboard').hidden && !dataReads && !localStorage.getItem('jobs-india-latest.owner.v1'),'reject token');
        }
        get('pat').value=account;
        get('submitPat').click();
        for(let i=0;i<100 && get('total').textContent!=='1500';i++)await pause(50);
        const vault=localStorage.getItem('jobs-india-latest.owner.v1');
        check(vault && !vault.includes(account) && !get('pat').value,'encrypted local storage');
        const waitFor=async predicate=>{for(let i=0;i<100 && !predicate();i++)await pause(50);check(predicate(),'URL update timed out '+get('urlStatus').textContent)};
        const serialInput=value=>{get('serials').value=value;get('serials').oninput();};
        const todayButton=get('days').firstChild;
        serialInput('1500,1');
        check(get('days').firstChild===todayButton && get('rows').lastChild.dataset.serial==='1500',
              'sparse lookup keeps navigation and reaches virtualized rows');
        serialInput('1, 8,9,8');
        check([...get('rows').rows].map(r=>r.dataset.serial).join(',')==='1,8,9' &&
              get('selection').textContent==='3 selected','specific daily serials');
        serialInput('1,,9');
        check(get('copy').disabled && get('serials').getAttribute('aria-invalid')==='true','reject empty entries');
        get('clearSerials').click();
        check(get('total').textContent==='1500','clear serials');
        get('manageUrls').click();await waitFor(()=>!get('urlEditor').hidden);
        fits('urlPanel');
        check(get('urlPanel').open && get('urlPanel').matches(':modal'),'browser URL modal');
        check(get('urlList').querySelector('a').textContent===original,'read main URLs');checkLinks();
        const submit=value=>{get('urlInput').value=value;get('saveUrl').click()};
        submit(extra+'&lang=');check(!writes && !get('saveUrl').disabled,'reject explicit blank language');
        await waitFor(()=>get('urlList').querySelector('.urlCheck').textContent.includes('30 of 35 eligible'));
        const historyButtons=()=>get('urlList').querySelectorAll('.urlHistory button');
        await waitFor(()=>historyButtons().length===2);
        check(historyButtons()[0].textContent.includes('2026-12-03 · S.No. 1, 3'),'URL history first date');
        historyButtons()[0].click();
        check(!get('urlPanel').open && get('serials').value==='1, 3' && get('total').textContent==='2' &&
              get('rows').lastChild.dataset.serial==='3','URL picks nonconsecutive jobs');
        get('manageUrls').click();await waitFor(()=>!get('saveUrl').disabled && historyButtons().length===2);
        historyButtons()[1].click();
        check(get('days').querySelector('[aria-current]').dataset.date==='2026-12-02' &&
              get('serials').value==='1' && get('rows').textContent.includes('Yesterday'),'URL selects past date');
        get('source').value='saved';get('source').onchange();
        check(!get('serials').value && get('total').textContent==='1500','reset date and dataset');
        get('manageUrls').click();await waitFor(()=>!get('saveUrl').disabled);
        submit('https://example.org/remote-jobs?location=India');
        check(!writes && !get('saveUrl').disabled,'reject unrelated domain');
        submit(extra+'&token=bad');check(!writes && !get('saveUrl').disabled,'reject credentials');
        submit(original);check(!writes && get('urlStatus').textContent.includes('already'),'duplicate URL blocked');
        submit(extra);await waitFor(()=>!get('saveUrl').disabled);
        check(urls.length===2 && urls[1]===extra,'add URL');
        get('urlList').lastChild.querySelector('button').click();
        check(get('urlInput').value===extra,'edit prefilled');
        submit(edited);await waitFor(()=>!get('saveUrl').disabled);
        check(urls[1]===edited,'replace URL');
        await waitFor(()=>get('urlList').lastChild.querySelector('.urlCheck').textContent.includes('Job 6855025 · ○ Not checked'));
        window.confirm=()=>true;
        get('urlList').lastChild.querySelector('button:last-child').click();
        await waitFor(()=>!get('saveUrl').disabled);
        check(urls.length===1 && urls[0]===original && writes===3,'delete URL');
        rev++;submit(extra);await waitFor(()=>!get('saveUrl').disabled);
        check(writes===3 && get('urlStatus').textContent.includes('Reload'),'stale revision blocked');
        get('closeUrls').click();
        check(!get('urlPanel').open,'close browser URLs');
        get('notifications').click();check(get('issueList').textContent.includes('Test failure'),'failed run notification');
        get('closeIssues').click();
        get('openSettings').click();await waitFor(()=>!get('scheduleForm').hidden);
        fits('settings');
        check(!get('discoverTime').checked && get('discoveryDate').hidden && get('discoveredFrom').disabled,'default date off');
        get('discoverTime').click();
        const picker=get('discoveredFrom');
        check(!get('discoveryDate').hidden && picker.required && !picker.checkValidity(),'start date required');
        picker.value='2026-12-04';
        check(!picker.checkValidity() && picker.max==='2026-12-03','IST future date blocked');
        picker.value='2026-11-30';
        check(picker.checkValidity(),'valid start date');
        fits('settings');
        const keep=get('lastJobDays');
        check(keep.value==='' && keep.checkValidity(),'rolling default');
        for(const value of ['0','-1','1.5','31']){
          keep.value=value;check(!keep.checkValidity(),'calendar range '+value);
        }
        keep.value='2';
        check(get('interval').value==='3' && get('daily').value==='4','load schedule');
        get('interval').value='6';get('daily').value='3';get('cadence').value='60';get('automatic').value='false';
        get('saveSchedule').click();await waitFor(()=>!get('saveSchedule').disabled);
        check(scraping.interval_minutes===360 && scraping.maximum_automatic_per_day===3 && !scraping.enabled &&
          scraping.eligibility_minutes===60 && get('settingsStatus').textContent.includes('Saved'),'settings commit confirmed');
        check(scraping.last_job_days===2,'calendar window saved');
        check(scraping.discovered_from==='2026-11-30','start date saved');
        get('closeSettings').click();
        get('openSettings').click();await waitFor(()=>!get('scheduleForm').hidden);
        check(keep.value==='2','calendar window restored');
        keep.value='';
        check(get('discoverTime').checked && picker.value==='2026-11-30','saved date restored');
        get('discoverTime').click();
        check(picker.disabled && get('discoveryDate').hidden,'date disabled');
        get('saveSchedule').click();await waitFor(()=>!get('saveSchedule').disabled);
        check(scraping.last_job_days===null,'rolling mode restored');
        check(scraping.discovered_from===null && picker.disabled,'saved off');
        get('closeSettings').click();
        get('scrape').click();get('scrape').click();await pause(60);
        check(dispatches===1 && !badRequest && get('runStatus').textContent.includes('accepted'),'one immediate workflow');
      }else check(apiChecks===1 && !dispatches && dataReads>0,'revalidate on reload');
      check(!get('dashboard').hidden && get('login').hidden,'unlocked');
      if(!sessionStorage.directChecked){
        check(get('source').value==='saved' && get('total').textContent==='1500','eligible direct jobs open automatically');
        const until=async predicate=>{for(let i=0;i<225 && !predicate();i++)await pause(50);check(predicate(),'progress timeout '+get('runStatus').textContent)};
        await until(()=>get('percent').textContent==='50%');
        check(!get('tracking').hidden && get('scrape').disabled,'visible real progress');
        stage='old';
        await until(()=>get('runStatus').textContent.includes('100%') && get('tracking').hidden);
        check(get('total').textContent==='0','refresh without a user reload');
        check(!get('browse').hidden,'empty date after refresh');
        sessionStorage.directChecked='yes';location.reload();
      }else{
      check(get('empty').textContent==='No jobs available for today yet.' && get('total').textContent==='0','empty today');
      check(!get('visibilityNote').hidden && get('visibilityNote').textContent.startsWith('1 unexpired saved'), 'discovery window explanation');
      check(days()[0]==='2026-12-03','today first');
      check(get('source').value==='saved' && !get('rows').textContent.includes('A line'),'never substitute live records');
      check(get('updateLabel').textContent.includes('direct listing'),'direct timestamp label');
      check(!get('browse').hidden && get('searchLink').href.startsWith('https://remotive.com/remote-jobs?location=India'), 'website search link');
      check(innerWidth<=EXPECTED_WIDTH+32 && document.documentElement.scrollWidth<=innerWidth+2,'responsive viewport width');
      check(!get('dashboard').textContent.includes('టీమ్') && !get('rows').children.length && get('copy').disabled,'empty today has no historical preview');
      get('days').lastChild.click();
      check(get('rows').textContent.includes('<strong>టీమ్</strong>') && !get('rows').querySelector('strong'),'markup stays text');
      check(get('rows').querySelector('a').textContent==='https://example.org/s','selected date link');checkLinks();
      check(get('total').textContent==='1' && get('rows').textContent.includes('Saved'),'yesterday');
      if(!sessionStorage.reloaded){
        // Damage one cached date. Reload must fetch only that date again.
        await new Promise((resolve,reject)=>{
          const request=indexedDB.open('jobs-india-latest.public-dates.v1',1);
          request.onerror=()=>reject(Error('cache not available'));
          request.onsuccess=()=>{
            const db=request.result,tx=db.transaction('dates','readwrite');
            const cursor=tx.objectStore('dates').openCursor();
            cursor.onsuccess=()=>{
              const current=cursor.result;
              if(!current)return reject(Error('missing verified dates'));
              const data=current.value;
              data['2026-12-02']=new Uint8Array([0]).buffer;
              current.update(data);
            };
            tx.oncomplete=()=>{db.close();resolve();};
            tx.onabort=()=>reject(Error('cache write aborted'));
          };
        });
        sessionStorage.reloaded='yes';location.reload();
      }
      else{
        get('source').value='live';get('source').onchange();
        counts({'2026-12-03':2,'2026-12-02':1,'2026-12-01':1},2,'1–2');
        check(days().length===3 && get('rows').children.length===2,'three dates');
        check(get('rows').querySelectorAll('a').length===1,'safe links');checkLinks();
        const layout=()=>{
          const mobile=matchMedia('(max-width:760px)').matches;
          for(const id of ['dashboard','tools','days'])fits(id);
          const td=get('rows').querySelector('td');
          check(getComputedStyle(td).display===(mobile?'grid':'table-cell'),'record layout '+innerWidth);
          if(mobile){
            fits('scroll');
            check([...get('rows').querySelectorAll('td')].every(c=>c.dataset.label),'mobile field labels');
            check(get('copy').offsetHeight>=44 && get('whatsapp').offsetHeight>=44,'touch targets');
          }
        };
        layout();
        if(window.frameElement){
          for(const width of [320,768,1024,390]){
            window.frameElement.style.width=width+'px';
            await pause(60);
            check(Math.abs(innerWidth-width)<=2,'resize to '+width);
            layout();
          }
        }
        let copied;Object.defineProperty(navigator,'clipboard',{value:{writeText:async s=>{copied=s}}});
        const range=(a,b)=>{get('first').value=a;get('last').value=b;get('first').oninput()};
        for(const [a,b] of [['',2],['abc',2],[1.5,2],[-1,2],[0,2],[2,1],[1,3],[3,3]]){
          range(a,b);check(get('copy').disabled && get('whatsapp').disabled,'invalid range '+a+' to '+b);
        }
        range(1,2);await get('copy').onclick();
        check(copied===['1.title: A line,url:https://example.org/a','2.title: B,url:javascript:alert(1)'].join(String.fromCharCode(10)),'exact multiline text');
        const drafts=[];
        document.addEventListener('click',event=>{
          const anchor=event.target.closest('a');
          if(anchor){event.preventDefault();checkLinks();drafts.push(new URL(anchor.href));}
        },true);
        get('whatsapp').click();
        check(get('phoneDialog').open && !drafts.length,'prompt for first phone');
        get('mobile').value='invalid';get('savePhone').click();
        check(get('phoneError').textContent && !drafts.length,'invalid phone');
        get('mobile').value='98765 43210';get('savePhone').click();
        check(!get('phoneDialog').open && drafts.length===1 && drafts[0].origin==='https://wa.me'
          && drafts[0].pathname==='/919876543210' && drafts[0].searchParams.get('text')===copied,'WhatsApp matches Copy');
        check(localStorage.getItem('jobs-india-latest.whatsapp.v1')==='919876543210','remember number');
        get('changeNumber').click();get('mobile').value='+1 202 555 0123';get('savePhone').click();
        check(drafts.length===1,'changing number alone never shares');
        const writer=navigator.clipboard.writeText;
        navigator.clipboard.writeText=async()=>{throw Error('denied')};
        await get('copy').onclick();check(!get('fallback').hidden && get('fallback').value===copied,'manual copy');
        navigator.clipboard.writeText=writer;
        get('first').value=2;get('first').oninput();await get('copy').onclick();
        check(get('selection').textContent==='1 selected' && get('rows').querySelectorAll('.selected').length===1 && copied==='2.title: B,url:javascript:alert(1)','inclusive range');
        get('whatsapp').click();
        check(!get('phoneDialog').open && drafts.length===2 && drafts[1].pathname==='/12025550123'
          && drafts[1].searchParams.get('text')===copied,'reuse changed number with latest range');
        check(repairDownloads===1 && unchangedDownloads===0,'repair corrupted date and reuse verified date after reload');
        stage='mixed';now+=6500;await pause(1700);
        check(get('title').textContent!=='New snapshot' && !get('alert').hidden,'mixed snapshot rejected');
        stage='new';now+=6500;await pause(1700);
        check(unchangedDownloads===0,'unchanged date reused after mixed and valid updates');
        check(get('title').textContent==='New snapshot' && get('alert').hidden,'snapshot recovered');
        counts({'2026-12-03':3,'2026-12-02':1,'2026-12-01':1},3,'1–3');
        get('source').value='saved';get('source').onchange();
        fits('dashboard');
        check(get('scroll').classList.contains('virtual'),'large list stays scrollable');
        check(get('total').textContent==='1500' && get('rows').children.length<100,'bounded virtual rows');
        for(const id of ['seniority','job_type','sort-serial','sort-date']){
          check(get(id).closest('thead')===get('head') && get(id).closest('th').scope==='col','control in column heading '+id);
        }
        get('seniority').click();get('uncheckAll').click();get('applyFilter').click();
        check(!get('scroll').hidden && get('rows').children.length===0 && get('copy').disabled,'empty filter keeps column controls');
        get('seniority').click();get('checkAll').click();get('applyFilter').click();
        check(get('total').textContent==='1500','restore via header');
        for(const [key,value] of [['seniority','Senior'],['job_type','Full-time']]){
          get(key).click();get('uncheckAll').click();
          get('filterSearch').value=value;get('filterSearch').oninput();
          get('checkAll').click();get('applyFilter').click();
          check(get('total').textContent==='2' && get('selection').textContent==='2 selected','filter '+key);
        }
        get('sort-date').click();
        check(get('sort-date').parentElement.getAttribute('aria-sort')==='descending' && get('rows').firstChild.dataset.serial==='1','newest first');
        get('sort-date').click();
        check(get('rows').firstChild.dataset.serial==='2','discovery ascending');
        range(1,1);await get('copy').onclick();
        check(copied.startsWith('Job 1'+String.fromCharCode(10)+'Title: Job 1999') && !copied.includes('Job 2000'),'filtered date sort range');
        get('sort-serial').click();
        check(get('sort-serial').parentElement.getAttribute('aria-sort')==='ascending' && get('rows').firstChild.dataset.serial==='1','serial ascending');checkLinks();
        get('sort-serial').click();
        check(get('rows').firstChild.dataset.serial==='2','serial descending');
        get('days').lastChild.click();
        check(get('total').textContent==='1' && get('filters').hidden,'new date resets filters');
        get('days').firstChild.click();
        check(get('rows').firstChild.dataset.serial==='1' && get('first').value==='1' &&
          get('last').value==='1500' && get('sort-serial').parentElement.getAttribute('aria-sort')==='ascending','date restores serial order and range');
        get('clearFilters').click();check(get('total').textContent==='1500','reset filter');
        range(1499,1500);await get('copy').onclick();
        const expected=[1999,2000].map(n=>['Job '+(n-500),'Title: Job '+n,'Company: Example','Location: India',
          'Skills: Python, SQL','Seniority: Senior','Job Type: Full-time','URL: https://example.org/'+n].join('\\n')).join('\\n\\n');
        get('whatsapp').click();
        check(drafts[2].searchParams.get('text')===copied,'multiline offscreen WhatsApp draft');
        get('changeNumber').click();get('forgetPhone').click();get('whatsapp').click();
        check(get('phoneDialog').open && !get('mobile').value && drafts.length===3,'forget phone');
        get('closePhone').click();
        check(copied===expected,'offscreen job blocks without dates '+copied);
        navigator.clipboard.writeText=async()=>{throw Error('denied')};
        await get('copy').onclick();
        check(get('fallback').value===expected,'manual copy matches details');
        navigator.clipboard.writeText=writer;
        get('scroll').scrollTop=get('scroll').scrollHeight;await pause(150);
        check(get('rows').querySelector('[data-serial="1500"]'),'virtual scroll to last record');checkLinks();
        get('source').value='live';get('source').onchange();
        check(get('pub').textContent.includes('Partial source update'),'partial snapshot counted');
        get('days').lastChild.click();
        now=Date.parse('2026-12-03T23:59:00+05:30');await pause(2350);
        check(!days().includes('2026-12-01') && get('days').firstChild.getAttribute('aria-current')==='date','expired date removed');
        get('days').lastChild.click();now=Date.parse('2026-12-04T00:00:00+05:30');await pause(1400);
        check(days()[0]==='2026-12-04' && get('days').firstChild.getAttribute('aria-current')==='date' &&
              get('total').textContent==='0' && get('copy').disabled,'midnight generated empty today');
        check(!get('dashboard').querySelector('tbody tr[data-serial]') && get('whatsapp').disabled,'no cross-date jobs at midnight');
        counts({'2026-12-04':0,'2026-12-03':3,'2026-12-02':1},0,'—');
        stage='slow';now+=6500;await pause(3300);
        check(indexRequests===1,'overlapping refresh suppressed');
        stage='offline';now=Date.parse('2026-12-05T00:00:00+05:30');
        document.dispatchEvent(new Event('visibilitychange'));await pause(1400);
        check(!get('alert').hidden,'offline stale snapshot retained');
        get('days').lastChild.click();
        counts({'2026-12-05':0,'2026-12-03':2},2,'1–2');
        range(2,2);
        stage='broken';now+=6500;
        document.dispatchEvent(new Event('visibilitychange'));await pause(1600);
        check(!get('alert').hidden,'invalid metadata reported');
        // Serial 3 expired at 00:00:01. The retained snapshot must still age offline.
        counts({'2026-12-05':0,'2026-12-03':1},1,'1–1');
        check(get('first').value==='1' && get('last').value==='1','range follows remaining job after expiry');
        await get('copy').onclick();
        check(copied.startsWith('Job 1'+String.fromCharCode(10)+'Title: New job'),'surviving job copied with updated number');
        stage='fixed';now+=6500;
        document.dispatchEvent(new Event('visibilitychange'));await pause(1600);
        counts({'2026-12-05':1},1,'1–1');
        check(get('rows').textContent.includes('Older 4') && !get('copy').disabled,'fixed date overrides rolling age only for new matches');
        stage='calendar';now+=6500;
        document.dispatchEvent(new Event('visibilitychange'));await pause(1600);
        counts({'2026-12-05':1,'2026-12-04':1,'2026-12-03':1,'2026-12-02':1},1,'1–1');
        get('days').lastChild.click();
        check(get('rows').textContent.includes('Calendar 2'),'older scrape date available');
        stage='offline';now=Date.parse('2026-12-06T00:00:00+05:30');
        document.dispatchEvent(new Event('visibilitychange'));await pause(1400);
        counts({'2026-12-06':0,'2026-12-05':1,'2026-12-04':1,'2026-12-03':1},0,'—');
        check(get('copy').disabled,'expired calendar records excluded offline');
        await native('/passed',{method:'POST'});
      }
      }
    }catch(error){await native('/failed',{method:'POST',body:String(error)});}
    """
    test=test.replace("INDUSTRY_LINK",json.dumps(Path("tests/fixtures/industry-url.txt").read_text().strip()))
    (root/"check.js").write_text(test.replace("./app.js","./"+bundle.name).replace("EXPECTED_WIDTH",os.getenv("BROWSER_WIDTH","1280")))
    (root/"index.html").write_text(html.replace("</body>",'<script type="module" src="./check.js"></script></body>'))
    if "BROWSER_WIDTH" in os.environ:
        width=int(os.environ["BROWSER_WIDTH"])
        (root/"index.html").rename(root/"test-page.html")
        (root/"index.html").write_text(f'<iframe title="Mobile dashboard" src="./test-page.html" style="border:0;width:{width}px;height:800px"></iframe>')
    passed = threading.Event()

    failures=[]

    class ResultHandler(SimpleHTTPRequestHandler):
        def do_POST(self):
            if self.path=="/failed":
                failures.append(self.rfile.read(int(self.headers["content-length"])).decode())
            elif self.path != "/passed":
                self.send_error(404)
                return
            passed.set()
            self.send_response(204)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(ResultHandler, directory=str(root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as profile:
        browser = subprocess.Popen(["firefox", "--headless","--width",os.getenv("BROWSER_WIDTH","1280"),"--height","800", "--no-remote", "--profile", profile,
            f"http://127.0.0.1:{server.server_port}/"], env={**os.environ, "MOZ_HEADLESS": "1"})
        try:
            if not passed.wait(90) or failures:
                raise AssertionError(str(failures) or "Firefox test timed out")
        finally:
            browser.terminate()
            try:
                browser.wait(timeout=5)
            except subprocess.TimeoutExpired:
                browser.kill()
                browser.wait()
            server.shutdown()
