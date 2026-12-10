"""Izvajanje treninga: krmiljenje trenažerja, prikaz v terminalu, tipke, beleženje."""
from __future__ import annotations

import asyncio
import os
import sys
import time
from collections import deque

from . import ftp_test
from .fizika import hitrost_iz_moci
from .fitzapis import Krog, Voznja, Vzorec
from .kalorije import Stevec
from .workouts import PROSTO, RAMPA, STALNO, UPOR, Korak, Trening, cona, fmt_cas

POMOC = "[p/presledek] premor  [n] naslednji korak  [+/-] ciljna moč ±5 W  [q q] konec"
POMOC_PROSTO = "[p/presledek] premor  [n] naslednji korak  [+/-] naklon ±0,5 %  [q q] konec"
POMOC_CAKANJE = "Začni goniti – trening se začne po 5 s vrtenja.  [s] začni takoj  [q q] prekliči"

KORAK_W = 5              # +/- spremeni ciljno moč za 5 W
ODMIK_MIN, ODMIK_MAX = -300, 300
PRAG_MOC = 15            # W  – nad tem štejemo, da kolesar goni
PRAG_KADENCA = 20        # rpm
SEKUNDE_ZAGONA = 5       # toliko sekund neprekinjenega vrtenja za samodejni začetek
OSVEZI_CILJ = 5          # ciljno moč ponovno pošlji vsaj vsakih 5 s (tudi če se ni spremenila)
PISK_SEKUND = 5          # zadnjih 5 s vsakega koraka: pisk vsako sekundo (5, 4, 3, 2, 1)
NIZKA_MOC_MAX = 120      # W – do tu iščemo »trenažer ne gre pod ...« (najnižji možni upor)
NIZKA_MOC_ODMIK = 20     # W – moč je toliko nad ciljem …
NIZKA_MOC_SEKUND = 20    # … toliko sekund zapored (ob vrtenju) → opozori


class Tipkovnica:
    """Branje posameznih tipk brez Enter (macOS/Linux terminal)."""

    def __init__(self):
        self.tipke: deque[str] = deque()
        self._staro = None
        self._fd = None

    def __enter__(self):
        if not sys.stdin.isatty():
            return self
        import termios
        import tty
        self._fd = sys.stdin.fileno()
        self._staro = termios.tcgetattr(self._fd)
        tty.setcbreak(self._fd)
        asyncio.get_running_loop().add_reader(self._fd, self._beri)
        return self

    def _beri(self):
        try:
            znaki = os.read(self._fd, 32).decode(errors="ignore")
        except OSError:
            return
        self.tipke.extend(znaki)

    def __exit__(self, *a):
        if self._fd is not None:
            import termios
            try:
                asyncio.get_running_loop().remove_reader(self._fd)
            except Exception:  # noqa: BLE001
                pass
            termios.tcsetattr(self._fd, termios.TCSADRAIN, self._staro)


def _intenzivnost(k: Korak, i: int, n: int, ftp: float) -> str:
    if k.tip == RAMPA:
        a, b = k.od.vati(ftp), k.do.vati(ftp)
        if i == 0 and b >= a:
            return "warmup"
        if i == n - 1 and b < a:
            return "cooldown"
    if k.tip == STALNO and k.moc.vati(ftp) <= 0.6 * ftp:
        return "rest"
    if k.tip == PROSTO and i == 0:
        return "warmup"
    return "active"


def _ime_koraka(k: Korak, ftp: float) -> str:
    osnova = {STALNO: "Stalna moč", RAMPA: "Rampa", PROSTO: "Prosta vožnja", UPOR: "Upor"}[k.tip]
    if k.tip == RAMPA:
        osnova = "Rampa gor" if k.do.vati(ftp) >= k.od.vati(ftp) else "Rampa dol"
    return f"{k.ime} – {osnova}" if k.ime else osnova


