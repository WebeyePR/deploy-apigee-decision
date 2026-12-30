"""仅生成临时合成证书，探针全程使用本地替身。"""

import io
import json
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import certificate
import infra
import recovery_test


class Delivery(unittest.TestCase):
    def setUp(self):
        sample = recovery_test.Recovery()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        self.file, self.cfg = sample.file, sample.cfg
        self.work = self.file.parent

    def test_certificate(self):
        cert = self.work / "chain.pem"
        key = self.work / "private.pem"
        host = "proxy.example.test"
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "10",
                "-subj",
                "/CN=" + host,
                "-addext",
                "subjectAltName=DNS:" + host,
                "-keyout",
                key,
                "-out",
                cert,
            ],
            capture_output=True,
            check=True,
        )
        key.chmod(0o600)
        self.assertEqual(len(certificate.inspect_files(cert, key, cert, host)), 64)
        with self.assertRaises(SystemExit):
            certificate.inspect_files(cert, key, cert, "wrong.example.test")
        key.chmod(0o644)
        with self.assertRaises(SystemExit):
            certificate.inspect_files(cert, key, cert, host)

    def test_ca_opt_in(self):
        opts = {
            "number": "123456789",
            "subnet": "172.22.0.0/24",
            "proxy_subnet": "172.23.0.0/23",
            "attachment": "projects/sample-app-123/regions/asia-southeast1/serviceAttachments/test",
            "proxy_host": "proxy.example.test",
            "ca_pool": "demo-ca",
            "certificate": "demo-cert",
        }
        cfg = dict(self.cfg, mode="transparent")
        self.assertFalse(infra.render(cfg, opts)["deployment"]["create_ca"])
        self.assertTrue(
            infra.render(cfg, dict(opts, create_ca="yes"))["deployment"]["create_ca"]
        )
        with self.assertRaises(SystemExit):
            infra.render(cfg, dict(opts, create_ca="maybe"))

    def test_probe(self):
        import probe

        normal = Mock(status_code=200, headers={})
        normal.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "2"}]}}],
            "choices": [{"message": {"content": "2"}}],
        }
        bad = Mock(status_code=403, headers={"x-gateway-decision": "blocked"})
        unknown = Mock(status_code=403, headers={})
        cred = Mock(service_account_email=self.cfg["caller"], token="never-print")
        for mode, responses, size in [
            ("explicit", [normal, bad, normal, bad], 4),
            ("transparent", [normal, bad], 2),
            ("explicit", [normal, unknown], 0),
        ]:
            self.file.write_text(json.dumps(dict(self.cfg, mode=mode)))
            out = io.StringIO()
            with (
                patch.object(probe, "Credentials", return_value=cred),
                patch.object(probe, "IDTokenCredentials", return_value=cred),
                patch.object(probe.ssl, "create_default_context"),
                patch.object(probe.httpx, "post", side_effect=responses),
                patch.dict(probe.os.environ, HTTPS_PROXY="https://proxy.example.test"),
                patch.object(sys, "argv", ["probe", str(self.file), "--ca", "unused"]),
                redirect_stdout(out),
            ):
                if size:
                    probe.main()
                    result = json.loads(out.getvalue().splitlines()[-1])
                    self.assertEqual(len(result["checks"]), size)
                    self.assertEqual(result["direct_access"], "pending")
                    self.assertEqual(result["upstream_audit"], "pending")
                else:
                    with self.assertRaises(SystemExit):
                        probe.main()
                    self.assertNotIn("gateway-probe-v1", out.getvalue())
            for value in (
                "never-print",
                self.cfg["project"],
                self.cfg["caller"],
                "Reply with",
            ):
                self.assertNotIn(value, out.getvalue())


if __name__ == "__main__":
    unittest.main()
