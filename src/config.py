"""Load the single user configuration and reject unsafe or ambiguous settings."""
from .errors import ConfigurationError, ConfigurationValidationError
import json
from datetime import date, datetime
import re
from pathlib import Path
from urllib.parse import urlsplit, parse_qsl
from .validation import contains_private_key, credential_key, CREDENTIAL
from zoneinfo import ZoneInfo
from .json_input import parts
from .remotive import SEARCH_API, search_body, search_settings


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConfigurationValidationError.issue("Duplicate JSON member in config.json")
        result[key] = value
    return result


def validate(c):
    schema = json.loads(Path(__file__).with_name("config_schema.json").read_text())
    def check(value, rule, path):
        def fail(expected):
            raise ConfigurationValidationError.issue(f"{path}: {expected}")
        if "const" in rule:
            if type(value) is not type(rule["const"]) or value != rule["const"]:
                fail(f"expected {rule['const']!r}")
            return
        if isinstance(rule.get("type"), str):
            kind = rule["type"]
            valid = {"calendar_days": value is None or (type(value) is int and 1<=value<=30),
                     "positive": type(value) is int and value > 0, "string": isinstance(value,str),
                     "placeholder": value is None or isinstance(value,str),
                     "bool": type(value) is bool, "body": value is None or isinstance(value,(dict,list)),
                     "searches": isinstance(value,str) or (isinstance(value,list) and bool(value)
                                  and all(isinstance(x,str) and x.strip() for x in value)),
                     "strings": isinstance(value,list) and all(isinstance(x,str) for x in value),
                     "mapping": isinstance(value,dict) and all(isinstance(x,str) for x in value.values()),
                     "secret": value is None or isinstance(value,str) and bool(re.fullmatch(r"SOURCE_[A-Z0-9_]+",value))}
            if not valid[kind]:
                fail(f"expected {kind}")
            return
        if not isinstance(value,dict):
            fail("expected object")
        missing=set(rule)-set(value)
        if missing:
            fail("missing required setting "+sorted(missing)[0])
        if set(value)-set(rule):
            fail("contains an unknown setting")
        for key, child in rule.items():
            check(value[key], child, path+"."+key)
    if isinstance(c,dict) and isinstance(c.get("copy"),dict):
        c["copy"].setdefault("field_key_value_separators", {})
        c["copy"].setdefault("layout", "compact")
        if c["copy"]["layout"] not in ("details", "compact"):
            raise ConfigurationValidationError.issue("copy.layout must be details or compact")
    if isinstance(c,dict) and isinstance(c.get("optimization"),dict):
        c["optimization"].setdefault("minimum_free_disk_mb",128)
    if isinstance(c,dict) and isinstance(c.get("deduplication"),dict):
        c["deduplication"].setdefault("allow_expired_jobs_to_reappear",False)
    if isinstance(c,dict) and isinstance(c.get("scraping"),dict):
        c["scraping"].setdefault("eligibility_minutes",30)
        c["scraping"].setdefault("maximum_automatic_per_day",4)
        c["scraping"].setdefault("discovered_from",None)
        c["scraping"].setdefault("last_job_days",None)
    check(c,schema,"config")
    schedule=c["scraping"]
    start=schedule["discovered_from"]
    if start is not None:
        if c["source"]["adapter"]!="direct_jobs":
            raise ConfigurationValidationError.issue("scraping.discovered_from requires the direct_jobs adapter")
        try:
            parsed=date.fromisoformat(start)
            if parsed.isoformat()!=start or parsed>datetime.now(ZoneInfo("Asia/Kolkata")).date():
                raise ValueError()
        except ValueError:
            raise ConfigurationValidationError.issue("scraping.discovered_from needs a valid YYYY-MM-DD date through today in IST") from None
    if schedule["eligibility_minutes"]%30 or schedule["eligibility_minutes"]>1440:
        raise ConfigurationValidationError.issue("Eligibility checks require 30–1440 minutes in steps of 30")
    if schedule["maximum_automatic_per_day"] > (48 if c["source"]["api_url"]==SEARCH_API else 4):
        raise ConfigurationValidationError.issue("Daily limit exceeds supported maximum")
    if any(not re.fullmatch(r":[ ]{0,8}", sep) for sep in c["copy"]["field_key_value_separators"].values()):
        raise ConfigurationValidationError.issue("Per-field separators must be a colon with optional spaces")
    s,e,d=c["source"],c["extraction"],c["deduplication"]
    if e["record_structure"] not in ("auto","array","object","map"):
        raise ConfigurationValidationError.issue("Invalid record_structure")
    for path in [e["records_path"], *e["fields"].values(), *e["identity_fields"].values()]:
        if path and not path.startswith("/") and any(not segment for segment in path.split(".")):
            raise ConfigurationValidationError.issue("extraction: empty segment in dotted path")
        try:
            parts(path)
        except ValueError:
            raise ConfigurationValidationError.issue("extraction: invalid JSON Pointer escape") from None
    url=s["api_url"]
    try:
        u=urlsplit(url)
        port=u.port
    except ValueError:
        raise ConfigurationValidationError.issue("source.api_url: invalid hostname or port") from None
    if url and (not url.isascii() or re.search(r"[\x00-\x20\x7f\\]",url) or port==0 or "@" in u.netloc):
        raise ConfigurationValidationError.issue("source.api_url: invalid characters, credentials or port")
    if (s["api_url"] or c["scraping"]["enabled"]) and (u.scheme!="https" or not u.hostname or u.username or u.password or u.fragment):
        raise ConfigurationValidationError.issue("A configured source needs a credential-free HTTPS URL")
    if s["method"] not in ("GET","POST") or (s["method"]=="GET" and s["request_body"] is not None):
        raise ConfigurationValidationError.issue("Invalid source method/body combination")
    if (contains_private_key(s["query_parameters"]) or contains_private_key(s["request_body"])
            or any(credential_key(key) for key,_ in parse_qsl(u.query,keep_blank_values=True))
            or CREDENTIAL.search(json.dumps(s).encode())):
        raise ConfigurationValidationError.issue("Use source.authentication_secret_name for credentials")
    if any(k.lower() not in {"accept","content-type","accept-language"} or "\r" in v or "\n" in v for k,v in s["headers"].items()):
        raise ConfigurationValidationError.issue("Use only public content negotiation headers")
    if len({k.lower() for k in s["headers"]})!=len(s["headers"]) or any(not re.fullmatch(r"[ -~]+",v) for v in s["headers"].values()):
        raise ConfigurationValidationError.issue("source.headers: use distinct names and printable ASCII values")
    if any(credential_key(k) or any(ord(ch)<32 or ch in "\u2028\u2029" for ch in k)
           for k in e["fields"]):
        raise ConfigurationValidationError.issue("extraction.fields: use public, single-line column names")
    if not all(k.strip() for k in e["fields"]):
        raise ConfigurationValidationError.issue("extraction.fields: empty output column name")
    try:
        json.dumps(s["request_body"],allow_nan=False)
    except (ValueError,RecursionError):
        raise ConfigurationValidationError.issue("source.request_body: expected finite JSON values") from None
    if s["adapter"] not in {"generic","remotive","direct_jobs"} or not s["source_id"]:
        raise ConfigurationValidationError.issue("Invalid adapter or source ID")
    if isinstance(s["search_url"],list) and url!=SEARCH_API:
        if len(s["search_url"])!=1:
            raise ConfigurationValidationError.issue("Multiple search URLs require the Remotive search API")
        s["search_url"]=s["search_url"][0]
    if url == SEARCH_API:
        if s["method"]!="POST" or s["adapter"]!="direct_jobs" or s["query_parameters"]:
            raise ConfigurationValidationError.issue("Search requires direct_jobs, POST and no extra query parameters")
        try:
            expected=search_body(s["search_url"])
        except ValueError as exc:
            raise ConfigurationValidationError.issue(getattr(exc,"safe_detail",None) or "Invalid source.search_url filters") from None
        if s["request_body"] is not None and s["request_body"]!=expected:
            raise ConfigurationValidationError.issue("Leave source.request_body null to derive it from source.search_url")
    if s["adapter"]=="direct_jobs":
        if e["records_path"]!="result.results.*.hits" or e["record_structure"] not in ("auto","array"):
            raise ConfigurationValidationError.issue("direct_jobs requires result.results.*.hits and array records")
        if e["fields"].get("discovered_on")!="discovered_on" or e["fields"].get("url")!="url":
            raise ConfigurationValidationError.issue("direct_jobs requires public discovered_on and url columns")
    if s["adapter"]=="remotive" and s["api_url"]:
        search_settings(s["search_url"])
    if c["scraping"]["interval_minutes"] % 30:
        raise ConfigurationValidationError.issue("interval_minutes must be a positive multiple of 30")
    ZoneInfo(c["application"]["timezone"])
    if not all(c["application"].values()) or not e["fields"] or not set(e["required_fields"]+d["fingerprint_fields"])<=e["fields"].keys():
        raise ConfigurationValidationError.issue("Invalid display or field mapping")
    priority=d["identifier_priority"]
    if not priority or priority[-1]!="fingerprint" or len(set(priority))!=len(priority) or not set(priority[:-1])<=e["identity_fields"].keys() or not d["fingerprint_fields"]:
        raise ConfigurationValidationError.issue("Invalid identity fallback order")
    if set(priority[:-1])!=set(e["identity_fields"]) or ("application_url" in priority and priority[-2]!="application_url"):
        raise ConfigurationValidationError.issue("Use all mapped IDs before application_url and fingerprint")
    if len({e["fields"][k] for k in d["fingerprint_fields"]}) < 2 or len({e["fields"][k] for k in d["fingerprint_fields"]})!=len(d["fingerprint_fields"]):
        raise ConfigurationValidationError.issue("Fingerprinting requires at least two stable public fields")
    limits=c["safety"]
    if not (limits["maximum_response_size_mb"]<=64 and limits["maximum_decompressed_size_mb"]<=64 and limits["maximum_json_depth"]<=128 and max(limits["read_timeout_seconds"],limits["connection_timeout_seconds"])<=limits["overall_request_timeout_seconds"]<=180):
        raise ConfigurationValidationError.issue("Request limits exceed the runner budget")
    if c["pagination"]["date_order"] not in {"ascending","descending"} or c["display"]["row_order"] not in {"serial_ascending","serial_descending"}:
        raise ConfigurationValidationError.issue("Invalid ordering")
    if c["recovery"]["publication_max_retries"]>5 or c["recovery"]["retry_backoff_seconds"]>30:
        raise ConfigurationValidationError.issue("Publication recovery exceeds its budget")
    recovery=c["recovery"]
    if not (5 <= recovery["maximum_stall_seconds"] <= recovery["maximum_processing_seconds"] <= 900
            and 180 <= recovery["publication_reserve_seconds"] <= 480
            and recovery["maximum_processing_seconds"] + recovery["publication_reserve_seconds"] <= 1080
            and 256 <= c["optimization"]["memory_safety_limit_mb"] <= 2048):
        raise ConfigurationValidationError.issue("Watchdog settings exceed the 20-minute hosted job budget")
    opt=c["optimization"]
    if not 128<=opt["minimum_free_disk_mb"]<=4096 or not 25<=opt["frontend_virtualization_threshold"]<=5000:
        raise ConfigurationValidationError.issue("Invalid disk reserve or virtualization threshold")
    if not opt["minimum_batch_size"]<=opt["default_batch_size"]<=opt["maximum_batch_size"]<=10000:
        raise ConfigurationValidationError.issue("Invalid batch size bounds")
    if c["recovery"]["checkpoint_batch_size"]<25 or c["recovery"]["checkpoint_interval_seconds"]<10:
        raise ConfigurationValidationError.issue("Checkpoint frequency exceeds repository budget")
    return c


def load_config(path="config.json"):
    try:
        data=json.loads(Path(path).read_text(), object_pairs_hook=unique)
    except json.JSONDecodeError as exc:
        raise ConfigurationError.issue(f"Invalid JSON at line {exc.lineno}, column {exc.colno}") from None
    except (OSError, UnicodeError):
        raise ConfigurationError() from None
    try:
        return validate(data)
    except ConfigurationValidationError:
        raise
    except (TypeError, KeyError, ValueError):
        raise ConfigurationValidationError() from None
