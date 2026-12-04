"""Atomic install in daemon namespace; input contains no anonymous identity."""
import json
import os
import re
import sys
import tempfile

try:
    config = json.load(sys.stdin)
    ids = config["identities"]
    by_name = {item["name"]: item for item in ids}
    if len(by_name) != len(ids) or by_name.keys() not in ({"backend"}, {"backend", "bootstrap"}):
        raise ValueError()
    actions = set(by_name["backend"]["actions"])
    bucket = next(iter(actions)).partition(":")[2]
    if not re.fullmatch("[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket) or ".." in bucket:
        raise ValueError()
    if actions != {f"{action}:{bucket}" for action in ("Read", "Write", "List")}:
        raise ValueError()
    if "bootstrap" in by_name and by_name["bootstrap"]["actions"] != [f"Admin:{bucket}"]:
        raise ValueError()
    keys = set()
    for item in ids:
        if not item["credentials"]:
            raise ValueError()
        for pair in item["credentials"]:
            if not pair["accessKey"] or not pair["secretKey"] or pair["accessKey"] in keys:
                raise ValueError()
            keys.add(pair["accessKey"])
except (ValueError, TypeError, KeyError, StopIteration):
    sys.exit("Invalid private identity document")
with tempfile.NamedTemporaryFile(mode="w", dir="/private", delete=False) as out:
    json.dump(config, out)
    out.flush()
    os.fchown(out.fileno(), 1000, 1000)
    os.fchmod(out.fileno(), 0o400)
    os.fsync(out.fileno())
os.replace(out.name, "/private/seaweed-s3.json")
