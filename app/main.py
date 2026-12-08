import os, uuid, zipfile, asyncio, smtplib, mimetypes, re, io, csv, json
from email.message import EmailMessage
from pathlib import Path, PurePosixPath
from fastapi import FastAPI, Request, Depends, Form, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse, StreamingResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from sqlalchemy import or_, func
from app.database import get_db, SessionLocal
from app.models import User, Track, ImportJob, TrackEvent
from app.export_import import read_records, indexes, match, mapped, AUDIO_EXT, IMAGE_EXT
from app.providers.suno import validate_suno_url, public_link_title, fetch_public_metadata, fetch_public_cover, fetch_public_audio
from app.audio import inspect_audio
from app.storage import MEDIA_DIR as STORAGE_DIR, put_file, local_path, open_s3, delete_object

APP_NAME = os.getenv("APP_NAME", "SUNO DOWNLOADER PRO")
MEDIA_DIR = STORAGE_DIR; MEDIA_DIR.mkdir(parents=True, exist_ok=True)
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
    msg.set_content(f"""Для сброса пароля откройте ссылку (действует 30 минут):
{base}/reset-password?token={token}
Если вы не запрашивали сброс, проигнорируйте письмо.""")
    with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=15) as s:
        s.starttls(); s.login(user,password); s.send_message(msg)

def page(request, db, user=None, q="", source_type="", sort="newest"):
    query=db.query(Track)
    if q:
        query=query.filter(or_(Track.title.ilike(f"%{q}%"), Track.artist.ilike(f"%{q}%"), Track.tags.ilike(f"%{q}%")))
    if source_type in {"upload","suno_link"}:
        query=query.filter(Track.source_type==source_type)
    ordering=Track.title.asc() if sort=="title" else Track.created_at.asc() if sort=="oldest" else Track.created_at.desc()
    tracks=query.order_by(ordering).all()
    jobs=db.query(ImportJob).order_by(ImportJob.created_at.desc()).limit(5).all()
    return templates.TemplateResponse("index.html", {"request":request,"user":None,"tracks":tracks,"q":q,"source_type":source_type,"sort":sort,"count":len(tracks),"jobs":jobs,"app_name":APP_NAME})


@app.get("/", response_class=HTMLResponse)
def home(request: Request, q: str = "", source_type: str = "", sort: str = "newest", db: Session=Depends(get_db)):
    return page(request,db,None,q,source_type,sort)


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


async def store_cover(upload: UploadFile | None) -> tuple[str | None, str]:
    if not upload or not upload.filename: return None, "local"
    from PIL import Image
    raw=await upload.read(8*1024*1024+1)
    if len(raw)>8*1024*1024: raise HTTPException(413,"Обложка превышает 8 МБ")
    try:
        from io import BytesIO
        image=Image.open(BytesIO(raw))
        if image.format not in {"JPEG","PNG","WEBP"}: raise ValueError("Разрешены JPEG, PNG или WebP")
        if image.width*image.height>20_000_000: raise ValueError("Слишком большое разрешение обложки")
        image.verify()
        image=Image.open(BytesIO(raw)).convert("RGB")
        key=f"covers/{uuid.uuid4().hex}.jpg"; path=MEDIA_DIR/f"tmp-{uuid.uuid4().hex}.jpg"
        image.save(path,"JPEG",quality=90,optimize=True)
        backend=put_file(key,path,"image/jpeg")
        return key, backend
    except HTTPException: raise
    except Exception as exc: raise HTTPException(400,"Не удалось проверить изображение обложки") from exc

