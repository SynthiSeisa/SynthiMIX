"""Musikwuensche: Reihenfolge beim Annehmen, Grenze je Geraet, keine Videos
in der Suche."""
import json
from unittest import mock

from fastapi.testclient import TestClient

from synthimix import remote
from tests.support import BackendTest, FakeWS, main


class OrderTest(BackendTest):

    def setUp(self):
        super().setUp()
        main._state["wishes"] = []
        for n, name in enumerate(("A", "B", "C"), 1):
            f = self.tmp / f"{name}.mp3"
            f.write_bytes(b"x")
            main._state["wishes"].append({"id": n, "title": name, "status": "bereit", "path": str(f),
                                          "from": "1.2.3.4", "count": 1})
        main._state["queue"] = [{"title": t, "path": t} for t in ("laeuft", "x", "y")]
        main._state["current_idx"] = 0

    def _send(self, **msg):
        self.run_async(main.handle_message(FakeWS(), msg))

    def _accept(self, wid):
        self._send(type="wish_accept", id=wid, as_next=True)

    def _titles(self):
        return [t["title"] for t in main._state["queue"]]

    def test_zuerst_angenommen_laeuft_zuerst(self):
        for i in (1, 2, 3):
            self._accept(i)
        self.assertEqual(self._titles(), ["laeuft", "A", "B", "C", "x", "y"])

    def test_auch_wenn_der_erste_wunsch_schon_laeuft(self):
        self._accept(1); self._accept(2)
        main._state["current_idx"] = 1
        self._accept(3)
        self.assertEqual(self._titles(), ["laeuft", "A", "B", "C", "x", "y"])

    def test_alle_wuensche_gelaufen_dann_wieder_direkt_dahinter(self):
        self._accept(1)
        main._state["current_idx"] = 2                                # x laeuft
        self._accept(2)
        self.assertEqual(self._titles(), ["laeuft", "A", "x", "B", "y"])

    def test_titel_des_djs_vor_den_wuenschen(self):
        self._accept(1)
        main._state["queue"].insert(1, {"title": "DJ", "path": "dj"})
        self._accept(2)
        self.assertEqual(self._titles(), ["laeuft", "DJ", "A", "B", "x", "y"])

    def test_ohne_laufenden_titel_ganz_nach_vorn(self):
        main._state["current_idx"] = -1
        self._accept(1); self._accept(2)
        self.assertEqual(self._titles(), ["A", "B", "laeuft", "x", "y"])

    def test_hinten_an_zaehlt_nicht_als_naechster(self):
        self._send(type="wish_accept", id=1)
        self._accept(2)
        self.assertEqual(self._titles(), ["laeuft", "B", "x", "y", "A"])

    def test_weggezogener_wunsch_zieht_die_anderen_nicht_mit(self):
        self._accept(1)
        self._send(**{"type": "queue_move", "from": 1, "to": 4})      # A ganz ans Ende
        self._accept(2)
        self.assertEqual(self._titles(), ["laeuft", "B", "x", "y", "A"])

    def test_wuensche_untereinander_getauscht(self):
        self._accept(1); self._accept(2)
        self._send(**{"type": "queue_move", "from": 1, "to": 3})      # B vor A
        self._accept(3)
        self.assertEqual(self._titles(), ["laeuft", "B", "A", "C", "x", "y"])

    def test_nach_dem_mischen_wieder_direkt_dahinter(self):
        self._accept(1)
        self._send(type="queue_shuffle_unplayed")
        self._accept(2)
        self.assertEqual(self._titles()[1], "B")


class LimitTest(BackendTest):

    def setUp(self):
        super().setUp()
        self._keep = main._state.get("wish_limit")
        main._state["library"] = [{"path": str(self.tmp / f"{t}.mp3"), "title": t, "lufs": -9}
                                  for t in ("Erster Titel", "Zweites Lied", "Dritter Song", "Vierte Nummer")]

    def tearDown(self):
        main._state["wish_limit"] = self._keep
        super().tearDown()

    def _wuenschen(self):
        """Alle vier Titel wuenschen → die Antworten."""
        out = []
        with mock.patch.dict(remote._remote_services, {"wishes": True}), \
                TestClient(remote.remote_app).websocket_connect("/wunsch/ws") as ws:
            for lt in main._state["library"]:
                ws.send_json({"type": "wish_add", "lib": remote._lib_wish_id(lt["path"])})
                out.append(ws.receive_json())
            ws.send_json({"type": "wish_info", "ids": []})
            self.info = ws.receive_json()
        return out

    def test_grenze_eins(self):
        main._state["wish_limit"] = 1
        r = self._wuenschen()
        self.assertEqual([m["type"] for m in r], ["wish_ack"] + ["wish_deny"] * 3)
        self.assertIn("einen Wunsch offen", r[1]["text"])
        self.assertEqual(self.info["limit"], 1)

    def test_standard_drei(self):
        main._state["wish_limit"] = None
        r = self._wuenschen()
        self.assertEqual([m["type"] for m in r], ["wish_ack"] * 3 + ["wish_deny"])
        self.assertIn("3 Wünsche offen", r[3]["text"])

    def test_unbegrenzt(self):
        main._state["wish_limit"] = 0
        self.assertEqual([m["type"] for m in self._wuenschen()], ["wish_ack"] * 4)
        self.assertEqual(self.info["limit"], 0)

    def test_einstellung_wird_gespeichert(self):
        self.run_async(main.handle_message(FakeWS(), {"type": "set_wish_limit", "value": 5}))
        main._state["wish_limit"] = 1
        main.store.load_settings()
        self.assertEqual(main._state["wish_limit"], 5)
        self.assertEqual(remote._remote_status_msg()["wish_limit"], 5)

    def test_unsinnige_werte(self):
        self.assertEqual([remote.clean_wish_limit(v) for v in (None, "x", -4, 999, "2")], [3, 3, 0, 50, 2])


