"""Poraba energije (kcal).

1) Iz mehanskega dela: kcal = kJ / (4,184 × 0,24) ≈ kJ × 0,996
   (človeški izkoristek pri kolesarjenju je približno 24 %, zato je kcal ≈ kJ).
2) Iz srčnega utripa (Keytel in sod., 2005), če so v nastavitvah teža, starost in spol.
   Ko sta na voljo obe oceni, se uporabi njuno povprečje (vsako sekundo posebej).
"""
from __future__ import annotations

IZKORISTEK = 0.24
KCAL_NA_KJ = 1.0 / (4.184 * IZKORISTEK)   # ≈ 0,996


def kcal_iz_dela(kj: float) -> float:
    return kj * KCAL_NA_KJ


def profil_iz_nastavitev(n) -> dict | None:
    """Vrne {'teza', 'starost', 'spol'} ali None, če kaj manjka."""
    try:
        teza = float(n.get("teza_kg") or 0)
        starost = float(n.get("starost") or 0)
    except (TypeError, ValueError):
        return None
    spol = str(n.get("spol") or "").strip().lower()
    if spol in ("m", "moski", "moški", "male"):
        spol = "m"
    elif spol in ("z", "ž", "zenska", "ženska", "female", "f"):
        spol = "z"
    else:
        return None
    if not (30 <= teza <= 250 and 10 <= starost <= 100):
        return None
    return {"teza": teza, "starost": starost, "spol": spol}


def kcal_na_sekundo_utrip(hr: float, profil: dict) -> float:
    w, a = profil["teza"], profil["starost"]
    if profil["spol"] == "m":
        kj_min = -55.0969 + 0.6309 * hr + 0.1988 * w + 0.2017 * a
    else:
        kj_min = -20.4022 + 0.4472 * hr - 0.1263 * w + 0.074 * a
    return max(0.0, kj_min / 4.184 / 60.0)


class Stevec:
    """Sprotno seštevanje dela (kJ) in kalorij med vožnjo."""

    def __init__(self, profil: dict | None = None):
        self.profil = profil
        self.delo_j = 0.0
        self.kcal_moc = 0.0
        self.kcal_utrip = 0.0      # le sekunde z utripom
        self.kcal_moc_z_utripom = 0.0
        self.sekund_z_utripom = 0

    def dodaj(self, moc: float | None, hr: int | None):
        j = max(0.0, moc or 0.0)
        self.delo_j += j
        k_moc = kcal_iz_dela(j / 1000.0)
        self.kcal_moc += k_moc
        if self.profil and hr:
            self.kcal_utrip += kcal_na_sekundo_utrip(hr, self.profil)
            self.kcal_moc_z_utripom += k_moc
            self.sekund_z_utripom += 1

    @property
    def kj(self) -> float:
        return self.delo_j / 1000.0

    @property
    def kcal(self) -> float:
        if not self.sekund_z_utripom:
            return self.kcal_moc
        # sekunde z utripom: povprečje obeh ocen; ostale: samo iz moči
        return (self.kcal_moc - self.kcal_moc_z_utripom) + (self.kcal_moc_z_utripom + self.kcal_utrip) / 2

    @property
    def metoda(self) -> str:
        return "moč + srčni utrip" if self.sekund_z_utripom else "mehansko delo (kJ)"


def izracunaj(vzorci, profil: dict | None = None) -> Stevec:
    s = Stevec(profil)
    for x in vzorci:
        s.dodaj(x.moc, x.hr)
    return s
