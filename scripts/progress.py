"""同一配置文件旁的私有安装记录。不保存 API 响应、请求正文和凭据。"""

import fcntl
import json
import os
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from shutil import which


def doctor():
    print("本机诊断 · 不访问云端，不创建资源")
    print("Python", sys.version.split()[0])
    missing = []
    for binary, purpose in [
        ("gcloud", "云端操作"),
        ("node", "离线策略验收"),
        ("git", "源码版本追踪"),
        ("bash", "安装命令"),
    ]:
        ready = bool(which(binary))
        print("✓" if ready else "缺少", binary, purpose)
        if not ready:
            missing.append(binary)
    if sys.version_info < (3, 10):
        raise SystemExit("请安装 Python 3.10+")
    print("离线规划可用。先用 preview 选择方案。")
    if "gcloud" in missing:
        print("云端操作暂不可用，需要 Google Cloud CLI。")
    else:
        print("尚未验证云端身份、权限与结算。")


class Journal:
    def __init__(self, config, code):
        self.path = Path(str(Path(config).resolve()) + ".progress.json")
        self.code = code
        self.data = {"plan": code, "events": []}
        self.read()

    def read(self):
        if self.path.is_symlink():
            raise SystemExit("台账不能是符号链接")
        if self.path.exists():
            self.data = json.loads(self.path.read_text())
            if self.data.get("plan") != self.code:
                raise SystemExit(
                    "配置或技能版本已改变。请用原版本核对旧台账，另建目录准备新计划，勿覆盖原记录。"
                )
        return self.data["events"]

    def add(self, stage, state, resource="", operation=""):
        self.data["events"].append(
            {
                "time": int(time.time()),
                "stage": stage,
                "state": state,
                "resource": resource,
                "operation": operation,
            }
        )
        with tempfile.NamedTemporaryFile(
            mode="w", dir=self.path.parent, delete=False
        ) as f:
            json.dump(self.data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name, self.path)

    @contextmanager
    def lock(self):
        with self.path.with_suffix(".lock").open("a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SystemExit("同一目录有安装任务进行中，请先查看 status")
            self.read()
            yield

    def summary(self):
        print("本地执行记录 · 云端可能已变化，网络与 IAM 操作另核对")
        events = self.read()
        if not events:
            print("尚无记录。已存在的项目请先 inventory，不代表云端为空。")
        for event in events:
            print(
                time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(event["time"])),
                event["stage"],
                event["state"],
                event["resource"],
                event["operation"],
            )
        if events and events[-1]["state"] == "提交中":
            print("上次写入结果未知。不要重发，运行 resume 回读后再决定。")

    def submit(self, stage, path, body, api):
        name = body.get("name", "") if isinstance(body, dict) else ""
        label = path.split("?serviceAccount=")[0] + " " + name
        self.add(stage, "提交中", label)
        response = api(path, body)
        op = response.get("name", "")
        if not isinstance(op, str) or "/operations/" not in op:
            op = ""
        revision = str(response.get("revision", ""))
        if revision.isdigit():
            label += " r" + revision
        self.add(stage, "已应答，待核实", label, op)
        return response


def check_operations(g, events):
    """仅 GET 本项目的长操作。旧操作过期时需人工对账，不能推断成功。"""
    for name in dict.fromkeys(e["operation"] for e in events if e.get("operation")):
        prefix = f"organizations/{g.P}/operations/"
        if not isinstance(name, str) or not name.startswith(prefix) or not re.fullmatch(
            r"[A-Za-z0-9_-]+", name[len(prefix):]
        ):
            raise SystemExit("操作名异常或项目不匹配，停止并核对原始操作")
        result = g.api("/operations/" + name[len(prefix):], absent=True)
        if not result or result.get("name") != name:
            raise SystemExit("操作不存在或回读不一致，请核对资源与管理审计，勿重发")
        if "error" in result:
            raise SystemExit("长操作失败，请核查操作详情并对账，不自动重试")
        if result.get("done") is not True:
            raise SystemExit("长操作尚未完成，请稍后再次只读回查，勿重发")
        print("长操作已完成，仍需核对实际资源", name)


def resume(g, j):
    """只读查找接续点。资源存在不构成归属证明。"""
    j.summary()
    check_operations(g, j.read())
    tests = [x for x in j.read() if x["stage"] == "decision-test"]
    if not tests or tests[-1]["state"] != "通过":
        print("缺少本计划合成测试通过记录。先确认送检许可及测试费用。")
    uncertain = bool(j.read() and j.read()[-1]["state"] == "提交中")
    if uncertain:
        print("本次仅提供证据。原计划保持暂停，不能自动补建。")
    for stage, (path, body) in g.foundation(g.C).items():
        if stage == "org":
            value = g.api(absent=True)
            if value and value.get("state") == "ACTIVE":
                g.require_org()
        elif stage.startswith("attach-"):
            field = (
                "attachments"
                if stage == "attach-instance"
                else "environmentGroupAttachments"
            )
            items = g.rows(path, field)
            value = next(
                (x for x in items if x["environment"] == g.C["environment"]), None
            )
        else:
            value = g.api(path + "/" + body["name"], absent=True)
        if value is None:
            print(
                "首个未找到的资源",
                stage,
                "。先核对未完成操作、资源别名和归属。确认缺失后才可按原授权单独补建。",
            )
            return
        if value.get("state", "ACTIVE") != "ACTIVE":
            print(stage, "状态", value["state"], "请等待或检查操作错误，不要重建。")
            return
        if stage == "instance":
            g.check(value.get("location") == g.C["region"], "实例区域不符")
        if stage == "environment":
            g.check_environment(value)
        if stage == "group":
            g.check(value.get("hostnames") == [g.C["host"]], "环境组域名不符")
        print("已找到", stage)
    files = g.inspect()
    deployed = g.deployments()
    for row in deployed:
        print(
            "已有部署",
            row.get("apiProxy"),
            row.get("revision"),
            row.get("state", "待查"),
        )
    found = []
    for path in ["/keyvaluemaps/decisions-runtime", "/keyvaluemaps/gemini-routing"] + (
        [] if g.C["mode"] == "transparent" else ["/targetservers/vertex-ai-global"]
    ):
        if g.api(g.E + path, absent=True) is not None:
            found.append(path)
    for n in files:
        path = ("/sharedflows/" if n == g.scoped(g.C, "gemini-decision2-shared") else "/apis/") + n
        if g.api(path, absent=True) is not None:
            found.append(path)
    if found or deployed:
        print(
            "检测到既有资源（不代表完成验收）",
            found,
            "。禁止再次 publish，按 verify.md 逐项核对修订、绑定、判定开关及验收。",
        )
    elif not uncertain and not any(e["stage"] == "publish" for e in j.read()):
        print("未发现同名发布资源。核实 PSC、DNS、身份与测试记录，再按授权发布。")
