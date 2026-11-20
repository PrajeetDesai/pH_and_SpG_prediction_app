"""
Files added to the AI chat -> content blocks Claude can read.

What Claude reads directly (Anthropic docs, checked 2026-11-18): images (JPEG, PNG, GIF, WebP; <= 10 MB base64,
<= 8000 x 8000 px), PDF documents, and text. Everything else is turned into one of those here, on this server:

* images in other formats (BMP, TIFF, ...) or too large  -> re-encoded / scaled down (Pillow)
* Word .docx, PowerPoint .pptx                            -> their text (read straight from the Office XML)
* Excel .xlsx/.xlsm/.xls, CSV, JSON, code, logs, ...      -> text (every sheet as CSV)
* ZIP                                                     -> the files inside, each handled as above
* audio (mp3, wav, m4a, ...)                              -> a transcript with time stamps (faster-whisper, runs locally)
* video (mp4, mov, ...)                                   -> still frames at even intervals + a transcript of the sound

Nothing is cut silently: when a file is larger than what is sent, the block itself says so and so does the note shown
to the person. A file that cannot be read gives a plain reason instead of a guess.
"""
from __future__ import annotations
import base64, csv, io, os, pathlib, re, tempfile, threading, zipfile
import xml.etree.ElementTree as ET

MAX_TEXT_CHARS = 400_000          # per file (about 100 000 tokens)
MAX_IMAGE_B64 = 9_500_000         # just under the 10 MB per-image limit
MAX_IMAGE_EDGE = 2000             # larger images are scaled down (Claude scales big images down anyway)
MAX_PDF_BYTES = 40 * 1024 * 1024
MAX_ZIP_FILES = 40
MAX_MEDIA_MINUTES = 45
VIDEO_FRAMES = 12

IMAGE_EXT = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp"}
OTHER_IMAGE_EXT = {".bmp", ".tif", ".tiff", ".ico", ".jfif", ".heic", ".heif", ".avif"}
TEXT_EXT = {".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".html", ".htm", ".log", ".py", ".js", ".ts", ".css", ".sql",
            ".yaml", ".yml", ".ini", ".cfg", ".conf", ".bat", ".ps1", ".sh", ".rtf", ".svg", ".tex", ".srt", ".vtt", ".ipynb"}
EXCEL_EXT = {".xlsx", ".xlsm", ".xls"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".flac", ".wma", ".amr", ".aiff", ".aif"}
VIDEO_EXT = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".wmv", ".m4v", ".mpg", ".mpeg", ".3gp", ".flv"}
OLD_OFFICE = {".doc": "Word 97-2003 (.doc)", ".ppt": "PowerPoint 97-2003 (.ppt)"}

_whisper = None
_whisper_lock = threading.Lock()
WHISPER_MODEL = os.environ.get("CDC_WHISPER_MODEL", "small")


class FileError(Exception):
    """A reason the person can read: why this file could not be used."""


def human_size(n: int) -> str:
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(1, round(n / 1024))} KB"


def _text_block(name: str, kind: str, text: str, extra: str = "") -> tuple[dict, str]:
    """A text block that says what the file is; cut only above MAX_TEXT_CHARS, and then it says so."""
    total = len(text)
    note = ""
    if total > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS]
        note = f"only the first {MAX_TEXT_CHARS:,} of {total:,} characters were sent (the file is too long)"
    head = f'<attached_file name="{name}" kind="{kind}"{" " + extra if extra else ""}>'
    tail = f"\n[NOTE: this file was cut: {note}. Say so if the answer may depend on the rest.]" if note else ""
    return {"type": "text", "text": f"{head}\n{text}{tail}\n</attached_file>"}, note


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _looks_text(data: bytes) -> bool:
    sample = data[:4096]
    if not sample or b"\0" in sample:
        return False
    bad = sum(1 for c in sample if c < 9 or 13 < c < 32)
    return bad / len(sample) < 0.02