class Voznik:
    def __init__(self, trening: Trening, ftp: float, trenazer, hr=None, *, pospesek: float = 1.0,
                 vrsta: str = "indoor_cycling", izhod=None, interaktivno: bool | None = None,
                 skript_tipk: dict[int, str] | None = None, profil: dict | None = None,
                 tipkovnica: bool = True, masa: float = 84.5, samodejni_zacetek: bool = True,
                 prosta: bool = False, potrdi_konec: bool = False, pisk=None):
        self.t = trening
        self.ftp = ftp
        self.trenazer = trenazer
        self.hr = hr
        self.pospesek = pospesek
        self.vrsta = vrsta
        self.profil = profil
        self.tipkovnica = tipkovnica
        self.masa = masa                      # kolesar + kolo (kg) za izračun hitrosti
        self.samodejni_zacetek = samodejni_zacetek
        self.prosta = prosta
        # potrdi_konec: ob koncu treninga (ali gumbu Konec) vožnja še ne preide v shranjevanje/nalaganje,
        # ampak počaka, da uporabnik izbere »Zaključi« ali »Nadaljuj« (grafični vmesnik).
        self.potrdi_konec = potrdi_konec
        self.pisk = pisk                       # klic pisk(preostalo_s) zadnjih PISK_SEKUND vsakega koraka
        self.pisk_vklopljen = True
        self.odlocitev: str | None = None      # "zakljuci" | "nadaljuj" (nastavi uporabnik ob koncu)
        self.zakljucil = False                 # uporabnik je izrecno pritisnil »Zaključi«
        self.zapiranje = False                 # aplikacija se zapira: konec brez čakanja na odločitev
        self.nadaljevanje = False              # po koncu treninga se vozi naprej (prosta vožnja)
        self.ceka_odlocitev = False
        self._nad_ciljem = 0                   # zaporedne sekunde, ko je moč precej nad nizkim ciljem
        self._opozorilo_nizka_moc = False
        self.stanje: dict = {}
        self.koncano = False
        self.energija = Stevec(profil)
        self.koraki = trening.ploski()
        self.izhod = izhod or sys.stdout
        self.interaktivno = self.izhod.isatty() if interaktivno is None else interaktivno
        self.skript_tipk = skript_tipk or {}      # za teste: {sekunda: "tipke"}
        self.sporocila: deque[str] = deque()
        self.odmik_w = 0                          # +/- W na vse ciljne moči (gumba ±5 W)
        self.naklon_popravek = 0.0
        self._zadnji_cilj = None
        self._zadnje_poslano = -999               # sim_t zadnjega pošiljanja
        self._vrti = False
        self._narisanih = 0
        self.koncano_predcasno = False
        self.zunanje_tipke: deque[str] = deque()
        self.voznja: Voznja | None = None
        self.intervali: list[dict] = []
        self.zadnji_interval: dict | None = None
        self.ftp_test: dict | None = None
        self.preklicano = False

    def obvesti(self, s: str):
        self.sporocila.append(s)

    # ------------------------------------------------------------ odločitev ob koncu
    def zakljuci(self):
        """Uporabnik je pritisnil »Zaključi« → vožnja se shrani (in se šele nato lahko naloži)."""
        if self.ceka_odlocitev:
            self.zakljucil = True
            self.odlocitev = "zakljuci"

    def nadaljuj_voznjo(self):
        """Uporabnik je pritisnil »Nadaljuj« → snemanje teče naprej."""
        if self.ceka_odlocitev:
            self.odlocitev = "nadaljuj"

    def zapri(self):
        """Aplikacija se zapira: končaj in shrani brez čakanja na odločitev (brez nalaganja)."""
        self.zapiranje = True
        self.odlocitev = "zakljuci"

    def _preostalo_za_pisk(self, k: Korak, t_koraka: int) -> int | None:
        """Koliko sekund je še do konca koraka, če je zdaj čas za pisk (5..1), sicer None."""
        if k.tip == PROSTO and (self.prosta or self.nadaljevanje) and k.trajanje >= 3600:
            return None                                   # prosta vožnja nima intervalov
        preostalo = k.trajanje - t_koraka
        if 1 <= preostalo <= PISK_SEKUND and preostalo < k.trajanje:
            return preostalo
        return None

    def _preveri_nizko_moc(self, vrsta, cilj, moc, kad):
        """Trenažer ima pri dani prestavi in kadenci najnižji možni upor. Če moč dlje časa ostane precej nad nizkim
        ciljem, to povemo (namesto da bi uporabnik mislil, da cilj ni upoštevan)."""
        if vrsta == "moc" and cilj is not None and cilj <= NIZKA_MOC_MAX and moc is not None \
                and moc > cilj + NIZKA_MOC_ODMIK and (kad or 0) >= 30:
            self._nad_ciljem += 1
        else:
            self._nad_ciljem = 0
            if vrsta != "moc" or cilj is None or cilj > NIZKA_MOC_MAX:
                self._opozorilo_nizka_moc = False
        if self._nad_ciljem >= NIZKA_MOC_SEKUND and not self._opozorilo_nizka_moc:
            self._opozorilo_nizka_moc = True
            self.obvesti(f"⚠ Cilj je {int(cilj)} W, trenažer pa drži ~{moc} W. Pri tej prestavi in kadenci je to njegov "
                         f"najnižji možni upor – poskusi lažjo prestavo (manjši zobnik zadaj) ali nižjo kadenco.")

    def _pisk(self, preostalo: int):
        if self.pisk is None or not self.pisk_vklopljen:
            return
        try:
            self.pisk(preostalo)
        except Exception:  # noqa: BLE001
            pass

    async def _cakaj_odlocitev(self, idx: int, t_koraka: int, sim_t: int, tik: int, t0: float, skupno_plan: int,
                               v: Voznja, razdalja: float):
        """Zaslon ob koncu: snemanje je v premoru, čakamo na »Zaključi« ali »Nadaljuj«.
        Vrne (odločitev, tik, sim_t); čas teče naprej, da se premor pravilno zabeleži."""
        self.odlocitev = None
        self.ceka_odlocitev = True
        i = min(idx, len(self.koraki) - 1)
        k = self.koraki[i]
        try:
            while True:
                for ch in self._tipke(_BrezTipkovnice()):
                    if ch == "\x03":
                        self.odlocitev = "zakljuci"
                if self.zapiranje:
                    self.odlocitev = "zakljuci"
                while time.monotonic() >= t0 + (tik + 1) / self.pospesek:
                    tik += 1
                    sim_t += 1
                self._posodobi_stanje(k, i, t_koraka if idx < len(self.koraki) else k.trajanje, sim_t, skupno_plan,
                                      None, v, razdalja, True)
                self.stanje["konec_cakanje"] = True
                self.stanje["konec_predcasno"] = idx < len(self.koraki)
                if self.odlocitev:
                    return self.odlocitev, tik, sim_t
                await asyncio.sleep(0.2 if self.pospesek <= 1 else 0.05)
        finally:
            self.ceka_odlocitev = False
            self.stanje["konec_cakanje"] = False

    def _pisi(self, s: str):
        self.izhod.write(s)
        self.izhod.flush()

    # ------------------------------------------------------------ cilji
    def _cilj(self, k: Korak, t_koraka: float) -> tuple[str, float | None]:
        if k.tip in (STALNO, RAMPA):
            w = k.cilj_w(t_koraka, self.ftp) + self.odmik_w
            return "moc", max(0, int(w + 0.5))          # navadno zaokroževanje (round() bi pri .5 preskakoval)
        if k.tip == PROSTO:
            return "naklon", round(k.naklon + self.naklon_popravek, 1)
        return "upor", k.upor

    async def _poslji(self, vrsta: str, v, sim_t: int = 0, prisili: bool = False):
        """Pošlje cilj trenažerju: ob spremembi, ob prisili (nov korak, spet vrtenje) in vsakih OSVEZI_CILJ s."""
        if not prisili and (vrsta, v) == self._zadnji_cilj and sim_t - self._zadnje_poslano < OSVEZI_CILJ:
            return
        self._zadnji_cilj = (vrsta, v)
        self._zadnje_poslano = sim_t
        try:
            if vrsta == "moc":
                rez = await self.trenazer.nastavi_moc(v)
            elif vrsta == "naklon":
                rez = await self.trenazer.nastavi_naklon(v)
            else:
                rez = await self.trenazer.nastavi_upor(v)
            if isinstance(rez, int) and rez != 0x01:
                self._zadnji_cilj = None          # trenažer ni sprejel → poskusi znova naslednjo sekundo
        except Exception as e:  # noqa: BLE001
            self.obvesti(f"⚠ Ukaz trenažerju ni uspel: {e}")
            self._zadnji_cilj = None

    def _beri_podatke(self):
        p = self.trenazer.podatki
        svezi = self.trenazer.povezan and (time.monotonic() - p.cas) < 3.0
        moc = int(round(p.moc)) if svezi and p.moc is not None else None
        kad = int(round(p.kadenca)) if svezi and p.kadenca is not None else None
        utrip = self.hr.svez_utrip() if self.hr else None
        if utrip is None and svezi and p.srcni_utrip:
            utrip = p.srcni_utrip
        return moc, kad, utrip

    @staticmethod
    def _goni(moc, kad) -> bool:
        return (moc is not None and moc > PRAG_MOC) or (kad is not None and kad > PRAG_KADENCA)

    def _tipke(self, tip, tik: int | None = None) -> list[str]:
        tipke = list(tip.tipke)
        tip.tipke.clear()
        while self.zunanje_tipke:
            tipke.append(self.zunanje_tipke.popleft())
        if tik is not None and tik in self.skript_tipk:
            tipke += list(self.skript_tipk.pop(tik))
        return tipke

    # ------------------------------------------------------------ čakanje na začetek
    async def _cakaj_zacetek(self, tip) -> bool:
        """Čaka, da kolesar 5 s neprekinjeno goni (moč > 15 W ali kadenca > 20). Vrne False ob preklicu."""
        k0 = self.koraki[0]
        vrsta, cilj = self._cilj(k0, 0.5)
        await self._poslji(vrsta, cilj, 0, prisili=True)     # trenažer naj že čaka na začetni (nizki) cilj
        stevec, tik, q_cas = 0, 0, -999
        t0 = time.monotonic()
        self._pisi(f"⏳ {POMOC_CAKANJE}\n")
        while True:
            if self.zapiranje:
                return False
            tipke = self._tipke(tip) + list(self.skript_tipk.pop(-1 - tik, ""))   # testi: negativni ključi
            for ch in tipke:
                c = ch.lower()
                if c in ("s", "z", "\r", "\n"):
                    return True
                if c == "\x03":
                    return False
                if c == "q":
                    if tik - q_cas <= 3:
                        return False
                    q_cas = tik
            tik += 1
            zamik = t0 + tik / self.pospesek - time.monotonic()
            if zamik > 0:
                await asyncio.sleep(zamik)
            moc, kad, utrip = self._beri_podatke()
            stevec = stevec + 1 if self._goni(moc, kad) else 0
            self.stanje = {
                "cakanje": True, "zagon_stevec": stevec, "zagon_potrebno": SEKUNDE_ZAGONA,
                "idx": 0, "stevilo_korakov": len(self.koraki), "korak": k0.opis_dolg(self.ftp),
                "naslednji": self.koraki[1].opis_dolg(self.ftp) if len(self.koraki) > 1 else "",
                "t_koraka": 0, "trajanje_koraka": k0.trajanje, "opravljeno": 0,
                "skupno": sum(k.trajanje for k in self.koraki), "cas": 0,
                "cilj_vrsta": vrsta, "cilj": cilj, "cilj_kadenca": k0.kadenca,
                "moc": moc, "kadenca": kad, "utrip": utrip, "cona": cona(moc, self.ftp),
                "hitrost": round(hitrost_iz_moci(moc, self.masa) * 3.6, 1) if moc else 0.0, "razdalja": 0.0,
                "kj": 0, "kcal": 0, "odmik_w": self.odmik_w, "naklon_popravek": self.naklon_popravek,
                "premor": False, "prosta": self.prosta, "intervali": [], "zadnji_interval": None,
                "trenazer_povezan": bool(self.trenazer.povezan),
                "hr_povezan": bool(self.hr.povezan) if self.hr is not None else None, "koncano": False,
            }
            if self.interaktivno:
                self._pisi(f"\r⏳ Začni goniti … {stevec}/{SEKUNDE_ZAGONA} s   moč {_s(moc)} W  kadenca {_s(kad)}   ")
            if stevec >= SEKUNDE_ZAGONA:
                if self.interaktivno:
                    self._pisi("\n")
                return True

    # ------------------------------------------------------------ intervali
    def _zakljuci_interval(self, k: Korak, idx: int, od: int, v: Voznja, sim_t: int):
        vz = v.vzorci[od:]
        if not vz:
            return

        def povp(xs):
            xs = [x for x in xs if x is not None]
            return round(sum(xs) / len(xs)) if xs else None
        st = {
            "st": len(self.intervali) + 1, "korak": idx + 1, "ime": _ime_koraka(k, self.ftp),
            "opis": k.opis_dolg(self.ftp), "tip": k.tip, "trajanje": len(vz), "nacrt": k.trajanje,
            "moc": povp([x.moc for x in vz]), "utrip": povp([x.hr for x in vz]),
            "kadenca": povp([x.kadenca for x in vz]), "cilj": povp([x.cilj for x in vz]),
            "cilj_kadenca": k.kadenca, "max_moc": max((x.moc for x in vz if x.moc is not None), default=None),
            "test": bool(k.test), "_od": od, "_do": len(v.vzorci),
        }
        st["cona"] = cona(st["moc"], self.ftp)
        self.intervali.append(st)
        self.zadnji_interval = {**st, "ob_cas": len(v.vzorci)}
        if not self.prosta:
            self.obvesti(f"■ {st['ime']}: povp. {_s(st['moc'])} W"
                         + (f" (cilj {st['cilj']} W)" if st["cilj"] is not None else "")
                         + f" · utrip {_s(st['utrip'])} · kadenca {_s(st['kadenca'])}"
                         + f" · {fmt_cas(st['trajanje'])}")

    def intervali_javno(self) -> list[dict]:
        return [{k: v for k, v in x.items() if not k.startswith("_")} for x in self.intervali]

    def _izracunaj_ftp_test(self, v: Voznja):
        if not self.t.test or not v.vzorci:
            return None
        moci = [x.moc for x in v.vzorci]
        bloki = [([x.moc for x in v.vzorci[i["_od"]:i["_do"]]], i["nacrt"]) for i in self.intervali if i["test"]]
        return ftp_test.izracunaj(self.t.test, moci, bloki)

    # ------------------------------------------------------------ glavna zanka
    async def pozeni(self) -> Voznja:
        if not self.koraki:
            raise ValueError("Trening nima korakov")
        skupno_plan = sum(k.trajanje for k in self.koraki)
        with (Tipkovnica() if self.tipkovnica else _BrezTipkovnice()) as tip:
            if self.samodejni_zacetek:
                if not await self._cakaj_zacetek(tip):
                    self.preklicano = True
                    self.koncano_predcasno = True
                    self.voznja = Voznja(ime=self.t.ime, zacetek_ts=time.time(), ftp=self.ftp, vrsta=self.vrsta,
                                         profil=self.profil)
                    try:
                        await self.trenazer.ustavi()
                    except Exception:  # noqa: BLE001
                        pass
                    self.koncano = True
                    self.stanje = {**self.stanje, "koncano": True, "cakanje": False}
                    return self.voznja
            return await self._vozi(tip, skupno_plan)

    async def _vozi(self, tip, skupno_plan: int) -> Voznja:
        zacetek = float(int(time.time()))
        if self.pospesek > 1:
            # pospešena simulacija: da časi ne bodo v prihodnosti, naj se vožnja "konča" zdaj
            zacetek -= int(skupno_plan / 1.0)
        v = Voznja(ime=self.t.ime, zacetek_ts=zacetek, ftp=self.ftp, vrsta=self.vrsta, profil=self.profil)
        self.voznja = v
        idx, t_koraka, sim_t = 0, 0, 0
        zacetek_kroga_idx, zacetek_kroga_ts = 0, v.zacetek_ts
        razdalja = 0.0
        premor_od = None
        q_cas = -999.0
        t0 = time.monotonic()
        tik = 0
        nov_korak = True
        if self.interaktivno:
            self._pisi(f"\n▶ {self.t.ime}  (FTP {self.ftp:.0f} W)\n{POMOC}\n\n")
        while True:
            while idx < len(self.koraki):
                k = self.koraki[idx]
                # ---- tipke
                preskoci = False
                if self.zapiranje:
                    self.koncano_predcasno = True
                for ch in self._tipke(tip, tik):
                    ch = ch.lower()
                    if ch in ("p", " "):
                        if premor_od is None:
                            premor_od = v.zacetek_ts + sim_t
                            await self.trenazer.premor()
                            self._zadnji_cilj = None
                            self.obvesti("⏸  Premor – pritisni p za nadaljevanje.")
                        else:
                            v.premori.append((premor_od, v.zacetek_ts + sim_t))
                            premor_od = None
                            await self.trenazer.nadaljuj()
                            nov_korak = True
                            self.obvesti("▶  Nadaljujem.")
                    elif ch == "n":
                        preskoci = True
                    elif ch in ("+", "="):
                        if k.tip == PROSTO:
                            self.naklon_popravek += 0.5
                        else:
                            self.odmik_w = min(ODMIK_MAX, self.odmik_w + KORAK_W)
                    elif ch in ("-", "_"):
                        if k.tip == PROSTO:
                            self.naklon_popravek -= 0.5
                        else:
                            self.odmik_w = max(ODMIK_MIN, self.odmik_w - KORAK_W)
                    elif ch == "\x03":   # Ctrl+C
                        self.koncano_predcasno = True
                        break
                    elif ch == "q":
                        if sim_t - q_cas <= 3:
                            self.koncano_predcasno = True
                            break
                        q_cas = sim_t
                        self.obvesti("Za konec pritisni q še enkrat (v 3 s).")
                    elif ch == "h":
                        self.obvesti(POMOC_PROSTO if k.tip == PROSTO else POMOC)
                if self.koncano_predcasno:
                    break
                if preskoci and premor_od is None:
                    t_koraka = k.trajanje   # zaključi korak spodaj
                else:
                    # ---- cilj za TO sekundo pošlji takoj (ob začetku koraka brez zamika), nato čakaj sekundo
                    if premor_od is None:
                        vrsta, cilj = self._cilj(k, t_koraka + 0.5)
                        await self._poslji(vrsta, cilj, sim_t, prisili=nov_korak)
                        nov_korak = False
                    tik += 1
                    cilj_cas = t0 + tik / self.pospesek
                    zamik = cilj_cas - time.monotonic()
                    if zamik > 0:
                        await asyncio.sleep(zamik)
                    sim_t += 1
                    if premor_od is not None:
                        self._prikazi(k, idx, t_koraka, sim_t, skupno_plan, None, v, razdalja, True)
                        continue
                    # ---- vzorec
                    moc, kad, utrip = self._beri_podatke()
                    goni = self._goni(moc, kad)
                    if goni and not self._vrti:
                        nov_korak = True          # spet vrti → takoj znova pošlji cilj
                    self._vrti = goni
                    naklon = (k.naklon + self.naklon_popravek) if k.tip == PROSTO else 0.0
                    hitr = hitrost_iz_moci(moc, self.masa, naklon) if moc is not None else None
                    razdalja += hitr or 0.0
                    self.energija.dodaj(moc, utrip)
                    ts = v.zacetek_ts + sim_t - 1
                    v.vzorci.append(Vzorec(ts, moc, kad, utrip, hitr, razdalja,
                                           int(cilj) if vrsta == "moc" else None))
                    t_koraka += 1
                    self._preveri_nizko_moc(vrsta, cilj, moc, kad)
                    pr = self._preostalo_za_pisk(k, t_koraka)
                    if pr is not None:
                        self._pisk(pr)
                    self._prikazi(k, idx, t_koraka, sim_t, skupno_plan, (vrsta, cilj), v, razdalja, False)
                if t_koraka >= k.trajanje:
                    if len(v.vzorci) > zacetek_kroga_idx:
                        v.krogi.append(Krog(_ime_koraka(k, self.ftp), zacetek_kroga_ts, v.zacetek_ts + sim_t,
                                            zacetek_kroga_idx, len(v.vzorci),
                                            _intenzivnost(k, idx, len(self.koraki), self.ftp)))
                        self._zakljuci_interval(k, idx, zacetek_kroga_idx, v, sim_t)
                    zacetek_kroga_idx, zacetek_kroga_ts = len(v.vzorci), v.zacetek_ts + sim_t
                    idx += 1
                    t_koraka = 0
                    self._zadnji_cilj = None
                    nov_korak = True
                    if idx < len(self.koraki):
                        nk = self.koraki[idx]
                        self.obvesti(f"→ Korak {idx + 1}/{len(self.koraki)}: {nk.opis_dolg(self.ftp)}")
                        if not self.interaktivno:
                            self._pisi(f"[{fmt_cas(sim_t)}] Korak {idx + 1}/{len(self.koraki)}: "
                                       f"{nk.opis_dolg(self.ftp)}\n")
            # ---- konec treninga (ali predčasen konec): počakaj, da uporabnik izbere Zaključi / Nadaljuj
            if not self.potrdi_konec or self.zapiranje:
                break
            if premor_od is None:
                premor_od = v.zacetek_ts + sim_t
                try:
                    await self.trenazer.premor()          # upor se sprosti, dokler uporabnik ne odloči
                except Exception:  # noqa: BLE001
                    pass
                self._zadnji_cilj = None
            sim_t_konec = sim_t
            odl, tik, sim_t = await self._cakaj_odlocitev(idx, t_koraka, sim_t, tik, t0, skupno_plan, v, razdalja)
            if odl != "nadaljuj":
                sim_t, premor_od = sim_t_konec, None       # čakanje na odločitev ni del vožnje
                break
            # ---- nadaljuj: stanje je ostalo, kot je bilo (predčasen konec) ali pa sledi prosta vožnja
            v.premori.append((premor_od, v.zacetek_ts + sim_t))
            premor_od = None
            try:
                await self.trenazer.nadaljuj()
            except Exception:  # noqa: BLE001
                pass
            nov_korak = True
            self._zadnji_cilj = None
            self.koncano_predcasno = False
            if idx >= len(self.koraki):
                self.nadaljevanje = True
                self.koraki.append(Korak(PROSTO, 6 * 3600, naklon=0.0, ime="Nadaljevanje"))
                idx, t_koraka = len(self.koraki) - 1, 0
                zacetek_kroga_idx, zacetek_kroga_ts = len(v.vzorci), v.zacetek_ts + sim_t
                self.obvesti("→ Nadaljujem v prosti vožnji (snemanje teče naprej).")
            else:
                self.obvesti("▶ Nadaljujem trening.")
        if premor_od is not None:
            v.premori.append((premor_od, v.zacetek_ts + sim_t))
        if self.koncano_predcasno and len(v.vzorci) > zacetek_kroga_idx and idx < len(self.koraki):
            k = self.koraki[idx]
            v.krogi.append(Krog(_ime_koraka(k, self.ftp), zacetek_kroga_ts, v.zacetek_ts + sim_t,
                                zacetek_kroga_idx, len(v.vzorci), _intenzivnost(k, idx, len(self.koraki), self.ftp)))
            self._zakljuci_interval(k, idx, zacetek_kroga_idx, v, sim_t)
        try:
            await self.trenazer.ustavi()
        except Exception:  # noqa: BLE001
            pass
        self.ftp_test = self._izracunaj_ftp_test(v)
        v.intervali = self.intervali_javno()
        v.ftp_test = self.ftp_test
        v.odmik_w = self.odmik_w
        if self.ftp_test:
            self.obvesti(f"🏁 FTP test: novi FTP ≈ {self.ftp_test['ftp']} W ({self.ftp_test['opis']}).")
        if self.interaktivno:
            self._pisi("\n")
        self._izprazni_sporocila()
        self.koncano = True
        self.stanje["koncano"] = True
        self.stanje["ftp_test"] = self.ftp_test
        self.stanje["intervali"] = v.intervali
        return v

    # ------------------------------------------------------------ prikaz
    def _izprazni_sporocila(self):
        while self.sporocila:
            s = self.sporocila.popleft()
            if self.interaktivno or not s.startswith("→"):
                self._pisi(s + "\n")

    def _posodobi_stanje(self, k, idx, t_koraka, sim_t, skupno_plan, cilj, v, razdalja, premor):
        z = v.vzorci[-1] if v.vzorci else None
        moc = z.moc if z else None
        self.stanje = {
            "cakanje": False,
            "idx": idx,
            "stevilo_korakov": len(self.koraki),
            "korak": k.opis_dolg(self.ftp),
            "naslednji": self.koraki[idx + 1].opis_dolg(self.ftp) if idx + 1 < len(self.koraki) else "",
            "t_koraka": t_koraka,
            "trajanje_koraka": k.trajanje,
            "opravljeno": sum(kk.trajanje for kk in self.koraki[:idx]) + t_koraka,
            "skupno": skupno_plan,
            "cas": len(v.vzorci),
            "cilj_vrsta": cilj[0] if cilj else None,
            "cilj": cilj[1] if cilj else None,
            "cilj_kadenca": k.kadenca,
            "moc": moc,
            "cona": cona(moc, self.ftp),
            "kadenca": z.kadenca if z else None,
            "utrip": z.hr if z else None,
            "hitrost": round((z.hitrost or 0) * 3.6, 1) if z else None,
            "razdalja": round(razdalja / 1000, 2),
            "kj": round(self.energija.kj, 1),
            "kcal": round(self.energija.kcal),
            "odmik_w": self.odmik_w,
            "naklon_popravek": self.naklon_popravek,
            "premor": premor,
            "prosta": self.prosta or self.nadaljevanje,
            "nadaljevanje": self.nadaljevanje,
            "konec_cakanje": False,
            "konec_predcasno": False,
            "pisk": self.pisk_vklopljen,
            "intervali": self.intervali_javno(),
            "zadnji_interval": ({k_: v_ for k_, v_ in self.zadnji_interval.items() if not k_.startswith("_")}
                                if self.zadnji_interval else None),
            "trenazer_povezan": bool(self.trenazer.povezan),
            "hr_povezan": bool(self.hr.povezan) if self.hr is not None else None,
            "koncano": False,
        }

    def _prikazi(self, k: Korak, idx: int, t_koraka: int, sim_t: int, skupno_plan: int, cilj, v: Voznja,
                 razdalja: float, premor: bool):
        self._posodobi_stanje(k, idx, t_koraka, sim_t, skupno_plan, cilj, v, razdalja, premor)
        if not self.interaktivno:
            self._izprazni_sporocila()
            if sim_t % 60 == 0:
                z = v.vzorci[-1] if v.vzorci else None
                cil = f"{cilj[1]:.0f} W" if cilj and cilj[0] == "moc" else (f"naklon {cilj[1]} %" if cilj else "-")
                self._pisi(f"[{fmt_cas(sim_t)}] korak {idx + 1}/{len(self.koraki)} cilj {cil} | "
                           f"moč {_s(z and z.moc)} W | kadenca {_s(z and z.kadenca)} | utrip {_s(z and z.hr)} | "
                           f"{razdalja / 1000:.2f} km | {self.energija.kj:.0f} kJ {self.energija.kcal:.0f} kcal\n")
            return
        z = v.vzorci[-1] if v.vzorci else None
        opravljeno = sum(kk.trajanje for kk in self.koraki[:idx]) + t_koraka
        sirina = 30
        polno = int(sirina * min(1.0, t_koraka / max(1, k.trajanje)))
        vrstica_napredka = "█" * polno + "░" * (sirina - polno)
        if cilj is None:
            cilj_txt = "—"
        elif cilj[0] == "moc":
            cilj_txt = f"{cilj[1]:.0f} W"
        elif cilj[0] == "naklon":
            cilj_txt = f"naklon {cilj[1]:+.1f} %"
        else:
            cilj_txt = f"upor {cilj[1]:.0f} %"
        moc = z.moc if z else None
        razlika = ""
        if cilj and cilj[0] == "moc" and moc is not None:
            d = moc - cilj[1]
            razlika = f" ({d:+.0f})"
        naslednji = self.koraki[idx + 1].opis_dolg(self.ftp) if idx + 1 < len(self.koraki) else "konec"
        hr_txt = _s(z and z.hr)
        if self.hr is not None and not self.hr.povezan:
            hr_txt = "ni povezave"
        trenazer_txt = "" if self.trenazer.povezan else "  ⚠ trenažer ni povezan"
        c = cona(moc, self.ftp)
        kad_cilj = f"/{k.kadenca}" if k.kadenca else ""
        vrstice = [
            f"{'⏸  PREMOR  ' if premor else ''}Korak {idx + 1}/{len(self.koraki)}: {k.opis_dolg(self.ftp)}",
            f"  {vrstica_napredka}  še {fmt_cas(k.trajanje - t_koraka)}   "
            f"skupaj {fmt_cas(opravljeno)} / {fmt_cas(skupno_plan)}",
            f"  Cilj: {cilj_txt:>12}   Moč: {_s(moc):>4} W{razlika:<7}{f'C{c}' if c else '':<3} "
            f"Kadenca: {_s(z and z.kadenca):>3}{kad_cilj}   "
            f"Utrip: {hr_txt:>3}   {(z.hitrost or 0) * 3.6 if z else 0:4.1f} km/h   {razdalja / 1000:5.2f} km{trenazer_txt}",
            f"  Energija: {self.energija.kj:5.0f} kJ  {self.energija.kcal:5.0f} kcal   "
            f"Odmik: {self.odmik_w:+d} W   Naslednji: {naslednji}",
        ]
        out = ""
        if self._narisanih:
            out += f"\x1b[{self._narisanih}F\x1b[J"
        while self.sporocila:
            out += self.sporocila.popleft() + "\n"
        out += "\n".join(vrstice) + "\n"
        self._narisanih = len(vrstice)
        self._pisi(out)


class _BrezTipkovnice:
    def __init__(self):
        self.tipke: deque[str] = deque()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def _s(x) -> str:
    return "—" if x is None or x is False else str(x)
