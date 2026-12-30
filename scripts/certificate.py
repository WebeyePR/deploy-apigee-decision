"""私有工作区内检查现有 SWP 前端证书。只有指定 import 和确认摘要时才上传。"""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import gateway as g
from infra import render


def inspect_files(cert, key, ca, host):
    for path in (cert, key, ca):
        g.check(
            path.is_file()
            and not path.is_symlink()
            and not path.resolve().is_relative_to(g.ROOT),
            "证书文件必须是仓库外普通文件",
        )
    g.check(key.stat().st_mode & 0o077 == 0, "请限制私钥权限为 600")
    g.check("PRIVATE KEY" not in cert.read_text() + ca.read_text(), "证书链不得含私钥")

    def openssl(*args):
        result = subprocess.run(
            ["openssl", *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            timeout=15,
        )
        g.check(
            result.returncode == 0, "核对 OpenSSL 版本、证书链、代理域名、有效期及密钥"
        )
        return result.stdout

    san = openssl("x509", "-in", cert, "-noout", "-ext", "subjectAltName")
    g.check(b"DNS:" in san, "缺少 DNS SAN")
    openssl(
        "verify",
        "-purpose",
        "sslserver",
        "-verify_hostname",
        host,
        "-CAfile",
        ca,
        "-untrusted",
        cert,
        cert,
    )
    openssl("x509", "-in", cert, "-noout", "-checkend", "604800")
    g.check(
        openssl("x509", "-in", cert, "-pubkey", "-noout")
        == openssl("pkey", "-in", key, "-passin", "pass:", "-pubout"),
        "私钥不匹配",
    )
    return hashlib.sha256(cert.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["check", "import"])
    for name in ("config", "network", "chain", "key", "ca"):
        p.add_argument(name, type=Path)
    p.add_argument("--confirm")
    a = p.parse_args()
    g.verify_package()
    c = json.loads(a.config.read_text())
    d = render(c, json.loads(a.network.read_text()))["deployment"]
    g.check(c["mode"] == "transparent", "仅适用于无感")
    fingerprint = inspect_files(a.chain, a.key, a.ca, d["proxy_host"])
    code = hashlib.sha256(
        json.dumps([c, d, fingerprint], sort_keys=True).encode()
    ).hexdigest()[:20]
    print("证书检查通过，导入确认摘要", code)
    if a.action == "check":
        return
    g.check(a.confirm == code, "请先核对项目、区域、证书名和证书摘要")
    g.P, g.C = c["project"], c
    g.check("certificatemanager.googleapis.com" not in g.identity(), "证书 API 未就绪")
    g.check(
        str(g.gc("projects", "describe", g.P)["projectNumber"]) == d["number"],
        "项目编号不符",
    )
    loc = "--location=" + c["region"]
    base = ("certificate-manager", "certificates")
    g.gc(
        *base,
        "create",
        d["certificate"],
        loc,
        "--certificate-file=" + str(a.chain.resolve()),
        "--private-key-file=" + str(a.key.resolve()),
    )
    record = g.gc(*base, "describe", d["certificate"], loc)
    g.check(
        d["proxy_host"] in record.get("sanDnsnames", [])
        or d["proxy_host"] in record.get("sanDnsNames", []),
        "证书已提交，请人工核对 SAN、通配符及状态，不要重发",
    )
    print("证书已回读，仍需实测 TLS")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        sys.exit("证书步骤异常。若已提交，请先回读，不要重复导入")
