#!/usr/bin/env python3
"""Writes the WireMock stubs (wiremock/mappings/*.json) from the synthetic data in data/customers.
One file per stub, so each is easy to read in the video. Run it after changing the data."""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "wiremock" / "mappings"
credit = json.loads((ROOT / "data/customers/credit_profiles.json").read_text())
docs = json.loads((ROOT / "data/customers/documents.json").read_text())


def stub(name, path, body):
    doc = {"name": name,
           "request": {"method": "GET", "urlPath": path},
           "response": {"status": 200, "headers": {"Content-Type": "application/json"}, "jsonBody": body}}
    (OUT / f"{name}.json").write_text(json.dumps(doc, indent=2) + "\n")


OUT.mkdir(parents=True, exist_ok=True)
for old in OUT.glob("*.json"):
    old.unlink()
for cid, profile in sorted(credit.items()):
    stub(f"credit-bureau-{cid}", f"/credit-bureau/v1/profiles/{cid}", {"customer_id": cid, **profile})
    stub(f"fraud-screening-{cid}", f"/fraud-screening/v1/customers/{cid}/velocity",
         {"customer_id": cid, "applications_last_30d": profile["applications_last_30d"]})
for cid, d in sorted(docs.items()):
    stub(f"document-service-{cid}", f"/document-service/v1/customers/{cid}/documents", {"customer_id": cid, **d})
print("wrote", len(list(OUT.glob("*.json"))), "stubs to", OUT)
