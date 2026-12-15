"""Per-search evidence from the one batched response. No URLs or source text in state."""
from hashlib import sha256


from .remotive import search_plan, search_urls, job_id


def url_id(url):
    return sha256(url.encode("utf-8")).hexdigest()


def checks(urls, attempted, groups=None, failure="failed"):
    # Same insertion order and deduplication as the outgoing requests array.
    slots=search_plan(urls)
    positions={url:i for i,(_,members) in enumerate(slots) for url in members}
    results={}
    for url,i in positions.items():
        key=url_id(url)
        row={"at":attempted,"state":failure}
        if groups is not None:
            if len(groups)!=len(slots):
                # An omitted group can move every subsequent result by one.
                row["state"]="unconfirmed"
            elif not groups[i]["ok"]:
                row["state"]="error"
            else:
                g=groups[i]
                identifier=job_id(url)
                if identifier:
                    g=g.get("individual",{}).get(identifier,dict(hits=0,valid=0,invalid=0))
                row.update({k:g[k] for k in ("hits","valid","invalid")})
                row["state"]=("partial" if g["invalid"] else "empty" if not g["hits"]
                              else "filtered" if not g["valid"] else "working")
        results[key]=row
    return results


def public_checks(urls, state):
    """Only allow known codes and integer counts, even on checkpoint restore."""
    stored=state.get("search_checks")
    result={}
    if not isinstance(stored,dict):
        return result
    for url in search_urls(urls):
        key=url_id(url)
        item=stored.get(key)
        if not isinstance(item,dict):
            continue
        when=item.get("at")
        code=item.get("state")
        if type(when) is not int or not 0<when<=253402280999:
            continue
        row={"at":when,"state":code}
        if code in ("working","empty","filtered","partial"):
            counts=[item.get(k) for k in ("hits","valid","invalid")]
            if not all(type(n) is int and 0<=n<=2**31 for n in counts) or sum(counts[1:])>counts[0]:
                continue
            row.update(zip(("hits","valid","invalid"),counts))
        elif code not in ("failed","error","unconfirmed","interrupted","denied","limited","timeout"):
            continue
        result[key]=row
    return result
