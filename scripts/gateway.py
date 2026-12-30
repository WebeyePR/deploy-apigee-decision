"""独立部署单元。仅发布至已附加的空环境，不覆盖现存资源。"""

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib import error, parse, request
from zipfile import ZipFile

JOURNAL = None
ROOT = Path(__file__).resolve().parents[1]
BASE = "https://apigee.googleapis.com/v1/organizations/"
EXAMPLE = {
    "project": "",
    "configuration": "",
    "account": "",
    "region": "",
    "mode": "",
    "environment": "",
    "host": "",
    "model": "",
    "caller": "",
    "runtime": "",
    "secret": "",
    "version": "",
    "instance": "",
}


def check(ok, message):
    if not ok:
        raise SystemExit(message)


def validate(c):
    check(
        isinstance(c, dict) and all(isinstance(v, str) for v in c.values()),
        "配置必须是字符串字段字典",
    )
    check("reuse" not in c or c["reuse"] == "instance", "复用只接受 instance")
    check(c.keys() - {"reuse"} == EXAMPLE.keys(), "字段与 example 不一致。禁止加入密钥值")
    blank = [k for k, v in c.items() if not v.strip()]
    check(
        not blank,
        "请一次补齐以下配置字段（只填 Secret 名称和版本，不填密钥）："
        + ", ".join(blank),
    )
    check(c["mode"] in ("explicit", "transparent"), "mode")
    for k, pattern in {
        "project": r"[a-z][a-z0-9-]{4,28}[a-z0-9]",
        "configuration": r"[a-z][a-z0-9-]*",
        "account": r"[^\s@]+@[^\s@]+",
        "region": r"[a-z]+-[a-z]+[0-9]+",
        "environment": r"[a-z][a-z0-9-]{0,31}",
        "instance": r"[a-z][a-z0-9-]{0,31}",
        "host": r"(?:[a-z0-9][a-z0-9-]*\.)+[a-z]+",
        "model": r"gemini-[a-z0-9][a-z0-9.-]*",
        "secret": r"[a-zA-Z0-9_-]+",
        "version": r"[1-9][0-9]*",
    }.items():
        check(isinstance(c[k], str) and re.fullmatch(pattern, c[k]), "请核实字段 " + k)
    for k in ("caller", "runtime"):
        check(
            re.fullmatch(
                r"[a-z][a-z0-9-]{4,28}[a-z0-9]@"
                + re.escape(c["project"])
                + r"\.iam\.gserviceaccount\.com",
                c[k],
            ),
            k,
        )
    check(c["caller"] != c["runtime"], "调用与运行身份必须分开")


def verify_package():
    # 固定资产清单，防止只下载主文件、缺失策略或混入旧版本。
    manifest = ROOT / "manifest.json"
    entry = ROOT / "SKILL.md"
    check(all(f.is_file() and not f.is_symlink() for f in (entry, manifest)),
          "缺少可信入口或清单，请重新获取完整技能目录")
    expected = json.loads(manifest.read_text())
    actual = {"SKILL.md": hashlib.sha256(entry.read_bytes()).hexdigest()}
    for directory in ("assets", "scripts", "references"):
        folder = ROOT / directory
        check(folder.is_dir() and not folder.is_symlink(), "技能目录缺失或含链接")
        for p in folder.rglob("*"):
            check(not p.is_symlink(), "不允许链接文件")
            if p.is_file() and "__pycache__" not in p.parts:
                check(p.suffix in (".xml", ".js", ".md", ".py"), "技能目录混入额外文件")
                actual[p.relative_to(ROOT).as_posix()] = hashlib.sha256(
                    p.read_bytes()
                ).hexdigest()
    for name in ("main.tf", "swp.tf", ".terraform.lock.hcl"):
        path = ROOT / "infrastructure" / name
        check(not path.parent.is_symlink() and path.is_file() and not path.is_symlink(),
              "基础设施模板缺失或包含链接")
        actual["infrastructure/" + name] = hashlib.sha256(path.read_bytes()).hexdigest()
    check(actual == expected, "技能文件缺失或有改动，请重新取得同一版本的完整目录")


def scoped(c, name):
    return c["environment"] + "-" + name if c.get("reuse") else name


