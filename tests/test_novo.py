"""Testi novih funkcij (dec. 2026): fizika hitrosti, FTP testi, 5 s samodejni začetek, ±5 W, intervali,
cone, knjižnica treningov, pošiljanje ciljne moči (rampe/ogrevanje)."""
import asyncio
import io
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

KOREN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOREN))
os.environ.setdefault("ELITE_TRAINER_SECRETS", tempfile.mkdtemp())

from elite_trainer import fizika, ftp_test, knjiznica, workouts as W  # noqa: E402
from elite_trainer.fitzapis import preveri_fit, zapisi_fit  # noqa: E402
from elite_trainer.voznja import Voznik  # noqa: E402


# ------------------------------------------------------------------ lažen trenažer (brez Bluetootha)
class LazenTrenazer:
    """Moč sledi zadnjemu cilju (ERG). `vzorec_gonjenja(i)` -> True/False pove, ali kolesar goni pri i-tem branju."""

    def __init__(self, vzorec_gonjenja=None, odgovor=0x01, moc_prosto=250):
        self.povezan = True
        self.ukazi: list[tuple[str, float, int]] = []    # (vrsta, vrednost, branje)
        self.branj = 0
        self.cilj = 0
        self.vrsta = "moc"
        self.vzorec = vzorec_gonjenja or (lambda i: True)
        self.odgovor = odgovor
        self.moc_prosto = moc_prosto
        self.ustavljen = False

    @property
    def podatki(self):
        self.branj += 1
        goni = self.vzorec(self.branj)
        moc = (self.cilj if self.vrsta == "moc" else self.moc_prosto) if goni else 0
        return SimpleNamespace(moc=moc, kadenca=90 if goni else 0, srcni_utrip=140 if goni else None,
                               cas=time.monotonic())

    async def _zapisi(self, vrsta, v):
        self.ukazi.append((vrsta, v, self.branj))
        self.vrsta, self.cilj = vrsta, v
        odg = self.odgovor(len(self.ukazi)) if callable(self.odgovor) else self.odgovor
        return odg

    async def nastavi_moc(self, w):
        return await self._zapisi("moc", w)

    async def nastavi_naklon(self, n):
        return await self._zapisi("naklon", n)

    async def nastavi_upor(self, u):
        return await self._zapisi("upor", u)

    async def premor(self):
        pass

    async def nadaljuj(self):
        pass

    async def ustavi(self):
        self.ustavljen = True


def vozi(trening, tr, *, skript=None, zunanje=None, samodejni=True, masa=70 + 8, prosta=False, ftp=200):
    v = Voznik(trening, ftp, tr, None, pospesek=2000, izhod=io.StringIO(), interaktivno=False,
               skript_tipk=skript, tipkovnica=False, masa=masa, samodejni_zacetek=samodejni, prosta=prosta)
    for ch in zunanje or []:
        v.zunanje_tipke.append(ch)
    r = asyncio.run(v.pozeni())
    return r, v


def moci(tr):
    return [x[1] for x in tr.ukazi if x[0] == "moc"]


