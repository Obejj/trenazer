"""Treningi: branje/pisanje YAML, kompaktna sintaksa, izračun IF/TSS, ASCII profil."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

# Vrste korakov
STALNO = "stalno"      # ERG, konstantna moč
RAMPA = "rampa"        # ERG, linearno od -> do
PROSTO = "prosto"      # prosta vožnja (simulacija naklona)
UPOR = "upor"          # fiksni upor v %
PONOVI = "ponovi"      # blok ponovitev

TIP_ALIASI = {
    "stalno": STALNO, "erg": STALNO, "steady": STALNO, "moc": STALNO, "moč": STALNO,
    "interval": STALNO,
    "rampa": RAMPA, "ramp": RAMPA, "ogrevanje": RAMPA, "warmup": RAMPA,
    "ohlajanje": RAMPA, "cooldown": RAMPA, "rampa_gor": RAMPA, "rampa_dol": RAMPA,
    "prosto": PROSTO, "free": PROSTO, "freeride": PROSTO, "prosta": PROSTO,
    "upor": UPOR, "resistance": UPOR,
    "ponovi": PONOVI, "repeat": PONOVI, "intervali": PONOVI, "ponovitve": PONOVI,
}


class NapakaTreninga(ValueError):
    pass


# ---------------------------------------------------------------- moč, čas
@dataclass(frozen=True)
class Moc:
    """Ciljna moč: vati ali odstotek FTP."""
    vrednost: float
    enota: str  # "W" ali "%"

    def vati(self, ftp: float) -> float:
        return self.vrednost * ftp / 100.0 if self.enota == "%" else self.vrednost

    def __str__(self) -> str:
        v = int(self.vrednost) if float(self.vrednost).is_integer() else self.vrednost
        return f"{v}%" if self.enota == "%" else f"{v}W"


def parse_moc(v: Any) -> Moc:
    if isinstance(v, Moc):
        return v
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return Moc(float(v), "W")
    s = str(v).strip().lower().replace(",", ".").replace(" ", "")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(%|w|ftp|%ftp)?", s)
    if not m:
        raise NapakaTreninga(f"Ne razumem moči '{v}' (primer: 150W, 150 ali 75%)")
    num = float(m.group(1))
    enota = "%" if m.group(2) in ("%", "ftp", "%ftp") else "W"
    if enota == "%" and num > 400:
        raise NapakaTreninga(f"Moč {v} je prevelika")
    if enota == "W" and num > 2000:
        raise NapakaTreninga(f"Moč {v} je prevelika")
    return Moc(num, enota)


def parse_trajanje(v: Any) -> int:
    """Trajanje v sekundah. Število = sekunde. '5m', '5min', '30s', '1h30m', '10:00', '1:30:00'."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if v <= 0:
            raise NapakaTreninga("Trajanje mora biti večje od 0")
        return int(round(v))
    s = str(v).strip().lower().replace(" ", "")
    if re.fullmatch(r"\d+(:\d{1,2}){1,2}", s):
        parts = [int(p) for p in s.split(":")]
        sec = 0
        for p in parts:
            sec = sec * 60 + p
    else:
        m = re.fullmatch(r"(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)(?:min|m))?(?:(\d+(?:\.\d+)?)(?:sek|sec|s))?", s)
        if not m or not any(m.groups()):
            if re.fullmatch(r"\d+(\.\d+)?", s):
                return parse_trajanje(float(s))
            raise NapakaTreninga(f"Ne razumem trajanja '{v}' (primer: 5m, 30s, 1h, 10:00)")
        h, mi, se = (float(x) if x else 0 for x in m.groups())
        sec = h * 3600 + mi * 60 + se
    sec = int(round(sec))
    if sec <= 0:
        raise NapakaTreninga("Trajanje mora biti večje od 0")
    return sec


def fmt_cas(sec: float) -> str:
    sec = int(round(sec))
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_trajanje(sec: int) -> str:
    """Za zapis v datoteko: 5m, 30s, 1h, 1h30m, 2m30s."""
    h, r = divmod(int(sec), 3600)
    m, s = divmod(r, 60)
    out = ""
    if h:
        out += f"{h}h"
    if m:
        out += f"{m}m"
    if s or not out:
        out += f"{s}s"
    return out


