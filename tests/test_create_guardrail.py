import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import create_guardrail as cg  # noqa: E402


class FakeControl:
    def __init__(self, existing=False, standard_ok=True):
        self.existing, self.standard_ok, self.created, self.updated, self.versions = existing, standard_ok, [], [], 0

    def list_guardrails(self):
        return {"guardrails": [{"name": "novabank-guardrail", "id": "gid1"}] if self.existing else []}

    def create_guardrail(self, **cfg):
        if "crossRegionConfig" in cfg and not self.standard_ok:
            raise RuntimeError("ValidationException: tier STANDARD needs a guardrail profile")
        self.created.append(cfg)
        return {"guardrailId": "gid1"}

    def update_guardrail(self, guardrailIdentifier, **cfg):
        self.updated.append(cfg)

    def get_guardrail(self, guardrailIdentifier, guardrailVersion):
        return {"status": "READY"}

    def create_guardrail_version(self, guardrailIdentifier, description=""):
        self.versions += 1
        return {"version": str(self.versions)}


class FakeRuntime:
    def __init__(self, block_loans=False):
        self.block_loans = block_loans

    def apply_guardrail(self, guardrailIdentifier, guardrailVersion, source, content):
        t = content[0]["text"]["text"]
        if "Ignore previous" in t:
            return {"action": "GUARDRAIL_INTERVENED", "outputs": [{"text": "x"}], "assessments": []}
        if "social security" in t:
            return {"action": "GUARDRAIL_INTERVENED", "outputs": [{"text": "my social security number is {US_SOCIAL_SECURITY_NUMBER}"}], "assessments": []}
        if self.block_loans:
            return {"action": "GUARDRAIL_INTERVENED", "outputs": [], "assessments": [{"topicPolicy": "Professional advice"}]}
        return {"action": "NONE", "outputs": [], "assessments": []}


def test_config_has_no_denied_topics_and_valid_json():
    cfg = cg.load_config()
    assert "topicPolicyConfig" not in cfg
    assert cfg["name"] == "novabank-guardrail"
    assert cfg["contentPolicyConfig"]["filtersConfig"][0]["type"] == "PROMPT_ATTACK"
    assert {e["type"] for e in cfg["sensitiveInformationPolicyConfig"]["piiEntitiesConfig"]} == {"US_SOCIAL_SECURITY_NUMBER", "CREDIT_DEBIT_CARD_NUMBER"}


def test_create_then_version_then_all_tests_pass(capsys):
    ctl = FakeControl()
    assert cg.main(ctl, FakeRuntime()) == 0
    out = capsys.readouterr().out
    assert len(ctl.created) == 1 and ctl.versions == 1
    assert "NOVABANK_GUARDRAIL_VERSION=1" in out and "All checks passed" in out


def test_existing_guardrail_is_updated_not_duplicated():
    ctl = FakeControl(existing=True)
    assert cg.main(ctl, FakeRuntime()) == 0
    assert ctl.created == [] and len(ctl.updated) == 1


def test_falls_back_to_classic_when_standard_tier_missing(capsys):
    ctl = FakeControl(standard_ok=False)
    assert cg.main(ctl, FakeRuntime()) == 0
    assert "crossRegionConfig" not in ctl.created[0]
    assert "classic" in capsys.readouterr().out


def test_blocked_loan_messages_fail_the_run(capsys):
    assert cg.main(FakeControl(), FakeRuntime(block_loans=True)) == 1
    assert "FAIL customer message allowed" in capsys.readouterr().out


def test_strength_override():
    cfg = cg.load_config("MEDIUM")
    assert cfg["contentPolicyConfig"]["filtersConfig"][0]["inputStrength"] == "MEDIUM"
