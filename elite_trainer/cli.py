"""Ukazna vrstica: trenazer <ukaz> ..."""
from __future__ import annotations

import argparse
import asyncio
import logging
import shutil
import signal
import subprocess
import sys
from pathlib import Path

from . import config
from .fizika import skupna_masa
from .workouts import (PROSTO, Korak, NapakaTreninga, Trening, fmt_cas, najdi_trening, parse_kompaktno, povzetek,
                       profil_moci, metrike, seznam_treningov, shrani_trening, slug)

BARVE = sys.stdout.isatty()


def _nast(args) -> config.Nastavitve:
    n = config.nalozi()
    if getattr(args, "ftp", None):
        n["ftp"] = args.ftp
    return n


# ------------------------------------------------------------------ treningi
def ukaz_seznam(args):
    n = _nast(args)
    vsi = seznam_treningov(n.mapa_treningov)
    if not vsi:
        print(f"V mapi {n.mapa_treningov} ni treningov. Ustvari novega: trenazer novi")
        return 0
    print(f"Treningi (FTP {n.ftp:.0f} W):\n")
    print(f"  {'#':>2}  {'datoteka':<24} {'ime':<28} {'čas':>7} {'IF':>5} {'TSS':>4} {'kcal':>5}")
    for i, (p, t, napaka) in enumerate(vsi, 1):
        if t is None:
            print(f"  {i:>2}  {p.stem:<24} ✗ NAPAKA: {napaka}")
            continue
        m = metrike(profil_moci(t, n.ftp)[0], n.ftp)
        print(f"  {i:>2}  {p.stem:<24} {t.ime[:28]:<28} {fmt_cas(t.trajanje):>7} {m['if']:5.2f} {m['tss']:4.0f} {m['kcal']:5.0f}")
    print("\nPodrobnosti: trenazer pokazi <ime ali številka>    Vožnja: trenazer voznja <ime ali številka>")
    return 0


def ukaz_pokazi(args):
    n = _nast(args)
    t = najdi_trening(n.mapa_treningov, args.trening)
    print(povzetek(t, n.ftp, barve=BARVE, sirina=args.sirina))
    if t.pot:
        print(f"  Datoteka: {t.pot}")
    return 0


def ukaz_novi(args):
    n = _nast(args)
    if args.kompaktno:
        if not args.ime:
            print("Pri --kompaktno podaj tudi ime, npr.: trenazer novi \"Cona 2 60min\" --kompaktno \"...\"")
            return 2
        t = Trening(args.ime, parse_kompaktno(args.kompaktno), opis=args.opis or "")
        pot = n.mapa_treningov / f"{slug(t.ime)}.yaml"
        if pot.exists() and not args.prepisi:
            print(f"Trening {pot.name} že obstaja. Dodaj --prepisi ali izberi drugo ime.")
            return 1
        p = shrani_trening(t, n.mapa_treningov, pot)
        print(povzetek(t, n.ftp, barve=BARVE))
        print(f"\n✅ Shranjeno: {p}")
        return 0
    from .carovnik import novi
    novi(n.mapa_treningov, n.ftp, args.ime)
    return 0


def ukaz_uredi(args):
    n = _nast(args)
    t = najdi_trening(n.mapa_treningov, args.trening)
    if args.urejevalnik:
        if sys.platform == "darwin":
            subprocess.run(["open", "-t", str(t.pot)])
        else:
            ed = shutil.which("nano") or shutil.which("vi")
            subprocess.run([ed, str(t.pot)])
        print(f"Odprl sem {t.pot}. Ko shraniš, preveri: trenazer pokazi {t.pot.stem}")
        return 0
    if args.kompaktno:
        t.koraki = parse_kompaktno(args.kompaktno)
        shrani_trening(t, n.mapa_treningov)
        print(povzetek(t, n.ftp, barve=BARVE))
        print(f"\n✅ Shranjeno: {t.pot}")
        return 0
    from .carovnik import uredi
    uredi(t, n.mapa_treningov, n.ftp)
    return 0