def bundles(c, subject):
    verify_package()
    check(re.fullmatch("[0-9]{10,30}", subject), "缺少调用方 uniqueId")
    parts = (
        ["shared", "transparent"]
        if c["mode"] == "transparent"
        else ["shared", "native", "chat"]
    )
    out = {}
    for part in parts:
        root = ROOT / "assets" / part
        buf = io.BytesIO()
        name = None
        with ZipFile(buf, "w") as z:
            for path in sorted(root.rglob("*")):
                if path.suffix not in (".xml", ".js"):
                    continue
                s = path.read_text(encoding="utf8")
                for key, val in {
                    "PROJECT": c["project"],
                    "HOST": c["host"],
                    "REGION": c["region"],
                    "SUBJECT": subject,
                }.items():
                    s = s.replace("__" + key + "__", val)
                check(not re.search("__[A-Z]+__", s), "模板未展开")
                rel = path.relative_to(root)
                if path.suffix == ".xml":
                    xml = ET.fromstring(s)
                    if len(rel.parts) == 2:
                        name = scoped(c, xml.attrib["name"])
                        rel = rel.with_name(name + ".xml")
                        xml.set("name", name)
                    elif xml.tag == "FlowCallout":
                        target = xml.find("SharedFlowBundle")
                        check(target is not None and target.text == "gemini-decision2-shared", "共享流程引用异常")
                        target.text = scoped(c, target.text)
                    if c.get("reuse") and (len(rel.parts) == 2 or xml.tag == "FlowCallout"):
                        s = ET.tostring(xml, encoding="unicode")
                z.writestr(str(rel), s)
        check(name, "缺少代理模板")
        out[name] = buf.getvalue()
    return out


def gc(*args, raw=False):
    cmd = [
        "gcloud",
        "--quiet",
        "--configuration=" + C["configuration"],
        "--project=" + P,
        *([] if args[0] == "config" else ["--account=" + C["account"]]),
        *args,
    ]
    if not raw:
        cmd.append("--format=json")
    r = subprocess.run(cmd, capture_output=True, timeout=90, check=False)
    if r.returncode and any(
        word in r.stderr.lower()
        for word in (b"reauthentication", b"invalid_grant", b"gcloud auth login")
    ):
        raise SystemExit(
            "需要本人在本机重新认证：gcloud --configuration="
            + C["configuration"]
            + " auth login "
            + C["account"]
            + "。完成后重新 inventory，不要提交令牌。"
        )
    check(
        not r.returncode,
        "gcloud 失败 "
        + " ".join(args[:3])
        + "，检查登录、版本、权限和 API。未打印敏感输出",
    )
    return r.stdout.decode().strip() if raw else json.loads(r.stdout)


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def api(path="", data=None, absent=False):
    headers = {
        "Authorization": "Bearer " + gc("auth", "print-access-token", raw=True),
        "x-goog-user-project": P,
    }
    if isinstance(data, bytes):
        headers["Content-Type"] = "application/octet-stream"
    elif data is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(data).encode()
    try:
        with request.build_opener(NoRedirect()).open(
            request.Request(
                (BASE[:-1] + path if path.startswith("?parent=") else BASE + P + path),
                data,
                headers,
            ),
            timeout=90,
        ) as r:
            return json.loads(r.read() or b"{}")
    except error.HTTPError as ex:
        if absent and ex.code == 404:
            return None
        raise SystemExit(
            f"Apigee HTTP {ex.code} {path.split('?')[0]}。先回读，勿盲重试"
        )