# ------------------------------------------------------------------ fizika
class TestFizika(unittest.TestCase):
    def test_enacba_in_robni_primeri(self):
        m = 70 + 8
        for p in (50, 120, 200, 350, 800):
            v = fizika.hitrost_iz_moci(p, m)
            ostanek = v * (0.004 * m * 9.81 + 0.5 * 1.225 * 0.32 * v * v) - 0.97 * p
            self.assertAlmostEqual(ostanek, 0, places=6)
        self.assertEqual(fizika.hitrost_iz_moci(0, m), 0)
        self.assertEqual(fizika.hitrost_iz_moci(-20, m), 0)
        self.assertEqual(fizika.hitrost_iz_moci(None, m), 0)
        # 200 W, rider 70 kg + bike 8 kg, flat road
        self.assertAlmostEqual(fizika.hitrost_iz_moci(200, m) * 3.6, 34.0, delta=0.3)

    def test_monotono_naklon_masa(self):
        m = 70 + 8
        hitrosti = [fizika.hitrost_iz_moci(p, m) for p in range(10, 600, 10)]
        self.assertEqual(hitrosti, sorted(hitrosti))
        self.assertLess(fizika.hitrost_iz_moci(200, m, 5), fizika.hitrost_iz_moci(200, m, 0))
        self.assertLess(fizika.hitrost_iz_moci(200, 110), fizika.hitrost_iz_moci(200, 70))
        # strm naklon navzgor: enačba z naklonom
        v = fizika.hitrost_iz_moci(250, m, 8)
        th = __import__("math").atan(0.08)
        ostanek = v * (0.004 * m * 9.81 * __import__("math").cos(th) + m * 9.81 * __import__("math").sin(th)
                       + 0.5 * 1.225 * 0.32 * v * v) - 0.97 * 250
        self.assertAlmostEqual(ostanek, 0, places=6)

    def test_skupna_masa(self):
        self.assertEqual(fizika.skupna_masa({"teza_kg": 70}), 70 + 8)
        self.assertEqual(fizika.skupna_masa({"teza_kg": 70, "masa_kolesa_kg": 10}), 80)

    def test_hitrost_in_razdalja_v_fit(self):
        t = W.Trening("T", W.parse_kompaktno("2m 200W"))
        tr = LazenTrenazer()
        v, _ = vozi(t, tr, samodejni=False)
        pricakovana = fizika.hitrost_iz_moci(200, 70 + 8)
        self.assertTrue(all(abs(x.hitrost - pricakovana) < 1e-9 for x in v.vzorci if x.moc == 200))
        self.assertAlmostEqual(v.vzorci[-1].razdalja, sum(x.hitrost for x in v.vzorci), places=6)
        with tempfile.TemporaryDirectory() as d:
            info = preveri_fit(zapisi_fit(v, Path(d) / "a.fit"))
        self.assertAlmostEqual(info["razdalja_m"], v.vzorci[-1].razdalja, delta=1.0)


# ------------------------------------------------------------------ FTP testi
class TestFtpTest(unittest.TestCase):
    def test_ramp(self):
        m = [100] * 120 + [300] * 60 + [250] * 30
        self.assertEqual(ftp_test.najboljse_povprecje(m, 60), 300)
        self.assertAlmostEqual(ftp_test.ftp_iz_ramp(m), 225)
        r = ftp_test.izracunaj("ramp", m, [])
        self.assertEqual((r["ftp"], r["osnova_w"]), (225, 300))
        self.assertIsNone(ftp_test.ftp_iz_ramp([200] * 30))
        # ogrevanje (tudi z visoko močjo) ne sme vplivati, če so podani testni bloki
        ogrev = [400] * 180
        bloki = [([200] * 60, 60), ([300] * 60, 60)]
        r = ftp_test.izracunaj("ramp", ogrev + bloki[0][0] + bloki[1][0], bloki)
        self.assertEqual((r["ftp"], r["osnova_w"]), (round(0.75 * 300), 300))
        self.assertIsNone(ftp_test.izracunaj("ramp", [200] * 30, [([200] * 30, 60)]))

    def test_20_in_8(self):
        self.assertAlmostEqual(ftp_test.ftp_iz_20([250] * 1200), 237.5)
        self.assertAlmostEqual(ftp_test.ftp_iz_8([260] * 480, [240] * 480), 225)
        self.assertEqual(ftp_test.izracunaj("20min", [], [([250] * 1200, 1200)])["ftp"], 238)
        self.assertEqual(ftp_test.izracunaj("8min", [], [([260] * 480, 480), ([240] * 480, 480)])["ftp"], 225)
        # nedokončan blok (manj kot 90 %) -> ni rezultata
        self.assertIsNone(ftp_test.izracunaj("20min", [], [([250] * 600, 1200)]))
        self.assertIsNone(ftp_test.izracunaj("8min", [], [([260] * 480, 480)]))

    def test_ftp_test_med_voznjo(self):
        ks = [{"tip": "stalno", "trajanje": "30s", "moc": "50%"},
              {"tip": "prosto", "trajanje": "20s", "naklon": 1, "test": True, "ime": "FTP test"},
              {"tip": "stalno", "trajanje": "10s", "moc": "50%"}]
        t = W.Trening("Test", [W.korak_iz_slovarja(k) for k in ks], test="20min")
        v, voz = vozi(t, LazenTrenazer(moc_prosto=250), samodejni=False)
        self.assertEqual(v.ftp_test["ftp"], round(0.95 * 250))
        self.assertEqual(v.ftp_test["vrsta"], "20min")


