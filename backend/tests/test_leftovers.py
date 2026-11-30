"""Reste von Downloads: nach jedem Lauf weg, alte auf Knopfdruck — und nie
etwas, das der Nutzer selbst dort abgelegt hat."""
import json
import os
import sys
import textwrap
from pathlib import Path
from unittest import mock

from PIL import Image

from synthimix import download, leftovers
from tests.support import BackendTest, FakeWS, main

FAKE = textwrap.dedent('''
    import os, sys, shutil
    a = sys.argv[1:]
    url, out, fmt = a[-1], a[a.index("-o") + 1], a[a.index("--audio-format") + 1]
    stem = out.replace("%(title)s", "Lied").replace(".%(ext)s", "")
    os.makedirs(os.path.dirname(stem), exist_ok=True)
    src = os.environ["FAKE_SRC"]
    print("[info] Writing video thumbnail 41 to: " + stem + ".webp", flush=True)
    shutil.copy(os.path.join(src, "bild.jpg"), stem + ".jpg")
    print("[download] Destination: " + stem + ".webm", flush=True)
    open(stem + ".webm", "wb").write(b"roh")
    open(stem + ".webm.part", "wb").write(b"x")
    open(stem + ".webm.ytdl", "wb").write(b"x")
    open(stem + ".meta", "wb").write(b";FFMETADATA1")
    if "kaputt" in url:
        print("ERROR: Postprocessing: audio conversion failed", flush=True)
        sys.exit(1)
    print("[ExtractAudio] Destination: " + stem + "." + fmt, flush=True)
    shutil.copy(os.path.join(src, "ton." + fmt), stem + "." + fmt)
    if "ohnecover" in url:
        print("ERROR: Postprocessing: Supported filetypes for thumbnail embedding are: mp3", flush=True)
        sys.exit(1)
''')


class Base(BackendTest):

    def setUp(self):
        super().setUp()
        self.dl = self.tmp / "Downloads"
        self.dl.mkdir(exist_ok=True)
        self.src = self.tmp / "quelle"
        self.src.mkdir()
        Image.new("RGB", (64, 64), "red").save(self.src / "bild.jpg")
        for ext in ("mp3", "wav"):
            self.make_audio(self.src / f"ton.{ext}", seconds=2, tones=[(440, 0.4)])

    def names(self):
        return sorted(p.name for p in self.dl.rglob("*") if p.is_file())


class AfterDownloadTest(Base):

    def setUp(self):
        super().setUp()
        fake = self.tmp / "fake_ytdlp.py"
        fake.write_text(FAKE, encoding="utf-8")
        self._keep = (main.YTDLP, main._JS_ARGS, dict(download._RETRY_WAIT))
        main.YTDLP, main._JS_ARGS = sys.executable, [str(fake)]
        download._RETRY_WAIT.update(net=0.01, other=0.01, rate=0.01)
        os.environ["FAKE_SRC"] = str(self.src)

    def tearDown(self):
        main.YTDLP, main._JS_ARGS = self._keep[:2]
        download._RETRY_WAIT.clear(); download._RETRY_WAIT.update(self._keep[2])
        os.environ.pop("FAKE_SRC", None)
        super().tearDown()

    def test_wav_bekommt_das_cover_und_nichts_bleibt_liegen(self):
        cmd = main._ytdlp_cmd("https://www.youtube.com/watch?v=ABC", "wav", str(self.dl))
        self.assertNotIn("--embed-thumbnail", cmd)
        pfad = self.run_async(main.run_download("https://www.youtube.com/watch?v=ohnecover1", "wav"))
        self.assertEqual(self.names(), ["Lied.wav"])
        self.assertIsNotNone(leftovers.cover_bytes(pfad))

    def test_mp3_cover_wird_nachgeholt(self):
        pfad = self.run_async(main.run_download("https://www.youtube.com/watch?v=ohnecover2", "mp3-best"))
        self.assertEqual(self.names(), ["Lied.mp3"])
        self.assertIsNotNone(leftovers.cover_bytes(pfad))

    def test_rohdatei_gilt_nicht_als_fertig(self):
        # Umwandlung scheitert: die .webm galt frueher als geladener Titel
        (self.dl / "Eigenes.jpg").write_bytes(b"meins")
        (self.dl / "Eigenes.webm").write_bytes(b"meins")
        url = "https://www.youtube.com/watch?v=kaputt"
        self.assertIsNone(self.run_async(main.run_download(url)))
        h = next(d for d in main._state["downloads"] if d.get("url") == url)
        self.assertEqual(h["status"], "error")
        self.assertEqual(main._state["library"], [])
        self.assertEqual(self.names(), ["Eigenes.jpg", "Eigenes.webm"])      # nur Fremdes bleibt


class TrackerTest(Base):

    def test_titel_im_zielformat_und_dateien_ausserhalb_bleiben(self):
        song = self.dl / "Lied.m4a"
        song.write_bytes(b"x")
        fremd = self.tmp / "fremd.webm"
        fremd.write_bytes(b"x")
        t = leftovers.Tracker("m4a", str(self.dl))
        t.line(f"[download] Destination: {song}")
        t.line(f"[download] Destination: {fremd}")
        self.assertEqual(t.clean(), [])
        self.assertTrue(song.exists() and fremd.exists())

    def test_fremde_meta_datei_bleibt(self):
        song = self.dl / "Lied.webm"
        (self.dl / "Lied.meta").write_text("eigene Notizen")
        t = leftovers.Tracker("mp3", str(self.dl))
        t.line(f"[download] Destination: {song}")
        t.clean()
        self.assertEqual(self.names(), ["Lied.meta"])