# ---------------------------------------------------------------------------------------------- images
def _image_blocks(name: str, data: bytes, mime: str | None) -> tuple[list, str]:
    from PIL import Image, ImageOps
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        raise FileError("this image could not be opened (the file may be damaged, or the format, e.g. HEIC, is not supported here; save it as JPG or PNG)")
    w, h = im.size
    b64 = base64.standard_b64encode(data).decode() if mime else ""
    note = ""
    if not mime or len(b64) > MAX_IMAGE_B64 or max(w, h) > 8000 or getattr(im, "n_frames", 1) > 1:
        im = ImageOps.exif_transpose(im)
        if max(im.size) > MAX_IMAGE_EDGE:
            im.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE))
            note = f"scaled down from {w} x {h} px"
        out = io.BytesIO()
        if im.mode in ("RGBA", "LA", "P") and not (mime == "image/jpeg"):
            im.convert("RGBA").save(out, "PNG", optimize=True); mime = "image/png"
        else:
            im.convert("RGB").save(out, "JPEG", quality=88); mime = "image/jpeg"
        b64 = base64.standard_b64encode(out.getvalue()).decode()
        if getattr(Image.open(io.BytesIO(data)), "n_frames", 1) > 1:
            note = (note + "; " if note else "") + "only the first frame of the animation"
    label = {"type": "text", "text": f'<attached_file name="{name}" kind="image" size_px="{w}x{h}"/> (the image follows)'}
    return [label, {"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}}], note


# ---------------------------------------------------------------------------------------------- office files
def _xml_text(xml: bytes, para_tag: str, text_tag: str) -> list[str]:
    root = ET.fromstring(xml)
    out = []
    for p in root.iter(para_tag):
        t = "".join(x.text or "" for x in p.iter(text_tag))
        if t.strip():
            out.append(t)
    return out


def _docx_text(data: bytes) -> str:
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parts = ["word/document.xml"] + sorted(n for n in z.namelist() if re.match(r"word/(header|footer|footnotes|endnotes)\d*\.xml$", n))
        out = []
        for part in parts:
            if part not in z.namelist():
                continue
            root = ET.fromstring(z.read(part))
            body = root.find(f"{W}body") if part == "word/document.xml" else root
            for el in (body if body is not None else root):
                if el.tag == f"{W}tbl":
                    for tr in el.iter(f"{W}tr"):
                        cells = [" ".join("".join(t.text or "" for t in p.iter(f"{W}t")) for p in tc.iter(f"{W}p")).strip() for tc in tr.iter(f"{W}tc")]
                        out.append(" | ".join(cells))
                    out.append("")
                else:
                    t = "".join(x.text or "" for x in el.iter(f"{W}t"))
                    if t.strip():
                        out.append(t)
        return "\n".join(out)


def _pptx_text(data: bytes) -> str:
    A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        slides = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)), key=lambda n: int(re.findall(r"\d+", n)[-1]))
        out = []
        for i, s in enumerate(slides, 1):
            lines = _xml_text(z.read(s), f"{A}p", f"{A}t")
            notes = f"ppt/notesSlides/notesSlide{re.findall(r'\d+', s)[-1]}.xml"
            note_lines = _xml_text(z.read(notes), f"{A}p", f"{A}t") if notes in z.namelist() else []
            out.append(f"--- Slide {i} ---\n" + "\n".join(lines) + (("\n[Speaker notes] " + " ".join(note_lines)) if note_lines else ""))
        return "\n\n".join(out)


def _excel_text(data: bytes, ext: str) -> tuple[str, str]:
    import pandas as pd
    try:
        sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, header=None, dtype=str, engine=None if ext != ".xls" else "xlrd")
    except ImportError:
        raise FileError("old Excel .xls files need the 'xlrd' package on the server; save the file as .xlsx or CSV")
    out = []
    for nm, df in sheets.items():
        df = df.dropna(how="all").dropna(axis=1, how="all")
        buf = io.StringIO(); df.to_csv(buf, index=False, header=False)
        out.append(f"--- Sheet: {nm} ({len(df)} rows x {df.shape[1]} columns) ---\n{buf.getvalue()}")
    return "\n".join(out), f"{len(sheets)} sheet{'s' if len(sheets) != 1 else ''}"


# ---------------------------------------------------------------------------------------------- audio / video
def whisper_ready() -> bool:
    try:
        import faster_whisper  # noqa: F401
        return True
    except ImportError:
        return False


def _model(root: pathlib.Path):
    global _whisper
    if _whisper is None:
        from faster_whisper import WhisperModel
        _whisper = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8", download_root=str(root / "data" / "speech_model"))
    return _whisper


def _stamp(s: float) -> str:
    s = int(s); return f"{s // 3600:d}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"


def _pcm16k(path: str):
    """The sound as 16 kHz mono float32 samples (decoded here with PyAV, so faster-whisper's own decoder is not needed)."""
    import av, numpy as np
    chunks = []
    with av.open(path) as c:
        st = c.streams.audio[0]
        rs = av.AudioResampler(format="flt", layout="mono", rate=16000)
        for fr in c.decode(st):
            for o in rs.resample(fr):
                chunks.append(o.to_ndarray().reshape(-1))
        for o in rs.resample(None):
            chunks.append(o.to_ndarray().reshape(-1))
    return np.concatenate(chunks).astype("float32") if chunks else np.zeros(0, dtype="float32")


