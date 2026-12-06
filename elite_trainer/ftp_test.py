"""Izračun FTP iz testnih voženj (ramp test, 20-minutni test, 8-minutni test)."""
from __future__ import annotations

OPISI = {
    "ramp": "Ramp test: FTP = 75 % najboljše 1-minutne povprečne moči",
    "20min": "20-minutni test: FTP = 95 % povprečne moči 20-minutnega bloka",
    "8min": "8-minutni test: FTP = 90 % povprečja obeh 8-minutnih blokov",
}


def najboljse_povprecje(moci: list[float | None], okno: int) -> float | None:
    """Najboljša povprečna moč v drsnem oknu `okno` sekund (manjkajoče = 0)."""
    m = [x or 0 for x in moci]
    if len(m) < okno or okno <= 0:
        return None
    vsota = sum(m[:okno])
    naj = vsota
    for i in range(okno, len(m)):
        vsota += m[i] - m[i - okno]
        naj = max(naj, vsota)
    return naj / okno


def _povp(moci) -> float | None:
    m = [x or 0 for x in moci]
    return sum(m) / len(m) if m else None


def ftp_iz_ramp(moci: list) -> float | None:
    b = najboljse_povprecje(moci, 60)
    return None if b is None else 0.75 * b


def ftp_iz_20(blok: list) -> float | None:
    p = _povp(blok)
    return None if p is None else 0.95 * p


def ftp_iz_8(blok1: list, blok2: list) -> float | None:
    a, b = _povp(blok1), _povp(blok2)
    if a is None or b is None:
        return None
    return 0.90 * (a + b) / 2


def izracunaj(vrsta: str, moci: list, bloki: list[tuple[list, int]]) -> dict | None:
    """vrsta: ramp/20min/8min; moci: vse moči vožnje (po sekundah);
    bloki: [(moči testnega bloka, načrtovano trajanje v s), ...] v vrstnem redu.
    Blok šteje, če je opravljen vsaj 90 % (sicer rezultata ni)."""
    if vrsta == "ramp":
        # samo označeni testni bloki (1-min stopnje), da ogrevanje ne vpliva; sicer vsa vožnja
        vzorci = [x for b, _traj in bloki for x in b] or list(moci)
        ftp = ftp_iz_ramp(vzorci)
        if ftp is None:
            return None
        return {"vrsta": vrsta, "ftp": round(ftp), "osnova_w": round(najboljse_povprecje(vzorci, 60)),
                "osnova": "najboljša 1-min moč", "opis": OPISI[vrsta]}
    polni = [b for b, traj in bloki if traj and len(b) >= 0.9 * traj]
    if vrsta == "20min" and polni:
        return {"vrsta": vrsta, "ftp": round(ftp_iz_20(polni[0])), "osnova_w": round(_povp(polni[0])),
                "osnova": "povprečje 20-min bloka", "opis": OPISI[vrsta]}
    if vrsta == "8min" and len(polni) >= 2:
        return {"vrsta": vrsta, "ftp": round(ftp_iz_8(polni[0], polni[1])),
                "osnova_w": round((_povp(polni[0]) + _povp(polni[1])) / 2),
                "osnova": "povprečje obeh 8-min blokov", "opis": OPISI[vrsta]}
    return None
