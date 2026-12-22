#!/usr/bin/env python3
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import re
import subprocess as sp
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from control import expected

os.chdir(ROOT)
os.environ["PATH"] = str(ROOT / ".tools/bin") + os.pathsep + os.environ.get("PATH","")
os.umask(0o077)
STATE = ROOT / ".state"
RUN = ROOT / "runs" / dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
CLUSTER = (STATE / "cluster").read_text().strip() if (STATE / "cluster").exists() else "orders-lab"
if CLUSTER not in ("orders-lab", "orders-lab-dr"):
    raise ValueError("Unexpected kind cluster")
SOURCE = "orders"
REPEAT = os.getenv("LAB_REPEAT", "")
if REPEAT and not re.fullmatch(r"[a-z0-9]{1,10}", REPEAT):
    raise ValueError("Invalid run suffix")
SUFFIX = "-" + REPEAT if REPEAT else ""
TARGET = "orders-dr" + SUFFIX
DAILY = "daily" + SUFFIX
os.environ["KUBECONFIG"] = str(STATE / "config")
os.environ["VELERO_NAMESPACE"] = "velero"


def check(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def run(*args, stdin=None, timeout=360, quiet=False):
    p = sp.run(args, input=stdin, text=True, stdout=sp.PIPE, stderr=sp.PIPE, timeout=timeout)
    if p.returncode:
        raise RuntimeError(args[0] + ": " + ("secret operation failed" if quiet else
                           (p.stderr or p.stdout)[-1600:]))
    return p.stdout.strip()


def k(ns, *args, **kw):
    return run("kubectl", "--context", "kind-" + CLUSTER, "-n", ns, *args, **kw)


def v(*args):
    return run("velero", *args, timeout=1200)


def get(ns, kind, *args):
    return json.loads(k(ns, "get", kind, *args, "-o", "json"))


def wait(fn, seconds=600):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = fn()
        if value:
            return value
        time.sleep(3)
    raise TimeoutError("deadline exceeded")


def save(name, value):
    (RUN / name).write_text(re.sub(r"https?://\S+\?X-Amz-\S+", "[signed URL removed]", value) + "\n")


def secret(ns, name, data):
    k(ns, "create", "-f", "-", stdin=json.dumps(dict(apiVersion="v1", kind="Secret",
      metadata=dict(name=name), stringData=data)), quiet=True)


def namespace(ns, mode):
    k("default", "create", "namespace", ns)
    secret(ns, "database", dict(json.loads((STATE / "db").read_text()), MODE=mode))


def doctor():
    failures = []
    for name, args, version in [
        ("kind", ["version"], r"v0\.(?:2[7-9]|[3-9][0-9])\."),
        ("kubectl", ["version", "--client", "-o", "json"], r"v1\.3[123]\."),
        ("velero", ["version", "--client-only"], r"v1\.17\."),
        ("docker", ["version", "--format", "{{.Server.Version}}"], None),
    ]:
        path = shutil.which(name)
        try:
            if not path:
                raise RuntimeError("команда не найдена")
            result = run(name, *args, timeout=20)
            check(bool(result), "нет ответа с версией")
            if name == "kubectl":
                result = json.loads(result)["clientVersion"]["gitVersion"]
            if version and not re.search(version, result):
                raise RuntimeError("неподходящая версия " + result[:120])
            print(name, "OK", path, result.splitlines()[0] if result else "")
        except (RuntimeError, OSError, sp.TimeoutExpired, ValueError, KeyError) as exc:
            print(name, "FAIL", exc)
            failures.append(name)
    if set(failures) - {"docker"}:
        print("Выполните make deps для локальной установки kind 0.27.0, kubectl 1.32.2 и Velero 1.17.2.")
    if "docker" in failures:
        print("Проверьте Docker Desktop и доступ к серверу через docker info.")
    check(not failures, "Не пройдена проверка окружения: " + ", ".join(failures))


def ready_uid(attempts=25):
    """Retry reads only. An API EOF must never replay a mutation."""
    for attempt in range(attempts):
        try:
            ok = k("default", "get", "--raw=/readyz", "--request-timeout=5s", timeout=10)
            check(ok.strip() == "ok", "API not ready")
            raw = k("default", "get", "namespace/kube-system", "-o", "json",
                    "--request-timeout=5s", timeout=10)
            uid = json.loads(raw)["metadata"]["uid"]
            check(uid, "Empty kube-system UID")
            return uid
        except (RuntimeError, sp.TimeoutExpired, json.JSONDecodeError) as err:
            if attempt + 1 == attempts or "Forbidden" in str(err) or "Unauthorized" in str(err):
                raise
            print(f"Kubernetes API: {err}. Повтор {attempt+2}/{attempts}")
            time.sleep(4)


def cluster_identity():
    config = STATE / "config"
    uidfile = STATE / "uid"
    check(not (STATE / "db").exists(), "Приложение уже устанавливалось. Проверьте журналы перед повтором.")
    if config.exists():
        print("Проверка существующего кластера kind", CLUSTER)
        nodes = run("kind", "get", "nodes", "--name", CLUSTER).splitlines()
        check(nodes == [CLUSTER + "-control-plane"], f"Нет ожидаемого узла {CLUSTER}-control-plane")
        state = run("docker", "inspect", "--format", "{{.State.Status}}", nodes[0])
        if state == "exited":
            print("Запуск остановленного узла", nodes[0])
            run("docker", "start", nodes[0])
        else:
            check(state == "running", "Состояние узла kind: " + state)
        current = run("kind", "get", "kubeconfig", "--name", CLUSTER, quiet=True)
        def field(text, key):
            values = [line.strip().split(":", 1)[1].strip() for line in text.splitlines()
                      if line.strip().startswith(key + ":")]
            check(len(values) == 1 and values[0], "Некорректный kubeconfig")
            return values[0]
        original = config.read_text()
        ca = "certificate-authority-data"
        check(field(current, ca) == field(original, ca), "CA кластера kind изменился")
        if field(current, "server") != field(original, "server"):
            check(re.fullmatch(r"https://127[.]0[.]0[.]1:[0-9]+", field(current, "server")),
                  "Неожиданный адрес Kubernetes")
            temp = STATE / "config.next"
            temp.write_text(current + "\n")
            temp.replace(config)
            print("Обновлён локальный порт API после перезапуска Docker")
    else:
        check(not uidfile.exists(), "Нет kubeconfig существующего стенда")
        print("Создание kind", CLUSTER)
        run("kind", "create", "cluster", "--name", CLUSTER, "--config", "infra/kind.yaml",
            "--kubeconfig", os.environ["KUBECONFIG"], "--wait", "180s", timeout=600)
    print("Ожидание готовности API и узла")
    uid = ready_uid()
    if uidfile.exists():
        check(uidfile.read_text() == uid, "Wrong cluster")
    k("default", "wait", "nodes", "--all", "--for=condition=Ready", "--timeout=180s")
    for ns, resource in [("kube-system", "ds/kindnet"), ("kube-system", "ds/kube-proxy"),
                         ("kube-system", "deploy/coredns"), ("local-path-storage", "deploy/local-path-provisioner")]:
        k(ns, "rollout", "status", resource, "--timeout=180s")
    namespaces = {entry["metadata"]["name"] for entry in get("default","namespaces")["items"]}
    check(not namespaces.intersection({SOURCE, "orders-dr", "storage", "velero"}),
          "В кластере уже есть ресурсы стенда. Перезапись запрещена.")
    uidfile.write_text(uid)


def install_source():
    namespace(SOURCE, "source")
    k(SOURCE, "create", "configmap", "ops", "--from-file=scripts/start.sh",
      "--from-file=scripts/capture.sh", "--from-file=scripts/recovery-test.sh")
    k(SOURCE, "apply", "-f", "infra/app.yaml")
    k(SOURCE, "label", "configmap/kube-root-ca.crt", "velero.io/exclude-from-backup=true")

def setup():
    if REPEAT:
        doctor()
        check((STATE / "uid").read_text() == ready_uid(), "Wrong cluster")
        check(get("velero", "bsl/default")["status"]["phase"] == "Available", "S3 offline")
        for ns in [SOURCE, TARGET, "orders-stop", "orders-retry"]:
            check(not k("default","get","ns/"+ns,"--ignore-not-found"), "Destination exists")
        check(not k("velero","get","schedule/"+DAILY,"--ignore-not-found"), "Schedule exists")
        print("Existing MinIO and Velero verified. Installing fresh orders.")
        install_source()
        ready(SOURCE, "db")
        return
    doctor()
    cluster_identity()
    print("Сборка образа FastAPI и загрузка в kind")
    run("docker", "build", "-t", "lab-api:1", "app", timeout=2400)
    run("kind", "load", "docker-image", "lab-api:1", "--name", CLUSTER)
    token = lambda: secrets.token_hex(24)
    (STATE / "db").write_text(json.dumps(dict(POSTGRES_PASSWORD=token(), READER=token())))
    print("Установка PostgreSQL, приложения и MinIO")
    install_source()
    k("default", "create", "ns", "storage")
    key = token()
    secret("storage", "storage", dict(MINIO_ROOT_USER="labadmin", MINIO_ROOT_PASSWORD=token(),
                                      ACCESS="labvelero", BLOCKED="labblocked", DENIED_KEY=token(), KEY=key))
    k("storage", "create", "configmap", "policy", "--from-file=infra/policy.json")
    k("storage", "apply", "-f", "infra/minio.yaml")
    k("storage", "wait", "job/bucket", "--for=condition=complete", "--timeout=1800s", timeout=1810)
    print("Бакет создан. Установка Velero")
    cred = STATE / "s3"
    cred.write_text("[default]\naws_access_key_id=labvelero\naws_secret_access_key=" + key + "\n")
    try:
        v("install", "--provider", "aws", "--plugins", "velero/velero-plugin-for-aws:v1.13.1",
          "--bucket", "velero", "--secret-file", str(cred), "--use-node-agent",
          "--use-volume-snapshots=false", "--backup-location-config",
          "region=us-east-1,s3ForcePathStyle=true,s3Url=http://minio.storage.svc.cluster.local:9000",
          "--wait")
    finally:
        cred.unlink(missing_ok=True)
    k("velero", "rollout", "status", "ds/node-agent", "--timeout=240s")
    wait(lambda: get("velero", "bsl/default").get("status", {}).get("phase") == "Available", 240)
    wait(lambda: k("velero", "get", "secret/velero-repo-credentials", "--ignore-not-found"))
    repo = token()
    (STATE / "repo").write_text(repo)
    k("velero", "patch", "secret/velero-repo-credentials", "--type=merge", "--patch-file=/dev/stdin",
      stdin=json.dumps({"stringData": {"repository-password": repo}}), quiet=True)
    ready(SOURCE, "db")
    pv = get(SOURCE, "pvc/vault")["spec"]["volumeName"]
    check("local" in get(SOURCE, "pv/" + pv)["spec"], "Need local PV, check provisioner version")
    print("BSL Available, node-agent ready, vault:", pv)


def ready(ns, pod):
    k(ns, "wait", "pod/" + pod, "--for=condition=Ready", "--timeout=1800s", timeout=1810)


def sql(ns, statement, database="lab"):
    return k(ns, "exec", "-i", "db", "--", "psql", "-XqAt", "-v", "ON_ERROR_STOP=1",
             "-U", "postgres", "-d", database, stdin=statement)


def measure(ns, database="lab"):
    data = sql(ns, "SELECT id,label,cents FROM orders ORDER BY id;", database)
    rows = data.splitlines()
    result = dict(count=len(rows), total=sum(int(r.split("|")[2]) for r in rows),
                  sha256=hashlib.sha256((data+"\n").encode()).hexdigest())
    print(ns, database, result)
    check(result == expected(), "SQL integrity failure")
    if database == "lab":
        k(ns, "rollout", "status", "deploy/web", "--timeout=240s")
        raw = k(ns, "get", "--raw", f"/api/v1/namespaces/{ns}/services/web:8080/proxy/data")
        check(json.loads(raw) == result, "API mismatch")
        print("HTTP /data matches SQL")
    return result


def seed():
    sql(SOURCE, Path("scripts/seed.sql").read_text())
    measure(SOURCE)


def job(mode, name="test"):
    container = dict(name="check", image="lab-api:1", imagePullPolicy="Never",
                     command=["python", "storage.py", mode, name],
                     envFrom=[{"secretRef": {"name": "storage"}}])
    spec = dict(restartPolicy="Never", containers=[container], automountServiceAccountToken=False)
    doc = dict(apiVersion="batch/v1", kind="Job", metadata=dict(generateName="probe-"),
               spec=dict(backoffLimit=0, template=dict(spec=spec)))
    ref = k("storage", "create", "-f", "-", "-o", "name", stdin=json.dumps(doc))
    try:
        k("storage", "wait", ref, "--for=condition=complete", "--timeout=75s")
    finally:
        logs = k("storage", "logs", ref)
        save(name + "-" + mode + ".log", logs)
        print("\n".join(logs.splitlines()[:4 if mode == "errors" else 3]))


def completed(kind, name, volume, label):
    def poll():
        status = get("velero", kind + "/" + name).get("status", {})
        phase = status.get("phase")
        save(name + ".json", json.dumps(status, indent=2))
        check(phase not in ("Failed", "FailedValidation", "PartiallyFailed"),
              f"{name}: {status}")
        return phase == "Completed" and status
    status = wait(poll, 1200)
    save(name + ".txt", v(kind, "describe", name, "--details"))
    items = get("velero", volume, "-l", "velero.io/" + label + "-name=" + name)["items"]
    save(name + "-volumes.json", json.dumps([i.get("status") for i in items], indent=2))
    check(not status.get("errors") and not status.get("warnings") and len(items) == 1
          and items[0]["spec"]["volume"] == "vault"
          and items[0]["status"]["phase"] == "Completed", "Inspect Velero warnings or volume status")
    print(name, "Completed", volume, "Completed", status.get("startTimestamp"), status.get("completionTimestamp"))


def baseline():
    value = measure(SOURCE)
    print(k(SOURCE, "get", "pod,pvc,svc,deploy"))
    return value


def accept(name, before):
    completed("backup", name, "podvolumebackups", "backup")
    job("backup", name)
    print(k(SOURCE, "exec", "db", "--", "du", "-sk", "/vault/base", "/vault/lab.dump"))
    (STATE / name).write_text(json.dumps(before))
    print("Accepted", name)


def backup():
    before = baseline()
    name = "manual-" + str(int(time.time()))
    v("backup", "create", name, "--include-namespaces", SOURCE, "--snapshot-volumes=false",
      "--exclude-resources", "secrets,events", "--ttl", "168h")
    accept(name, before)
    (STATE / ("manual"+SUFFIX)).write_text(name)


def schedule():
    before = baseline()
    schedule_doc = Path("infra/schedule.yaml").read_text().replace("name: daily,", "name: "+DAILY+",")
    k("velero", "create", "-f", "-", stdin=schedule_doc.replace("0 2 * * *", "* * * * *"))
    def latest():
        records = get("velero", "backups", "-l", "velero.io/schedule-name="+DAILY)["items"]
        return records and records[0]["metadata"]["name"]
    try:
        name = wait(latest, 240)
    finally:
        k("velero", "patch", "schedule/"+DAILY, "--type=merge", "-p",
          '{"spec":{"schedule":"0 2 * * *"}}')
    accept(name, before)
    (STATE / ("scheduled"+SUFFIX)).write_text(name)


def selected():
    return (STATE / ("manual"+SUFFIX)).read_text()


def delete():
    name = selected()
    check(baseline() == json.loads((STATE / name).read_text()), "Source changed")
    completed("backup", name, "podvolumebackups", "backup")
    check(get("velero", "bsl/default")["status"]["phase"] == "Available", "S3 offline")
    check((STATE / ("scheduled"+SUFFIX)).exists(), "Scheduled backup required")
    daily = (STATE / ("scheduled"+SUFFIX)).read_text()
    check(daily.startswith("daily-") and json.loads((STATE / daily).read_text()) == expected(),
          "Invalid scheduled backup")
    completed("backup", daily, "podvolumebackups", "backup")
    k("velero", "patch", "schedule/"+DAILY, "--type=merge", "-p", '{"spec":{"paused":true}}')
    check(not k("default", "get", "ns/"+TARGET, "--ignore-not-found"), "Destination exists")
    check(not any(b.get("status", {}).get("phase") not in
                  ("Completed", "Failed", "PartiallyFailed", "FailedValidation")
                  for b in get("velero", "backups")["items"]), "Backup in progress")
    print(k("default", "delete", "ns/orders", "--timeout=240s"))
    check(not k("default", "get", "ns/orders", "--ignore-not-found"), "Deletion pending")
    print("Confirmed orders absent")


def restore(target=TARGET, mode="restore"):
    name = (STATE / ("scheduled"+SUFFIX)).read_text() if target == "orders-retry" else selected()
    print("Restore", name, "to", target)
    check(not k("default", "get", "ns/"+target, "--ignore-not-found"), "Destination exists")
    namespace(target, mode)
    ref = "recover-" + secrets.token_hex(5)
    v("restore", "create", ref, "--from-backup", name, "--namespace-mappings", SOURCE+":"+target)
    if mode == "interrupted":
        def terminal():
            status = get("velero", "restore/" + ref).get("status", {})
            return status.get("phase") in ("PartiallyFailed", "Failed", "Completed") and status
        status = wait(terminal, 600)
        save(ref+".json", json.dumps(status, indent=2))
        save(ref+".txt", v("restore", "describe", ref, "--details"))
        job("restore", ref)
        check(status["phase"] != "Completed" and status.get("errors", 0) > 0,
              "Restore did not report interruption")
        check(k(target, "exec", "db", "--", "cat", "/tmp/hook-test") == "signal",
              "Wrong failure cause")
        print(ref, status["phase"], "interrupted in restore hook")
        k("default", "delete", "ns/"+target, "--timeout=240s")
        return
    completed("restore", ref, "podvolumerestores", "restore")
    job("restore", ref)
    ready(target, "db")
    verify(target, name)


def verify(ns=TARGET, name=None):
    print(k(ns, "get", "pod,pvc,svc,deploy"))
    check(measure(ns) == json.loads((STATE / (name or selected())).read_text()), "Baseline mismatch")
    sql(ns, "DROP DATABASE IF EXISTS lab_dump_check;\nCREATE DATABASE lab_dump_check;")
    k(ns, "exec", "db", "--", "bash", "-ec",
      "cd /vault && sha256sum -c dump.sha256 && pg_restore --exit-on-error -U postgres -d lab_dump_check lab.dump")
    measure(ns, "lab_dump_check")
    sql(ns, "DROP DATABASE lab_dump_check;")
    print("Verified physical and logical copies")


def errors():
    job("errors")
    if k("default", "get", "ns/"+TARGET, "--ignore-not-found"):
        try:
            restore()
        except RuntimeError as err:
            if str(err) != "Destination exists":
                raise
            print("Occupied destination rejected")
        else:
            raise RuntimeError("Unexpected second restore")
    restore("orders-stop", "interrupted")
    restore("orders-retry")
    sql("orders-retry", "UPDATE orders SET cents=cents+1 WHERE id=1;")
    try:
        measure("orders-retry")
    except RuntimeError as err:
        if str(err) != "SQL integrity failure":
            raise
        print("Detected changed row")
    else:
        raise RuntimeError("Corruption missed")
    k("default", "delete", "ns/orders-retry", "--timeout=240s")


def report():
    lines = ["# Журнал стенда", "", "| UTC | Шаг | Статус | Секунды | Журнал |",
             "|---|---|---|---:|---|"]
    for path in sorted(ROOT.glob("runs/*/steps.jsonl")):
        try:
            if getattr(path.stat(), "st_flags", 0) & 0x40000000:  # macOS SF_DATALESS
                raise OSError("журнал выгружен из локального хранилища")
            for line in path.read_text().splitlines():
                date, step, status, duration = json.loads(line)
                lines.append(f"| {date} | {step} | {status} | {duration:.3f} | [лог]({path.parent.name}/console.log) |")
        except (OSError, ValueError, TypeError) as err:
            print("Пропущен журнал", path.parent.name, err)
            lines.append(f"| {path.parent.name} | журнал недоступен | UNKNOWN | — | — |")
    output = ROOT / "runs/report.md"
    temp = output.with_suffix(".tmp")
    temp.write_text("\n".join(lines)+"\n")
    temp.replace(output)


ACTIONS = {"setup": setup, "seed": seed, "backup": backup, "schedule": schedule,
           "delete-app": delete, "restore": restore, "verify": verify, "test-errors": errors}


def main():
    import fcntl
    STATE.mkdir(exist_ok=True)
    with (STATE / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        dispatch()


def dispatch():
    import contextlib
    RUN.mkdir(parents=True)
    action = sys.argv[1]
    if action == "doctor":
        try:
            doctor()
        except RuntimeError as err:
            raise SystemExit(str(err))
        return
    if action == "report":
        report()
        return
    class Tee:
        def write(self, data):
            sys.__stdout__.write(data)
            sys.__stdout__.flush()
            log.write(data)
            log.flush()
            return len(data)

    with (RUN / "console.log").open("w") as log, contextlib.redirect_stdout(Tee()):
        for step in (list(ACTIONS) if action == "demo" else [action]):
            start = time.monotonic()
            date = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
            print(date, step)
            status = "FAIL"
            try:
                if step != "setup":
                    check((STATE / "uid").read_text() ==
                          get("default", "namespace/kube-system")["metadata"]["uid"], "Wrong cluster")
                ACTIONS[step]()
                status = "PASS"
            except Exception as e:
                print(str(e))
                if (STATE / "uid").exists() and str(e) != "Wrong cluster":
                    try:
                        save("velero-controller.log", k("velero","logs","deploy/velero",
                             "-c","velero","--tail=250",timeout=12))
                    except Exception:
                        pass
                raise SystemExit(1)
            finally:
                elapsed = time.monotonic()-start
                print(step, status, round(elapsed, 3), "s")
                with (RUN / "steps.jsonl").open("a") as out:
                    print(json.dumps([date, step, status, elapsed]), file=out)
                try:
                    report()
                except OSError as err:
                    print("Не удалось обновить отчёт. Записи остались в steps.jsonl:", err)


if __name__ == "__main__":
    main()
