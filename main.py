import os, uuid, zipfile, asyncio, re, io, json, csv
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
from app.providers.suno import (
    validate_suno_url,
    public_link_title,
    fetch_public_metadata,
    fetch_public_cover,
    fetch_public_audio,
    download_audio_from_song_url,
    download_cover_from_song_url,
    download_lyrics_from_song_url,
)
from app.audio import inspect_audio

# Resolve static and templates paths relative to this file
_APP_DIR = Path(__file__).resolve().parent

APP_NAME = os.getenv("APP_NAME", "Suno Downloader")
MEDIA_DIR = Path(os.getenv("MEDIA_DIR", "/app/data/media"))
MEDIA_DIR.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD = int(os.getenv("MAX_UPLOAD_MB", "250")) * 1024 * 1024
ALLOWED_EXT = {".mp3", ".wav", ".m4a", ".flac", ".ogg"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}

app = FastAPI(title=APP_NAME)
app.mount("/static", StaticFiles(directory=str(_APP_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(_APP_DIR / "templates"))


# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------
from collections import defaultdict, deque
from time import monotonic

_RATE_BUCKETS = defaultdict(deque)
def enforce_rate_limit(request: Request, key: str, limit: int, window: int = 60):
    ip = request.client.host if request.client else "unknown"
    bucket = _RATE_BUCKETS[f"{key}:{ip}"]
    now = monotonic()
    while bucket and now - bucket[0] > window:
        bucket.popleft()
    if len(bucket) >= limit:
        raise HTTPException(429, "Слишком много запросов. Попробуйте позже.")
    bucket.append(now)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def current_user(request: Request, db: Session):
    user = db.query(User).order_by(User.id.asc()).first()
    if user is None:
        user = User(
            email="shared-library@local.invalid",
            password_hash="disabled-no-login",
            is_admin=False, is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    return user

def require_user(request: Request, db: Session):
    return current_user(request, db)


# ---------------------------------------------------------------------------
# Page / library
# ---------------------------------------------------------------------------
def page(request: Request, db, q: str = "", source_type: str = "", sort: str = "newest"):
    query = db.query(Track)
    if q:
        query = query.filter(
            or_(
                Track.title.ilike(f"%{q}%"),
                Track.artist.ilike(f"%{q}%"),
                Track.tags.ilike(f"%{q}%"),
            )
        )
    if source_type in {"upload", "suno_link"}:
        query = query.filter(Track.source_type == source_type)
    ordering = Track.title.asc() if sort == "title" else Track.created_at.asc() if sort == "oldest" else Track.created_at.desc()
    tracks = query.order_by(ordering).all()
    jobs = db.query(ImportJob).order_by(ImportJob.created_at.desc()).limit(5).all()
    return {
        "request": request,
        "user": None,
        "tracks": tracks,
        "q": q,
        "source_type": source_type,
        "sort": sort,
        "count": len(tracks),
        "jobs": jobs,
        "app_name": APP_NAME,
    }


@app.get("/", response_class=HTMLResponse)
def home(request: Request, q: str = "", source_type: str = "", sort: str = "newest", db: Session = Depends(get_db)):
    return templates.TemplateResponse("index.html", page(request, db, q, source_type, sort))


# ---------------------------------------------------------------------------
# Import public Suno link
# ---------------------------------------------------------------------------
@app.post("/import/link")
async def import_link(
    request: Request,
    url: str = Form(...),
    title: str | None = Form(None),
    artist: str | None = Form(None),
    cover: UploadFile | None = File(None),
    db: Session = Depends(get_db),
):
    enforce_rate_limit(request, "link-import", 20, 3600)
    user = current_user(request, db)
    try:
        safe_url = validate_suno_url(url)
    except ValueError as e:
        raise HTTPException(400, str(e))
    try:
        public_meta = await fetch_public_metadata(safe_url)
    except Exception:
        public_meta = {}
    cover_name, cover_backend = await _store_cover(cover, public_meta)
    chosen_title = title or public_meta.get("title") or public_link_title(safe_url)
    chosen_artist = artist or public_meta.get("artist")
    notes = "Публичная ссылка сохранена. Аудио загружается после нажатия 'Найти аудио'."
    if not public_meta.get("title") and not public_meta.get("image_url") and not public_meta.get("lyrics"):
        notes += " Публичные метаданные Suno анонимно не предоставлены; можно заполнить карточку вручную."
    db.add(Track(
        owner_id=user.id,
        title=str(chosen_title)[:300],
        artist=str(chosen_artist or "")[:200] or None,
        source_url=safe_url,
        cover_name=cover_name,
        cover_storage_backend=cover_backend,
        lyrics=public_meta.get("lyrics"),
        tags=(public_meta.get("description") or "")[:500] or None,
        source_type="suno_link",
        notes=notes,
    ))
    db.commit()
    return RedirectResponse("/", status_code=303)


async def _store_cover(upload: UploadFile | None, public_meta: dict) -> tuple:
    from PIL import Image
    from io import BytesIO
    if upload and upload.filename:
        raw = await upload.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            return None, "local"
        try:
            image = Image.open(BytesIO(raw))
            if image.format not in {"JPEG", "PNG", "WEBP"}:
                return None, "local"
            if image.width * image.height > 20_000_000:
                return None, "local"
            image.verify()
            image = Image.open(BytesIO(raw)).convert("RGB")
            key = f"covers/{uuid.uuid4().hex}.jpg"
            path = MEDIA_DIR / f"tmp-{uuid.uuid4().hex}.jpg"
            image.save(path, "JPEG", quality=90, optimize=True)
            return key, "local"
        except Exception:
            return None, "local"
    if public_meta.get("image_url"):
        try:
            raw_cover = await fetch_public_cover(public_meta["image_url"])
            if raw_cover:
                image = Image.open(BytesIO(raw_cover))
                if image.format in {"JPEG", "PNG", "WEBP"} and image.width * image.height <= 20_000_000:
                    image.verify()
                    image = Image.open(BytesIO(raw_cover)).convert("RGB")
                    key = f"covers/{uuid.uuid4().hex}.jpg"
                    path = MEDIA_DIR / f"tmp-{uuid.uuid4().hex}.jpg"
                    image.save(path, "JPEG", quality=90, optimize=True)
                    return key, "local"
        except Exception:
            pass
    return None, "local"


# ---------------------------------------------------------------------------
# Upload audio file
# ---------------------------------------------------------------------------
@app.post("/upload")
async def upload_files(request: Request, files: list[UploadFile] = File(...), db: Session = Depends(get_db)):
    enforce_rate_limit(request, "upload", 30, 3600)
    user = current_user(request, db)
    for upload in files:
        name = Path(upload.filename or "audio").name
        ext = Path(name).suffix.lower()
        if ext not in ALLOWED_EXT:
            raise HTTPException(400, f"Формат {ext or 'без расширения'} не поддерживается")
        stored = f"{uuid.uuid4().hex}{ext}"
        dest = MEDIA_DIR / stored
        size = 0
        try:
            with dest.open("wb") as out:
                while chunk := await upload.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_UPLOAD:
                        dest.unlink(missing_ok=True)
                        raise HTTPException(413, "Файл превышает лимит загрузки")
                    out.write(chunk)
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        meta = None
        if ext in {".mp3", ".wav"}:
            try:
                meta = inspect_audio(dest, ext)
            except ValueError as exc:
                dest.unlink(missing_ok=True)
                raise HTTPException(400, str(exc))
        mime = ("audio/mpeg" if ext == ".mp3" else "audio/wav") if ext in {".mp3", ".wav"} else (upload.content_type or __import__("mimetypes").guess_type(name)[0] or "application/octet-stream")
        storage_key = f"audio/{stored}"
        track_title = (meta.get("title") or Path(name).stem)[:300] or "Без названия"
        track_artist = meta.get("artist")
        track = Track(
            owner_id=user.id,
            title=track_title,
            artist=track_artist,
            file_name=storage_key,
            storage_backend="local",
            mime_type=mime,
            file_size=size,
            source_type="upload",
            audio_format=ext[1:],
            duration_seconds=meta.get("duration") if meta else None,
        )
        if meta and meta.get("cover"):
            ckey = f"covers/{uuid.uuid4().hex}.jpg"
            cpath = MEDIA_DIR / f"tmp-{uuid.uuid4().hex}.jpg"
            cpath.write_bytes(meta["cover"])
            track.cover_name = ckey
            track.cover_storage_backend = "local"
        db.add(track)
        db.commit()
    return RedirectResponse("/", status_code=303)


# ---------------------------------------------------------------------------
# Track routes
# ---------------------------------------------------------------------------
@app.get("/tracks/{track_id}")
def track_detail(track_id: int, db: Session = Depends(get_db)):
    track = db.get(Track, track_id)
    if not track:
        raise HTTPException(404, "Трек не найден")
    return {
        "id": track.id,
        "title": track.title,
        "artist": track.artist,
        "source_url": track.source_url,
        "source_type": track.source_type,
        "audio_available": bool(track.file_name),
        "status": "Аудио доступно" if track.file_name else "Только ссылка",
        "duration_seconds": track.duration_seconds,
        "audio_format": track.audio_format,
        "mime_type": track.mime_type,
        "file_size": track.file_size,
        "created_at": track.created_at.isoformat() if track.created_at else None,
        "cover_url": f"/covers/{track.id}" if track.cover_name else None,
        "audio_url": f"/media/{track.id}" if track.file_name else None,
        "download_url": f"/api/tracks/{track.id}/download" if track.file_name else None,
        "official_export_url": track.source_url if track.source_url else None,
        "official_export_page": f"/tracks/{track.id}/official-export" if track.source_url else None,
        "lyrics": track.lyrics,
        "tags": track.tags,
    }


@app.get("/tracks/{track_id}/download")
def download_track(track_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    track = db.get(Track, track_id)
    if not track or not track.file_name:
        raise HTTPException(404)
    db.add(TrackEvent(owner_id=user.id, track_id=track.id, event_type="download"))
    db.commit()
    path = Path(track.file_name)
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, media_type=track.mime_type or "application/octet-stream", filename=track.title + path.suffix)


@app.post("/tracks/{track_id}/audio")
async def attach_audio(track_id: int, request: Request, file: UploadFile = File(...), db: Session = Depends(get_db)):
    filename = Path(file.filename or "audio").name
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(400, "Разрешены только MP3 и WAV")
    tmp = MEDIA_DIR / f"tmp-{uuid.uuid4().hex}{ext}"
    size = 0
    try:
        with tmp.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise HTTPException(413, "Файл превышает лимит")
                    out.write(chunk)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    try:
        meta = inspect_audio(tmp, ext)
    except ValueError as exc:
        tmp.unlink(missing_ok=True)
        raise HTTPException(400, str(exc))
    user = current_user(request, db)
    track = db.get(Track, track_id)
    if not track:
        raise HTTPException(404, "Трек не найден")
    key = f"audio/{uuid.uuid4().hex}{ext}"
    mime = "audio/mpeg" if ext == ".mp3" else "audio/wav"
    with Path(key).open("wb") as f:
        while chunk := await file.read(1024 * 1024):
            f.write(chunk)
    track.file_name = key
    track.mime_type = mime
    track.file_size = size
    track.duration_seconds = meta.get("duration") if meta else None
    track.audio_format = meta.get("format") if meta else ext[1:]
    track.source_type = "suno_link" if track.source_url else "upload"
    track.title = (meta.get("title") or track.title)[:300]
    track.artist = (meta.get("artist") or track.artist or "")[:200] or None
    if meta.get("cover"):
        ckey = f"covers/{uuid.uuid4().hex}.jpg"
        cpath = MEDIA_DIR / f"tmp-{uuid.uuid4().hex}.jpg"
        cpath.write_bytes(meta["cover"])
        track.cover_name = ckey
    db.commit()
    return {
        "id": track.id,
        "title": track.title,
        "artist": track.artist,
        "duration_seconds": track.duration_seconds,
        "audio_format": track.audio_format,
    }


# ---------------------------------------------------------------------------
# API endpoints
# ---------------------------------------------------------------------------
@app.get("/api/suno/preview")
async def api_suno_preview(url: str, request: Request):
    enforce_rate_limit(request, "suno-preview", 30, 3600)
    try:
        safe_url = validate_suno_url(url)
        metadata = await fetch_public_metadata(safe_url)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception:
        raise HTTPException(502, "Не удалось получить публичные метаданные Suno.")
    return {
        "url": safe_url,
        "metadata_available": bool(metadata.get("title") or metadata.get("image_url") or metadata.get("lyrics")),
        "title": metadata.get("title"),
        "artist": metadata.get("artist"),
        "description": metadata.get("description"),
        "cover_url": metadata.get("image_url"),
        "lyrics": metadata.get("lyrics"),
        "resolved_url": metadata.get("resolved_url"),
        "audio_available": bool(metadata.get("audio_url")),
        "audio_note": "Найден публичный аудиоадрес; можно проверить загрузку." if metadata.get("audio_url") else "Suno не показал прямой публичный аудиофайл в HTML.",
    }


@app.post("/api/tracks/link")
async def api_track_link(payload: dict, request: Request, db: Session = Depends(get_db)):
    enforce_rate_limit(request, "api-link", 20, 3600)
    try:
        safe_url = validate_suno_url(str(payload.get("url", "")))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    try:
        meta = await fetch_public_metadata(safe_url)
    except Exception:
        meta = {}
    user = current_user(request, db)
    cover_name, cover_backend = None, "local"
    if meta.get("image_url"):
        try:
            raw = await fetch_public_cover(meta["image_url"])
            if raw:
                from io import BytesIO
                from PIL import Image
                image = Image.open(BytesIO(raw))
                if image.format in {"JPEG", "PNG", "WEBP"} and image.width * image.height <= 20_000_000:
                    image.verify()
                    image = Image.open(BytesIO(raw)).convert("RGB")
                    path = MEDIA_DIR / f"tmp-{uuid.uuid4().hex}.jpg"
                    image.save(path, "JPEG", quality=90, optimize=True)
                    cover_name = f"covers/{uuid.uuid4().hex}.jpg"
                    cover_backend = "local"
        except Exception:
            cover_name, cover_backend = None, "local"
    track = Track(
        owner_id=user.id,
        title=str(payload.get("title") or meta.get("title") or public_link_title(safe_url))[:300],
        artist=str(payload.get("artist") or meta.get("artist") or "")[:200] or None,
        source_url=safe_url,
        cover_name=cover_name,
        cover_storage_backend=cover_backend,
        lyrics=meta.get("lyrics"),
        tags=(meta.get("description") or "")[:500] or None,
        source_type="suno_link",
    )
    db.add(track)
    db.commit()
    db.refresh(track)
    return {
        "id": track.id,
        "title": track.title,
        "artist": track.artist,
        "source_url": track.source_url,
        "source_type": track.source_type,
        "audio_available": bool(track.file_name),
        "status": "Аудио доступно" if track.file_name else "Только ссылка",
        "duration_seconds": track.duration_seconds,
        "audio_format": track.audio_format,
        "mime_type": track.mime_type,
        "file_size": track.file_size,
        "cover_url": f"/covers/{track.id}" if track.cover_name else None,
        "audio_url": f"/media/{track.id}" if track.file_name else None,
        "download_url": f"/api/tracks/{track.id}/download" if track.file_name else None,
        "official_export_url": track.source_url if track.source_url else None,
        "official_export_page": f"/tracks/{track.id}/official-export" if track.source_url else None,
        "lyrics": track.lyrics,
        "tags": track.tags,
        "metadata_available": bool(meta.get("title") or meta.get("image_url") or meta.get("lyrics")),
    }


@app.post("/api/tracks/{track_id}/resolve-audio")
async def api_resolve_public_audio(track_id: int, request: Request, db: Session = Depends(get_db)):
    enforce_rate_limit(request, "public-audio-resolve", 5, 3600)
    track = db.get(Track, track_id)
    if not track or not track.source_url:
        raise HTTPException(404, "Ссылка Suno не найдена.")
    if track.file_name:
        return {"message": "Аудиофайл уже прикреплён."}
    try:
        meta = await fetch_public_metadata(track.source_url)
        audio_url = meta.get("audio_url")
        if not audio_url:
            raise ValueError("Suno не предоставляет прямой публичный аудиофайл для этой ссылки.")
        raw, ext, mime = await fetch_public_audio(audio_url)
        temp = MEDIA_DIR / f"tmp-{uuid.uuid4().hex}{ext}"
        temp.write_bytes(raw)
        key = f"audio/{uuid.uuid4().hex}{ext}"
        track.file_name = key
        track.storage_backend = "local"
        track.mime_type = mime
        track.file_size = len(raw)
        track.audio_format = ext.lstrip(".")
        if meta.get("title") and (not track.title or track.title in {"Трек Suno", "Плейлист Suno"}):
            track.title = meta["title"][:300]
        if meta.get("artist") and not track.artist:
            track.artist = meta["artist"][:200]
        if meta.get("lyrics") and not track.lyrics:
            track.lyrics = meta["lyrics"][:20000]
        track.notes = "Аудио получено по прямому публичному URL, обнаруженному в HTML страницы Suno без Cookie и обхода ограничений."
        db.commit()
        db.refresh(track)
        return {
            "id": track.id,
            "title": track.title,
            "artist": track.artist,
            "duration_seconds": track.duration_seconds,
            "audio_format": track.audio_format,
            "mime_type": track.mime_type,
            "file_size": track.file_size,
            "cover_url": f"/covers/{track.id}" if track.cover_name else None,
            "audio_url": f"/media/{track.id}" if track.file_name else None,
            "download_url": f"/api/tracks/{track.id}/download" if track.file_name else None,
            "message": "Публичный аудиофайл загружен.",
        }
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except Exception as exc:
        raise HTTPException(502, "Не удалось получить публичный аудиофайл.") from exc


@app.get("/api/tracks/{track_id}/asset-pack")
def api_asset_pack(track_id: int, db: Session = Depends(get_db)):
    track = db.get(Track, track_id)
    if not track:
        raise HTTPException(404, "Трек не найден")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as zf:
        metadata = {
            "id": track.id,
            "title": track.title,
            "artist": track.artist,
            "source_url": track.source_url,
            "audio_available": bool(track.file_name),
            "audio_format": track.audio_format,
            "mime_type": track.mime_type,
            "duration_seconds": track.duration_seconds,
            "lyrics_available": bool(track.lyrics),
            "cover_available": bool(track.cover_name),
            "created_at": track.created_at.isoformat() if track.created_at else None,
            "notes": track.notes,
        }
        zf.writestr("metadata.json", json.dumps(metadata, ensure_ascii=False, indent=2))
        csv_buffer = io.StringIO()
        writer = csv.DictWriter(csv_buffer, fieldnames=["id", "title", "artist", "source_url", "audio_format", "audio_available"])
        writer.writeheader()
        writer.writerow({"id": track.id, "title": track.title, "artist": track.artist or "", "source_url": track.source_url or "", "audio_format": track.audio_format or "", "audio_available": bool(track.file_name)})
        zf.writestr("tracks.csv", csv_buffer.getvalue())
        if track.file_name:
            try:
                audio_body = Path(track.file_name).read_bytes()
            except Exception:
                audio_body = b""
            zf.writestr(f"audio/{Path(track.file_name).name}", audio_body)
        if track.cover_name:
            try:
                cover_body = Path(track.cover_name).read_bytes()
            except Exception:
                cover_body = b""
            zf.writestr(f"cover/{Path(track.cover_name).name}", cover_body)
        if track.lyrics:
            zf.writestr("lyrics.txt", track.lyrics)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", track.title).strip("._")[:80] or f"track-{track.id}"
    return StreamingResponse(output, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{safe}-asset-pack.zip"'})


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------
@app.get("/health")
def health():
    return {"status": "ok"}