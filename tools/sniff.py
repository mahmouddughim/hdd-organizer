"""Tell the type of a file that has no extension from its first bytes (its signature).

Only the first 32 bytes are read; for ZIP-type files also the archive's list of names, to tell a
Word/Excel/PowerPoint file or an Android app from a plain .zip. The content itself is never read.
"""
import os
import zipfile

SIGNATURES = [
    (b"\xff\xd8\xff", ".jpg"),
    (b"\x89PNG", ".png"),
    (b"GIF8", ".gif"),
    (b"%PDF", ".pdf"),
    (b"ID3", ".mp3"),
    (b"\xff\xfb", ".mp3"),
    (b"OggS", ".ogg"),
    (b"fLaC", ".flac"),
    (b"\x1aE\xdf\xa3", ".mkv"),
    (b"Rar!", ".rar"),
    (b"7z\xbc\xaf", ".7z"),
    (b"8BPS", ".psd"),
]


def sniff_ext(path):
    """Extension such as '.jpg' for a file without one, or '' when the type is not recognised."""
    try:
        with open(path, "rb") as f:
            head = f.read(32)
    except OSError:
        return ""
    for sig, ext in SIGNATURES:
        if head.startswith(sig):
            return ext
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"heic", b"heix", b"mif1", b"msf1"):
            return ".heic"
        return ".mov" if brand == b"qt  " else ".mp4"
    if head.startswith(b"RIFF"):
        return {b"WEBP": ".webp", b"WAVE": ".wav", b"AVI ": ".avi"}.get(head[8:12], "")
    if head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
        except (zipfile.BadZipFile, OSError):
            return ".zip"
        if "AndroidManifest.xml" in names:
            return ".apk"
        for prefix, ext in (("word/", ".docx"), ("xl/", ".xlsx"), ("ppt/", ".pptx")):
            if any(n.startswith(prefix) for n in names):
                return ext
        return ".zip"
    return ""


def needs_sniff(name, size):
    return size > 0 and not os.path.splitext(name)[1]