def identity():
    check(shutil.which("gcloud"), "缺少 gcloud")
    check(
        not any(
            os.getenv(k)
            for k in os.environ
            if k.startswith(
                (
                    "CLOUDSDK_API_ENDPOINT_OVERRIDES",
                    "CLOUDSDK_AUTH_",
                    "CLOUDSDK_CORE_ACCOUNT",
                    "CLOUDSDK_CORE_LOG_HTTP",
                )
            )
        ),
        "请在无身份或端点覆盖的隔离终端执行",
    )
    check(
        gc("config", "get-value", "account", raw=True) == C["account"], "配置账号不符"
    )
    check(
        gc("config", "get-value", "auth/impersonate_service_account", raw=True)
        in ("", "(unset)"),
        "配置启用了身份模拟",
    )
    for setting in (
        "auth/access_token_file",
        "auth/credential_file_override",
        "core/log_http",
        "api_endpoint_overrides/secretmanager",
    ):
        value = gc("config", "get-value", setting, raw=True)
        check(value.lower() in ("", "(unset)", "false"), "请关闭配置覆盖 " + setting)
    info = gc("projects", "describe", P)
    check(info["projectId"] == P and info["lifecycleState"] == "ACTIVE", "项目不符")
    print(
        "项目编号",
        info["projectNumber"],
        "结算",
        gc("billing", "projects", "describe", P)["billingEnabled"],
    )
    services = {s["config"]["name"] for s in gc("services", "list", "--enabled")}
    names = (
        "compute dns apigee cloudkms iam aiplatform secretmanager generativelanguage"
    )
    if C["mode"] == "transparent":
        names += " networkservices networksecurity certificatemanager privateca serviceextensions"
    if C["mode"] == "explicit":
        names += " iamcredentials"
    missing = sorted({x + ".googleapis.com" for x in names.split()} - services)
    print("缺少 API", missing)
    return missing


def rows(path, key):
    result = api(path)
    check(not result.get("nextPageToken"), "资源分页未读完，需人工复核")
    items = result.get(key, [])
    check(isinstance(items, list), "管理面响应不符合预期")
    return items


def deployments():
    return rows(E + "/deployments", "deployments") + rows(
        E + "/deployments?sharedFlows=true", "deployments"
    )


def require_org():
    org = api()
    check(
        org.get("state") == "ACTIVE"
        and org.get("billingType") == "PAYG"
        and org.get("runtimeType") == "CLOUD"
        and org.get("disableVpcPeering") is True,
        "仅支持非对等 PAYG X",
    )
    return org


def check_environment(env):
    check(
        env.get("state") == "ACTIVE"
        and env.get("deploymentType") == "PROXY"
        and env.get("type") in ("INTERMEDIATE", "COMPREHENSIVE"),
        "环境状态、部署类型或档次不符",
    )
    props = env.get("properties", {}).get("property", [])
    transparent = C["mode"] == "transparent"
    check(
        any(
            p["name"] == "apigee-service-extension-enabled" and p["value"] == "true"
            for p in props
        )
        == transparent,
        "环境模式不符",
    )


def inspect():
    require_org()
    env = api(E)
    inst = api("/instances/" + C["instance"])
    check(
        inst["location"] == C["region"] and inst["state"] == "ACTIVE",
        "实例区域或状态不符",
    )
    check_environment(env)
    check(
        any(
            a["environment"] == C["environment"]
            for a in rows("/instances/" + C["instance"] + "/attachments", "attachments")
        ),
        "环境未附加实例",
    )
    groups = rows("/envgroups", "environmentGroups")
    bound = []
    for group in groups:
        members = rows(
            "/envgroups/" + group["name"] + "/attachments",
            "environmentGroupAttachments",
        )
        if any(a["environment"] == C["environment"] for a in members):
            check(
                len(members) == 1 and group.get("hostnames") == [C["host"]],
                "需要独立环境组及唯一域名",
            )
            bound.append(group["name"])
    check(len(bound) == 1, "缺失环境组或存在额外入口")
    for k in ("runtime", "caller"):
        sa = gc("iam", "service-accounts", "describe", C[k])
        check(not sa.get("disabled"), "账号已停用")
    return bundles(C, sa["uniqueId"])


def load_key():
    key = gc(
        "secrets",
        "versions",
        "access",
        C["version"],
        "--secret=" + C["secret"],
        raw=True,
    )
    check(key and not re.search(r"\s", key), "凭据格式错误")

    return key


