"""Testi: python -m unittest discover -s tests -v"""
import asyncio
import io
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

KOREN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOREN))
os.environ.setdefault("ELITE_TRAINER_SECRETS", tempfile.mkdtemp())

from elite_trainer import ble, config, workouts as W  # noqa: E402
from elite_trainer.fitzapis import preveri_fit, zapisi_fit  # noqa: E402
from elite_trainer.sim import LazenSkener, Simulacija  # noqa: E402
from elite_trainer.voznja import Voznik  # noqa: E402


class TestTreningi(unittest.TestCase):
    def test_trajanje(self):
        for s, v in [("5m", 300), ("5min", 300), ("30s", 30), ("1h", 3600), ("1h30m", 5400), ("10:00", 600),
                     ("1:30:00", 5400), (90, 90), ("2m30s", 150)]:
            self.assertEqual(W.parse_trajanje(s), v, s)
        for s in ("", "abc", "0", "-5m"):
            with self.assertRaises(W.NapakaTreninga):
                W.parse_trajanje(s)

    def test_moc(self):
        self.assertEqual(W.parse_moc("150W").vati(206), 150)
        self.assertEqual(W.parse_moc(150).vati(206), 150)
        self.assertAlmostEqual(W.parse_moc("73%").vati(206), 150.38)
        self.assertAlmostEqual(W.parse_moc("50 %").vati(200), 100)
        with self.assertRaises(W.NapakaTreninga):
            W.parse_moc("veliko")

    def test_kompaktno(self):
        k = W.parse_kompaktno("ramp 5m 50%-75%; 52m 150W; ramp 3m 75%-50%")
        self.assertEqual([x.tip for x in k], [W.RAMPA, W.STALNO, W.RAMPA])
        self.assertEqual(sum(x.trajanje for x in k), 3600)
        k = W.parse_kompaktno("10m 50%-70%; 5x(4m 115%; 4m 50%); prosto 5m 2%; upor 3m 40%; 1m 300W @100")
        t = W.Trening("x", k)
        self.assertEqual(len(t.ploski()), 1 + 10 + 3)
        self.assertEqual(t.ploski()[-1].kadenca, 100)
        # nazaj v kompaktno in ponovno razčleni = enako
        self.assertEqual(W.v_kompaktno(W.parse_kompaktno(W.v_kompaktno(k))), W.v_kompaktno(k))
        for slabo in ("3x(5m 100%", "ramp 5m 100%", "5m", "10m 50%)"):
            with self.assertRaises(W.NapakaTreninga, msg=slabo):
                W.parse_kompaktno(slabo)

    def test_cona2_if_tss(self):
        t = W.najdi_trening(KOREN / "treningi", "cona-2-60min")
        m = W.metrike(W.profil_moci(t, 206)[0], 206)
        self.assertEqual(m["trajanje"], 3600)
        self.assertAlmostEqual(m["if"], 0.72, delta=0.015)   # MyWhoosh: 0.71
        self.assertAlmostEqual(m["tss"], 51, delta=2.5)      # MyWhoosh: 50

    def test_vsi_primeri(self):
        vsi = W.seznam_treningov(KOREN / "treningi")
        self.assertGreaterEqual(len(vsi), 4)
        for p, t, napaka in vsi:
            self.assertIsNotNone(t, f"{p}: {napaka}")
            W.ascii_profil(t, 206)

    def test_shrani_nalozi(self):
        with tempfile.TemporaryDirectory() as d:
            t = W.Trening("Čšž test", W.parse_kompaktno("ramp 5m 50%-73%; 3x(1m 120%; 1m 50%); prosto 2m 3%"), "opis")
            p = W.shrani_trening(t, Path(d))
            self.assertEqual(p.name, "csz-test.yaml")
            t2 = W.nalozi_trening(p)
            self.assertEqual(W.v_kompaktno(t2.koraki), W.v_kompaktno(t.koraki))
            self.assertEqual(t2.opis, "opis")
            self.assertEqual(W.najdi_trening(Path(d), "čšž").ime, "Čšž test")
            self.assertEqual(W.najdi_trening(Path(d), "1").ime, "Čšž test")

    def test_carovnik(self):
        from elite_trainer.carovnik import novi
        odg = iter(["Cona 2 60min test", "", "1", "5m", "50%", "73%", "2", "52m", "xx", "150W",
                    "3", "3m", "73%", "50%", "4", "2", "1m", "120%", "1m", "50%", "b", "k"])
        with tempfile.TemporaryDirectory() as d, mock.patch("sys.stdout", new=io.StringIO()):
            p = novi(Path(d), 206, vnos=lambda _: next(odg))
            t = W.nalozi_trening(p)
        self.assertEqual(W.v_kompaktno(t.koraki), "rampa 5m 50%-73%; 52m 150W; rampa 3m 73%-50%")


