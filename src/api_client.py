from .errors import ResponseSizeLimitError, SourceAuthenticationError, SourceResponseError
from .watchdog import progress as signal_progress
from .errors import classify
from urllib.error import HTTPError, URLError
from .metrics import emit
from .remotive import SEARCH_API, search_body
import gzip
import re
import http.client
import time
import zlib
from contextlib import ExitStack
from email.utils import parsedate_to_datetime
import os
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class SingleRequest(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


# Last Unix second that can be rendered in IST (9999-12-31 23:59:59).
MAX_IST_TIMESTAMP = 253402280999


def retry_at(header, now):
    if not isinstance(header,str) or not header:
        return 0
    value=header.strip()
    try:
        if value.isascii() and value.isdigit():
            # Unsupported deltas must not poison the durable scheduler clock.
            digits=value.lstrip("0") or "0"
            if len(digits)>12:
                return 0
            deadline=now+int(digits)
            return deadline if deadline<=MAX_IST_TIMESTAMP else 0
        deadline=int(parsedate_to_datetime(value).timestamp())
        return deadline if 0<=deadline<=MAX_IST_TIMESTAMP else 0
    except (ValueError, TypeError, OverflowError, OSError):
        return 0


def provider_deadline(state, url, *, manual=False, maximum=4):
    """Earliest permitted attempt, independent of the configured interval."""
    if urlsplit(url).hostname not in {"www.remotive.com", "remotive.com"}:
        return 0
    attempts = state.get("remotive_attempts", [])
    if not attempts:
        return 0
    # Four per day is guidance for automation. Every attempt, including
    # an explicit public-feed refresh, must still respect short-term pacing.
    if manual and url in ("https://remotive.com/api/remote-jobs", SEARCH_API):
        return attempts[-1] + 60
    daily = attempts[-maximum] + 86400 if len(attempts) >= maximum else 0
    return max(daily, attempts[-1] + 60)


def allow_request(state, url, now, *, manual=False, maximum=4):
    if now < provider_deadline(state, url, manual=manual, maximum=maximum):
        return False
    if urlsplit(url).hostname in {"www.remotive.com", "remotive.com"}:
        attempts = state.setdefault("remotive_attempts", [])
        attempts[:] = [stamp for stamp in attempts if now - stamp < 86400]
        attempts.append(now)
        # Retain enough history for a later change to the direct search limit.
        keep = 48 if url == SEARCH_API else 4
        del attempts[:-keep]
    return True


def fetch_configured(source, limits, decode):
    import json
    import signal
    import tempfile
    import time
    from urllib.parse import urlencode
    url=source["api_url"]
    if url==SEARCH_API:
        source=dict(source,request_body=search_body(source["search_url"]))
    if source["query_parameters"]:
        url+=("&" if "?" in url else "?")+urlencode(source["query_parameters"])
    headers={**source["headers"],"Accept-Encoding":"gzip, identity","User-Agent":"jobs-india-latest/1.0"}
    conditional=source.get("_conditional")
    if conditional and conditional.get("previous"):
        headers["If-None-Match"]=conditional["previous"]
    if source["authentication_secret_name"]:
        token=os.environ.get("SOURCE_TOKEN")
        if not token or not re.fullmatch(r"[!-~]+",token):
            raise SourceAuthenticationError("Configured secret unavailable")
        headers["Authorization"]="Bearer "+token
    body=None
    if source["request_body"] is not None:
        body=json.dumps(source["request_body"],separators=(",",":"),allow_nan=False).encode()
        headers.setdefault("Content-Type","application/json")
    limit=limits["maximum_response_size_mb"]*1024**2
    decoded_limit=limits["maximum_decompressed_size_mb"]*1024**2
    req=Request(url,headers=headers,data=body,method=source["method"])
    def alarm(*_):
        raise TimeoutError("Source deadline elapsed")
    old=signal.signal(signal.SIGALRM,alarm)
    started=time.monotonic()
    deadline=started+limits["overall_request_timeout_seconds"]
    try:
        signal.setitimer(signal.ITIMER_REAL,min(limits["connection_timeout_seconds"],limits["overall_request_timeout_seconds"]))
        emit(requests=1)
        with build_opener(SingleRequest()).open(req,timeout=limits["read_timeout_seconds"]) as res, tempfile.TemporaryFile() as spool:
            emit(http=res.status)
            mime=res.headers.get_content_type().lower()
            if mime!="application/json" and not (mime.startswith("application/") and mime.endswith("+json")):
                raise SourceResponseError.issue("Content-Type must be application/json or application/*+json")
            length=res.headers.get("Content-Length")
            if length is not None and (not length.isascii() or not length.isdigit()):
                raise SourceResponseError.issue("Content-Length must be a nonnegative decimal integer")
            if length is not None:
                if len(res.headers.get_all("Content-Length"))!=1 or res.headers.get("Transfer-Encoding") is not None:
                    raise SourceResponseError.issue("Ambiguous response length")
                length=length.lstrip("0") or "0"
            if length and (len(length)>len(str(limit)) or int(length)>limit):
                raise ResponseSizeLimitError.issue("Declared Content-Length exceeds the configured byte limit")
            encoding=res.headers.get("Content-Encoding","identity").lower()
            if res.status not in (200,201):
                raise SourceResponseError.issue("Expected a complete successful JSON response")
            if encoding not in ("identity","gzip"):
                raise SourceResponseError("Encoded response declined")
            size=0
            while True:
                left=deadline-time.monotonic()
                if left<=0:raise TimeoutError("Source deadline elapsed")
                signal.setitimer(signal.ITIMER_REAL,min(left,limits["read_timeout_seconds"]))
                block=res.read(min(65536,limit-size+1))
                if not block:break
                size+=len(block)
                if size>limit:raise ResponseSizeLimitError("Response size limit")
                signal_progress()
                if encoding=="identity" and size>decoded_limit:
                    raise ResponseSizeLimitError()
                spool.write(block)
            if length is not None and int(length)!=size:
                raise SourceResponseError("Incomplete response")
            emit(response_bytes=size,download=time.monotonic()-started)
            spool.seek(0)
            with ExitStack() as resources:
                decoded=spool
                if encoding=="gzip":
                    decoded=resources.enter_context(tempfile.TemporaryFile())
                    reader=resources.enter_context(gzip.GzipFile(fileobj=spool))
                    left=deadline-time.monotonic()
                    if left<=0:
                        raise TimeoutError()
                    signal.setitimer(signal.ITIMER_REAL,left)
                    while block:=reader.read(min(65536,decoded_limit-decoded.tell()+1)):
                        if decoded.tell()+len(block)>decoded_limit:
                            raise ResponseSizeLimitError()
                        decoded.write(block)
                        signal_progress()
                    decoded.seek(0)
                signal.setitimer(signal.ITIMER_REAL,0)
                result=decode(decoded)
                tag=res.headers.get("ETag","")
                if conditional is not None and re.fullmatch(r'(?:W/)?"[A-Fa-f0-9-]{4,128}"',tag):
                    conditional["received"]=tag
                return result
    except (HTTPError, URLError, TimeoutError, ConnectionError) as exc:
        error=classify(exc, SourceResponseError)
        if isinstance(exc,HTTPError):
            try:
                emit(http=exc.code,download=time.monotonic()-started)
                if exc.code==304 and conditional is not None and "If-None-Match" in headers:
                    emit(response_bytes=0,total=0,valid=0,invalid=0)
                    conditional["received"]=headers["If-None-Match"]
                    return 0
                error.retry_at=retry_at((exc.headers or {}).get("Retry-After"),int(time.time()))
            finally:
                exc.close()
        raise error from None
    except (gzip.BadGzipFile, zlib.error, EOFError, http.client.HTTPException):
        raise SourceResponseError.issue("Incomplete or malformed source body") from None
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
        signal.signal(signal.SIGALRM,old)
