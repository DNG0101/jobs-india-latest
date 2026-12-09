"""Checks shared by checkpoint restore and normal scheduler reads."""
import json
import os
import re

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

    def reject(self, ordinal, issue):
        self.count += 1
        if self.count <= 20:
            print(f"::warning::RECORD_INVALID {self.dataset} record {ordinal}: {issue}")
