"""仅使用合成配置，检查两条准备路径与计划拒绝行为。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import infra
import recovery_test


class Infrastructure(unittest.TestCase):
    def setUp(self):
        sample = recovery_test.Recovery()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        self.cfg = sample.cfg
        self.opts = dict(number="123456789", subnet="172.22.0.0/24",
                         attachment="projects/sample-app-123/regions/asia-southeast1/serviceAttachments/test")
        self.swp = dict(self.opts, proxy_subnet="172.23.0.0/23", proxy_host="proxy.example.test",
                        ca_pool="demo-pool", certificate="demo-cert")

    def test_pair(self):
        a = dict(self.cfg, mode="explicit", reuse="instance")
        b = dict(a, mode="transparent", host="second.example.test", environment="second",
                 caller="second-" + a["caller"], runtime="second-" + a["runtime"])
        nb = dict(self.swp, subnet=str(infra.ipaddress.IPv4Network(int(infra.network(self.swp["proxy_subnet"]).broadcast_address) + 1).supernet(new_prefix=24)))
        infra.check_pair(a, self.opts, b, nb)
        for cfg, opts in [
            ({"environment": a["environment"]}, {}), ({"caller": a["runtime"]}, {}),
            ({"instance": "another"}, {}), ({}, {"proxy_host": a["host"]}),
            ({}, {"subnet": self.opts["subnet"]}), ({}, {"proxy_subnet": self.opts["subnet"]}),
        ]:
            with self.assertRaises(SystemExit):
                infra.check_pair(a, self.opts, dict(b, **cfg), dict(nb, **opts))

    def test_prepare(self):
        for mode, opts in [("explicit", self.opts), ("transparent", self.swp)]:
            with tempfile.TemporaryDirectory() as work:
                root = Path(work)
                f = root / "config.json"
                n = root / "network.json"
                f.write_text(json.dumps(dict(self.cfg, mode=mode)))
                n.write_text(json.dumps(opts))
                cmd = [sys.executable, "-B", str(infra.ROOT / "scripts/infra.py"), "prepare", str(f), str(n)]
                subprocess.run(cmd, check=True, capture_output=True)
                target = root / "infra/terraform.tfvars.json"
                values = json.loads(target.read_text())["deployment"]
                self.assertFalse({"account", "secret", "version", "configuration"} & values.keys())
                self.assertEqual(os.stat(target).st_mode & 0o777, 0o600)
                self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)

    def test_invalid(self):
        for bad in [dict(proxy_subnet=self.opts["subnet"]), dict(certificate=""),
                    dict(proxy_host=self.cfg["host"]), dict(subnet="0.0.0.0/0"),
                    dict(attachment="wrong"), dict(key="sample")]:
            with self.assertRaises(SystemExit):
                infra.render(dict(self.cfg, mode="transparent"), dict(self.swp, **bad))

    def test_lifecycle(self):
        item = dict(mode="managed", address="google_compute_network.private", change={})
        plan = dict(errored=False, applyable=True, complete=True, resource_changes=[item])
        for mode in ("upgrade", "rollback", "retire"):
            item["change"]["actions"] = ["delete" if mode == "retire" else "update"]
            infra.lifecycle(plan, mode)
            for actions in [["delete","create"],["create"],["update" if mode=="retire" else "delete"]]:
                item["change"]["actions"] = actions
                with self.assertRaises(SystemExit):
                    infra.lifecycle(plan, mode)
        item.update(address="google_compute_network.other", change={"actions":["delete"]})
        with self.assertRaises(SystemExit):
            infra.lifecycle(plan, "retire")

    def test_review(self):
        item = dict(mode="managed", address="demo", change=dict(actions=["create"]))
        plan = dict(errored=False, applyable=True, complete=True, resource_changes=[item])
        infra.review(plan)
        for bad in [dict(errored=True), dict(complete=False), dict(resource_changes=[]),
                    dict(resource_drift=[item]), dict(applyable=False)]:
            with self.assertRaises(SystemExit):
                infra.review(dict(plan, **bad))
        item["change"]["importing"] = {"id": "sample"}
        with self.assertRaises(SystemExit):
            infra.review(plan)
        for actions in [["update"], ["delete","create"], ["delete"], ["no-op"]]:
            item["change"]["actions"] = actions
            with self.assertRaises(SystemExit):
                infra.review(plan)


if __name__ == "__main__":
    unittest.main()
