"""离线生成 SWP 三个导入文件，JSON 也是合法的 YAML。"""

import json
import sys

from gateway import scoped, Path, check, validate, verify_package

verify_package()
cfg, number, out = sys.argv[1:]
c = json.loads(Path(cfg).read_text())
validate(c)
check(number.isdigit() and c["mode"] == "transparent", "需要无感配置和项目编号")
p = Path(out)
p.mkdir(mode=0o700)
reg = c["region"]
root = "/locations/" + reg
name = c["environment"]
hosts = ["aiplatform.googleapis.com"]
paths = [
    f"/{v}/projects/{c['project']}/locations/global/{suffix}"
    for v in ("v1", "v1beta1")
    for suffix in ("publishers/google/models/", "endpoints/openapi/chat/completions")
]


def save(key, obj):
    (p / (key + ".yaml")).write_text(json.dumps(obj, indent=2))


save(
    "extension",
    {
        "loadBalancingScheme": "INTERNAL_MANAGED",
        "authority": c["host"],
        "service": c["host"],
        "timeout": "5s",
        "failOpen": False,
        "metadata": {
            "apigee-extension-processor": scoped(c, "transparent-decision"),
            "apigee-request-body": "true",
        },
    },
)
for action in ["CUSTOM", "ALLOW"]:
    policy = {
        "action": action,
        "httpRules": [
            {
                "to": {
                    "operations": [
                        {
                            "hosts": [{"exact": h} for h in hosts],
                            "paths": [{"prefix": x} for x in paths],
                            "methods": ["POST"],
                        }
                    ]
                }
            }
        ],
        "target": {
            "loadBalancingScheme": "INTERNAL_MANAGED",
            "resources": ["projects/" + number + root + "/gateways/" + name],
        },
    }
    if action == "CUSTOM":
        policy.update(
            policyProfile="CONTENT_AUTHZ",
            customProvider={
                "authzExtension": {
                    "resources": [
                        "projects/" + c["project"] + root + "/authzExtensions/" + name
                    ]
                }
            },
        )
    save(action.lower(), policy)
