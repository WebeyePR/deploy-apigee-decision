#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1
unset PYTHONOPTIMIZE
python3 -B - <<'PY'
import json, re, shutil, subprocess, sys
from pathlib import Path

if sys.version_info < (3, 10):
    sys.exit("请安装 Python 3.10+")
if not shutil.which("node") or int(subprocess.check_output(["node", "-p", "process.versions.node.split('.')[0]"])) < 18:
    sys.exit("请安装 Node.js 18+")
for doc in [Path("README.md"), Path("SKILL.md"), *Path("references").glob("*.md")]:
    for link in re.findall(r'\]\(([^)]+)\)', doc.read_text()):
        if link.startswith("https://"):
            continue
        filename, _, anchor = link.partition("#")
        target = doc.parent / filename if filename else doc
        if not target.is_file() or (anchor and not re.search(
            r"^#{1,6} +" + re.escape(anchor) + r"$", target.read_text(), re.M
        )):
            sys.exit(f"{doc} 引用缺失 {link}")
example = json.loads(subprocess.check_output([sys.executable, "-B", "scripts/gateway.py", "example"]))
if not example or any(example.values()):
    sys.exit("示例含预填的客户配置")
print("文档链接和空白配置通过")
PY
for suite in selftest audit_test recovery_test; do
  python3 -B "scripts/$suite.py"
done
python3 -B - <<'PY'
import subprocess, sys
base = [sys.executable, "-B", "scripts/gateway.py", "preview"]
common = ["--inspection", "yes", "--private-network", "yes"]
cases = [
    (["explicit"], "待确认"),
    (["explicit", *common, "--change-client", "yes"], "满足初筛条件"),
    (["transparent", "--location", "regional"], "不适用"),
    (["transparent", "--egress", "no"], "不适用"),
    (["transparent", "--endpoint", "other.example.org"], "不适用"),
    (["transparent", *common, "--egress", "yes", "--location", "global",
      "--endpoint", "aiplatform.googleapis.com"], "满足初筛条件"),
]
for args, expected in cases:
    out = subprocess.check_output(base + args, text=True)
    assert "结论 " + expected in out and "发布确认码" not in out
print("6 项离线初筛通过")
PY
python3 -B tests/infra_test.py
