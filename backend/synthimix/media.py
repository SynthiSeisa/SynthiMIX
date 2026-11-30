"""Audiodateien: Tags lesen, LUFS/BPM/Tonart messen, Waveform, Dateien normalisieren."""
import asyncio
import base64
import json
import math
import os
import re
import subprocess
import time
from fastapi import WebSocket
from pathlib import Path
from .core import _NO_WINDOW, _state
from . import beatgrid, core, keys, store

# ── track enrichment ──────────────────────────────────────────────────────────
def _extract_art_sync(path: str) -> str | None:
    # Direkt aus den Tags: ffmpeg braucht allein zum Starten fast eine halbe
    # Sekunde (gemessen 11/2026). Nur riesige Bilder laufen weiter ueber ffmpeg.
    from . import leftovers
    hit = leftovers.cover_bytes(path)
    if hit and 200 < len(hit[0]) < 1_500_000:
        return f"data:{hit[1]};base64," + base64.b64encode(hit[0]).decode()
    try:
        proc = subprocess.run(
            [core.FFMPEG, "-nostdin", "-i", path, "-an",
             "-vframes", "1", "-f", "image2", "-vcodec", "mjpeg", "-"],
            capture_output=True, timeout=10, creationflags=_NO_WINDOW)
        if proc.returncode == 0 and len(proc.stdout) > 200:
            return "data:image/jpeg;base64," + base64.b64encode(proc.stdout).decode()
    except Exception:
        pass
    return None

_S_RE = re.compile(r"S:\s*(-?[\d.]+)")

