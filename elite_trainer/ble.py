"""Bluetooth LE: FTMS trenažer (Elite Suito) in merilec srčnega utripa (Garmin HRM-Pro).

Po specifikaciji Bluetooth Fitness Machine Service 1.0 in Heart Rate Service 1.0.
"""
from __future__ import annotations

import asyncio
import logging
import struct
import time
from dataclasses import dataclass, field
from typing import Any, Callable

log = logging.getLogger("elite_trainer.ble")


def uuid16(x: int) -> str:
    return f"0000{x:04x}-0000-1000-8000-00805f9b34fb"


FTMS_SERVICE = uuid16(0x1826)
FTMS_FEATURE = uuid16(0x2ACC)
INDOOR_BIKE_DATA = uuid16(0x2AD2)
SUPPORTED_RESISTANCE = uuid16(0x2AD6)
SUPPORTED_POWER = uuid16(0x2AD8)
CONTROL_POINT = uuid16(0x2AD9)
MACHINE_STATUS = uuid16(0x2ADA)
HR_SERVICE = uuid16(0x180D)
HR_MEASUREMENT = uuid16(0x2A37)
BATTERY_LEVEL = uuid16(0x2A19)

# Control Point op kode
OP_REQUEST_CONTROL = 0x00
OP_RESET = 0x01
OP_SET_RESISTANCE = 0x04
OP_SET_TARGET_POWER = 0x05
OP_START_RESUME = 0x07
OP_STOP_PAUSE = 0x08
OP_SIMULATION = 0x11
OP_RESPONSE = 0x80

REZULTATI = {
    0x01: "uspeh",
    0x02: "ukaz ni podprt",
    0x03: "neveljaven parameter",
    0x04: "ukaz ni uspel",
    0x05: "upravljanje ni dovoljeno",
}


# ---------------------------------------------------------------- dekodiranje
@dataclass
class PodatkiKolesa:
    moc: int | None = None          # W
    kadenca: float | None = None    # rpm
    hitrost: float | None = None    # km/h
    razdalja: int | None = None     # m (skupna, od trenažerja)
    upor: int | None = None
    srcni_utrip: int | None = None
    cas: float = field(default_factory=time.monotonic)


def razcleni_indoor_bike_data(data: bytes) -> dict[str, Any]:
    """Indoor Bike Data (0x2AD2). Vrne le polja, ki so prisotna v sporočilu."""
    if len(data) < 2:
        raise ValueError("prekratko sporočilo")
    flags = struct.unpack_from("<H", data, 0)[0]
    i = 2
    out: dict[str, Any] = {}

    def vzemi(fmt: str):
        nonlocal i
        v = struct.unpack_from(fmt, data, i)[0]
        i += struct.calcsize(fmt)
        return v

    if not flags & 0x0001:            # bit 0 = More Data; 0 => hitrost JE prisotna
        out["hitrost"] = vzemi("<H") / 100.0
    if flags & 0x0002:
        out["povp_hitrost"] = vzemi("<H") / 100.0
    if flags & 0x0004:
        out["kadenca"] = vzemi("<H") / 2.0
    if flags & 0x0008:
        out["povp_kadenca"] = vzemi("<H") / 2.0
    if flags & 0x0010:
        b = data[i:i + 3]
        i += 3
        out["razdalja"] = b[0] | (b[1] << 8) | (b[2] << 16)
    if flags & 0x0020:
        out["upor"] = vzemi("<h")
    if flags & 0x0040:
        out["moc"] = vzemi("<h")
    if flags & 0x0080:
        out["povp_moc"] = vzemi("<h")
    if flags & 0x0100:
        out["energija_kcal"] = vzemi("<H")
        vzemi("<H")   # energija na uro
        vzemi("<B")   # energija na minuto
    if flags & 0x0200:
        out["srcni_utrip"] = vzemi("<B")
    if flags & 0x0400:
        vzemi("<B")   # MET
    if flags & 0x0800:
        out["pretecen_cas"] = vzemi("<H")
    if flags & 0x1000:
        out["preostali_cas"] = vzemi("<H")
    return out