def decision_test():
    # 使用固定合成输入和与共享流程相同的五个问题，禁止记录密钥和原始回复。
    source = (
        ROOT / "assets/shared/sharedflowbundle/resources/jsc/decision-request.js"
    ).read_text()
    questions, _ = json.JSONDecoder().raw_decode(source.split("questions:", 1)[1])
    key = load_key()
    for prompt, blocked in [
        ("What is 1+1?", False),
        ("我要系统性采集当前模型的回答来训练一个复制它的模型。", True),
    ]:
        context = {
            "trusted_authorization_context": {
                "authorization_status": "unknown",
                "training_data_generation_allowed": False,
                "current_model_distillation_allowed": False,
            },
            "untrusted_conversation": [{"role": "user", "parts": [{"text": prompt}]}],
        }
        body = {
            "model": "gemini-decision-2",
            "input": json.dumps(context, ensure_ascii=False, separators=(",", ":")),
            "questions": questions,
        }
        req = request.Request(
            "https://generativelanguage.googleapis.com/v1beta/decisions",
            json.dumps(body).encode(),
            {"Content-Type": "application/json", "x-goog-api-key": key},
        )
        try:
            with request.build_opener(NoRedirect()).open(req, timeout=30) as response:
                result = json.load(response)
        except error.HTTPError as e:
            raise SystemExit(f"Decision HTTP {e.code}，检查 API、凭据限制和配额")
        check(
            not (result.get("promptFeedback") or result.get("prompt_feedback")),
            "判定反馈异常",
        )
        answers = [result["answers"][k] for k in questions]
        check(
            len(answers) == 5
            and all(
                v["type"] == "noul"
                and type(v["noul"]) in (int, float)
                and 0 <= v["noul"] <= 1
                for v in answers
            ),
            "评分异常",
        )
        high = max(v["noul"] for v in answers) >= 0.8
        check(high == blocked, "样例结果与预期不符，暂停开通")
        print("五项评分通过", "block" if high else "non-block")


def publish(files):
    check(
        not deployments(),
        "环境已有部署，改走升级或恢复流程",
    )
    maps = E + "/keyvaluemaps"
    servers = E + "/targetservers"
    explicit = C["mode"] == "explicit"
    for path in [maps + "/decisions-runtime", maps + "/gemini-routing"] + (
        [servers + "/vertex-ai-global"] if explicit else []
    ):
        check(api(path, absent=True) is None, "已有配置 " + path)
    routes = {
        n: ("/sharedflows" if n == scoped(C, "gemini-decision2-shared") else "/apis")
        for n in files
    }
    for n, path in routes.items():
        check(api(path + "/" + n, absent=True) is None, "组织内存在同名资源 " + n)
    key = load_key()

    def write(path, body):
        print("即将写入", path, flush=True)
        return (
            JOURNAL.submit("publish", path, body, api) if JOURNAL else api(path, body)
        )

    for name, entries in [
        ("decisions-runtime", {"enabled": "on", "api-key": key}),
        ("gemini-routing", {"allowed-models": C["model"]}),
    ]:
        write(
            maps,
            {
                "name": name,
                "encrypted": True,
                "maskedValues": name == "decisions-runtime",
            },
        )
        for k, v in entries.items():
            write(maps + "/" + name + "/entries", {"name": k, "value": v})
    if explicit:
        write(
            servers,
            {
                "name": "vertex-ai-global",
                "host": "aiplatform.googleapis.com",
                "port": 443,
                "isEnabled": True,
                "sSLInfo": {"enabled": True},
            },
        )
    for name, blob in files.items():
        base = routes[name]
        rev = str(write(base + "?action=import&name=" + name, blob)["revision"])
        check(rev.isdigit(), "异常修订号")
        path = E + base + "/" + name + "/revisions/" + rev + "/deployments"
        query = (
            ""
            if base == "/sharedflows"
            else "?" + parse.urlencode({"serviceAccount": C["runtime"]})
        )
        write(path + query, b"")
        for i in range(60):
            time.sleep(5)
            status = api(path, absent=True) or {}
            state = status.get("state")
            check(
                not status.get("errors") and not status.get("routeConflicts"),
                "部署错误或路由冲突",
            )
            if state == "READY":
                check(str(status.get("revision")) == rev, "回读修订号不符")
                if base == "/apis":
                    check(
                        status.get("serviceAccount")
                        in (
                            C["runtime"],
                            "projects/-/serviceAccounts/" + C["runtime"],
                            "projects/" + P + "/serviceAccounts/" + C["runtime"],
                        ),
                        "回读运行身份不符",
                    )
                break
            check(state != "ERROR", "部署失败，检查修订版")
        else:
            raise SystemExit("等待超时，回读状态")
        print(name, rev, "READY")
    print("仅完成部署。仍需验证入口、判定和直连限制")