def ukaz_kopiraj(args):
    n = _nast(args)
    t = najdi_trening(n.mapa_treningov, args.trening)
    nova = n.mapa_treningov / f"{slug(args.novo_ime)}.yaml"
    if nova.exists():
        print(f"Trening {nova.name} že obstaja.")
        return 1
    t.ime, t.pot = args.novo_ime, None
    p = shrani_trening(t, n.mapa_treningov, nova)
    print(f"✅ Kopija shranjena: {p}\n   Uredi jo z: trenazer uredi {p.stem}")
    return 0


def ukaz_izbrisi(args):
    n = _nast(args)
    t = najdi_trening(n.mapa_treningov, args.trening)
    if not args.da:
        odg = input(f"Res izbrišem trening '{t.ime}' ({t.pot.name})? (d/N): ").strip().lower()
        if odg not in ("d", "da", "y"):
            print("Nič nisem izbrisal.")
            return 0
    koš = n.mapa_treningov / ".izbrisani"
    koš.mkdir(exist_ok=True)
    cilj = koš / t.pot.name
    t.pot.replace(cilj)
    print(f"🗑  Izbrisano (varnostna kopija: {cilj}).")
    return 0


# ------------------------------------------------------------------ naprave
def _skener(args):
    if getattr(args, "simulacija", False):
        from .sim import LazenSkener
        return LazenSkener
    return None


def ukaz_skeniraj(args):
    n = _nast(args)
    from .ble import isci

    print(f"Iščem Bluetooth naprave {args.cas:.0f} s ... (zavrti pedala, da se Suito zbudi; navlaži HRM-Pro)")
    try:
        naprave = asyncio.run(isci(args.cas, n.trenazer_imena, n.hr_imena, skener=_skener(args)))
    except Exception as e:  # noqa: BLE001
        print(f"❌ Iskanje ni uspelo: {e}\n{BT_NAMIG}")
        return 1
    if not naprave:
        print("Nisem našel ne trenažerja ne merilca srčnega utripa.\n" + BT_NAMIG)
        return 1
    for i, d in enumerate(naprave, 1):
        vrsta = "trenažer (FTMS)" if d.je_trenazer else "srčni utrip"
        print(f"  {i}) {d.ime:<24} {vrsta:<16} signal {d.rssi} dBm   naslov {d.naslov}")
    if args.shrani:
        tr = [d for d in naprave if d.je_trenazer]
        hr = [d for d in naprave if d.je_hr]
        if tr:
            config.shrani_naslov("trenazer", tr[0].naslov)
            print(f"✅ Shranjen trenažer: {tr[0].ime} ({tr[0].naslov})")
        if hr:
            config.shrani_naslov("srcni_utrip", hr[0].naslov)
            print(f"✅ Shranjen merilec utripa: {hr[0].ime} ({hr[0].naslov})")
    else:
        print("\nZa shranjevanje naslovov (samodejna povezava): trenazer skeniraj --shrani")
    return 0


BT_NAMIG = """Namigi:
  • macOS: Sistemske nastavitve → Zasebnost in varnost → Bluetooth → dovoli aplikaciji Terminal.
  • Zavrti pedala, da se Suito zbudi. Zapri Zwift / MyWhoosh / My E-Training in odklopi Suito na telefonu.
  • HRM-Pro: navlaži elektrodi in si ga nadeni (brez stika s kožo se ne oglasi). Ne sme biti hkrati
    povezan z drugo aplikacijo prek Bluetootha (npr. Zwift na telefonu)."""


# ------------------------------------------------------------------ vožnja
def _trening_za_voznjo(n, ime: str) -> Trening:
    if ime.lower() in ("prosto", "free", "prosta"):
        return Trening("Prosta vožnja", [Korak(PROSTO, 6 * 3600, naklon=0)], opis="Prosta vožnja")
    from . import knjiznica
    if knjiznica.je_knjiznica(ime):
        return knjiznica.najdi(ime)
    return najdi_trening(n.mapa_treningov, ime)