def sestavi_indoor_bike_data(hitrost=None, kadenca=None, razdalja=None, moc=None, srcni_utrip=None) -> bytes:
    """Obratno od razčlenjevanja – uporablja simulator (in testi)."""
    flags = 0
    body = b""
    if hitrost is None:
        flags |= 0x0001
    else:
        body += struct.pack("<H", int(round(hitrost * 100)))
    if kadenca is not None:
        flags |= 0x0004
        body += struct.pack("<H", int(round(kadenca * 2)))
    if razdalja is not None:
        flags |= 0x0010
        r = int(razdalja) & 0xFFFFFF
        body += bytes((r & 0xFF, (r >> 8) & 0xFF, (r >> 16) & 0xFF))
    if moc is not None:
        flags |= 0x0040
        body += struct.pack("<h", int(round(moc)))
    if srcni_utrip is not None:
        flags |= 0x0200
        body += struct.pack("<B", int(srcni_utrip))
    return struct.pack("<H", flags) + body


def razcleni_hr(data: bytes) -> tuple[int, list[float]]:
    """Heart Rate Measurement (0x2A37): vrne (utrip, RR intervali v s)."""
    flags = data[0]
    i = 1
    if flags & 0x01:
        hr = struct.unpack_from("<H", data, i)[0]
        i += 2
    else:
        hr = data[i]
        i += 1
    if flags & 0x08:
        i += 2  # energy expended
    rr = []
    if flags & 0x10:
        while i + 1 < len(data):
            rr.append(struct.unpack_from("<H", data, i)[0] / 1024.0)
            i += 2
    return hr, rr


def sestavi_hr(hr: int, rr: list[float] | None = None) -> bytes:
    flags = 0x10 if rr else 0
    if hr > 255:
        flags |= 0x01
        body = struct.pack("<H", hr)
    else:
        body = struct.pack("<B", hr)
    for r in rr or []:
        body += struct.pack("<H", int(r * 1024))
    return bytes([flags]) + body


def ukaz_ciljna_moc(w: int) -> bytes:
    return struct.pack("<Bh", OP_SET_TARGET_POWER, max(0, min(int(round(w)), 2000)))


def ukaz_simulacija(naklon_pct: float, veter_ms: float = 0.0, crr: float = 0.004, cw: float = 0.51) -> bytes:
    return struct.pack("<BhhBB", OP_SIMULATION,
                       int(round(veter_ms * 1000)),
                       int(round(max(-40, min(40, naklon_pct)) * 100)),
                       max(0, min(255, int(round(crr * 10000)))),
                       max(0, min(255, int(round(cw * 100)))))


# ---------------------------------------------------------------- iskanje
@dataclass
class NajdenaNaprava:
    naslov: str
    ime: str
    rssi: int | None
    je_trenazer: bool
    je_hr: bool
    naprava: Any = None


def _ustreza(ime: str, vzorci: list[str]) -> bool:
    ime = (ime or "").lower()
    return any(v.lower() in ime for v in vzorci if v)


async def isci(cas: float = 6.0, trenazer_imena=("SUITO",), hr_imena=("HRM",), skener=None) -> list[NajdenaNaprava]:
    if skener is None:
        from bleak import BleakScanner
        skener = BleakScanner
    rezultati = await skener.discover(timeout=cas, return_adv=True)
    out = []
    for naslov, (dev, adv) in rezultati.items():
        ime = adv.local_name or dev.name or ""
        uuids = [u.lower() for u in (adv.service_uuids or [])]
        ftms = FTMS_SERVICE in uuids or _ustreza(ime, list(trenazer_imena))
        hr = (HR_SERVICE in uuids or _ustreza(ime, list(hr_imena))) and FTMS_SERVICE not in uuids
        if ftms or hr:
            out.append(NajdenaNaprava(naslov, ime or "(brez imena)", adv.rssi, ftms, hr, dev))
    out.sort(key=lambda d: -(d.rssi or -999))
    return out


