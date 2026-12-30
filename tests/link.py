"""离线模拟 GitHub，直接执行 SKILL.md 的取包片段。"""
import os
import subprocess
import tempfile
import textwrap
from pathlib import Path

root = Path(__file__).resolve().parents[1]
snippet = textwrap.dedent((root / "SKILL.md").read_text().split("```bash\n", 1)[1].split("```", 1)[0])
sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
with tempfile.TemporaryDirectory(prefix="skill smoke ") as tmp:
    # 只允许本地传输，即使重写规则失效也不能访问外部仓库。
    env = dict(PATH=os.environ["PATH"], HOME=tmp, TMPDIR=tmp, GIT_CONFIG_NOSYSTEM="1",
               GIT_ALLOW_PROTOCOL="file", GIT_CONFIG_COUNT="1",
               GIT_CONFIG_KEY_0=f"url.{root.as_uri()}.insteadOf",
               GIT_CONFIG_VALUE_0="https://github.com/sample/deploy-apigee-decision.git",
               OWNER="sample", REPO="deploy-apigee-decision")
    for ref in ("main", sha, "0"*40, "--help"):
        cmd = snippet + '\npython3 -B scripts/gateway.py example\n'
        result = subprocess.run(["bash", "-c", cmd], env=dict(env, REF=ref),
                                capture_output=True, cwd=tmp, text=True)
        if ref in ("main", sha):
            if result.returncode or sha not in result.stdout:
                raise SystemExit(result.stderr or "版本不匹配")
        elif not result.returncode:
            raise SystemExit("无效版本不应通过")
    print("链接取包模拟通过，含 main、固定提交、无效提交与非法输入")
