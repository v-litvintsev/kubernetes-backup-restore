"""Install pinned clients in this project only. Never invoke sudo."""
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tarfile
import tempfile

BIN = Path(__file__).resolve().parents[1] / ".tools" / "bin"


def download(url, dest):
    subprocess.run(["curl", "--proto", "=https", "--proto-redir", "=https", "-fsSL",
                    "--retry", "2", "--connect-timeout", "15", "--max-time", "180",
                    "-o", str(dest), url], check=True)


def install(folder, name, url, sums):
    print("Загрузка", name, url, flush=True)
    file = folder / url.rsplit("/", 1)[-1]
    checksum = folder / "sums"
    download(sums, checksum)
    matches = [line.split()[0].lower() for line in checksum.read_text().splitlines()
               if line.strip() and (len(line.split()) == 1 or
               Path(line.split()[-1].lstrip("*")).name == file.name)]
    if len(matches) != 1:
        raise ValueError("Нет однозначной SHA-256 для " + file.name)
    download(url, file)
    if hashlib.sha256(file.read_bytes()).hexdigest() != matches[0]:
        raise ValueError("Не совпала SHA-256 для " + file.name)
    if name == "velero":
        with tarfile.open(file, "r:gz") as archive:
            binary, = [f for f in archive if f.isfile() and Path(f.name).name == "velero"]
            buf = archive.extractfile(binary).read()
        file = folder / "velero"
        file.write_bytes(buf)
    file.chmod(0o755)
    os.replace(file, BIN / name)


def main():
    system = platform.system().lower()
    arch = {"aarch64":"arm64","arm64":"arm64","x86_64":"amd64"}.get(platform.machine())
    if not arch or system not in ("darwin","linux"):
        raise SystemExit("Поддерживаются macOS и Linux на arm64 и amd64")
    if not shutil.which("curl"):
        raise SystemExit("Для установки требуется curl")
    target = system + "-" + arch
    kind = "https://github.com/kubernetes-sigs/kind/releases/download/v0.27.0/kind-" + target
    kubectl = f"https://dl.k8s.io/release/v1.32.2/bin/{system}/{arch}/kubectl"
    base = "https://github.com/velero-io/velero/releases/download/v1.17.2/"
    BIN.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BIN.parent) as tmp:
        for name, url, sums in [
            ("kind", kind, kind+".sha256sum"),
            ("kubectl", kubectl, kubectl+".sha256"),
            ("velero", base+f"velero-v1.17.2-{target}.tar.gz", base+"CHECKSUM")
        ]:
            install(Path(tmp), name, url, sums)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError, tarfile.TarError) as err:
        raise SystemExit(f"Установка остановлена. Проверьте доступ к GitHub и dl.k8s.io. {err}")
