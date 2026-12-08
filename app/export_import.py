import csv, io, json, re
from pathlib import PurePosixPath
from app.providers.suno import validate_suno_url
AUDIO_EXT={".mp3",".wav",".m4a",".flac",".ogg"}
IMAGE_EXT={".jpg",".jpeg",".png",".webp"}
def norm(v): return re.sub(r"[^a-z0-9]+","",str(v or "").lower())
def flatten(data):
    if isinstance(data,list): return [x for x in data if isinstance(x,dict)]
    if not isinstance(data,dict): return []
    for key in ("songs","clips","tracks","items","data","library"):
        val=data.get(key)
        if isinstance(val,list): return [x for x in val if isinstance(x,dict)]
        if isinstance(val,dict):
            nested=flatten(val)
            if nested:return nested
    if any(k in data for k in ("title","name","clip_id","song_id","id")): return [data]
    out=[]
    for key,val in data.items():
        if isinstance(val,dict) and any(k in val for k in ("title","name","lyrics","metadata")):
            item=dict(val); item.setdefault("id",key); out.append(item)
    return out
def read_records(zf):
    records=[]
    for info in zf.infolist():
        if info.is_dir():continue
        ext=PurePosixPath(info.filename).suffix.lower()
        try:
            raw=zf.read(info).decode("utf-8-sig")
            if ext==".json": records.extend(flatten(json.loads(raw)))
            elif ext==".csv": records.extend(dict(r) for r in csv.DictReader(io.StringIO(raw)))
        except (UnicodeDecodeError,json.JSONDecodeError,csv.Error): pass
    return records
def indexes(records):
    ids={}; titles={}
    for rec in records:
        meta=rec.get("metadata") if isinstance(rec.get("metadata"),dict) else {}
        row=dict(meta); row.update({k:v for k,v in rec.items() if v not in (None,"")})
        for k in ("id","clip_id","song_id","audio_id"):
            if row.get(k): ids[norm(row[k])]=row
        if row.get("title") or row.get("name"): titles[norm(row.get("title") or row.get("name"))]=row
    return ids,titles
def match(filename,ids,titles):
    stem=PurePosixPath(filename).stem
    return ids.get(norm(stem)) or titles.get(norm(stem))
def mapped(row):
    if not row:return {}
    meta=row.get("metadata") if isinstance(row.get("metadata"),dict) else {}
    def get(*keys):
        for source in (row,meta):
            for k in keys:
                if source.get(k) not in (None,""):return source[k]
    tags=get("tags","style","style_prompt","styles")
    if isinstance(tags,list):tags=", ".join(map(str,tags))
    url=get("source_url","share_url","url")
    if url:
        try: url=validate_suno_url(str(url))
        except ValueError: url=None
    return {"title":str(get("title","name") or "")[:300] or None,"artist":str(get("artist","display_name","username") or "")[:200] or None,"lyrics":str(get("lyrics","prompt","lyric") or "")[:50000] or None,"tags":str(tags or "")[:500] or None,"source_url":str(url)[:2000] if url else None}
