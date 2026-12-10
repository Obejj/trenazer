"""Testi popravkov 10. 12. 2026: izbira Zaključi/Nadaljuj ob koncu, pisk zadnjih 5 s, ciljna moč pod minimumom,
nižje ogrevanje v knjižnici in podatki za mini okno."""
import asyncio
import io
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

KOREN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOREN))
os.environ.setdefault("ELITE_TRAINER_SECRETS", tempfile.mkdtemp())

from elite_trainer import ble, knjiznica, workouts as W  # noqa: E402
from elite_trainer.fitzapis import preveri_fit, zapisi_fit  # noqa: E402
from elite_trainer.sim import LazenSkener, Simulacija  # noqa: E402
from elite_trainer.voznja import Voznik  # noqa: E402

sys.path.insert(0, str(KOREN / "tests"))
from test_novo import LazenTrenazer  # noqa: E402


async def _pocakaj(pogoj, cas=10.0):
    konec = asyncio.get_running_loop().time() + cas
    while not pogoj():
        if asyncio.get_running_loop().time() > konec:
            raise AssertionError("časovna omejitev")
        await asyncio.sleep(0.01)


def _voznik(trening, tr, **kw):
    kw.setdefault("potrdi_konec", True)
    return Voznik(trening, 200, tr, None, pospesek=500, izhod=io.StringIO(), interaktivno=False, tipkovnica=False,
                  samodejni_zacetek=False, **kw)


class TestKonecInNadaljevanje(unittest.IsolatedAsyncioTestCase):
    async def test_konec_treninga_caka_na_zakljuci(self):
        tr = LazenTrenazer()
        v = _voznik(W.Trening("T", W.parse_kompaktno("30s 100W; 30s 150W")), tr)
        naloga = asyncio.ensure_future(v.pozeni())
        await _pocakaj(lambda: v.ceka_odlocitev)
        self.assertFalse(naloga.done(), "vožnja se ne sme končati sama")
        self.assertTrue(v.stanje["konec_cakanje"])
        self.assertFalse(v.stanje["konec_predcasno"])
        self.assertFalse(v.zakljucil)
        n = len(v.voznja.vzorci)
        await asyncio.sleep(0.3)
        self.assertEqual(len(v.voznja.vzorci), n, "med čakanjem se ne snema")
        v.zakljuci()
        r = await naloga
        self.assertTrue(v.zakljucil)
        self.assertEqual(len(r.vzorci), 60)
        self.assertEqual(r.premori, [], "čakanje na odločitev ni premor v posnetku")
        self.assertTrue(tr.ustavljen)

    async def test_nadaljuj_po_koncu_treninga_je_prosta_voznja(self):
        tr = LazenTrenazer()
        v = _voznik(W.Trening("T", W.parse_kompaktno("30s 100W")), tr)
        naloga = asyncio.ensure_future(v.pozeni())
        await _pocakaj(lambda: v.ceka_odlocitev)
        await asyncio.sleep(0.2)                 # uporabnik malo razmišlja → to je premor
        v.nadaljuj_voznjo()
        await _pocakaj(lambda: not v.ceka_odlocitev and len(v.voznja.vzorci) > 45)
        self.assertTrue(v.nadaljevanje)
        self.assertTrue(v.stanje["prosta"])
        self.assertFalse(naloga.done())
        self.assertEqual(tr.vrsta, "naklon")      # prosta vožnja (naklon 0 %), ne ERG
        # še enkrat na konec in zaključi
        v.zunanje_tipke.append("\x03")
        await _pocakaj(lambda: v.ceka_odlocitev)
        self.assertTrue(v.stanje["konec_predcasno"])
        v.zakljuci()
        r = await naloga
        self.assertGreater(len(r.vzorci), 45)
        self.assertEqual(len(r.premori), 1)
        a, b = r.premori[0]
        self.assertGreaterEqual(b, a)
        # časi vzorcev so naraščajoči in se ne prekrivajo s premorom
        ts = [x.ts for x in r.vzorci]
        self.assertEqual(ts, sorted(ts))
        self.assertEqual([x.ts for x in r.vzorci if a <= x.ts < b], [])
        self.assertEqual(len(r.krogi), 2)         # trening + nadaljevanje
        with tempfile.TemporaryDirectory() as d:
            info = preveri_fit(zapisi_fit(r, Path(d) / "x.fit"))
        self.assertEqual(info["zapisov"], len(r.vzorci))

    async def test_gumb_konec_in_nadaljuj_vrne_v_isti_korak(self):
        tr = LazenTrenazer()
        v = _voznik(W.Trening("T", W.parse_kompaktno("60s 100W; 60s 200W")), tr)
        naloga = asyncio.ensure_future(v.pozeni())
        await _pocakaj(lambda: len(v.voznja.vzorci) > 80 if v.voznja else False)
        v.zunanje_tipke.append("\x03")
        await _pocakaj(lambda: v.ceka_odlocitev)
        self.assertTrue(v.stanje["konec_predcasno"])
        self.assertEqual(v.stanje["idx"], 1)
        v.nadaljuj_voznjo()
        await _pocakaj(lambda: not v.ceka_odlocitev)
        self.assertFalse(v.koncano_predcasno)
        await _pocakaj(lambda: v.ceka_odlocitev)  # trening se izteče do konca in spet čaka na odločitev
        self.assertFalse(v.stanje["konec_predcasno"])
        v.zakljuci()
        r = await asyncio.wait_for(naloga, 5)
        self.assertEqual(len(r.vzorci), 120)      # nič ni izpadlo, nič se ni podvojilo
        self.assertEqual(len(r.premori), 1)
        self.assertEqual([k.do - k.od for k in r.krogi], [60, 60])

    async def test_zapiranje_aplikacije_ne_caka_in_ne_objavi(self):
        tr = LazenTrenazer()
        v = _voznik(W.Trening("T", W.parse_kompaktno("5m 100W")), tr)
        naloga = asyncio.ensure_future(v.pozeni())
        await _pocakaj(lambda: v.voznja is not None and len(v.voznja.vzorci) > 10)
        v.zapri()
        r = await asyncio.wait_for(naloga, 5)
        self.assertFalse(v.zakljucil)
        self.assertGreater(len(r.vzorci), 10)

    async def test_brez_potrditve_staro_obnasanje(self):
        tr = LazenTrenazer()
        v = _voznik(W.Trening("T", W.parse_kompaktno("20s 100W")), tr, potrdi_konec=False)
        r = await asyncio.wait_for(v.pozeni(), 10)
        self.assertEqual(len(r.vzorci), 20)


