import hashlib


def fingerprint(rows):
    digest = hashlib.sha256()
    count = total = 0
    for i, label, amount in rows:
        digest.update(f"{i}|{label}|{amount}\n".encode("utf-8"))
        count += 1
        total += amount
    return dict(count=count, total=total, sha256=digest.hexdigest())


def expected():
    return fingerprint((i, f"order-{i}", i * 17 % 10000) for i in range(1, 1001))
