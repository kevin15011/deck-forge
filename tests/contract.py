"""Reader for the closed record grammar documented in protocol-v2.md."""
import json
import re
from pathlib import Path

root = Path(__file__).resolve().parent.parent
schema = json.loads((root / "protocol-v2.json").read_text())


def validate(value, rule):
    if isinstance(rule, dict):
        assert type(value) is dict
        assert value.keys() <= {k.rstrip("?") for k in rule}
        for k, field in rule.items():
            if not k.endswith("?") or k[:-1] in value:
                validate(value[k.rstrip("?")], field)
    elif isinstance(rule, list):
        assert type(value) is list
        if rule[0] in ("Disposition","FeedbackFinding"):
            assert len(value) <= 32 and len({item["id"] for item in value}) == len(value)
        for entry in value:
            validate(entry, rule[0])
    elif not isinstance(rule, str):
        assert type(value) is type(rule) and value == rule
    elif rule.startswith("?"):
        if value is not None:
            validate(value, rule[1:])
    elif rule == "WorktreeReceipt|QueuedReceipt|QueuePreview":
        if set(value) == {"state"}:
            return validate(value, "QueuePreview")
        validate(value, "QueuedReceipt" if value["state"] == "queued" else "WorktreeReceipt")
    elif rule == "Authored|Duplicates|UnknownIssue":
        validate(value, dict(awaiting_approval="Authored", possible_duplicate="Duplicates",
                             unknown="UnknownIssue")[value["state"]])
    elif rule == "Instructions|Reason":
        validate(value, "Instructions" if value["action"] in ("start", "fix") else "Reason")
    elif rule == "inode":
        assert type(value) is str and re.fullmatch("[1-9][0-9]{0,19}", value) and int(value) < 2**64
    elif rule == "priority":
        assert type(value) is int and 0 <= value <= 3
    elif rule in schema["types"]:
        validate(value, schema["types"][rule])
    elif rule.startswith("="):
        assert value == rule[1:]
    elif "|" in rule:
        assert value in rule.split("|")
    elif rule in ("int", "uint", "positive", "limit"):
        low = {"int": -(2**63), "uint": 0}.get(rule, 1)
        assert type(value) is int and low <= value <= (100 if rule == "limit" else 2**63-1)
    elif rule in ("bool", "object"):
        assert type(value) is (bool if rule == "bool" else dict)
    elif rule in ("oid", "digest"):
        assert re.fullmatch("[a-f0-9]{64}" if rule == "digest" else "[a-f0-9]{40}([a-f0-9]{24})?", value)
    else:
        assert type(value) is str
        assert len(value.encode()) <= dict(text=1048576, title=512, task=16384, summary=4096, id=128, cap=128)[rule]
        if rule != "text":
            assert value.strip() and "\0" not in value
        if rule == "cap":
            assert len(value) >= 32


def frame(msg, op=None):
    validate(msg, ("Success" if msg["ok"] else "Failure") if "ok" in msg else
             ("Handshake" if msg["op"] == "hello" else "Request"))
    if msg.get("ok") is False:
        return
    op = msg.get("op", op)
    side = "forge" if msg["id"].startswith("d") else "deck"
    if "args" in msg:
        validate(msg["args"], schema[side][op][0])
    else:
        data = msg["result"]
        validate(data, schema[side][op][1])
        if op == "operation.get" and "result" in data:
            validate(data["result"], schema["deck"][data["operation"]][1])


def golden():
    # All three run projections use the same closed action reason mapping.
    source = (root / "automation.blood").read_text()
    reasons = re.search(r'const ACTION_REASONS: str = "([^"]+)"', source).group(1).split()
    for reason in [*reasons, "attention"]:
        validate(reason, schema["types"]["Action"]["reason"])
    pending = {}
    seen = set()
    for line in (root / "protocol-v2.jsonl").read_text().splitlines():
        msg = json.loads(line)
        key = msg["id"]
        if "op" in msg:
            assert key not in seen
            seen.add(key)
            pending[key] = msg["op"]
            frame(msg)
        else:
            frame(msg, pending.pop(key))
    assert not pending
