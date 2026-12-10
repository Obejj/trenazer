"""Nastavitve in poti."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml

KOREN = Path(os.environ.get("ELITE_TRAINER_HOME", Path(__file__).resolve().parent.parent))
NASTAVITVE = KOREN / "nastavitve.yaml"
PRIMER_NASTAVITEV = KOREN / "nastavitve.primer.yaml"
SKRIVNOSTI = Path(os.environ.get("ELITE_TRAINER_SECRETS", Path.home() / ".elite-trainer"))

PRIVZETO: dict[str, Any] = {
    "ftp": 200,
    "teza_kg": 70,
    "masa_kolesa_kg": 8,
    "max_srcni_utrip": 185,
    "mapa_treningov": "treningi",
    "mapa_vozenj": "voznje",
    "vrsta_aktivnosti": "indoor_cycling",   # ali virtual_activity
    "trenazer": {"ime_vsebuje": ["SUITO", "Elite"], "naslov": ""},
    "srcni_utrip": {"uporabi": True, "ime_vsebuje": ["HRM-Pro", "HRM"], "naslov": ""},
    "samodejno_shrani_naslov": True,
    "pisk": True,                       # pisk vsako sekundo zadnjih 5 s vsakega intervala
}


def _zdruzi(osnova: dict, nove: dict) -> dict:
    out = dict(osnova)
    for k, v in (nove or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _zdruzi(out[k], v)
        else:
            out[k] = v
    return out


def _seznam(v) -> list[str]:
    if not v:
        return []
    if isinstance(v, str):
        return [v]
    return [str(x) for x in v]


class Nastavitve(dict):
    @property
    def ftp(self) -> float:
        return float(self["ftp"])

    @property
    def mapa_treningov(self) -> Path:
        return _abs(self["mapa_treningov"])

    @property
    def mapa_vozenj(self) -> Path:
        return _abs(self["mapa_vozenj"])

    @property
    def trenazer_imena(self) -> list[str]:
        return _seznam(self["trenazer"].get("ime_vsebuje"))

    @property
    def hr_imena(self) -> list[str]:
        return _seznam(self["srcni_utrip"].get("ime_vsebuje"))


def _abs(p: str) -> Path:
    p = Path(str(p)).expanduser()
    return p if p.is_absolute() else KOREN / p


def nalozi() -> Nastavitve:
    d = {}
    pot = NASTAVITVE if NASTAVITVE.exists() else PRIMER_NASTAVITEV
    if pot.exists():
        try:
            d = yaml.safe_load(pot.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as e:
            raise SystemExit(f"Napaka v {pot.name}: {e}")
    n = Nastavitve(_zdruzi(PRIVZETO, d))
    try:
        if not 50 <= float(n["ftp"]) <= 600:
            raise ValueError
    except (TypeError, ValueError):
        raise SystemExit(f"FTP v {pot.name} mora biti število med 50 in 600 (je '{n['ftp']}').")
    return n


def shrani_naslov(sekcija: str, naslov: str) -> bool:
    """Zapiše naslov naprave v nastavitve.yaml in pri tem ohrani komentarje."""
    if not NASTAVITVE.exists():
        if PRIMER_NASTAVITEV.exists():
            NASTAVITVE.write_text(PRIMER_NASTAVITEV.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            NASTAVITVE.write_text(yaml.safe_dump(PRIVZETO, allow_unicode=True, sort_keys=False), encoding="utf-8")
    vrstice = NASTAVITVE.read_text(encoding="utf-8").splitlines()
    v_sekciji = False
    for i, v in enumerate(vrstice):
        if re.match(rf"^{re.escape(sekcija)}\s*:", v):
            v_sekciji = True
            continue
        if v_sekciji and re.match(r"^\S", v):
            # sekcija se konča brez naslova -> dodaj
            vrstice.insert(i, f'  naslov: "{naslov}"')
            break
        if v_sekciji:
            m = re.match(r"^(\s+)naslov\s*:", v)
            if m:
                komentar = ""
                if "#" in v:
                    komentar = "  #" + v.split("#", 1)[1]
                vrstice[i] = f'{m.group(1)}naslov: "{naslov}"{komentar}'
                break
    else:
        if v_sekciji:
            vrstice.append(f'  naslov: "{naslov}"')
        else:
            vrstice += [f"{sekcija}:", f'  naslov: "{naslov}"']
    NASTAVITVE.write_text("\n".join(vrstice) + "\n", encoding="utf-8")
    return True


def _yaml_vrednost(v) -> str:
    if v is None or v == "":
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(int(v)) if float(v).is_integer() else str(v)
    return '"' + str(v).replace('"', "'") + '"'


def shrani_vrednost(kljuc: str, vrednost, sekcija: str | None = None):
    """Zapiše eno vrednost v nastavitve.yaml in ohrani komentarje ter vrstni red."""
    if not NASTAVITVE.exists():
        src = PRIMER_NASTAVITEV.read_text(encoding="utf-8") if PRIMER_NASTAVITEV.exists() else ""
        NASTAVITVE.write_text(src, encoding="utf-8")
    vrstice = NASTAVITVE.read_text(encoding="utf-8").splitlines()
    val = _yaml_vrednost(vrednost)

    def nova(zamik, stara):
        komentar = ""
        m = re.search(r"\s#.*$", stara.split(":", 1)[1]) if ":" in stara else None
        if m:
            komentar = "  " + m.group(0).strip()
        return f"{zamik}{kljuc}: {val}{komentar}".rstrip()

    if sekcija is None:
        for i, v in enumerate(vrstice):
            if re.match(rf"^{re.escape(kljuc)}\s*:", v):
                vrstice[i] = nova("", v)
                break
        else:
            vrstice.append(f"{kljuc}: {val}")
    else:
        zac = next((i for i, v in enumerate(vrstice) if re.match(rf"^{re.escape(sekcija)}\s*:", v)), None)
        if zac is None:
            vrstice += [f"{sekcija}:", f"  {kljuc}: {val}"]
        else:
            konec = len(vrstice)
            for j in range(zac + 1, len(vrstice)):
                if re.match(r"^\S", vrstice[j]) and not vrstice[j].startswith("#"):
                    konec = j
                    break
            for j in range(zac + 1, konec):
                m = re.match(rf"^(\s+){re.escape(kljuc)}\s*:", vrstice[j])
                if m:
                    vrstice[j] = nova(m.group(1), vrstice[j])
                    break
            else:
                vrstice.insert(konec, f"  {kljuc}: {val}")
    NASTAVITVE.write_text("\n".join(vrstice) + "\n", encoding="utf-8")


def skrivnosti_mapa() -> Path:
    SKRIVNOSTI.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(SKRIVNOSTI, 0o700)
    except OSError:
        pass
    return SKRIVNOSTI
