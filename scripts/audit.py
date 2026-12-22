"""Read-only acceptance checks on one complete demo directory."""
import json
import re
import sys
from pathlib import Path
from lab import ACTIONS, ROOT, expected


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def audit(folder):
    lines = (folder / "steps.jsonl").read_text().splitlines()
    rows = [json.loads(row) for row in lines]
    require([r[1] for r in rows] == list(ACTIONS), "Неполный набор шагов demo")
    for date, step, status, duration in rows:
        require(status == "PASS" and duration > 0, f"{step}: {status}")
    log = (folder / "console.log").read_text()
    target = re.search(r"^Restore manual-\d+ to (orders-dr(?:-[a-z0-9]+)?)$", log, re.M)
    require(target, "Нет цели восстановления")
    dest = target.group(1)
    for prefix in ("orders lab", dest+" lab", dest+" lab_dump_check",
                   "orders-retry lab", "orders-retry lab_dump_check"):
        require(prefix + " " + str(expected()) in log, "Нет эталона " + prefix)
    for event in ("Occupied destination rejected", "Detected changed row",
                  "interrupted in restore hook", "HTTP /data matches SQL"):
        require(event in log, "Нет записи " + event)
    probes = (folder / "test-errors.log").read_text().splitlines()
    for code in ("AccessDenied", "NoSuchBucket", "SignatureDoesNotMatch"):
        require(code+" "+code in probes, "Нет подтверждения " + code)
    require("EndpointConnectionError" in probes, "Нет сетевой ошибки")
    names = re.findall(r"^Accepted (\S+)$", log, re.M)
    require(len(names) == 2 and names[0].startswith("manual-") and names[1].startswith("daily-"),
            "Нужны ручная и плановая копии")
    for event in ("Confirmed orders absent", "Restore " + names[0] + " to "+dest,
                  "Restore " + names[1] + " to orders-retry"):
        require(event in log, "Нет подтверждения " + event)
    for name in names:
        stats = (folder / (name+"-backup.log")).read_text()
        for key in ("backups/"+name+"/", "kopia/"):
            require(re.search("^"+re.escape(key)+r" [1-9]\d* bytes$", stats, re.M),
                    "Нет объёма " + key)
    restores = re.findall(r"^(recover-\w+) Completed podvolumerestores Completed", log, re.M)
    require(len(set(restores)) == 2, "Нужны два успешных восстановления")
    failed = re.search(r"^(recover-\w+) (?:Failed|PartiallyFailed) interrupted in restore hook", log, re.M)
    require(failed, "Нет прерванного Restore")
    interrupted = json.loads((folder / (failed[1]+".json")).read_text())
    require(interrupted.get("errors", 0) > 0 and interrupted["hookStatus"]["hooksFailed"] == 1,
            "Не подтверждён сбой обработчика")
    sizes = []
    for name in names + restores:
        status = json.loads((folder / (name+".json")).read_text())
        volumes = json.loads((folder / (name+"-volumes.json")).read_text())
        require(status["phase"] == "Completed" and not status.get("errors") and
                not status.get("warnings") and len(volumes) == 1 and
                volumes[0]["phase"] == "Completed", "Проверьте " + name)
        progress = volumes[0]["progress"]
        require(progress["bytesDone"] == progress["totalBytes"] > 0, "Неполный том " + name)
        sizes.append(progress["bytesDone"])
    require(sizes[:2] == sizes[2:], "Размеры восстановленных томов не совпадают")
    return rows


if __name__ == "__main__":
    try:
        folders = sorted(p.parent for p in (ROOT / "runs").glob("*/console.log"))
        if not folders and len(sys.argv) == 1:
            raise ValueError("Нет журналов")
        folder = Path(sys.argv[1]) if len(sys.argv)>1 else folders[-1]
        print(folder)
        for date, step, status, duration in audit(folder):
            print(step, status, round(duration, 3), "s")
        print("Проверка журналов demo пройдена")
    except (OSError, ValueError, IndexError, KeyError) as e:
        sys.exit(f"Прогон не подтверждён: {e}")
