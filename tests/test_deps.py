import hashlib
import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts import deps, lab


class Dependencies(unittest.TestCase):
    def test_missing_tools(self):
        with patch.object(lab.shutil, "which", return_value=None), patch.object(lab, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "kind, kubectl, velero, docker"):
                lab.setup()
            run.assert_not_called()

    def test_clients(self):
        with patch.object(lab.shutil, "which", side_effect=lambda name: name), patch.object(
            lab, "run", side_effect=["kind v0.27.0", '{"clientVersion":{"gitVersion":"v1.32.2"}}',
                                     "Client: Version: v1.17.2", "24.0.6"]):
            lab.doctor()

    def test_installer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"bin").mkdir()
            archive = io.BytesIO()
            with tarfile.open(fileobj=archive, mode="w:gz") as tar:
                info = tarfile.TarInfo("velero-v1.17.2-darwin-arm64/velero")
                info.size = 3
                tar.addfile(info, io.BytesIO(b"cli"))
            data = archive.getvalue()
            sums = hashlib.sha256(data).hexdigest()+"  velero.tar.gz"
            def download(url, dest):
                dest.write_bytes(data if url.endswith(".gz") else sums.encode())
            with patch.object(deps,"download",download), patch.object(deps,"BIN",root/"bin"):
                deps.install(root,"velero","velero.tar.gz","CHECKSUM")
                self.assertEqual((root/"bin/velero").read_bytes(),b"cli")
                sums = "0"*64
                with self.assertRaisesRegex(ValueError,"SHA-256"):
                    deps.install(root,"velero","velero.tar.gz","CHECKSUM")
                self.assertEqual((root/"bin/velero").read_bytes(),b"cli")