class TestPisk(unittest.IsolatedAsyncioTestCase):
    async def _poteki(self, besedilo, **kw):
        tr = LazenTrenazer()
        piski = []
        v = _voznik(W.Trening("T", W.parse_kompaktno(besedilo)), tr, potrdi_konec=False,
                    pisk=lambda p: piski.append((len(v.voznja.vzorci), p)), **kw)
        await asyncio.wait_for(v.pozeni(), 20)
        return piski

    async def test_pet_piskov_pred_koncem_vsakega_koraka(self):
        piski = await self._poteki("20s 100W; 12s 150W")
        self.assertEqual([p for _, p in piski], [5, 4, 3, 2, 1, 5, 4, 3, 2, 1])
        # piski so ob vzorcih 15..19 prvega in 27..31 drugega koraka (vsak na svojo sekundo)
        self.assertEqual([n for n, _ in piski], [15, 16, 17, 18, 19, 27, 28, 29, 30, 31])

    async def test_kratek_korak_ne_piska_vec_kot_ima_sekund(self):
        piski = await self._poteki("3s 100W; 10s 120W")
        self.assertEqual([p for _, p in piski], [2, 1, 5, 4, 3, 2, 1])

    async def test_ni_piska_v_prosti_voznji_in_ko_je_izklopljen(self):
        tr = LazenTrenazer()
        piski = []
        v = _voznik(W.Trening("T", [W.Korak(W.PROSTO, 12 * 3600, naklon=0)]), tr, potrdi_konec=False,
                    prosta=True, pisk=piski.append)
        self.assertIsNone(v._preostalo_za_pisk(v.koraki[0], 12 * 3600 - 3))
        v2 = _voznik(W.Trening("T", W.parse_kompaktno("10s 100W")), tr, potrdi_konec=False, pisk=piski.append)
        v2.pisk_vklopljen = False
        await asyncio.wait_for(v2.pozeni(), 10)
        self.assertEqual(piski, [])

    async def test_ni_piska_med_premorom(self):
        tr = LazenTrenazer()
        piski = []
        v = _voznik(W.Trening("T", W.parse_kompaktno("30s 100W")), tr, potrdi_konec=False, pisk=piski.append,
                    skript_tipk={5: "p", 8: "p"})
        await asyncio.wait_for(v.pozeni(), 10)
        self.assertEqual(piski, [5, 4, 3, 2, 1])


