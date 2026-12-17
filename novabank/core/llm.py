"""The model, behind one small interface that uses the Bedrock Converse message shape.

  BedrockLLM   : real model calls (boto3 bedrock-runtime converse)
  ScriptedLLM  : free, offline stand-in that follows the same request/response shape,
                 so the agent loop is exercised exactly as it would be with a real model
"""
from . import config


class BedrockLLM:
    def __init__(self, model_id=None, client=None):
        if client is None:
            import boto3
            client = boto3.client("bedrock-runtime", region_name=config.region())
        self.client = client
        self.model_id = model_id or config.model_id()

    def converse(self, system, messages, tool_specs, max_tokens=900, temperature=0.0):
        kwargs = dict(modelId=self.model_id, system=[{"text": system}], messages=messages,
                      inferenceConfig={"maxTokens": max_tokens, "temperature": temperature})
        if tool_specs:
            kwargs["toolConfig"] = {"tools": [{"toolSpec": s} for s in tool_specs]}
        return self.client.converse(**kwargs)


class ScriptedLLM:
    """Calls the role's 'brain' function. A brain looks at the conversation so far and
    returns the assistant content blocks: tool requests first, a final answer after results."""

    def __init__(self, role):
        from ..agents.mock_brains import BRAINS
        self.role = role
        self.brain = BRAINS[role]

    def converse(self, system, messages, tool_specs, max_tokens=900, temperature=0.0):
        content = self.brain(messages)
        has_tool = any("toolUse" in b for b in content)
        text_len = sum(len(b.get("text", "")) for b in content)
        n_in = sum(len(str(m)) for m in messages) // 4
        return {"output": {"message": {"role": "assistant", "content": content}},
                "stopReason": "tool_use" if has_tool else "end_turn",
                "usage": {"inputTokens": n_in, "outputTokens": max(1, text_len // 4 + 20 * has_tool),
                          "totalTokens": n_in + max(1, text_len // 4)}}


def get_llm(role):
    if config.llm_mode() == "bedrock":
        return BedrockLLM()
    return ScriptedLLM(role)