# ---------------------------------------------------------------- koraki
@dataclass
class Korak:
    tip: str
    trajanje: int = 0                 # sekunde (0 pri PONOVI)
    moc: Moc | None = None            # STALNO
    od: Moc | None = None             # RAMPA
    do: Moc | None = None             # RAMPA
    naklon: float = 0.0               # PROSTO, %
    upor: float = 30.0                # UPOR, % (0-100)
    ime: str = ""
    kadenca: int | None = None        # namig
    krat: int = 1                     # PONOVI
    koraki: list["Korak"] = field(default_factory=list)  # PONOVI
    test: bool = False                # testni blok (FTP test: iz njega se izračuna FTP)

    # ---- opis
    def opis(self) -> str:
        if self.tip == PONOVI:
            notr = "; ".join(k.opis() for k in self.koraki)
            return f"{self.krat}x ({notr})"
        t = fmt_trajanje(self.trajanje)
        if self.tip == STALNO:
            s = f"{t} {self.moc}"
        elif self.tip == RAMPA:
            s = f"rampa {t} {self.od}-{self.do}"
        elif self.tip == PROSTO:
            s = f"prosto {t}" + (f" {_fmt_num(self.naklon)}%" if self.naklon else "")
        elif self.tip == UPOR:
            s = f"upor {t} {_fmt_num(self.upor)}%"
        else:
            s = t
        if self.kadenca:
            s += f" @{self.kadenca}"
        return s

    def opis_dolg(self, ftp: float) -> str:
        t = fmt_cas(self.trajanje) if self.tip != PONOVI else ""
        if self.tip == STALNO:
            w = self.moc.vati(ftp)
            txt = f"Stalna moč {t}  {w:.0f} W ({w / ftp * 100:.0f}% FTP)"
        elif self.tip == RAMPA:
            a, b = self.od.vati(ftp), self.do.vati(ftp)
            smer = "gor" if b >= a else "dol"
            txt = f"Rampa {smer} {t}  {a:.0f} → {b:.0f} W ({a / ftp * 100:.0f}% → {b / ftp * 100:.0f}% FTP)"
        elif self.tip == PROSTO:
            txt = f"Prosta vožnja {t}  naklon {_fmt_num(self.naklon)} %"
        elif self.tip == UPOR:
            txt = f"Fiksni upor {t}  {_fmt_num(self.upor)} %"
        elif self.tip == PONOVI:
            txt = f"Ponovi {self.krat}x: " + "; ".join(k.opis() for k in self.koraki)
        else:
            txt = self.tip
        if self.ime:
            txt = f"{self.ime}: {txt}"
        if self.kadenca:
            txt += f"  (kadenca {self.kadenca})"
        return txt

    # ---- ciljna moč v času t (s od začetka koraka)
    def cilj_w(self, t: float, ftp: float) -> float | None:
        if self.tip == STALNO:
            return self.moc.vati(ftp)
        if self.tip == RAMPA:
            a, b = self.od.vati(ftp), self.do.vati(ftp)
            f = min(max(t / max(self.trajanje, 1), 0.0), 1.0)
            return a + (b - a) * f
        return None

    def v_slovar(self) -> dict:
        d: dict[str, Any] = {"tip": self.tip}
        if self.ime:
            d["ime"] = self.ime
        if self.tip == PONOVI:
            d["krat"] = self.krat
            d["koraki"] = [k.v_slovar() for k in self.koraki]
            return d
        d["trajanje"] = fmt_trajanje(self.trajanje)
        if self.tip == STALNO:
            d["moc"] = str(self.moc)
        elif self.tip == RAMPA:
            d["od"] = str(self.od)
            d["do"] = str(self.do)
        elif self.tip == PROSTO:
            d["naklon"] = self.naklon
        elif self.tip == UPOR:
            d["upor"] = self.upor
        if self.kadenca:
            d["kadenca"] = self.kadenca
        if self.test:
            d["test"] = True
        return d


