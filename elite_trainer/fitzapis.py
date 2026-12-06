"""Zapis vožnje v datoteko .fit (Garmin FIT, aktivnost) in preverjanje datoteke."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

from fit_tool.fit_file_builder import FitFileBuilder
from fit_tool.profile.messages.activity_message import ActivityMessage
from fit_tool.profile.messages.device_info_message import DeviceInfoMessage
from fit_tool.profile.messages.event_message import EventMessage
from fit_tool.profile.messages.file_id_message import FileIdMessage
from fit_tool.profile.messages.lap_message import LapMessage
from fit_tool.profile.messages.record_message import RecordMessage
from fit_tool.profile.messages.session_message import SessionMessage
from fit_tool.profile.messages.sport_message import SportMessage
from fit_tool.profile.profile_type import (Activity, Event, EventType, FileType, Intensity, LapTrigger,
                                           Manufacturer, SessionTrigger, Sport, SubSport)

from .kalorije import izracunaj as izracunaj_kalorije
from .workouts import normalizirana_moc


@dataclass
class Vzorec:
    ts: float              # unix čas (s)
    moc: int | None
    kadenca: int | None
    hr: int | None
    hitrost: float | None  # m/s
    razdalja: float        # m (skupna)
    cilj: int | None = None


@dataclass
class Krog:
    ime: str
    zacetek_ts: float
    konec_ts: float
    od: int                # indeks prvega vzorca
    do: int                # indeks za zadnjim vzorcem
    intenzivnost: str = "active"   # warmup / active / rest / cooldown


@dataclass
class Voznja:
    ime: str
    zacetek_ts: float
    vzorci: list[Vzorec] = field(default_factory=list)
    krogi: list[Krog] = field(default_factory=list)
    premori: list[tuple[float, float]] = field(default_factory=list)   # (ustavljeno, nadaljevano)
    ftp: float = 206
    vrsta: str = "indoor_cycling"
    profil: dict | None = None      # teža/starost/spol za oceno kalorij iz utripa
    intervali: list[dict] = field(default_factory=list)   # povprečja po intervalih (za povzetek)
    ftp_test: dict | None = None    # rezultat FTP testa (če je bil trening test)
    odmik_w: int = 0                # končni odmik ciljne moči (±5 W gumba)

    @property
    def konec_ts(self) -> float:
        return self.vzorci[-1].ts + 1 if self.vzorci else self.zacetek_ts


def _ms(ts: float) -> int:
    return int(round(ts * 1000))


def _povp(v):
    v = [x for x in v if x is not None]
    return sum(v) / len(v) if v else None


def _maks(v):
    v = [x for x in v if x is not None]
    return max(v) if v else None


def _statistika(vz: list[Vzorec], ftp: float, razdalja_pred: float = 0.0, profil: dict | None = None) -> dict:
    moci = [x.moc if x.moc is not None else 0 for x in vz]
    np_ = normalizirana_moc(moci) if moci else 0
    if_ = np_ / ftp if ftp else 0
    n = len(vz)
    kal = izracunaj_kalorije(vz, profil)
    return {
        "kcal": kal.kcal,
        "povp_moc": _povp([x.moc for x in vz]),
        "max_moc": _maks([x.moc for x in vz]),
        "povp_kad": _povp([x.kadenca for x in vz if x.kadenca]),
        "max_kad": _maks([x.kadenca for x in vz]),
        "povp_hr": _povp([x.hr for x in vz]),
        "max_hr": _maks([x.hr for x in vz]),
        "min_hr": min([x.hr for x in vz if x.hr], default=None),
        "povp_hitr": _povp([x.hitrost for x in vz]),
        "max_hitr": _maks([x.hitrost for x in vz]),
        "razdalja": (vz[-1].razdalja - razdalja_pred) if vz else 0,
        "delo_j": sum(moci),
        "np": np_,
        "if": if_,
        "tss": (n * np_ * if_) / (ftp * 3600) * 100 if ftp else 0,
    }


def _napolni_stat(msg, st: dict, je_seja: bool):
    if st["povp_moc"] is not None:
        msg.avg_power = int(round(st["povp_moc"]))
        msg.max_power = int(st["max_moc"])
        msg.normalized_power = int(round(st["np"]))
        msg.total_work = int(st["delo_j"])
    if st["povp_kad"] is not None:
        msg.avg_cadence = int(round(st["povp_kad"]))
        msg.max_cadence = int(st["max_kad"])
    if st["povp_hr"] is not None:
        msg.avg_heart_rate = int(round(st["povp_hr"]))
        msg.max_heart_rate = int(st["max_hr"])
    if st["povp_hitr"] is not None:
        msg.avg_speed = st["povp_hitr"]
        msg.max_speed = st["max_hitr"]
    msg.total_distance = max(0.0, st["razdalja"])
    msg.total_calories = int(round(st["kcal"]))


def zapisi_fit(v: Voznja, pot: Path) -> Path:
    if not v.vzorci:
        raise ValueError("Vožnja nima podatkov")
    sub = SubSport.VIRTUAL_ACTIVITY if v.vrsta == "virtual_activity" else SubSport.INDOOR_CYCLING
    b = FitFileBuilder(auto_define=True, min_string_size=50)
    start = v.vzorci[0].ts
    konec = v.konec_ts

    m = FileIdMessage()
    m.type = FileType.ACTIVITY
    m.manufacturer = Manufacturer.DEVELOPMENT.value
    m.product = 1
    m.serial_number = 0x5E17E001
    m.time_created = _ms(start)
    m.product_name = "Elite Trainer CLI"
    b.add(m)

    d = DeviceInfoMessage()
    d.timestamp = _ms(start)
    d.manufacturer = Manufacturer.DEVELOPMENT.value
    d.product = 1
    d.product_name = "Elite Trainer CLI"
    d.serial_number = 0x5E17E001
    d.software_version = 1.0
    d.device_index = 0
    b.add(d)

    sp = SportMessage()
    sp.sport = Sport.CYCLING
    sp.sub_sport = sub
    sp.sport_name = "Trenažer"
    b.add(sp)

    e = EventMessage()
    e.event = Event.TIMER
    e.event_type = EventType.START
    e.timestamp = _ms(start)
    b.add(e)

    premori = sorted(v.premori)
    pi = 0
    for x in v.vzorci:
        while pi < len(premori) and premori[pi][1] <= x.ts:
            stop_ts, start_ts = premori[pi]
            if stop_ts >= start:
                e = EventMessage(); e.event = Event.TIMER; e.event_type = EventType.STOP_ALL; e.timestamp = _ms(stop_ts)
                b.add(e)
                e = EventMessage(); e.event = Event.TIMER; e.event_type = EventType.START; e.timestamp = _ms(start_ts)
                b.add(e)
            pi += 1
        r = RecordMessage()
        r.timestamp = _ms(x.ts)
        if x.moc is not None:
            r.power = int(max(0, x.moc))
        if x.kadenca is not None:
            r.cadence = int(max(0, min(254, x.kadenca)))
        if x.hr is not None:
            r.heart_rate = int(x.hr)
        if x.hitrost is not None:
            r.speed = max(0.0, x.hitrost)
        r.distance = max(0.0, x.razdalja)
        b.add(r)

    e = EventMessage()
    e.event = Event.TIMER
    e.event_type = EventType.STOP_ALL
    e.timestamp = _ms(konec)
    b.add(e)

    timer_skupaj = float(len(v.vzorci))
    krogi = v.krogi or [Krog(v.ime, start, konec, 0, len(v.vzorci))]
    intenz = {"warmup": Intensity.WARMUP, "active": Intensity.ACTIVE, "rest": Intensity.REST,
              "cooldown": Intensity.COOLDOWN}
    for i, k in enumerate(krogi):
        vz = v.vzorci[k.od:k.do]
        if not vz:
            continue
        lap = LapMessage()
        lap.message_index = i
        lap.timestamp = _ms(vz[-1].ts + 1)
        lap.start_time = _ms(vz[0].ts)
        lap.total_elapsed_time = float(vz[-1].ts + 1 - vz[0].ts)
        lap.total_timer_time = float(len(vz))
        lap.event = Event.LAP
        lap.event_type = EventType.STOP
        lap.lap_trigger = LapTrigger.SESSION_END if i == len(krogi) - 1 else LapTrigger.TIME
        lap.sport = Sport.CYCLING
        lap.sub_sport = sub
        lap.intensity = intenz.get(k.intenzivnost, Intensity.ACTIVE)
        _napolni_stat(lap, _statistika(vz, v.ftp, v.vzorci[k.od - 1].razdalja if k.od > 0 else 0.0, v.profil), False)
        b.add(lap)

    st = _statistika(v.vzorci, v.ftp, 0.0, v.profil)
    s = SessionMessage()
    s.message_index = 0
    s.timestamp = _ms(konec)
    s.start_time = _ms(start)
    s.total_elapsed_time = float(konec - start)
    s.total_timer_time = timer_skupaj
    s.sport = Sport.CYCLING
    s.sub_sport = sub
    s.event = Event.SESSION
    s.event_type = EventType.STOP
    s.trigger = SessionTrigger.ACTIVITY_END
    s.first_lap_index = 0
    s.num_laps = len([k for k in krogi if k.do > k.od])
    s.threshold_power = int(v.ftp)
    if st["povp_moc"] is not None:
        s.intensity_factor = round(st["if"], 3)
        s.training_stress_score = round(st["tss"], 1)
    _napolni_stat(s, st, True)
    b.add(s)

    a = ActivityMessage()
    a.timestamp = _ms(konec)
    a.total_timer_time = timer_skupaj
    a.num_sessions = 1
    a.type = Activity.MANUAL
    a.event = Event.ACTIVITY
    a.event_type = EventType.STOP
    utc_offset = dt.datetime.fromtimestamp(konec).astimezone().utcoffset() or dt.timedelta(0)
    a.local_timestamp = int(konec + utc_offset.total_seconds()) - 631065600   # sekunde od FIT epohe
    b.add(a)

    pot = Path(pot)
    pot.parent.mkdir(parents=True, exist_ok=True)
    tmp = pot.with_suffix(".fit.tmp")
    b.build().to_file(str(tmp))
    tmp.replace(pot)
    return pot


def preveri_fit(pot: Path) -> dict:
    """Preveri datoteko z uradnim Garmin FIT SDK. Vrne povzetek ali sproži ValueError."""
    from garmin_fit_sdk import Decoder, Stream

    stream = Stream.from_file(str(pot))
    dec = Decoder(stream)
    if not dec.is_fit():
        raise ValueError("To ni datoteka FIT")
    if not dec.check_integrity():
        raise ValueError("Napačna kontrolna vsota (CRC) – datoteka je poškodovana")
    stream = Stream.from_file(str(pot))
    msgs, errors = Decoder(stream).read()
    if errors:
        raise ValueError(f"Napake pri branju: {errors}")
    rec = msgs.get("record_mesgs", [])
    ses = msgs.get("session_mesgs", [])
    if not rec or not ses or not msgs.get("activity_mesgs") or not msgs.get("lap_mesgs"):
        raise ValueError("Manjkajo obvezna sporočila (record/lap/session/activity)")
    s = ses[0]
    return {
        "zapisov": len(rec),
        "krogov": len(msgs.get("lap_mesgs", [])),
        "sport": s.get("sport"),
        "sub_sport": s.get("sub_sport"),
        "zacetek": s.get("start_time"),
        "cas_s": s.get("total_timer_time"),
        "razdalja_m": s.get("total_distance"),
        "povp_moc": s.get("avg_power"),
        "np": s.get("normalized_power"),
        "povp_hr": s.get("avg_heart_rate"),
        "max_hr": s.get("max_heart_rate"),
        "povp_kadenca": s.get("avg_cadence"),
        "tss": s.get("training_stress_score"),
        "kcal": s.get("total_calories"),
        "delo_kj": (s.get("total_work") or 0) / 1000,
        "kcal_krogi": sum((l.get("total_calories") or 0) for l in msgs.get("lap_mesgs", [])),
        "if": s.get("intensity_factor"),
        "zapisi_z_mocjo": sum(1 for r in rec if r.get("power") is not None),
        "zapisi_z_utripom": sum(1 for r in rec if r.get("heart_rate") is not None),
    }
