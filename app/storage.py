"""Local or S3-compatible object storage."""
import os
from pathlib import Path
import boto3

MEDIA_DIR = Path(os.getenv("MEDIA_DIR", "data/media"))
MEDIA_DIR.mkdir(parents=True, exist_ok=True)
BUCKET = os.getenv("S3_BUCKET", "").strip()
ENDPOINT = os.getenv("S3_ENDPOINT_URL", "").strip()
def backend():
    return "s3" if BUCKET else "local"
def _client():
    return boto3.client("s3", endpoint_url=ENDPOINT or None,
        region_name=os.getenv("AWS_DEFAULT_REGION") or None,
        aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID") or None,
        aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY") or None)
def put_file(key: str, path: Path, content_type: str):
    if BUCKET:
        _client().upload_file(str(path), BUCKET, key, ExtraArgs={"ContentType": content_type})
        path.unlink(missing_ok=True)
        return "s3"
    dest=local_path(key)
    dest.parent.mkdir(parents=True, exist_ok=True)
    path.replace(dest)
    return "local"
def local_path(key: str) -> Path:
    p=(MEDIA_DIR/key).resolve()
    if MEDIA_DIR.resolve() not in p.parents: raise ValueError("Invalid storage key")
    return p
def open_s3(key: str, byte_range: str | None = None):
    args={"Bucket":BUCKET,"Key":key}
    if byte_range: args["Range"]=byte_range
    return _client().get_object(**args)["Body"]
def delete_object(key: str, storage: str):
    if storage == "s3" and BUCKET: _client().delete_object(Bucket=BUCKET, Key=key)
    else: local_path(key).unlink(missing_ok=True)
