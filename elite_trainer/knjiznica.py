"""Vgrajena knjižnica treningov (v % FTP, zato se samodejno prilagodijo tvojemu FTP).

Ti treningi so samo za branje; uporabnikovi treningi v mapi treningi/ ostanejo nedotaknjeni.
Če želiš vgrajen trening spremeniti, ga v aplikaciji kopiraj med »Moje treninge«.
"""
from __future__ import annotations

from .workouts import Trening, korak_iz_slovarja


# --- pomočniki za opis korakov (trajanje v minutah, moč v % FTP)
def _t(minute: float) -> str:
    s = int(round(minute * 60))
    return f"{s // 60}m" if s % 60 == 0 else f"{s}s"


def S(minute, pct, ime="", kad=None, test=False):          # stalna moč
    d = {"tip": "stalno", "trajanje": _t(minute), "moc": f"{pct}%"}
    if ime:
        d["ime"] = ime
    if kad:
        d["kadenca"] = kad
    if test:
        d["test"] = True
    return d


def R(minute, od, do, ime="", kad=None):                    # rampa
    d = {"tip": "rampa", "trajanje": _t(minute), "od": f"{od}%", "do": f"{do}%"}
    if ime:
        d["ime"] = ime
    if kad:
        d["kadenca"] = kad
    return d


def P(krat, *koraki, ime=""):                                # ponovitve
    d = {"tip": "ponovi", "krat": krat, "koraki": list(koraki)}
    if ime:
        d["ime"] = ime
    return d


def F(minute, ime, naklon=1.0, kad=None):                    # prosto (vozi po občutku) – testni blok
    d = {"tip": "prosto", "trajanje": _t(minute), "naklon": naklon, "ime": ime, "test": True}
    if kad:
        d["kadenca"] = kad
    return d


# Ogrevanje se začne zelo nizko (30 % FTP ≈ 60 W pri FTP 200 W) in se dvigne postopoma.
OGREVANJE = R(10, 30, 65, "Ogrevanje", 90)
OGREVANJE_5 = R(5, 30, 60, "Ogrevanje", 90)
OHLAJANJE = R(5, 60, 40, "Ohlajanje", 85)
OHLAJANJE_10 = R(10, 60, 40, "Ohlajanje", 85)


def _ramp_koraki():
    ks = [R(5, 30, 55, "Ogrevanje", 90), S(3, 55, "Pripravi se", 90)]
    pct, i = 55, 1
    while pct <= 180:
        ks.append(S(1, pct, f"Ramp {i}", 90, test=True))
        pct += 6
        i += 1
    return ks


