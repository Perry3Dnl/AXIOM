"""Headless reference for the draft AXIOM UI contract; no engine binding or renderer."""
import copy
import json
import re

MAX_FRAME = 65536
MAX_INTEGER = 9007199254740991
ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")
TOKEN = re.compile(r"[0-9a-f]{32}")

class ProtocolError(ValueError):
    pass

def require(condition, message):
    if not condition:
        raise ProtocolError(message)

def fields(obj, expected):
    require(type(obj) is dict and set(obj) == set(expected), "unexpected fields")

def string(value, limit):
    require(type(value) is str and len(value) <= limit, "invalid text")
    try:
        value.encode("utf-8", "strict")
    except UnicodeEncodeError as error:
        raise ProtocolError("unpaired surrogate") from error

def integer(value):
    require(type(value) is int and 1 <= value <= MAX_INTEGER, "invalid integer")

def pairs(items):
    result = {}
    for key, value in items:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result

def nonfinite(value):
    raise ProtocolError("nonfinite JSON number")

def decode(payload):
    require(type(payload) is bytes and len(payload) <= MAX_FRAME, "invalid frame")
    try:
        return json.loads(payload.decode("utf-8", "strict"),
                          object_pairs_hook=pairs, parse_constant=nonfinite)
    except (ValueError, RecursionError, UnicodeError) as error:
        raise ProtocolError("invalid UTF-8 JSON frame") from error

def header(obj):
    require(type(obj) is dict, "object required")
    require(type(obj.get("version")) is int and obj["version"] == 1, "unsupported version")
    require(type(obj.get("session")) is str and TOKEN.fullmatch(obj["session"]), "invalid session")
    integer(obj.get("revision"))

def validate_snapshot(payload):
    obj = decode(payload)
    fields(obj, ("version", "session", "revision", "title", "root"))
    header(obj)
    string(obj["title"], 200)
    ids = set()
    def node(item, depth):
        require(depth <= 16, "tree too deep")
        require(type(item) is dict, "node required")
        ident, kind = item.get("id"), item.get("kind")
        require(type(ident) is str and ID.fullmatch(ident), "invalid node id")
        require(ident not in ids, "duplicate node id")
        ids.add(ident)
        require(len(ids) <= 256, "too many nodes")
        if kind in ("row", "column", "scroll"):
            fields(item, ("id", "kind", "children"))
            children = item["children"]
            require(type(children) is list and len(children) <= 64, "invalid children")
            require(kind != "scroll" or len(children) == 1, "scroll requires one child")
            for child in children:
                node(child, depth + 1)
        elif kind == "text":
            fields(item, ("id", "kind", "text"))
            string(item["text"], 16384)
        elif kind in ("button", "input"):
            key = "text" if kind == "button" else "value"
            fields(item, ("id", "kind", key, "enabled"))
            string(item[key], 200 if kind == "button" else 4096)
            require(type(item["enabled"]) is bool, "enabled must be Boolean")
        else:
            raise ProtocolError("unknown node kind")
    node(obj["root"], 1)
    return obj

class Session:
    """Host-granted headless boundary. A native renderer must stage/commit separately."""
    def __init__(self, session, *, granted=False):
        require(type(session) is str and TOKEN.fullmatch(session), "invalid session")
        self.session = session
        self.granted = granted is True
        self.revision = 0
        self.next_seq = 1
        self.targets = {}
        self.awaiting_present = False

    def authorize(self):
        if not self.granted:
            raise PermissionError("UI authority unavailable")

    def present(self, payload):
        self.authorize()
        obj = validate_snapshot(payload)
        require(obj["session"] == self.session, "wrong session")
        require(obj["revision"] == self.revision + 1, "unexpected revision")
        targets = {}
        def walk(item):
            targets[item["id"]] = copy.deepcopy(item)
            for child in item.get("children", []):
                walk(child)
        walk(obj["root"])
        self.targets = targets
        self.revision = obj["revision"]
        self.awaiting_present = False
        return obj

    def event(self, payload):
        self.authorize()
        require(self.revision > 0 and not self.awaiting_present, "present required")
        obj = decode(payload)
        require(type(obj) is dict, "event required")
        kind = obj.get("kind")
        require(kind in ("activate", "change"), "unknown event")
        expected = ("version", "session", "revision", "seq", "target", "kind")
        fields(obj, expected + (("value",) if kind == "change" else ()))
        header(obj)
        integer(obj["seq"])
        require(obj["session"] == self.session, "wrong session")
        require(obj["revision"] == self.revision, "stale revision")
        require(obj["seq"] == self.next_seq, "unexpected event sequence")
        require(type(obj["target"]) is str, "invalid target")
        target = self.targets.get(obj["target"])
        require(target is not None, "unknown target")
        require(target.get("enabled") is True, "disabled target")
        require(target["kind"] == ("button" if kind == "activate" else "input"), "wrong target kind")
        if kind == "change":
            string(obj["value"], 4096)
        self.next_seq += 1
        self.awaiting_present = True
        return obj

    def close(self):
        self.granted = False
        self.targets.clear()
        self.awaiting_present = False
