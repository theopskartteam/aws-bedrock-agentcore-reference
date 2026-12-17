"""Checks the zips in build/zips/ before you upload them. Prints 'zip OK' for each good one; exits 1 if any is wrong.
  python3 scripts/verify_zips.py [folder]     (default: build/zips)
Why: a zip with a missing file only fails later, inside AgentCore, with an error that does not say why."""
import os
import sys
import zipfile

AGENTS = ["coordinator", "intake", "document", "policy", "credit", "compliance", "decision"]


def check(path, role):
    names = set()
    with zipfile.ZipFile(path) as z:
        if z.testzip():
            return ["the zip is damaged, build again"]
        names = set(z.namelist())
    need = ["lambda_handler.py", "novabank/core/"] if role == "tools" else \
        ["main.py", "novabank/__init__.py", "novabank/core/agent.py", f"novabank/agents/{role}/"]
    problems = [f"missing {n}" for n in need if not any(x == n or x.startswith(n) for x in names)]
    if role == "tools":
        if not any(x.startswith("data/") for x in names):
            problems.append("missing data/")
    else:
        if os.path.getsize(path) < 1_000_000 and not os.environ.get("SKIP_SIZE"):
            problems.append("smaller than 1 MB, so the packages (boto3 and friends) are not inside; build again with internet access")
        others = {x.split("/")[2] for x in names if x.startswith("novabank/agents/") and x.count("/") >= 3}
        if others - {role}:
            problems.append("holds other agents' folders: " + ", ".join(sorted(others - {role})))
    return problems


def main(folder):
    bad = 0
    for role in AGENTS + ["tools"]:
        path = os.path.join(folder, f"novabank-{role}.zip")
        if not os.path.exists(path):
            print(f"FAIL {path}: file not found")
            bad += 1
            continue
        problems = check(path, role)
        if problems:
            bad += 1
            print(f"FAIL {os.path.basename(path)}: " + "; ".join(problems))
        else:
            print(f"zip OK  {os.path.basename(path)}  {os.path.getsize(path) // 1024} KB")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "build/zips"))
