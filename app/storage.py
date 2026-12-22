"""One-shot diagnostic Job in the isolated storage namespace."""
import os
import sys
import gzip
import boto3
from botocore.exceptions import ClientError, EndpointConnectionError
from botocore.config import Config

env = os.environ


def client(user, key, url="http://minio:9000"):
    return boto3.client("s3", endpoint_url=url, region_name="us-east-1",
                        aws_access_key_id=user, aws_secret_access_key=key,
                        config=Config(signature_version="s3v4", retries={"max_attempts": 1}))


regular = client(env["ACCESS"], env["KEY"])
mode, name = sys.argv[1:]
if mode == "errors":
    regular.list_objects_v2(Bucket="velero", MaxKeys=1)
    for code, s3, bucket in [
        ("AccessDenied", client(env["BLOCKED"], env["DENIED_KEY"]), "velero"),
        ("NoSuchBucket", client(env["MINIO_ROOT_USER"], env["MINIO_ROOT_PASSWORD"]), "absent-lab"),
        ("SignatureDoesNotMatch", client(env["ACCESS"], "wrong-test-key"), "velero")
    ]:
        try:
            s3.list_objects_v2(Bucket=bucket, MaxKeys=1)
        except ClientError as error:
            actual = error.response["Error"]["Code"]
            print(code, actual, flush=True)
            if actual != code:
                raise RuntimeError("Unexpected S3 code") from None
        else:
            raise RuntimeError("Unexpected S3 success")
    try:
        client(env["ACCESS"], env["KEY"], "http://127.0.0.1:1").list_buckets()
    except EndpointConnectionError:
        print("EndpointConnectionError")
    else:
        raise RuntimeError("Unexpected network success")
else:
    prefix = f"restores/{name}/" if mode == "restore" else f"backups/{name}/"
    items = [obj for page in regular.get_paginator("list_objects_v2").paginate(Bucket="velero")
             for obj in page.get("Contents", [])]
    for path in [prefix, "kopia/", ""]:
        print(path or "bucket", sum(i["Size"] for i in items if i["Key"].startswith(path)), "bytes")
    if mode == "restore":
        key = f"restores/{name}/restore-{name}-logs.gz"
    else:
        key = f"{prefix}{name}-logs.gz"
    if key not in [i["Key"] for i in items]:
        key, = [i["Key"] for i in items if i["Key"].endswith("/"+name+"-logs.gz")]
    body = regular.get_object(Bucket="velero", Key=key)["Body"].read()
    print(gzip.decompress(body).decode())
