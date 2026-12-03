"""Exercise the actual Pages module in Firefox on the GitHub runner."""
import functools
import os
import json
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    for asset in ("app.js", "style.css", "favicon.svg"):
        shutil.copy(Path("frontend") / asset, root)
    day = datetime.now(timezone.utc).date().isoformat()
    rows = [{"serial": n, "day": day, "expires": int(time.time()) + 300,
             "fields": {"title": title, "2": "second", "10": "first", "discovered_on": day}} for n, title in [(1, "A"), (3, "B")]]
    rows[0]["expires"]-=100
    source = {"name": "Prices", "columns": ["title", "10", "2", "discovered_on"], "records": rows}
    cfg=json.loads(Path("tests/fixtures/remotive-config.json").read_text())
    ui={key:cfg[key] for key in ("application","pagination","display","copy")}
    (root / "records.json").write_text(json.dumps({**ui, "timezone": "UTC", "saved": source, "live": source}))
    (root / "date-window.json").write_text('{"discovered_on":2}')
    test = """<script type="module">
      await import('./app.js');
      const get = id => document.getElementById(id);
      const check = b => { if (!b) throw Error('UI assertion failed'); };
      check(get('list').children.length === 2);
      get('source').value = 'live'; get('source').onchange();
      check(document.querySelector('h1').textContent === 'Prices');
      let copied;
      Object.defineProperty(navigator,'clipboard',{value:{writeText:async s=>{copied=s}}});
      await get('copy').onclick();
      check(copied === '1.title:A,10:first,2:second,discovered_on:DAY\\n3.title:B,10:first,2:second,discovered_on:DAY');
      get('first').value = 3; await get('copy').onclick(); check(copied === '3.title:B,10:first,2:second,discovered_on:DAY');
      Date.now=()=>CUTOFF;
      get('first').value=1;get('last').value=1;
      await get('copy').onclick();
      check(get('feedback').textContent.includes('valid serial range'));
      await new Promise(resolve=>setTimeout(resolve,1500));
      check(get('list').children.length===1 && get('list').children[0].value===3);
      check(get('status').textContent.includes('1 Job total'));
      Date.now=()=>CUTOFF+3*86400000;
      await new Promise(resolve=>setTimeout(resolve,1500));
      check(get('list').children.length===0 && get('copy').disabled);
      check(!Array.from(get('day').options).some(x=>x.value==='DAY'));
      await fetch('/passed', {method:'POST'});
    </script>"""
    (root / "index.html").write_text(Path("frontend/index.html").read_text().replace("</body>", test.replace("DAY",day).replace("CUTOFF",str(rows[0]["expires"]*1000)) + "</body>"))
    passed = threading.Event()

    class ResultHandler(SimpleHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/passed":
                self.send_error(404)
                return
            passed.set()
            self.send_response(204)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(ResultHandler, directory=temp))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as profile:
        browser = subprocess.Popen(["firefox", "--headless", "--no-remote", "--profile", profile,
            f"http://127.0.0.1:{server.server_port}/"], env={**os.environ, "MOZ_HEADLESS": "1"})
        try:
            if not passed.wait(45):
                raise AssertionError("Date, dataset, serial range or clipboard check failed in Firefox")
        finally:
            browser.terminate()
            try:
                browser.wait(timeout=5)
            except subprocess.TimeoutExpired:
                browser.kill()
                browser.wait()
            server.shutdown()
