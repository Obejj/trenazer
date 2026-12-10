"""Simulator: lažen Elite Suito (FTMS) in lažen HRM-Pro na ravni Bluetooth sporočil.

Simulator govori ISTI protokol kot pravi trenažer (bajti FTMS/HR), zato se v
simulaciji preizkusi tudi prava koda za FTMS in srčni utrip.
"""
from __future__ import annotations

import asyncio
import math
import random
import struct
from types import SimpleNamespace

from . import ble


def hitrost_iz_moci(moc: float, masa: float, naklon: float = 0.0) -> float:
    """Hitrost (m/s) na cesti pri dani moči (preprost fizikalni model)."""
    if moc <= 0:
        return 0.0
    g, rho, cda, crr = 9.81, 1.2, 0.32, 0.004
    sin_a = math.sin(math.atan(naklon / 100))
    v = 5.0
    for _ in range(60):
        f = 0.5 * rho * cda * v ** 3 + (crr * masa * g + masa * g * sin_a) * v - moc
        df = 1.5 * rho * cda * v ** 2 + (crr * masa * g + masa * g * sin_a)
        if df <= 0:
            break
        v = max(0.3, v - f / df)
    return v


class LazenSuito:
    """Lažen BleakClient za FTMS trenažer."""

    def __init__(self, cilj, ob_izpadu, *, pospesek: float = 1.0, masa: float = 84.0, ftp: float = 206,
                 izpad_po: float | None = None, seme: int = 1, min_moc: int = 0, zavrni_pod_min: bool = False):
        self.name = "SUITO (simulacija)"
        self.min_moc = min_moc                    # kar trenažer javi v Supported Power Range
        self.zavrni_pod_min = zavrni_pod_min      # ali ukaz z nižjo močjo zavrne (neveljaven parameter)
        self.address = "SIM-SUITO"
        self.is_connected = False
        self._ob_izpadu = ob_izpadu
        self._pospesek = pospesek
        self._masa = masa
        self._ftp = ftp
        self._cb: dict[str, object] = {}
        self._task = None
        self._rng = random.Random(seme)
        self.nadzor = False
        self.tece = False
        self.nacin = ("moc", ftp * 0.5)
        self.moc = 0.0
        self.kadenca = 0.0
        self.razdalja = 0.0
        self.ukazi: list[bytes] = []
        self._izpad_po = izpad_po

    async def connect(self, **_):
        await asyncio.sleep(0.01)
        self.is_connected = True
        self._task = asyncio.ensure_future(self._oddajaj())
        return True

    async def disconnect(self):
        self.is_connected = False
        if self._task:
            self._task.cancel()

    async def start_notify(self, uuid, cb, **_):
        self._cb[uuid] = cb

    async def read_gatt_char(self, uuid):
        if uuid == ble.SUPPORTED_RESISTANCE:
            return struct.pack("<hhH", 0, 1000, 10)    # 0.0–100.0, korak 1.0
        if uuid == ble.SUPPORTED_POWER:
            return struct.pack("<hhH", self.min_moc, 900, 1)      # Suito: do 900 W
        raise KeyError(uuid)

    async def write_gatt_char(self, uuid, data, response=None):
        if not self.is_connected:
            raise ConnectionError("ni povezave")
        data = bytes(data)
        self.ukazi.append(data)
        op = data[0]
        rez = 0x01
        if op == ble.OP_REQUEST_CONTROL:
            self.nadzor = True
        elif not self.nadzor:
            rez = 0x05
        elif op == ble.OP_START_RESUME:
            self.tece = True
        elif op == ble.OP_STOP_PAUSE:
            self.tece = False
        elif op == ble.OP_RESET:
            self.nadzor = False
        elif op == ble.OP_SET_TARGET_POWER:
            w = struct.unpack_from("<h", data, 1)[0]
            if self.zavrni_pod_min and w < self.min_moc:
                rez = 0x03
            else:
                self.nacin = ("moc", w)
        elif op == ble.OP_SIMULATION:
            _, veter, naklon, crr, cw = struct.unpack("<BhhBB", data)
            self.nacin = ("naklon", naklon / 100)
        elif op == ble.OP_SET_RESISTANCE:
            if len(data) == 2:
                self.nacin = ("upor", data[1] / 10)
            elif len(data) == 3:
                self.nacin = ("upor", struct.unpack_from("<h", data, 1)[0] / 10)
            else:
                rez = 0x03
        else:
            rez = 0x02
        cb = self._cb.get(ble.CONTROL_POINT)
        if cb:
            asyncio.get_running_loop().call_later(0.005, cb, None, bytearray([ble.OP_RESPONSE, op, rez]))

    async def _oddajaj(self):
        dt = 0.25
        t = 0.0
        try:
            while self.is_connected:
                await asyncio.sleep(dt / self._pospesek)
                t += dt
                self._korak_fizike(dt)
                hitrost = hitrost_iz_moci(self.moc, self._masa) * 3.6 if self.kadenca > 0 else 0.0
                self.razdalja += hitrost / 3.6 * dt
                cb = self._cb.get(ble.INDOOR_BIKE_DATA)
                if cb:
                    # Elite pošilja podatke razdeljene v dve sporočili (More Data)
                    cb(None, bytearray(ble.sestavi_indoor_bike_data(hitrost=hitrost, kadenca=self.kadenca)))
                    cb(None, bytearray(ble.sestavi_indoor_bike_data(razdalja=self.razdalja, moc=self.moc)))
                if self._izpad_po and t >= self._izpad_po:
                    self._izpad_po = None
                    self.is_connected = False
                    self.nadzor = False
                    self._ob_izpadu(self)
                    return
        except asyncio.CancelledError:
            pass

    def _korak_fizike(self, dt):
        r = self._rng
        vrsta, v = self.nacin
        if not self.tece:
            cilj = 0.0
            self.kadenca = max(0.0, self.kadenca - 20 * dt)
        else:
            self.kadenca += (88 + r.uniform(-3, 3) - self.kadenca) * 0.3
            if vrsta == "moc":
                cilj = float(v)
            elif vrsta == "naklon":
                cilj = self._ftp * 0.55 + v * 15
            else:
                cilj = 60 + v * 3
        self.moc += (cilj - self.moc) * min(1.0, dt * 1.2)
        self.moc = max(0.0, self.moc + (r.uniform(-4, 4) if self.tece else 0))


