"""Settings read from environment variables. Nothing here is a secret."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("NOVABANK_DATA_DIR", ROOT / "data"))


def model_id() -> str:
    # Nova Lite through the US inference profile: cheap and supports tool use.
    return os.environ.get("NOVABANK_MODEL_ID", "us.amazon.nova-lite-v1:0")


def region() -> str:
    return os.environ.get("AWS_DEFAULT_REGION") or os.environ.get("AWS_REGION") or "us-east-1"


def llm_mode() -> str:
    """'mock' = scripted model, free and offline. 'bedrock' = real model calls."""
    return os.environ.get("NOVABANK_LLM", "mock")


def tool_mode() -> str:
    """'local' = tools run in-process. 'gateway' = tools called through AgentCore Gateway."""
    return os.environ.get("NOVABANK_TOOLS", "local")