def _main_loudness(stderr: str) -> float | None:
    """Lautheit des Hauptteils: Energie-Mittel der lauteren Haelfte der
    Kurzzeit-Lautheit (3-s-Fenster, alle 0,1 s). Ruhige Intros und Breakdowns
    zaehlen so nicht mit — ueber den ganzen Song gemessen wurden Titel mit
    langen ruhigen Teilen zu stark angehoben, der Drop knallte dann."""
    vals = [float(x) for x in _S_RE.findall(stderr)]
    vals = sorted(v for v in vals[30:] if v > -70)      # erste 3 s: Fenster fuellt sich
    if len(vals) < 20:
        return None
    top = vals[len(vals) // 2:]
    return round(10 * math.log10(sum(10 ** (v / 10) for v in top) / len(top)), 1)

# Mono-Titel laufen auf beiden Boxen: ohne dualmono misst ffmpeg sie 3 dB zu
# leise, und die Normalisierung spielte sie 3 dB zu laut (gemessen 11/2026).
_EBUR128 = "ebur128=framelog=info:dualmono=true"

def _measure_loudness_sync(path: str) -> tuple[float, float | None]:
    """(LUFS ueber den ganzen Titel, Lautheit des Hauptteils oder None).
    Im selben Durchlauf entsteht die Waveform — spart einen ffmpeg-Start."""
    name = Path(path).name
    print(f"[lufs] starte Analyse: '{name}'", flush=True)
    try:
        rb = subprocess.run(
            [core.FFMPEG, "-nostdin", "-i", path, "-filter_complex",
             f"[0:a:0]asplit=2[l][w];[l]{_EBUR128},anullsink;[w]aformat=channel_layouts=mono[o]",
             "-map", "[o]", "-acodec", "pcm_s16le", "-ar", "8000", "-f", "s16le", "-"],
            capture_output=True, timeout=300, creationflags=_NO_WINDOW)
        r = subprocess.CompletedProcess(rb.args, rb.returncode, "", rb.stderr.decode("utf-8", errors="replace"))
        m = re.findall(r"I:\s+([-\d.]+)\s+LUFS", r.stderr)
        if m:
            if rb.returncode == 0:
                _wf_remember(path, _waveform_from_pcm(rb.stdout, 1000), mem=False)
            val = round(float(m[-1]), 1)
            main = _main_loudness(r.stderr)
            print(f"[lufs] OK '{name}' → {val} LUFS (Hauptteil {main})", flush=True)
            return val, main

        # Fallback: astats für sehr kurze Dateien oder wenn ebur128 kein Ergebnis liefert
        # Schätze LUFS aus RMS-dB (astats mean_volume)
        r2 = subprocess.run(
            [core.FFMPEG, "-nostdin", "-i", path,
             "-filter:a", "astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.RMS_level",
             "-f", "null", "-"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, creationflags=_NO_WINDOW)
        m2 = re.search(r"RMS_level=([+-]?\d+(?:\.\d+)?)", r2.stderr + r2.stdout)
        if m2:
            rms_db = float(m2.group(1))
            if math.isfinite(rms_db) and rms_db > -90:
                val = round(rms_db - 3.0, 1)
                print(f"[lufs] Fallback (astats) '{name}' → {val} LUFS", flush=True)
                return val, None

        name = Path(path).name
        last_lines = [l for l in r.stderr.splitlines() if l.strip()][-5:]
        stderr_text = "\n".join(last_lines)
        # "No such file" → temporärer Fehler (Laufwerk getrennt etc.) → -98.0
        # Dekodierungsfehler (moov, Invalid data) → permanent → -97.0
        if "No such file" in stderr_text or "no such file" in stderr_text.lower():
            print(f"[lufs] NICHT GEFUNDEN '{name}'", flush=True)
            return -98.0, None
        print(f"[lufs] FEHLER '{name}' (rc={r.returncode}):", flush=True)
        for ln in last_lines:
            print(f"  ffmpeg: {ln}", flush=True)
        return -97.0, None
    except Exception as e:
        print(f"[lufs] Exception bei '{Path(path).name}': {e}", flush=True)
        return -98.0, None


_LOUD_PARALLEL = 1          # laeuft auch waehrend des Auflegens: sanft

async def _loud_main_once():
    pending = [lt for lt in _state["library"]
               if lt.get("path") and lt.get("lufs_main") is None and not lt.get("missing")
               and not lt.get("unanalyzable") and (lt.get("duration_sec") or 0) >= 30]
    if not pending:
        return
    loop = asyncio.get_running_loop()
    sem = asyncio.Semaphore(_LOUD_PARALLEL)
    done = 0
    print(f"[lufs] Hauptteil messen: {len(pending)} Titel", flush=True)

    async def one(lt):
        nonlocal done
        async with sem:
            path = lt["path"]
            if not os.path.exists(path):
                return                           # Laufwerk fehlt: spaeter nochmal
            lufs, main = await loop.run_in_executor(None, _measure_loudness_sync, path)
            if main is None:
                if lufs == -97.0:
                    lt["unanalyzable"] = True
                return
            lt["lufs_main"] = main
            if lt.get("lufs", -99) <= -90 and lufs > -90:
                lt["lufs"] = lufs
            done += 1
            if done % 25 == 0:
                store.schedule_save()
            if done % 100 == 0:
                await core.push_library()

    await asyncio.gather(*(one(lt) for lt in pending))
    store.save_library()
    await core.push_library()
    print(f"[lufs] Hauptteil gemessen: {done} Titel", flush=True)

_LOUD_REV = 1               # 1 = Mono richtig gemessen (dualmono)

def _channels_sync(path: str) -> int:
    """Kanalzahl, 0 = unlesbar."""
    import mutagen
    try:
        return int(getattr(mutagen.File(path).info, "channels", 0) or 0)
    except Exception:
        return 0

async def _loud_mono_once():
    """Vor 1.7.10 gemessene Mono-Titel einmal neu messen. Stereo bleibt, wie es ist."""
    loop = asyncio.get_running_loop()
    seen = fixed = 0
    for lt in list(_state["library"]):
        path = lt.get("path")
        if not path or int(lt.get("loud_rev") or 0) >= _LOUD_REV or lt.get("lufs", -99) <= -90:
            continue
        # Lesen wuerde die Datei herunterladen — warten, bis sie ohnehin lokal ist
        if core.cloud_only(path):
            continue
        ch = await loop.run_in_executor(None, _channels_sync, path)
        if not ch:
            # Platte ab: beim naechsten Mal wieder
            if await loop.run_in_executor(None, os.path.exists, path):
                lt["loud_rev"] = _LOUD_REV
            continue
        if ch == 1:
            lufs, main = await loop.run_in_executor(None, _measure_loudness_sync, path)
            if lufs <= -90:
                continue
            lt["lufs"] = lufs
            if main is not None:
                lt["lufs_main"] = main
            for q in _state["queue"]:
                if q.get("path") == path:
                    q["lufs"] = lufs
            fixed += 1
        lt["loud_rev"] = _LOUD_REV
        seen += 1
        if seen % 500 == 0:
            store.schedule_save()
        await asyncio.sleep(0.5 if _state.get("playing") else 0.01)   # beim Auflegen sanft
    if seen:
        store.save_library()
    if fixed:
        store.save_queue()
        await core.push_queue()
        await core.push_library()
        print(f"[lufs] {fixed} Mono-Titel neu gemessen", flush=True)

async def _loud_main_loop():
    """Misst im Hintergrund die Lautheit des Hauptteils (einmal je Titel),
    danach alle 10 Minuten fuer neue Titel."""
    await asyncio.sleep(90)       # Start, Tag-Abgleich und Qualitaet gehen vor
    while True:
        try:
            await _loud_main_once()
            await _loud_mono_once()
        except Exception as e:
            print(f"[lufs] Hauptteil: {e}", flush=True)
        await asyncio.sleep(600)

# BPM ohne Tag: bis 1.6.6 grob aus der Lautstaerke-Huellkurve (an 80 Titeln
# mit MIK-Tag 39 ganz daneben), jetzt aus dem Taktraster (80/80, Oktave egal).
# Alte Schaetzungen werden im Hintergrund einmal neu bestimmt (_bpm_fix_loop).
_BPM_REV = 2

def _bpm_grid_sync(path: str) -> tuple[int, dict | None]:
    """BPM aus dem Taktraster, dazu das Raster selbst (spart die Messung beim
    Abspielen). Zu kurz oder ohne numpy: die alte Schaetzung."""
    g = beatgrid._beatgrid_sync(path, 0)
    if not g or not g.get("bpm_f"):
        return _estimate_bpm_sync(path), None
    return int(round(g["bpm_f"])), g

def _apply_bpm(lt: dict, bpm: int, g: dict | None):
    """Geschaetzte BPM (und Raster, falls noch keins da ist) in den Eintrag."""
    lt["bpm"] = bpm
    lt["bpm_src"] = "analyse"
    lt["bpm_rev"] = _BPM_REV
    if g and int(lt.get("grid_rev") or 1) < beatgrid.GRID_REV:
        g = {k: v for k, v in g.items() if k != "grid_fit"}
        for k in beatgrid._PHRASE_KEYS:
            lt.pop(k, None)
        lt.update({k: g[k] for k in beatgrid._GRID_KEYS if k in g})
        beatgrid._beatgrid_cache.pop(lt.get("path"), None)
    for qt in _state.get("queue", []):
        if qt.get("path") == lt.get("path"):
            qt["bpm"] = bpm

async def _bpm_fix_once() -> int:
    """Alte BPM-Schaetzungen (und fehlende BPM) einmal mit dem Taktraster neu
    bestimmen — nur Titel ohne BPM-Tag, einer nach dem anderen. BPM aus dem
    Tag (Mixed In Key, rekordbox) bleiben unangetastet."""
    if not _state.get("bpm_analysis", True) or not _numpy_ok():
        return 0
    loop = asyncio.get_running_loop()
    todo = [lt for lt in _state["library"]
            if lt.get("path") and not lt.get("missing") and not lt.get("unanalyzable")
            and lt.get("bpm_src") != "tag" and int(lt.get("bpm_rev") or 0) < _BPM_REV
            and int(lt.get("meta_rev") or 0) >= _TAG_META_REV]       # Tags schon gelesen
    n = 0
    for lt in todo:
        if not _state.get("bpm_analysis", True):
            break
        if lt.get("bpm_src") == "tag" or not os.path.exists(lt["path"]):
            continue
        try:
            bpm, g = await loop.run_in_executor(None, _bpm_grid_sync, lt["path"])
        except Exception as e:
            print(f"[bpm] {Path(lt['path']).name}: {e}", flush=True)
            bpm, g = 0, None
        if bpm:
            _apply_bpm(lt, bpm, g)
            n += 1
            await core.broadcast({"type": "track_meta_update", "track": lt})
        else:
            lt["bpm_rev"] = _BPM_REV                 # nicht immer wieder versuchen
        if n and n % 25 == 0:
            store.save_library()
        await asyncio.sleep(0.2)
    if todo:
        store.save_library()
    if n:
        print(f"[bpm] {n} Titel neu bestimmt", flush=True)
    return n

async def _bpm_fix_loop():
    await asyncio.sleep(150)           # erst Start, Tag-Abgleich und Wiedergabe
    while True:
        try:
            await _bpm_fix_once()
        except Exception as e:
            print(f"[bpm] Neubestimmung: {e}", flush=True)
        await asyncio.sleep(1800)

def _estimate_bpm_sync(path: str) -> int:
    """BPM via onset-energy autocorrelation (60-180 BPM range) — nur noch
    Rueckfall fuer sehr kurze Dateien bzw. ohne numpy (_bpm_grid_sync)."""
    try:
        sr, hop = 22050, 512
        proc = subprocess.Popen(
            [core.FFMPEG, "-nostdin", "-i", path,
             "-filter:a", "aformat=channel_layouts=mono",
             "-acodec", "pcm_s16le", "-f", "s16le", "-ar", str(sr),
             "-t", "60", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
        raw = proc.stdout.read()
        proc.wait()
        if len(raw) < sr * 2:
            return 0
        import struct
        n_samp  = len(raw) // 2
        samples = struct.unpack(f"{n_samp}h", raw)
        env     = [math.sqrt(max(0, sum(s*s for s in samples[i:i+hop]) / hop))
                   for i in range(0, n_samp - hop, hop)]
        n       = len(env)
        fps     = sr / hop
        lo      = max(1, int(fps * 60 / 180))
        hi      = min(n // 2, int(fps * 60 / 60))
        best_lag, best_c = lo, -1.0
        for lag in range(lo, hi + 1):
            c = sum(env[i] * env[i + lag] for i in range(n - lag))
            if c > best_c:
                best_c = c; best_lag = lag
        bpm = fps * 60.0 / best_lag
        # Correct half-time detection (80 BPM that's actually 160)
        if bpm < 90:
            bpm2 = bpm * 2
            if bpm2 <= 180:
                lag2 = max(lo, int(fps * 60 / bpm2))
                c2   = sum(env[i] * env[i + lag2] for i in range(n - lag2))
                if c2 >= best_c * 0.75:
                    bpm = bpm2
        return int(round(bpm))
    except Exception:
        return 0

def _file_id(path: str) -> str:
    """Kennung der Datei auf dem Laufwerk (Volume + Dateinummer). Zwei Pfade mit
    derselben Kennung sind dieselbe Datei (Hardlink) — kein Duplikat."""
    try:
        st = os.stat(path)
        return f"{st.st_dev}:{st.st_ino}" if st.st_ino else ""
    except OSError:
        return ""

def _make_library_entry(path: str, probe: dict, **overrides) -> dict:
    """Bibliothekseintrag aus einem _probe_sync-Ergebnis.

    Frueher bauten vier Stellen ihre Eintraege selbst — Album und Genre wurden
    dabei ueberall vergessen. Neue Felder gehoeren ab jetzt nur noch hierher
    (und in die Normalisierung von load_library).
    """
    p = Path(path)
    key = keys._parse_key(probe.get("key")) or ""
    entry = {
        "path":         path,
        "title":        store._complete_title(probe.get("title") or p.stem, path),
        "artist":       probe.get("artist", "") or "",
        "album_artist": probe.get("album_artist", "") or "",
        "album":        probe.get("album", "") or "",
        "genre":        probe.get("genre", "") or "",
        "key":          key,
        "key_src":      "tag" if key else "",
        "meta_rev":     _TAG_META_REV,
        "folder":       p.parent.name,
        "ext":          probe.get("ext") or p.suffix.lstrip('.').lower(),
        "duration_sec": probe.get("duration_sec", 0),
        "lufs":         -99.0,
        "bpm":          probe.get("bpm", 0),
        **({"bpm_src": "tag"} if probe.get("bpm") else {}),
        "bitrate_kbps": probe.get("bitrate_kbps", 0),
        "comment":      probe.get("comment", "") or "",
        "mtime":        int(os.path.getmtime(path)) if os.path.exists(path) else 0,
        "play_count":   0,
        **({"energy": probe["energy"]} if probe.get("energy") else {}),
        **({"mik_cues": probe["mik_cues"]} if probe.get("mik_cues") else {}),
        "fid":          _file_id(path),
    }
    entry.update(overrides)
    v = store._quality_cache.get(store._qkey(path, entry.get("duration_sec")))
    if v is not None and "cutoff_khz" not in entry:
        entry["cutoff_khz"] = float(v)
    return entry

def _mik_json(raw) -> dict:
    """GEOB-Inhalt von Mixed In Key: JSON, manchmal base64-verpackt."""
    if isinstance(raw, (bytes, bytearray)):
        for cand in (bytes(raw),):
            try:
                return json.loads(cand.decode("utf-8", errors="replace").strip("\x00 "))
            except Exception:
                pass
            try:
                return json.loads(base64.b64decode(cand).decode("utf-8", errors="replace"))
            except Exception:
                pass
    return {}

def _read_mik_sync(path: str, mf=None) -> dict:
    """Energie-Level (1-10) und Cue-Punkte von Mixed In Key aus den Tags.

    MIK schreibt in MP3s TXXX:EnergyLevel plus GEOB-Frames "Energy", "Key" und
    "CuePoints" (JSON, Zeiten in ms). Die Cues liegen auf Phrasen-Anfaengen,
    der erste auf dem ersten Taktschlag — daraus wird das Taktraster genau.
    """
    out: dict = {}
    try:
        if mf is None:
            import mutagen
            mf = mutagen.File(path)
        tags = getattr(mf, "tags", None) or {}
    except Exception:
        return out
    energy = 0
    try:
        if hasattr(tags, "getall"):                       # ID3
            for fr in tags.getall("TXXX"):
                if (fr.desc or "").lower() in ("energylevel", "energy"):
                    energy = int(float(str(fr.text[0]).strip() or 0))
            for fr in tags.getall("GEOB"):
                d = (fr.desc or "").lower()
                if d == "energy" and not energy:
                    energy = int(_mik_json(fr.data).get("energyLevel") or 0)
                elif d == "cuepoints":
                    cues = [float(c.get("time", -1)) for c in _mik_json(fr.data).get("cues", [])]
                    cues = sorted(c for c in cues if c >= 0)
                    if cues:
                        out["mik_cues"] = [int(round(c)) for c in cues[:16]]
        else:                                             # MP4 / Vorbis
            for k in ("----:com.apple.iTunes:EnergyLevel", "----:com.mixedinkey.mixedinkey:energy",
                      "energylevel", "ENERGYLEVEL"):
                v = tags.get(k) if hasattr(tags, "get") else None
                if v:
                    v = v[0] if isinstance(v, list) else v
                    if isinstance(v, (bytes, bytearray)):
                        v = v.decode("utf-8", errors="replace")
                    energy = int(float(str(v).strip() or 0))
                    break
    except Exception:
        pass
    if 1 <= energy <= 10:
        out["energy"] = energy
    return out

def _probe_sync(path: str) -> dict:
    result = {"duration_sec": 0.0, "bitrate_kbps": 0, "bpm": 0,
              "title": Path(path).stem, "artist": "", "album_artist": "",
              "album": "", "genre": "", "key": "",
              "comment": "", "ext": Path(path).suffix.lstrip('.').lower()}
    try:
        r = subprocess.run(
            [core.FFPROBE, "-v", "quiet", "-print_format", "json",
             "-show_format", "-show_streams", path],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15, creationflags=_NO_WINDOW)
        d = json.loads(r.stdout)
        fmt = d.get("format", {})
        tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
        result["duration_sec"] = round(float(fmt.get("duration") or 0), 2)
        result["bitrate_kbps"] = int(float(fmt.get("bit_rate") or 0)) // 1000
        result["bpm"]     = int(float(tags.get("bpm") or tags.get("tbpm") or 0))
        result["title"]   = tags.get("title") or Path(path).stem
        result["artist"]  = tags.get("artist") or tags.get("album_artist") or ""
        result["comment"]      = tags.get("comment") or tags.get("description") or ""
        result["album_artist"] = tags.get("album_artist") or tags.get("albumartist") or ""
        result["album"]        = tags.get("album") or ""
        result["genre"]        = tags.get("genre") or ""
        result["key"]          = keys._parse_key(tags.get("tkey") or tags.get("initialkey")
                                            or tags.get("key")) or ""
        if result["duration_sec"] > 0:
            result.update(_read_mik_sync(path))
            return result
    except Exception:
        pass
    # Fallback: mutagen (pure-Python, works without ffprobe)
    try:
        import mutagen
        mf = mutagen.File(path)
        if mf and hasattr(mf, 'info'):
            result["duration_sec"]  = round(getattr(mf.info, 'length', 0), 2)
            result["bitrate_kbps"]  = getattr(mf.info, 'bitrate', 0) // 1000
            tags = mf.tags or {}
            def _t(*keys):
                for k in keys:
                    v = tags.get(k)
                    if v is None: continue
                    if hasattr(v, 'text'): return str(v.text[0]) if v.text else ''
                    return str(v[0]) if isinstance(v, list) else str(v)
                return ''
            result["title"]   = _t('TIT2','title','\xa9nam') or Path(path).stem
            result["artist"]  = _t('TPE1','artist','\xa9ART','album_artist')
            result["comment"] = _t('COMM::eng','COMM::deu','COMM','comment','\xa9cmt','description')
            # COMM frames need special handling
            if not result["comment"] and hasattr(tags, 'getall'):
                comms = tags.getall('COMM')
                if comms and hasattr(comms[0], 'text'):
                    result["comment"] = str(comms[0].text[0]) if comms[0].text else ''
            result["album_artist"] = _t('TPE2','album_artist','aART','\xa9aAR')
            result["album"]        = _t('TALB','album','\xa9alb')
            result["genre"]        = _t('TCON','genre','\xa9gen')
            result["key"]          = (_read_tags_sync(path) or {}).get("key", "")
            bpm_s = _t('TBPM','bpm')
            try: result["bpm"] = int(float(bpm_s)) if bpm_s else 0
            except ValueError: pass
    except Exception:
        pass
    return result

# Erhoehen, wenn Bibliothekseintraege neue Tag-Felder bekommen: der Bestand wird
# dann beim naechsten Start einmal nachgelesen (siehe _refresh_tag_meta_task).
_TAG_META_REV = 5      # 2: Tonart, 3: Energie und Cues von Mixed In Key, 4: BPM aus dem Tag, 5: BPM-Herkunft

def _tag_bpm(raw) -> int:
    """BPM-Tag ("174", "173.98", "128,00") als ganze Zahl, 0 wenn leer/unsinnig."""
    try:
        v = float(str(raw or "").strip().replace(",", ".") or 0)
    except ValueError:
        return 0
    return int(round(v)) if 40 <= v <= 250 else 0

def _read_tags_sync(path: str) -> dict | None:
    """Nur Kuenstler, Album und Genre aus den Tags lesen.

    Bewusst mutagen statt ffprobe: auf der Musik-Festplatte braucht ffprobe
    rund 450 ms je Datei, mutagen unter 10 ms. Fuer 3500 Titel sind das knapp
    eine halbe Stunde gegen eine halbe Minute (gemessen 09/2026).
    """
    try:
        import mutagen
        mf = mutagen.File(path)
    except Exception:
        return None
    if mf is None:
        return None
    tags = mf.tags or {}
    mik = _read_mik_sync(path, mf)
    def _t(*keys):
        for k in keys:
            try:
                v = tags.get(k)
            except Exception:
                continue
            if v is None:
                continue
            if hasattr(v, 'text'):
                return str(v.text[0]).strip() if v.text else ''
            if isinstance(v, list):
                v = v[0] if v else ''
            # MP4-Freiform-Felder (iTunes initialkey) kommen als Bytes
            if isinstance(v, (bytes, bytearray)):
                return v.decode('utf-8', errors='replace').strip()
            return str(v).strip()
        return ''
    album_artist = _t('TPE2', 'albumartist', 'album_artist', 'aART')
    return {
        "artist":       _t('TPE1', 'artist', '\xa9ART') or album_artist,
        "album_artist": album_artist,
        "album":        _t('TALB', 'album', '\xa9alb'),
        "genre":        _t('TCON', 'genre', '\xa9gen'),
        "key":          keys._parse_key(_t('TKEY', 'initialkey', '----:com.apple.iTunes:initialkey')) or "",
        "bpm":          _tag_bpm(_t('TBPM', 'bpm', 'tmpo')),
        **mik,
    }

async def _refresh_tag_meta_loop():
    """Beim Start und danach alle 5 Minuten: geaenderte Dateien nachlesen.
    So kommt eine Analyse mit Mixed In Key an, ohne SynthiMIX neu zu starten."""
    while True:
        try:
            await _refresh_tag_meta_task()
        except Exception as e:
            print(f"[library] Tag-Abgleich fehlgeschlagen: {e}", flush=True)
        await asyncio.sleep(300)

async def _refresh_tag_meta_task():
    """Tag-Felder der Bibliothek mit den Dateien abgleichen.

    Zwei Faelle:
    - Eintraege aus einem aelteren Stand (meta_rev zu alt): Bis 1.4.2 wurden
      Album und Genre nie gespeichert und der Kuenstler beim Start verworfen.
      Hier werden nur leere Felder gefuellt, von Hand Gesetztes bleibt.
    - Dateien, die sich seit dem Einlesen geaendert haben (mtime neuer): etwa
      nach einem Durchlauf durch Mixed In Key. Dann gelten die Tags. Leere
      Tags ueberschreiben nichts.
    Eine Tonart aus dem Tag schlaegt immer eine eigene Schaetzung.
    """
    FIELDS = ("artist", "album_artist", "album", "genre", "key", "energy", "mik_cues", "bpm")
    snapshot = [(lt["path"], int(lt.get("mtime", 0) or 0), lt.get("meta_rev", 0),
                 {**{k: lt.get(k, "") for k in FIELDS}, "bpm_src": lt.get("bpm_src", "")}, lt.get("key_src", ""))
                for lt in _state["library"] if lt.get("path")]

    def _work():
        # Nur lesen und Ergebnisse sammeln. Angewendet wird im Event-Loop,
        # damit niemand die Bibliothek speichert, waehrend hier geschrieben wird.
        updates: dict[str, dict] = {}
        for path, mtime, rev, current, key_src in snapshot:
            try:
                file_mtime = int(os.path.getmtime(path))
            except OSError:
                continue    # Laufwerk gerade nicht da: beim naechsten Start nochmal
            changed_on_disk = mtime > 0 and file_mtime > mtime
            if rev >= _TAG_META_REV and not changed_on_disk:
                continue
            tags = _read_tags_sync(path) or {}
            upd: dict = {"meta_rev": _TAG_META_REV}
            for k in ("artist", "album_artist", "album", "genre"):
                v = tags.get(k)
                if v and (changed_on_disk or not current.get(k)) and v != current.get(k):
                    upd[k] = v
            for k in ("energy", "mik_cues"):             # Mixed In Key gilt immer
                if tags.get(k) and tags[k] != current.get(k):
                    upd[k] = tags[k]
            if "mik_cues" in upd:                         # Phrasen neu aus den Cues
                upd["_rephrase"] = True
            # BPM aus dem Tag (Mixed In Key, rekordbox) schlaegt die eigene
            # grobe Schaetzung. Das Taktraster wird dann neu gemessen.
            if tags.get("bpm") and tags["bpm"] != current.get("bpm"):
                upd["bpm"] = tags["bpm"]
                upd["_regrid"] = True
            if tags.get("bpm") and current.get("bpm_src") != "tag":
                upd["bpm_src"] = "tag"
            tag_key = tags.get("key")
            if tag_key and (tag_key != current.get("key") or key_src != "tag"):
                upd["key"] = tag_key
                upd["key_src"] = "tag"
            if changed_on_disk:
                upd["mtime"] = file_mtime
            updates[path] = upd
        return updates

    loop = asyncio.get_running_loop()
    updates = await loop.run_in_executor(None, _work)
    if not updates:
        return

    ergaenzt = 0
    for lt in _state["library"]:
        upd = updates.get(lt.get("path"))
        if upd is None:
            continue
        if upd.pop("_rephrase", False):
            for k in beatgrid._PHRASE_KEYS:
                lt.pop(k, None)
            beatgrid._beatgrid_cache.pop(lt.get("path"), None)
        if upd.pop("_regrid", False):
            for k in beatgrid._GRID_KEYS:
                lt.pop(k, None)
            beatgrid._beatgrid_cache.pop(lt.get("path"), None)
        if any(k not in ("meta_rev", "mtime") for k in upd):
            ergaenzt += 1
        lt.update(upd)
        # Titel in der Warteschlange mitziehen (Tonart/BPM im Player)
        for qt in _state.get("queue", []):
            if qt.get("path") == lt.get("path"):
                for k in ("bpm", "key", "energy"):
                    if k in upd:
                        qt[k] = upd[k]

    store.save_library()
    await core.push_library()
    print(f"[library] Tags abgeglichen: {len(updates)} Dateien, {ergaenzt} geaendert", flush=True)
    if ergaenzt:
        await core.broadcast({"type": "scan_status", "text": f"Tags ergänzt: {ergaenzt} Titel"})
        await asyncio.sleep(4)
        await core.broadcast({"type": "scan_status", "text": ""})

# ── Tonart-Erkennung ─────────────────────────────────────────────────────────
# Chromagramm per FFT, verglichen mit den Tonart-Profilen nach Temperley
# (Kostka-Payne). Gemessen im September 2026 an 120 Titeln der Bibliothek, die
# eine Tonart von Mixed In Key oder rekordbox trugen:
#   alle Schaetzungen:        45 % exakt, 64 % harmonisch passend
#   nur ausreichend sichere:  62 % exakt, 73 % passend (etwa die Haelfte)
# Getestete Verfeinerungen (Log-/Wurzelkompression, Spektralspitzen, Trennung
# von Schlagzeug und Toenen) brachten nichts bzw. schadeten. Deshalb werden nur
# sichere Ergebnisse uebernommen und als "analyse" markiert; Mixed In Key ist
# klar genauer, eine Tonart aus dem Tag hat immer Vorrang.
_KEY_PROFILE_MAJOR = (0.748, 0.060, 0.488, 0.082, 0.670, 0.460, 0.096, 0.715, 0.104, 0.366, 0.057, 0.400)
_KEY_PROFILE_MINOR = (0.712, 0.084, 0.474, 0.618, 0.049, 0.460, 0.105, 0.747, 0.404, 0.067, 0.133, 0.330)
_KEY_MIN_MARGIN = 0.09   # Abstand zur zweitbesten Tonart; darunter lieber keine Angabe

_numpy_state: bool | None = None
def _numpy_ok() -> bool:
    global _numpy_state
    if _numpy_state is None:
        try:
            import numpy  # noqa: F401
            _numpy_state = True
        except Exception:
            _numpy_state = False
            print("[key] numpy nicht verfuegbar — Tonart nur aus Tags", flush=True)
    return _numpy_state

def _key_from_chroma(chroma) -> tuple[str, float]:
    """Bestpassende Tonart und ihr Abstand zur zweitbesten."""
    import numpy as np
    maj, mino = np.array(_KEY_PROFILE_MAJOR), np.array(_KEY_PROFILE_MINOR)
    scores = []
    for tonic in range(12):
        scores.append((float(np.corrcoef(chroma, np.roll(maj, tonic))[0, 1]), tonic, False))
        scores.append((float(np.corrcoef(chroma, np.roll(mino, tonic))[0, 1]), tonic, True))
    scores.sort(reverse=True)
    best, second = scores[0], scores[1]
    return keys._KEY_NAMES[best[1]] + ('m' if best[2] else ''), best[0] - second[0]

def _detect_key_sync(path: str) -> str | None:
    """Tonart schaetzen. "" = nicht sicher genug oder nicht dekodierbar,
    None = Erkennung gar nicht moeglich (numpy fehlt)."""
    if not _numpy_ok():
        return None
    import numpy as np
    sr, n_fft, hop = 11025, 8192, 4096
    x = np.zeros(0, dtype=np.float32)
    # Ab Sekunde 30 und bis zu zwei Minuten: Intros sind oft nur Schlagzeug.
    # Kurze Titel beginnen dafuer von vorn.
    for start in ("30", None):
        cmd = [core.FFMPEG, "-nostdin", "-v", "error"] + (["-ss", start] if start else []) + \
              ["-i", path, "-t", "120", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=120, creationflags=_NO_WINDOW)
        except Exception:
            return ""
        x = np.frombuffer(r.stdout, dtype=np.float32)
        if len(x) > sr * 10:
            break
    if len(x) < n_fft * 4:
        return ""
    n_frames = 1 + (len(x) - n_fft) // hop
    idx = np.arange(n_fft)[None, :] + hop * np.arange(n_frames)[:, None]
    mag = np.abs(np.fft.rfft(x[idx] * np.hanning(n_fft)[None, :], axis=1))
    freqs = np.fft.rfftfreq(n_fft, 1 / sr)
    sel = (freqs >= 65) & (freqs <= 2000)
    midi = 69 + 12 * np.log2(freqs[sel] / 440.0)
    pitch_class = np.round(midi).astype(int) % 12
    # Frequenzen nahe der Halbton-Mitte zaehlen mehr, gegen Uebersprechen
    weight = np.exp(-((midi - np.round(midi)) ** 2) / (2 * 0.15 ** 2))
    m = mag[:, sel] * weight[None, :]
    chroma = np.stack([m[:, pitch_class == k].sum(axis=1) for k in range(12)], axis=1)
    energy = chroma.sum(axis=1)
    if not np.any(energy > 0):
        return ""
    keep = energy > np.percentile(energy, 20)    # leise Stellen nicht mitzaehlen
    chroma = (chroma[keep] / (energy[keep, None] + 1e-9)).mean(axis=0)
    key, margin = _key_from_chroma(chroma)
    return key if margin >= _KEY_MIN_MARGIN else ""

_analyze_running = False
_analyze_cancel  = False
# Auftraege, die waehrend einer laufenden Analyse kamen (None = alle Titel).
# Frueher wurden sie still verworfen — "Analysieren" am Ordner tat dann nichts,
# und der Zaehler zeigte die andere, groessere Analyse.
_analyze_pending: list = []
_unanalyzable_paths: set[str] = set()   # Pfade die dauerhaft nicht analysierbar sind
_ANALYZE_PARALLEL = 3                    # Titel, die gleichzeitig analysiert werden

async def _analyze_library_meta_task(only_paths: list[str] | None = None):
    """Background: fill in missing LUFS and BPM for every library track.

    only_paths schraenkt auf bestimmte Titel ein (Kontextmenue "Analysieren"
    eines Ordners) — nacheinander statt alle auf einmal.
    """
    global _analyze_running, _analyze_cancel
    if _analyze_running:
        _analyze_pending.append(only_paths)
        n = "alle Titel" if only_paths is None else f"{len(only_paths)} Titel"
        await core.broadcast({"type": "scan_status", "text": f"Analyse ({n}) eingereiht — startet nach der laufenden"})
        return
    _analyze_running = True
    _analyze_cancel  = False
    loop    = asyncio.get_running_loop()
    try:
        tracks  = list(_state["library"])
        if only_paths is not None:
            wanted = set(only_paths)
            tracks = [lt for lt in tracks if lt.get("path") in wanted]
        pending = [lt for lt in tracks if lt.get("path") and os.path.exists(lt["path"])
                   and not lt.get("unanalyzable")
                   and (lt.get("lufs", -99) <= -90 or not lt.get("bpm")
                        or (not lt.get("key") and lt.get("key_src") != "none" and _numpy_ok()))]
        total   = len(pending)
        done    = 0
        changed = False
        if total > 0:
            await core.broadcast({"type": "analyze_progress", "done": 0, "total": total})
        # Drei Titel gleichzeitig: jeder Schritt ist ein eigener ffmpeg-Prozess
        # bzw. numpy — frueher streng nacheinander, ~2 s je Titel.
        sem = asyncio.Semaphore(_ANALYZE_PARALLEL)
        prog = {"done": 0}

        async def _one(lt):
          async with sem:
            if _analyze_cancel:
                return
            changed = False
            path = lt.get("path", "")
            need_lufs = lt.get("lufs", -99) <= -90
            need_bpm  = not lt.get("bpm")
            need_key  = not lt.get("key") and lt.get("key_src") != "none"
            try:
                if need_lufs:
                    lufs, main = await loop.run_in_executor(None, _measure_loudness_sync, path)
                    if lufs > -90:
                        lt["lufs"] = lufs
                        if main is not None:
                            lt["lufs_main"] = main
                        changed = True
                    elif lufs == -97.0:
                        # Echter Dekodierfehler → dauerhaft überspringen
                        lt["unanalyzable"] = True
                        _unanalyzable_paths.add(path)
                        store.schedule_save()
                        changed = True
                    # lufs == -98.0 → Datei nicht gefunden (temporär) → nichts setzen
                if need_bpm:
                    bpm, g = await loop.run_in_executor(None, _bpm_grid_sync, path)
                    if bpm:
                        _apply_bpm(lt, bpm, g)
                        changed = True
                if need_key:
                    est = await loop.run_in_executor(None, _detect_key_sync, path)
                    if est is not None:
                        lt["key"] = est
                        lt["key_src"] = "analyse" if est else "none"
                        changed = True
            except Exception as e:
                print(f"[analyze_meta] {Path(path).name}: {e}")
            prog["done"] += 1
            await core.broadcast({"type": "analyze_progress", "done": prog["done"], "total": total})
            if changed:
                await core.broadcast({"type": "track_meta_update", "track": lt})

        await asyncio.gather(*(_one(lt) for lt in pending))
        done = prog["done"]
        store.save_library()
        await core.push_library()
        await core.broadcast({"type": "analyze_progress", "done": done, "total": total, "finished": True})
    finally:
        _analyze_running = False
        if _analyze_cancel:
            _analyze_pending.clear()
        _analyze_cancel  = False
        if _analyze_pending:
            core.spawn(_analyze_library_meta_task(_analyze_pending.pop(0)))

async def _update_track_meta(path: str, title: str, artist: str):
    """Rewrite ID3/metadata tags in-place using ffmpeg, then update library cache."""
    suffix = Path(path).suffix
    tmp = path + '.__tmp' + suffix
    try:
        proc = await asyncio.create_subprocess_exec(
            core.FFMPEG, '-y', '-i', path,
            '-c', 'copy',
            '-metadata', f'title={title}',
            '-metadata', f'artist={artist}',
            tmp,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            creationflags=_NO_WINDOW)
        await proc.wait()
        if proc.returncode == 0 and os.path.exists(tmp):
            os.replace(tmp, path)
    except Exception as e:
        print(f"[update_meta] {e}")
    finally:
        if os.path.exists(tmp):
            try: os.remove(tmp)
            except: pass
    # Update in-memory library regardless of file write success
    for lt in _state["library"]:
        if lt["path"] == path:
            lt["title"]  = title
            lt["artist"] = artist
            break
    store.save_library()
    await core.push_library()

async def _auto_add_to_library(path: str):
    if any(lt.get("path") == path for lt in _state["library"]):
        return
    loop  = asyncio.get_running_loop()
    probe = await loop.run_in_executor(None, _probe_sync, path)
    _state["library"].append(_make_library_entry(path, probe))
    store.save_library()
    await core.push_library()

async def _enrich_track(path: str, force: bool = False):
    loop = asyncio.get_running_loop()
    # Pull cached values from queue entry (if present)
    entry = next((t for t in _state["queue"] if t.get("path") == path), None)
    lib_entry = next((t for t in _state["library"] if t.get("path") == path), None)
    if not entry:
        entry = lib_entry
    # Korrupte/unlesbare Dateien nicht erneut analysieren (auch nicht mit force)
    if path in _unanalyzable_paths:
        return
    cached_art      = (entry or {}).get("art")
    cached_lufs     = (entry or {}).get("lufs", -99.0)
    cached_bpm      = (entry or {}).get("bpm",  0)
    cached_duration = (entry or {}).get("duration_sec", 0)

    art      = cached_art  if (cached_art  and not force) else await loop.run_in_executor(None, _extract_art_sync,    path)
    main     = None
    if cached_lufs > -90 and not force:
        lufs = cached_lufs
    else:
        lufs, main = await loop.run_in_executor(None, _measure_loudness_sync, path)
    grid = None
    if (cached_bpm and not force) or not _state.get("bpm_analysis", True):
        bpm = cached_bpm
    else:
        bpm, grid = await loop.run_in_executor(None, _bpm_grid_sync, path)
    duration = cached_duration if (cached_duration > 0 and not force) else (await loop.run_in_executor(None, _probe_sync, path)).get("duration_sec", 0)

    # Update queue entry
    for t in _state["queue"]:
        if t.get("path") == path:
            if art:          t["art"]          = art
            if lufs > -90:   t["lufs"]         = lufs
            if bpm:          t["bpm"]           = bpm
            if duration > 0: t["duration_sec"] = duration

    # Update library entry + persist (oder neu anlegen wenn noch nicht vorhanden)
    lib_changed = False
    lib_entry = next((lt for lt in _state["library"] if lt.get("path") == path), None)
    if lib_entry is None and os.path.exists(path):
        # Track noch nicht in der Bibliothek → mit vollständigen Metadaten anlegen
        probe = await loop.run_in_executor(None, _probe_sync, path)
        lib_entry = _make_library_entry(
            path, probe,
            duration_sec=duration or probe.get("duration_sec", 0),
            lufs=lufs if lufs > -90 else -99.0,
            **({"lufs_main": main} if main is not None else {}))
        if not lib_entry.get("bpm") and bpm:
            _apply_bpm(lib_entry, bpm, grid)
        _state["library"].append(lib_entry)
        lib_changed = True
    elif lib_entry is not None:
        if lufs > -90 and lib_entry.get("lufs", -99) <= -90:
            lib_entry["lufs"] = lufs;     lib_changed = True
        if main is not None and (force or lib_entry.get("lufs_main") is None):
            lib_entry["lufs_main"] = main; lib_changed = True
        elif lufs == -97.0:
            # Echter Dekodierfehler → dauerhaft markieren
            lib_entry["unanalyzable"] = True
            _unanalyzable_paths.add(path)
            lib_changed = True
        # lufs == -98.0 → Datei nicht gefunden (temporär) → nichts markieren
        if bpm and not lib_entry.get("bpm"):
            _apply_bpm(lib_entry, bpm, grid);  lib_changed = True
        if duration > 0 and not lib_entry.get("duration_sec", 0):  lib_entry["duration_sec"] = duration; lib_changed = True

    # Tonart nur schaetzen, wenn weder ein Tag eine liefert noch eine
    # fruehere Erkennung schon ergebnislos war ("none").
    if lib_entry is not None and not lib_entry.get("key") and lib_entry.get("key_src") != "none":
        est = await loop.run_in_executor(None, _detect_key_sync, path)
        if est is not None:
            lib_entry["key"] = est
            lib_entry["key_src"] = "analyse" if est else "none"
            lib_changed = True
    if lib_changed:
        store.save_library()
        if lib_entry is not None:
            await core.broadcast({"type": "track_meta_update", "track": lib_entry})

    store.save_queue()
    await core.broadcast({"type": "track_enriched", "path": path, "art": art, "lufs": lufs, "bpm": bpm, "duration_sec": duration})


# ── waveform ─────────────────────────────────────────────────────────────────
_wf_cache: dict[str, list] = {}

# Waveforms zusaetzlich auf der Platte merken: frueher wurde jede nach jedem
# Start neu aus der Datei gerechnet. Je Titel 1000 Werte als Bytes (0-255),
# Schluessel Pfad + Groesse + Aenderungszeit — eine geaenderte Datei rechnet neu.
from concurrent.futures import ThreadPoolExecutor
# Eigene Threads: im allgemeinen Pool stand die Waveform sonst hinter den
# Hintergrund-Analysen (Qualitaet, Tonart, Takt, Phrasen) an
_WF_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="waveform")
# Vorausberechnen laeuft getrennt davon und mit niedriger Prioritaet
_WF_BG_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="waveform-bg")
_BELOW_NORMAL = 0x00004000 if os.name == "nt" else 0
_WF_DISK_MAX = 20000
_WF_AHEAD = 10               # so viele kommende Titel der Warteschlange sind immer fertig
_wf_disk: dict | None = None
_wf_disk_dirty = False
_wf_save_task = None
_wf_running: dict[str, asyncio.Task] = {}    # laufende Berechnungen je Titel
_wf_wanted: dict[str, str] = {}              # was die Oberflaeche gerade zeigt (Art → Pfad)
_wf_failed: set[str] = set()                 # in dieser Sitzung nicht lesbar

def _wf_cache_file():
    return core.BASE_DIR / "waveform_cache.json"

def _wf_key(path: str) -> str | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return f"{path.lower()}|{st.st_size}|{int(st.st_mtime)}"

def _wf_disk_dict() -> dict:
    global _wf_disk
    if _wf_disk is None:
        raw = store._load_json(_wf_cache_file(), {})
        _wf_disk = raw if isinstance(raw, dict) else {}
    return _wf_disk

def _save_wf_cache():
    global _wf_disk_dirty
    if not _wf_disk_dirty or _wf_disk is None:
        return
    while len(_wf_disk) > _WF_DISK_MAX:
        _wf_disk.pop(next(iter(_wf_disk)))
    try:
        # Vorher zuruecksetzen: was waehrend des Schreibens dazukommt, zaehlt wieder
        _wf_disk_dirty = False
        store._save_json(_wf_cache_file(), dict(_wf_disk))    # Kopie: andere Threads schreiben mit
    except Exception:
        _wf_disk_dirty = True

async def _save_wf_cache_later():
    global _wf_save_task
    try:
        await asyncio.sleep(60)
        await asyncio.get_running_loop().run_in_executor(None, _save_wf_cache)
    finally:
        _wf_save_task = None

def _wf_remember(path: str, data: list[float], mem: bool = True):
    """Waveform merken (auch aus Hintergrund-Threads). mem=False: nur fuer die
    Platte (kompakt) — 5000 Titel als Zahlenlisten waeren rund 160 MB."""
    global _wf_disk_dirty
    if not data:
        # Ein leeres Ergebnis (Datei gerade gesperrt, Platte noch nicht wach) nicht
        # merken — sonst blieb die Waveform bis zum Neustart leer
        return
    if mem:
        _wf_cache[path] = data
    else:
        _wf_cache.pop(path, None)            # alter Stand einer geaenderten Datei
    key = _wf_key(path) if len(data) == 1000 else None
    if key:
        d = _wf_disk_dict()
        d.pop(key, None)
        d[key] = base64.b64encode(bytes(min(255, max(0, round(v * 255))) for v in data)).decode("ascii")
        _wf_disk_dirty = True

def _wf_cached(path: str) -> list[float] | None:
    if path in _wf_cache:
        return _wf_cache[path]
    key = _wf_key(path)
    hit = _wf_disk_dict().get(key) if key else None
    if hit:
        try:
            _wf_cache[path] = [b / 255 for b in base64.b64decode(hit)]
            return _wf_cache[path]
        except Exception:
            pass
    return None

def _wf_schedule_save():
    global _wf_save_task
    if _wf_disk_dirty and _wf_save_task is None:
        _wf_save_task = core.spawn(_save_wf_cache_later())

async def compute_waveform(path: str, bars: int = 1000, background: bool = False) -> list[float]:
    """Waveform eines Titels. Jeder Titel wird nur einmal gleichzeitig gerechnet:
    die Oberflaeche fragt nach 2,5 s nach, und auf langsamen Platten lief
    dieselbe Berechnung dadurch mehrfach und bremste sich selbst aus."""
    if bars == 1000:
        hit = _wf_cached(path)
        if hit is not None:
            return hit
    if not os.path.exists(path):
        return []
    task = _wf_running.get(path)
    if task is None:
        loop = asyncio.get_running_loop()
        if background:
            fut = loop.run_in_executor(_WF_BG_POOL, _waveform_sync, path, bars, _BELOW_NORMAL)
        else:
            fut = loop.run_in_executor(_WF_POOL, _waveform_if_wanted, path, bars)
        task = _wf_running[path] = fut
        fut.add_done_callback(lambda _f: _wf_running.pop(path, None))
    data = await asyncio.shield(task)
    if data and path not in _wf_cache:
        _wf_remember(path, data, mem=not background)
    _wf_schedule_save()
    return data

async def _wf_prepare(path: str):
    """Im Hintergrund vorbereiten. Unlesbares nicht immer wieder versuchen —
    ausser es lief schon eine Anfrage der Oberflaeche (die darf abbrechen)."""
    shared = path in _wf_running
    if not await compute_waveform(path, background=True) and not shared:
        _wf_failed.add(path)

def _waveform_if_wanted(path: str, bars: int) -> list[float]:
    # Beim schnellen Durchklicken: laengst uebersprungene Titel nicht mehr rechnen
    if _wf_wanted and path not in _wf_wanted.values():
        return []
    return _waveform_sync(path, bars)

def _wf_library_todo() -> list[str]:
    """Titel der Bibliothek ohne gemerkte Waveform (liest je Datei nur Groesse/Datum).
    Was nur in der Cloud liegt, bleibt aussen vor: sonst lueden die Waveforms
    nach und nach die ganze Sammlung herunter."""
    d, out = _wf_disk_dict(), []
    for lt in list(_state["library"]):
        p = lt.get("path")
        if not p or lt.get("missing") or lt.get("unanalyzable") or p in _wf_cache or p in _wf_failed:
            continue
        key = _wf_key(p)
        if key and key not in d and not core.cloud_only(p):
            out.append(p)
    return out[:max(0, _WF_DISK_MAX - len(d))]

async def _wf_ahead_once() -> bool:
    """Den naechsten kommenden Titel der Warteschlange vorbereiten. False = alle fertig.
    Liegt einer nur in der Cloud, wird er dabei geladen — das ist hier gewollt:
    er wird gleich gespielt und soll dann nicht erst laden muessen."""
    ci = _state.get("current_idx", -1)
    for i, t in enumerate(_state["queue"][max(0, ci):max(0, ci) + _WF_AHEAD]):
        p = t.get("path")
        if not p or p in _wf_failed or p in _unanalyzable_paths or not os.path.exists(p):
            continue
        # Auch die Lautheit: sonst startet ein neuer Titel unangepasst laut
        if i < 4 and t.get("lufs", -99) <= -90 and p not in _ahead_enriched:
            _ahead_enriched.add(p)
            await _enrich_track(p)
            return True
        if _wf_cached(p) is None:
            await _wf_prepare(p)
            return True
    return False

_ahead_enriched: set[str] = set()

async def _wf_ahead_loop():
    """Waveforms vorausberechnen: zuerst die Warteschlange, danach nach und nach
    die Bibliothek. Frueher entstand jede erst, wenn der Titel dran war —
    von 5019 Titeln waren 74 fertig (11/2026)."""
    await asyncio.sleep(15)
    loop = asyncio.get_running_loop()
    todo: list[str] = []
    next_look = time.monotonic() + 60      # Start und Tag-Abgleich gehen vor
    while True:
        try:
            if await _wf_ahead_once():
                continue
            if not todo and time.monotonic() >= next_look:
                todo = await loop.run_in_executor(None, _wf_library_todo)
                next_look = time.monotonic() + 900
                if todo:
                    print(f"[waveform] {len(todo)} Titel werden im Hintergrund vorbereitet", flush=True)
            if todo:
                p = todo.pop(0)
                if os.path.exists(p) and not core.cloud_only(p):
                    await _wf_prepare(p)
                await asyncio.sleep(4 if _state.get("playing") else 0.2)
            else:
                _wf_schedule_save()          # beim Messen nebenbei Entstandenes
                await asyncio.sleep(3)
        except Exception as e:
            print(f"[waveform] {e}", flush=True)
            await asyncio.sleep(30)

def _waveform_sync(path: str, bars: int, flags: int = 0) -> list[float]:
    try:
        proc = subprocess.Popen(
            [core.FFMPEG, "-nostdin", "-i", path,
             "-filter:a", "aformat=channel_layouts=mono",
             "-acodec", "pcm_s16le", "-f", "s16le", "-ar", "8000", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW | flags)
        raw = proc.stdout.read()
        proc.wait()
        return _waveform_from_pcm(raw, bars)
    except Exception:
        return []

def _waveform_from_pcm(raw: bytes, bars: int) -> list[float]:
    """Mono, 8 kHz, 16 Bit → bars Balken (0–1)."""
    try:
        if not raw or len(raw) < 4:
            return []
        if _numpy_ok():
            # Mit numpy: ein Bruchteil der Zeit der Python-Schleife unten
            import numpy as np
            a = np.frombuffer(raw[:len(raw) & ~1], dtype=np.int16)
            chunk = a.size // bars
            if chunk < 1:
                return []
            x = a[:chunk * bars].astype(np.float32).reshape(bars, chunk)
            rms = np.sqrt((x * x).mean(axis=1))
            mx = float(rms.max()) or 1.0
            return [float(v) for v in rms / mx]
        import array as _arr
        samples = _arr.array("h", raw[:len(raw) & ~1])
        n = len(samples)
        if n < bars:
            return []
        chunk = n // bars
        result = []
        for i in range(bars):
            seg = samples[i * chunk:(i + 1) * chunk]
            rms = math.sqrt(sum(v * v for v in seg) / len(seg)) if seg else 0
            result.append(rms)
        mx = max(result) or 1
        return [v / mx for v in result]
    except Exception:
        return []


# Lautheit dauerhaft angleichen (einzelne Titel oder ein ganzer Ordner, z. B.
# damit in rekordbox alles gleich laut ist). Ein Ordner hat schnell tausende
# Dateien: mehrere gleichzeitig, abbrechbar, und was schon passt, bleibt
# unberuehrt — jedes Neu-Schreiben kostet bei MP3 etwas Qualitaet.
_NORM_PARALLEL = 4
_norm_cancel = False


async def _normalize_files(paths: list, target_lufs: float, target_tp: float, ws: WebSocket,
                           skip_tol: float = 0.0, trash: bool = False):
    """skip_tol: Titel, die hoechstens so viele dB abweichen, ueberspringen.
    trash: das Original in den Papierkorb statt es zu ueberschreiben."""
    global _norm_cancel
    _norm_cancel = False
    loop = asyncio.get_running_loop()
    by_path = {lt.get("path"): lt for lt in _state["library"]}
    total, done = len(paths), 0
    count = {"done": 0, "skipped": 0, "failed": 0}
    sem = asyncio.Semaphore(_NORM_PARALLEL)

    async def tell(current=""):
        try:
            await ws.send_text(json.dumps({"type": "normalize_progress", "done": done, "total": total,
                                           "current": current, **count}))
        except Exception:
            pass

    async def one(path):
        nonlocal done
        if _norm_cancel:
            return
        async with sem:
            if _norm_cancel:
                return
            lt = by_path.get(path)
            res = "failed"
            # Schon gemessen und passend: gar nicht erst anfassen
            known = (lt or {}).get("lufs", -99)
            if skip_tol and known is not None and known > -90 and abs(known - target_lufs) <= skip_tol:
                res = "skipped"
            elif os.path.exists(path):
                await tell(Path(path).name[:60])
                try:
                    res = await loop.run_in_executor(None, _normalize_one_sync, path, target_lufs, target_tp, skip_tol, trash) or "failed"
                except Exception as e:
                    print(f"[normalisieren] {Path(path).name}: {e}", flush=True)
            if res is True:
                res = "done"
            if res == "done" and lt is not None:
                # Nachmessen statt den Zielwert einzutragen: loudnorm trifft ihn
                # bei MP3 nur auf etwa ±0,5-0,8 dB (gemessen −8,9 … −9,9 bei Ziel −9,0)
                try:
                    val, main_l = await loop.run_in_executor(None, _measure_loudness_sync, path)
                except Exception:
                    val, main_l = None, None
                lt["lufs"] = val if val is not None and val > -90 else target_lufs
                if main_l is not None:
                    lt["lufs_main"] = main_l
                else:
                    lt.pop("lufs_main", None)   # misst der Hintergrund neu
                try:
                    lt["mtime"] = int(os.path.getmtime(path))
                except OSError:
                    pass
                _wf_cache.pop(path, None)
            count[res if res in count else "failed"] += 1
            done += 1
            await tell()

    await asyncio.gather(*(one(p) for p in paths))
    store.save_library()
    await core.push_library()
    try:
        await ws.send_text(json.dumps({"type": "normalize_done", "normalized": count["done"], "skipped": count["skipped"],
                                       "errors": count["failed"], "cancelled": _norm_cancel, "total": total}))
    except Exception:
        pass


def _audio_stream_info(path: str) -> tuple[int, int]:
    """Bitrate (kbps) und Abtastrate der ersten Audiospur, 0 wenn unbekannt."""
    try:
        r = subprocess.run(
            [core.FFPROBE, "-v", "quiet", "-print_format", "json", "-show_streams",
             "-show_format", "-select_streams", "a:0", path],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=15, creationflags=_NO_WINDOW)
        d = json.loads(r.stdout or "{}")
        st = (d.get("streams") or [{}])[0]
        br = int(float(st.get("bit_rate") or d.get("format", {}).get("bit_rate") or 0)) // 1000
        return br, int(st.get("sample_rate") or 0)
    except Exception:
        return 0, 0

# Verlustbehaftete Formate muessen mit Encoder und Bitrate neu kodiert werden.
# Ohne Angabe nimmt ffmpeg seine Vorgabe (MP3: 128 kbps) — "Normalisieren"
# hat so aus 320-kbps-Dateien dauerhaft 128er gemacht.
_REENCODE = {".mp3": "libmp3lame", ".m4a": "aac", ".aac": "aac",
             ".ogg": "libvorbis", ".opus": "libopus", ".wma": "wmav2"}

def _normalize_one_sync(path: str, target_lufs: float, target_tp: float,
                        skip_tol: float = 0.0, trash: bool = False):
    """Eine Datei auf die Ziel-Lautheit bringen. Liefert "done", "skipped"
    (weicht hoechstens skip_tol dB ab — bleibt unberuehrt) oder False.
    Alle Tags bleiben (auch Cue-Punkte von Mixed In Key, Serato, rekordbox —
    ffmpeg allein verlor sie, gemessen 10/2026). trash: Original in den Papierkorb."""
    ext = Path(path).suffix.lower()
    tmp = path + ".norm_tmp" + ext
    try:
        # Pass 1 – measure
        p1 = subprocess.run(
            [core.FFMPEG, "-nostdin", "-i", path,
             "-af", f"loudnorm=I={target_lufs}:TP={target_tp}:LRA=11:dual_mono=true:print_format=json",
             "-f", "null", "-"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, creationflags=_NO_WINDOW)
        meas = {}
        in_json = False; buf = ""
        for line in (p1.stderr or "").splitlines():
            if line.strip() == "{": in_json = True
            if in_json: buf += line + "\n"
            if in_json and line.strip() == "}": break
        if buf.strip():
            try: meas = json.loads(buf)
            except Exception: pass
        if skip_tol and meas:
            try:
                if abs(float(meas.get("input_i")) - target_lufs) <= skip_tol:
                    return "skipped"
            except (TypeError, ValueError):
                pass
        # Pass 2 – apply
        if meas:
            af = (f"loudnorm=I={target_lufs}:TP={target_tp}:LRA=11:dual_mono=true"
                  f":measured_I={meas.get('input_i', target_lufs)}"
                  f":measured_TP={meas.get('input_tp', target_tp)}"
                  f":measured_LRA={meas.get('input_lra', 11)}"
                  f":measured_thresh={meas.get('input_thresh', -30)}"
                  f":linear=true:print_format=none")
        else:
            af = f"loudnorm=I={target_lufs}:TP={target_tp}:LRA=11:dual_mono=true"
        br, sr = _audio_stream_info(path)
        codec = []
        if ext in _REENCODE:
            codec = ["-c:a", _REENCODE[ext], "-b:a", f"{max(br, 128) if br else 320}k"]
        # Cover und Tags unveraendert mitnehmen; loudnorm rechnet intern mit
        # 192 kHz, deshalb die urspruengliche Abtastrate wieder setzen.
        # WAV: ffmpeg kann das eingebettete Cover nicht als Bildspur in eine WAV
        # schreiben und brach ab (gemessen 10/2026) — dort ohne Bildspur; das
        # Cover kommt mit den Tags zurueck (quality._copy_tags_sync).
        cover = [] if ext == ".wav" else ["-map", "0:v?", "-c:v", "copy"]
        p2 = subprocess.run(
            [core.FFMPEG, "-nostdin", "-i", path, "-map", "0:a:0", *cover,
             "-af", af, *codec, "-ar", str(sr or 48000),
             "-map_metadata", "0", "-y", tmp],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600, creationflags=_NO_WINDOW)
        if p2.returncode == 0 and os.path.exists(tmp) and os.path.getsize(tmp) > 0:
            # ffmpeg uebernimmt nur die gaengigen Tags: alle Felder des Originals
            # (Cue-Punkte, Serato-Marker, Kommentar) wieder auf die neue Datei
            from . import library, quality
            if not quality._copy_tags_sync(path, tmp):
                return False
            if trash:
                # Ohne Audio-Endung: der Ordner-Waechter nimmt die Zwischendatei nicht auf
                staged = path + ".synthimix-neu"
                os.replace(tmp, staged)
                if not library._move_to_trash(path):
                    try: os.remove(staged)
                    except OSError: pass
                    return False
                os.replace(staged, path)
            else:
                os.replace(tmp, path)
            return "done"
        return False
    except Exception:
        return False
    finally:
        try:
            if os.path.exists(tmp): os.remove(tmp)
        except Exception: pass
