"""Identity evidence. Only the hashes leave this module."""
from .errors import RecordValidationError
import hashlib
import json
import re
from urllib.parse import unquote_plus, urlsplit, urlunsplit

TRACKING = {"utm_source","utm_medium","utm_campaign","utm_term","utm_content","utm_id",
            "gclid","fbclid","msclkid"}


def digest(value):
    encoded=json.dumps(value,sort_keys=True,ensure_ascii=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def canonical_url(value):
    if not isinstance(value,str):
        return None
    try:
        u=urlsplit(value.strip())
        host=u.hostname
        port=u.port
        if u.scheme not in ("http","https") or not host or u.username or u.password:
            return None
        authority="["+host+"]" if ":" in host else host
        if port is not None and (u.scheme,port) not in (("http",80),("https",443)):
            authority+=f":{port}"
        keep=[]
        for item in u.query.split("&"):
            name,_,val=item.partition("=")
            name=unquote_plus(name).casefold()
            if name in TRACKING or (name=="ref" and unquote_plus(val).casefold()=="remotive.com"):
                continue
            keep.append(item)
        return urlunsplit((u.scheme,authority,u.path or "/","&".join(keep),u.fragment))
    except ValueError:
        return None


def evidence(namespace, identifiers, fields, fingerprint_fields):
    strong={}
    url=legacy=None
    for name,value in identifiers:
        if type(value) not in (str,int) or not str(value).strip():
            continue
        if name=="application_url":
            canonical=canonical_url(value)
            if canonical:
                url=digest(["url",canonical])
                legacy=digest([value])
        else:
            strong[digest([namespace,name])]=digest(["source-id",namespace,name,str(value).strip()])
    values=[]
    for name in fingerprint_fields:
        val=fields.get(name)
        if isinstance(val,str):
            val=re.sub(r"\s+"," ",val.strip()).casefold()
        if val not in (None,"",[],{}):
            values.append((name,val))
    fp=digest(["fields",sorted(values)]) if len(values)>=2 else None
    if not (strong or url or fp):
        raise RecordValidationError.issue("insufficient stable identity evidence")
    return [strong or None,url,fp,legacy]


def listing_key(fields, columns):
    """Match the public listing, independent of private IDs and scrape metadata."""
    visible={name:fields[name] for name in columns if name in fields}
    if "url" in visible:
        visible["url"]=canonical_url(visible["url"]) or visible["url"]
    return digest(visible)