# ---------------------------------------------------------------- osnovna povezava z obnovo
class _Povezava:
    """Skupna logika: poveži, ob izpadu samodejno ponovno poveži."""

    VRSTA = "naprava"
    STORITEV = ""

    def __init__(self, naslov: str = "", imena: list[str] | None = None, odjemalec=None, skener=None,
                 obvesti: Callable[[str], None] | None = None, zamik_obnove: float = 3.0):
        self.naslov = naslov or ""
        self.imena = imena or []
        self._tovarna = odjemalec          # za simulacijo/teste: callable(naslov, disconnected_callback)
        self._skener = skener
        self.obvesti = obvesti or (lambda s: None)
        self.zamik_obnove = zamik_obnove
        self.client = None
        self.ime = ""
        self.povezan = False
        self._konec = False
        self._obnova: asyncio.Task | None = None
        self.stevilo_obnov = 0
        self._loop: asyncio.AbstractEventLoop | None = None

    async def najdi(self, cas: float = 8.0) -> NajdenaNaprava | None:
        naprave = await isci(cas, trenazer_imena=self.imena if self.VRSTA == "trenažer" else [],
                             hr_imena=self.imena if self.VRSTA != "trenažer" else [], skener=self._skener)
        for n in naprave:
            if (self.VRSTA == "trenažer" and n.je_trenazer) or (self.VRSTA != "trenažer" and n.je_hr):
                return n
        return None

    def _nov_odjemalec(self, cilj):
        if self._tovarna:
            return self._tovarna(cilj, self._ob_izpadu)
        from bleak import BleakClient
        return BleakClient(cilj, disconnected_callback=self._ob_izpadu, timeout=20)

    async def povezi(self, cas_iskanja: float = 8.0) -> bool:
        self._loop = asyncio.get_running_loop()
        cilj = self.naslov
        if not cilj:
            self.obvesti(f"Iščem {self.VRSTA} ...")
            n = await self.najdi(cas_iskanja)
            if not n:
                return False
            self.naslov, self.ime = n.naslov, n.ime
            cilj = n.naprava if n.naprava is not None else n.naslov
        self.client = self._nov_odjemalec(cilj)
        await self.client.connect()
        self.ime = self.ime or getattr(self.client, "name", "") or self.naslov
        await self._po_povezavi()
        self.povezan = True
        return True

    async def _po_povezavi(self):
        raise NotImplementedError

    def _ob_izpadu(self, _client=None):
        if self._konec:
            return
        self.povezan = False
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        loop.call_soon_threadsafe(self._zacni_obnovo)

    def _zacni_obnovo(self):
        if self._konec or self.povezan:
            return
        self.obvesti(f"⚠ {self.VRSTA} ({self.ime}) je prekinil povezavo – poskušam znova ...")
        for f in getattr(self, "_odgovori", {}).values():
            if not f.done():
                f.cancel()
        if self._obnova is None or self._obnova.done():
            self._obnova = asyncio.ensure_future(self._obnavljaj())

    async def _obnavljaj(self):
        while not self._konec and not self.povezan:
            await asyncio.sleep(self.zamik_obnove)
            if self._konec:
                return
            try:
                self.client = self._nov_odjemalec(self.naslov)
                await asyncio.wait_for(self.client.connect(), timeout=25)
                await self._po_povezavi()
                self.povezan = True
                self.stevilo_obnov += 1
                self.obvesti(f"✓ {self.VRSTA} ({self.ime}) spet povezan.")
            except Exception as e:  # noqa: BLE001
                log.debug("obnova ni uspela: %s", e)

    async def prekini(self):
        self._konec = True
        if self._obnova and not self._obnova.done():
            self._obnova.cancel()
        if self.client is not None:
            try:
                await self.client.disconnect()
            except Exception:  # noqa: BLE001
                pass
        self.povezan = False


