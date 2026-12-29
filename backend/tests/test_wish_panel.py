"""Wunschliste im Seitenfeld: alle einreihen, zuruecknehmen, noch einmal
versuchen, erledigte Wuensche — und keine Dateireste nach dem Ablehnen."""
import asyncio
import json
from unittest import mock

from synthimix import library, media, remote
from tests.support import BackendTest, FakeWS, main


class PanelBase(BackendTest):

    def setUp(self):
        super().setUp()
        remote._rejected.clear()
        remote._wish_outcomes.clear()
        self.trash = []
        def weg(p):
            self.trash.append(p)
            return True
        for m in (mock.patch.object(library, "_move_to_trash", weg),
                  mock.patch.object(remote, "WISH_UNDO_SEC", 0.05)):
            m.start()
            self.addCleanup(m.stop)

    def tearDown(self):
        remote._rejected.clear()
        remote._wish_outcomes.clear()
        super().tearDown()

    def wish(self, wid, status="bereit", **kw):
        f = self.tmp / f"{wid}.mp3"
        f.write_bytes(b"x")
        w = {"id": wid, "url": f"https://x/{wid}", "title": f"W{wid}", "status": status,
             "path": str(f), "error": "", "names": ["Anna"], "from": "a", "count": 1, **kw}
        main._state["wishes"].append(w)
        return w

    def go(self, *msgs, wait=0.0):
        ws = FakeWS()
        async def _run():
            for m in msgs:
                await main.handle_message(ws, m)
            if wait:
                await asyncio.sleep(wait)
        self.run_async(_run())
        return ws


class AcceptTest(PanelBase):

    def test_alle_bereiten_der_reihe_nach(self):
        self.wish(1); self.wish(2, status="laedt"); self.wish(3)
        main._state["queue"] = [{"path": "laeuft"}]
        self.go({"type": "wish_accept_all"})
        self.assertEqual([t.get("title") for t in main._state["queue"][1:]], ["W1", "W3"])
        self.assertEqual([w["id"] for w in main._state["wishes"]], [2])

    def test_fehlende_datei_wird_gemeldet(self):
        w = self.wish(1, path=str(self.tmp / "fort.mp3"))
        self.go({"type": "wish_accept", "id": 1})
        self.assertEqual((w["status"], w["error"]), ("fehler", "Datei ist nicht mehr vorhanden"))
        self.assertEqual(main._state["queue"], [])


class UndoTest(PanelBase):

    def test_zuruecknehmen_stellt_platz_und_datei_wieder_her(self):
        for i in (1, 2, 3):
            self.wish(i)
        self.go({"type": "wish_reject", "id": 2, "undo": True}, {"type": "wish_undo", "id": 2}, wait=0.15)
        self.assertEqual([w["id"] for w in main._state["wishes"]], [1, 2, 3])
        self.assertEqual(self.trash, [])
        self.assertNotIn("rejected", main._state["wishes"][1])
        self.assertEqual(main._guest_wish_status(2)["state"], "pending")

    def test_nach_der_frist_in_den_papierkorb(self):
        w = self.wish(1)
        self.go({"type": "wish_reject", "id": 1, "undo": True}, wait=0.15)
        self.assertEqual(self.trash, [w["path"]])
        self.go({"type": "wish_undo", "id": 1})
        self.assertEqual(main._state["wishes"], [])

    def test_beenden_in_der_frist_raeumt_beim_naechsten_start_auf(self):
        w = self.wish(1); self.wish(2)
        self.go({"type": "wish_reject", "id": 1, "undo": True})
        remote._rejected.clear(); main._state["wishes"] = []
        remote.load_wishes()
        self.assertEqual([x["id"] for x in main._state["wishes"]], [2])
        async def _start():
            remote._resume_wishes()
            await asyncio.sleep(0.1)
        self.run_async(_start())
        self.assertEqual(self.trash, [w["path"]])
        self.assertEqual([x["id"] for x in json.loads(remote.core.WISHES_FILE.read_text("utf-8"))], [2])

    def test_eingereihter_titel_wird_nicht_weggeworfen(self):
        w = self.wish(1)
        self.go({"type": "wish_reject", "id": 1, "undo": True})
        main._state["queue"] = [{"path": w["path"]}]
        self.run_async(remote._drop_wish_file(w))
        self.assertEqual(self.trash, [])

    def test_waehrend_des_ladens_abgelehnt_bleibt_nichts_liegen(self):
        ziel = self.tmp / "neu.mp3"
        w = self.wish(1, status="neu", path=None)
        async def laden(url, fmt):
            await main.handle_message(FakeWS(), {"type": "wish_reject", "id": 1})
            ziel.write_bytes(b"x")
            return str(ziel)
        with mock.patch.object(remote.download, "run_download", laden):
            self.run_async(remote._process_wish(w))
        self.assertEqual(self.trash, [str(ziel)])


class RetryTest(PanelBase):

    def test_laedt_neu(self):
        self.wish(1, status="fehler", path=None, error="kaputt")
        async def laden(url, fmt):
            f = self.tmp / "da.mp3"; f.write_bytes(b"x")
            return str(f)
        async def nichts(*a, **k):
            pass
        with mock.patch.object(remote.download, "run_download", laden), \
             mock.patch.object(media, "_enrich_track", nichts):
            self.go({"type": "wish_retry", "id": 1}, wait=0.1)
        w = main._state["wishes"][0]
        self.assertEqual((w["status"], w["error"]), ("bereit", ""))

    def test_platte_noch_weg_laedt_nicht(self):
        self.wish(1, status="fehler", path="Q:/x.mp3")
        with mock.patch.object(library, "file_state", lambda p: ("platte", "Laufwerk Q:")), \
             mock.patch.object(remote.download, "run_download", side_effect=AssertionError):
            self.go({"type": "wish_retry", "id": 1}, wait=0.05)
        self.assertEqual(main._state["wishes"][0]["error"], "Laufwerk Q: ist nicht erreichbar")

    def test_nur_bei_fehler(self):
        self.wish(1, status="laedt", path=None)
        self.go({"type": "wish_retry", "id": 1})
        self.assertEqual(main._state["wishes"][0]["status"], "laedt")


class DoneTest(PanelBase):

    def test_erledigte_mit_stand(self):
        self.wish(1); self.wish(2); self.wish(3)
        main._state["queue"] = [{"path": "laeuft", "duration_sec": 100}]
        main._state["current_idx"] = 0
        self.go({"type": "wish_accept", "id": 1}, {"type": "wish_accept", "id": 2}, {"type": "wish_reject", "id": 3})
        main._state["queue"] = [t for t in main._state["queue"] if t.get("title") != "W2"]
        ws = self.go({"type": "get_wishes_done"})
        got = {x["title"]: x["state"] for x in ws.sent[-1]["items"]}
        self.assertEqual(got, {"W1": "queued", "W2": "removed", "W3": "rejected"})
