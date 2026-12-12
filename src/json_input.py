"""Visit selected values in receive order, with the response backed by a file."""
from .errors import JSONParsingError
from .watchdog import progress as signal_progress
import json
import re
from functools import lru_cache
from mmap import ACCESS_READ, mmap

SPACE = re.compile(rb"[ \t\r\n]*")
END_STRING = re.compile(rb'["\\]')
ATOM = re.compile(rb'[^\s,\]}:]+')
SKIP = object()


@lru_cache(maxsize=128)
def parts(path):
    """Dotted paths support wildcards; JSON Pointer selects literal keys."""
    if path.startswith("/"):
        if re.search(r"~(?![01])",path):
            raise JSONParsingError("Invalid JSON Pointer escape")
        return tuple(p.replace("~1","/").replace("~0","~") for p in path[1:].split("/"))
    return tuple(path.split(".")) if path else ()


def reject_constant(value):
    raise JSONParsingError(f"Invalid JSON number: {value}")


class Reader:
    def __init__(self, data, path, structure, depth, visit):
        self.data = data
        self.pos = 0
        self.path = parts(path)
        self.wildcards = not path.startswith("/")
        self.structure = structure
        self.limit = depth
        self.visit = visit
        self.found = False
        self.collections = 0

    def peek(self):
        self.pos = SPACE.match(self.data,self.pos).end()
        return self.data[self.pos:self.pos+1]

    def take(self, token):
        if self.peek() != token:
            raise JSONParsingError(f"Expected {token!r} at byte {self.pos}")
        self.pos += 1

    def string(self):
        start = self.pos
        self.take(b'"')
        while match := END_STRING.search(self.data,self.pos):
            self.pos = match.end()
            if self.pos-start>4*1024*1024:
                raise JSONParsingError.issue("JSON string exceeds 4 MiB")
            if match.group() == b'"':
                return json.loads(self.data[start:self.pos].decode("utf-8"))
            self.pos += 1
        raise JSONParsingError("Unterminated JSON string")

    def walk(self, remaining, depth=0, emit=False, key=None):
        signal_progress()
        token = self.peek()
        start = self.pos
        is_container = token in (b"[",b"{")
        if is_container and depth >= self.limit:
            raise JSONParsingError("JSON depth limit")
        children = False
        if remaining == ():
            self.collections += 1
            self.found = True
            mode = self.structure
            if mode == "auto":
                mode = "array" if token == b"[" else "object"
            if token != (b"[" if mode=="array" else b"{"):
                raise JSONParsingError("Selected value does not match extraction.record_structure")
            children = mode in ("array","map")
            emit = mode == "object"
            remaining = SKIP
        if remaining is not SKIP and not is_container:
            raise JSONParsingError("records_path traverses a scalar")
        if is_container:
            array = token == b"["
            end = b"]" if array else b"}"
            self.pos += 1
            keys=set() if not array else None
            index = 0
            matched = remaining is SKIP or (self.wildcards and remaining[0]=="*")
            if self.peek() == end and remaining is not SKIP and self.wildcards and remaining[0]=="*":
                self.found = True  # An empty wildcard collection is a valid empty batch.
            if self.peek() != end:
                while True:
                    member = str(index) if array else self.string()
                    if not array:
                        if member in keys:
                            raise JSONParsingError.issue("Duplicate JSON object key")
                        keys.add(member)
                        self.take(b":")
                    branch = SKIP
                    if remaining is not SKIP and (remaining[0]==member or (self.wildcards and remaining[0]=="*")):
                        matched = True
                        branch = remaining[1:]
                    self.walk(branch, depth+1, children, None if array else member)
                    index += 1
                    if self.peek() == end:
                        break
                    self.take(b",")
            self.take(end)
            if not matched:
                raise JSONParsingError("Missing records_path member")
        elif token == b'"':
            self.string()
        else:
            match = ATOM.match(self.data,self.pos)
            if not match:
                raise JSONParsingError(f"Expected JSON value at byte {self.pos}")
            json.loads(match.group(),parse_constant=reject_constant)
            self.pos = match.end()
        if emit:
            self.visit(key,json.loads(self.data[start:self.pos].decode("utf-8"),parse_constant=reject_constant))

    def run(self):
        self.walk(self.path)
        if self.peek() or not self.found:
            raise JSONParsingError("Trailing JSON content or unmatched records_path")


def visit_records(file, extraction, max_depth, visit):
    if not file.seek(0,2):
        raise JSONParsingError("Empty JSON response")
    with mmap(file.fileno(),0,access=ACCESS_READ) as data:
        try:
            reader=Reader(data,extraction["records_path"],extraction["record_structure"],max_depth,visit)
            reader.run()
            return reader.collections
        except (UnicodeDecodeError,json.JSONDecodeError):
            raise JSONParsingError.issue("Invalid UTF-8 or JSON syntax") from None
