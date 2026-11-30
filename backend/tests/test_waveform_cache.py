"""Waveform: mit numpy gerechnet, auf der Platte gemerkt, eigener Thread-Pool."""
import asyncio
import time
from unittest import mock

from synthimix import media
from tests.support import BackendTest, main


class WaveformCacheTest(BackendTest):

    def test_gemerkt_ueber_neustart(self):
        p = self.make_audio(self.tmp / "t.mp3", seconds=4, tones=[(220, 0.5)])
        a = self.run_async(main.compute_waveform(str(p)))
        self.assertEqual(len(a), 1000)
        self.assertAlmostEqual(max(a), 1.0, places=2)
        self.run_async(__import__("asyncio").sleep(0))
        main._save_wf_cache()
        self.assertTrue(main._wf_cache_file().exists())
        # "Neustart": Speicher leer, Datei wird nicht mehr gelesen
        main._wf_cache.clear()
        main._wf_disk = None
        keep = main._waveform_sync
        main._waveform_sync = lambda *a: self.fail("haette aus dem Speicher kommen sollen")
        try:
            b = self.run_async(main.compute_waveform(str(p)))
        finally:
            main._waveform_sync = keep
        self.assertEqual(len(b), 1000)
        self.assertLess(max(abs(x - y) for x, y in zip(a, b)), 1 / 255 + 1e-9)

    def test_geaenderte_datei_rechnet_neu(self):
        p = self.make_audio(self.tmp / "t.mp3", seconds=4, tones=[(220, 0.5)])
        k1 = main._wf_key(str(p))
        self.make_audio(p, seconds=6, tones=[(330, 0.5)])
        self.assertNotEqual(k1, main._wf_key(str(p)))


class WaveformAheadTest(BackendTest):

    def setUp(self):
        super().setUp()
        for d in (media._wf_wanted, media._wf_running, media._wf_failed, media._ahead_enriched):
            d.clear()
        self.calls = []

    def tearDown(self):
        for d in (media._wf_wanted, media._wf_failed, media._ahead_enriched):
            d.clear()
        super().tearDown()

    def _fake(self, path, bars, flags=0):
        self.calls.append((path, flags))
        time.sleep(0.15)
        return [0.5] * bars

    def _file(self, name):
        p = self.tmp / name
        p.write_bytes(b"x")
        return str(p)

    def test_gleichzeitige_anfragen_rechnen_nur_einmal(self):
        p = self._file("a.mp3")

        async def drei():
            return await asyncio.gather(*(media.compute_waveform(p) for _ in range(3)))
        with mock.patch.object(media, "_waveform_sync", self._fake):
            r = self.run_async(drei())
        self.assertEqual(len(self.calls), 1)
        self.assertEqual([len(x) for x in r], [1000] * 3)

    def test_uebersprungene_titel_werden_nicht_gerechnet(self):
        files = [self._file(f"{i}.mp3") for i in range(8)]

        async def klicken():
            for f in files:
                media._wf_wanted["waveform"] = f
                asyncio.ensure_future(media.compute_waveform(f))
                await asyncio.sleep(0.005)
            return await media.compute_waveform(files[-1])
        with mock.patch.object(media, "_waveform_sync", self._fake):
            self.assertEqual(len(self.run_async(klicken())), 1000)
        self.assertIn(files[-1], [c[0] for c in self.calls])
        self.assertLessEqual(len(self.calls), 3)                 # 2 liefen schon, der Rest entfaellt
        self.assertEqual(media._wf_failed, set())

    def test_warteschlange_wird_vorbereitet(self):
        files = [self._file(f"{i}.mp3") for i in range(media._WF_AHEAD + 3)]
        main._state["queue"] = [{"path": f, "lufs": -9} for f in files]
        main._state["current_idx"] = 1

        async def alle():
            n = 0
            while await media._wf_ahead_once():
                n += 1
            return n
        with mock.patch.object(media, "_waveform_sync", self._fake):
            self.assertEqual(self.run_async(alle()), media._WF_AHEAD)
        self.assertEqual([c[0] for c in self.calls], files[1:1 + media._WF_AHEAD])
        self.assertTrue(all(c[1] == media._BELOW_NORMAL for c in self.calls))

    def test_neuer_titel_wird_vorab_gemessen(self):
        main._state["queue"] = [{"path": self._file("neu.mp3"), "lufs": -99}]
        with mock.patch.object(media, "_enrich_track", mock.AsyncMock()) as en, \
                mock.patch.object(media, "_waveform_sync", self._fake):
            self.assertTrue(self.run_async(media._wf_ahead_once()))
            self.run_async(media._wf_ahead_once())
        en.assert_awaited_once()                                 # auch ohne Ergebnis nur einmal

    def test_unlesbares_nur_einmal(self):
        main._state["queue"] = [{"path": self._file("kaputt.mp3"), "lufs": -9}]
        with mock.patch.object(media, "_waveform_sync", lambda *a: []):
            self.assertTrue(self.run_async(media._wf_ahead_once()))
            self.assertFalse(self.run_async(media._wf_ahead_once()))

    def test_bibliothek_nur_fehlende(self):
        a, b = self._file("a.mp3"), self._file("b.mp3")
        main._state["library"] = [{"path": a}, {"path": b}, {"path": str(self.tmp / "weg.mp3")},
                                  {"path": self._file("c.mp3"), "missing": True}]
        media._wf_remember(a, [0.5] * 1000, mem=False)
        self.assertNotIn(a, media._wf_cache)
        self.assertEqual(media._wf_library_todo(), [b])

    def test_beim_messen_entsteht_die_waveform_mit(self):
        p = str(self.make_audio(self.tmp / "t.mp3", seconds=8, tones=[(220, 0.5)]))
        einzeln = media._waveform_sync(p, 1000)
        media._measure_loudness_sync(p)
        with mock.patch.object(media, "_waveform_sync", lambda *a: self.fail("ist schon da")):
            mit = self.run_async(media.compute_waveform(p))
        self.assertLess(max(abs(x - y) for x, y in zip(einzeln, mit)), 0.01)


