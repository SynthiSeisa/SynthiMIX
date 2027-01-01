"""Rueckgaengig in der Warteschlange: entfernte Titel kommen an ihre Stelle
zurueck, der laufende Titel bleibt der laufende."""
from tests.support import BackendTest, FakeWS, main
from synthimix import queue_undo


class RueckgaengigTest(BackendTest):

    def setUp(self):
        super().setUp()
        queue_undo._stack.clear()

    def _start(self, namen, laufend):
        main._state["queue"] = [{"path": p, "title": p} for p in namen]
        main._state["current_idx"] = laufend
        main._state["playing"] = True

    def _do(self, typ, **kw):
        self.run_async(main.handle_message(FakeWS(), {"type": typ, **kw}))

    def _stand(self):
        q, ci = main._state["queue"], main._state["current_idx"]
        return "".join(t["path"] for t in q), (q[ci]["path"] if 0 <= ci < len(q) else None)

    def test_einzelner_titel(self):
        self._start("abcd", 2)
        self._do("queue_remove", index=0)
        self.assertEqual(self._stand(), ("bcd", "c"))
        self._do("queue_undo")
        self.assertEqual(self._stand(), ("abcd", "c"))

    def test_mehrere_sind_ein_schritt(self):
        self._start("abcdef", 3)
        self._do("queue_remove", indices=[1, 4, 2, 4, 99, "x"])
        self.assertEqual(self._stand(), ("adf", "d"))
        self._do("queue_undo")
        self.assertEqual(self._stand(), ("abcdef", "d"))

    def test_mehrmals_zurueck(self):
        self._start("abcd", 0)
        self._do("queue_remove", index=1)
        self._do("queue_remove", index=1)
        self._do("queue_undo")
        self.assertEqual(self._stand(), ("acd", "a"))
        self._do("queue_undo")
        self.assertEqual(self._stand(), ("abcd", "a"))
        self._do("queue_undo")                      # nichts mehr da: kein Fehler
        self.assertEqual(self._stand(), ("abcd", "a"))

    def test_laufender_titel(self):
        self._start("abc", 1)
        self._do("queue_remove", index=1)
        self.assertEqual(self._stand(), ("ac", "a"))
        self._do("queue_undo")
        self.assertEqual(self._stand(), ("abc", "b"))

    def test_laufender_titel_inzwischen_laeuft_ein_anderer(self):
        self._start("abc", 1)
        self._do("queue_remove", index=1)
        main._state["current_idx"] = 1              # "c" laeuft jetzt
        self._do("queue_undo")
        self.assertEqual(self._stand(), ("abc", "c"))

    def test_leeren_und_neues_bleibt(self):
        self._start("abc", 1)
        self._do("queue_clear")
        self.assertEqual(self._stand(), ("", None))
        self._do("queue_undo")
        self.assertEqual(self._stand(), ("abc", "b"))
        self._do("queue_clear")
        main._state["queue"].append({"path": "x", "title": "x"})
        main._state["current_idx"] = 0
        self._do("queue_undo")
        self.assertEqual(self._stand(), ("abcx", "x"))

    def test_gespielte_und_doppelte(self):
        self._start("abca", 1)
        main._state["queue"][0]["played"] = True
        self._do("queue_remove_played")
        self.assertEqual(self._stand(), ("bca", "b"))
        self._do("queue_undo")
        self._do("queue_remove_duplicates")
        self.assertEqual(self._stand(), ("abc", "b"))
        self._do("queue_undo")
        self.assertEqual(self._stand(), ("abca", "b"))

    def test_abspielen_nach_dem_start_zaehlt(self):
        self._start("ab", 0)
        main._state["playing"] = False
        main._state["library"] = [{"path": "a", "title": "a", "artist": "K"}]
        main._state["play_log"] = []
        self._do("resume")
        self.assertTrue(main._state["queue"][0]["played"])
        self.assertEqual(main._state["library"][0]["play_count"], 1)
        self.assertEqual(main._state["play_log"][0]["artist"], "K")
        self._do("pause")
        self._do("resume")                          # Weiter nach Pause zaehlt nicht nochmal
        self.assertEqual(len(main._state["play_log"]), 1)
