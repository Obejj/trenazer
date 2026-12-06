"""Interaktivno ustvarjanje in urejanje treningov (podobno kot v MyWhoosh)."""
from __future__ import annotations

import sys
from pathlib import Path

from .workouts import (PONOVI, PROSTO, RAMPA, STALNO, UPOR, Korak, NapakaTreninga, Trening, parse_kompaktno,
                       parse_moc, parse_trajanje, povzetek, shrani_trening, slug)

MENI = """
Kaj dodam?
  1) Rampa gor (ogrevanje)        5) Prosta vožnja (naklon)
  2) Stalna moč                   6) Fiksni upor
  3) Rampa dol (ohlajanje)        7) Kompaktni vnos (npr. 3x(4m 105%; 2m 50%))
  4) Intervali (ponovitve)
  k) Končano – shrani             b) Briši zadnji korak     p) Pokaži trening
"""


def _vprasaj(besedilo: str, pretvori=str, privzeto=None, vnos=input):
    while True:
        namig = f" [{privzeto}]" if privzeto not in (None, "") else ""
        s = vnos(f"{besedilo}{namig}: ").strip()
        if not s and privzeto is not None:
            s = str(privzeto)
        if not s:
            print("  Prosim, vpiši vrednost.")
            continue
        try:
            return pretvori(s)
        except (NapakaTreninga, ValueError) as e:
            print(f"  ✗ {e}")


def _krat(s: str) -> int:
    n = int(s)
    if not 1 <= n <= 100:
        raise ValueError("Število ponovitev mora biti med 1 in 100")
    return n


def _odstotek(s: str) -> float:
    v = float(s.rstrip("%").replace(",", "."))
    if not -30 <= v <= 100:
        raise ValueError("Vrednost mora biti med -30 in 100")
    return v


def vprasaj_korak(izbira: str, ftp: float, vnos=input) -> list[Korak] | None:
    v = lambda *a, **k: _vprasaj(*a, vnos=vnos, **k)  # noqa: E731
    namig_moci = f"(vati npr. 150W ali % FTP npr. 73%; FTP={ftp:.0f})"
    if izbira == "1":
        t = v("Trajanje (npr. 5m, 30s, 1h)", parse_trajanje, "5m")
        a = v(f"Začetna moč {namig_moci}", parse_moc, "50%")
        b = v("Končna moč", parse_moc, "73%")
        return [Korak(RAMPA, t, od=a, do=b, ime="Ogrevanje")]
    if izbira == "2":
        t = v("Trajanje", parse_trajanje, "10m")
        m = v(f"Moč {namig_moci}", parse_moc, "150W")
        return [Korak(STALNO, t, moc=m)]
    if izbira == "3":
        t = v("Trajanje", parse_trajanje, "3m")
        a = v(f"Začetna moč {namig_moci}", parse_moc, "73%")
        b = v("Končna moč", parse_moc, "50%")
        return [Korak(RAMPA, t, od=a, do=b, ime="Ohlajanje")]
    if izbira == "4":
        n = v("Koliko ponovitev", _krat, 5)
        t1 = v("Trajanje napora", parse_trajanje, "4m")
        m1 = v(f"Moč napora {namig_moci}", parse_moc, "105%")
        t2 = v("Trajanje počitka (0 = brez)", lambda s: 0 if s.strip() == "0" else parse_trajanje(s), "2m")
        notr = [Korak(STALNO, t1, moc=m1, ime="Napor")]
        if t2:
            m2 = v("Moč počitka", parse_moc, "50%")
            notr.append(Korak(STALNO, t2, moc=m2, ime="Počitek"))
        return [Korak(PONOVI, krat=n, koraki=notr)]
    if izbira == "5":
        t = v("Trajanje", parse_trajanje, "10m")
        n = v("Naklon v % (lahko tudi negativen)", _odstotek, 0)
        return [Korak(PROSTO, t, naklon=n)]
    if izbira == "6":
        t = v("Trajanje", parse_trajanje, "5m")
        u = v("Upor v % (0–100)", lambda s: max(0.0, _odstotek(s)), 30)
        return [Korak(UPOR, t, upor=u)]
    if izbira == "7":
        return v("Kompaktni zapis (npr. ramp 5m 50%-73%; 52m 150W; ramp 3m 73%-50%)", parse_kompaktno)
    return None