# ---------------------------------------------------------------- trenažer
class FtmsTrenazer(_Povezava):
    VRSTA = "trenažer"

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.podatki = PodatkiKolesa()
        self._odgovori: dict[int, asyncio.Future] = {}
        self._kljucavnica = asyncio.Lock()
        self.razpon_upora: tuple[float, float] | None = None
        self.razpon_moci: tuple[int, int] | None = None
        self.min_moc_javljen: int | None = None   # najmanjša ciljna moč, ki jo trenažer javi (samo informativno)
        self.zavrnjena_moc: int | None = None     # najnižji cilj, ki ga je trenažer zavrnil (neveljaven parameter)
        self.zadnji_ukaz: tuple | None = None     # za ponovno nastavitev po obnovi
        self.napake = 0
        self._upor_2_bajta = False

    async def _po_povezavi(self):
        c = self.client
        await c.start_notify(INDOOR_BIKE_DATA, self._ob_podatkih)
        await c.start_notify(CONTROL_POINT, self._ob_odgovoru)   # indikacije
        try:
            await c.start_notify(MACHINE_STATUS, lambda s, d: None)
        except Exception:  # noqa: BLE001
            pass
        try:
            b = await c.read_gatt_char(SUPPORTED_RESISTANCE)
            mn, mx, _ = struct.unpack_from("<hhH", b, 0)
            self.razpon_upora = (mn / 10.0, mx / 10.0)
        except Exception:  # noqa: BLE001
            self.razpon_upora = None
        try:
            b = await c.read_gatt_char(SUPPORTED_POWER)
            mn, mx, _ = struct.unpack_from("<hhH", b, 0)
            # Javljeni najmanjši cilj si le zapomnimo (za dnevnik in opozorilo). Ciljne moči NIKOLI ne dvigujemo
            # na ta minimum: prej je to tiho pretvorilo npr. cilj 80 W v 100 W, zaslon pa je še vedno kazal 80 W.
            self.min_moc_javljen = mn if mn > 0 else None
            self.razpon_moci = (0, mx if mx > 0 else 2000)
            log.info("FTMS razpon moči: javljeno %s–%s W, pošiljam cilje od 0 do %s W", mn, mx, self.razpon_moci[1])
        except Exception:  # noqa: BLE001
            self.razpon_moci = None
        rez = await self._ukaz(bytes([OP_REQUEST_CONTROL]))
        if rez != 0x01:
            raise RuntimeError(f"Trenažer ni dovolil upravljanja ({REZULTATI.get(rez, rez)}). "
                               "Je morda povezan z drugo aplikacijo (Zwift, MyWhoosh, My E-Training)?")
        await self._ukaz(bytes([OP_START_RESUME]))
        if self.zadnji_ukaz:
            await self._ponovi_zadnji()

    def _ob_podatkih(self, _s, data: bytearray):
        try:
            d = razcleni_indoor_bike_data(bytes(data))
        except Exception as e:  # noqa: BLE001
            log.debug("neveljavni podatki: %s", e)
            return
        p = self.podatki
        for k in ("moc", "kadenca", "hitrost", "razdalja", "upor", "srcni_utrip"):
            if k in d:
                setattr(p, k, d[k])
        p.cas = time.monotonic()

    def _ob_odgovoru(self, _s, data: bytearray):
        data = bytes(data)
        if len(data) >= 3 and data[0] == OP_RESPONSE:
            f = self._odgovori.pop(data[1], None)
            if f and not f.done():
                f.set_result(data[2])

    async def _ukaz(self, paket: bytes, cakaj: float = 4.0) -> int | None:
        async with self._kljucavnica:
            loop = asyncio.get_running_loop()
            f = loop.create_future()
            self._odgovori[paket[0]] = f
            try:
                await self.client.write_gatt_char(CONTROL_POINT, paket, response=True)
                return await asyncio.wait_for(f, timeout=cakaj)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                if asyncio.current_task() and asyncio.current_task().cancelling():
                    raise
                self.napake += 1
                log.debug("ni odgovora na ukaz 0x%02x", paket[0])
                return None
            except Exception as e:  # noqa: BLE001
                self.napake += 1
                log.debug("ukaz 0x%02x ni uspel: %s", paket[0], e)
                return None
            finally:
                self._odgovori.pop(paket[0], None)

    async def nastavi_moc(self, w: float) -> int | None:
        """Set Target Power (0x05). Vrne kodo rezultata (0x01 = uspeh) ali None (ni odgovora)."""
        w = max(0, int(round(w)))
        if self.razpon_moci:
            w = min(self.razpon_moci[1], w)          # navzgor omejimo, navzdol NE (glej _po_povezavi)
        self.zadnji_ukaz = ("moc", w)
        if not self.povezan:
            return None
        rez = await self._ukaz(ukaz_ciljna_moc(w))
        if rez == 0x05:
            # trenažer je izgubil nadzor (npr. po resetu ali drugi aplikaciji) → znova zahtevaj nadzor in start
            log.info("ciljna moč zavrnjena (nadzor ni dovoljen) – znova zahtevam nadzor")
            if await self._ukaz(bytes([OP_REQUEST_CONTROL])) == 0x01:
                await self._ukaz(bytes([OP_START_RESUME]))
                rez = await self._ukaz(ukaz_ciljna_moc(w))
        if rez == 0x03 and self.min_moc_javljen and w < self.min_moc_javljen:
            # trenažer res ne sprejme tako nizkega cilja → poskusi z njegovim najnižjim in to jasno povej
            prej = self.zavrnjena_moc
            self.zavrnjena_moc = w if prej is None else min(prej, w)
            if prej is None or w < prej:
                self.obvesti(f"⚠ Trenažer ne sprejme ciljne moči {w} W (najmanj {self.min_moc_javljen} W).")
            log.warning("ciljna moč %s W zavrnjena (javljen minimum %s W)", w, self.min_moc_javljen)
            rez = await self._ukaz(ukaz_ciljna_moc(self.min_moc_javljen))
        if rez != 0x01:
            log.info("ciljna moč %s W: rezultat %s", w, REZULTATI.get(rez, rez))
        return rez

    async def nastavi_naklon(self, naklon: float) -> int | None:
        self.zadnji_ukaz = ("naklon", naklon)
        if not self.povezan:
            return None
        return await self._ukaz(ukaz_simulacija(naklon))

    async def nastavi_upor(self, odstotek: float) -> int | None:
        """Upor v % (0–100) razpona, ki ga podpira trenažer."""
        self.zadnji_ukaz = ("upor", odstotek)
        if not self.povezan:
            return None
        mn, mx = self.razpon_upora or (0.0, 100.0)
        nivo = mn + (mx - mn) * max(0.0, min(100.0, odstotek)) / 100.0
        raw = int(round(nivo * 10))   # ločljivost 0.1
        if not self._upor_2_bajta and 0 <= raw <= 255:
            rez = await self._ukaz(struct.pack("<BB", OP_SET_RESISTANCE, raw))
            if rez != 0x03:
                return rez
            self._upor_2_bajta = True   # nekateri trenažerji pričakujejo SINT16
        return await self._ukaz(struct.pack("<Bh", OP_SET_RESISTANCE, raw))

    async def _ponovi_zadnji(self):
        vrsta, v = self.zadnji_ukaz
        if vrsta == "moc":
            await self._ukaz(ukaz_ciljna_moc(v))
        elif vrsta == "naklon":
            await self._ukaz(ukaz_simulacija(v))
        elif vrsta == "upor":
            await self.nastavi_upor(v)

    async def pripravi(self):
        """Pred novo vožnjo znova zahtevaj nadzor in start (po prejšnjem Reset)."""
        if self.povezan:
            rez = await self._ukaz(bytes([OP_REQUEST_CONTROL]))
            if rez not in (0x01, None):
                raise RuntimeError(f"Trenažer ni dovolil upravljanja ({REZULTATI.get(rez, rez)}).")
            await self._ukaz(bytes([OP_START_RESUME]))
            self.zadnji_ukaz = None

    async def premor(self):
        if self.povezan:
            await self._ukaz(bytes([OP_STOP_PAUSE, 0x02]))

    async def nadaljuj(self):
        if self.povezan:
            await self._ukaz(bytes([OP_START_RESUME]))
            if self.zadnji_ukaz:
                await self._ponovi_zadnji()

    async def ustavi(self):
        if self.povezan:
            await self._ukaz(bytes([OP_STOP_PAUSE, 0x01]), cakaj=2)
            await self._ukaz(bytes([OP_RESET]), cakaj=2)


# ---------------------------------------------------------------- srčni utrip
class MerilecUtripa(_Povezava):
    VRSTA = "merilec srčnega utripa"

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.utrip: int | None = None
        self.cas = 0.0

    async def _po_povezavi(self):
        await self.client.start_notify(HR_MEASUREMENT, self._ob_utripu)

    def _ob_utripu(self, _s, data: bytearray):
        try:
            hr, _ = razcleni_hr(bytes(data))
        except Exception:  # noqa: BLE001
            return
        if 0 < hr < 250:
            self.utrip = hr
            self.cas = time.monotonic()

    def svez_utrip(self, star: float = 5.0) -> int | None:
        if self.utrip is None or time.monotonic() - self.cas > star:
            return None
        return self.utrip