def _transcribe(path: str, root: pathlib.Path) -> tuple[str, str, float]:
    """Speech -> text with time stamps, on this computer. Returns (text, language, duration_s)."""
    if not whisper_ready():
        raise FileError("the speech-to-text part (faster-whisper) is not installed on the server")
    audio = _pcm16k(path)
    if not len(audio):
        return "", "?", 0.0
    with _whisper_lock:
        segs, info = _model(root).transcribe(audio, vad_filter=True, beam_size=5)
        lines = [f"[{_stamp(s.start)}] {s.text.strip()}" for s in segs if s.text.strip()]
    return "\n".join(lines), info.language, float(info.duration or 0)


def _media_duration(path: str) -> tuple[float, bool, bool]:
    import av
    with av.open(path) as c:
        dur = float(c.duration / 1_000_000) if c.duration else 0.0
        return dur, bool(c.streams.video), bool(c.streams.audio)


def _video_frames(path: str, duration: float) -> list[tuple[float, str]]:
    import av
    from PIL import Image
    n = VIDEO_FRAMES if duration >= 24 else max(1, int(duration // 2) or 1)
    times = [duration * (i + 0.5) / n for i in range(n)] if duration else [0.0]
    out = []
    with av.open(path) as c:
        vs = c.streams.video[0]
        tb = float(vs.time_base) if vs.time_base else 1 / 1_000_000
        for t in times:
            try:
                c.seek(int(t / tb), stream=vs, any_frame=False, backward=True)
                for fr in c.decode(vs):
                    ft = float(fr.pts * tb) if fr.pts is not None else t
                    if ft + 0.05 >= t or fr.key_frame:
                        im: Image.Image = fr.to_image()
                        im.thumbnail((1280, 1280))
                        b = io.BytesIO(); im.convert("RGB").save(b, "JPEG", quality=80)
                        out.append((ft, base64.standard_b64encode(b.getvalue()).decode()))
                        break
            except Exception:   # noqa - a frame that does not decode is skipped, the others still count
                continue
    return out


def _media_blocks(name: str, data: bytes, ext: str, root: pathlib.Path) -> tuple[list, str]:
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "media" + ext)
        with open(path, "wb") as f:
            f.write(data)
        try:
            duration, has_video, has_audio = _media_duration(path)
        except Exception:
            raise FileError("this audio / video file could not be opened (damaged, or a format the server cannot decode)")
        if duration > MAX_MEDIA_MINUTES * 60:
            raise FileError(f"it is {_stamp(duration)} long; up to {MAX_MEDIA_MINUTES} minutes can be read")
        blocks, notes = [], []
        if has_video and ext in VIDEO_EXT:
            frames = _video_frames(path, duration)
            blocks.append({"type": "text", "text": f'<attached_file name="{name}" kind="video" duration="{_stamp(duration)}">\n'
                           f"The video itself cannot be watched; below are {len(frames)} still frames taken at even intervals"
                           f"{' and a transcript of its sound' if has_audio else ' (the video has no sound track)'}. "
                           "Anything between the frames is not visible - say so when it matters.</attached_file>"})
            for t, b64 in frames:
                blocks.append({"type": "text", "text": f"[frame at {_stamp(t)}]"})
                blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}})
            notes.append(f"{len(frames)} frames")
        if has_audio:
            try:
                text, lang, _ = _transcribe(path, root)
            except FileError as ex:
                if not blocks:
                    raise
                text, lang = f"(the sound could not be turned into text: {ex})", "?"
            b, cut = _text_block(name, "transcript of the sound", text or "(no speech was found in the sound)",
                                 f'language="{lang}" duration="{_stamp(duration)}" note="made by speech recognition on the server - names and numbers can be misheard"')
            blocks.append(b)
            notes.append("transcript of the sound" + (f" ({cut})" if cut else ""))
        if not blocks:
            raise FileError("no picture and no sound was found in this file")
        return blocks, " + ".join(notes) + f" · {_stamp(duration)}"


