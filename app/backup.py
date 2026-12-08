import os, subprocess, tempfile, tarfile, datetime
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote

def main():
    database_url=os.environ.get("DATABASE_URL")
    if not database_url: raise SystemExit("DATABASE_URL is not set")
    media=Path(os.environ.get("MEDIA_DIR","data/media"))
    backup_dir=Path(os.environ.get("BACKUP_DIR", str(media.parent/"backups")))
    backup_dir.mkdir(parents=True,exist_ok=True)
    stamp=datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    archive=backup_dir/f"suno-backup-{stamp}.tar.gz"
    with tempfile.TemporaryDirectory() as td:
        dump=Path(td)/"database.sql"
        # Keep the database password out of the process command line.
        parsed=urlparse(database_url.replace("postgresql+psycopg://","postgresql://",1))
        query=parse_qs(parsed.query)
        env=os.environ.copy()
        env.update({"PGHOST":parsed.hostname or "", "PGUSER":unquote(parsed.username or ""),
                    "PGPASSWORD":unquote(parsed.password or ""), "PGDATABASE":(parsed.path or "/").lstrip("/"),
                    "PGPORT":str(parsed.port or 5432), "PGSSLMODE":query.get("sslmode",["require"])[0]})
        subprocess.run(["pg_dump", "--no-owner", "--no-acl", "-f", str(dump)],check=True,env=env)
        with tarfile.open(archive,"w:gz") as tar:
            tar.add(dump,arcname="database.sql")
            if media.exists(): tar.add(media,arcname="media")
    print(f"Backup created: {archive}")
    bucket=os.getenv("S3_BACKUP_BUCKET")
    if bucket:
        try:
            import boto3
        except ImportError as exc: raise SystemExit("Install boto3 to upload S3 backups") from exc
        client=boto3.client("s3",region_name=os.getenv("AWS_DEFAULT_REGION"))
        key=f"suno-downloader-pro/{archive.name}"
        client.upload_file(str(archive),bucket,key)
        print(f"Uploaded to s3://{bucket}/{key}")
    # Keep most recent local archives only. S3 retention is managed by bucket lifecycle rules.
    keep=int(os.getenv("LOCAL_BACKUP_KEEP","5"))
    for old in sorted(backup_dir.glob("suno-backup-*.tar.gz"),key=lambda p:p.stat().st_mtime,reverse=True)[keep:]: old.unlink(missing_ok=True)
if __name__=="__main__": main()
