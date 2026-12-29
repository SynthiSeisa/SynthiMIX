"""Fehler, die beim Auflegen wehtun: Platte weg, Port belegt, Umbau der
Warteschlange waehrend des Sortierens, Protokoll auf der Platte."""
import asyncio
import json
import os
import socket
import sys
import time
from unittest import mock

from synthimix import core, download, keys, leftovers, library, media, remote, store
from tests.support import BackendTest, FakeWS, main

S = main._state


def _free_drive() -> str:
    return next(c + ":" for c in "QRSTUVWXYZ" if not os.path.exists(c + ":\\"))


class DriveTest(BackendTest):

    def test_zustand_der_datei(self):
        d = self.tmp / "Musik"; d.mkdir()
        f = d / "a.mp3"; f.write_bytes(b"x")
        S["watched_folders"] = [str(d)]
        self.assertEqual(library.file_state(str(f))[0], "da")
        self.assertEqual(library.file_state(str(d / "b.mp3"))[0], "weg")
        f.unlink(); d.rmdir()
        self.assertEqual(library.file_state(str(f)), ("platte", "Ordner " + str(d)))
        lw = _free_drive()
        self.assertEqual(library.file_state(lw + "\\x\\a.mp3"), ("platte", "Laufwerk " + lw))

    def test_nicht_gespielter_titel_zaehlt_nicht(self):
        p = str(self.tmp / "a.mp3")
        S["queue"] = [{"path": p, "title": "a", "played": False}]
        S["library"] = [{"path": p, "title": "a", "play_count": 4}]
        S["play_log"] = []
        ws = FakeWS()

        async def ablauf():
            with mock.patch.object(main.media, "_enrich_track", mock.AsyncMock()), \
                 mock.patch.object(main.automix, "_at_queue_end", mock.AsyncMock()):
                await main.handle_message(ws, {"type": "play_at", "index": 0})
                self.assertEqual((S["library"][0]["play_count"], len(S["play_log"])), (5, 1))
                for _ in range(2):                         # doppelte Meldung zieht nicht zweimal ab
                    await main.handle_message(ws, {"type": "check_file", "path": p, "not_played": True})
        self.run_async(ablauf())
        self.assertFalse(S["queue"][0]["played"])
        self.assertEqual((S["library"][0]["play_count"], S["play_log"]), (4, []))
        self.assertEqual(ws.of_type("file_state")[-1]["state"], "weg")

    def test_start_ohne_platte_behaelt_die_warteschlange(self):
        lw = _free_drive()
        items = [{"path": f"{lw}\\{n}.mp3", "title": n} for n in "abc"]
        main.QUEUE_FILE.write_text(json.dumps({"items": items, "current_idx": 1, "position_ms": 0}))
        store.load_queue()
        self.assertEqual([t["title"] for t in S["queue"]], ["a", "b", "c"])
        self.assertEqual(S["current_idx"], 1)


class QueueTest(BackendTest):

    def test_laufende_musik_wird_nicht_abgewuergt(self):
        S["queue"] = [{"path": "a", "title": "Erster"}, {"path": "b", "title": "Zweiter"}]
        S["current_idx"], S["playing"] = 0, True
        self.run_async(main.handle_message(FakeWS(), {"type": "queue_remove", "index": 0}))
        self.assertEqual(S["current_idx"], -1)
        ws = FakeWS()
        self.run_async(main.handle_message(ws, {"type": "queue_add", "path": "c", "title": "Dritter"}))
        self.assertEqual((S["current_idx"], len(S["queue"])), (-1, 2))

    def test_umbau_waehrend_des_sortierens(self):
        S["queue"] = [{"path": p, "title": "Titel " + p * 3} for p in "abcdef"]
        S["current_idx"] = 0

        def dreht_um(start, infos):
            # waehrend gerechnet wird: b entfernt, x eingefuegt
            S["queue"].pop(1)
            S["queue"].insert(2, {"path": "x", "title": "Wunsch"})
            return list(reversed(infos)), set()
        with mock.patch.object(keys, "_harmonic_order", dreht_um):
            self.run_async(main.handle_message(FakeWS(), {"type": "queue_harmonic"}))
        self.assertEqual("".join(t["path"] for t in S["queue"]), "afxedc")

    def test_weiter_vom_handy_geht_ueber_die_oberflaeche(self):
        S["queue"] = [{"path": p, "title": p} for p in "ab"]
        S["current_idx"] = 0
        ui = FakeWS()
        core.clients.clear(); core.clients.add(ui)
        try:
            self.run_async(main.handle_message(FakeWS(), {"type": "play_next"}))
        finally:
            core.clients.clear()
        self.assertEqual(ui.of_type("player_cmd")[0]["cmd"], "next")
        self.assertEqual(S["current_idx"], 0)


class PortTest(BackendTest):

    def test_belegter_port_meldet_sich_und_reisst_nichts_mit(self):
        s = socket.socket(); s.bind(("0.0.0.0", 0)); s.listen()
        ui = FakeWS(); core.clients.clear(); core.clients.add(ui)
        try:
            with mock.patch.object(remote, "_remote_port", s.getsockname()[1]):
                self.run_async(remote._start_remote_server(ui))
        finally:
            s.close(); core.clients.clear()
        st = ui.of_type("remote_status")[-1]
        self.assertFalse(st["running"])
        self.assertIn("anderes Programm", st["error"])

    def test_server_startet_und_stoppt(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]

        async def ablauf():
            with mock.patch.object(remote, "_remote_port", port):
                await remote._start_remote_server(FakeWS())
                self.assertIsNotNone(remote._remote_server)
                _, w = await asyncio.open_connection("127.0.0.1", port)
                w.close()
                await remote._stop_remote_server()
                await asyncio.sleep(0.6)
        self.run_async(ablauf())
        self.assertIsNone(remote._remote_server)


