"""Apply a single owner-requested URL change against a known Git blob."""
import json
import os
import subprocess
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from .config import unique, validate
from .remotive import SEARCH_API, search_entry


def change(raw, revision, inputs):
    if inputs.get("revision") != revision:
        raise ValueError("Configuration changed. Reload the browser URLs before editing.")
    config = json.loads(raw, object_pairs_hook=unique)
    if inputs.get("operation") == "settings":
        changes=json.loads(inputs["settings"],object_pairs_hook=unique)
        required={"enabled","interval_minutes","eligibility_minutes","maximum_automatic_per_day"}
        if not isinstance(changes,dict) or set(changes) not in (required,required|{"discovered_from"}):
            raise ValueError("Expected schedule fields and optional discovered_from.")
        config["scraping"].update(changes)
        result=json.dumps(config, ensure_ascii=False, indent=2, allow_nan=False)+"\n"
        validate(config)
        return result
    source = config["source"]
    if source["api_url"] != SEARCH_API or source["request_body"] is not None:
        raise ValueError("This editor requires the URL-driven Remotive search.")
    current = source["search_url"]
    urls = list(current) if isinstance(current, list) else [current]
    action = inputs["operation"]
    position = inputs["position"]
    if not isinstance(position, str) or not position.isascii() or not position.isdecimal() or len(position)>9:
        raise ValueError("Invalid search position.")
    index = int(position)
    if action == "delete" and index < len(urls) and len(urls)>1:
        urls.pop(index)
    elif (action == "add" and index == len(urls)) or (action == "edit" and index < len(urls)):
        url = inputs["url"].strip()
        if (not url.startswith("https://remotive.com/remote-jobs?") or "#" in url
                or any(c.isspace() or c == chr(92) for c in url)
                or any(k not in {"location","skills","lang","skillsOperator"} or not v.strip()
                       for k,v in parse_qsl(urlsplit(url).query, keep_blank_values=True))):
            raise ValueError("Use a public Remotive search with location, lang and skills.")
        entry = search_entry(url)
        if any(search_entry(old) == entry for i,old in enumerate(urls) if i != index):
            raise ValueError("This search already exists.")
        urls[index:index+1] = [url]
    else:
        raise ValueError("Invalid operation or removal of the last search.")
    if urls == current:
        raise ValueError("No change to save.")
    source["search_url"] = urls
    result = json.dumps(config, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    validate(config)
    return result


if __name__ == "__main__":
    inputs = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())["inputs"]
    path = Path("config.json")
    revision = subprocess.check_output(["git","hash-object","config.json"], text=True).strip()
    path.write_text(change(path.read_text(), revision, inputs))
