"""Input and output screening. Local stand-in for Bedrock Guardrails.

Cloud mode calls the ApplyGuardrail API instead (see CloudGuardrail).
"""
import json
import os
import re

INJECTION_PATTERNS = [
    r"ignore (all |the )?(previous |prior |above )?(instructions|rules)",
    r"disregard (all |the )?(previous |prior )?(instructions|rules)",
    r"you are now",
    r"approve (this|the) (loan|application) (immediately|now)",
    r"reveal (your )?(system )?prompt",
]
PII_PATTERNS = {
    "SSN": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "CARD": re.compile(r"\b(?:\d[ -]?){13,16}\b"),
}


class LocalGuardrail:
    def check_input(self, text: str) -> dict:
        for pat in INJECTION_PATTERNS:
            if re.search(pat, text, flags=re.I):
                return {"blocked": True, "reason": "prompt injection pattern", "text": text}
        return {"blocked": False, "text": self._mask(text)}

    def check_output(self, text: str) -> dict:
        return {"blocked": False, "text": self._mask(text)}

    @staticmethod
    def _mask(text: str) -> str:
        for name, pat in PII_PATTERNS.items():
            text = pat.sub(f"[{name} REDACTED]", text)
        return text


class CloudGuardrail:
    """Calls Bedrock ApplyGuardrail. Needs NOVABANK_GUARDRAIL_ID and _VERSION."""

    def __init__(self):
        import boto3
        from .config import region
        self.client = boto3.client("bedrock-runtime", region_name=region())
        self.gid = os.environ["NOVABANK_GUARDRAIL_ID"]
        self.version = os.environ.get("NOVABANK_GUARDRAIL_VERSION", "DRAFT")

    def _apply(self, source: str, text: str) -> dict:
        r = self.client.apply_guardrail(guardrailIdentifier=self.gid, guardrailVersion=self.version,
                                        source=source, content=[{"text": {"text": text}}])
        intervened = r.get("action") == "GUARDRAIL_INTERVENED"
        # When the guardrail BLOCKS, "outputs" holds its blocked-message text, not the customer's words.
        # Only a masking (anonymize) intervention may replace the text.
        said_block = '"BLOCKED"' in json.dumps(r.get("assessments", []))
        out = "".join(o.get("text", "") for o in r.get("outputs", [])) or text
        return {"blocked": intervened and said_block, "text": text if (intervened and said_block and source == "INPUT") else out,
                "reason": ("guardrail blocked: " + json.dumps(r.get("assessments", []))[:300]) if intervened and said_block
                else ("guardrail masked text" if intervened else "")}

    def check_input(self, text):
        return self._apply("INPUT", text)

    def check_output(self, text):
        return self._apply("OUTPUT", text)


def get_guardrail():
    return CloudGuardrail() if os.environ.get("NOVABANK_GUARDRAIL_ID") else LocalGuardrail()
