"""Local development launcher: runs one agent chosen by AGENT_ROLE (scripts/start-local.sh starts seven of them).
On AWS each agent has its own main.py under novabank/agents/<role>/, copied to the root of that agent's zip."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from novabank.agents.serve import run  # noqa: E402

if __name__ == "__main__":
    run(os.environ["AGENT_ROLE"])
