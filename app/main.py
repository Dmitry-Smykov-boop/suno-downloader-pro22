import os, uuid, zipfile, asyncio, smtplib, mimetypes
from email.message import EmailMessage
from pathlib import Path, PurePosixPath
from fastapi import FastAPI, Request, Depends, Form, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from sqlalchemy import or_, func
from app.database import get_db, SessionLocal
from app.models import User, Track, ImportJob, TrackEvent
from app.export_import import read_records, indexes, match, mapped, AUDIO_EXT, IMAGE_EXT
from app.providers.suno import validate_suno_url, public_link_title

APP_NAME = os.getenv("APP_NAME", "SUNO DOWNLOADER PRO")
MEDIA_DIR = Path(os.getenv("MEDIA_DIR", "data/media")); MEDIA_DIR.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD = int(os.getenv("MAX_UPLOAD_MB", "250")) * 1024 * 1024
ALLOWED_EXT = {".mp3", ".wav", ".m4a", ".flac", ".ogg"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
app = FastAPI(title=APP_NAME)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")

# Per-process throttling. Use an edge/WAF limit too if running multiple Render instances.
from collections import defaultdict, deque
from time import monotonic
_RATE_BUCKETS=defaultdict(deque)
def enforce_rate_limit(request: Request, key: str, limit: int, window: int=60):
    ip=request.client.host if request.client else "unknown"
    bucket=_RATE_BUCKETS[f"{key}:{ip}"]; now=monotonic()
    while bucket and now-bucket[0]>window: bucket.popleft()
    if len(bucket)>=limit: raise HTTPException(429,"Слишком много запросов. Попробуйте позже.")
    bucket.append(now)

def current_user(request: Request, db: Session):
    """Return the single internal library owner; visitors do not authenticate."""
    user = db.query(User).order_by(User.id.asc()).first()
    if user is None:
        user = User(email="shared-library@local.invalid",
                    password_hash="disabled-no-login",
                    is_admin=False, is_active=True)
        db.add(user)
        db.commit()
        db.refresh(user)
    return user


def require_user(request: Request, db: Session):
    return current_user(request, db)


def send_reset_email(email: str, token: str):
    host=os.getenv("SMTP_HOST"); sender=os.getenv("SMTP_FROM"); user=os.getenv("SMTP_USER"); password=os.getenv("SMTP_PASSWORD")
    if not all([host, sender, user, password]): raise RuntimeError("SMTP не настроен: добавьте SMTP_HOST, SMTP_FROM, SMTP_USER, SMTP_PASSWORD")
    msg=EmailMessage(); msg["Subject"]="Сброс пароля SUNO DOWNLOADER PRO"; msg["From"]=sender; msg["To"]=email
    base=os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")
    msg.set_content(f"Для сброса пароля откройте ссылку (действует 30 минут):\n{base}/reset-password?token={token}\nЕсли вы не запрашивали сброс, проигнорируйте письмо.")
    with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=15) as s:
        s.starttls(); s.login(user,password); s.send_message(msg)

def page(request, db, user=None, q=""):
    query=db.query(Track)
    if q:
        query=query.filter(or_(Track.title.ilike(f"%{q}%"), Track.artist.ilike(f"%{q}%"), Track.tags.ilike(f"%{q}%")))
    tracks=query.order_by(Track.created_at.desc()).all()
    jobs=db.query(ImportJob).order_by(ImportJob.created_at.desc()).limit(5).all()
    return templates.TemplateResponse("index.html", {"request":request,"user":None,"tracks":tracks,"q":q,"count":len(tracks),"jobs":jobs,"app_name":APP_NAME})


@app.get("/", response_class=HTMLResponse)
def home(request: Request, q: str = "", db: Session=Depends(get_db)):
    return page(request,db,None,q)


@app.get("/login")
@app.get("/register")
@app.get("/forgot-password")
@app.get("/reset-password")
def obsolete_auth_routes():
    return RedirectResponse("/", 303)


@app.post("/login")
@app.post("/register")
@app.post("/logout")
@app.post("/forgot-password")
@app.post("/reset-password")
def obsolete_auth_actions():
    return RedirectResponse("/", 303)


