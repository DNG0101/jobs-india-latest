"""Exercise the actual Pages module in Chrome on the GitHub runner."""
import functools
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
    shutil.copy("site/app.js", root)
    day = datetime.now(timezone.utc).date().isoformat()
    rows = [{"serial": n, "day": day, "expires": int(time.time()) + 300,
             "fields": {"title": title, "discovered_on": day}} for n, title in [(1, "A"), (3, "B")]]
    source = {"name": "Prices", "template": "{serial}. {title}", "records": rows}
    (root / "records.json").write_text(json.dumps({"timezone": "UTC", "saved": source, "live": source}))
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
      check(copied === '1. A\\n\\n3. B');
      get('first').value = 3; await get('copy').onclick(); check(copied === '3. B');
      document.body.dataset.test = 'passed';
    </script>"""
    (root / "index.html").write_text(Path("site/index.html").read_text().replace("</body>", test + "</body>"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(SimpleHTTPRequestHandler, directory=temp))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        result = subprocess.run(["google-chrome", "--headless", "--disable-gpu", "--no-sandbox",
            "--disable-dev-shm-usage", "--virtual-time-budget=2500", "--dump-dom",
            f"http://127.0.0.1:{server.server_port}/"], capture_output=True, text=True, timeout=30, check=True)
        if 'data-test="passed"' not in result.stdout:
            raise AssertionError("Date, dataset, serial range or clipboard check failed")
    finally:
        server.shutdown()
