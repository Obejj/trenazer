"""Shranjevanje končane vožnje (FIT + povzetek v .json ob .fit)."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from .fitzapis import preveri_fit, zapisi_fit
from .workouts import slug


def _evidenca_pot(fit: Path) -> Path:
    return Path(fit).with_suffix(".json")


def preberi_evidenco(fit: Path) -> dict:
    try:
        return json.loads(_evidenca_pot(fit).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def zapisi_evidenco(fit: Path, d: dict):
    _evidenca_pot(fit).write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")


def shrani_voznjo(v, ime_treninga: str, mapa_vozenj: Path, sim: bool = False) -> tuple[Path, dict]:
    mapa = Path(mapa_vozenj) / ("simulacije" if sim else "")
    zac = dt.datetime.fromtimestamp(v.vzorci[0].ts)
    osnova = f"{zac:%Y-%m-%d_%H%M}_{slug(ime_treninga)}"
    pot = mapa / f"{osnova}.fit"
    i = 2
    while pot.exists():
        pot = mapa / f"{osnova}_{i}.fit"
        i += 1
    zapisi_fit(v, pot)
    info = preveri_fit(pot)
    ime = ime_treninga if not sim else f"[SIMULACIJA] {ime_treninga}"
    opis = (f"Trening: {ime_treninga}. IF {info['if'] or 0:.2f}, TSS {info['tss'] or 0:.0f}, "
            f"{info['kcal'] or 0} kcal. Posneto z Elite Trainer.")
    intervali = list(getattr(v, "intervali", []) or [])
    ftp_test = getattr(v, "ftp_test", None)
    odmik = getattr(v, "odmik_w", 0) or 0
    if ftp_test:
        opis += f" FTP test: {ftp_test['ftp']} W."
    info = {**info, "intervali": intervali, "ftp_test": ftp_test, "odmik_w": odmik}
    povzetek = {k: (val.isoformat() if hasattr(val, "isoformat") else val) for k, val in info.items()
                if k not in ("intervali", "ftp_test")}
    zapisi_evidenco(pot, {"ime": ime, "opis": opis, "trening": ime_treninga, "simulacija": sim,
                          "povzetek": povzetek, "intervali": intervali, "ftp_test": ftp_test})
    return pot, info
