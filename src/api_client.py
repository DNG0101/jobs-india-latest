import os
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

LIMIT = 64 * 1024 * 1024


class SingleRequest(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def allow_request(state, url, now):
    host = urlsplit(url).hostname
    if host not in {"www.remotive.com", "remotive.com"}:
        return True
    attempts = state.setdefault("remotive_attempts", [])
    attempts[:] = [stamp for stamp in attempts if now - stamp < 86400]
    if len(attempts) >= 4 or (attempts and now - attempts[-1] < 60):
        return False
    attempts.append(now)
    return True


def download(url):
    if urlsplit(url).scheme != "https":
        raise ValueError("Configure an HTTPS source")
    headers = {"Accept": "application/json", "User-Agent":
               "jobs-india-latest/1.0 (+https://github.com/DNG0101/jobs-india-latest; GitHub Actions)"}
    if os.getenv("SOURCE_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["SOURCE_TOKEN"]
    with build_opener(SingleRequest()).open(Request(url, headers=headers), timeout=45) as res:
        if res.headers.get("cf-mitigated") == "challenge":
            raise ValueError("Source requires verification")
        body = res.read(LIMIT + 1)
        if len(body) > LIMIT:
            raise ValueError("Response exceeds the 64 MiB limit")
        if res.headers.get("Content-Length") and int(res.headers["Content-Length"]) != len(body):
            raise ValueError("Incomplete response")
        return body


def fetch_configured(source, limits):
    import json
    import signal
    import tempfile
    import time
    from urllib.parse import urlencode
    url=source["api_url"]
    if source["query_parameters"]:
        url+=("&" if "?" in url else "?")+urlencode(source["query_parameters"])
    headers={**source["headers"],"Accept-Encoding":"identity","User-Agent":"jobs-india-latest/1.0"}
    if source["authentication_secret_name"]:
        token=os.environ.get("SOURCE_TOKEN")
        if not token:
            raise ValueError("Configured secret unavailable")
        headers["Authorization"]="Bearer "+token
    body=None
    if source["request_body"] is not None:
        body=json.dumps(source["request_body"]).encode()
        headers.setdefault("Content-Type","application/json")
    limit=min(limits["maximum_response_size_mb"],limits["maximum_decompressed_size_mb"])*1024**2
    req=Request(url,headers=headers,data=body,method=source["method"])
    def alarm(*_):
        raise TimeoutError("Source deadline elapsed")
    old=signal.signal(signal.SIGALRM,alarm)
    deadline=time.monotonic()+limits["overall_request_timeout_seconds"]
    try:
        signal.setitimer(signal.ITIMER_REAL,min(limits["connection_timeout_seconds"],limits["overall_request_timeout_seconds"]))
        with build_opener(SingleRequest()).open(req,timeout=limits["read_timeout_seconds"]) as res, tempfile.TemporaryFile() as spool:
            if res.headers.get("Content-Encoding","identity").lower()!="identity":
                raise ValueError("Encoded response declined")
            size=0
            while True:
                left=deadline-time.monotonic()
                if left<=0:raise TimeoutError("Source deadline elapsed")
                signal.setitimer(signal.ITIMER_REAL,min(left,limits["read_timeout_seconds"]))
                block=res.read(min(65536,limit-size+1))
                if not block:break
                size+=len(block)
                if size>limit:raise ValueError("Response size limit")
                spool.write(block)
            if res.headers.get("Content-Length") and int(res.headers["Content-Length"])!=size:
                raise ValueError("Incomplete response")
            spool.seek(0)
            result=json.load(spool)
            pending=[(result,0)]
            while pending:
                item,depth=pending.pop()
                if isinstance(item,(dict,list)):
                    if depth>=limits["maximum_json_depth"]:raise ValueError("JSON depth limit")
                    pending.extend((v,depth+1) for v in (item.values() if isinstance(item,dict) else item) if isinstance(v,(dict,list)))
            if os.getenv("REMOTIVE_RESPONSE_PATH"):
                from shutil import copyfileobj
                spool.seek(0)
                with open(os.environ["REMOTIVE_RESPONSE_PATH"],"wb") as dest:copyfileobj(spool,dest)
            return result
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
        signal.signal(signal.SIGALRM,old)
