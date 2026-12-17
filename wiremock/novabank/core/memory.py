"""Conversation memory. Local dict for development, AgentCore Memory in the cloud."""
import os
import time
from collections import defaultdict


class LocalMemory:
    def __init__(self):
        self._events = defaultdict(list)

    def add(self, actor_id: str, session_id: str, role: str, text: str):
        self._events[(actor_id, session_id)].append({"role": role, "text": text, "ts": time.time()})

    def recent(self, actor_id: str, session_id: str, limit: int = 10):
        return self._events[(actor_id, session_id)][-limit:]


class AgentCoreMemory:
    """Short-term memory events. Needs NOVABANK_MEMORY_ID."""

    def __init__(self):
        import boto3
        from .config import region
        self.client = boto3.client("bedrock-agentcore", region_name=region())
        self.memory_id = os.environ["NOVABANK_MEMORY_ID"]

    def add(self, actor_id, session_id, role, text):
        from datetime import datetime, timezone
        self.client.create_event(
            memoryId=self.memory_id, actorId=actor_id, sessionId=session_id,
            eventTimestamp=datetime.now(timezone.utc),
            payload=[{"conversational": {"content": {"text": text}, "role": role.upper()}}])

    def recent(self, actor_id, session_id, limit=10):
        r = self.client.list_events(memoryId=self.memory_id, actorId=actor_id, sessionId=session_id,
                                    includePayloads=True, maxResults=limit)
        out = []
        for ev in reversed(r.get("events", [])):
            for p in ev.get("payload", []):
                c = p.get("conversational")
                if c:
                    out.append({"role": c["role"].lower(), "text": c["content"]["text"]})
        return out[-limit:]


def get_memory():
    return AgentCoreMemory() if os.environ.get("NOVABANK_MEMORY_ID") else LocalMemory()
