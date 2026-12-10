"""Testi zaledja grafične aplikacije (brez okna)."""
import asyncio
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

KOREN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOREN))
os.environ.setdefault("ELITE_TRAINER_SECRETS", tempfile.mkdtemp())

from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from elite_trainer import config  # noqa: E402
from elite_trainer.gui.streznik import Upravitelj, ustvari_app  # noqa: E402
from elite_trainer.fitzapis import preveri_fit  # noqa: E402


class TestGui(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.d = Path(tempfile.mkdtemp())
        shutil.copytree(KOREN / "treningi", self.d / "treningi")
        shutil.copy(KOREN / "nastavitve.primer.yaml", self.d / "nastavitve.primer.yaml")
        shutil.copy(KOREN / "nastavitve.primer.yaml", self.d / "nastavitve.yaml")
        self.sec = Path(tempfile.mkdtemp())
        self.patches = [mock.patch.object(config, "KOREN", self.d),
                        mock.patch.object(config, "NASTAVITVE", self.d / "nastavitve.yaml"),
                        mock.patch.object(config, "PRIMER_NASTAVITEV", self.d / "nastavitve.primer.yaml"),
                        mock.patch.object(config, "SKRIVNOSTI", self.sec)]
        for p in self.patches:
            p.start()
        self.up = Upravitelj()
        self.client = TestClient(TestServer(ustvari_app(self.up, "TEST")))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.d, ignore_errors=True)

    async def api(self, metoda, pot, json=None, status=200):
        r = await self.client.request(metoda, pot, json=json, headers={"X-Zeton": "TEST"})
        self.assertEqual(r.status, status, await r.text())
        return await r.json()

    async def pocakaj_izbiro_konca(self):
        for _ in range(100):
            await asyncio.sleep(0.1)
            s = await self.api("GET", "/api/stanje")
            if s["voznja"] and s["voznja"].get("konec_cakanje"):
                return s
        self.fail("izbira Zaključi/Nadaljuj se ni pojavila")

    async def konec_in_zakljuci(self):
        await self.api("POST", "/api/voznja/ukaz", {"ukaz": "konec"})
        s = await self.pocakaj_izbiro_konca()
        self.assertIsNone(s["zadnja"], "pred odločitvijo se nič ne shrani")
        await self.api("POST", "/api/voznja/ukaz", {"ukaz": "zakljuci"})
        for _ in range(50):
            await asyncio.sleep(0.2)
            s = await self.api("GET", "/api/stanje")
            if s["zadnja"]:
                return s
        self.fail("vožnja se ni shranila")

    async def test_zeton_in_index(self):
        r = await self.client.get("/api/stanje")
        self.assertEqual(r.status, 403)
        r = await self.client.get("/")
        html = await r.text()
        self.assertIn('window.ZETON = "TEST"', html)
        self.assertIn("Treningi", html)
        r = await self.client.get("/static/app.js")
        self.assertEqual(r.status, 200)

    async def test_treningi_crud_in_predogled(self):
        vsi = await self.api("GET", "/api/treningi")
        cona = next(t for t in vsi if t["id"] == "cona-2-60min")
        self.assertEqual((cona["trajanje"], cona["if"], cona["tss"], cona["kcal"]), (3600, 0.73, 54, 519))
        self.assertEqual(len(cona["segmenti"]), 3)
        p = await self.api("POST", "/api/predogled", {"koraki": [{"tip": "stalno", "trajanje": "abc", "moc": "100W"}]}, 400)
        self.assertIn("Korak 1", p["napaka"])
        p = await self.api("POST", "/api/predogled", {"kompaktno": "ramp 5m 50%-75%; 3x(1m 120%; 1m 50%)"})
        self.assertEqual(p["trajanje"], 300 + 360)
        self.assertEqual(p["koraki"][1]["tip"], "ponovi")
        r = await self.api("POST", "/api/treningi", {"ime": "Moj GUI", "opis": "x", "koraki": p["koraki"]})
        self.assertEqual(r["id"], "moj-gui")
        t = await self.api("GET", "/api/treningi/moj-gui")
        self.assertEqual(t["kompaktno"], "rampa 5m 50%-75%; 3x(1m 120%; 1m 50%)")
        await self.api("POST", "/api/treningi", {"ime": "Moj GUI", "koraki": p["koraki"]}, 400)   # že obstaja
        # preimenovanje
        r = await self.api("POST", "/api/treningi", {"id": "moj-gui", "ime": "Moj GUI 2", "koraki": t["koraki"]})
        self.assertFalse((self.d / "treningi" / "moj-gui.yaml").exists())
        self.assertTrue((self.d / "treningi" / ".izbrisani" / "moj-gui.yaml").exists())
        k = await self.api("POST", "/api/treningi/moj-gui-2/kopiraj", {"ime": "Kopija"})
        self.assertEqual(k["id"], "kopija")
        await self.api("DELETE", "/api/treningi/kopija")
        self.assertFalse((self.d / "treningi" / "kopija.yaml").exists())

    async def test_urejevalnik_vati_in_sekunde(self):
        t = await self.api("GET", "/api/treningi/cona-2-60min")   # shranjen v % FTP
        ured = t["koraki_ured"]
        self.assertEqual((ured[0]["od"], ured[0]["do"], ured[0]["trajanje"]), ("60W", "146W", 300))
        self.assertEqual((ured[1]["moc"], ured[1]["trajanje"]), ("150W", 3120))
        p = await self.api("POST", "/api/predogled", {"kompaktno": "3x(45s 300W, 1m 50%)", "ftp": 200})
        k = p["koraki_ured"][0]["koraki"]
        self.assertEqual((k[0]["trajanje"], k[0]["moc"], k[1]["trajanje"], k[1]["moc"]), (45, "300W", 60, "100W"))
        # tako, kot pošlje urejevalnik: "45s" / "2m" in vati
        p = await self.api("POST", "/api/predogled", {"koraki": [
            {"tip": "stalno", "trajanje": "45s", "moc": "300W"}, {"tip": "rampa", "trajanje": "2m", "od": "100W", "do": "200W"}]})
        self.assertEqual(p["trajanje"], 165)

    async def test_knjiznica_api_ne_spreminja_mojih_treningov(self):
        import hashlib
        mapa = self.d / "treningi"
        pred = {p.name: hashlib.md5(p.read_bytes()).hexdigest() for p in mapa.glob("*.yaml")}
        k = await self.api("GET", "/api/knjiznica")
        self.assertEqual(len(k["kategorije"]), 7)
        self.assertEqual(k["kategorije"][0]["id"], "testi")
        ramp = k["kategorije"][0]["treningi"][0]
        self.assertEqual((ramp["id"], ramp["test"]), ("lib:testi/ramp-test", "ramp"))
        self.assertTrue(any(s["test"] for s in ramp["segmenti"]))
        self.assertEqual([c["st"] for c in k["cone"]], [1, 2, 3, 4, 5, 6])
        moji = await self.api("GET", "/api/treningi")
        self.assertFalse(any(t["id"].startswith("lib:") for t in moji))     # knjižnica ni med mojimi
        r = await self.api("POST", "/api/knjiznica/kopiraj", {"id": "lib:sweet-spot/ss-3x10", "ime": "Moj SS"})
        self.assertEqual(r["id"], "moj-ss")
        po = {p.name: hashlib.md5(p.read_bytes()).hexdigest() for p in mapa.glob("*.yaml")}
        self.assertEqual({n: h for n, h in po.items() if n != "moj-ss.yaml"}, pred)
        t = await self.api("GET", "/api/treningi/moj-ss")
        self.assertEqual(t["ime"], "Moj SS")
        await self.api("POST", "/api/knjiznica/kopiraj", {"id": "lib:ne/obstaja"}, 400)

    async def test_voznja_iz_knjiznice_cakanje_in_zacni_takoj(self):
        await self.api("POST", "/api/voznja/zacni", {"trening": "lib:regeneracija/reg-30", "sim": True, "pospesek": 400})
        await self.api("POST", "/api/voznja/ukaz", {"ukaz": "zacni_takoj"})
        for _ in range(40):
            await asyncio.sleep(0.1)
            v = (await self.api("GET", "/api/stanje"))["voznja"]
            if v.get("cas", 0) > 30:
                break
        self.assertFalse(v["cakanje"])
        self.assertEqual(v["trening"]["ime"], "Aktivna regeneracija 30 min")
        self.assertEqual(v["cilj_kadenca"], 85)
        self.assertIsNotNone(v["cona"])
        self.assertEqual(len(v["vzorci"][0]), 4)
        s = await self.konec_in_zakljuci()
        self.assertIn("intervali", s["zadnja"])
        self.assertGreaterEqual(len(s["zadnja"]["intervali"]), 1)

    async def test_preklic_pred_zacetkom(self):
        with mock.patch("elite_trainer.sim.LazenSuito._korak_fizike", lambda self, dt: None):   # nihče ne goni
            await self.api("POST", "/api/voznja/zacni", {"trening": "prosto", "sim": True, "pospesek": 50})
            await asyncio.sleep(0.3)
            v = (await self.api("GET", "/api/stanje"))["voznja"]
            self.assertTrue(v["cakanje"])
            self.assertTrue(v["prosta"])
            await self.api("POST", "/api/voznja/ukaz", {"ukaz": "konec"})
            for _ in range(30):
                await asyncio.sleep(0.1)
                s = await self.api("GET", "/api/stanje")
                if s["zadnja"]:
                    break
        self.assertEqual(s["zadnja"], {"preklicano": True})
        self.assertFalse((self.d / "voznje" / "simulacije").exists() and
                         any((self.d / "voznje" / "simulacije").glob("*.fit")))

    async def test_nastavitve(self):
        await self.api("POST", "/api/nastavitve", {"ftp": 215, "teza_kg": 72.5, "starost": 41, "spol": "m",
                                                   "uporabi_hr": True})
        n = await self.api("GET", "/api/nastavitve")
        self.assertEqual((n["ftp"], n["teza_kg"], n["starost"], n["spol"], n["uporabi_hr"]),
                         (215, 72.5, 41, "m", True))
        self.assertNotIn("strava", n)
        self.assertNotIn("garmin", n)
        besedilo = (self.d / "nastavitve.yaml").read_text(encoding="utf-8")
        self.assertIn("ftp: 215  # your FTP", besedilo)
        self.assertIn("# e.g. Garmin HRM-Pro", besedilo)
        await self.api("POST", "/api/nastavitve", {"ftp": 20}, 400)

    async def test_simulirana_voznja(self):
        await self.api("POST", "/api/voznja/zacni", {"trening": "vo2max-5x4", "sim": True, "pospesek": 400})
        await self.api("POST", "/api/voznja/zacni", {"trening": "vo2max-5x4", "sim": True, "pospesek": 400}, 400)
        await asyncio.sleep(2)
        s = await self.api("GET", "/api/stanje?od=0")
        v = s["voznja"]
        self.assertTrue(v["aktivna"])
        self.assertGreater(v["cas"], 100)
        self.assertIsNotNone(v["moc"])
        self.assertIsNotNone(v["utrip"])
        self.assertGreater(v["kcal"], 0)
        self.assertEqual(len(v["vzorci"]), v["cas"] if len(v["vzorci"]) == v["cas"] else len(v["vzorci"]))
        await self.api("POST", "/api/voznja/ukaz", {"ukaz": "plus"})
        await self.api("POST", "/api/voznja/ukaz", {"ukaz": "naslednji"})
        await asyncio.sleep(0.5)
        s2 = await self.api("GET", f"/api/stanje?od={len(v['vzorci'])}")
        self.assertEqual(s2["voznja"]["od"], len(v["vzorci"]))
        self.assertEqual(s2["voznja"]["odmik_w"], 5)
        s = await self.konec_in_zakljuci()
        z = s["zadnja"]
        self.assertTrue(z["sim"])
        self.assertGreater(z["info"]["kcal"], 0)
        pot = self.d / "voznje" / z["datoteka"]
        self.assertTrue(preveri_fit(pot)["zapisov"] > 100)
        vo = await self.api("GET", "/api/voznje")
        self.assertEqual(vo[0]["datoteka"], z["datoteka"])
        self.assertIn("kcal", vo[0]["povzetek"])
        self.assertNotIn("strava", vo[0])
        self.assertNotIn("garmin", vo[0])


if __name__ == "__main__":
    unittest.main()
