"""Reste von Downloads: Titelbilder, Rohdateien und Zwischendateien von yt-dlp.

Zwei Wege:
- Tracker: merkt sich je Download, was yt-dlp nebenbei anlegt, und raeumt genau
  das danach weg (auch nach Abbruch oder Fehler).
- scan/apply: sucht auf Knopfdruck alte Reste im Download-Ordner. Gezeigt wird
  vorher alles, geloescht nur, was dabei gefunden und ausgewaehlt wurde.
"""
import asyncio
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from . import core, library

IMG_EXTS = (".jpg", ".jpeg", ".png", ".webp")
_UNFINISHED_RE = re.compile(r"\.(?:part|ytdl)$|\.part-Frag\d+(?:\.part)?$", re.IGNORECASE)
# Bilder, die jemand absichtlich in einen Musikordner legt
_FOLDER_ART = {"cover", "folder", "front", "back", "album", "albumart", "albumartsmall", "artwork"}
_SKIP_DIRS = {"playlists", "pioneer", "_serato_", "system volume information", "$recycle.bin", "synthimix-daten"}


def is_unfinished(path: str) -> bool:
    """Abgebrochener Download oder Zwischendatei. Ein ".meta" zaehlt nur, wenn
    es wirklich die Metadaten-Datei von ffmpeg ist."""
    name = os.path.basename(path)
    if core.is_temp_audio(name) or _UNFINISHED_RE.search(name):
        return True
    if name.lower().endswith(".meta"):
        try:
            with open(path, "rb") as f:
                return f.read(11) == b";FFMETADATA"
        except OSError:
            return False
    return False


# ── Titelbild im Titel ───────────────────────────────────────────────────────
def cover_bytes(path: str) -> tuple[bytes, str] | None:
    """Eingebettetes Titelbild (Daten, Bildart) ohne ffmpeg, None = keins."""
    import mutagen
    try:
        f = mutagen.File(path)
        if f is None:
            return None
        if getattr(f, "pictures", None):
            return f.pictures[0].data, f.pictures[0].mime or "image/jpeg"
        tags = f.tags
        if tags is None:
            return None
        if hasattr(tags, "getall"):
            pics = tags.getall("APIC")
            return (pics[0].data, pics[0].mime or "image/jpeg") if pics else None
        if "covr" in tags and tags["covr"]:
            c = tags["covr"][0]
            return bytes(c), "image/png" if getattr(c, "imageformat", 13) == 14 else "image/jpeg"
        if "metadata_block_picture" in tags:
            import base64
            from mutagen.flac import Picture
            pic = Picture(base64.b64decode(tags["metadata_block_picture"][0]))
            return pic.data, pic.mime or "image/jpeg"
    except Exception:
        pass
    return None


