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
from app.security import verify_password, hash_password, make_session, read_session, make_reset_token, read_reset_token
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
    token = request.cookies.get("suno_session"); uid = read_session(token) if token else None
    return db.get(User, uid) if uid else None

def require_user(request: Request, db: Session):
    user = current_user(request, db)
    if not user or not user.is_active: raise HTTPException(401, "Требуется вход")
    return user

def send_reset_email(email: str, token: str):
    host=os.getenv("SMTP_HOST"); sender=os.getenv("SMTP_FROM"); user=os.getenv("SMTP_USER"); password=os.getenv("SMTP_PASSWORD")
    if not all([host, sender, user, password]): raise RuntimeError("SMTP не настроен: добавьте SMTP_HOST, SMTP_FROM, SMTP_USER, SMTP_PASSWORD")
    msg=EmailMessage(); msg["Subject"]="Сброс пароля SUNO DOWNLOADER PRO"; msg["From"]=sender; msg["To"]=email
    base=os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")
    msg.set_content(f"Для сброса пароля откройте ссылку (действует 30 минут):\n{base}/reset-password?token={token}\nЕсли вы не запрашивали сброс, проигнорируйте письмо.")
    with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=15) as s:
        s.starttls(); s.login(user,password); s.send_message(msg)

def page(request, db, user, q=""):
    query=db.query(Track).filter(Track.owner_id==user.id)
    if q: query=query.filter(or_(Track.title.ilike(f"%{q}%"), Track.artist.ilike(f"%{q}%"), Track.tags.ilike(f"%{q}%")))
    tracks=query.order_by(Track.created_at.desc()).all()
    jobs=db.query(ImportJob).filter(ImportJob.owner_id==user.id).order_by(ImportJob.created_at.desc()).limit(5).all()
    return templates.TemplateResponse("index.html", {"request":request,"user":user,"tracks":tracks,"q":q,"count":len(tracks),"jobs":jobs,"app_name":APP_NAME})

@app.get("/", response_class=HTMLResponse)
def home(request: Request, db: Session=Depends(get_db)):
    user=current_user(request,db)
    if not user: return RedirectResponse("/login",303)
    return page(request,db,user)

@app.get("/register", response_class=HTMLResponse)
def register_page(request: Request): return templates.TemplateResponse("register.html",{"request":request,"error":None,"app_name":APP_NAME})

@app.post("/register")
def register(request: Request, email: str=Form(...), password: str=Form(...), password2: str=Form(...), db: Session=Depends(get_db)):
    enforce_rate_limit(request,"register",5,3600)
    email=email.strip().lower()
    if len(password)<10 or len(password)>72 or password!=password2:
        return templates.TemplateResponse("register.html",{"request":request,"error":"Пароли должны совпадать и содержать от 10 до 72 символов.","app_name":APP_NAME},status_code=400)
    if db.query(User).filter(func.lower(User.email)==email).first():
        return templates.TemplateResponse("register.html",{"request":request,"error":"Этот email уже зарегистрирован.","app_name":APP_NAME},status_code=400)
    user=User(email=email,password_hash=hash_password(password),is_admin=False); db.add(user); db.commit()
    response=RedirectResponse("/",303); response.set_cookie("suno_session",make_session(user.id),httponly=True,samesite="lax",secure=os.getenv("SESSION_COOKIE_SECURE","false").lower()=="true",max_age=604800); return response

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request): return templates.TemplateResponse("login.html",{"request":request,"error":None,"app_name":APP_NAME})

@app.post("/login")
def login(request: Request,email: str=Form(...),password: str=Form(...),db: Session=Depends(get_db)):
    enforce_rate_limit(request,"login",10,300)
    user=db.query(User).filter(func.lower(User.email)==email.lower()).first()
    if not user or not user.is_active or not verify_password(password,user.password_hash):
        return templates.TemplateResponse("login.html",{"request":request,"error":"Неверный email или пароль","app_name":APP_NAME},status_code=400)
    response=RedirectResponse("/",303); response.set_cookie("suno_session",make_session(user.id),httponly=True,samesite="lax",secure=os.getenv("SESSION_COOKIE_SECURE","false").lower()=="true",max_age=604800); return response