def _fmt_num(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else str(x)


def korak_iz_slovarja(d: dict) -> Korak:
    if not isinstance(d, dict):
        raise NapakaTreninga(f"Korak mora biti slovar, dobil sem: {d!r}")
    d = {str(k).lower(): v for k, v in d.items()}
    tip_raw = str(d.get("tip", "")).lower()
    # Dovoli tudi skrajšano obliko:  - stalno: 10m  /  - rampa: 5m
    if not tip_raw:
        for k in list(d):
            if k in TIP_ALIASI:
                tip_raw = k
                val = d.pop(k)
                if TIP_ALIASI[k] == PONOVI:
                    d.setdefault("krat", val)
                else:
                    d.setdefault("trajanje", val)
                break
    if tip_raw not in TIP_ALIASI:
        raise NapakaTreninga(f"Neznana vrsta koraka '{tip_raw}'. Možno: stalno, rampa, prosto, upor, ponovi")
    tip = TIP_ALIASI[tip_raw]
    ime = str(d.get("ime", "") or "")
    kad = d.get("kadenca")
    kad = int(kad) if kad not in (None, "") else None
    test = bool(d.get("test", False))
    if tip == PONOVI:
        krat = int(d.get("krat", 0))
        if krat < 1:
            raise NapakaTreninga("Pri 'ponovi' mora biti 'krat' vsaj 1")
        notr = d.get("koraki") or []
        if not notr:
            raise NapakaTreninga("Blok 'ponovi' nima korakov")
        return Korak(PONOVI, ime=ime, krat=krat, koraki=[korak_iz_slovarja(k) for k in notr])
    if "trajanje" not in d:
        raise NapakaTreninga(f"Korak '{tip_raw}' nima trajanja")
    traj = parse_trajanje(d["trajanje"])
    if tip == STALNO:
        if "moc" not in d and "moč" not in d:
            raise NapakaTreninga("Korak 'stalno' potrebuje 'moc' (npr. 150W ali 75%)")
        return Korak(STALNO, traj, moc=parse_moc(d.get("moc", d.get("moč"))), ime=ime, kadenca=kad, test=test)
    if tip == RAMPA:
        if "od" not in d or "do" not in d:
            raise NapakaTreninga("Rampa potrebuje 'od' in 'do' (npr. od: 50%, do: 75%)")
        return Korak(RAMPA, traj, od=parse_moc(d["od"]), do=parse_moc(d["do"]), ime=ime, kadenca=kad, test=test)
    if tip == PROSTO:
        return Korak(PROSTO, traj, naklon=float(str(d.get("naklon", 0)).rstrip("%")), ime=ime, kadenca=kad, test=test)
    if tip == UPOR:
        u = float(str(d.get("upor", 30)).rstrip("%"))
        if not 0 <= u <= 100:
            raise NapakaTreninga("Upor mora biti med 0 in 100 %")
        return Korak(UPOR, traj, upor=u, ime=ime, kadenca=kad, test=test)
    raise NapakaTreninga(tip)


# ---------------------------------------------------------------- kompaktna sintaksa
def _razdeli(s: str) -> list[str]:
    """Razdeli po ';' (ali ',' ) na najvišji ravni, upošteva oklepaje."""
    deli, buf, globina = [], "", 0
    for ch in s:
        if ch == "(":
            globina += 1
        elif ch == ")":
            globina -= 1
            if globina < 0:
                raise NapakaTreninga("Preveč zaklepajev ')'")
        if ch in ";," and globina == 0:
            deli.append(buf)
            buf = ""
        else:
            buf += ch
    if globina != 0:
        raise NapakaTreninga("Manjka zaklepaj ')'")
    deli.append(buf)
    return [d.strip() for d in deli if d.strip()]


def parse_kompaktno(s: str) -> list[Korak]:
    """Primer:  ramp 5m 50%-75%; 52m 150W; 3x(4m 105%; 2m 50%); ramp 3m 75%-50%; prosto 5m 2%"""
    koraki = []
    for del_ in _razdeli(s.replace("\n", ";")):
        m = re.fullmatch(r"(\d+)\s*[x×]\s*\((.*)\)", del_, flags=re.S)
        if m:
            krat = int(m.group(1))
            if krat < 1:
                raise NapakaTreninga("Število ponovitev mora biti vsaj 1")
            koraki.append(Korak(PONOVI, krat=krat, koraki=parse_kompaktno(m.group(2))))
            continue
        tokens = del_.split()
        kadenca = None
        tokens2 = []
        for t in tokens:
            if t.startswith("@"):
                kadenca = int(t[1:])
            else:
                tokens2.append(t)
        tokens = tokens2
        tip = None
        if tokens and tokens[0].lower() in TIP_ALIASI:
            tip = TIP_ALIASI[tokens[0].lower()]
            tokens = tokens[1:]
        if not tokens:
            raise NapakaTreninga(f"Manjka trajanje v '{del_}'")
        traj = parse_trajanje(tokens[0])
        rest = " ".join(tokens[1:]).replace(" ", "")
        if tip in (None, STALNO, RAMPA) and re.search(r"[-–>]", rest):
            a, b = re.split(r"-+>?|–|>", rest, maxsplit=1)
            k = Korak(RAMPA, traj, od=parse_moc(a), do=parse_moc(b), kadenca=kadenca)
        elif tip == PROSTO:
            k = Korak(PROSTO, traj, naklon=float(rest.rstrip("%") or 0), kadenca=kadenca)
        elif tip == UPOR:
            k = Korak(UPOR, traj, upor=float(rest.rstrip("%") or 30), kadenca=kadenca)
        elif tip == RAMPA:
            raise NapakaTreninga(f"Rampa potrebuje začetno in končno moč, npr. 'ramp 5m 50%-75%' (dobil '{del_}')")
        else:
            if not rest:
                raise NapakaTreninga(f"Manjka moč v '{del_}' (npr. '10m 150W')")
            k = Korak(STALNO, traj, moc=parse_moc(rest), kadenca=kadenca)
        koraki.append(k)
    if not koraki:
        raise NapakaTreninga("Prazen trening")
    return koraki


def v_kompaktno(koraki: list[Korak]) -> str:
    out = []
    for k in koraki:
        if k.tip == PONOVI:
            out.append(f"{k.krat}x({v_kompaktno(k.koraki)})")
        else:
            out.append(k.opis())
    return "; ".join(out)


# ---------------------------------------------------------------- trening
@dataclass
class Trening:
    ime: str
    koraki: list[Korak]
    opis: str = ""
    pot: Path | None = None
    test: str = ""          # "" ali vrsta FTP testa: ramp / 20min / 8min

    def ploski(self) -> list[Korak]:
        """Razvije bloke ponovitev v zaporedje enostavnih korakov."""
        def razvij(ks: list[Korak], oznaka: str = "") -> list[Korak]:
            out = []
            for k in ks:
                if k.tip == PONOVI:
                    for i in range(k.krat):
                        for kk in razvij(k.koraki):
                            kk = Korak(**{**kk.__dict__})
                            base = kk.ime or ("Interval" if kk.tip == STALNO else kk.tip.capitalize())
                            kk.ime = f"{base} {i + 1}/{k.krat}"
                            out.append(kk)
                else:
                    out.append(k)
            return out
        return razvij(self.koraki)

    @property
    def trajanje(self) -> int:
        return sum(k.trajanje for k in self.ploski())

    def v_slovar(self) -> dict:
        d: dict[str, Any] = {"ime": self.ime}
        if self.opis:
            d["opis"] = self.opis
        if self.test:
            d["test"] = self.test
        d["koraki"] = [k.v_slovar() for k in self.koraki]
        return d


def trening_iz_slovarja(d: dict, pot: Path | None = None) -> Trening:
    if not isinstance(d, dict):
        raise NapakaTreninga("Datoteka treninga mora vsebovati slovar (ime, koraki)")
    ime = str(d.get("ime") or (pot.stem if pot else "Trening"))
    if d.get("kompaktno"):
        koraki = parse_kompaktno(str(d["kompaktno"]))
    else:
        raw = d.get("koraki")
        if not raw:
            raise NapakaTreninga(f"Trening '{ime}' nima korakov ('koraki' ali 'kompaktno')")
        koraki = [korak_iz_slovarja(k) for k in raw]
    test = str(d.get("test") or "").strip().lower()
    if test and test not in TESTI:
        raise NapakaTreninga(f"Neznana vrsta testa '{test}' (možno: {', '.join(TESTI)})")
    return Trening(ime=ime, koraki=koraki, opis=str(d.get("opis", "") or ""), pot=pot, test=test)


def nalozi_trening(pot: Path) -> Trening:
    try:
        d = yaml.safe_load(Path(pot).read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise NapakaTreninga(f"Napaka v datoteki {pot.name}: {e}") from e
    try:
        return trening_iz_slovarja(d, pot)
    except NapakaTreninga as e:
        raise NapakaTreninga(f"{pot.name}: {e}") from e


def shrani_trening(t: Trening, mapa: Path, pot: Path | None = None) -> Path:
    mapa.mkdir(parents=True, exist_ok=True)
    pot = pot or t.pot or (mapa / f"{slug(t.ime)}.yaml")
    besedilo = (
        f"# Trening: {t.ime}\n"
        f"# Kompaktno: {v_kompaktno(t.koraki)}\n"
        + yaml.safe_dump(t.v_slovar(), allow_unicode=True, sort_keys=False, default_flow_style=False)
    )
    pot.write_text(besedilo, encoding="utf-8")
    t.pot = pot
    return pot


def slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s or "trening"


def seznam_treningov(mapa: Path) -> list[tuple[Path, Trening | None, str]]:
    out = []
    for p in sorted(list(mapa.glob("*.yaml")) + list(mapa.glob("*.yml"))):
        try:
            out.append((p, nalozi_trening(p), ""))
        except Exception as e:  # noqa: BLE001
            out.append((p, None, str(e)))
    return out


def najdi_trening(mapa: Path, ime: str) -> Trening:
    """Po številki s seznama, imenu datoteke ali imenu treninga (tudi delno)."""
    p = Path(ime).expanduser()
    if p.suffix in (".yaml", ".yml") and p.exists():
        return nalozi_trening(p)
    vsi = seznam_treningov(mapa)
    if ime.isdigit():
        i = int(ime) - 1
        if 0 <= i < len(vsi):
            pot, t, napaka = vsi[i]
            if t is None:
                raise NapakaTreninga(napaka)
            return t
    q = slug(ime)
    zadetki = [(pot, t) for pot, t, _ in vsi if t and (pot.stem == q or slug(t.ime) == q)]
    if not zadetki:
        zadetki = [(pot, t) for pot, t, _ in vsi if t and (q in pot.stem or q in slug(t.ime))]
    if len(zadetki) == 1:
        return zadetki[0][1]
    if not zadetki:
        raise NapakaTreninga(f"Treninga '{ime}' ne najdem. Poglej seznam: trenazer seznam")
    imena = ", ".join(p.stem for p, _ in zadetki)
    raise NapakaTreninga(f"'{ime}' ustreza več treningom: {imena}. Bodi natančnejši.")


# ---------------------------------------------------------------- metrike
OCENA_NEZNANO = 0.55  # prosto/upor: ocena 55 % FTP za izračun TSS
OCENA_TEST = 1.0      # testni blok brez ciljne moči (vozi po občutku): ocena 100 % FTP
TESTI = ("ramp", "20min", "8min")

# Cone moči (% FTP): (zgornja meja, številka, ime, barva)
CONE = [
    (55, 1, "Cona 1 – regeneracija", "#8c96a3"),
    (75, 2, "Cona 2 – vzdržljivost", "#3b82f6"),
    (90, 3, "Cona 3 – tempo", "#eab308"),
    (105, 4, "Cona 4 – prag", "#f97316"),
    (120, 5, "Cona 5 – VO2max", "#ef4444"),
    (10_000, 6, "Cona 6 – anaerobno", "#a855f7"),
]


def cona(moc: float | None, ftp: float) -> int | None:
    """Številka cone (1–6) za moč pri danem FTP: <55 %, 55–75, 75–90, 90–105, 105–120, >120 %."""
    if moc is None or not ftp:
        return None
    p = moc / ftp * 100
    for meja, st, _, _ in CONE:
        if p < meja:
            return st
    return 6


def ocena_koraka(k: "Korak", ftp: float) -> float:
    return (OCENA_TEST if k.test else OCENA_NEZNANO) * ftp


def profil_moci(t: Trening, ftp: float) -> tuple[list[float], bool]:
    """Moč po sekundah. Vrne (seznam, ali_vsebuje_ocene)."""
    out: list[float] = []
    ocena = False
    for k in t.ploski():
        for s in range(k.trajanje):
            w = k.cilj_w(s + 0.5, ftp)
            if w is None:
                w = ocena_koraka(k, ftp)
                ocena = True
            out.append(w)
    return out, ocena


def normalizirana_moc(moci: list[float]) -> float:
    if not moci:
        return 0.0
    if len(moci) < 30:
        return sum(moci) / len(moci)
    vsota = sum(moci[:30])
    vrednosti = [vsota / 30]
    for i in range(30, len(moci)):
        vsota += moci[i] - moci[i - 30]
        vrednosti.append(vsota / 30)
    return (sum(v ** 4 for v in vrednosti) / len(vrednosti)) ** 0.25


def metrike(moci: list[float], ftp: float) -> dict:
    n = len(moci)
    np_ = normalizirana_moc(moci)
    if_ = np_ / ftp if ftp else 0
    tss = (n * np_ * if_) / (ftp * 3600) * 100 if ftp else 0
    povp = sum(moci) / n if n else 0
    return {"trajanje": n, "np": np_, "if": if_, "tss": tss, "povp": povp,
            "kj": sum(moci) / 1000.0, "kcal": sum(moci) / 1000.0 / (4.184 * 0.24)}


# ---------------------------------------------------------------- ASCII profil
BLOKI = " ▁▂▃▄▅▆▇█"


BARVE = {1: "\x1b[37m", 2: "\x1b[34m", 3: "\x1b[33m", 4: "\x1b[38;5;208m", 5: "\x1b[31m", 6: "\x1b[35m"}


def ascii_profil(t: Trening, ftp: float, sirina: int = 60, visina: int = 8, barve: bool = True) -> str:
    moci, _ = profil_moci(t, ftp)
    if not moci:
        return ""
    n = len(moci)
    sirina = max(10, min(sirina, n))
    stolpci = []
    for c in range(sirina):
        a, b = c * n // sirina, max((c + 1) * n // sirina, c * n // sirina + 1)
        stolpci.append(sum(moci[a:b]) / (b - a))
    vrh = max(max(stolpci), ftp * 1.0)
    vrstice = []
    for r in range(visina, 0, -1):
        prag_spodaj = (r - 1) / visina * vrh
        vrstica = ""
        for w in stolpci:
            delez = (w - prag_spodaj) / (vrh / visina)
            znak = BLOKI[8] if delez >= 1 else (BLOKI[max(0, int(delez * 8))] if delez > 0 else " ")
            if barve and znak != " ":
                znak = BARVE[cona(w, ftp)] + znak + "\x1b[0m"
            vrstica += znak
        if r == visina:
            oznaka = f"{vrh:5.0f}W "
        elif r == visina // 2:
            oznaka = f"{vrh * r / visina:5.0f}W "
        else:
            oznaka = "       "
        vrstice.append(oznaka + "│" + vrstica)
    vrstice.append("    0W └" + "─" * sirina)
    konec = fmt_cas(n)
    vrstice.append("        0:00" + " " * max(1, sirina - 4 - len(konec)) + konec)
    return "\n".join(vrstice)


def povzetek(t: Trening, ftp: float, barve: bool = True, sirina: int = 60) -> str:
    moci, ocena = profil_moci(t, ftp)
    m = metrike(moci, ftp)
    vrst = [f"{t.ime}"]
    if t.opis:
        vrst.append(f"  {t.opis}")
    vrst.append(f"  Trajanje: {fmt_cas(m['trajanje'])}   FTP: {ftp:.0f} W   "
                f"NP: {m['np']:.0f} W   IF: {m['if']:.2f}   TSS: {m['tss']:.0f}   "
                f"Povp.: {m['povp']:.0f} W   Delo: {m['kj']:.0f} kJ ≈ {m['kcal']:.0f} kcal")
    if ocena:
        vrst.append(f"  (prosti/uporovni koraki so za IF/TSS ocenjeni na {OCENA_NEZNANO * 100:.0f} % FTP)")
    vrst.append("")
    vrst.append(ascii_profil(t, ftp, sirina=sirina, barve=barve))
    vrst.append("")
    vrst.append("  Koraki:")
    for i, k in enumerate(t.koraki, 1):
        vrst.append(f"   {i:2d}. {k.opis_dolg(ftp)}")
    vrst.append(f"  Kompaktno: {v_kompaktno(t.koraki)}")
    return "\n".join(vrst)