class LazenHrm:
    """Lažen BleakClient za Garmin HRM-Pro."""

    def __init__(self, cilj, ob_izpadu, *, pospesek: float = 1.0, trenazer=None,
                 izpad_po: float | None = None):
        self.name = "HRM-Pro:123456 (simulacija)"
        self.address = "SIM-HRM"
        self.is_connected = False
        self._ob_izpadu = ob_izpadu
        self._pospesek = pospesek
        self._trenazer = trenazer
        self._cb = None
        self._task = None
        self._izpad_po = izpad_po
        self.hr = 72.0

    async def connect(self, **_):
        await asyncio.sleep(0.01)
        self.is_connected = True
        self._task = asyncio.ensure_future(self._oddajaj())

    async def disconnect(self):
        self.is_connected = False
        if self._task:
            self._task.cancel()

    async def start_notify(self, uuid, cb, **_):
        assert uuid == ble.HR_MEASUREMENT
        self._cb = cb

    async def _oddajaj(self):
        t = 0.0
        try:
            while self.is_connected:
                await asyncio.sleep(1.0 / self._pospesek)
                t += 1
                t_ = self._trenazer() if callable(self._trenazer) else self._trenazer
                moc = t_.moc if t_ is not None else 120
                cilj = 70 + moc * 0.45
                self.hr += (cilj - self.hr) * 0.05
                if self._cb:
                    self._cb(None, bytearray(ble.sestavi_hr(int(round(self.hr)), [60 / self.hr])))
                if self._izpad_po and t >= self._izpad_po:
                    self._izpad_po = None
                    self.is_connected = False
                    self._ob_izpadu(self)
                    return
        except asyncio.CancelledError:
            pass


class LazenSkener:
    """Lažen BleakScanner.discover – vrne simuliran Suito in HRM-Pro."""

    @staticmethod
    async def discover(timeout=5.0, return_adv=True, **_):
        def adv(ime, uuids, rssi):
            return SimpleNamespace(local_name=ime, service_uuids=uuids, rssi=rssi)
        return {
            "SIM-SUITO": (SimpleNamespace(name="SUITO 123", address="SIM-SUITO"),
                          adv("SUITO 123", [ble.FTMS_SERVICE], -50)),
            "SIM-HRM": (SimpleNamespace(name="HRM-Pro:123456", address="SIM-HRM"),
                        adv("HRM-Pro:123456", [ble.HR_SERVICE], -60)),
            "SIM-TV": (SimpleNamespace(name="TV", address="SIM-TV"), adv("TV", [], -40)),
        }


class Simulacija:
    """Sestavi tovarni odjemalcev, ki si delita stanje (HR sledi moči)."""

    def __init__(self, pospesek=1.0, masa=84.0, ftp=206, izpad_trenazerja=None, izpad_hr=None,
                 min_moc: int = 0, zavrni_pod_min: bool = False):
        self.min_moc = min_moc
        self.zavrni_pod_min = zavrni_pod_min
        self.pospesek = pospesek
        self.masa = masa
        self.ftp = ftp
        self.izpad_trenazerja = izpad_trenazerja
        self.izpad_hr = izpad_hr
        self.suito: LazenSuito | None = None
        self.hrm: LazenHrm | None = None

    def tovarna_trenazerja(self, cilj, ob_izpadu):
        izpad = self.izpad_trenazerja
        self.izpad_trenazerja = None   # izpad samo enkrat
        self.suito = LazenSuito(cilj, ob_izpadu, pospesek=self.pospesek, masa=self.masa, ftp=self.ftp,
                                izpad_po=izpad, min_moc=self.min_moc, zavrni_pod_min=self.zavrni_pod_min)
        return self.suito

    def tovarna_hr(self, cilj, ob_izpadu):
        izpad = self.izpad_hr
        self.izpad_hr = None
        self.hrm = LazenHrm(cilj, ob_izpadu, pospesek=self.pospesek, trenazer=lambda: self.suito, izpad_po=izpad)
        return self.hrm