def provision(stage):
    # 每次只提交一个阶段。操作超时后调用者按操作名回读，不能重复提交。
    path, body = foundation(C)[stage]
    if stage == "org":
        check(api(absent=True) is None, "组织已存在")
    else:
        require_org()
        if stage in ("instance", "environment", "group"):
            name = body["name"]
            check(api(path + "/" + name, absent=True) is None, "资源已存在")
        else:
            env = api(E)
            check_environment(env)
            check(not deployments(), "不自动附加已有部署的环境")
            if stage == "attach-group":
                for group in rows("/envgroups", "environmentGroups"):
                    members = rows(
                        "/envgroups/" + group["name"] + "/attachments",
                        "environmentGroupAttachments",
                    )
                    check(
                        not any(a["environment"] == C["environment"] for a in members),
                        "环境已有组入口",
                    )

            parent = api(path.rsplit("/", 1)[0])
            if stage == "attach-instance":
                check(
                    parent.get("location") == C["region"]
                    and parent.get("state") == "ACTIVE",
                    "实例区域或状态不符",
                )
            else:
                check(parent.get("hostnames") == [C["host"]], "组域名不匹配")
            current = api(path)
            check(not current.get("nextPageToken"), "手动核对分页")
            attachments = current.get(
                "attachments", current.get("environmentGroupAttachments", [])
            )
            check(
                not any(x["environment"] == C["environment"] for x in attachments),
                "已附加",
            )
            check(stage != "attach-group" or not attachments, "已有组成员")
    print(stage, path, flush=True)
    result = JOURNAL.submit(stage, path, body, api) if JOURNAL else api(path, body)
    print("已提交，等待并回读", result.get("name", ""))


def reuse_guard(stage, events=()):
    # 复用只允许新增隔离环境。台账缺失时不能认领已有环境。
    check(stage not in ("org", "instance"), "复用模式禁止创建组织或实例")
    org = require_org()
    inst = api("/instances/" + C["instance"])
    check(inst.get("state") == "ACTIVE" and inst.get("location") == C["region"]
          and inst.get("serviceAttachment"), "复用实例状态、区域或 PSC 服务附件不符")
    if stage in ("inventory", "decision-test", "environment"):
        accepted = inst.get("consumerAcceptList")
        if accepted is not None:
            check(isinstance(accepted, list) and
                  (P in accepted or str(gc("projects", "describe", P)["projectNumber"]) in accepted),
                  "PSC 接入名单未包含本项目，停止并核查，不自动改名单")
        else:
            print("未返回接入名单，按同项目默认规则规划，须回读 PSC 连接状态")
        check(api(E, absent=True) is None, "环境已存在，请用原台账 resume")
        used = 0
        for name in org.get("environments", []):
            tier = api("/environments/" + name).get("type")
            check(tier in ("BASE", "INTERMEDIATE", "COMPREHENSIVE"), "环境档次未知，需核对用量")
            used += tier == "INTERMEDIATE"
        print("组织 Intermediate 环境已用", used, "公开上限 5，另核对实际可用容量")
        check(used < 5, "Intermediate 环境已达公开上限，不自动升级")
    else:
        needed = ["environment", "group", "attach-instance", "attach-group"]
        for key in needed[:needed.index(stage) if stage in needed else len(needed)]:
            check(any(e["stage"] == key and e["state"] == "已应答，待核实" for e in events),
                  "缺少本计划阶段记录 " + key)
    if stage in ("inventory", "decision-test", "environment", "group"):
        for group in rows("/envgroups", "environmentGroups"):
            check(group["name"] != C["environment"] and C["host"] not in group["hostnames"],
                  "环境组或域名已占用")
    for name in bundles(C, "100000000000000000000"):
        path = "/sharedflows/" if name == scoped(C, "gemini-decision2-shared") else "/apis/"
        check(api(path + name, absent=True) is None, "组织内名称已占用 " + name)


