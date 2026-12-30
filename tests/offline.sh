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
        if not link.startswith("https://") and not (doc.parent / link).is_file():
            sys.exit(f"{doc} 引用缺失 {link}")
example = json.loads(subprocess.check_output([sys.executable, "-B", "scripts/gateway.py", "example"]))
if not example or any(example.values()):
    sys.exit("示例含预填的客户配置")
print("文档链接和空白配置通过")
PY
for suite in selftest audit_test recovery_test; do
  python3 -B "scripts/$suite.py"
done
