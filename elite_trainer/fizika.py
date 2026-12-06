"""Hitrost kolesarja iz moči in teže (fizikalni model za ravnino ali naklon).

    P_eff = η·P = v · (Crr·m·g·cos θ + m·g·sin θ + ½·ρ·CdA·v²)

Rešitev za v z Newtonovo metodo (z bisekcijo kot varovalom). Pri P <= 0 je v = 0.
"""
from __future__ import annotations

import math

G = 9.81
RHO = 1.225       # gostota zraka (kg/m³)
CDA = 0.32        # zračni upor (m²), kolesar na zgornjem delu krmila
CRR = 0.004       # kotalni upor
IZKORISTEK = 0.97  # izgube v pogonu
MASA_KOLESA = 8  # kolo + oprema (kg), če v nastavitvah ni drugače


def _sile(v: float, m: float, naklon: float, crr: float, cda: float, rho: float) -> tuple[float, float]:
    th = math.atan(naklon / 100.0)
    a = crr * m * G * math.cos(th) + m * G * math.sin(th)   # sila neodvisna od hitrosti
    b = 0.5 * rho * cda
    return a, b


def hitrost_iz_moci(moc: float | None, masa: float, naklon: float = 0.0, *, crr: float = CRR, cda: float = CDA,
                    rho: float = RHO, izkoristek: float = IZKORISTEK) -> float:
    """Hitrost v m/s pri moči `moc` (W), skupni masi `masa` (kg) in naklonu `naklon` (%)."""
    if moc is None or moc <= 0 or masa <= 0:
        return 0.0
    p = izkoristek * moc
    a, b = _sile(0.0, masa, naklon, crr, cda, rho)

    def f(v):
        return b * v ** 3 + a * v - p

    # interval, ki zagotovo vsebuje rešitev (f(0) = -p < 0)
    lo, hi = 0.0, 30.0
    while f(hi) < 0 and hi < 200:
        hi *= 2
    v = min(hi, max(1.0, (p / max(b, 1e-9)) ** (1 / 3)))
    for _ in range(60):
        fv = f(v)
        if abs(fv) < 1e-9:
            break
        if fv > 0:
            hi = v
        else:
            lo = v
        df = 3 * b * v ** 2 + a
        v_n = v - fv / df if df > 0 else (lo + hi) / 2
        if not (lo < v_n < hi):
            v_n = (lo + hi) / 2      # Newton je ušel iz intervala → bisekcija
        if abs(v_n - v) < 1e-10:
            v = v_n
            break
        v = v_n
    return max(0.0, v)


def skupna_masa(nastavitve) -> float:
    """Teža kolesarja + kolo/oprema iz nastavitev."""
    try:
        kolesar = float(nastavitve.get("teza_kg") or 70)
    except (TypeError, ValueError):
        kolesar = 75.0
    try:
        kolo = float(nastavitve.get("masa_kolesa_kg") or MASA_KOLESA)
    except (TypeError, ValueError):
        kolo = MASA_KOLESA
    return kolesar + kolo
