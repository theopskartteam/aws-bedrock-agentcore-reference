"""Writes infra/tools.json from the same tool definitions the agents use, so Gateway and the
agents can never disagree about a tool's name or inputs. approve_loan is left out on purpose."""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from novabank.core.tools_impl import TOOL_SPECS  # noqa: E402

tools = []
for name, spec in TOOL_SPECS.items():
    if name == "approve_loan":
        continue
    schema = spec["inputSchema"]["json"]
    props = [{"name": k, "type": v.get("type", "string"), "description": v.get("description", ""),
              "required": k in schema.get("required", [])} for k, v in schema.get("properties", {}).items()]
    tools.append({"name": name, "description": spec["description"], "properties": props})

console = []
for name, spec in TOOL_SPECS.items():
    if name == "approve_loan":
        continue
    console.append({"name": name, "description": spec["description"], "inputSchema": spec["inputSchema"]["json"]})
(ROOT / "docs").mkdir(exist_ok=True)
(ROOT / "docs" / "gateway-tools.json").write_text(json.dumps(console, indent=2) + "\n")
(ROOT / "infra").mkdir(exist_ok=True)
(ROOT / "infra" / "tools.json").write_text(json.dumps(tools, indent=2) + "\n")
print(f"wrote infra/tools.json with {len(tools)} tools: {', '.join(t['name'] for t in tools)}")
