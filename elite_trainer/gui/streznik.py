"""Lokalni spletni strežnik za grafični vmesnik (samo 127.0.0.1).

Vse (Bluetooth, strežnik, vožnja) teče v ENI asyncio zanki – to zahteva bleak na macOS.
"""
from __future__ import annotations

import asyncio
import logging
import secrets
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

from aiohttp import web

from .. import config
from ..ble import FtmsTrenazer, MerilecUtripa, isci
from ..kalorije import profil_iz_nastavitev
from .. import knjiznica
from ..fizika import skupna_masa
from ..workouts import (CONE, PROSTO, TESTI, Korak, NapakaTreninga, Trening, korak_iz_slovarja, ocena_koraka,
                        metrike, nalozi_trening, parse_kompaktno, profil_moci, seznam_treningov, shrani_trening,
                        slug, v_kompaktno)

log = logging.getLogger("elite_trainer.gui")
STATIC = Path(__file__).parent / "static"
KLJUC_UP = web.AppKey("up", object)
TRENUTNI: dict = {}   # za zagonski program (ugašanje)
# Kljuke za plavajoče mini okno: nastavi jih zagonski program (gui/__main__.py), če teče v oknu aplikacije
# (pywebview). Brez njih (npr. --brskalnik) mini okna ni.
MINI: dict = {"odpri": None, "zapri": None, "odprto": lambda: False}

ZVOK_MAC = "/System/Library/Sounds/Ping.aiff"


def predvajaj_pisk() -> None:
    """Kratek pisk (zadnjih 5 s intervala). Predvaja ga strežnik, ne spletna stran: zaslon WebKit se v ozadju
    ustavi in bi pisk zamujal, tukaj pa je natančno na sekundo, tudi ko je aplikacija za drugimi okni."""
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["/usr/bin/afplay", "-v", "1.0", ZVOK_MAC], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            sys.stderr.write("\a")
            sys.stderr.flush()
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------ pomožno
def segmenti(t: Trening, ftp: float) -> list[dict]:
    out, zac = [], 0
    for k in t.ploski():
        a = k.cilj_w(0, ftp)
        b = k.cilj_w(k.trajanje, ftp)
        ocena = a is None
        if ocena:
            a = b = ocena_koraka(k, ftp)
        out.append({"od": zac, "traj": k.trajanje, "w1": round(a, 1), "w2": round(b, 1), "tip": k.tip,
                    "ocena": ocena, "opis": k.opis_dolg(ftp), "ime": k.ime, "kadenca": k.kadenca,
                    "test": bool(k.test)})
        zac += k.trajanje
    return out


def povzetek_treninga(t: Trening, ftp: float) -> dict:
    moci, ocena = profil_moci(t, ftp)
    m = metrike(moci, ftp)
    return {"ime": t.ime, "opis": t.opis, "trajanje": m["trajanje"], "np": round(m["np"]), "if": round(m["if"], 2),
            "tss": round(m["tss"]), "kj": round(m["kj"]), "kcal": round(m["kcal"]), "ocena": ocena,
            "segmenti": segmenti(t, ftp), "kompaktno": v_kompaktno(t.koraki), "test": t.test}


def trening_iz_zahteve(d: dict) -> Trening:
    ime = str(d.get("ime") or "").strip() or "Nov trening"
    if d.get("kompaktno"):
        koraki = parse_kompaktno(str(d["kompaktno"]))
    else:
        raw = d.get("koraki") or []
        if not raw:
            raise NapakaTreninga("Trening še nima korakov.")
        koraki = []
        for i, k in enumerate(raw, 1):
            try:
                koraki.append(korak_iz_slovarja(k))
            except NapakaTreninga as e:
                raise NapakaTreninga(f"Korak {i}: {e}") from e
    test = str(d.get("test") or "").strip().lower()
    if test not in ("",) + TESTI:
        raise NapakaTreninga(f"Neznana vrsta testa '{test}'")
    return Trening(ime, koraki, opis=str(d.get("opis") or ""), test=test)


