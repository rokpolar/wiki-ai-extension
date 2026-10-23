"""Loopback browser QA for two builds and captured public data; no production writes."""

import argparse
import json
import mimetypes
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

parser = argparse.ArgumentParser()
for key in ["before-static", "after-static", "before-data", "after-data"]:
    parser.add_argument("--" + key, type=Path, required=True)
parser.add_argument("--port", type=int, default=8767)
a = parser.parse_args()
roots = {"before": a.before_static.resolve(), "after": a.after_static.resolve()}
data = {
    k: json.loads(p.read_text())
    for k, p in [("before", a.before_data), ("after", a.after_data)]
}
SCRIPT = r"""(()=>{
let started=performance.now(),pending=true,key='',records=[];
const el=document.createElement('output');el.id='qa-metrics';el.hidden=true;
document.addEventListener('DOMContentLoaded',()=>{document.body.append(el);const observer=new MutationObserver(()=>{
 const select=document.querySelector('#group-select-input'),cards=document.querySelectorAll('.grid .card');
 if(!pending||!select||!cards.length||document.querySelector('.spinner'))return;
 const value=select.value; pending=false;
 requestAnimationFrame(()=>requestAnimationFrame(()=>{
  const requests=performance.getEntriesByType('resource').filter(r=>r.name.includes('/api/')&&r.startTime>=started-2);
  records.push({group:value,action:key?'group_change':'initial',api_requests:requests.length,api_body_bytes:requests.reduce((s,r)=>s+r.encodedBodySize,0),api_transfer_bytes:requests.reduce((s,r)=>s+r.transferSize,0),ready_ms:Math.round((performance.now()-started)*100)/100,cards:cards.length});
  key=value;el.textContent=JSON.stringify(records);
 }));
});observer.observe(document.body,{childList:true,subtree:true});});
document.addEventListener('change',e=>{if(e.target.id==='group-select-input'){started=performance.now();pending=true;}},true);
})();"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parts = unquote(urlsplit(self.path).path).strip("/").split("/")
        if parts[0] not in roots:
            self.send_error(404)
            return
        mode, relative = parts[0], "/".join(parts[1:])
        payload, mime = None, "application/json"
        if relative == "api/templates":
            payload = json.dumps(
                {"groups": data[mode]["groups"]}, ensure_ascii=False
            ).encode()
        elif relative.startswith("api/group/"):
            got = data[mode]["indexes"].get(relative.removeprefix("api/group/"))
            if got is not None:
                # Identical 150 ms delay in both builds makes loading states observable.
                time.sleep(0.15)
                payload = json.dumps(got, ensure_ascii=False).encode()
        elif relative == "metrics.js":
            payload, mime = SCRIPT.encode(), "text/javascript"
        elif not relative:
            content = (
                (roots[mode] / "index.html")
                .read_text()
                .replace("{{FILTER_BASE}}", "/" + mode)
            )
            content = content.replace(
                "/filter-extension/static/filter-ui/", f"/{mode}/static/filter-ui/"
            )
            content = content.replace(
                "<head>", '<head><script src="/' + mode + '/metrics.js"></script>'
            )
            payload, mime = content.encode(), "text/html; charset=utf-8"
        elif relative.startswith("static/"):
            file = (roots[mode] / relative.removeprefix("static/")).resolve()
            if file.is_relative_to(roots[mode]) and file.is_file():
                payload = file.read_bytes()
                mime = mimetypes.guess_type(str(file))[0] or "application/octet-stream"
        if payload is None:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


print(f"QA http://127.0.0.1:{a.port}/before/ and /after/", flush=True)
ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()