# kategorija -> seznam (id, ime, opis, koraki, test)
KATEGORIJE: list[tuple[str, str, list[tuple[str, str, str, list, str]]]] = [
    ("testi", "Testi", [
        ("ramp-test", "Ramp test",
         "Ogrevanje, nato vsako minuto +6 % FTP do odpovedi. Ko ne zmoreš več, pritisni Konec. "
         "FTP = 75 % najboljše 1-minutne moči.", _ramp_koraki(), "ramp"),
        ("ftp-test-20", "20-minutni FTP test",
         "Ogrevanje, 5 min predobremenitev, regeneracija, 20 min čim močneje (moč določaš sam – prosta vožnja), "
         "ohlajanje. FTP = 95 % povprečne moči 20-min bloka.",
         [OGREVANJE, P(3, S(1, 100, "Hitro vrtenje", 105), S(1, 50, "Lahko", 85)), S(5, 105, "Predobremenitev", 95),
          S(10, 50, "Regeneracija", 85), F(20, "FTP test – 20 min (čim močneje, enakomerno)"), OHLAJANJE_10], "20min"),
        ("ftp-test-8", "8-minutni FTP test",
         "Ogrevanje in 2× 8 min čim močneje z 10 min odmora (moč določaš sam). "
         "FTP = 90 % povprečja obeh 8-min blokov.",
         [OGREVANJE, P(3, S(1, 100, "Hitro vrtenje", 105), S(1, 50, "Lahko", 85)), S(5, 50, "Lahko", 85),
          F(8, "FTP test – 8 min (1/2)"), S(10, 50, "Odmor", 85), F(8, "FTP test – 8 min (2/2)"), OHLAJANJE_10],
         "8min"),
    ]),
    ("cona-2", "Cona 2", [
        ("cona-2-45", "Cona 2 – 45 min", "Enakomerna vzdržljivostna vožnja.",
         [OGREVANJE_5, S(35, 68, "Cona 2", 90), OHLAJANJE], ""),
        ("cona-2-60", "Cona 2 – 60 min", "Enakomerna vzdržljivostna vožnja.",
         [OGREVANJE_5, S(50, 68, "Cona 2", 90), OHLAJANJE], ""),
        ("cona-2-90", "Cona 2 – 90 min", "Dolga vzdržljivostna vožnja.",
         [OGREVANJE_5, S(80, 67, "Cona 2", 90), OHLAJANJE], ""),
        ("cona-2-kadenca", "Cona 2 s kadenco", "Cona 2 z menjavo kadence (moč ostane enaka).",
         [OGREVANJE_5, S(10, 68, "Cona 2", 90),
          P(4, S(4, 68, "Nizka kadenca", 70), S(4, 68, "Visoka kadenca", 100), S(2, 68, "Normalno", 90)),
          S(5, 68, "Cona 2", 90), OHLAJANJE], ""),
    ]),
    ("tempo", "Tempo", [
        ("tempo-3x10", "Tempo 3×10 min", "3× 10 min v coni 3 z 5 min odmora.",
         [OGREVANJE, P(3, S(10, 82, "Tempo", 90), S(5, 55, "Odmor", 85)), OHLAJANJE], ""),
        ("tempo-2x15", "Tempo 2×15 min", "2× 15 min v coni 3.",
         [OGREVANJE, P(2, S(15, 83, "Tempo", 90), S(5, 55, "Odmor", 85)), OHLAJANJE], ""),
        ("tempo-45", "Tempo 45 min", "Daljši enakomeren tempo.",
         [OGREVANJE, S(30, 80, "Tempo", 90), OHLAJANJE], ""),
    ]),
    ("sweet-spot", "Sweet Spot", [
        ("ss-3x10", "Sweet Spot 3×10 min", "3× 10 min pri 88–93 % FTP.",
         [OGREVANJE, P(3, S(10, 90, "Sweet spot", 90), S(5, 55, "Odmor", 85)), OHLAJANJE], ""),
        ("ss-2x15", "Sweet Spot 2×15 min", "2× 15 min pri 88–93 % FTP.",
         [OGREVANJE, P(2, S(15, 90, "Sweet spot", 90), S(5, 55, "Odmor", 85)), OHLAJANJE], ""),
        ("ss-2x20", "Sweet Spot 2×20 min", "2× 20 min pri 88–92 % FTP.",
         [OGREVANJE, P(2, S(20, 89, "Sweet spot", 90), S(5, 55, "Odmor", 85)), OHLAJANJE], ""),
    ]),
    ("prag", "Prag (Threshold)", [
        ("prag-2x15", "Prag 2×15 min", "2× 15 min pri 95–100 % FTP.",
         [OGREVANJE, P(2, S(15, 97, "Prag", 92), S(7, 55, "Odmor", 85)), OHLAJANJE], ""),
        ("prag-3x10", "Prag 3×10 min", "3× 10 min pri 100 % FTP.",
         [OGREVANJE, P(3, S(10, 100, "Prag", 92), S(5, 55, "Odmor", 85)), OHLAJANJE], ""),
        ("over-under", "Over-Unders", "3 serije: 4× (2 min 95 % + 1 min 105 %).",
         [OGREVANJE, P(3, P(4, S(2, 95, "Pod", 90), S(1, 105, "Nad", 95)), S(6, 55, "Odmor", 85)), OHLAJANJE], ""),
    ]),
    ("vo2max", "VO2max", [
        ("vo2-5x3", "VO2max 5×3 min", "5× 3 min pri 115 % FTP s 3 min odmora.",
         [OGREVANJE, P(5, S(3, 115, "VO2max", 100), S(3, 50, "Odmor", 85)), OHLAJANJE], ""),
        ("vo2-4x4", "VO2max 4×4 min", "4× 4 min pri 110 % FTP s 4 min odmora.",
         [OGREVANJE, P(4, S(4, 110, "VO2max", 100), S(4, 50, "Odmor", 85)), OHLAJANJE], ""),
        ("vo2-30-30", "30/30 intervali", "2 seriji po 10× (30 s 120 % / 30 s 50 %).",
         [OGREVANJE, P(2, P(10, S(0.5, 120, "Hitro", 100), S(0.5, 50, "Lahko", 85)), S(5, 50, "Odmor", 85)),
          OHLAJANJE], ""),
    ]),
    ("regeneracija", "Regeneracija", [
        ("reg-30", "Aktivna regeneracija 30 min", "Zelo lahko vrtenje.",
         [R(5, 30, 50, "Ogrevanje", 85), S(20, 50, "Regeneracija", 85), R(5, 50, 40, "Ohlajanje", 85)], ""),
        ("reg-45", "Lahko vrtenje 45 min", "Lahko vrtenje z malo višjo kadenco.",
         [R(5, 30, 52, "Ogrevanje", 85), S(35, 52, "Lahko", 90), R(5, 52, 40, "Ohlajanje", 85)], ""),
    ]),
]

PREDPONA = "lib:"


def _sestavi(tid: str, ime: str, opis: str, koraki: list, test: str) -> Trening:
    return Trening(ime=ime, koraki=[korak_iz_slovarja(k) for k in koraki], opis=opis, test=test)


def kategorije() -> list[dict]:
    """[{id, ime, treningi: [(id, Trening), ...]}]"""
    out = []
    for kid, kime, seznam in KATEGORIJE:
        out.append({"id": kid, "ime": kime,
                    "treningi": [(f"{PREDPONA}{kid}/{tid}", _sestavi(tid, ime, opis, ks, test))
                                 for tid, ime, opis, ks, test in seznam]})
    return out


def je_knjiznica(trening_id: str) -> bool:
    return str(trening_id).startswith(PREDPONA)


def najdi(trening_id: str) -> Trening:
    for k in kategorije():
        for tid, t in k["treningi"]:
            if tid == trening_id:
                return t
    raise FileNotFoundError(f"Treninga '{trening_id}' ni v knjižnici.")


def vsi() -> list[tuple[str, Trening]]:
    return [x for k in kategorije() for x in k["treningi"]]