def _json_napaka(msg: str, status: int = 400):
    return web.json_response({"ok": False, "napaka": msg}, status=status)


class _Nic:
    def write(self, s):
        return len(s)

    def flush(self):
        pass

    def isatty(self):
        return False


# ------------------------------------------------------------------ upravitelj

def korak_za_urejevalnik(k, ftp: float) -> dict:
    """Korak za grafični urejevalnik: moč vedno v vatih (»150W«), trajanje v sekundah (int)."""
    d = k.v_slovar()
    if "koraki" in d:
        d["koraki"] = [korak_za_urejevalnik(x, ftp) for x in k.koraki]
        return d
    d["trajanje"] = int(k.trajanje)
    for kljuc in ("moc", "od", "do"):
        m = getattr(k, kljuc, None)
        if kljuc in d and m is not None:
            d[kljuc] = f"{round(m.vati(ftp))}W"
    return d

class Upravitelj:
    def __init__(self):
        self.n = config.nalozi()
        self.sporocila: deque[dict] = deque(maxlen=50)
        self._id = 0
        self.trenazer: FtmsTrenazer | None = None
        self.hr: MerilecUtripa | None = None
        self.stanje_tr = "ni povezan"
        self.stanje_hr = "ni povezan"
        self.najdene: list = []
        self.iscem = False
        # vožnja
        self.voznik = None
        self.voznja_info: dict | None = None
        self.naloga: asyncio.Task | None = None
        self.zadnja: dict | None = None
        self.sim_naprave: tuple | None = None
        self.pisk_naprava = predvajaj_pisk      # zamenljivo v testih
        self.pisk_stevec = 0

    # -- sporočila
    def sporocilo(self, besedilo: str, vrsta: str = "info"):
        self._id += 1
        self.sporocila.append({"id": self._id, "besedilo": besedilo, "vrsta": vrsta, "cas": time.time()})

    def osvezi_nastavitve(self):
        self.n = config.nalozi()

    # -- naprave
    def _stanje_naprave(self, d, osnovno: str) -> str:
        if d is None:
            return osnovno
        if d.povezan:
            return "povezan"
        if d._obnova and not d._obnova.done():
            return "obnavljam"
        return osnovno

    def naprave_json(self) -> dict:
        tr, hr = self.trenazer, self.hr
        p = tr.podatki if tr else None
        sveze = p is not None and tr.povezan and time.monotonic() - p.cas < 3
        return {
            "trenazer": {"stanje": self._stanje_naprave(tr, self.stanje_tr),
                         "ime": tr.ime if tr else "", "naslov": (tr.naslov if tr else "") or self.n["trenazer"].get("naslov") or "",
                         "moc": p.moc if sveze else None, "kadenca": p.kadenca if sveze else None,
                         "hitrost": p.hitrost if sveze else None},
            "hr": {"stanje": self._stanje_naprave(hr, self.stanje_hr), "ime": hr.ime if hr else "",
                   "naslov": (hr.naslov if hr else "") or self.n["srcni_utrip"].get("naslov") or "",
                   "utrip": hr.svez_utrip() if hr else None,
                   "uporabi": bool(self.n["srcni_utrip"].get("uporabi", True))},
            "najdene": [{"naslov": d.naslov, "ime": d.ime, "rssi": d.rssi, "trenazer": d.je_trenazer, "hr": d.je_hr}
                        for d in self.najdene],
            "iscem": self.iscem,
        }

    async def isci(self, cas: float = 6.0):
        if self.iscem:
            return
        self.iscem = True
        try:
            self.najdene = await isci(cas, self.n.trenazer_imena, self.n.hr_imena)
            if not self.najdene:
                self.sporocilo("Nisem našel naprav. Zavrti pedala (Suito) in navlaži HRM-Pro. "
                               "Preveri dovoljenje za Bluetooth.", "opozorilo")
        except Exception as e:  # noqa: BLE001
            self.sporocilo(f"Iskanje ni uspelo: {e}. Preveri, ali je Bluetooth vklopljen in dovoljen.", "napaka")
        finally:
            self.iscem = False

    async def povezi(self, vrsta: str, naslov: str | None = None) -> bool:
        je_tr = vrsta == "trenazer"
        sekcija = "trenazer" if je_tr else "srcni_utrip"
        star = self.trenazer if je_tr else self.hr
        if star is not None:
            await star.prekini()
        naslov = naslov if naslov is not None else (self.n[sekcija].get("naslov") or "")
        ime_naprave = "Trenažer" if je_tr else "Merilec utripa"
        cls = FtmsTrenazer if je_tr else MerilecUtripa
        imena = self.n.trenazer_imena if je_tr else self.n.hr_imena
        d = cls(naslov, imena, obvesti=lambda s: self.sporocilo(s, "opozorilo" if "⚠" in s else "info"))
        if je_tr:
            self.trenazer, self.stanje_tr = d, "povezujem"
        else:
            self.hr, self.stanje_hr = d, "povezujem"
        try:
            ok = await asyncio.wait_for(d.povezi(cas_iskanja=8), timeout=40)
            if not ok and naslov:
                ok = False
        except Exception as e:  # noqa: BLE001
            ok = False
            msg = str(e) or "ni odziva"
            if naslov:
                # shranjen naslov ni dosegljiv – poskusi z iskanjem
                d.naslov = ""
                try:
                    ok = await asyncio.wait_for(d.povezi(cas_iskanja=8), timeout=40)
                except Exception as e2:  # noqa: BLE001
                    msg = str(e2) or msg
            if not ok:
                self.sporocilo(f"{ime_naprave}: povezava ni uspela ({msg}).", "napaka")
        if not ok:
            if je_tr:
                self.stanje_tr = "ni najden"
            else:
                self.stanje_hr = "ni najden"
            if not d.povezan:
                await d.prekini()
                if je_tr:
                    self.trenazer = None
                else:
                    self.hr = None
            return False
        if je_tr:
            self.stanje_tr = "povezan"
        else:
            self.stanje_hr = "povezan"
        self.sporocilo(f"✓ {ime_naprave} povezan: {d.ime}", "uspeh")
        if self.n.get("samodejno_shrani_naslov", True) and d.naslov and d.naslov != (self.n[sekcija].get("naslov") or ""):
            config.shrani_naslov(sekcija, d.naslov)
            self.osvezi_nastavitve()
        return True

    async def prekini(self, vrsta: str):
        if vrsta == "trenazer" and self.trenazer:
            await self.trenazer.prekini()
            self.trenazer, self.stanje_tr = None, "ni povezan"
        elif vrsta == "hr" and self.hr:
            await self.hr.prekini()
            self.hr, self.stanje_hr = None, "ni povezan"

    def pozabi(self, vrsta: str):
        config.shrani_vrednost("naslov", "", "trenazer" if vrsta == "trenazer" else "srcni_utrip")
        self.osvezi_nastavitve()

    # -- vožnja
    def voznja_aktivna(self) -> bool:
        return self.naloga is not None and not self.naloga.done()

    async def zacni(self, trening_id: str, sim: bool, pospesek: float, brez_hr: bool):
        from ..voznja import Voznik

        if self.voznja_aktivna():
            raise RuntimeError("Vožnja že poteka.")
        self.osvezi_nastavitve()
        n = self.n
        prosta = trening_id in ("prosto", "")
        if prosta:
            t = Trening("Prosta vožnja", [Korak(PROSTO, 6 * 3600, naklon=0)], opis="Prosta vožnja")
        elif knjiznica.je_knjiznica(trening_id):
            t = knjiznica.najdi(trening_id)
        else:
            t = nalozi_trening(n.mapa_treningov / f"{trening_id}.yaml")
        obvesti = lambda s: self.sporocilo(s, "opozorilo" if "⚠" in s else "info")  # noqa: E731
        if sim:
            from ..sim import LazenSkener, Simulacija
            simulacija = Simulacija(pospesek=pospesek, masa=skupna_masa(n),
                                    ftp=n.ftp)
            zamik = 3.0 / max(1.0, pospesek ** 0.5)
            tr = FtmsTrenazer("", ["SUITO"], odjemalec=simulacija.tovarna_trenazerja, skener=LazenSkener,
                              obvesti=obvesti, zamik_obnove=zamik)
            hr = None if brez_hr else MerilecUtripa("", ["HRM"], odjemalec=simulacija.tovarna_hr, skener=LazenSkener,
                                                     obvesti=obvesti, zamik_obnove=zamik)
            await tr.povezi(1)
            if hr:
                await hr.povezi(1)
            self.sim_naprave = (tr, hr)
        else:
            pospesek = 1.0
            if not (self.trenazer and self.trenazer.povezan):
                self.sporocilo("Povezujem trenažer ...")
                if not await self.povezi("trenazer"):
                    raise RuntimeError("Trenažerja ni mogoče povezati. Poglej zavihek Naprave.")
            tr = self.trenazer
            await tr.pripravi()
            hr = None
            if not brez_hr and n["srcni_utrip"].get("uporabi", True):
                if not (self.hr and (self.hr.povezan or (self.hr._obnova and not self.hr._obnova.done()))):
                    self.sporocilo("Povezujem HRM-Pro ...")
                    if not await self.povezi("hr") and n["srcni_utrip"].get("naslov"):
                        # shranjen HRM-Pro (morda še ni nadet) – poskušaj v ozadju ves čas vožnje
                        h = MerilecUtripa(n["srcni_utrip"]["naslov"], n.hr_imena,
                                          obvesti=lambda s: self.sporocilo(s, "opozorilo" if "⚠" in s else "info"))
                        h._loop = asyncio.get_running_loop()
                        h._zacni_obnovo()
                        self.hr, self.stanje_hr = h, "obnavljam"
                        self.sporocilo("HRM-Pro še ni dosegljiv – poskušam v ozadju (navlaži trak).", "opozorilo")
                hr = self.hr
            self.sim_naprave = None
        self.voznik = Voznik(t, n.ftp, tr, hr, pospesek=pospesek, vrsta=str(n["vrsta_aktivnosti"]),
                             izhod=_Nic(), interaktivno=False, profil=profil_iz_nastavitev(n), tipkovnica=False,
                             masa=skupna_masa(n), prosta=prosta, samodejni_zacetek=True,
                             potrdi_konec=True, pisk=lambda p, pospesek=pospesek: self._pisk(p, pospesek))
        self.voznik.pisk_vklopljen = bool(n.get("pisk", True))
        self.voznja_info = {"trening": povzetek_treninga(t, n.ftp), "sim": sim, "pospesek": pospesek,
                            "zacetek": time.time(), "ftp": n.ftp, "prosta": prosta, "test": t.test}
        self.zadnja = None
        self.naloga = asyncio.ensure_future(self._izvedi(t, sim))
        self.sporocilo(f"▶ Začetek: {t.ime}" + (" (simulacija)" if sim else ""), "uspeh")

    def _pisk(self, preostalo: int, pospesek: float = 1.0):
        self.pisk_stevec += 1
        if pospesek > 1.0:
            return                      # pospešena simulacija: ne piskaj
        self.pisk_naprava()

    async def _izvedi(self, t: Trening, sim: bool):
        from ..shranjevanje import shrani_voznjo
        v = None
        try:
            v = await self.voznik.pozeni()
        except Exception as e:  # noqa: BLE001
            log.exception("napaka med vožnjo")
            self.sporocilo(f"Napaka med vožnjo: {e} – shranjujem, kar je posneto.", "napaka")
            v = self.voznik.voznja
        finally:
            if self.sim_naprave:
                for d in self.sim_naprave:
                    if d:
                        await d.prekini()
        if self.voznik.preklicano:
            self.zadnja = {"preklicano": True}
            self.sporocilo("Vožnja preklicana (še ni bila začeta).", "info")
            return
        if v is None or not v.vzorci:
            self.zadnja = {"napaka": "Ni posnetih podatkov."}
            return
        loop = asyncio.get_running_loop()
        try:
            pot, info = await loop.run_in_executor(None, shrani_voznjo, v, t.ime, self.n.mapa_vozenj, sim)
        except Exception as e:  # noqa: BLE001
            self.sporocilo(f"Shranjevanje ni uspelo: {e}", "napaka")
            self.zadnja = {"napaka": str(e)}
            return
        self.zadnja = {"datoteka": str(pot.relative_to(self.n.mapa_vozenj)), "ime": t.ime, "sim": sim,
                       "info": {k: (val.isoformat() if hasattr(val, "isoformat") else val) for k, val in info.items()},
                       "intervali": info.get("intervali") or [], "ftp_test": info.get("ftp_test"),
                       "ftp": self.n.ftp}
        self.sporocilo(f"💾 Vožnja shranjena: {pot.name}", "uspeh")

    def ukaz(self, u: str):
        if not self.voznja_aktivna():
            raise RuntimeError("Vožnja ne poteka.")
        if u == "zakljuci":
            self.voznik.zakljuci()
            return
        if u == "nadaljuj_konec":
            self.voznik.nadaljuj_voznjo()
            return
        if u == "zapri":
            self.voznik.zapri()
            return
        if u in ("pisk_vklop", "pisk_izklop"):
            self.voznik.pisk_vklopljen = (u == "pisk_vklop")
            config.shrani_vrednost("pisk", self.voznik.pisk_vklopljen)
            self.osvezi_nastavitve()
            return
        tipka = {"premor": "p", "naslednji": "n", "plus": "+", "minus": "-", "konec": "\x03",
                 "zacni_takoj": "s"}[u]
        self.voznik.zunanje_tipke.append(tipka)

    def mini_json(self) -> dict:
        """Majhen povzetek za plavajoče mini okno (moč, kadenca, odštevanje intervala)."""
        v = self.voznik
        s = v.stanje if v is not None and self.voznja_aktivna() else None
        if not s:
            return {"aktivna": False, "ftp": self.n.ftp}
        prosta = bool(s.get("prosta"))
        return {"aktivna": True, "ftp": self.n.ftp, "cakanje": bool(s.get("cakanje")), "premor": bool(s.get("premor")),
                "konec": bool(s.get("konec_cakanje")), "prosta": prosta,
                "moc": s.get("moc"), "kadenca": s.get("kadenca"), "utrip": s.get("utrip"),
                "cilj": s.get("cilj") if s.get("cilj_vrsta") == "moc" and not prosta else None,
                "preostalo": None if prosta else max(0, int(s.get("trajanje_koraka", 0)) - int(s.get("t_koraka", 0))),
                "cas": s.get("cas", 0), "idx": s.get("idx", 0), "korak_st": s.get("stevilo_korakov", 0),
                "zagon_stevec": s.get("zagon_stevec"), "zagon_potrebno": s.get("zagon_potrebno")}

    def voznja_json(self, od: int) -> dict | None:
        if not self.voznik or not self.voznja_info:
            return None
        v = self.voznik.voznja
        vz = v.vzorci if v else []
        od = max(0, min(od, len(vz)))
        return {**self.voznja_info, **self.voznik.stanje, "aktivna": self.voznja_aktivna(),
                "vzorci": [[x.moc, x.hr, x.kadenca, x.cilj] for x in vz[od:]], "od": od}