def novi(mapa: Path, ftp: float, ime: str | None = None, vnos=input) -> Path | None:
    print("=== Nov trening ===")
    ime = ime or _vprasaj("Ime treninga (npr. Cona 2 60min)", vnos=vnos)
    pot = mapa / f"{slug(ime)}.yaml"
    if pot.exists():
        odg = vnos(f"Trening '{pot.name}' že obstaja. Prepišem? (d/N): ").strip().lower()
        if odg not in ("d", "da", "y"):
            print("Prekinjeno.")
            return None
    opis = vnos("Kratek opis (neobvezno): ").strip()
    t = Trening(ime=ime, koraki=[], opis=opis)
    return _zanka(t, mapa, ftp, vnos, pot)


def _zanka(t: Trening, mapa: Path, ftp: float, vnos, pot: Path) -> Path | None:
    while True:
        print(MENI)
        izbira = vnos("Izbira: ").strip().lower()
        if izbira in ("k", "s", "shrani"):
            if not t.koraki:
                print("  Trening še nima korakov.")
                continue
            p = shrani_trening(t, mapa, pot)
            print("\n" + povzetek(t, ftp, barve=sys.stdout.isatty()))
            print(f"\n✅ Shranjeno: {p}")
            return p
        if izbira == "b":
            if t.koraki:
                odstranjen = t.koraki.pop()
                print(f"  Odstranjen: {odstranjen.opis()}")
            continue
        if izbira == "p":
            if t.koraki:
                print("\n" + povzetek(t, ftp, barve=sys.stdout.isatty()))
            else:
                print("  (še prazno)")
            continue
        if izbira in ("x", "izhod"):
            print("Prekinjeno, nič ni shranjeno.")
            return None
        nov = vprasaj_korak(izbira, ftp, vnos)
        if nov is None:
            print("  Neznana izbira.")
            continue
        t.koraki.extend(nov)
        for k in nov:
            print(f"  ✓ dodano: {k.opis_dolg(ftp)}")
        print(f"  Skupaj: {len(t.koraki)} korakov, {t.trajanje // 60} min {t.trajanje % 60} s")


UREDI_MENI = """
Urejanje:  d) dodaj korak na konec   v N) vstavi pred korak N   s N) spremeni korak N
           i N) izbriši korak N      m N M) premakni korak N na mesto M
           ime) preimenuj   opis) spremeni opis   ftp) pokaži z drugim FTP
           k) shrani in končaj      x) končaj brez shranjevanja
"""


def uredi(t: Trening, mapa: Path, ftp: float, vnos=input) -> Path | None:
    pot = t.pot or mapa / f"{slug(t.ime)}.yaml"
    while True:
        print("\n" + povzetek(t, ftp, barve=sys.stdout.isatty()))
        print(UREDI_MENI)
        ukaz = vnos("Ukaz: ").strip().lower().split()
        if not ukaz:
            continue
        c, arg = ukaz[0], ukaz[1:]
        try:
            if c in ("k", "shrani"):
                if not t.koraki:
                    print("  Trening mora imeti vsaj en korak.")
                    continue
                p = shrani_trening(t, mapa, pot)
                print(f"✅ Shranjeno: {p}")
                return p
            if c == "x":
                print("Spremembe niso shranjene.")
                return None
            if c == "ime":
                t.ime = _vprasaj("Novo ime", vnos=vnos, privzeto=t.ime)
                continue
            if c == "opis":
                t.opis = vnos("Nov opis: ").strip()
                continue
            if c == "ftp":
                ftp = _vprasaj("FTP za prikaz", float, privzeto=ftp, vnos=vnos)
                continue
            if c in ("d", "v", "s"):
                if c != "d":
                    n = int(arg[0]) - 1
                    if not 0 <= n < len(t.koraki):
                        raise ValueError("Ni takega koraka")
                print(MENI.split("  k)")[0])
                izbira = vnos("Vrsta koraka: ").strip()
                nov = vprasaj_korak(izbira, ftp, vnos)
                if not nov:
                    print("  Neznana izbira.")
                    continue
                if c == "d":
                    t.koraki.extend(nov)
                elif c == "v":
                    t.koraki[n:n] = nov
                else:
                    t.koraki[n:n + 1] = nov
                continue
            if c == "i":
                n = int(arg[0]) - 1
                print(f"  Izbrisan: {t.koraki.pop(n).opis()}")
                continue
            if c == "m":
                n, m = int(arg[0]) - 1, int(arg[1]) - 1
                k = t.koraki.pop(n)
                t.koraki.insert(max(0, min(m, len(t.koraki))), k)
                continue
            print("  Neznan ukaz.")
        except (IndexError, ValueError) as e:
            print(f"  ✗ Napaka: {e or 'manjka številka koraka'}")