class TestProtokol(unittest.TestCase):
    def test_indoor_bike_data_vektor(self):
        # flags 0x0044: hitrost (bit0=0), kadenca, moč
        d = bytes([0x44, 0x00, 0xB8, 0x0B, 0xB4, 0x00, 0xC8, 0x00])
        r = ble.razcleni_indoor_bike_data(d)
        self.assertEqual(r, {"hitrost": 30.0, "kadenca": 90.0, "moc": 200})

    def test_indoor_bike_data_more_data(self):
        r = ble.razcleni_indoor_bike_data(ble.sestavi_indoor_bike_data(razdalja=70000, moc=-5))
        self.assertNotIn("hitrost", r)
        self.assertEqual(r["razdalja"], 70000)
        self.assertEqual(r["moc"], -5)

    def test_vsa_polja(self):
        flags = 0x1FFE  # vsa polja razen bit 0 (=> hitrost prisotna)
        body = struct.pack("<HHHH", 2500, 2400, 180, 170) + bytes([0x10, 0x27, 0x00]) + struct.pack(
            "<hhhHHBBBHH", 12, 250, 240, 300, 600, 10, 150, 50, 3600, 120)
        r = ble.razcleni_indoor_bike_data(struct.pack("<H", flags) + body)
        self.assertEqual((r["hitrost"], r["kadenca"], r["razdalja"], r["moc"], r["srcni_utrip"],
                          r["pretecen_cas"], r["preostali_cas"]), (25.0, 90.0, 10000, 250, 150, 3600, 120))

    def test_hr(self):
        self.assertEqual(ble.razcleni_hr(bytes([0x00, 72]))[0], 72)
        self.assertEqual(ble.razcleni_hr(bytes([0x01, 0x2C, 0x01]))[0], 300)
        hr, rr = ble.razcleni_hr(bytes([0x10, 80, 0x00, 0x04]))
        self.assertEqual((hr, rr), (80, [1.0]))
        hr, rr = ble.razcleni_hr(ble.sestavi_hr(140, [0.43]))
        self.assertEqual(hr, 140)

    def test_ukazi(self):
        self.assertEqual(ble.ukaz_ciljna_moc(250), bytes([0x05, 0xFA, 0x00]))
        self.assertEqual(ble.ukaz_simulacija(2.5), bytes([0x11, 0, 0, 0xFA, 0x00, 40, 51]))
        self.assertEqual(ble.ukaz_simulacija(-3)[3:5], struct.pack("<h", -300))
        self.assertEqual(ble.FTMS_SERVICE, "00001826-0000-1000-8000-00805f9b34fb")
        self.assertEqual(ble.CONTROL_POINT, "00002ad9-0000-1000-8000-00805f9b34fb")
        self.assertEqual(ble.INDOOR_BIKE_DATA, "00002ad2-0000-1000-8000-00805f9b34fb")
        self.assertEqual(ble.FTMS_FEATURE, "00002acc-0000-1000-8000-00805f9b34fb")

    def test_iskanje(self):
        n = asyncio.run(ble.isci(1, ["SUITO"], ["HRM-Pro", "HRM"], skener=LazenSkener))
        self.assertEqual([(x.naslov, x.je_trenazer, x.je_hr) for x in n],
                         [("SIM-SUITO", True, False), ("SIM-HRM", False, True)])


def _voznja(trening, skript=None, izpad_tr=None, izpad_hr=None, pospesek=400, hr=True):
    async def run():
        sim = Simulacija(pospesek=pospesek, ftp=206, izpad_trenazerja=izpad_tr, izpad_hr=izpad_hr)
        sporocila = []
        tr = ble.FtmsTrenazer("", ["SUITO"], odjemalec=sim.tovarna_trenazerja, skener=LazenSkener,
                              obvesti=sporocila.append, zamik_obnove=0.02)
        h = ble.MerilecUtripa("", ["HRM-Pro"], odjemalec=sim.tovarna_hr, skener=LazenSkener,
                              obvesti=sporocila.append, zamik_obnove=0.02) if hr else None
        assert await tr.povezi(1)
        if h:
            assert await h.povezi(1)
        out = io.StringIO()
        v = Voznik(trening, 206, tr, h, pospesek=pospesek, izhod=out, interaktivno=False, skript_tipk=skript)
        tr.obvesti = v.obvesti
        if h:
            h.obvesti = v.obvesti
        r = await v.pozeni()
        ukazi = list(sim.suito.ukazi)
        await tr.prekini()
        if h:
            await h.prekini()
        return r, v, tr, h, ukazi, out.getvalue() + "\n".join(sporocila)
    return asyncio.run(run())