# ------------------------------------------------------------------ samodejni začetek in ciljna moč
class TestZacetekInCilji(unittest.TestCase):
    def test_5s_samodejni_zacetek_s_ponastavitvijo(self):
        # gonjenje pri branjih 1–3, premor pri 4, nato neprekinjeno → začetek po branju 9
        t = W.Trening("T", W.parse_kompaktno("ramp 1m 50W-150W"))
        tr = LazenTrenazer(lambda i: i != 4)
        v, voz = vozi(t, tr)
        self.assertFalse(voz.preklicano)
        self.assertEqual(len(v.vzorci), 60)            # snemanje šele po začetku: točno trajanje treninga
        prvo = tr.ukazi[0]
        self.assertEqual(prvo[0], "moc")
        self.assertEqual(prvo[2], 0)                   # prvi (nizek) cilj poslan PRED prvim branjem
        self.assertEqual(prvo[1], 51)                  # začetek rampe (50 W + 0,5 s), ne končna moč
        zacetni = [u for u in tr.ukazi if u[2] == 9]
        self.assertTrue(zacetni and zacetni[0][1] <= 52)   # ob začetku takoj ponovno pošlje začetni cilj

    def test_brez_gonjenja_ne_zacne(self):
        t = W.Trening("T", W.parse_kompaktno("1m 100W"))
        tr = LazenTrenazer(lambda i: i % 3 != 0)       # nikoli 5 s zapored → ne začne
        v, voz = vozi(t, tr, skript={-50: "\x03"})     # po 50 s čakanja preklic
        self.assertTrue(voz.preklicano)
        self.assertEqual(v.vzorci, [])
        self.assertGreaterEqual(tr.branj, 49)

    def test_preklic_med_cakanjem(self):
        t = W.Trening("T", W.parse_kompaktno("1m 100W"))
        tr = LazenTrenazer(lambda i: False)
        v, voz = vozi(t, tr, zunanje=["\x03"])
        self.assertTrue(voz.preklicano)
        self.assertEqual(v.vzorci, [])
        self.assertTrue(tr.ustavljen)

    def test_zacni_takoj(self):
        t = W.Trening("T", W.parse_kompaktno("30s 100W"))
        tr = LazenTrenazer(lambda i: False)            # ne goni, a ročno začne
        v, voz = vozi(t, tr, zunanje=["s"])
        self.assertFalse(voz.preklicano)
        self.assertEqual(len(v.vzorci), 30)

    def test_rampa_posodablja_vsako_sekundo_in_osvezi(self):
        t = W.Trening("T", W.parse_kompaktno("ramp 2m 60W-180W; 30s 200W"))
        tr = LazenTrenazer()
        vozi(t, tr, samodejni=False)
        m = moci(tr)
        self.assertLessEqual(m[0], 61)                 # takoj ob začetku koraka: začetna moč rampe (60 W + 0,5 s)
        rampa = [u for u in tr.ukazi if u[1] < 200]
        self.assertGreaterEqual(len(rampa), 110)       # 1 W/s → skoraj vsako sekundo nov cilj
        self.assertEqual([u[1] for u in rampa], sorted(u[1] for u in rampa))
        stalno = [u for u in tr.ukazi if u[1] == 200]
        self.assertGreaterEqual(len(stalno), 30 // 5)  # stalni cilj se osveži vsaj vsakih 5 s

    def test_zavrnjen_ukaz_se_ponovi(self):
        t = W.Trening("T", W.parse_kompaktno("20s 150W"))
        tr = LazenTrenazer(odgovor=lambda n: 0x05 if n <= 2 else 0x01)
        vozi(t, tr, samodejni=False)
        m = moci(tr)
        self.assertGreaterEqual(m[:3], [150, 150, 150])

    def test_ponovno_vrtenje_takoj_poslje_cilj(self):
        # goni, 6 s ne goni, nato spet goni → ob ponovnem vrtenju takoj pošlje cilj
        t = W.Trening("T", W.parse_kompaktno("1m 150W"))
        tr = LazenTrenazer(lambda i: not (20 <= i <= 22))
        vozi(t, tr, samodejni=False)
        po = [u for u in tr.ukazi if u[2] == 23]
        self.assertTrue(po, tr.ukazi)

    def test_odmik_5w(self):
        t = W.Trening("T", W.parse_kompaktno("40s 100W; ramp 20s 100W-120W"))
        tr = LazenTrenazer()
        v, voz = vozi(t, tr, samodejni=False, skript={10: "++", 20: "-"})
        m = moci(tr)
        self.assertIn(110, m)
        self.assertIn(105, m)
        self.assertEqual(voz.odmik_w, 5)
        cilji = [x.cilj for x in v.vzorci]
        self.assertEqual(cilji[10], 110)               # takoj v isti sekundi
        self.assertEqual(cilji[40], 106)               # rampa 100 W (+0,5 s) + 5 W
        self.assertEqual(v.odmik_w, 5)


# ------------------------------------------------------------------ intervali, cone, prosta vožnja
class TestIntervaliInCone(unittest.TestCase):
    def test_povprecja_intervalov(self):
        t = W.Trening("T", W.parse_kompaktno("30s 200W @90; 20s 100W"))
        v, voz = vozi(t, LazenTrenazer(), samodejni=False)
        iv = v.intervali
        self.assertEqual(len(iv), 2)
        self.assertEqual((iv[0]["moc"], iv[0]["kadenca"], iv[0]["utrip"], iv[0]["trajanje"], iv[0]["cilj"]),
                         (200, 90, 140, 30, 200))
        self.assertEqual(iv[0]["cilj_kadenca"], 90)
        self.assertEqual((iv[1]["moc"], iv[1]["trajanje"]), (100, 20))
        self.assertFalse(any(k.startswith("_") for k in iv[0]))
        self.assertEqual(voz.stanje["intervali"][1]["moc"], 100)

    def test_cone(self):
        ftp = 200
        for w, c in [(0, 1), (109, 1), (110, 2), (149, 2), (150, 3), (179, 3), (180, 4), (209, 4),
                     (210, 5), (239, 5), (240, 6), (500, 6)]:
            self.assertEqual(W.cona(w, ftp), c, w)
        self.assertIsNone(W.cona(None, ftp))

    def test_prosta_voznja_brez_cilja_moci(self):
        t = W.Trening("Prosta vožnja", [W.Korak(W.PROSTO, 30, naklon=0)], opis="Prosta vožnja")
        v, voz = vozi(t, LazenTrenazer(moc_prosto=170), samodejni=False, prosta=True)
        self.assertTrue(voz.stanje["prosta"])
        self.assertIsNone(v.vzorci[-1].cilj)
        self.assertEqual(voz.stanje["cona"], 3)
        self.assertAlmostEqual(voz.stanje["hitrost"], round(fizika.hitrost_iz_moci(170, 70 + 8) * 3.6, 1))


# ------------------------------------------------------------------ knjižnica
class TestKnjiznica(unittest.TestCase):
    def test_kategorije_in_treningi(self):
        kat = knjiznica.kategorije()
        imena = [k["ime"] for k in kat]
        self.assertEqual(imena, ["Testi", "Cona 2", "Tempo", "Sweet Spot", "Prag (Threshold)", "VO2max", "Regeneracija"])
        ids = [tid for tid, _ in knjiznica.vsi()]
        self.assertEqual(len(ids), len(set(ids)))
        for tid, t in knjiznica.vsi():
            self.assertTrue(tid.startswith("lib:"))
            self.assertGreater(t.trajanje, 600)
            for k in t.ploski():
                for m in (k.moc, k.od, k.do):
                    if m is not None:
                        self.assertEqual(m.enota, "%", tid)   # vse v % FTP
        testi = {t.ime: t for _, t in kat[0]["treningi"]}
        self.assertEqual({t.test for t in testi.values()}, {"ramp", "20min", "8min"})
        t20 = testi["20-minutni FTP test"]
        self.assertEqual([k.trajanje for k in t20.ploski() if k.test], [1200])
        t8 = testi["8-minutni FTP test"]
        self.assertEqual([k.trajanje for k in t8.ploski() if k.test], [480, 480])
        ramp = testi["Ramp test"]
        stopnje = [k.moc.vrednost for k in ramp.ploski() if k.test]
        self.assertTrue(all(b - a == 6 for a, b in zip(stopnje, stopnje[1:])))
        self.assertEqual(stopnje[0], 55)
        self.assertEqual(stopnje[-1], 175)
        self.assertTrue(all(k.trajanje == 60 for k in ramp.ploski() if k.test))
        self.assertFalse(any(k.test for k in ramp.ploski() if (k.ime or "").startswith(("Ogrevanje", "Pripravi"))))
        self.assertEqual(knjiznica.najdi(ids[0]).ime, kat[0]["treningi"][0][1].ime)
        # prilagodi se FTP-ju
        k = knjiznica.najdi("lib:sweet-spot/ss-3x10").ploski()[1]
        self.assertEqual(round(k.cilj_w(0, 200)), 180)

    def test_ramp_ftp_iz_definicije(self):
        """Celoten vgrajen ramp-test: FTP = 75 % najboljše 1-min moči samo iz testnih stopenj."""
        t = knjiznica.najdi("lib:testi/ramp-test")
        self.assertEqual(t.test, "ramp")
        ftp = 200
        v, voz = vozi(t, LazenTrenazer(), samodejni=False, ftp=ftp)
        self.assertIsNotNone(v.ftp_test)
        self.assertEqual(v.ftp_test["vrsta"], "ramp")
        # zadnja stopnja je 175 % FTP = 350 W (polnih 60 s) → FTP = 75 % od 350 W
        self.assertEqual(v.ftp_test["osnova_w"], 350)
        self.assertEqual(v.ftp_test["ftp"], round(0.75 * 350))
        testi = [i for i in voz.intervali if i["test"]]
        self.assertEqual(len(testi), 21)
        self.assertTrue(all(i["trajanje"] == 60 for i in testi))
        # ogrevanje se ne šteje med testne bloke
        self.assertFalse(any(i["test"] for i in voz.intervali if "Ogrevanje" in (i["ime"] or "")))

    def test_ciljne_kadence(self):
        for tid, t in knjiznica.vsi():
            self.assertTrue(any(k.kadenca for k in t.ploski()), tid)

    def test_shrani_nalozi_test(self):
        t = knjiznica.najdi("lib:testi/ftp-test-20")
        with tempfile.TemporaryDirectory() as d:
            p = W.shrani_trening(t, Path(d))
            t2 = W.nalozi_trening(p)
        self.assertEqual(t2.test, "20min")
        self.assertEqual(sum(1 for k in t2.ploski() if k.test), 1)


if __name__ == "__main__":
    unittest.main()
