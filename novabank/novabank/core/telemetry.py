"""One trace id follows a request through every agent. Logs are JSON, one per line,
which is what CloudWatch Logs Insights wants."""
import json
import sys
import time
import uuid


def new_trace_id() -> str:
    return uuid.uuid4().hex


def log(event: str, **fields):
    rec = {"ts": round(time.time(), 3), "event": event, **fields}
    print(json.dumps(rec, default=str), file=sys.stderr, flush=True)
