"""Safe validation and metadata extraction for user-provided audio exports."""
from pathlib import Path
import io, wave
from mutagen import File as MutagenFile
from mutagen.id3 import APIC

MAX_COVER_BYTES = 8 * 1024 * 1024

def _inspect_audio(path: Path, ext: str) -> dict:
    ext = ext.lower()
    if ext == ".mp3":
        with path.open("rb") as f:
            head = f.read(3)
        if head != b"ID3" and not (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
            raise ValueError("Файл не похож на корректный MP3")
    elif ext == ".wav":
        try:
            with wave.open(str(path), "rb") as wav:
                if wav.getnchannels() < 1 or wav.getframerate() < 1 or wav.getnframes() < 1:
                    raise ValueError("Пустой WAV-файл")
                duration = wav.getnframes() / float(wav.getframerate())
        except (wave.Error, EOFError) as exc:
            raise ValueError("Повреждённый WAV-файл") from exc
    else:
        raise ValueError("Поддерживаются только MP3 и WAV")
    audio = MutagenFile(str(path), easy=True)
    if audio is None or not getattr(audio, "info", None):
        raise ValueError("Не удалось прочитать аудиофайл")
    tags = audio.tags or {}
    def first(*keys):
        for key in keys:
            value = tags.get(key)
            if value:
                return str(value[0] if isinstance(value, (list, tuple)) else value)[:500]
        return None
    cover = None
    if ext == ".mp3":
        raw = MutagenFile(str(path), easy=False)
        for frame in getattr(raw, "tags", {}).values() if getattr(raw, "tags", None) else []:
            if isinstance(frame, APIC) and frame.data and len(frame.data) <= MAX_COVER_BYTES:
                cover = frame.data
                break
    return {
        "duration": float(getattr(audio.info, "length", 0) or 0),
        "format": ext[1:],
        "title": first("title"),
        "artist": first("artist", "albumartist"),
        "cover": cover,
    }


def inspect_audio(path: Path, ext: str) -> dict:
    try:
        return _inspect_audio(path, ext)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Повреждённый или неподдерживаемый аудиофайл") from exc
