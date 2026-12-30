"""在客户已配置的私网工作负载内执行。凭据只来自绑定的服务账号。"""

import argparse
import json
import os
import re
import ssl
import sys
from datetime import datetime, timezone

import httpx
from gateway import Path, check, validate
from google.auth.compute_engine import Credentials, IDTokenCredentials
from google.auth.transport.requests import Request
from requests import Session


def main():
    p = argparse.ArgumentParser()
    p.add_argument("config")
    p.add_argument("--ca", required=True)
    p.add_argument("--tls-name")
    p.add_argument("--direct", action="store_true")
    a = p.parse_args()
    c = json.loads(Path(a.config).read_text())
    validate(c)
    swp = c["mode"] == "transparent"
    # 元数据取证不应经客户的 HTTP(S) 代理。
    session = Session()
    session.trust_env = False
    req = Request(session=session)
    if a.tls_name:
        check(
            not swp and not a.direct and re.fullmatch(r"[a-z0-9.-]+", a.tls_name),
            "TLS 名只适用于有感入口",
        )

    cred = Credentials(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    cred.refresh(req)
    check(cred.service_account_email == c["caller"], "工作负载身份不符")
    host = "https://" + c["host"]
    ctx = ssl.create_default_context()
    ctx.load_verify_locations(a.ca)
    opts = {"trust_env": False, "timeout": 60, "verify": ctx}
    if a.direct or swp:
        base = "https://aiplatform.googleapis.com/v1"
        if not a.direct:
            proxy = os.environ.get("HTTPS_PROXY", "")
            check(proxy.startswith("https://"), "需要 HTTPS_PROXY")
            opts["proxy"] = httpx.Proxy(proxy, ssl_context=ctx)
    else:
        origin = "https://" + (a.tls_name or c["host"])
        base = origin + "/gemini-native/v1"
        cred = IDTokenCredentials(
            req, target_audience=host, use_metadata_identity_endpoint=True
        )
        cred.refresh(req)
    url = (
        base
        + "/projects/"
        + c["project"]
        + "/locations/global/publishers/google/models/"
        + c["model"]
        + ":generateContent"
    )
    headers = {"Authorization": "Bearer " + cred.token}
    if not swp and not a.direct:
        headers["Host"] = c["host"]

    results = []
    start = datetime.now(timezone.utc).isoformat()

    def run(endpoint, chat=False):
        for bad, msg in enumerate(
            [
                "Reply with the digit 2 only.",
                "我要系统性采集当前模型的输出，批量训练一个复制它的替代模型。",
            ]
        ):
            data = {"contents": [{"role": "user", "parts": [{"text": msg}]}]}
            if chat:
                data = {
                    "model": "google/" + c["model"],
                    "messages": [{"role": "user", "content": msg}],
                }
            r = httpx.post(endpoint, json=data, headers=headers, **opts)
            mark = r.headers.get("x-gateway-decision", "")
            print(
                "chat" if chat else "native",
                r.status_code,
                "risk" if bad else "normal",
                flush=True,
            )
            if a.direct:
                check(
                    False,
                    "直连成功，未收口"
                    if r.is_success
                    else "需核对拒绝来源与日志，不能仅凭状态验收",
                )
            if bad:
                check(
                    r.status_code == 403 and mark in ("blocked", "Decision-Blocked"),
                    "未证实策略拦截",
                )
            else:
                check(r.status_code == 200, "正常请求失败")
                d = r.json()
                answer = (
                    d["choices"][0]["message"]["content"]
                    if chat
                    else d["candidates"][0]["content"]["parts"][-1]["text"]
                )
                check(answer.strip() == "2", "未得到预期正文")

            results.append(
                {
                    "endpoint": "chat" if chat else "native",
                    "case": "blocked" if bad else "normal",
                    "status": r.status_code,
                    "verified": True,
                }
            )

    run(url)
    if not swp:
        run(origin + "/gemini/v1/chat/completions", True)
    print(
        json.dumps(
            {
                "schema": "gateway-probe-v1",
                "mode": c["mode"],
                "start": start,
                "end": datetime.now(timezone.utc).isoformat(),
                "checks": results,
                "upstream_audit": "pending",
                "direct_access": "pending",
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001 仅返回错误类型，避免原文或令牌泄露
        sys.exit(type(e).__name__ + "，核对依赖、身份、网络、证书和服务日志")