@app.post("/import/link")
async def import_link(request: Request,url: str=Form(...),title: str|None=Form(None),
                      artist: str|None=Form(None),cover: UploadFile|None=File(None),
                      db: Session=Depends(get_db)):
    enforce_rate_limit(request,"link-import",20,3600)
    user=current_user(request,db)
    try: safe_url=validate_suno_url(url)
    except ValueError as e: raise HTTPException(400,str(e))
    public_meta={}
    try:
        public_meta=await fetch_public_metadata(safe_url)
    except Exception:
        # Public pages may block anonymous requests or omit metadata; saving the link still works.
        public_meta={}
    cover_name, cover_backend=await store_cover(cover)
    if not cover_name and public_meta.get("image_url"):
        try:
            raw_cover=await fetch_public_cover(public_meta["image_url"])
            if raw_cover:
                from io import BytesIO
                from PIL import Image
                image=Image.open(BytesIO(raw_cover))
                if image.format in {"JPEG","PNG","WEBP"} and image.width*image.height <= 20_000_000:
                    image.verify(); image=Image.open(BytesIO(raw_cover)).convert("RGB")
                    cover_path=MEDIA_DIR/f"tmp-{uuid.uuid4().hex}.jpg"
                    image.save(cover_path,"JPEG",quality=90,optimize=True)
                    cover_name=f"covers/{uuid.uuid4().hex}.jpg"
                    cover_backend=put_file(cover_name,cover_path,"image/jpeg")
        except Exception:
            cover_name=None; cover_backend="local"
    chosen_title=title or public_meta.get("title") or public_link_title(safe_url)
    chosen_artist=artist or public_meta.get("artist")
    notes="Публичная ссылка сохранена. Аудио загружается только из разрешённого источника или официального экспорта."
    if not public_meta.get("title") and not public_meta.get("image_url") and not public_meta.get("lyrics"):
        notes += " Публичные метаданные Suno анонимно не предоставлены; можно заполнить карточку вручную."
    db.add(Track(owner_id=user.id,title=str(chosen_title)[:300],
        artist=str(chosen_artist or "")[:200] or None,source_url=safe_url,cover_name=cover_name,
        cover_storage_backend=cover_backend,lyrics=public_meta.get("lyrics"),
        tags=(public_meta.get("description") or "")[:500] or None,
        source_type="suno_link",notes=notes))
    db.commit()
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
    meta={}
    if ext in {".mp3",".wav"}:
        try: meta=inspect_audio(dest,ext)
        except ValueError as exc:
            dest.unlink(missing_ok=True)
            raise HTTPException(400,str(exc))
    mime=("audio/mpeg" if ext==".mp3" else "audio/wav") if ext in {".mp3",".wav"} else upload.content_type or mimetypes.guess_type(name)[0] or "application/octet-stream"
    storage_key=f"audio/{stored}"; backend=put_file(storage_key,dest,mime)
    track=Track(owner_id=user.id,title=(meta.get("title") or Path(name).stem)[:300] or "Без названия",
        artist=meta.get("artist"),file_name=storage_key,storage_backend=backend,
        mime_type=mime,file_size=size,source_type="upload",audio_format=ext[1:],duration_seconds=meta.get("duration"))
    if meta.get("cover"):
        cover_key=f"covers/cover-{uuid.uuid4().hex}.jpg"
        cover_path=MEDIA_DIR/f"tmp-{uuid.uuid4().hex}.jpg"; cover_path.write_bytes(meta["cover"])
        track.cover_name=cover_key; track.cover_storage_backend=put_file(cover_key,cover_path,"image/jpeg")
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
                                mime=mimetypes.guess_type(member.name)[0] or "application/octet-stream"
                                audio_key=f"audio/{stored}"; audio_backend=put_file(audio_key,dest,mime)
                                track=Track(owner_id=job.owner_id,title=(fields.get("title") or Path(member.name).stem)[:300],artist=fields.get("artist"),lyrics=fields.get("lyrics"),tags=fields.get("tags"),source_url=fields.get("source_url"),file_name=audio_key,storage_backend=audio_backend,mime_type=mime,file_size=total,audio_format=ext[1:])
                                db.add(track); db.flush()
                                keys={str(meta.get(k,"" )).lower() for k in ("id","clip_id","song_id")} if meta else set()
                                candidates={Path(member.name).stem.lower(),(fields.get("title") or "").lower()}
                                for image_info in images:
                                    stem=Path(image_info.filename).stem.lower()
                                    if stem in candidates or stem in keys:
                                        img_ext=Path(image_info.filename).suffix.lower(); cover_name=f"covers/cover-{uuid.uuid4().hex}{img_ext}"
                                        cover_path=MEDIA_DIR/f"tmp-{uuid.uuid4().hex}{img_ext}"
                                        cover_path.write_bytes(zf.read(image_info))
                                        track.cover_name=cover_name; track.cover_storage_backend=put_file(cover_name,cover_path,mimetypes.guess_type(image_info.filename)[0] or "image/jpeg"); break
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
    if track.cover_storage_backend == "s3":
        return StreamingResponse(open_s3(track.cover_name), media_type="image/jpeg")
    try: path=local_path(track.cover_name)
    except ValueError: raise HTTPException(404)
    if not path.is_file(): raise HTTPException(404)
    return FileResponse(path)

