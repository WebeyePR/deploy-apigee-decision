"""断网回归：故障条件、辅助资源、附件和发布后的身份。"""

import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import gateway as g


class Audit(unittest.TestCase):
    def setUp(self):
        g.P = "example-123"
        g.E = "/environments/demo"
        g.C = dict(
            g.EXAMPLE,
            project=g.P,
            mode="explicit",
            region="asia-southeast1",
            environment="demo",
            instance="instance",
            host="a.example.test",
            caller="caller@example-123.iam.gserviceaccount.com",
            runtime="gateway@example-123.iam.gserviceaccount.com",
        )
        self.org = {
            "state": "ACTIVE",
            "runtimeType": "CLOUD",
            "billingType": "PAYG",
            "disableVpcPeering": True,
        }

    def test_reuse_only_reads_and_stops_on_conflicts(self):
        g.C["reuse"] = "instance"
        data = {"": self.org, "/envgroups": {},
                "/instances/instance": {"state": "ACTIVE", "location": g.C["region"],
                                       "serviceAttachment": "psc"}}

        def read(path="", *, absent=False):
            return data.get(path)

        with patch.object(g, "api", read):
            g.reuse_guard("inventory")
            inst = data["/instances/instance"]
            with patch.dict(inst, consumerAcceptList=["other"]), patch.object(g, "gc", return_value={"projectNumber": "123"}):
                with self.assertRaises(SystemExit):
                    g.reuse_guard("inventory")
            envs = ["env-" + str(i) for i in range(5)]
            with patch.dict(self.org, environments=envs), patch.dict(data, {
                "/environments/" + n: {"type": "INTERMEDIATE"} for n in envs
            }), self.assertRaises(SystemExit):
                g.reuse_guard("inventory")
            for stage in ("org", "instance", "publish", "attach-instance", "group"):
                with self.assertRaises(SystemExit):
                    g.reuse_guard(stage)
            for path, value in [
                (g.E, {}), ("/apis/demo-gemini-gateway", {}),
                ("/sharedflows/demo-gemini-decision2-shared", {}),
                ("/instances/instance", {"state": "ACTIVE", "location": "other", "serviceAttachment": "psc"}),
                ("/envgroups", {"nextPageToken": "next"}),
                ("/envgroups", {"environmentGroups": [{"name": "old", "hostnames": [g.C["host"]]}]}),
            ]:
                with patch.dict(data, {path: value}), self.assertRaises(SystemExit):
                    g.reuse_guard("decision-test")

    def test_shared_only(self):
        with patch.object(
            g, "api", side_effect=[{}, {"deployments": [{"revision": "2"}]}]
        ) as api:
            with self.assertRaisesRegex(SystemExit, "已有部署"):
                g.publish({})
            self.assertEqual(
                api.call_args.args, (g.E + "/deployments?sharedFlows=true",)
            )

    def test_pagination(self):
        with (
            patch.object(g, "api", return_value={"nextPageToken": "2"}),
            self.assertRaisesRegex(SystemExit, "分页"),
        ):
            g.deployments()

    def test_missing_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("references", "scripts", "assets"):
                shutil.copytree(g.ROOT / name, root / name)
            (root / "infrastructure").mkdir()
            for template in ("main.tf", "swp.tf", ".terraform.lock.hcl"):
                shutil.copy(g.ROOT / "infrastructure" / template, root / "infrastructure")
            for file in ("SKILL.md", "manifest.json"):
                shutil.copy(g.ROOT / file, root)
            original = g.ROOT / "SKILL.md"
            with patch.object(g, "ROOT", root):
                g.verify_package()
                with (root / "SKILL.md").open("a") as entry:
                    entry.write("changed")
                with self.assertRaisesRegex(SystemExit, "文件缺失"):
                    g.verify_package()
                shutil.copy(original, root)
                (
                    root / "assets/shared/sharedflowbundle/policies/Call-Decisions.xml"
                ).unlink()
                with self.assertRaisesRegex(SystemExit, "文件缺失"):
                    g.verify_package()

    def test_wrong_org(self):
        with patch.object(
            g, "api", return_value=dict(self.org, disableVpcPeering=False)
        ) as api:
            with self.assertRaisesRegex(SystemExit, "非对等"):
                g.provision("environment")
            self.assertEqual(api.call_count, 1)

    def test_group_attachment(self):
        env = {"state": "ACTIVE", "deploymentType": "PROXY", "type": "INTERMEDIATE"}
        group = {"name": "demo", "hostnames": [g.C["host"]]}
        sequence = [
            self.org,
            env,
            {},
            {},
            {"environmentGroups": [group]},
            {},
            group,
            {},
            {"name": "new"},
        ]
        with patch.object(g, "api", side_effect=sequence) as api:
            g.provision("attach-group")
            self.assertEqual(
                api.call_args.args,
                ("/envgroups/demo/attachments", {"environment": "demo"}),
            )

    def test_wrong_runtime(self):
        def api(path, data=None, absent=False):
            if data is not None:
                return {"revision": "2"}
            if path.endswith("/2/deployments"):
                return {"state": "READY", "revision": "2", "serviceAccount": "bad"}
            return None if absent else {}

        with (
            patch.object(g, "api", api),
            patch.object(g, "load_key", return_value="dummy"),
            patch.object(g.time, "sleep"),
            self.assertRaisesRegex(SystemExit, "运行身份"),
        ):
            g.publish({"demo": b"fake"})

    def test_decision(self):
        def response(req, timeout):
            body = json.loads(req.data)
            self.assertEqual(body["model"], "gemini-decision-2")
            self.assertEqual(len(body["questions"]), 5)
            score = 0.99 if "训练" in body["input"] else 0.01
            return io.BytesIO(
                json.dumps(
                    {
                        "answers": {
                            k: {"type": "noul", "noul": score}
                            for k in body["questions"]
                        }
                    }
                ).encode()
            )

        with (
            patch.object(g, "load_key", return_value="dummy"),
            patch.object(
                g.request.OpenerDirector, "open", side_effect=response
            ) as call,
        ):
            g.decision_test()
            self.assertEqual(call.call_count, 2)


if __name__ == "__main__":
    unittest.main()
