#!/usr/bin/env python3
"""Flip the live switches by hand (an operator decides, nothing acts on its own). Same commands locally and on AWS (set NOVABANK_CONTROLS=ssm on the server and here).

  ops.py show
  ops.py fault slow_tool | tool_errors | chatty_agent      start simulating a problem
  ops.py clear                                              stop all simulated problems
  ops.py pause | resume                                     pause the agents / resume them
  ops.py limit 2                                            per-customer applications per hour
  ops.py block C-1003 | unblock C-1003
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from novabank.core.controls import FAULTS, get_controls  # noqa: E402

c = get_controls()
args = sys.argv[1:]
cmd = args[0] if args else "show"
if cmd == "fault" and len(args) == 2 and args[1] in FAULTS:
    c.set("faults", args[1])
elif cmd == "clear":
    c.set("faults", [])
elif cmd == "pause":
    c.set("workflow_enabled", False)
elif cmd == "resume":
    c.set("workflow_enabled", True)
elif cmd == "limit" and len(args) == 2:
    c.set("max_apps_per_hour", args[1])
elif cmd in ("block", "unblock") and len(args) == 2:
    now = [x for x in c.get()["blocked_customers"] if x != args[1]]
    c.set("blocked_customers", now + ([args[1]] if cmd == "block" else []))
elif cmd != "show":
    sys.exit(__doc__)
c._at = 0 if hasattr(c, "_at") else None  # read fresh
print(json.dumps(c.get(), indent=2))