class MonoLoudnessTest(BackendTest):

    def _mono(self, name):
        import subprocess
        from synthimix import core
        p = str(self.tmp / name)
        subprocess.run([core.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=1000:d=8:r=48000,volume=-6dB",
                        "-ac", "1", p], check=True)
        # Derselbe Pegel auf beiden Kanaelen — so kommt Mono aus zwei Boxen
        st = str(self.tmp / ("st_" + name))
        subprocess.run([core.FFMPEG, "-y", "-v", "error", "-i", p, "-af", "pan=stereo|c0=c0|c1=c0", st], check=True)
        return p, st

    def test_mono_zaehlt_wie_auf_zwei_boxen(self):
        mono, stereo = self._mono("m.wav")
        self.assertAlmostEqual(media._measure_loudness_sync(mono)[0], media._measure_loudness_sync(stereo)[0], delta=0.15)

    def test_alte_mono_werte_werden_einmal_korrigiert(self):
        mono, stereo = self._mono("m.wav")
        richtig = media._measure_loudness_sync(mono)[0]
        main._state["library"] = [{"path": mono, "lufs": richtig - 3}, {"path": stereo, "lufs": -5.5},
                                  {"path": str(self.tmp / "weg.mp3"), "lufs": -8}]
        main._state["queue"] = [{"path": mono, "lufs": richtig - 3}]
        self.run_async(media._loud_mono_once())
        m, s, weg = main._state["library"]
        self.assertAlmostEqual(m["lufs"], richtig, delta=0.05)
        self.assertAlmostEqual(main._state["queue"][0]["lufs"], richtig, delta=0.05)
        self.assertEqual((s["lufs"], s["loud_rev"]), (-5.5, media._LOUD_REV))     # Stereo unberuehrt
        self.assertNotIn("loud_rev", weg)                                          # Platte ab: spaeter
        with mock.patch.object(media, "_measure_loudness_sync", lambda *a: self.fail("nur einmal")):
            self.run_async(media._loud_mono_once())