@app.get("/forgot-password",response_class=HTMLResponse)
def forgot_page(request: Request): return templates.TemplateResponse("forgot.html",{"request":request,"message":None,"app_name":APP_NAME})

@app.post("/forgot-password")
def forgot(request: Request,email: str=Form(...),db: Session=Depends(get_db)):
    enforce_rate_limit(request,"forgot",3,3600)
    user=db.query(User).filter(func.lower(User.email)==email.lower()).first()
    # Generic response prevents account enumeration.
    if user:
        try: send_reset_email(user.email,make_reset_token(user.email))
        except Exception: return templates.TemplateResponse("forgot.html",{"request":request,"message":"Письмо отправить не удалось. Проверьте настройки SMTP или обратитесь к администратору.","app_name":APP_NAME},status_code=503)
    return templates.TemplateResponse("forgot.html",{"request":request,"message":"Если аккаунт существует, письмо со ссылкой отправлено.","app_name":APP_NAME})

@app.get("/reset-password",response_class=HTMLResponse)
def reset_page(request: Request,token: str):
    if not read_reset_token(token): raise HTTPException(400,"Ссылка недействительна или устарела")
    return templates.TemplateResponse("reset.html",{"request":request,"token":token,"error":None,"app_name":APP_NAME})

@app.post("/reset-password")
def reset_password(request: Request,token: str=Form(...),password: str=Form(...),password2: str=Form(...),db: Session=Depends(get_db)):
    email=read_reset_token(token)
    if not email: raise HTTPException(400,"Ссылка недействительна или устарела")
    if password!=password2 or len(password)<10 or len(password)>72:
        return templates.TemplateResponse("reset.html",{"request":request,"token":token,"error":"Пароли должны совпадать и содержать от 10 до 72 символов.","app_name":APP_NAME},status_code=400)
    user=db.query(User).filter(func.lower(User.email)==email.lower()).first()
    if not user: raise HTTPException(404,"Аккаунт не найден")
    user.password_hash=hash_password(password); db.commit(); return RedirectResponse("/login",303)

@app.post("/logout")
def logout():
    response=RedirectResponse("/login",303); response.delete_cookie("suno_session"); return response

@app.get("/admin",response_class=HTMLResponse)
def admin(request: Request,db: Session=Depends(get_db)):
    user=require_user(request,db)
    if not user.is_admin: raise HTTPException(403,"Только администратор")
    users=db.query(User).order_by(User.created_at.desc()).all(); tracks_count=db.query(Track).count()
    jobs_count=db.query(ImportJob).count(); events_count=db.query(TrackEvent).count()
    recent_jobs=db.query(ImportJob).order_by(ImportJob.created_at.desc()).limit(20).all()
    recent_events=db.query(TrackEvent).order_by(TrackEvent.created_at.desc()).limit(20).all()
    return templates.TemplateResponse("admin.html",{"request":request,"user":user,"users":users,"tracks_count":tracks_count,"jobs_count":jobs_count,"events_count":events_count,"recent_jobs":recent_jobs,"recent_events":recent_events,"app_name":APP_NAME})

@app.post("/admin/users/{user_id}/toggle")
def toggle_user(user_id: int,request: Request,db: Session=Depends(get_db)):
    admin_user=require_user(request,db)
    if not admin_user.is_admin: raise HTTPException(403)
    target=db.get(User,user_id)
    if not target: raise HTTPException(404)
    if target.id==admin_user.id: raise HTTPException(400,"Нельзя отключить самого себя")
    target.is_active=not target.is_active; db.commit(); return RedirectResponse("/admin",303)

@app.post("/import/link")
def import_link(request: Request,url: str=Form(...),db: Session=Depends(get_db)):
    enforce_rate_limit(request,"link-import",20,3600)
    user=require_user(request,db)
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
    user=require_user(request,db)
    for upload in files:
        if Path(upload.filename or "").suffix.lower()==".zip": await queue_zip(upload,user,db)
        else: await store_file(upload,user,db)
    return RedirectResponse("/",303)