async def _voznja_async(args, n, t: Trening, sim: bool) -> int:
    from .ble import FtmsTrenazer, MerilecUtripa
    from .voznja import Voznik

    pospesek = args.pospesek if sim else 1.0
    simulacija = None
    obvesti_ref = {"f": lambda s: print(s, flush=True)}

    def obvesti(s):
        obvesti_ref["f"](s)

    if sim:
        from .sim import LazenSkener, Simulacija
        simulacija = Simulacija(pospesek=pospesek, masa=skupna_masa(n),
                                ftp=n.ftp, izpad_trenazerja=args.izpad_trenazerja, izpad_hr=args.izpad_hr)
        trenazer = FtmsTrenazer("", n.trenazer_imena, odjemalec=simulacija.tovarna_trenazerja,
                                skener=LazenSkener, obvesti=obvesti, zamik_obnove=3.0 / max(1.0, pospesek ** 0.5))
        hr = None if args.brez_hr else MerilecUtripa("", n.hr_imena, odjemalec=simulacija.tovarna_hr,
                                                       skener=LazenSkener, obvesti=obvesti,
                                                       zamik_obnove=3.0 / max(1.0, pospesek ** 0.5))
    else:
        trenazer = FtmsTrenazer(n["trenazer"].get("naslov") or "", n.trenazer_imena, obvesti=obvesti)
        uporabi_hr = n["srcni_utrip"].get("uporabi", True) and not args.brez_hr
        hr = MerilecUtripa(n["srcni_utrip"].get("naslov") or "", n.hr_imena, obvesti=obvesti) if uporabi_hr else None

    # --- trenažer
    print("Povezujem trenažer ..." + (" (SIMULACIJA)" if sim else ""))
    ok = False
    napaka = None
    for poskus in range(2):
        try:
            ok = await trenazer.povezi(cas_iskanja=10)
            if ok:
                break
        except Exception as e:  # noqa: BLE001
            napaka = str(e) or "ni odziva"
            if trenazer.naslov and poskus == 0 and not sim:
                print(f"  Shranjen naslov ni dosegljiv ({e}); iščem znova ...")
                trenazer.naslov = ""
                continue
        break
    if not ok:
        print(f"❌ Trenažerja ne najdem{': ' + str(napaka) if napaka else ''}.\n{BT_NAMIG}")
        return 1
    print(f"✅ Trenažer: {trenazer.ime} ({trenazer.naslov})")
    if not sim and n.get("samodejno_shrani_naslov") and trenazer.naslov != (n["trenazer"].get("naslov") or ""):
        config.shrani_naslov("trenazer", trenazer.naslov)
        print("   (naslov shranjen v nastavitve.yaml)")

    # --- srčni utrip
    if hr is not None:
        print("Povezujem merilec srčnega utripa (HRM-Pro) ...")
        try:
            if await asyncio.wait_for(hr.povezi(cas_iskanja=8), timeout=30):
                print(f"✅ Srčni utrip: {hr.ime} ({hr.naslov})")
                if not sim and n.get("samodejno_shrani_naslov") and hr.naslov != (n["srcni_utrip"].get("naslov") or ""):
                    config.shrani_naslov("srcni_utrip", hr.naslov)
                    print("   (naslov shranjen v nastavitve.yaml)")
            else:
                print("⚠ Merilca srčnega utripa ne najdem – vožnja bo brez utripa. "
                      "(Navlaži HRM-Pro; ne sme biti povezan z drugo aplikacijo.)")
                hr = None
        except Exception as e:  # noqa: BLE001
            e = str(e) or "ni odziva"
            if hr.naslov:
                print(f"⚠ HRM-Pro trenutno ni dosegljiv ({e}). Poskušal bom v ozadju ves čas vožnje.")
                hr._loop = asyncio.get_running_loop()
                hr._zacni_obnovo()
            else:
                print(f"⚠ Merilec utripa ni povezan ({e}) – vožnja bo brez utripa.")
                hr = None

    print()
    print(povzetek(t, n.ftp, barve=BARVE).split("\n  Koraki:")[0])
    print()

    from .kalorije import profil_iz_nastavitev
    voznik = Voznik(t, n.ftp, trenazer, hr, pospesek=pospesek, vrsta=str(n["vrsta_aktivnosti"]),
                    profil=profil_iz_nastavitev(n), masa=skupna_masa(n), prosta=(t.opis == "Prosta vožnja"),
                    samodejni_zacetek=not getattr(args, "takoj", False),
                    skript_tipk=getattr(args, "skript_tipk", None))
    obvesti_ref["f"] = voznik.obvesti
    loop = asyncio.get_running_loop()
    try:
        loop.add_signal_handler(signal.SIGINT, lambda: voznik.zunanje_tipke.append("\x03"))
    except (NotImplementedError, RuntimeError):
        pass
    try:
        voznja = await voznik.pozeni()
    except Exception as e:  # noqa: BLE001
        print(f"\n❌ Napaka med vožnjo: {e} – shranjujem, kar je posneto.")
        logging.getLogger(__name__).debug("napaka", exc_info=True)
        voznja = voznik.voznja
    finally:
        try:
            loop.remove_signal_handler(signal.SIGINT)
        except Exception:  # noqa: BLE001
            pass
        await trenazer.prekini()
        if hr:
            await hr.prekini()

    if simulacija and simulacija.suito:
        args._sim_ukazi = simulacija.suito.ukazi
    args._obnove = (trenazer.stevilo_obnov, hr.stevilo_obnov if hr else 0)
    return _po_voznji(args, n, t, voznja, sim)