@app.get("/admin")
def obsolete_admin_page():
    return RedirectResponse("/", 303)


@app.post("/import/link")
def import_link(request: Request,url: str=Form(...),db: Session=Depends(get_db)):
    enforce_rate_limit(request,"link-import",20,3600)
    user=current_user(request,db)
    try: safe_url=validate_suno_url(url)
    except ValueError as e: raise HTTPException(400,str(e))
    db.add(Track(owner_id=user.id,title=public_link_title(safe_url),source_url=safe_url,notes="Ссылка сохранена. Аудио добавляется через официальный экспорт Suno или собственный файл.")); db.commit()
    return RedirectResponse("/",303)

async def store_file(upload: UploadFile, user: User, db: Session):
    name=Path(upload.filename or "audio").name; ext=Path(name).suffix.lower()
    if ext not in ALLOWED_EXT: raise HTTPException(400,f"Формат {ext or 'без расширения'} не поддерживается")
    stored=f"{uuid.uuid4().hex}{ext}"; dest=MEDIA_DIR/stored; size=0
    try:
        with dest.open("wb") as out:
            while chunk:=await upload.read(1024*1024):
                size+=len(chunk)
                if size>MAX_UPLOAD: raise HTTPException(413,"Файл превышает лимит загрузки")
                out.write(chunk)
    except Exception: dest.unlink(missing_ok=True); raise
    track=Track(owner_id=user.id,title=Path(name).stem[:300] or "Без названия",file_name=stored,mime_type=upload.content_type or mimetypes.guess_type(name)[0] or "application/octet-stream",file_size=size)
    db.add(track); db.commit(); return track

async def queue_zip(upload: UploadFile,user: User,db: Session):
    filename=f"{uuid.uuid4().hex}.zip"; path=MEDIA_DIR/filename; size=0
    with path.open("wb") as out:
        while chunk:=await upload.read(1024*1024):
            size+=len(chunk)
            if size>MAX_UPLOAD: path.unlink(missing_ok=True); raise HTTPException(413,"ZIP превышает лимит")
            out.write(chunk)
    job=ImportJob(owner_id=user.id,archive_name=filename,status="queued"); db.add(job); db.commit()

async def process_jobs():
    # Durable PostgreSQL-backed queue; one worker loop per web instance.
    while True:
        try:
            with SessionLocal() as db:
                job=db.query(ImportJob).filter(ImportJob.status=="queued").order_by(ImportJob.created_at.asc()).with_for_update(skip_locked=True).first()
                if job:
                    job.status="processing"; db.commit(); archive=MEDIA_DIR/job.archive_name; imported=0
                    try:
                        with zipfile.ZipFile(archive) as zf:
                            records=read_records(zf); ids,titles=indexes(records); images=[i for i in zf.infolist() if not i.is_dir() and i.file_size <= 8*1024*1024 and PurePosixPath(i.filename).suffix.lower() in IMAGE_EXT]
                            for info in zf.infolist():
                                if info.is_dir() or info.file_size>MAX_UPLOAD: continue
                                member=PurePosixPath(info.filename)
                                if member.is_absolute() or ".." in member.parts: continue
                                ext=member.suffix.lower()
                                if ext in IMAGE_EXT: continue
                                if ext not in AUDIO_EXT: continue
                                stored=f"{uuid.uuid4().hex}{ext}"; dest=MEDIA_DIR/stored; total=0
                                with zf.open(info) as src,dest.open("wb") as dst:
                                    while chunk:=src.read(1024*1024):
                                        total+=len(chunk)
                                        if total>MAX_UPLOAD: break
                                        dst.write(chunk)
                                if total>MAX_UPLOAD: dest.unlink(missing_ok=True); continue
                                meta=match(member.name,ids,titles); fields=mapped(meta)
                                track=Track(owner_id=job.owner_id,title=(fields.get("title") or Path(member.name).stem)[:300],artist=fields.get("artist"),lyrics=fields.get("lyrics"),tags=fields.get("tags"),source_url=fields.get("source_url"),file_name=stored,mime_type=mimetypes.guess_type(member.name)[0] or "application/octet-stream",file_size=total)
                                db.add(track); db.flush()
                                keys={str(meta.get(k,"" )).lower() for k in ("id","clip_id","song_id")} if meta else set()
                                candidates={Path(member.name).stem.lower(),(fields.get("title") or "").lower()}
                                for image_info in images:
                                    stem=Path(image_info.filename).stem.lower()
                                    if stem in candidates or stem in keys:
                                        img_ext=Path(image_info.filename).suffix.lower(); cover_name=f"cover-{uuid.uuid4().hex}{img_ext}"
                                        (MEDIA_DIR/cover_name).write_bytes(zf.read(image_info)); track.cover_name=cover_name; break
                                imported+=1
                        job.imported_count=imported; job.status="completed"
                    except Exception as exc:
                        job.status="failed"; job.error_text=str(exc)[:1000]
                    finally:
                        archive.unlink(missing_ok=True); db.commit()
                else:
                    await asyncio.sleep(3)
        except Exception:
            await asyncio.sleep(5)