class ScanTest(Base):

    def setUp(self):
        super().setUp()
        self._age, leftovers._min_age = leftovers._min_age, -1
        leftovers._found = {}

        def put(name, data=b"x"):
            p = self.dl / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            return p
        mp3, jpg = (self.src / "ton.mp3").read_bytes(), (self.src / "bild.jpg").read_bytes()
        self.mit = put("Mit.mp3", mp3)
        self.assertTrue(leftovers.embed_cover(str(self.mit), str(self.src / "bild.jpg")))
        put("Mit.jpg", jpg)
        self.ohne = put("Ohne.mp3", mp3); put("Ohne.jpg", jpg)
        put("Roh.mp3", mp3); put("Roh.webm"); put("Roh.mp4")
        put("Abbruch.webm.part"); put("Alt.meta", b";FFMETADATA1")
        put("Waise.webp", jpg); put("Nur.webm")
        # Das alles gehoert dem Nutzer
        for n in ("cover.jpg", "folder.jpg", "Liste.m3u8", "Notizen.txt", "Meins.meta", "Film.mp4",
                  "playlists/Set.m3u", "playlists/bild.jpg", "Urlaub/Strand.jpg", "Urlaub/Clip.webm", "PIONEER/x.jpg"):
            put(n)

    def tearDown(self):
        leftovers._min_age = self._age
        super().tearDown()

    def test_gruppen(self):
        r = {g: [i["name"] for i in v] for g, v in leftovers.scan(str(self.dl)).items()}
        self.assertEqual(r["covers"], ["Mit.jpg"])
        self.assertEqual(r["covers_embed"], ["Ohne.jpg"])
        self.assertEqual(r["raw"], ["Roh.webm"])
        self.assertEqual(r["raw_single"], ["Nur.webm"])
        self.assertEqual(r["images"], ["Waise.webp"])
        self.assertEqual(sorted(r["unfinished"]), ["Abbruch.webm.part", "Alt.meta"])

    def test_gerade_entstandenes_bleibt_aussen_vor(self):
        leftovers._min_age = 600
        self.assertFalse(any(leftovers.scan(str(self.dl)).values()))

    def _apply(self, groups):
        weg = []

        def trash(paths):
            weg.extend(paths)
            for p in paths:
                os.remove(p)
            return []
        with mock.patch.object(leftovers.library, "_move_many_to_trash", trash):
            return leftovers.apply(groups), sorted(Path(p).name for p in weg)

    def test_nur_gewaehltes_und_cover_geht_nicht_verloren(self):
        leftovers._found = leftovers.scan(str(self.dl))
        self.assertIsNone(leftovers.cover_bytes(str(self.ohne)))
        res, weg = self._apply(["covers_embed", "unfinished"])
        self.assertEqual(weg, ["Abbruch.webm.part", "Alt.meta", "Ohne.jpg"])
        self.assertEqual((res["removed"], res["embedded"], res["kept"]), (3, 1, 0))
        self.assertIsNotNone(leftovers.cover_bytes(str(self.ohne)))
        self.assertIn("Roh.webm", self.names())

    def test_bild_bleibt_wenn_einbetten_scheitert(self):
        leftovers._found = leftovers.scan(str(self.dl))
        with mock.patch.object(leftovers, "embed_cover", return_value=False):
            res, weg = self._apply(["covers_embed"])
        self.assertEqual((weg, res["kept"]), ([], 1))

    def test_nachrichten(self):
        out = []
        ws = FakeWS()
        ws.send_text = mock.AsyncMock(side_effect=lambda t: out.append(json.loads(t)))
        with mock.patch.dict(download._dl_procs, {1: object()}):
            self.run_async(leftovers.send_scan(ws))
            self.run_async(leftovers.send_apply(ws, ["covers"]))
        self.assertEqual([m["step"] for m in out], ["error", "error"])
        self.run_async(leftovers.send_scan(ws))
        self.assertEqual(out[-1]["step"], "found")
        self.assertEqual({g["id"] for g in out[-1]["groups"]}, set(leftovers.GROUPS))
        # Ohne Auswahl oder mit Unsinn passiert nichts
        vorher = self.names()
        for g in (None, [], ["quatsch"], "covers"):
            self.run_async(leftovers.send_apply(ws, g))
        self.assertEqual(self.names(), vorher)


class EmbedTest(Base):

    def test_alle_formate_und_tags_bleiben(self):
        import mutagen
        for ext in ("mp3", "wav", "flac", "m4a", "opus"):
            with self.subTest(ext=ext):
                p = self.tmp / f"x.{ext}"
                self.make_audio(p, seconds=2, tones=[(440, 0.4)])
                self.assertTrue(main._write_title_sync(str(p), "Titel", "Wer"))
                self.assertIsNone(leftovers.cover_bytes(str(p)))
                self.assertTrue(leftovers.embed_cover(str(p), str(self.src / "bild.jpg")))
                self.assertTrue(leftovers.cover_bytes(str(p))[0].startswith(b"\xff\xd8"))
                self.assertIn("Titel", str(mutagen.File(str(p)).tags))
                self.assertTrue(main._extract_art_sync(str(p)).startswith("data:image/jpeg;base64,"))
