"""Live switches. An operator can change these while the app runs,
with no redeploy. Locally they live in a small JSON file. On AWS they live in SSM Parameter Store
under /novabank/control/.

  workflow_enabled   false = agents are paused, new applications go straight to a human
  max_apps_per_hour  per-customer limit
  blocked_customers  comma separated customer ids that get no service (none = nobody)
  faults             comma separated problems to simulate for demos: slow_tool, tool_errors, chatty_agent
"""
import json
import os
import time

PREFIX = "/novabank/control/"
DEFAULTS = {"workflow_enabled": True, "max_apps_per_hour": 10, "blocked_customers": [], "faults": []}
EMPTY = "none"  # Parameter Store rejects empty values, so "none" means an empty list
FAULTS = ("slow_tool", "tool_errors", "chatty_agent")


def _parse(raw: dict) -> dict:
    c = dict(DEFAULTS)
    if "workflow_enabled" in raw:
        c["workflow_enabled"] = str(raw["workflow_enabled"]).lower() != "false"
    if "max_apps_per_hour" in raw:
        try:
            c["max_apps_per_hour"] = int(raw["max_apps_per_hour"])
        except (TypeError, ValueError):
            pass
    for key in ("blocked_customers", "faults"):
        value = raw.get(key, "")
        items = value if isinstance(value, list) else [x.strip() for x in str(value).split(",")]
        c[key] = [x for x in items if x and x != EMPTY]
    return c


def _as_text(value):
    if isinstance(value, list):
        return ",".join(value) or EMPTY
    return str(value).lower() if isinstance(value, bool) else str(value)


class FileControls:
    def __init__(self, path):
        self.path = path

    def _read(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def get(self):
        return _parse(self._read())

    def set(self, key, value):
        raw = self._read()
        raw[key] = _as_text(value)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)


class SsmControls:
    def __init__(self, client=None, ttl=10):
        if client is None:
            import boto3
            from .config import region
            client = boto3.client("ssm", region_name=region())
        self.client, self.ttl, self._cache, self._at = client, ttl, DEFAULTS, 0.0

    def get(self):
        if time.time() - self._at < self.ttl:
            return self._cache
        try:
            resp = self.client.get_parameters_by_path(Path=PREFIX)
            raw = {p["Name"].removeprefix(PREFIX): p["Value"] for p in resp.get("Parameters", [])}
            self._cache, self._at = _parse(raw), time.time()
        except Exception:  # if SSM is unreachable keep the last known values instead of failing requests
            self._at = time.time()
        return self._cache

    def set(self, key, value):
        self.client.put_parameter(Name=PREFIX + key, Value=_as_text(value), Type="String", Overwrite=True)
        self._at = 0.0


def get_controls():
    if os.environ.get("NOVABANK_CONTROLS") == "ssm":
        return SsmControls()
    return FileControls(os.environ.get("NOVABANK_CONTROLS_FILE", "/tmp/novabank-controls.json"))
