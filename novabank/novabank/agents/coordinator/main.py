"""Entry point of the coordinator agent. scripts/build.sh copies this file to the root of the agent's zip,
so this agent has its own artifact, its own version and its own IAM role."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from novabank.agents.serve import run  # noqa: E402

if __name__ == "__main__":
    run("coordinator")
