from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
from scripts import lab


class Resume(TestCase):
    def test_api_eof(self):
        with patch.object(lab,"k",side_effect=["ok", RuntimeError("EOF"), "ok",
                         '{"metadata":{"uid":"stable"}}']) as k, patch.object(lab.time,"sleep"):
            self.assertEqual(lab.ready_uid(2), "stable")
            self.assertEqual(k.call_count,4)

    def test_existing_kind(self):
        with TemporaryDirectory() as d, patch.object(lab,"STATE",Path(d)), \
             patch.object(lab,"run") as run, patch.object(lab,"ready_uid",return_value="stable"), \
             patch.object(lab,"k"), patch.object(lab,"get",return_value={"items":[]}):
            config = "server: https://localhost:1234\\ncertificate-authority-data: test".replace("\\n","\n")
            Path(d,"config").write_text(config)
            run.side_effect = [lab.CLUSTER+"-control-plane", "running", config]
            lab.cluster_identity()
            self.assertEqual(Path(d,"uid").read_text(),"stable")
            self.assertTrue(all(call.args[1] in ("get","inspect") for call in run.call_args_list))
            run.side_effect = [lab.CLUSTER+"-control-plane", "running", config+"X"]
            with self.assertRaisesRegex(RuntimeError,"CA"):
                lab.cluster_identity()

    def test_slow_log(self):
        with TemporaryDirectory() as d, patch.object(lab,"ROOT",Path(d)):
            a = Path(d,"runs/a")
            b = Path(d,"runs/b")
            a.mkdir(parents=True)
            b.mkdir()
            (a/"steps.jsonl").touch()
            (b/"steps.jsonl").touch()
            with patch.object(Path,"read_text",side_effect=[TimeoutError(), '["today","setup","FAIL",2.5]']):
                lab.report()
            output = (a.parent/"report.md").read_text()
            self.assertIn("UNKNOWN",output)
            self.assertIn("FAIL",output)
