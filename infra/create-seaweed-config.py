#!/usr/bin/env python3
"""Create private SeaweedFS static identities without printing credentials."""
import getpass
import json
import os
import re
from pathlib import Path
import sys

if len(sys.argv) != 2 or not Path(sys.argv[1]).is_absolute() or Path(__file__).resolve().parents[1] in Path(sys.argv[1]).resolve().parents:
    sys.exit("Specify an absolute private output path outside the checkout")
bucket = input("S3 bucket (must match s3_bucket): ").strip()
if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket) or ".." in bucket:
    sys.exit("Invalid bucket name")
access = getpass.getpass("Backend S3 access key: ")
secret = getpass.getpass("Backend S3 secret key: ")
admin_access = getpass.getpass("Separate temporary bootstrap access key: ")
admin_secret = getpass.getpass("Separate temporary bootstrap secret key: ")
if not all((access, secret, admin_access, admin_secret)) or access == admin_access:
    sys.exit("All credentials must be nonempty and access keys distinct")
config = {"identities": [
    {"name": "backend", "credentials": [{"accessKey": access, "secretKey": secret}],
     "actions": [f"Read:{bucket}", f"Write:{bucket}", f"List:{bucket}"]},
    {"name": "bootstrap", "credentials": [{"accessKey": admin_access, "secretKey": admin_secret}],
     "actions": [f"Admin:{bucket}"]},
]}
# O_EXCL prevents silently destroying an existing identity file.
fd = os.open(sys.argv[1], os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
with os.fdopen(fd, "w") as out:
    json.dump(config, out, indent=2)
    out.write("\n")
print("Private identity document created")
