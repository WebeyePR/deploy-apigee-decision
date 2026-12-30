"""离线准备首装目录或检查保存计划。绝不执行 apply。"""
import argparse
import ipaddress
import json
import os
import re
import shutil
import sys
from pathlib import Path

from gateway import ROOT, check, validate, verify_package


def network(value):
    block = ipaddress.IPv4Network(value)
    check(any(block.subnet_of(ipaddress.ip_network(x)) for x in
              ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")), "仅支持 RFC1918 IPv4")
    return block


def render(c, options):
    validate(c)
    keys = ("project", "region", "environment", "mode", "host", "caller", "runtime")
    d = {k: c[k] for k in keys}
    swp = c["mode"] == "transparent"
    fields = {"subnet", "attachment", "number"}
    if swp:
        fields.update({"proxy_subnet", "proxy_host", "ca_pool", "certificate"})
    check(isinstance(options, dict) and set(options) == fields and
          all(isinstance(v, str) and v.strip() for v in options.values()),
          "只需填写 " + ", ".join(sorted(fields)))
    d.update(options)
    check(re.fullmatch("[0-9]+", d["number"]), "请填写项目编号")
    check(re.fullmatch(r"(?:https://www[.]googleapis[.]com/compute/v1/)?projects/[a-z0-9-]+/regions/"
                       + re.escape(d["region"]) + "/serviceAttachments/[a-z0-9-]+",
                       d["attachment"]), "服务附件格式或区域不符")
    subnet = network(d["subnet"])
    check(subnet.prefixlen <= 24, "本模板请预留 /24 或更大的普通子网")
    if swp:
        proxy = network(d["proxy_subnet"])
        check(proxy.prefixlen <= 26 and not subnet.overlaps(proxy), "代理子网需独立且不小于 /26")
        check(d["proxy_host"] != d["host"] and re.fullmatch(
            r"(?:[a-z0-9][a-z0-9-]*[.])+[a-z]+", d["proxy_host"]), "代理域名必须独立")
    return {"deployment": d}


def review(plan):
    check(plan.get("errored") is False and plan.get("applyable") is True
          and plan.get("complete") is True, "计划不完整、不可应用或没有变更")
    creates = []
    for item in plan["resource_changes"]:
        actions = item["change"]["actions"]
        if item["mode"] == "data" and actions in (["read"], ["no-op"]):
            continue
        check(actions == ["create"] and not item["change"].get("importing"),
              "首装仅允许新增，发现复用、导入、修改或删除，停止")
        creates.append(item["address"])
    check(creates and not plan.get("resource_drift"), "没有新增资源或检测到漂移")
    print("首装新增", len(creates), "项，待核对权限、费用及授权")
    print(*creates, sep="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    prep = modes.add_parser("prepare")
    prep.add_argument("config", type=Path)
    prep.add_argument("network", type=Path)
    modes.add_parser("review")
    args = parser.parse_args()
    verify_package()
    if args.mode == "review":
        return review(json.load(sys.stdin))
    work = args.config.resolve().parent
    check(not work.is_relative_to(ROOT) and work == args.network.resolve().parent
          and work.stat().st_mode & 0o077 == 0, "配置必须位于同一仓库外私有目录（权限 700）")
    settings = render(json.loads(args.config.read_text()), json.loads(args.network.read_text()))
    dest = work / "infra"
    os.umask(0o077)
    check(not dest.exists(), "已有基础设施目录，先核对状态，禁止重复初始化")
    dest.mkdir()
    for name in ("main.tf", "swp.tf", ".terraform.lock.hcl"):
        shutil.copyfile(ROOT / "infrastructure" / name, dest / name)
    (dest / "terraform.tfvars.json").write_text(json.dumps(settings, indent=2))
    print("准备完成，未访问云端。下一步核对身份并预览 Terraform 计划。")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError):
        sys.exit("请核对文件、网络参数和 Terraform JSON，不要提交原始数据")
