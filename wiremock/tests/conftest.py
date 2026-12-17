import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("NOVABANK_LLM", "mock")
os.environ.setdefault("NOVABANK_TOOLS", "local")
for k in ("NOVABANK_RUNTIME_ARNS", "NOVABANK_AGENT_URLS", "NOVABANK_GUARDRAIL_ID", "NOVABANK_MEMORY_ID"):
    os.environ.pop(k, None)