@app.get("/media/{track_id}")
def media(track_id: int,request: Request,db: Session=Depends(get_db)):
    user=current_user(request,db); track=db.get(Track,track_id)
    if not track or not track.file_name: raise HTTPException(404)
    db.add(TrackEvent(owner_id=current_user(request,db).id,track_id=track.id,event_type="play")); db.commit()
    if track.storage_backend == "s3":
        total=track.file_size or 0
        range_header=request.headers.get("range")
        headers={"Accept-Ranges":"bytes"}
        status_code=200
        byte_range=None
        if range_header:
            match_range=re.fullmatch(r"bytes=(\d*)-(\d*)",range_header.strip())
            if not match_range or not total: raise HTTPException(416,"Некорректный диапазон")
            left,right=match_range.groups()
            if left:
                start=int(left); end=int(right) if right else total-1
            else:
                suffix=int(right or 0); start=max(total-suffix,0); end=total-1
            if start>=total or end<start: raise HTTPException(416,"Диапазон вне файла")
            end=min(end,total-1); byte_range=f"bytes={start}-{end}"
            headers["Content-Range"]=f"bytes {start}-{end}/{total}"
            headers["Content-Length"]=str(end-start+1); status_code=206
        elif total:
            headers["Content-Length"]=str(total)
        return StreamingResponse(open_s3(track.file_name,byte_range), status_code=status_code,
            media_type=track.mime_type or "application/octet-stream", headers=headers)
    try: path=local_path(track.file_name)
    except ValueError: raise HTTPException(404)
    if not path.is_file(): raise HTTPException(404)
    return FileResponse(path,media_type=track.mime_type or "application/octet-stream",filename=track.title+path.suffix,content_disposition_type="inline")

@app.get("/tracks/{track_id}/official-export")
def open_official_export(track_id: int, db: Session=Depends(get_db)):
    """Send the visitor to the public Suno page for its own official export flow.

    This intentionally does not fetch, decrypt, scrape, or proxy Suno media.
    """
    track=db.get(Track,track_id)
    if not track or not track.source_url:
        raise HTTPException(404,"У этой записи нет ссылки Suno")
    try:
        safe_url=validate_suno_url(track.source_url)
    except ValueError:
        raise HTTPException(400,"Сохранённая ссылка Suno некорректна")
    return RedirectResponse(safe_url, status_code=302)