@app.get("/jobs/{job_id}")
def job_status(job_id: int,request: Request,db: Session=Depends(get_db)):
    user=require_user(request,db); job=db.get(ImportJob,job_id)
    if not job or job.owner_id!=user.id: raise HTTPException(404)
    return {"id":job.id,"status":job.status,"imported_count":job.imported_count,"error":job.error_text}

@app.get("/tracks/{track_id}/edit",response_class=HTMLResponse)
def edit_track_page(track_id: int,request: Request,db: Session=Depends(get_db)):
    user=require_user(request,db); track=db.get(Track,track_id)
    if not track or track.owner_id!=user.id: raise HTTPException(404)
    return templates.TemplateResponse("edit_track.html",{"request":request,"user":user,"track":track,"app_name":APP_NAME})

@app.post("/tracks/{track_id}/edit")
async def edit_track(track_id: int,request: Request,title: str=Form(...),artist: str=Form(""),lyrics: str=Form(""),tags: str=Form(""),cover: UploadFile|None=File(None),db: Session=Depends(get_db)):
    user=require_user(request,db); track=db.get(Track,track_id)
    if not track or track.owner_id!=user.id: raise HTTPException(404)
    track.title=title.strip()[:300] or "Без названия"; track.artist=artist.strip()[:200] or None; track.lyrics=lyrics[:50000] or None; track.tags=tags.strip()[:500] or None
    if cover and cover.filename:
        ext=Path(cover.filename).suffix.lower()
        if ext not in IMAGE_EXT: raise HTTPException(400,"Обложка должна быть JPG, PNG или WebP")
        data=await cover.read(8*1024*1024+1)
        if len(data)>8*1024*1024: raise HTTPException(413,"Обложка больше 8 МБ")
        name=f"cover-{uuid.uuid4().hex}{ext}"; (MEDIA_DIR/name).write_bytes(data)
        if track.cover_name: (MEDIA_DIR/track.cover_name).unlink(missing_ok=True)
        track.cover_name=name
    db.commit(); return RedirectResponse("/",303)

@app.get("/covers/{track_id}")
def cover(track_id: int,request: Request,db: Session=Depends(get_db)):
    user=require_user(request,db); track=db.get(Track,track_id)
    if not track or track.owner_id!=user.id or not track.cover_name: raise HTTPException(404)
    path=(MEDIA_DIR/track.cover_name).resolve()
    if MEDIA_DIR.resolve() not in path.parents or not path.is_file(): raise HTTPException(404)
    return FileResponse(path)

@app.get("/media/{track_id}")
def media(track_id: int,request: Request,db: Session=Depends(get_db)):
    user=require_user(request,db); track=db.get(Track,track_id)
    if not track or track.owner_id!=user.id or not track.file_name: raise HTTPException(404)
    path=(MEDIA_DIR/track.file_name).resolve()
    if MEDIA_DIR.resolve() not in path.parents or not path.is_file(): raise HTTPException(404)
    db.add(TrackEvent(owner_id=user.id,track_id=track.id,event_type="play")); db.commit()
    return FileResponse(path,media_type=track.mime_type or "application/octet-stream",filename=track.title+path.suffix,content_disposition_type="inline")

@app.get("/tracks/{track_id}/download")
def download_track(track_id: int,request: Request,db: Session=Depends(get_db)):
    user=require_user(request,db); track=db.get(Track,track_id)
    if not track or track.owner_id!=user.id or not track.file_name: raise HTTPException(404)
    path=(MEDIA_DIR/track.file_name).resolve()
    if MEDIA_DIR.resolve() not in path.parents or not path.is_file(): raise HTTPException(404)
    db.add(TrackEvent(owner_id=user.id,track_id=track.id,event_type="download")); db.commit()
    return FileResponse(path,media_type=track.mime_type or "application/octet-stream",filename=track.title+path.suffix)

@app.post("/tracks/{track_id}/delete")
def delete_track(track_id: int,request: Request,db: Session=Depends(get_db)):
    user=require_user(request,db); track=db.get(Track,track_id)
    if not track or track.owner_id!=user.id: raise HTTPException(404)
    for name in (track.file_name,track.cover_name):
        if name: (MEDIA_DIR/name).unlink(missing_ok=True)
    db.delete(track); db.commit(); return RedirectResponse("/",303)

@app.get("/health")
def health(): return {"status":"ok"}