class TestCiljnaMoc(unittest.IsolatedAsyncioTestCase):
    async def _trenazer(self, **kw):
        sim = Simulacija(pospesek=100, **kw)
        sporocila = []
        tr = ble.FtmsTrenazer("", ["SUITO"], odjemalec=sim.tovarna_trenazerja, skener=LazenSkener,
                              obvesti=sporocila.append, zamik_obnove=0.02)
        assert await tr.povezi(1)
        return sim, tr, sporocila

    def _moci(self, sim):
        return [struct.unpack("<h", u[1:])[0] for u in sim.suito.ukazi if u[0] == 0x05]

    async def test_cilj_80_ni_dvignjen_na_javljeni_minimum(self):
        # trenažer javi minimum 100 W (prej je to cilj 80 W tiho spremenilo v 100 W)
        sim, tr, _ = await self._trenazer(min_moc=100)
        self.assertEqual(await tr.nastavi_moc(80), 0x01)
        self.assertEqual(self._moci(sim), [80])
        self.assertEqual(tr.min_moc_javljen, 100)
        await tr.prekini()

    async def test_nizki_cilji_gredo_skozi(self):
        sim, tr, _ = await self._trenazer(min_moc=0)
        for w in (50, 60, 80, 1200):
            await tr.nastavi_moc(w)
        self.assertEqual(self._moci(sim), [50, 60, 80, 900])    # navzgor omejeno na 900 W (največ trenažerja)
        await tr.prekini()

    async def test_zavrnitev_pod_minimumom_se_javi(self):
        sim, tr, sporocila = await self._trenazer(min_moc=100, zavrni_pod_min=True)
        rez = await tr.nastavi_moc(80)
        self.assertEqual(rez, 0x01)
        self.assertEqual(self._moci(sim), [80, 100])            # poskus z 80 W, nato najnižja sprejeta
        self.assertTrue(any("ne sprejme ciljne moči 80 W" in s for s in sporocila), sporocila)
        n = len(sporocila)
        await tr.nastavi_moc(80)
        self.assertEqual(len(sporocila), n, "opozorilo se ne ponavlja")
        await tr.prekini()


class TestNizkaMoc(unittest.IsolatedAsyncioTestCase):
    async def test_opozorilo_ko_trenazer_drzi_nad_nizkim_ciljem(self):
        tr = LazenTrenazer()
        orig = type(tr).podatki.fget
        # trenažer »ne gre pod 100 W«: pri cilju 80 W kaže 105 W
        type(tr).podatki = property(lambda self: (lambda p: (setattr(p, "moc", max(p.moc, 105)), p)[1])(orig(self)))
        try:
            v = _voznik(W.Trening("T", W.parse_kompaktno("60s 80W; 30s 200W")), tr, potrdi_konec=False)
            await asyncio.wait_for(v.pozeni(), 10)
        finally:
            type(tr).podatki = property(orig)
        opozorila = [s for s in v.sporocila if "najnižji možni upor" in s] + \
                    [s for s in v.izhod.getvalue().splitlines() if "najnižji možni upor" in s]
        self.assertEqual(len(opozorila), 1, opozorila)
        self.assertIn("Cilj je 80 W", opozorila[0])


class TestOgrevanje(unittest.TestCase):
    def test_ogrevanje_v_knjiznici_se_zacne_nizko(self):
        ftp = 200
        for tid, t in knjiznica.vsi():
            prvi = t.koraki[0]
            if prvi.tip == W.RAMPA and "grevanje" in prvi.ime:
                self.assertLessEqual(prvi.od.vati(ftp), 62, f"{tid}: ogrevanje se začne pri {prvi.od.vati(ftp)} W")

    def test_primeri_v_treningih(self):
        for p, t, napaka in W.seznam_treningov(KOREN / "treningi"):
            self.assertFalse(napaka)
            if t.koraki[0].tip == W.RAMPA:
                self.assertLessEqual(t.koraki[0].od.vati(200), 62, p.name)


if __name__ == "__main__":
    unittest.main()