def embed_cover(path: str, image: str) -> bool:
    """Bild als Titelbild in den Titel schreiben, alle anderen Tags bleiben.
    Anders als yt-dlp auch bei WAV. True nur, wenn es danach wirklich drin ist."""
    import mutagen
    from io import BytesIO
    from PIL import Image
    ext = Path(path).suffix.lower()
    try:
        with Image.open(image) as im:
            buf = BytesIO()
            im.convert("RGB").save(buf, "JPEG", quality=92)
            size = im.size
        data = buf.getvalue()
        if ext == ".mp3":
            from mutagen.id3 import APIC, ID3, ID3NoHeaderError
            try:
                tags = ID3(path)
            except ID3NoHeaderError:
                tags = ID3()
            tags.add(APIC(encoding=0, mime="image/jpeg", type=3, desc="Cover", data=data))
            v = tags.version[1] if tags.version and tags.version[1] in (3, 4) else 3
            tags.save(path, v2_version=v)
        else:
            f = mutagen.File(path)
            if f is None:
                return False
            if f.tags is None:
                f.add_tags()
            if ext in (".wav", ".aif", ".aiff"):
                from mutagen.id3 import APIC
                f.tags.add(APIC(encoding=0, mime="image/jpeg", type=3, desc="Cover", data=data))
            elif ext in (".m4a", ".mp4"):
                from mutagen.mp4 import MP4Cover
                f.tags["covr"] = [MP4Cover(data, imageformat=MP4Cover.FORMAT_JPEG)]
            elif ext in (".flac", ".opus", ".ogg"):
                import base64
                from mutagen.flac import Picture
                pic = Picture()
                pic.type, pic.mime, pic.data = 3, "image/jpeg", data
                pic.width, pic.height, pic.depth = size[0], size[1], 24
                if ext == ".flac":
                    f.add_picture(pic)
                else:
                    f.tags["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]
            else:
                return False
            f.save()
        return cover_bytes(path) is not None
    except Exception as e:
        print(f"[reste] Titelbild {Path(path).name}: {e}", flush=True)
        return False


# ── Aufraeumen nach jedem Download ───────────────────────────────────────────
class Tracker:
    """Liest die Ausgabe eines yt-dlp-Laufs mit. clean() entfernt danach genau
    die Zwischendateien dieses Laufs; vorhandene Dateien bleiben unberuehrt."""

    def __init__(self, audio_fmt: str, root: str):
        self.ext = "." + audio_fmt
        self.root = os.path.normcase(os.path.abspath(root))
        self.raw: set[str] = set()       # heruntergeladene Rohdateien
        self.img: set[str] = set()       # heruntergeladene Titelbilder
        self.songs: set[str] = set()     # in diesem Lauf entstandene Titel

    def line(self, line: str):
        m = re.search(r"\[info\] Writing .*?thumbnail .*? to: (.+)$", line)
        if m:
            self.img.add(m.group(1).strip())
        elif "[ExtractAudio] Destination:" in line:
            self.songs.add(line.split("Destination:", 1)[1].strip())
        elif "[download] Destination:" in line:
            p = line.split("Destination:", 1)[1].strip()
            # Schon im Zielformat (z. B. m4a): das ist der Titel selbst
            (self.songs if p.lower().endswith(self.ext) else self.raw).add(p)

    def _inside(self, p: str) -> bool:
        return os.path.normcase(os.path.abspath(p)).startswith(self.root.rstrip("\\/") + os.sep)

    def clean(self) -> list[str]:
        """Aufraeumen; liefert, was noch gesperrt ist (ffmpeg laeuft nach)."""
        weg: list[str] = []
        for p in self.img:
            stem = os.path.splitext(p)[0]
            bild = next((x for x in (stem + ".jpg", p) if os.path.exists(x)), None)
            song = stem + self.ext
            # Cover nicht verlieren: fehlt es im Titel (WAV, Schritt gescheitert), erst einbetten
            if bild and song in self.songs and os.path.exists(song) and cover_bytes(song) is None:
                if not embed_cover(song, bild):
                    continue                       # lieber das Bild liegen lassen
            weg += [p, stem + ".jpg"]
        for p in self.raw | self.songs:
            stem, ext = os.path.splitext(p)
            if p in self.raw:
                weg.append(p)
            weg += [p + ".part", p + ".ytdl", stem + ".meta", f"{stem}.temp{ext}", f"{stem}.temp{self.ext}"]
            try:
                base = os.path.basename(p) + ".part-Frag"
                weg += [e.path for e in os.scandir(os.path.dirname(p)) if e.name.startswith(base)]
            except OSError:
                pass
        rest = []
        for p in dict.fromkeys(weg):
            if p in self.songs or not self._inside(p) or not os.path.isfile(p):
                continue
            if p.lower().endswith(".meta") and not is_unfinished(p):
                continue
            try:
                os.remove(p)
            except OSError:
                rest.append(p)
        return rest

    async def finish(self):
        """clean() nebenher; Gesperrtes nach einem Abbruch noch einmal versuchen."""
        loop = asyncio.get_running_loop()
        try:
            if await loop.run_in_executor(None, self.clean):
                core.spawn(self._again())
        except Exception as e:
            print(f"[reste] {e}", flush=True)

    async def _again(self):
        await asyncio.sleep(2)
        await asyncio.get_running_loop().run_in_executor(None, self.clean)


# ── Nach einem Absturz ───────────────────────────────────────────────────────
STAGED = ".synthimix-neu"                # fertige neue Fassung kurz vor dem Austausch
_OWN_TEMP_RE = re.compile(r"\.(?:__tmp|norm_tmp)\.[a-z0-9]{2,5}$", re.IGNORECASE)


def _alt(p, age: float) -> bool:
    try:
        return time.time() - os.path.getmtime(p) >= age
    except OSError:
        return False


def sweep_after_crash(folders: list[str]) -> dict:
    """Stromausfall oder Absturz mitten im Schreiben: was SynthiMIX selbst
    angelegt hat, wegraeumen. War der Titel schon im Papierkorb und die neue
    Fassung noch nicht umbenannt, bekommt sie ihren Namen."""
    weg = 0
    base, temp = Path(core.BASE_DIR), Path(tempfile.gettempdir())
    eigene = [(p, 3600) for p in (base / "tools").glob("*.part")]
    eigene += [(p, 3600) for p in base.glob("*.tmp") if p.with_suffix(".json").exists()]
    eigene += [(p, 86400) for m in ("synthimix-ersatz-*", "synthimix-dl-*.txt") for p in temp.glob(m)]
    for p, age in eigene:
        if _alt(p, age):
            try:
                shutil.rmtree(p) if p.is_dir() else p.unlink()
                weg += 1
            except OSError:
                pass
    trash, gerettet, seen = [], 0, set()
    for folder in folders:
        for root, _, files in os.walk(folder):
            for f in files:
                p = os.path.join(root, f)
                if not (f.endswith(STAGED) or _OWN_TEMP_RE.search(f)) or p in seen or not _alt(p, 3600):
                    continue
                seen.add(p)
                ziel = p[:-len(STAGED)]
                if f.endswith(STAGED) and not os.path.exists(ziel):
                    try:
                        os.replace(p, ziel)
                        gerettet += 1
                    except OSError:
                        pass
                else:
                    trash.append(p)
    left = library._move_many_to_trash(trash, True) if trash else []
    return {"weg": weg + len(trash) - len(left), "gerettet": gerettet}


# ── Alte Reste suchen und aufraeumen ─────────────────────────────────────────
GROUPS = ("unfinished", "covers", "covers_embed", "raw", "images", "raw_single")
_found: dict[str, list[dict]] = {}       # letztes Suchergebnis; nur daraus wird geloescht
_min_age = 600                           # gerade Entstehendes nicht anfassen (s)


def has_recycle_bin(folder: str) -> bool:
    """Nur feste Laufwerke haben einen Papierkorb — auf USB-Sticks und
    Netzlaufwerken loescht Windows endgueltig."""
    if sys.platform != "win32":
        return False
    import ctypes
    drive = os.path.splitdrive(os.path.abspath(folder))[0]
    return ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == 3


def scan(folder: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {g: [] for g in GROUPS}
    now = time.time()
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d.lower() not in _SKIP_DIRS and not d.startswith(".")]
        songs = {os.path.splitext(f)[0].lower(): f for f in files if library._is_audio_file(f)}
        for f in files:
            path = os.path.join(root, f)
            stem, ext = os.path.splitext(f)
            ext = ext.lower()
            try:
                st = os.stat(path)
            except OSError:
                continue
            if now - max(st.st_mtime, st.st_ctime) < _min_age:
                continue
            song = songs.get(stem.lower())
            item = {"path": path, "name": os.path.relpath(path, folder), "size": st.st_size}
            if is_unfinished(path):
                out["unfinished"].append(item)
            elif ext in IMG_EXTS and stem.lower() not in _FOLDER_ART:
                if song:
                    item["song"] = os.path.join(root, song)
                    out["covers" if cover_bytes(item["song"]) else "covers_embed"].append(item)
                elif songs:                        # nur in Ordnern mit Musik, nie Urlaubsfotos
                    out["images"].append(item)
            elif ext == ".webm":                  # .mp4/.mkv koennen eigene Musikvideos sein
                if song:
                    out["raw"].append(item)
                elif songs:
                    out["raw_single"].append(item)
    return out


def apply(groups: list[str]) -> dict:
    """Ausgewaehlte Gruppen des letzten Suchergebnisses aufraeumen."""
    weg, embedded, kept = [], 0, 0
    for g in groups:
        for it in _found.get(g, []):
            if not os.path.isfile(it["path"]):
                continue
            if g == "covers_embed":
                # Inzwischen ein Cover drin? Dann nicht ueberschreiben
                if cover_bytes(it["song"]) is None:
                    if not embed_cover(it["song"], it["path"]):
                        kept += 1
                        continue
                    embedded += 1
            weg.append(it["path"])
    left = library._move_many_to_trash(weg) if weg else []
    return {"removed": len(weg) - len(left), "embedded": embedded, "kept": kept + len(left)}


async def send_scan(ws):
    from . import download
    from .core import _state
    global _found
    folder = _state.get("download_dir") or str(core.BASE_DIR / "Downloads")
    msg: dict = {"type": "leftovers", "step": "found", "folder": folder}
    if download._dl_procs:
        msg.update(step="error", error="Gerade läuft ein Download. Bitte warten, bis er fertig ist.")
    elif not os.path.isdir(folder):
        msg.update(step="error", error=f"Der Download-Ordner {folder} ist gerade nicht erreichbar.")
    else:
        _found = await asyncio.get_running_loop().run_in_executor(None, scan, folder)
        msg["recycle_bin"] = has_recycle_bin(folder)
        msg["groups"] = [{"id": g, "count": len(v), "bytes": sum(i["size"] for i in v),
                          "names": [i["name"] for i in v[:200]]} for g, v in _found.items() if v]
    try:
        await ws.send_text(json.dumps(msg))
    except Exception:
        pass


async def send_apply(ws, groups):
    from . import download
    global _found
    msg: dict = {"type": "leftovers", "step": "done"}
    if download._dl_procs:
        msg.update(step="error", error="Gerade läuft ein Download. Bitte warten, bis er fertig ist.")
    else:
        ids = [g for g in groups if g in GROUPS] if isinstance(groups, list) else []
        msg.update(await asyncio.get_running_loop().run_in_executor(None, apply, ids))
        _found = {}
    try:
        await ws.send_text(json.dumps(msg))
    except Exception:
        pass
