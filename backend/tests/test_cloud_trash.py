"""Cloud-Platzhalter (Nextcloud, OneDrive) und der Papierkorb. Windows loescht
Platzhalter sofort, ohne Papierkorb — 29.11.2026 bei 12 Dateien passiert."""
import os
import time
from unittest import mock

from synthimix import core, library, media
from tests.support import BackendTest, main


class Base(BackendTest):

    def setUp(self):
        super().setUp()
        self.cloud, self.trashed, self.told = set(), [], []

        def shell(paths):
            self.trashed += paths
            for p in paths:
                os.remove(p)
        for target, name, new in ((core, "cloud_only", lambda p: p in self.cloud),
                                  (library, "_shell_trash", shell),
                                  (library, "_not_in_bin", lambda paths, since: []),
                                  (core, "tell", self.told.append)):
            patcher = mock.patch.object(target, name, new)
            patcher.start()
            self.addCleanup(patcher.stop)

    def file(self, name, cloud=False):
        p = self.tmp / name
        p.write_bytes(b"x" * 10)
        if cloud:
            self.cloud.add(str(p))
        return str(p)


class CloudTrashTest(Base):

    def test_platzhalter_werden_vorher_geladen(self):
        p, reihenfolge = self.file("a.mp3", cloud=True), []

        def laden(path):
            reihenfolge.append("laden")
            self.assertTrue(os.path.exists(path))
            self.cloud.discard(path)
            return True
        with mock.patch.object(core, "fetch_local", laden):
            self.assertEqual(library._move_many_to_trash([p]), [])
        self.assertEqual((reihenfolge, self.trashed), (["laden"], [p]))

    def test_nicht_ladbar_bleibt_liegen(self):
        cloud, lokal = self.file("a.mp3", cloud=True), self.file("b.mp3")
        with mock.patch.object(core, "fetch_local", return_value=False):
            self.assertEqual(library._move_many_to_trash([cloud, lokal]), [cloud])
            self.assertFalse(library._move_to_trash(cloud))
        self.assertEqual(self.trashed, [lokal])
        self.assertTrue(os.path.exists(cloud))

    def test_lokale_dateien_werden_nicht_extra_gelesen(self):
        with mock.patch.object(core, "fetch_local", side_effect=AssertionError("unnoetig")):
            self.assertTrue(library._move_to_trash(self.file("a.mp3")))

    def test_geladen_zaehlt_nur_wenn_danach_lokal(self):
        p = self.file("a.mp3", cloud=True)
        self.assertFalse(core.fetch_local(p))            # gelesen, aber weiter Platzhalter
        self.cloud.clear()
        self.assertTrue(core.fetch_local(p))
        self.assertFalse(core.fetch_local(str(self.tmp / "fehlt.mp3")))


class WarnTest(Base):

    def test_warnung_wenn_nicht_im_papierkorb(self):
        ps = [self.file(f"{i}.mp3") for i in range(7)]
        with mock.patch.object(library, "_not_in_bin", lambda paths, since: list(paths)):
            self.assertEqual(library._move_many_to_trash(ps), [])
            self.assertEqual(len(self.told), 1)
            m = self.told[0]
            self.assertEqual((m["type"], m["count"], len(m["names"])), ("trash_warning", 7, 5))
            library._move_many_to_trash([self.file("still.part")], True)     # Hintergrund: nur Protokoll
        self.assertEqual(len(self.told), 1)

    def test_keine_warnung_wenn_alles_da_ist(self):
        library._move_to_trash(self.file("a.mp3"))
        self.assertEqual(self.told, [])


class BinLookupTest(BackendTest):
    """Liest nachgebaute Papierkorb-Eintraege, nicht den echten Papierkorb."""

    def setUp(self):
        super().setUp()
        self.bin = self.tmp / "Papierkorb"
        self.user = self.bin / "S-1-5-21"
        self.user.mkdir(parents=True)

    def entry(self, key, path, version=2, content=True, age=0):
        name = (path + "\0").encode("utf-16-le")
        head = version.to_bytes(8, "little") + bytes(16)
        info = self.user / f"$I{key}.mp3"
        info.write_bytes(head + (len(path) + 1).to_bytes(4, "little") + name if version == 2 else head + name.ljust(520, b"\0"))
        if content:
            (self.user / f"$R{key}.mp3").write_bytes(b"x")
        t = time.time() - age
        os.utime(info, (t, t))

    def lost(self, *paths):
        return library._not_in_bin(list(paths), time.time(), [self.bin])

    def test_gefunden_beide_formate_und_umlaute(self):
        a, b = str(self.tmp / "Für \U0001F399 Elise.mp3"), str(self.tmp / "Alt.mp3")
        self.entry("A", a)
        self.entry("B", b.upper(), version=1)            # Gross/klein ist Windows egal
        self.assertEqual(self.lost(a, b), [])

    def test_fehlend_ohne_inhalt_oder_alt(self):
        ps = [str(self.tmp / f"{n}.mp3") for n in ("weg", "leer", "alt")]
        self.entry("L", ps[1], content=False)
        self.entry("O", ps[2], age=3600)                 # frueher geloeschte Datei gleichen Namens
        self.assertEqual(self.lost(*ps), ps)

    def test_laufwerk_ohne_papierkorb(self):
        p = str(self.tmp / "a.mp3")
        self.assertEqual(library._not_in_bin([p], time.time(), [self.tmp / "gibt-es-nicht"]), [p])
        self.assertEqual(self.lost(), [])


class BackgroundTest(Base):

    def setUp(self):
        super().setUp()
        for d in (media._wf_failed, media._wf_wanted, media._ahead_enriched):
            d.clear()

    def test_bibliothek_laedt_nichts_aus_der_cloud(self):
        lokal, cloud = self.file("l.mp3"), self.file("c.mp3", cloud=True)
        main._state["library"] = [{"path": cloud}, {"path": lokal}]
        self.assertEqual(media._wf_library_todo(), [lokal])

    def test_mono_pruefung_liest_keine_platzhalter(self):
        cloud = self.file("c.mp3", cloud=True)
        main._state["library"] = [{"path": cloud, "lufs": -8}]
        with mock.patch.object(media, "_channels_sync", side_effect=AssertionError("gelesen")):
            self.run_async(media._loud_mono_once())
        self.assertNotIn("loud_rev", main._state["library"][0])          # spaeter, wenn lokal

    def test_warteschlange_wird_trotzdem_vorbereitet(self):
        cloud = self.file("c.mp3", cloud=True)
        main._state["queue"] = [{"path": cloud, "lufs": -9}]
        with mock.patch.object(media, "_waveform_sync", lambda *a: [0.5] * 1000):
            self.assertTrue(self.run_async(media._wf_ahead_once()))
        self.assertEqual(len(media._wf_cached(cloud)), 1000)
