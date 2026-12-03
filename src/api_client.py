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
