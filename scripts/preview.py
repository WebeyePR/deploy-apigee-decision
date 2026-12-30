"""根据使用者提供的条件作离线初筛，不访问账号或云端。"""

import argparse


def main(args):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["explicit", "transparent"])
    p.add_argument("--endpoint", help="当前 Vertex AI 主机名，不含路径")
    p.add_argument("--location", help="SDK 中的模型位置")
    for key in ("egress", "inspection", "private-network", "change-client"):
        p.add_argument("--" + key, choices=["yes", "no"])
    a = p.parse_args(args)
    swp = a.mode == "transparent"
    print("离线初筛 · 未连接云端，未授权部署")
    checks = [
        (a.inspection, "允许将对话发送至 Developer API 且允许 global 推理"),
        (a.private_network, "工作负载可连接指定私网"),
    ]
    if swp:
        print("无感隔离试点 · 保留原业务身份。需配置代理和证书，可能需重新部署。")
        print("Extension Processor 官方不支持 ServiceCallout，不能承诺生产支持。")
        checks.extend([
            (a.egress, "可管理出口、代理和证书"),
            (None if not a.endpoint else "yes" if a.endpoint.lower() == "aiplatform.googleapis.com" else "no",
             "SDK 主机为 aiplatform.googleapis.com"),
            (None if not a.location else "yes" if a.location == "global" else "no",
             "SDK 的 location 为 global"),
        ])
    else:
        print("有感私网网关 · 网关服务账号调用 Vertex AI，需限制调用方直接预测权限。")
        checks.append((a.change_client, "可调整 SDK 地址、ID 令牌及证书"))
    print("新建单区每月基础估算（美元）", "2392.50（含 SWP 和 CA）" if swp else "1460（环境）",
          "另计调用、网络、签发和推理等。")
    for value, label in checks:
        if value != "yes":
            print("条件不符" if value == "no" else "待确认", label)
    status = "不适用" if any(v == "no" for v, _ in checks) else (
        "待确认" if any(v is None for v, _ in checks) else "满足初筛条件")
    print("结论", status, "· 仅针对当前文本模板。仍需核对权限、模型及判定服务可用性。")