# ---------------------------------------------------------------------------------------------- one file
def convert(name: str, data: bytes, root: pathlib.Path, depth: int = 0) -> dict:
    """-> {kind, blocks, note}. Raises FileError with a reason the person can read."""
    ext = pathlib.Path(name).suffix.lower()
    if not data:
        raise FileError("the file is empty")
    if ext in IMAGE_EXT or ext in OTHER_IMAGE_EXT:
        blocks, note = _image_blocks(name, data, IMAGE_EXT.get(ext))
        return {"kind": "image", "blocks": blocks, "note": note}
    if ext == ".pdf" or data[:5] == b"%PDF-":
        if len(data) > MAX_PDF_BYTES:
            raise FileError(f"the PDF is {human_size(len(data))}; up to {human_size(MAX_PDF_BYTES)} can be read")
        pages = len(re.findall(rb"/Type\s*/Page[^s]", data))
        return {"kind": "pdf", "note": f"{pages} page{'s' if pages != 1 else ''}" if pages else "",
                "blocks": [{"type": "text", "text": f'<attached_file name="{name}" kind="PDF"/> (the document follows)'},
                           {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": base64.standard_b64encode(data).decode()},
                            "title": name}]}
    if ext in OLD_OFFICE:
        raise FileError(f"{OLD_OFFICE[ext]} files cannot be read here; save it as {'.docx' if ext == '.doc' else '.pptx'} or PDF and add it again")
    if ext == ".docx":
        try:
            b, cut = _text_block(name, "Word document", _docx_text(data))
        except (zipfile.BadZipFile, ET.ParseError, KeyError):
            raise FileError("this Word file could not be read (damaged or password-protected)")
        return {"kind": "word", "blocks": [b], "note": cut}
    if ext == ".pptx":
        try:
            txt = _pptx_text(data)
        except (zipfile.BadZipFile, ET.ParseError, KeyError):
            raise FileError("this PowerPoint file could not be read (damaged or password-protected)")
        b, cut = _text_block(name, "PowerPoint (text of the slides; pictures and charts inside it are not included)", txt)
        return {"kind": "powerpoint", "blocks": [b], "note": "text of the slides" + (f"; {cut}" if cut else "")}
    if ext in EXCEL_EXT:
        try:
            txt, what = _excel_text(data, ext)
        except FileError:
            raise
        except Exception:
            raise FileError("this Excel file could not be read (damaged or password-protected)")
        b, cut = _text_block(name, "Excel workbook (every sheet as CSV)", txt)
        return {"kind": "excel", "blocks": [b], "note": what + (f"; {cut}" if cut else "")}
    if ext in AUDIO_EXT or ext in VIDEO_EXT:
        blocks, note = _media_blocks(name, data, ext, root)
        return {"kind": "video" if ext in VIDEO_EXT else "audio", "blocks": blocks, "note": note}
    if ext == ".zip" or data[:4] == b"PK\x03\x04" and ext not in (".docx", ".pptx", ".xlsx", ".xlsm"):
        if depth:
            raise FileError("a ZIP inside a ZIP is not opened")
        return _zip(name, data, root)
    if ext in TEXT_EXT or _looks_text(data):
        b, cut = _text_block(name, "text", _decode(data))
        return {"kind": "text", "blocks": [b], "note": cut}
    raise FileError(f"files of type {ext or '(no extension)'} cannot be read (not a document, picture, sound or video file)")


def _zip(name: str, data: bytes, root: pathlib.Path) -> dict:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise FileError("this ZIP file is damaged")
    entries = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX/")]
    blocks = [{"type": "text", "text": f'<attached_file name="{name}" kind="ZIP" files="{len(entries)}">Contents: ' +
               ", ".join(f"{i.filename} ({human_size(i.file_size)})" for i in entries[:200]) + ("" if len(entries) <= 200 else f" ... and {len(entries) - 200} more") + "</attached_file>"}]
    skipped, used = [], 0
    for i in entries:
        if used >= MAX_ZIP_FILES:
            skipped.append(f"{i.filename} (more than {MAX_ZIP_FILES} files)"); continue
        if i.file_size > 200 * 1024 * 1024:
            skipped.append(f"{i.filename} (too large)"); continue
        try:
            r = convert(f"{name}/{i.filename}", z.read(i), root, depth=1)
            blocks += r["blocks"]; used += 1
        except FileError as ex:
            skipped.append(f"{i.filename} ({ex})")
    if skipped:
        blocks.append({"type": "text", "text": f"[NOTE: these files inside {name} were not read: " + "; ".join(skipped[:60]) + "]"})
    return {"kind": "zip", "blocks": blocks, "note": f"{used} of {len(entries)} files read" + (f"; {len(skipped)} not read" if skipped else "")}
