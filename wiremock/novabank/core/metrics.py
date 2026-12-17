"""Numbers the platform watches. Alarms are built on these.

NOVABANK_METRICS=cloudwatch publishes to CloudWatch (namespace NovaBank). Otherwise they only go to the log.
"""
import os
import threading
import time

NAMESPACE = "NovaBank"


class LogMetrics:
    def put(self, name, value=1, unit="Count", dims=None):
        from .telemetry import log
        log("metric", metric=name, value=value, dims=dims or {})


class CloudWatchMetrics:
    def __init__(self, client=None):
        if client is None:
            import boto3
            from .config import region
            client = boto3.client("cloudwatch", region_name=region())
        self.client = client

    def put(self, name, value=1, unit="Count", dims=None):
        data = [{"MetricName": name, "Value": float(value), "Unit": unit}]
        if dims:  # also publish the total without dimensions, so one alarm can watch everything
            data.append({"MetricName": name, "Value": float(value), "Unit": unit,
                         "Dimensions": [{"Name": k, "Value": str(v)} for k, v in dims.items()]})
        threading.Thread(target=self._send, args=(data,), daemon=True).start()

    def _send(self, data):
        try:
            self.client.put_metric_data(Namespace=NAMESPACE, MetricData=data)
        except Exception as exc:  # never let monitoring break the application
            from .telemetry import log
            log("metric_error", error=str(exc))


def get_metrics():
    return CloudWatchMetrics() if os.environ.get("NOVABANK_METRICS") == "cloudwatch" else LogMetrics()


def publish_application(metrics, result, price_cost):
    """One call per processed application."""
    u = result["usage"]
    metrics.put("ApplicationsProcessed", 1)
    metrics.put("ApplicationLatencyMs", result["elapsed_ms"], "Milliseconds")
    metrics.put("TokensPerApplication", u["inputTokens"] + u["outputTokens"])
    metrics.put("EstimatedCostUsd", price_cost, "None")
    metrics.put("ToolDenied", u["toolDenied"])
    metrics.put("GuardOverride", 1 if result.get("guard_override") else 0)
    for s in result.get("stages", []):
        metrics.put("StageLatencyMs", s["ms"], "Milliseconds", {"Stage": s["stage"]})


def start_heartbeat(metrics, seconds=60):
    """The app says 'I am alive' every minute. If the numbers stop, an alarm fires."""
    def loop():
        while True:
            metrics.put("Heartbeat", 1)
            time.sleep(seconds)
    threading.Thread(target=loop, daemon=True).start()