class TestVoznja(unittest.TestCase):
    def test_cela_voznja_in_fit(self):
        t = W.Trening("Kratek", W.parse_kompaktno("ramp 2m 50%-75%; 3m 150W; 2x(30s 120%; 30s 50%); ramp 1m 75%-50%"))
        v, voz, tr, h, ukazi, izpis = _voznja(t)
        self.assertEqual(len(v.vzorci), 480)
        self.assertEqual(len(v.krogi), 7)
        # FTMS zaporedje: zahteva nadzora, start, potem ciljne moči
        self.assertEqual(ukazi[0], bytes([0x00]))
        self.assertEqual(ukazi[1], bytes([0x07]))
        moci = [struct.unpack("<h", u[1:])[0] for u in ukazi if u[0] == 0x05]
        self.assertIn(150, moci)
        self.assertIn(247, moci)  # 120 % od 206
        self.assertEqual(ukazi[-2:], [bytes([0x08, 0x01]), bytes([0x01])])
        # moč sledi cilju
        stalno = [x.moc for x in v.vzorci[150:300] if x.moc is not None]
        self.assertAlmostEqual(sum(stalno) / len(stalno), 150, delta=6)
        self.assertTrue(all(x.hr for x in v.vzorci[10:]))
        with tempfile.TemporaryDirectory() as d:
            p = zapisi_fit(v, Path(d) / "a.fit")
            info = preveri_fit(p)
        self.assertEqual(info["zapisov"], 480)
        self.assertEqual(info["krogov"], 7)
        self.assertEqual(info["sub_sport"], "indoor_cycling")
        self.assertEqual(info["zapisi_z_utripom"], 480)
        self.assertGreater(info["razdalja_m"], 1000)

    def test_tipke_premor_preskok_konec(self):
        t = W.Trening("T", W.parse_kompaktno("2m 100W; 2m 200W; 2m 120W"))
        # tik 30: premor, tik 60: nadaljuj, tik 70: +, tik 80: preskoči, tik 200: q q
        v, voz, tr, h, ukazi, izpis = _voznja(t, skript={30: "p", 60: "p", 70: "+", 80: "n", 200: "qq"})
        self.assertTrue(voz.koncano_predcasno)
        self.assertEqual(len(v.premori), 1)
        a, b = v.premori[0]
        self.assertEqual(b - a, 30)
        self.assertIn(bytes([0x08, 0x02]), ukazi)  # FTMS pavza
        moci = [struct.unpack("<h", u[1:])[0] for u in ukazi if u[0] == 0x05]
        self.assertIn(105, moci)  # 100 W + 5 W
        self.assertIn(205, moci)  # 2. korak 200 W + 5 W (odmik ostane do konca vožnje)
        self.assertNotIn(210, moci)
        # 1. korak preskočen po 50 aktivnih s, 2. korak cel (120 s), ostanek 3. koraka do konca
        self.assertEqual([k.do - k.od for k in v.krogi][:2], [50, 120])
        with tempfile.TemporaryDirectory() as d:
            info = preveri_fit(zapisi_fit(v, Path(d) / "b.fit"))
        self.assertEqual(info["zapisov"], len(v.vzorci))
        self.assertAlmostEqual(info["cas_s"], len(v.vzorci))

    def test_izpad_hr_in_trenazerja(self):
        t = W.Trening("T", W.parse_kompaktno("6m 150W"))
        v, voz, tr, h, ukazi, izpis = _voznja(t, izpad_tr=60, izpad_hr=90, pospesek=100)
        self.assertEqual(tr.stevilo_obnov, 1, izpis)
        self.assertEqual(h.stevilo_obnov, 1, izpis)
        self.assertIn("spet povezan", izpis)
        self.assertEqual(len(v.vzorci), 360)
        # po obnovi se ponovno zahteva nadzor in pošlje ciljna moč
        self.assertGreaterEqual(sum(1 for u in ukazi if u == bytes([0x00])), 1)
        self.assertTrue(any(x.hr for x in v.vzorci[-30:]))
        self.assertTrue(any(x.moc for x in v.vzorci[-30:]))
        self.assertAlmostEqual(sum(x.moc or 0 for x in v.vzorci[-60:]) / 60, 150, delta=8)

    def test_prosto_in_upor(self):
        t = W.Trening("T", W.parse_kompaktno("prosto 1m 2%; upor 1m 40%"))
        v, voz, tr, h, ukazi, izpis = _voznja(t, skript={10: "+"})
        sim = [u for u in ukazi if u[0] == 0x11]
        self.assertTrue(sim)
        self.assertEqual(struct.unpack("<h", sim[-1][3:5])[0], 250)  # 2 % + 0.5 %
        upor = [u for u in ukazi if u[0] == 0x04]
        # razpon simuliranega Suita je 0–100.0 (ločljivost 0.1) -> 40 % = 40.0 = 400 -> SINT16
        self.assertEqual(upor[-1], bytes([0x04]) + struct.pack("<h", 400))

    def test_brez_hr(self):
        t = W.Trening("T", W.parse_kompaktno("1m 150W"))
        v, *_ = _voznja(t, hr=False)
        self.assertTrue(all(x.hr is None for x in v.vzorci))
        with tempfile.TemporaryDirectory() as d:
            info = preveri_fit(zapisi_fit(v, Path(d) / "c.fit"))
        self.assertEqual(info["zapisi_z_utripom"], 0)


