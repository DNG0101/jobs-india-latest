"""Checks shared by checkpoint restore and normal scheduler reads."""
import json
import os
import re
from datetime import date

from .errors import RecordValidationError, StateCorruptionError


# Values are checked without including matching material in diagnostics.
CREDENTIAL = re.compile(rb"(?:-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----|"
                        rb"github_pat_[A-Za-z0-9_]{40,}|gh[pousr]_[A-Za-z0-9]{30,}|"
                        rb"Bearer [A-Za-z0-9._~+/=-]{20,})",re.I)
PRIVATE_KEY = re.compile(r"^(?:authorization|proxy_authorization|password|passwd|api_?key|"
                         r"access_?token|refresh_?token|client_?secret|private_?key|set_cookie|token|secret)$",re.I)


def credential_key(value):
    return PRIVATE_KEY.fullmatch(value.replace("-","_"))


def contains_private_key(value):
    if isinstance(value,dict):
        return any(credential_key(key) or contains_private_key(child) for key,child in value.items())
    if isinstance(value,list):
        return any(contains_private_key(child) for child in value)
    return False


def public_fields(fields):
    try:
        encoded=json.dumps(fields, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise RecordValidationError.issue("Public fields must be finite, UTF-8 encodable JSON") from None


    token=os.getenv("SOURCE_TOKEN")
    if (contains_private_key(fields) or CREDENTIAL.search(encoded)
            or token and json.dumps(token,ensure_ascii=False)[1:-1].encode() in encoded):
        raise RecordValidationError.issue("Credential-bearing record rejected before persistence")


def scheduler_state(state):
    def invalid(key):
        raise StateCorruptionError.issue(f"scheduler.{key}: invalid or missing checkpoint value")
    if not isinstance(state,dict):
        invalid("root")
    if type(state.get("schema_version",1)) is not int or state.get("schema_version",1)!=1:
        invalid("schema_version")
    members=state.get("search_members",[])
    if not isinstance(members,list) or any(not isinstance(m,str) or not re.fullmatch(r"[a-f0-9]{64}",m) for m in members):
        invalid("search_members")
    progress=state.get("ingestion_progress",{})
    if not isinstance(progress,dict) or set(progress)-{"saved","live"}:
        invalid("ingestion_progress")
    for dataset,item in progress.items():
        if not isinstance(item,dict) or item.get("dataset")!=dataset:
            invalid("ingestion_progress.dataset")
        for key in ("processed","total","accepted","returned","duplicates","invalid","updated","conflicts"):
            value=item.get(key,0)
            if type(value) is not int or value<0:
                invalid("ingestion_progress."+key)
        if item.get("processed",0)>item.get("total",0):
            invalid("ingestion_progress.processed")
        for key in ("elapsed","lookup"):
            value=item.get(key,0)
            if type(value) not in (float,int) or not 0<=value<86400:
                invalid("ingestion_progress."+key)
    if "published_dates" in state and (not isinstance(state["published_dates"],list) or
            any(not isinstance(day,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",day) for day in state["published_dates"])):
        invalid("published_dates")
    days = state.get("published_dates", [])
    try:
        if len(days) != len(set(days)) or any(date.fromisoformat(day).isoformat()!=day for day in days):
            invalid("published_dates")
    except ValueError:
        invalid("published_dates")
    for key in ("outstanding_request","pending_publication"):
        if type(state.get(key)) is not bool:
            invalid(key)
    for key in ("consecutive_failures","publication_failures","publication_after","open_until"):
        if type(state.get(key)) is not int or state[key]<0:
            invalid(key)
    for key in ("last_attempt","last_success","last_processed","initial_enabled_at","next_eligible"):
        if key not in state or state[key] is not None and (type(state[key]) is not int or state[key]<0):
            invalid(key)
    if state.get("circuit") not in ("closed","open","half_open"):
        invalid("circuit")
    if not isinstance(state.get("remotive_attempts"),list) or any(type(n) is not int or n<0 for n in state["remotive_attempts"]):
        invalid("remotive_attempts")
    if "last_check" in state and (type(state["last_check"]) is not int or state["last_check"]<0):
        invalid("last_check")
    attempts = state["remotive_attempts"]
    if len(attempts)>48 or any(b-a<60 for a,b in zip(attempts,attempts[1:])) or attempts!=sorted(set(attempts)):
        invalid("remotive_attempts")
    if "staged_inputs" in state and (not isinstance(state["staged_inputs"],str) or
            not re.fullmatch("[0-9a-f]{64}",state["staged_inputs"])):
        invalid("staged_inputs")
    for key in ("published_digest","pending_digest"):
        if key not in state or state[key] is not None and not (isinstance(state[key],str) and re.fullmatch("[0-9a-f]{64}",state[key])):
            invalid(key)
    if "last_run" not in state or state["last_run"] is not None and not isinstance(state["last_run"],str):
        invalid("last_run")
    if state["outstanding_request"] and (not state["last_run"] or state["last_attempt"] is None):
        invalid("outstanding_request")
    if "validator_tag" in state and not (isinstance(state["validator_tag"],str)
            and re.fullmatch(r'(?:W/)?"[A-Fa-f0-9-]{4,128}"',state["validator_tag"])
            and isinstance(state.get("validator_scope"),str)
            and re.fullmatch("[a-f0-9]{64}",state["validator_scope"])):
        invalid("validator_tag")
    if type(state.get("source_retry_at",0)) is not int or state.get("source_retry_at",0)<0:
        invalid("source_retry_at")
    return state


class RecordFaults:
    def __init__(self, dataset):
        self.dataset = dataset
        self.count = 0
        self.incomplete = False
        self.search_groups = None
        self.origins = []

    def reject(self, ordinal, issue):
        self.count += 1
        if self.count <= 20:
            print(f"::warning::RECORD_INVALID {self.dataset} record {ordinal}: {issue}")