@app.get("/tracks/{track_id}/download")
def download_track(track_id: int,request: Request,db: Session=Depends(get_db)):
    user=current_user(request,db); track=db.get(Track,track_id)
    if not track or not track.file_name: raise HTTPException(404)
    db.add(TrackEvent(owner_id=current_user(request,db).id,track_id=track.id,event_type="download")); db.commit()
    if track.storage_backend == "s3":
        safe_title=re.sub(r"[^A-Za-z0-9._ -]+","_",track.title).strip(" ._")[:120] or "audio"
        return StreamingResponse(open_s3(track.file_name), media_type=track.mime_type or "application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{safe_title}.{track.audio_format or "mp3"}"'})
    try: path=local_path(track.file_name)
    except ValueError: raise HTTPException(404)
    if not path.is_file(): raise HTTPException(404)
    return FileResponse(path,media_type=track.mime_type or "application/octet-stream",filename=track.title+path.suffix)

@app.post("/tracks/{track_id}/delete")
def delete_track(track_id: int):
    raise HTTPException(403, "Удаление отключено в публичной библиотеке")



def _admin_guard(request: Request):
    expected=os.getenv("LIBRARY_ADMIN_TOKEN","")
    supplied=request.headers.get("x-admin-token","")
    if not expected or not supplied or not __import__("hmac").compare_digest(expected,supplied):
        raise HTTPException(403,"Требуется действительный административный токен")

def _track_json(t: Track):
    return {"id":t.id,"title":t.title,"artist":t.artist,"source_url":t.source_url,
        "source_type":t.source_type,"audio_available":bool(t.file_name),
        "status":"Аудио доступно" if t.file_name else "Только ссылка",
        "duration_seconds":t.duration_seconds,"audio_format":t.audio_format,
        "mime_type":t.mime_type,"file_size":t.file_size,"created_at":t.created_at.isoformat() if t.created_at else None,
        "cover_url":f"/covers/{t.id}" if t.cover_name else None,
        "audio_url":f"/media/{t.id}" if t.file_name else None,
        "download_url":f"/api/tracks/{t.id}/download" if t.file_name else None,
        # This is the official Suno song page, not a direct media URL.
        "official_export_url":t.source_url if t.source_url else None,
        "official_export_page":f"/tracks/{t.id}/official-export" if t.source_url else None,
        "lyrics":t.lyrics,"tags":t.tags,"notes":t.notes}

@app.get("/api/suno/preview")
async def api_suno_preview(url: str, request: Request):
    enforce_rate_limit(request,"suno-preview",30,3600)
    try:
        safe_url=validate_suno_url(url)
        metadata=await fetch_public_metadata(safe_url)
    except ValueError as exc:
        raise HTTPException(400,str(exc))
    except Exception:
        raise HTTPException(502,"Не удалось получить публичные метаданные Suno. Ссылку всё равно можно сохранить вручную.")
    return {"url":safe_url,"metadata_available":bool(metadata.get("title") or metadata.get("image_url") or metadata.get("lyrics")),
            "title":metadata.get("title"),"artist":metadata.get("artist"),"description":metadata.get("description"),
            "cover_url":metadata.get("image_url"),"lyrics":metadata.get("lyrics"),"resolved_url":metadata.get("resolved_url"),
            "audio_available":bool(metadata.get("audio_url")),"audio_note":"Найден публичный аудиоадрес; можно проверить загрузку." if metadata.get("audio_url") else "Suno не показал прямой публичный аудиофайл в HTML."}

@app.post("/api/tracks/link")
async def api_track_link(payload: dict, request: Request, db: Session=Depends(get_db)):
    enforce_rate_limit(request,"api-link",20,3600)
    try: safe_url=validate_suno_url(str(payload.get("url","")))
    except ValueError as exc: raise HTTPException(400,str(exc))
    try: meta=await fetch_public_metadata(safe_url)
    except Exception: meta={}
    user=current_user(request,db)
    cover_name=None; cover_backend="local"
    if meta.get("image_url"):
        try:
            raw=await fetch_public_cover(meta["image_url"])
            if raw:
                from io import BytesIO
                from PIL import Image
                image=Image.open(BytesIO(raw))
                if image.format in {"JPEG","PNG","WEBP"} and image.width*image.height <= 20_000_000:
                    image.verify(); image=Image.open(BytesIO(raw)).convert("RGB")
                    path=MEDIA_DIR/f"tmp-{uuid.uuid4().hex}.jpg"; image.save(path,"JPEG",quality=90,optimize=True)
                    cover_name=f"covers/{uuid.uuid4().hex}.jpg"; cover_backend=put_file(cover_name,path,"image/jpeg")
        except Exception:
            cover_name=None; cover_backend="local"
    track=Track(owner_id=user.id,title=str(payload.get("title") or meta.get("title") or public_link_title(safe_url))[:300],
        artist=str(payload.get("artist") or meta.get("artist") or "")[:200] or None,source_url=safe_url,
        cover_name=cover_name,cover_storage_backend=cover_backend,lyrics=meta.get("lyrics"),
        tags=(meta.get("description") or "")[:500] or None,
        source_type="suno_link",notes="Публичные метаданные получены без Cookie. Аудио доступно только при наличии разрешённого прямого источника или официального экспорта.")
    db.add(track); db.commit(); db.refresh(track)
    result=_track_json(track); result["metadata_available"]=bool(meta.get("title") or meta.get("image_url") or meta.get("lyrics"))
    return result


@app.post("/api/tracks/{track_id}/resolve-audio")
async def api_resolve_public_audio(track_id: int, request: Request, db: Session=Depends(get_db)):
    """Download only media explicitly exposed in anonymous public page HTML."""
    enforce_rate_limit(request, "public-audio-resolve", 5, 3600)
    track=db.get(Track, track_id)
    if not track or not track.source_url:
        raise HTTPException(404, "Ссылка Suno не найдена.")
    if track.file_name:
        return {**_track_json(track), "message":"Аудиофайл уже прикреплён."}
    try:
        meta=await fetch_public_metadata(track.source_url)
        audio_url=meta.get("audio_url")
        if not audio_url:
            raise ValueError("Suno не предоставляет прямой публичный аудиофайл для этой ссылки. Используйте официальный экспорт или прикрепите свой файл.")
        raw, ext, mime=await fetch_public_audio(audio_url)
        temp=MEDIA_DIR/f"tmp-{uuid.uuid4().hex}{ext}"
        temp.write_bytes(raw)
        key=f"audio/{uuid.uuid4().hex}{ext}"
        backend=put_file(key,temp,mime)
        track.file_name=key; track.storage_backend=backend; track.mime_type=mime
        track.file_size=len(raw); track.audio_format=ext.lstrip(".")
        track.source_type="suno_link"
        if meta.get("title") and (not track.title or track.title in {"Трек Suno", "Плейлист Suno"}): track.title=meta["title"][:300]
        if meta.get("artist") and not track.artist: track.artist=meta["artist"][:200]
        if meta.get("lyrics") and not track.lyrics: track.lyrics=meta["lyrics"][:20000]
        track.notes="Аудио получено по прямому публичному URL, обнаруженному в HTML страницы Suno без Cookie и обхода ограничений."
        db.commit(); db.refresh(track)
        return {**_track_json(track), "message":"Публичный аудиофайл загружен."}
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except Exception as exc:
        raise HTTPException(502, "Не удалось получить публичный аудиофайл. Ссылка и доступность аудио не подменялись.") from exc


@app.get("/api/tracks/{track_id}/asset-pack")
def api_asset_pack(track_id: int, db: Session=Depends(get_db)):
    track=db.get(Track, track_id)
    if not track: raise HTTPException(404, "Трек не найден")
    output=io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as zf:
        metadata={"id":track.id,"title":track.title,"artist":track.artist,"source_url":track.source_url,
                  "audio_available":bool(track.file_name),"audio_format":track.audio_format,"mime_type":track.mime_type,
                  "duration_seconds":track.duration_seconds,"lyrics_available":bool(track.lyrics),"cover_available":bool(track.cover_name),
                  "created_at":track.created_at.isoformat() if track.created_at else None,"notes":track.notes}
        zf.writestr("metadata.json", json.dumps(metadata, ensure_ascii=False, indent=2))
        csv_buffer=io.StringIO(); writer=csv.DictWriter(csv_buffer, fieldnames=["id","title","artist","source_url","audio_format","audio_available"])
        writer.writeheader(); writer.writerow({"id":track.id,"title":track.title,"artist":track.artist or "","source_url":track.source_url or "","audio_format":track.audio_format or "","audio_available":bool(track.file_name)})
        zf.writestr("tracks.csv", csv_buffer.getvalue())
        if track.file_name:
            if track.storage_backend == "s3":
                audio_body=open_s3(track.file_name).read()
            else:
                audio_body=local_path(track.file_name).read_bytes()
            zf.writestr(f"audio/{Path(track.file_name).name}", audio_body)
        if track.cover_name:
            if track.cover_storage_backend == "s3": cover_body=open_s3(track.cover_name).read()
            else: cover_body=local_path(track.cover_name).read_bytes()
            zf.writestr(f"cover/{Path(track.cover_name).name}", cover_body)
        if track.lyrics:
            zf.writestr("lyrics.txt", track.lyrics)
    safe=re.sub(r"[^A-Za-z0-9._-]+", "_", track.title).strip("._")[:80] or f"track-{track.id}"
    return Response(output.getvalue(), media_type="application/zip", headers={"Content-Disposition":f'attachment; filename="{safe}-asset-pack.zip"'})

@app.post("/api/tracks/upload")
async def api_track_upload(request: Request, file: UploadFile=File(...), track_id: int|None=None,
                           title: str|None=Form(None), artist: str|None=Form(None), db: Session=Depends(get_db)):
    enforce_rate_limit(request,"api-audio-upload",15,3600)
    filename=Path(file.filename or "audio").name
    ext=Path(filename).suffix.lower()
    if ext not in {".mp3",".wav"}: raise HTTPException(400,"Разрешены только MP3 и WAV")
    tmp=MEDIA_DIR/f"tmp-{uuid.uuid4().hex}{ext}"
    size=0
    try:
        with tmp.open("wb") as out:
            while chunk:=await file.read(1024*1024):
                size+=len(chunk)
                if size>MAX_UPLOAD: raise HTTPException(413,"Файл превышает лимит загрузки")
                out.write(chunk)
        if size<128: raise HTTPException(400,"Аудиофайл слишком мал или повреждён")
        try: meta=inspect_audio(tmp,ext)
        except ValueError as exc: raise HTTPException(400,str(exc))
        user=current_user(request,db)
        track=db.get(Track,track_id) if track_id else None
        if track_id and not track: raise HTTPException(404,"Карточка трека не найдена")
        key=f"audio/{uuid.uuid4().hex}{ext}"
        mime="audio/mpeg" if ext==".mp3" else "audio/wav"
        backend=put_file(key,tmp,mime)
        old_file=track.file_name if track else None
        old_backend=track.storage_backend if track else "local"
        if track:
            track.file_name=key; track.mime_type=mime; track.file_size=size
            track.duration_seconds=meta["duration"]; track.audio_format=meta["format"]; track.storage_backend=backend
            track.source_type="suno_link" if track.source_url else "upload"
            track.title=(title or meta["title"] or track.title)[:300]
            track.artist=(artist or meta["artist"] or track.artist or "")[:200] or None
        else:
            track=Track(owner_id=user.id,title=(title or meta["title"] or Path(filename).stem)[:300],
                artist=(artist or meta["artist"] or "")[:200] or None,file_name=key,
                mime_type=mime,file_size=size,duration_seconds=meta["duration"],audio_format=meta["format"],
                source_type="upload",storage_backend=backend)
            db.add(track)
        db.flush()
        if meta["cover"]:
            cover_key=f"covers/{uuid.uuid4().hex}.jpg"
            cover_path=MEDIA_DIR/f"tmp-{uuid.uuid4().hex}.jpg"; cover_path.write_bytes(meta["cover"])
            cover_backend=put_file(cover_key,cover_path,"image/jpeg")
            track.cover_name=cover_key; track.cover_storage_backend=cover_backend
        db.commit(); db.refresh(track)
        if old_file:
            try: delete_object(old_file,old_backend)
            except Exception: pass
        return _track_json(track)
    finally:
        tmp.unlink(missing_ok=True)

@app.post("/api/tracks/{track_id}/audio")
async def api_attach_audio(track_id: int, request: Request, file: UploadFile=File(...),
                           db: Session=Depends(get_db)):
    return await api_track_upload(request,file,track_id=track_id,title=None,artist=None,db=db)

@app.post("/tracks/{track_id}/audio")
async def attach_audio_form(track_id: int, request: Request, file: UploadFile=File(...), db: Session=Depends(get_db)):
    result=await api_track_upload(request,file,track_id=track_id,title=None,artist=None,db=db)
    return RedirectResponse("/",303)

@app.get("/api/tracks")
def api_tracks(q: str="", source_type: str|None=None, sort: str="newest", db: Session=Depends(get_db)):
    query=db.query(Track)
    if q: query=query.filter(or_(Track.title.ilike(f"%{q}%"),Track.artist.ilike(f"%{q}%"),Track.tags.ilike(f"%{q}%")))
    if source_type in {"upload","suno_link"}: query=query.filter(Track.source_type==source_type)
    query=query.order_by(Track.created_at.asc() if sort=="oldest" else Track.title.asc() if sort=="title" else Track.created_at.desc())
    return {"items":[_track_json(t) for t in query.limit(500).all()]}

@app.get("/api/tracks/{track_id}")
def api_track_detail(track_id: int, db: Session=Depends(get_db)):
    track=db.get(Track,track_id)
    if not track: raise HTTPException(404,"Трек не найден")
    return _track_json(track)

@app.get("/api/tracks/{track_id}/download")
def api_track_download(track_id: int, request: Request, db: Session=Depends(get_db)):
    return download_track(track_id,request,db)

@app.patch("/api/tracks/{track_id}")
def api_track_update(track_id: int, payload: dict, request: Request, db: Session=Depends(get_db)):
    _admin_guard(request)
    track=db.get(Track,track_id)
    if not track: raise HTTPException(404,"Трек не найден")
    if "title" in payload: track.title=str(payload["title"]).strip()[:300] or track.title
    if "artist" in payload: track.artist=str(payload["artist"]).strip()[:200] or None
    if "source_url" in payload and payload["source_url"]:
        try: track.source_url=validate_suno_url(str(payload["source_url"]))
        except ValueError as exc: raise HTTPException(400,str(exc))
    db.commit(); db.refresh(track)
    return _track_json(track)

@app.delete("/api/tracks/{track_id}")
def api_track_delete(track_id: int, request: Request, db: Session=Depends(get_db)):
    _admin_guard(request)
    track=db.get(Track,track_id)
    if not track: raise HTTPException(404,"Трек не найден")
    if track.file_name: delete_object(track.file_name,track.storage_backend)
    if track.cover_name:
        try: delete_object(track.cover_name,track.cover_storage_backend)
        except Exception: pass
    db.delete(track); db.commit()
    return {"deleted":True,"id":track_id}

@app.get("/health")
def health(): return {"status":"ok"}