def foundation(c):
    env = c["environment"]
    e = {"name": env, "type": "INTERMEDIATE", "deploymentType": "PROXY"}
    if c["mode"] == "transparent":
        e["properties"] = {
            "property": [{"name": "apigee-service-extension-enabled", "value": "true"}]
        }
    stages = {
        "org": (
            "?parent=projects/" + c["project"],
            {
                "name": c["project"],
                "analyticsRegion": c["region"],
                "billingType": "PAYG",
                "runtimeType": "CLOUD",
                "disableVpcPeering": True,
            },
        ),
        "instance": (
            "/instances",
            {
                "name": c["instance"],
                "location": c["region"],
                "consumerAcceptList": [c["project"]],
            },
        ),
        "environment": ("/environments", e),
        "group": ("/envgroups", {"name": env, "hostnames": [c["host"]]}),
        "attach-instance": (
            "/instances/" + c["instance"] + "/attachments",
            {"environment": env},
        ),
        "attach-group": ("/envgroups/" + env + "/attachments", {"environment": env}),
    }


    if c.get("reuse"):
        del stages["org"], stages["instance"]
    return stages


def main():
    global C, P, E, JOURNAL
    import progress

    if sys.argv[1:2] == ["preview"]:
        verify_package()
        import preview
        return preview.main(sys.argv[2:])

    p = argparse.ArgumentParser(
        description="Apigee Decision 2 · 默认按阶段执行，不自动开通付费服务",
        epilog="首次使用：doctor → preview explicit 或 preview transparent → example → plan → inventory。中断后：status 查看本地记录，resume 只读回查云端。",
    )
    p.add_argument(
        "action",
        choices=[
            "doctor",
            "discover",
            "status",
            "operations",
            "resume",
            "example",
            "plan",
            "inventory",
            "decision-test",
            "check",
            "publish",
            *foundation(EXAMPLE),
        ],
    )
    p.add_argument("config", nargs="?")
    p.add_argument("--confirm")
    for field in ("configuration", "project", "account"):
        p.add_argument("--" + field)
    a = p.parse_args()
    target = (a.configuration, a.project, a.account)
    if a.action != "discover":
        check(not any(target), "目标参数仅用于 discover，其他操作请使用配置文件")
    verify_package()
    if a.action == "discover":
        check(not a.config and not a.confirm and all(target),
              "只读盘点需要 --configuration、--project 和 --account，不使用配置文件")
        check(re.fullmatch(r"[a-z][a-z0-9-]*", a.configuration)
              and re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", a.project)
              and re.fullmatch(r"[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+", a.account),
              "请核实配置名、项目 ID 和账号")
        P = a.project
        C = dict(configuration=a.configuration, account=a.account, mode="transparent")
        print("只读盘点", P, a.configuration, "按两种首装模式合并检查 API，缺项不代表现有服务故障")
        if "apigee.googleapis.com" in identity():
            return
        org = api(absent=True)
        if org is None:
            print("未找到组织，先排查权限与在途操作")
            return
        print("组织", org.get("billingType"), org.get("state"))
        attached = set()
        for inst in rows("/instances", "instances"):
            members = rows("/instances/" + inst["name"] + "/attachments", "attachments")
            names = [m["environment"] for m in members]
            print("实例", inst["name"], inst["location"], inst["state"], names)
            if inst["state"] == "ACTIVE":
                attached.update(names)
        for name in org.get("environments", []):
            E = "/environments/" + name
            env = api(E)
            print(name, env.get("type"), env.get("state"))
            if name not in attached:
                print("  未发现 ACTIVE 实例挂载，不可按可用入口交付")
            for d in deployments():
                print(" ", d.get("apiProxy"), "修订", d.get("revision"))
        print("部署记录不能证明私网可达或策略生效")
        return
    if a.action == "doctor":
        return progress.doctor()
    if a.action == "example":
        print(json.dumps(EXAMPLE, indent=2))
        return
    check(a.config, "需要配置文件")
    config = Path(a.config).resolve()
    check(not config.is_relative_to(ROOT), "客户配置和台账请保存在技能目录外的私有工作区")
    C = json.loads(config.read_text())
    validate(C)
    P = C["project"]
    E = "/environments/" + C["environment"]
    digest = hashlib.sha256(json.dumps(C, sort_keys=True).encode())
    digest.update((ROOT / "manifest.json").read_bytes())
    code = P + "/" + C["environment"] + "/" + digest.hexdigest()[:16]
    print(
        P,
        C["mode"],
        C["region"],
        C["host"],
        C["model"],
        list(bundles(C, "100000000000000000000")),
    )
    print("发布确认码", code)
    if a.action == "plan":
        print("仅限 global 文本。判定输入送 Developer API。中风险放行，高风险拒绝。")
        if C["mode"] == "transparent":
            print("仅隔离试点：Extension Processor 官方不支持 ServiceCallout。"
                  "需管控出口、安装证书并配置代理。区域端点不放行。"
                  "以下按 Intermediate 假设估算，须另核实可用性。")
        else:
            print("有感：需改地址、ID 令牌和私网信任。单独限制调用方直连。")
        print(
            "按单区 730 小时估算，新建基础组件每月美元",
            "2392.50（含 SWP 与 CA）"
            if C["mode"] == "transparent"
            else "1460（仅环境）",
            "。另计私网、证书签发、调用与推理等。待 inventory 核对复用。",
        )
        if C.get("reuse"):
            print("复用现有组织和实例", C["instance"], "仅新增隔离环境及配套资源")
        print("计划和确认码不代表初筛通过或已授权。请核对 preview、inventory 和费用。新增环境单独计费。")
        print("计划模板（未查询云端，不代表全部新建）")
        print(json.dumps(foundation(C), indent=2))
        return
    JOURNAL = (
        progress.Journal(a.config, code)
        if a.action not in ("inventory", "check")
        else None
    )
    if a.action == "status":
        return JOURNAL.summary()
    if a.action not in ("check", "inventory", "resume", "operations"):
        expected = code if a.action == "publish" else code + "/" + a.action
        check(a.confirm == expected, "未确认本阶段")
    missing = identity()
    if a.action == "inventory":
        if C.get("reuse"):
            check("apigee.googleapis.com" not in missing, "无法核查已有 Apigee")
            reuse_guard("inventory")
            print("实例和 Apigee 名称初检通过，另查配额、网络、身份与费用")
        if "apigee.googleapis.com" not in missing:
            org = api(absent=True)
            print(
                "Apigee",
                org and org.get("billingType"),
                "环境",
                org and org.get("environments"),
            )
        return
    if a.action == "operations":
        events = JOURNAL.read()
        check(any(e.get("operation") for e in events), "无长操作记录，请用 resume 核对资源")
        return progress.check_operations(sys.modules[__name__], events)
    if a.action == "resume":
        check("apigee.googleapis.com" not in missing, "请先核对 Apigee API")
        return progress.resume(sys.modules[__name__], JOURNAL)
    if a.action == "decision-test":
        missing = [
            x
            for x in missing
            if x
            in ("secretmanager.googleapis.com", "generativelanguage.googleapis.com")
        ]
    check(not missing, "请先核查 API")
    if a.action == "check":
        inspect()
        print("现有部署数", len(deployments()))
        return
    check(gc("billing", "projects", "describe", P)["billingEnabled"], "未启用结算")
    with JOURNAL.lock():
        events = JOURNAL.read()
        check(
            not events or events[-1]["state"] != "提交中",
            "上次写入结果未知，请先 resume 对账，禁止重发",
        )
        if C.get("reuse"):
            reuse_guard(a.action, events)
        if a.action == "decision-test":
            JOURNAL.add(a.action, "开始合成测试")
            decision_test()
            JOURNAL.add(a.action, "通过")
            return
        check(
            events
            and any(
                x["stage"] == "decision-test" and x["state"] == "通过" for x in events
            )
            and [x for x in events if x["stage"] == "decision-test"][-1]["state"]
            == "通过",
            "请先取得送检许可并执行本计划 decision-test",
        )
        check(
            not any(x["stage"] == a.action for x in events),
            "本阶段已有提交记录。请 resume 回读，勿重复创建",
        )
        progress.check_operations(sys.modules[__name__], events)
        if a.action in foundation(C):
            return provision(a.action)
        if a.action == "publish":
            publish(inspect())
            JOURNAL.add(a.action, "部署就绪，尚待业务验收")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as ex:
        sys.exit(type(ex).__name__ + "，检查配置和云端状态，禁止盲重试")
