"""NovaBank's outside systems: the credit bureau, the document service and the fraud screening vendor.

In a real bank these are other companies' APIs. In this project they are WireMock, a fake web service that
answers with fixed mock data. If NOVABANK_EXTERNAL_URL is not set, the tools read the same data from local files instead,
so the project also runs with no Docker at all.

Uses only the Python standard library, so the tools Lambda needs no extra packages.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request


def base_url() -> str:
    return os.environ.get("NOVABANK_EXTERNAL_URL", "").rstrip("/")


def enabled() -> bool:
    return bool(base_url())


def path_for(service: str, customer_id: str) -> str:
    cid = urllib.parse.quote(customer_id, safe="")
    return {"credit": f"/credit-bureau/v1/profiles/{cid}",
            "documents": f"/document-service/v1/customers/{cid}/documents",
            "fraud": f"/fraud-screening/v1/customers/{cid}/velocity"}[service]


def get_json(path: str):
    """Returns the JSON body, or None when the service says it does not know the customer (404).
    Any other failure (service down, too slow, server error) raises, so the agent sees a real tool failure."""
    timeout = float(os.environ.get("NOVABANK_EXTERNAL_TIMEOUT", "10"))
    try:
        with urllib.request.urlopen(base_url() + path, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise RuntimeError(f"external service error {exc.code} for {path}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"external service unreachable or too slow: {path} ({exc})") from None
    except ValueError:
        raise RuntimeError(f"external service sent something that is not JSON: {path}") from None
