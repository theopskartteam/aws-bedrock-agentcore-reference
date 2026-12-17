"""AWS Lambda behind AgentCore Gateway: runs NovaBank's tools.

Gateway calls the function with the tool arguments as `event` and the tool name in
context.client_context.custom['bedrockAgentCoreToolName'], in the form 'target___tool'.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from novabank.core.tools_impl import TOOL_FUNCTIONS  # noqa: E402

DELIMITER = "___"
EXPOSED = [name for name in TOOL_FUNCTIONS if name != "approve_loan"]  # approve_loan is never exposed


def tool_name_from(context):
    full = context.client_context.custom["bedrockAgentCoreToolName"]
    return full.split(DELIMITER, 1)[1] if DELIMITER in full else full


def handler(event, context):
    name = tool_name_from(context)
    if name not in EXPOSED:
        raise ValueError(f"tool '{name}' is not available")
    print(json.dumps({"event": "tool_call", "tool": name}))
    return TOOL_FUNCTIONS[name](**(event or {}))