# ------------------------------------------------------------------ HTTP
def ustvari_app(up: Upravitelj | None = None, zeton: str | None = None) -> web.Application:
    up = up or Upravitelj()
    zeton = zeton or secrets.token_urlsafe(16)

    @web.middleware
    async def varnost(request, handler):
        # zaščita pred drugimi spletnimi stranmi v brskalniku (CSRF): API zahteva žeton
        if request.path.startswith("/api/") and request.headers.get("X-Zeton") != zeton:
            return _json_napaka("Ni dovoljeno", 403)
        try:
            return await handler(request)
        except NapakaTreninga as e:
            return _json_napaka(str(e))
        except (RuntimeError, ValueError, KeyError, FileNotFoundError) as e:
            return _json_napaka(str(e) or e.__class__.__name__)

    app = web.Application(middlewares=[varnost])
    app[KLJUC_UP] = up

    r = web.RouteTableDef()

    @r.get("/")
    async def index(request):
        html = (STATIC / "index.html").read_text(encoding="utf-8").replace("__ZETON__", zeton)
        return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})

    @r.get("/mini")
    async def mini_stran(request):
        html = (STATIC / "mini.html").read_text(encoding="utf-8").replace("__ZETON__", zeton)
        return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})

    @r.get("/api/mini")
    async def mini_podatki(request):
        return web.json_response(up.mini_json())

    @r.post("/api/mini/okno")
    async def mini_okno(request):
        d = await request.json()
        if not MINI.get("odpri"):
            raise RuntimeError("Plavajoče okno deluje samo v aplikaciji Trenažer (ne v brskalniku).")
        if d.get("vklop"):
            MINI["odpri"]()
        elif MINI.get("zapri"):
            MINI["zapri"]()
        return web.json_response({"ok": True})

    @r.get("/api/stanje")
    async def stanje(request):
        od = int(request.query.get("od", 0))
        zadnje_sporocilo = int(request.query.get("sporocila", 0))
        return web.json_response({
            "ftp": up.n.ftp,
            "naprave": up.naprave_json(),
            "voznja": up.voznja_json(od),
            "mini": {"na_voljo": bool(MINI.get("odpri")), "odprto": bool(MINI["odprto"]())},
            "pisk": bool(up.n.get("pisk", True)),
            "zadnja": up.zadnja,
            "sporocila": [s for s in up.sporocila if s["id"] > zadnje_sporocilo],
        })

    # -- treningi
    @r.get("/api/treningi")
    async def treningi(request):
        out = []
        for p, t, napaka in seznam_treningov(up.n.mapa_treningov):
            if t is None:
                out.append({"id": p.stem, "ime": p.stem, "napaka": napaka})
            else:
                out.append({"id": p.stem, **povzetek_treninga(t, up.n.ftp)})
        return web.json_response(out)

    @r.get("/api/knjiznica")
    async def knjiznica_seznam(request):
        ftp = up.n.ftp
        return web.json_response({"cone": [{"do": m, "st": st, "ime": ime, "barva": b} for m, st, ime, b in CONE],
                                  "kategorije": [{"id": k["id"], "ime": k["ime"],
                                                  "treningi": [{"id": tid, **povzetek_treninga(t, ftp)}
                                                               for tid, t in k["treningi"]]}
                                                 for k in knjiznica.kategorije()]})

    @r.post("/api/knjiznica/kopiraj")
    async def knjiznica_kopiraj(request):
        d = await request.json()
        t = knjiznica.najdi(str(d.get("id") or ""))
        ime = str(d.get("ime") or t.ime)
        nov = up.n.mapa_treningov / f"{slug(ime)}.yaml"
        i = 2
        while nov.exists():
            nov = up.n.mapa_treningov / f"{slug(ime)}-{i}.yaml"
            i += 1
        t.ime, t.pot = ime, None
        shrani_trening(t, up.n.mapa_treningov, nov)
        return web.json_response({"ok": True, "id": nov.stem})

    @r.get("/api/treningi/{id}")
    async def trening(request):
        t = nalozi_trening(up.n.mapa_treningov / f"{request.match_info['id']}.yaml")
        return web.json_response({"id": t.pot.stem, "ime": t.ime, "opis": t.opis,
                                  "koraki": [k.v_slovar() for k in t.koraki],
                                  "koraki_ured": [korak_za_urejevalnik(k, up.n.ftp) for k in t.koraki],
                                  **povzetek_treninga(t, up.n.ftp)})

    @r.post("/api/predogled")
    async def predogled(request):
        d = await request.json()
        ftp = float(d.get("ftp") or up.n.ftp)
        t = trening_iz_zahteve(d)
        return web.json_response({"ok": True, **povzetek_treninga(t, ftp), "koraki": [k.v_slovar() for k in t.koraki],
                                  "koraki_ured": [korak_za_urejevalnik(k, ftp) for k in t.koraki]})

    @r.post("/api/treningi")
    async def shrani(request):
        d = await request.json()
        t = trening_iz_zahteve(d)
        mapa = up.n.mapa_treningov
        star_id = d.get("id")
        nov = mapa / f"{slug(t.ime)}.yaml"
        if (not star_id or star_id != nov.stem) and nov.exists() and not d.get("prepisi"):
            raise ValueError(f"Trening z imenom '{t.ime}' že obstaja.")
        shrani_trening(t, mapa, nov)
        if star_id and star_id != nov.stem and (mapa / f"{star_id}.yaml").exists():
            # preimenovanje: stara datoteka gre med izbrisane (varnostna kopija)
            kos = mapa / ".izbrisani"
            kos.mkdir(exist_ok=True)
            (mapa / f"{star_id}.yaml").replace(kos / f"{star_id}.yaml")
        return web.json_response({"ok": True, "id": nov.stem})

    @r.post("/api/treningi/{id}/kopiraj")
    async def kopiraj(request):
        d = await request.json()
        t = nalozi_trening(up.n.mapa_treningov / f"{request.match_info['id']}.yaml")
        ime = str(d.get("ime") or f"{t.ime} (kopija)")
        nov = up.n.mapa_treningov / f"{slug(ime)}.yaml"
        i = 2
        while nov.exists():
            nov = up.n.mapa_treningov / f"{slug(ime)}-{i}.yaml"
            i += 1
        t.ime, t.pot = ime, None
        shrani_trening(t, up.n.mapa_treningov, nov)
        return web.json_response({"ok": True, "id": nov.stem})

    @r.delete("/api/treningi/{id}")
    async def izbrisi(request):
        p = up.n.mapa_treningov / f"{request.match_info['id']}.yaml"
        if not p.exists():
            raise FileNotFoundError("Trening ne obstaja")
        kos = up.n.mapa_treningov / ".izbrisani"
        kos.mkdir(exist_ok=True)
        p.replace(kos / p.name)
        return web.json_response({"ok": True})

    # -- naprave
    @r.post("/api/naprave/isci")
    async def naprave_isci(request):
        await up.isci()
        return web.json_response({"ok": True, **up.naprave_json()})

    @r.post("/api/naprave/povezi")
    async def naprave_povezi(request):
        d = await request.json()
        asyncio.ensure_future(up.povezi(d["vrsta"], d.get("naslov")))
        return web.json_response({"ok": True})

    @r.post("/api/naprave/prekini")
    async def naprave_prekini(request):
        d = await request.json()
        await up.prekini(d["vrsta"])
        return web.json_response({"ok": True})

    @r.post("/api/naprave/pozabi")
    async def naprave_pozabi(request):
        d = await request.json()
        up.pozabi(d["vrsta"])
        return web.json_response({"ok": True})

    # -- vožnja
    @r.post("/api/voznja/zacni")
    async def voznja_zacni(request):
        d = await request.json()
        await up.zacni(str(d.get("trening") or "prosto"), bool(d.get("sim")), float(d.get("pospesek") or 1),
                       bool(d.get("brez_hr")))
        return web.json_response({"ok": True})

    @r.post("/api/voznja/ukaz")
    async def voznja_ukaz(request):
        d = await request.json()
        up.ukaz(d["ukaz"])
        return web.json_response({"ok": True})

    # -- vožnje
    @r.get("/api/voznje")
    async def voznje(request):
        from ..shranjevanje import preberi_evidenco
        mapa = up.n.mapa_vozenj
        out = []
        poti = sorted(list(mapa.glob("*.fit")) + list(mapa.glob("simulacije/*.fit")),
                      key=lambda p: p.name, reverse=True)
        for p in poti[:200]:
            ev = preberi_evidenco(p)
            out.append({"datoteka": str(p.relative_to(mapa)), "ime": ev.get("trening") or p.stem,
                        "sim": bool(ev.get("simulacija")) or p.parent.name == "simulacije",
                        "povzetek": ev.get("povzetek") or {}})
        return web.json_response(out)

    @r.post("/api/odpri_mapo")
    async def odpri_mapo(request):
        mapa = up.n.mapa_vozenj
        mapa.mkdir(parents=True, exist_ok=True)
        if sys.platform == "darwin":
            subprocess.Popen(["open", str(mapa)])
        return web.json_response({"ok": True, "pot": str(mapa)})

    # -- nastavitve
    @r.get("/api/nastavitve")
    async def nastavitve(request):
        up.osvezi_nastavitve()
        n = up.n
        return web.json_response({
            "ftp": n.ftp, "teza_kg": n.get("teza_kg"), "starost": n.get("starost"), "spol": n.get("spol") or "",
            "max_srcni_utrip": n.get("max_srcni_utrip"),
            "vrsta_aktivnosti": n.get("vrsta_aktivnosti"),
            "uporabi_hr": bool(n["srcni_utrip"].get("uporabi", True)),
            "pot_nastavitev": str(config.NASTAVITVE), "pot_vozenj": str(n.mapa_vozenj),
        })

    @r.post("/api/nastavitve")
    async def nastavitve_shrani(request):
        d = await request.json()
        if "ftp" in d:
            ftp = float(d["ftp"])
            if not 50 <= ftp <= 600:
                raise ValueError("FTP mora biti med 50 in 600 W.")
            config.shrani_vrednost("ftp", int(round(ftp)))
        for k in ("teza_kg", "starost", "max_srcni_utrip"):
            if k in d:
                v = d[k]
                config.shrani_vrednost(k, float(v) if v not in (None, "") else "")
        if "spol" in d:
            config.shrani_vrednost("spol", d["spol"] if d["spol"] in ("m", "ž") else "")
        if "vrsta_aktivnosti" in d and d["vrsta_aktivnosti"] in ("indoor_cycling", "virtual_activity"):
            config.shrani_vrednost("vrsta_aktivnosti", d["vrsta_aktivnosti"])
        if "uporabi_hr" in d:
            config.shrani_vrednost("uporabi", bool(d["uporabi_hr"]), "srcni_utrip")
        if "pisk" in d:
            config.shrani_vrednost("pisk", bool(d["pisk"]))
            if up.voznik is not None:
                up.voznik.pisk_vklopljen = bool(d["pisk"])
        up.osvezi_nastavitve()
        return web.json_response({"ok": True})

    app.add_routes(r)
    app.router.add_static("/static/", STATIC, show_index=False)
    return app


async def zazeni(vrata: int = 0, ob_zagonu=None) -> None:
    """Zažene strežnik na 127.0.0.1 in teče, dokler ga ne prekinejo."""
    app = ustvari_app()
    TRENUTNI["up"] = app[KLJUC_UP]
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", vrata)
    await site.start()
    dejanska = site._server.sockets[0].getsockname()[1]
    url = f"http://127.0.0.1:{dejanska}/"
    if ob_zagonu:
        ob_zagonu(url)
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        up = app[KLJUC_UP]
        for d in (up.trenazer, up.hr):
            if d:
                await d.prekini()
        await runner.cleanup()


async def ugasni():
    """Ob zaprtju okna: končaj in shrani vožnjo, prekini naprave."""
    up = TRENUTNI.get("up")
    if not up:
        return
    if up.voznja_aktivna():
        up.ukaz("zapri")
        try:
            await asyncio.wait_for(asyncio.shield(up.naloga), timeout=30)
        except Exception:  # noqa: BLE001
            pass
    for d in (up.trenazer, up.hr):
        if d:
            try:
                await d.prekini()
            except Exception:  # noqa: BLE001
                pass
