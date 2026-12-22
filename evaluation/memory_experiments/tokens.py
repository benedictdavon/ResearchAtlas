"""Run in an optional tiktoken environment (Python 3.10+). Input is local gzip JSONL."""

import gzip
import json
import sys

import tiktoken

enc = tiktoken.get_encoding("o200k_base")
with gzip.open(sys.argv[1], "rt", encoding="utf8") as source, open(sys.argv[2], "x", encoding="utf8") as out:
    for line in source:
        case, key, arm, context, system, prompt = json.loads(line)
        out.write(
            json.dumps(
                [
                    case,
                    key,
                    arm,
                    len(enc.encode_ordinary(context)),
                    len(enc.encode_ordinary(system)) + len(enc.encode_ordinary(prompt)),
                    tiktoken.__version__,
                ]
            )
            + "\n"
        )