@app.on_event("startup")
async def start_import_worker():
    app.state.import_worker=asyncio.create_task(process_jobs())

@app.on_event("shutdown")
async def stop_import_worker():
    task=getattr(app.state,"import_worker",None)
    if task: task.cancel()

@app.post("/upload")
async def upload_files(request: Request,files: list[UploadFile]=File(...),db: Session=Depends(get_db)):
    enforce_rate_limit(request,"upload",30,3600)
    user=current_user(request,db)
    for upload in files:
        if Path(upload.filename or "").suffix.lower()==".zip": await queue_zip(upload,user,db)
        else: await store_file(upload,user,db)
    return RedirectResponse("/",303)

@app.get("/jobs/{job_id}")
def job_status(job_id: int,request: Request,db: Session=Depends(get_db)):
    user=current_user(request,db); job=db.get(ImportJob,job_id)
    if not job: raise HTTPException(404)
    return {"id":job.id,"status":job.status,"imported_count":job.imported_count,"error":job.error_text}

@app.get("/tracks/{track_id}/edit")
def edit_track_page(track_id: int):
    raise HTTPException(403, "Редактирование отключено в публичной библиотеке")

@app.post("/tracks/{track_id}/edit")
async def edit_track(track_id: int):
    raise HTTPException(403, "Редактирование отключено в публичной библиотеке")


@app.get("/covers/{track_id}")
def cover(track_id: int,request: Request,db: Session=Depends(get_db)):
    user=current_user(request,db); track=db.get(Track,track_id)
    if not track or not track.cover_name: raise HTTPException(404)
    path=(MEDIA_DIR/track.cover_name).resolve()
    if MEDIA_DIR.resolve() not in path.parents or not path.is_file(): raise HTTPException(404)
    return FileResponse(path)

@app.get("/media/{track_id}")
def media(track_id: int,request: Request,db: Session=Depends(get_db)):
    user=current_user(request,db); track=db.get(Track,track_id)
    if not track or not track.file_name: raise HTTPException(404)
    path=(MEDIA_DIR/track.file_name).resolve()
    if MEDIA_DIR.resolve() not in path.parents or not path.is_file(): raise HTTPException(404)
    db.add(TrackEvent(owner_id=current_user(request,db).id,track_id=track.id,event_type="play")); db.commit()
    return FileResponse(path,media_type=track.mime_type or "application/octet-stream",filename=track.title+path.suffix,content_disposition_type="inline")

@app.get("/tracks/{track_id}/download")
def download_track(track_id: int,request: Request,db: Session=Depends(get_db)):
    user=current_user(request,db); track=db.get(Track,track_id)
    if not track or not track.file_name: raise HTTPException(404)
    path=(MEDIA_DIR/track.file_name).resolve()
    if MEDIA_DIR.resolve() not in path.parents or not path.is_file(): raise HTTPException(404)
    db.add(TrackEvent(owner_id=current_user(request,db).id,track_id=track.id,event_type="download")); db.commit()
    return FileResponse(path,media_type=track.mime_type or "application/octet-stream",filename=track.title+path.suffix)

@app.post("/tracks/{track_id}/delete")
def delete_track(track_id: int):
    raise HTTPException(403, "Удаление отключено в публичной библиотеке")


@app.get("/health")
def health(): return {"status":"ok"}