class LogTest(BackendTest):

    def test_protokoll_auf_der_platte_und_volle_datei(self):
        with mock.patch.object(core, "BASE_DIR", self.tmp), mock.patch.object(core, "_LOG_MAX_BYTES", 300):
            core.start_file_log()
            try:
                for i in range(12):
                    core._write_log(f"Zeile {i} " + "x" * 30)
            finally:
                core.stop_file_log()
        neu = (self.tmp / "logs" / "synthimix.log").read_text("utf-8")
        alt = (self.tmp / "logs" / "synthimix.alt.log").read_text("utf-8")
        self.assertIn("Zeile 11", neu + alt)
        self.assertLess(len(neu), 400)

    def test_fehlermeldung_verraet_keinen_schluessel(self):
        self.assertEqual(main._msg_type('{"type": "set_services", "acoustid": "GEHEIM"}'), "set_services")
        self.assertNotIn("GEHEIM", main._msg_type('kaputt GEHEIM'))


class DownloadTextTest(BackendTest):

    def test_abbruch_beendet_auch_den_inneren_prozess(self):
        # Wie yt-dlp.exe: aussen eine Huelle, innen die eigentliche Arbeit
        datei = self.tmp / "lebt.txt"
        innen = f"import time\nfor i in range(100):\n open(r'{datei}','a').write('x'); time.sleep(.05)"
        aussen = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {innen!r}])"

        async def ablauf():
            p = await asyncio.create_subprocess_exec(sys.executable, "-c", aussen, creationflags=core._NO_WINDOW)
            for _ in range(100):
                await asyncio.sleep(0.05)
                if datei.exists():
                    break
            core._kill_quietly(p)
            await asyncio.wait_for(p.wait(), 10)
            await asyncio.sleep(0.3)
            n = datei.stat().st_size
            await asyncio.sleep(0.5)
            return n, datei.stat().st_size
        vorher, nachher = self.run_async(ablauf())
        self.assertEqual(vorher, nachher)

    def test_fehlendes_ytdlp_ist_verstaendlich(self):
        e = FileNotFoundError(2, "Das System kann die angegebene Datei nicht finden", None, 2)
        self.assertIn("yt-dlp fehlt", download._dl_exception_text(e))
        self.assertEqual(download._dl_exception_text(ValueError("abc")), "abc")


class MuellTest(BackendTest):

    def _datei(self, name, alt=True):
        p = self.tmp / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
        if alt:
            os.utime(p, (time.time() - 2 * 86400,) * 2)
        return p

    def test_reste_nach_absturz(self):
        weg = [self._datei("tools/yt-dlp-1.exe.part"), self._datei("queue.tmp"),
               self._datei("temp/synthimix-dl-1-0.txt"), self._datei("temp/synthimix-ersatz-a/x.mp3").parent,
               self._datei("Musik/a.mp3.__tmp.mp3"), self._datei("Musik/b.mp3.synthimix-neu")]
        os.utime(weg[3], (time.time() - 2 * 86400,) * 2)
        bleibt = [self._datei("queue.json"), self._datei("Musik/a.mp3"), self._datei("Musik/b.mp3"),
                  self._datei("Musik/fremd.tmp.wav"), self._datei("Musik/cover.jpg"), self._datei("fremd.tmp"),
                  self._datei("tools/yt-dlp-2.exe.part", alt=False)]
        self._datei("Musik/c.mp3.synthimix-neu")                # Original schon im Papierkorb

        def papierkorb(paths, quiet=False):
            for p in paths:
                os.remove(p)
            return []
        with mock.patch.object(core, "BASE_DIR", self.tmp), \
             mock.patch.object(leftovers.tempfile, "gettempdir", lambda: str(self.tmp / "temp")), \
             mock.patch.object(library, "_move_many_to_trash", papierkorb):
            r = leftovers.sweep_after_crash([str(self.tmp / "Musik")] * 2)
        self.assertEqual(r, {"weg": 6, "gerettet": 1})
        self.assertEqual([p for p in weg if p.exists()], [])
        self.assertEqual([p for p in bleibt if not p.exists()], [])
        self.assertTrue((self.tmp / "Musik/c.mp3").exists())

    def test_titel_bearbeiten_behaelt_cue_punkte(self):
        self.require_ffmpeg()
        from mutagen.id3 import COMM, GEOB, ID3, POPM
        p = self.make_audio(self.tmp / "a.mp3", 1.0)
        t = ID3(p)
        t.add(GEOB(encoding=0, mime="application/octet-stream", desc="Serato Markers2", data=b"CUES"))
        t.add(POPM(email="x", rating=200, count=3))
        t.add(COMM(encoding=3, lang="eng", desc="", text="8A - Energy 7"))
        t.save(p, v2_version=3)
        vorher = set(ID3(p).keys())
        self.run_async(media._update_track_meta(str(p), "Neu", "Wer"))
        nach = ID3(p)
        self.assertEqual(vorher - set(nach.keys()), set())
        self.assertEqual((str(nach["TIT2"]), str(nach["TPE1"])), ("Neu", "Wer"))
        self.run_async(media._update_track_meta(str(p), "Neu", ""))
        self.assertNotIn("TPE1", ID3(p))
        self.assertEqual([f.name for f in self.tmp.iterdir() if f.name.startswith("a.")], ["a.mp3"])
