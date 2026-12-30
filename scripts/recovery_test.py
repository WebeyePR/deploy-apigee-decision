"""不同进程重读、中断、并发与误操作保护。"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import gateway as g
import progress


class Recovery(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.file = Path(d.name) / "project with spaces.json"
        self.cfg = dict(
            g.EXAMPLE,
            project="sample-app-123",
            configuration="sandbox",
            account="admin@example.org",
            region="asia-southeast1",
            mode="explicit",
            environment="demo",
            host="gw.example.test",
            model="gemini-demo",
            caller="client@sample-app-123.iam.gserviceaccount.com",
            runtime="gateway@sample-app-123.iam.gserviceaccount.com",
            secret="decision",
            version="1",
            instance="demo",
        )
        self.file.write_text(json.dumps(self.cfg))
        self.cmd = [sys.executable, "-B", str(g.ROOT / "scripts/gateway.py")]
        self.code = self.call("plan").split("发布确认码 ")[1].splitlines()[0]
        self.j = progress.Journal(self.file, self.code)

    def call(self, action):
        return subprocess.check_output(
            [*self.cmd, action, self.file], cwd=self.file.parent, text=True
        )

    def test_new_customer(self):
        template = json.loads(subprocess.check_output([*self.cmd, "example"]))
        self.assertEqual(set(template), set(self.cfg))
        self.assertFalse(any(template.values()))
        self.assertNotIn(self.cfg["account"], self.call("plan"))
        with self.assertRaisesRegex(SystemExit, "技能目录外"), patch.object(
            sys, "argv", ["gateway.py", "plan", str(g.ROOT / "manifest.json")]
        ):
            g.main()

    def test_uncertain(self):
        with self.j.lock(), self.assertRaises(TimeoutError):
            self.j.submit(
                "publish",
                "/entries",
                {"name": "api-key", "value": "not-for-storage"},
                Mock(side_effect=TimeoutError),
            )
        self.assertNotIn("not-for-storage", self.j.path.read_text())
        self.assertEqual(self.j.path.stat().st_mode & 0o777, 0o600)
        self.assertIn("结果未知", self.call("status"))
        self.invoke_write("结果未知")

    def invoke_write(self, expected):
        with (
            patch.object(
                sys,
                "argv",
                [*self.cmd[2:], "org", str(self.file), "--confirm", self.code + "/org"],
            ),
            patch.object(g, "identity", return_value=[]),
            patch.object(g, "gc", return_value={"billingEnabled": True}),
            patch.object(g, "api") as api,
            self.assertRaisesRegex(SystemExit, expected),
        ):
            g.main()
        api.assert_not_called()

    def test_required_check(self):
        self.invoke_write("送检许可")
        self.j.add("decision-test", "通过")
        self.j.add("decision-test", "开始合成测试")
        self.invoke_write("送检许可")

    def test_plan_change(self):
        self.j.add("org", "提交中")
        with self.assertRaisesRegex(SystemExit, "版本已改变"):
            progress.Journal(self.file, "another-plan")

    def test_concurrency(self):
        other = progress.Journal(self.file, self.code)
        with (
            self.j.lock(),
            self.assertRaisesRegex(SystemExit, "安装任务"),
            other.lock(),
        ):
            self.fail("并发锁失效")

    def test_receipt(self):
        self.j.submit(
            "org",
            "?parent=projects/sample-app-123",
            {},
            Mock(
                return_value={
                    "name": "organizations/sample-app-123/operations/op1",
                    "value": "never-log",
                }
            ),
        )
        out = self.call("status")
        self.assertIn("operations/op1", out)
        self.assertNotIn("never-log", out)
        self.invoke_write("送检许可")
        self.j.add("decision-test", "通过")
        self.invoke_write("已有提交记录")

    def test_operations(self):
        g.P = self.cfg["project"]
        name = f"organizations/{g.P}/operations/op-1"
        events = [{"operation": name}] * 2
        with patch.object(g, "api", return_value={"name": name, "done": True, "response": {}}) as api:
            progress.check_operations(g, events)
            api.assert_called_once_with("/operations/op-1", absent=True)
        for result in (None, {"name": name}, {"name": name, "done": False},
                       {"name": name, "done": True, "error": {"code": 7}},
                       {"name": "wrong", "done": True}):
            with patch.object(g, "api", return_value=result), self.assertRaises(SystemExit):
                progress.check_operations(g, events)
        for invalid in (name.replace(g.P, "different"), name + "/other", name + "?alt=json"):
            with patch.object(g, "api") as api, self.assertRaises(SystemExit):
                progress.check_operations(g, [{"operation": invalid}])
            api.assert_not_called()

    def test_pending_blocks_next_write(self):
        self.j.add("decision-test", "通过")
        self.j.add("org", "已应答，待核实", operation="organizations/sample-app-123/operations/op1")
        with (patch.object(sys, "argv", ["gateway.py", "instance", str(self.file),
              "--confirm", self.code + "/instance"]),
              patch.object(g, "identity", return_value=[]),
              patch.object(g, "gc", return_value={"billingEnabled": True}),
              patch.object(g, "api", return_value={"name": "organizations/sample-app-123/operations/op1"}) as api,
              patch.object(g, "provision") as provision,
              self.assertRaisesRegex(SystemExit, "尚未完成")):
            g.main()
        api.assert_called_once_with("/operations/op1", absent=True)
        provision.assert_not_called()

    def test_read_only_resume(self):
        g.C = self.cfg
        with patch.object(g, "api", return_value=None) as api:
            progress.resume(g, self.j)
            api.assert_called_once_with(absent=True)

    def tearDown(self):
        g.JOURNAL = None


if __name__ == "__main__":
    unittest.main()