def _po_voznji(args, n, t: Trening, v, sim: bool) -> int:
    if v is None or not v.vzorci:
        print("Vožnja ni bila začeta – nič ne shranim." if getattr(v, "vzorci", None) == [] else
              "Ni posnetih podatkov – nič ne shranim.")
        return 1
    if len(v.vzorci) < 60 and sys.stdin.isatty() and not sim:
        odg = input(f"Vožnja je trajala le {len(v.vzorci)} s. Vseeno shranim? (d/N): ").strip().lower()
        if odg not in ("d", "da", "y"):
            print("Ne shranim.")
            return 0
    from .shranjevanje import shrani_voznjo
    pot, info = shrani_voznjo(v, t.ime, n.mapa_vozenj, sim)
    print("\n=== Vožnja končana ===")
    print(f"  Trening:     {t.ime}")
    print(f"  Čas:         {fmt_cas(info['cas_s'] or 0)}   Razdalja: {(info['razdalja_m'] or 0) / 1000:.2f} km")
    print(f"  Moč:         povp. {info['povp_moc']} W   NP {info['np']} W   IF {info['if'] or 0:.2f}   TSS {info['tss'] or 0:.0f}")
    print(f"  Kadenca:     povp. {info['povp_kadenca']}")
    from .kalorije import izracunaj
    kal = izracunaj(v.vzorci, v.profil)
    print(f"  Energija:    {info['delo_kj']:.0f} kJ  ≈ {info['kcal']} kcal  (ocena: {kal.metoda})")
    print(f"  Srčni utrip: povp. {info['povp_hr'] or '—'}   maks. {info['max_hr'] or '—'}")
    print(f"  Krogov (korakov): {info['krogov']}   Zapisov: {info['zapisov']}")
    print(f"💾 Shranjeno: {pot}  (datoteka FIT preverjena ✓)")
    args._fit = pot
    return 0


def ukaz_voznja(args):
    n = _nast(args)
    t = _trening_za_voznjo(n, args.trening)
    sim = bool(getattr(args, "simulacija", False))
    try:
        return asyncio.run(_voznja_async(args, n, t, sim))
    except KeyboardInterrupt:
        print("\nPrekinjeno.")
        return 130