class TestKalorije(unittest.TestCase):
    def test_iz_dela(self):
        from elite_trainer.kalorije import kcal_iz_dela
        self.assertAlmostEqual(kcal_iz_dela(1000), 995.9, delta=0.2)

    def test_profil_in_utrip(self):
        from elite_trainer.kalorije import izracunaj, profil_iz_nastavitev
        from elite_trainer.fitzapis import Vzorec
        self.assertIsNone(profil_iz_nastavitev({"teza_kg": 75, "starost": None, "spol": None}))
        prof = profil_iz_nastavitev({"teza_kg": 75, "starost": 40, "spol": "m"})
        self.assertEqual(prof["spol"], "m")
        vz = [Vzorec(i, 150, 90, 140, 8, i * 8) for i in range(3600)]
        samo_moc = izracunaj(vz, None)
        self.assertAlmostEqual(samo_moc.kcal, 540 * 0.996, delta=1)
        z_utripom = izracunaj(vz, prof)
        # Keytel, moški 75 kg, 40 let, 140/min: 56,2 kJ/min = 806 kcal/h -> povprečje z 538
        self.assertAlmostEqual(z_utripom.kcal, (538 + 806) / 2, delta=5)

    def test_fit_kalorije(self):
        t = W.Trening("T", W.parse_kompaktno("2m 150W; 2m 200W"))
        v, voz, *_ = _voznja(t)
        with tempfile.TemporaryDirectory() as d:
            info = preveri_fit(zapisi_fit(v, Path(d) / "k.fit"))
        self.assertAlmostEqual(info["kcal"], info["delo_kj"] * 0.996, delta=2)
        self.assertAlmostEqual(info["kcal_krogi"], info["kcal"], delta=2)
        self.assertGreater(info["kcal"], 35)
        self.assertAlmostEqual(voz.energija.kcal, info["kcal"], delta=1)
        v.profil = {"teza": 75, "starost": 40, "spol": "m"}
        with tempfile.TemporaryDirectory() as d:
            info2 = preveri_fit(zapisi_fit(v, Path(d) / "k2.fit"))
        self.assertGreater(info2["kcal"], info["kcal"])


class TestNastavitve(unittest.TestCase):
    def test_shrani_naslov(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "nastavitve.yaml"
            p.write_text((KOREN / "nastavitve.primer.yaml").read_text(encoding="utf-8"), encoding="utf-8")
            with mock.patch.object(config, "NASTAVITVE", p):
                config.shrani_naslov("srcni_utrip", "AAAA-BBBB")
                config.shrani_naslov("trenazer", "1234-5678")
                n = config.nalozi()
            self.assertEqual(n["srcni_utrip"]["naslov"], "AAAA-BBBB")
            self.assertEqual(n["trenazer"]["naslov"], "1234-5678")
            self.assertEqual(n.ftp, 200)
            besedilo = p.read_text(encoding="utf-8")
            self.assertIn("Garmin HRM-Pro", besedilo)
            self.assertIn("filled in automatically", besedilo)



if __name__ == "__main__":
    unittest.main()
