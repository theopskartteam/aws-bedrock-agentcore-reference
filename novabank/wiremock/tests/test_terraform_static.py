"""Terraform is not installed where the tests run, so these checks catch the mistakes a quick read would:
a reference to something that does not exist, a variable nobody declared, a start-up script placeholder nobody fills."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = [ROOT / "infra", ROOT / "infra" / "bootstrap"]
TYPES = r"aws_[a-z0-9_]+"


def _text(folder):
    return "\n".join(p.read_text() for p in sorted(folder.glob("*.tf")))


def _strip(text):
    text = re.sub(r"#[^\n]*", "", text)           # comments
    return re.sub(r'"[^"\n]*"', lambda m: m.group(0) if "${" in m.group(0) else '""', text)  # keep only strings that interpolate


def test_every_reference_points_at_something_declared():
    for folder in FOLDERS:
        text = _text(folder)
        code = _strip(text)
        resources = set(re.findall(rf'resource\s+"({TYPES})"\s+"(\w+)"', text))
        datas = set(re.findall(rf'data\s+"({TYPES})"\s+"(\w+)"', text))
        variables = set(re.findall(r'variable\s+"(\w+)"', text))
        local_names = set()
        for block in re.findall(r"locals\s*\{", text):
            pass
        for m in re.finditer(r"locals\s*\{", text):  # collect the top-level names of each locals block
            depth, i, names = 1, m.end(), []
            start = i
            while depth:
                depth += {"{": 1, "}": -1}.get(text[i], 0)
                i += 1
            body = text[start:i - 1]
            d = 0
            for line in body.splitlines():
                if d == 0:
                    mm = re.match(r"\s*(\w+)\s*=", line)
                    if mm:
                        names.append(mm.group(1))
                d += line.count("{") + line.count("[") + line.count("(") - line.count("}") - line.count("]") - line.count(")")
            local_names |= set(names)
        for var in set(re.findall(r"\bvar\.(\w+)", code)):
            assert var in variables, f"{folder.name}: var.{var} is not declared"
        for loc in set(re.findall(r"\blocal\.(\w+)", code)):
            assert loc in local_names, f"{folder.name}: local.{loc} is not defined"
        for kind, name in set(re.findall(rf"(?<![\w.])({TYPES})\.(\w+)", code)):
            assert (kind, name) in resources, f"{folder.name}: {kind}.{name} is used but not declared"
        for kind, name in set(re.findall(rf"\bdata\.({TYPES})\.(\w+)", code)):
            assert (kind, name) in datas, f"{folder.name}: data.{kind}.{name} is used but not declared"


def test_start_up_script_gets_every_value_it_asks_for():
    script = (ROOT / "infra" / "app_user_data.sh.tftpl").read_text()
    asked = set(re.findall(r"\$\{(\w+)\}", script))
    given = set(re.findall(r"^\s+(\w+)\s+=", re.search(r"templatefile\([^{]*\{(.*?)\n\s*\}\)", (ROOT / "infra" / "app.tf").read_text(), re.S).group(1), re.M))
    assert asked == given, f"asked for {asked - given}, given but unused {given - asked}"
    assert "$$" not in script and "%{" not in script


def test_the_five_alarms_match_guide_05_and_the_dashboard():
    notify = (ROOT / "infra" / "notify.tf").read_text()
    names = set(re.findall(r'^\s+"([a-z-]+)"\s+=\s+\{', notify, re.M))
    dash = (ROOT / "ops" / "dashboard.json").read_text()
    assert names == {a.removeprefix("alarm:novabank-") for a in re.findall(r"alarm:novabank-[a-z-]+", dash)}


def test_the_terraform_stack_has_every_piece_the_console_stack_has():
    text = _text(ROOT / "infra")
    for needed in ["aws_instance", "aws_security_group", "aws_iam_instance_profile", "aws_lambda_function", "aws_bedrockagentcore_gateway",
                   "aws_bedrockagentcore_memory", "aws_bedrock_guardrail", "aws_bedrockagentcore_agent_runtime", "aws_sns_topic",
                   "aws_cloudwatch_metric_alarm", "aws_cloudwatch_dashboard", "aws_ssm_parameter", "aws_budgets_budget", "aws_s3_bucket"]:
        assert f'resource "{needed}"' in text, f"Terraform lacks {needed}"


def test_the_pipeline_only_needs_the_variables_the_guides_explain():
    used = set(re.findall(r"vars\.(\w+)", (ROOT / ".github" / "workflows" / "pipeline.yml").read_text()))
    docs = "\n".join(p.read_text() for p in (ROOT / "docs").glob("1[02]-*.md"))
    missing = {v for v in used if v not in docs}
    assert not missing, f"guides 10 and 12 never explain the GitHub variable(s): {missing}"