def ukaz_simuliraj(args):
    args.simulacija = True
    return ukaz_voznja(args)


def ukaz_voznje(args):
    from .shranjevanje import preberi_evidenco
    n = _nast(args)
    fits = sorted(n.mapa_vozenj.glob("*.fit"))
    if not fits:
        print(f"Ni shranjenih voženj v {n.mapa_vozenj}.")
        return 0
    print(f"Vožnje v {n.mapa_vozenj}:\n")
    for p in fits[-args.zadnjih:]:
        ev = preberi_evidenco(p)
        pov = ev.get("povzetek") or {}
        ime = ev.get("trening") or p.stem
        cas = pov.get("cas_s")
        moc = pov.get("povp_moc")
        tss = pov.get("tss")
        dod = []
        if cas is not None:
            dod.append(fmt_cas(cas))
        if moc is not None:
            dod.append(f"{moc} W")
        if tss is not None:
            dod.append(f"TSS {round(tss)}")
        print(f"  {p.name:<48} {ime}  {'  '.join(dod)}")
    return 0


def ukaz_preveri(args):
    from .fitzapis import preveri_fit
    try:
        info = preveri_fit(Path(args.datoteka))
    except Exception as e:  # noqa: BLE001
        print(f"❌ {e}")
        return 1
    print("✅ Datoteka FIT je veljavna:")
    for k, v in info.items():
        print(f"   {k}: {v}")
    return 0


def ukaz_aplikacija(args):
    from .gui.__main__ import main as gui_main
    return gui_main((["--brskalnik"] if args.brskalnik else []) + (["--vrata", str(args.vrata)] if args.vrata else []))


def ukaz_stanje(args):
    n = _nast(args)
    print(f"Nastavitve:   {config.NASTAVITVE if config.NASTAVITVE.exists() else config.PRIMER_NASTAVITEV}")
    print(f"FTP:          {n.ftp:.0f} W    teža: {n['teza_kg']} kg")
    print(f"Trenažer:     {n['trenazer'].get('naslov') or '(še ni shranjen – poišče se samodejno)'}")
    hr = n["srcni_utrip"]
    print(f"Srčni utrip:  {'izklopljen' if not hr.get('uporabi', True) else (hr.get('naslov') or '(še ni shranjen – poišče se samodejno)')}")
    print(f"Treningi:     {n.mapa_treningov}")
    print(f"Vožnje:       {n.mapa_vozenj}")
    return 0


