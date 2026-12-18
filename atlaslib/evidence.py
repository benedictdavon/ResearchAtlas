"""Optional small-artifact freshness checks (D40). An explicit pin never authorizes an action."""

import json
import re
import subprocess
import sys

from atlaslib import path_text

PIN = re.compile(r"([0-9a-fA-F]{64})\s+\[file:([^\]\r\n]+)\]")
# Resolve, stat and read inside the timed process. Only the result category leaves it.
CHECK = """
import hashlib,json,sys
from pathlib import Path
root, name, expected = json.loads(sys.stdin.buffer.read())
try:
    resolved = Path(name).resolve(strict=True)
    if not resolved.is_relative_to(Path(root).resolve(strict=True)) or not resolved.is_file():
        print("unverifiable")
    elif resolved.stat().st_size > 1048576:
        print("too-large")
    else:
        with resolved.open("rb") as stream:
            data = stream.read(1048577)
        print("too-large" if len(data)>1048576 else
              "matches" if hashlib.sha256(data).hexdigest()==expected else "changed")
except (OSError, RuntimeError, ValueError):
    print("unverifiable")
"""


def verify_pin(value, roots, timeout):
    match = PIN.fullmatch(value)
    if not match:
        return "invalid-pin"
    digest, name = match.groups()
    if path_text.flavor(name) not in path_text.host_flavors(sys.platform):
        return "unverifiable"
    root = path_text.best_root(name, roots)
    if not root:
        return "outside-project"
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-c", CHECK],
            input=json.dumps([root, name, digest.lower()]).encode(),
            capture_output=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unverifiable"
    result = proc.stdout.decode("ascii", "replace").strip()
    if proc.returncode or result not in {"matches", "changed", "too-large"}:
        return "unverifiable"
    return result