class NoVideoTest(BackendTest):

    def test_videos_am_titel_erkennen(self):
        ja = ["TC - Do You Rock? (Official Video)", "X - Y (Official Lyric Visualizer)", "X - Y (Lyrics)",
              "Biste braun (Offizielles Video)", "Geisterstadt (Offizielles Lyricvideo)", "Sommerkind - Lyrikvideo",
              "La Bebe (Remix) [Video Oficial]", "Green Day basket case lyrics", "Body Talk (Official Visual)",
              "X - Y (Official HD Music Video)", "X - Y Musikvideo"]
        nein = ["Video Killed the Radio Star", "Lana Del Rey - Video Games", "Take on Me (Video Version) (2015 Remaster)",
                "Atemlos durch die Nacht (Bassflow Main Radio/Video Mix)", "X - Y (Official Audio)", "Lyrics", "",
                "Verlieben, verloren, vergessen, verzeih'n (2021 Remastered)"]
        for t in ja:
            with self.subTest(t=t):
                self.assertTrue(remote._wish_is_video(t))
        for t in nein:
            with self.subTest(t=t):
                self.assertFalse(remote._wish_is_video(t))

    def test_sammlung_ohne_videos(self):
        main._state["library"] = [
            {"path": r"Q:\a.mp3", "title": "Netsky - Rio (Official Video)"},
            {"path": r"Q:\Netsky - Rio (Official Video).mp3", "title": "Netsky - Rio"},     # Titel aufgeraeumt
            {"path": r"Q:\Netsky - Rio.mp3", "title": "Netsky - Rio"}]
        self.assertEqual([t["path"] for t in remote._wish_library_hits("netsky rio")], [r"Q:\Netsky - Rio.mp3"])

    def test_musikvideo_von_youtube_music_faellt_weg(self):
        # Zweiter Treffer: Musikvideo ohne jeden Hinweis im Titel
        def lied(n, art):
            return {"url": f"https://music.youtube.com/watch?v=abcdefghij{n}", "title": f"Nummer {n}", "artist": "Wer",
                    "uploader": "Wer", "duration": 200, "kind": "song", "mv_type": art}
        songs = [lied(1, "MUSIC_VIDEO_TYPE_ATV"), lied(2, "MUSIC_VIDEO_TYPE_OMV"), lied(3, "MUSIC_VIDEO_TYPE_UGC"), lied(4, "")]
        gesendet = []
        ws = FakeWS()
        ws.send_text = mock.AsyncMock(side_effect=lambda t: gesendet.append(json.loads(t)))
        with mock.patch.object(remote.search, "_ytm_songs", mock.AsyncMock(return_value=songs)):
            self.run_async(remote._do_wish_search("nummer", ws))
        self.assertEqual([r["title"] for r in gesendet[-1]["results"]], ["Wer - Nummer 1", "Wer - Nummer 4"])

    def test_vorab_treffer_sind_auch_gefiltert(self):
        # Ersatzweg yt-dlp: erst nur Titel, Laenge folgt — auch da kein Video
        songs = [{"url": "https://music.youtube.com/watch?v=abcdefghij1", "title": "Wer - Was (Official Video)"},
                 {"url": "https://music.youtube.com/watch?v=abcdefghij2", "title": "Ganz anderes Lied"}]
        gesendet = []
        ws = FakeWS()
        ws.send_text = mock.AsyncMock(side_effect=lambda t: gesendet.append(json.loads(t)))
        with mock.patch.object(remote.search, "_ytm_songs", mock.AsyncMock(return_value=songs)), \
                mock.patch.object(remote.search, "_ytm_fill_details", mock.AsyncMock()):
            self.run_async(remote._do_wish_search("was", ws))
        self.assertEqual([[r["title"] for r in m["results"]] for m in gesendet], [["Ganz anderes Lied"]] * 2)