# ------------------------------------------------------------------ argparse
OPIS = """Elite Suito trenažer – treningi v ERG načinu in beleženje v datoteko .fit.

Pogosti ukazi:
  trenazer seznam                      seznam treningov (čas, IF, TSS)
  trenazer pokazi cona-2-60min         profil in podrobnosti treninga
  trenazer novi                        nov trening (čarovnik)
  trenazer voznja cona-2-60min         začni vožnjo
  trenazer voznja prosto               prosta vožnja
  trenazer simuliraj cona-2-60min      preizkus brez trenažerja
  trenazer voznje                      seznam shranjenih voženj
  trenazer aplikacija                  grafična aplikacija (okno)
"""


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="trenazer", description=OPIS, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-v", "--podrobno", action="store_true", help="izpisuj podrobnosti (za iskanje napak)")
    sp = p.add_subparsers(dest="ukaz", metavar="ukaz")

    def dodaj(ime, f, pomoc, aliasi=()):
        s = sp.add_parser(ime, help=pomoc, aliases=list(aliasi), description=pomoc)
        s.set_defaults(f=f)
        return s

    s = dodaj("seznam", ukaz_seznam, "seznam treningov", ["list", "ls"])
    s.add_argument("--ftp", type=float, help="izračun z drugim FTP")
    s = dodaj("pokazi", ukaz_pokazi, "pokaži trening (profil, IF, TSS)", ["pokaži", "show"])
    s.add_argument("trening")
    s.add_argument("--ftp", type=float)
    s.add_argument("--sirina", type=int, default=60, help="širina grafa")
    s = dodaj("novi", ukaz_novi, "nov trening (čarovnik ali --kompaktno)", ["nov", "new"])
    s.add_argument("ime", nargs="?")
    s.add_argument("--kompaktno", "-k", help='npr. "ramp 5m 50%%-73%%; 52m 150W; ramp 3m 73%%-50%%"')
    s.add_argument("--opis", default="")
    s.add_argument("--prepisi", action="store_true")
    s.add_argument("--ftp", type=float)
    s = dodaj("uredi", ukaz_uredi, "uredi trening", ["edit"])
    s.add_argument("trening")
    s.add_argument("--urejevalnik", "-e", action="store_true", help="odpri datoteko YAML v urejevalniku")
    s.add_argument("--kompaktno", "-k", help="zamenjaj vse korake s kompaktnim zapisom")
    s.add_argument("--ftp", type=float)
    s = dodaj("kopiraj", ukaz_kopiraj, "kopiraj trening pod novim imenom", ["copy", "cp"])
    s.add_argument("trening")
    s.add_argument("novo_ime")
    s = dodaj("izbrisi", ukaz_izbrisi, "izbriši trening", ["izbriši", "delete", "rm"])
    s.add_argument("trening")
    s.add_argument("--da", action="store_true", help="brez potrditve")

    for ime, f, pomoc, aliasi in (("voznja", ukaz_voznja, "začni vožnjo s trenažerjem", ["vožnja", "ride"]),
                                  ("simuliraj", ukaz_simuliraj, "vožnja s simuliranim trenažerjem (preizkus)",
                                   ["simulate", "sim"])):
        s = dodaj(ime, f, pomoc, aliasi)
        s.add_argument("trening", help="ime/številka treninga ali 'prosto'")
        s.add_argument("--brez-hr", action="store_true", help="brez merilca srčnega utripa")
        s.add_argument("--ftp", type=float, help="FTP samo za to vožnjo")
        s.add_argument("--takoj", action="store_true", help="začni takoj (brez čakanja na 5 s vrtenja)")
        if ime == "simuliraj":
            s.add_argument("--pospesek", type=float, default=1.0, help="hitrost simulacije (npr. 60 = 1 min v 1 s)")
            s.add_argument("--izpad-hr", type=float, help="simuliraj izpad HRM po N sekundah")
            s.add_argument("--izpad-trenazerja", type=float, help="simuliraj izpad trenažerja po N sekundah")

    s = dodaj("skeniraj", ukaz_skeniraj, "poišči trenažer in HRM-Pro", ["scan", "isci"])
    s.add_argument("--cas", type=float, default=8.0)
    s.add_argument("--shrani", action="store_true", help="shrani najdene naslove v nastavitve")
    s.add_argument("--simulacija", action="store_true", help=argparse.SUPPRESS)
    s = dodaj("voznje", ukaz_voznje, "seznam shranjenih voženj", ["vožnje", "rides"])
    s.add_argument("--zadnjih", type=int, default=20)
    s = dodaj("preveri", ukaz_preveri, "preveri datoteko .fit", ["validate"])
    s.add_argument("datoteka")
    dodaj("stanje", ukaz_stanje, "pokaži nastavitve", ["status"])
    s = dodaj("aplikacija", ukaz_aplikacija, "odpri grafično aplikacijo", ["gui", "app"])
    s.add_argument("--brskalnik", action="store_true", help="odpri v brskalniku")
    s.add_argument("--vrata", type=int, default=0)
    return p


def main(argv=None) -> int:
    p = parser()
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.podrobno else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")
    if not getattr(args, "f", None):
        p.print_help()
        return 0
    try:
        return args.f(args) or 0
    except NapakaTreninga as e:
        print(f"❌ {e}")
        return 1
    except KeyboardInterrupt:
        print("\nPrekinjeno.")
        return 130
