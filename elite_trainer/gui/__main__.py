"""Zagon grafične aplikacije:  python -m elite_trainer.gui  [--brskalnik] [--vrata N]"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import sys
import threading
import time
import webbrowser
from pathlib import Path


def _dnevnik():
    mapa = Path.home() / "Library" / "Logs" if sys.platform == "darwin" else Path.home() / ".elite-trainer"
    mapa.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=str(mapa / "Trenazer.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return mapa / "Trenazer.log"


def _mac_ime_in_ikona():
    """Ime v menijski vrstici in ikona v Docku (sicer bi pisalo »Python«)."""
    try:
        from Foundation import NSBundle
        info = NSBundle.mainBundle().infoDictionary()
        info["CFBundleName"] = "Trenažer"
        info["CFBundleDisplayName"] = "Trenažer"
    except Exception:  # noqa: BLE001
        pass
    try:
        from AppKit import NSApplication, NSImage
        ikona = Path(__file__).resolve().parents[2] / "macos" / "ikona.png"
        if ikona.exists():
            slika = NSImage.alloc().initWithContentsOfFile_(str(ikona))
            NSApplication.sharedApplication().setApplicationIconImage_(slika)
    except Exception:  # noqa: BLE001
        pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="trenazer aplikacija")
    ap.add_argument("--brskalnik", action="store_true", help="odpri v brskalniku namesto v oknu aplikacije")
    ap.add_argument("--vrata", type=int, default=0, help="vrata strežnika (privzeto naključna)")
    ap.add_argument("--brez-okna", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    dnevnik = _dnevnik()
    zaklep = _en_primerek()
    if zaklep is None:
        msg = "Trenažer je že odprt."
        print(msg, file=sys.stderr)
        if sys.platform == "darwin":
            os.system(f"osascript -e 'display notification \"{msg}\" with title \"Trenažer\"'")
        return 1

    from .streznik import zazeni
    _prepreci_spanje()

    def _na_term(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, _na_term)

    pripravljen = threading.Event()
    stanje = {"url": None, "napaka": None}
    zanka = asyncio.new_event_loop()

    def nit():
        asyncio.set_event_loop(zanka)

        def ob_zagonu(url):
            stanje["url"] = url
            pripravljen.set()
        try:
            zanka.run_until_complete(zazeni(args.vrata, ob_zagonu))
        except Exception as e:  # noqa: BLE001
            logging.exception("strežnik")
            stanje["napaka"] = e
            pripravljen.set()

    threading.Thread(target=nit, name="ble-in-streznik", daemon=True).start()
    pripravljen.wait(20)
    if not stanje["url"]:
        print(f"Strežnik se ni zagnal: {stanje['napaka']} (dnevnik: {dnevnik})", file=sys.stderr)
        return 1
    url = stanje["url"]
    logging.info("vmesnik na %s", url)

    if args.brez_okna:
        print(url, flush=True)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            _ugasni(zanka)
            return 0

    if not args.brskalnik:
        try:
            if sys.platform == "darwin":
                _mac_ime_in_ikona()
            import webview  # pywebview
            webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
            glavno = webview.create_window("Trenažer", url, width=1280, height=860, min_size=(1000, 700),
                                           background_color="#111418")
            _pripravi_mini(url, glavno)
            webview.start()
            _ugasni(zanka)
            return 0
        except Exception as e:  # noqa: BLE001
            logging.warning("pywebview ni na voljo (%s) – odpiram brskalnik", e)

    print(f"Odpri v brskalniku: {url}   (Ctrl+C za konec)")
    webbrowser.open(url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        _ugasni(zanka)
        return 0


# ------------------------------------------------------------------ plavajoče mini okno
MINI_DATOTEKA = Path.home() / ".elite-trainer" / "mini-okno.json"
MINI_SIRINA, MINI_VISINA = 380, 104


def _mini_nalozi() -> tuple[int, int] | None:
    import json
    try:
        d = json.loads(MINI_DATOTEKA.read_text(encoding="utf-8"))
        return int(d["x"]), int(d["y"])
    except Exception:  # noqa: BLE001
        return None


def _mini_shrani(x, y):
    import json
    try:
        MINI_DATOTEKA.parent.mkdir(parents=True, exist_ok=True)
        MINI_DATOTEKA.write_text(json.dumps({"x": int(x), "y": int(y)}), encoding="utf-8")
    except Exception:  # noqa: BLE001
        logging.exception("mini okno: položaja ni mogoče shraniti")


def _mini_zacetni_polozaj(zaslonov: list) -> tuple[int | None, int | None]:
    """Shranjen položaj (če je še na kakem zaslonu), sicer sredina zgoraj na glavnem zaslonu."""
    shranjen = _mini_nalozi()
    if shranjen and any(z.x - 40 <= shranjen[0] <= z.x + z.width - 60 and z.y - 10 <= shranjen[1] <= z.y + z.height - 40
                        for z in zaslonov):
        return shranjen
    if zaslonov:
        z = zaslonov[0]
        return int(z.x + (z.width - MINI_SIRINA) / 2), int(z.y + 32)
    return None, None


def _mini_nastavi_macos(okno):
    """Mini okno naj bo vedno vidno: nad drugimi okni, na vseh namizjih in tudi nad aplikacijami čez cel zaslon."""
    if sys.platform != "darwin":
        return
    try:
        import AppKit
        from PyObjCTools import AppHelper

        def nastavi():
            nw = getattr(okno, "native", None)
            if nw is None:
                nw = next((w for w in AppKit.NSApplication.sharedApplication().windows()
                           if str(w.title()) == "Trenažer – mini"), None)
            if nw is None:
                return
            vedenje = (getattr(AppKit, "NSWindowCollectionBehaviorCanJoinAllSpaces", 1)
                       | getattr(AppKit, "NSWindowCollectionBehaviorFullScreenAuxiliary", 256)
                       | getattr(AppKit, "NSWindowCollectionBehaviorIgnoresCycle", 64))
            nw.setCollectionBehavior_(vedenje)
            nw.setLevel_(getattr(AppKit, "NSStatusWindowLevel", 25))
            nw.setHidesOnDeactivate_(False)
            nw.setMovableByWindowBackground_(True)
        AppHelper.callAfter(nastavi)
    except Exception:  # noqa: BLE001
        logging.exception("mini okno: nastavitev nad celozaslonskimi aplikacijami ni uspela")


def _pripravi_mini(url: str, glavno) -> None:
    """Registrira kljuki za odpiranje/zapiranje mini okna (gumb na zaslonu Vožnja)."""
    import webview
    from . import streznik

    stanje = {"okno": None, "cakam_shranjevanje": None}
    kljucavnica = threading.Lock()

    def ob_premiku(x, y):
        t = stanje["cakam_shranjevanje"]
        if t is not None:
            t.cancel()
        t = threading.Timer(0.6, _mini_shrani, args=(x, y))
        t.daemon = True
        stanje["cakam_shranjevanje"] = t
        t.start()

    def ob_zaprtju():
        stanje["okno"] = None

    def ustvari():
        try:
            try:
                zaslonov = list(webview.screens)
            except Exception:  # noqa: BLE001
                zaslonov = []
            x, y = _mini_zacetni_polozaj(zaslonov)
            okno = webview.create_window("Trenažer – mini", url.rstrip("/") + "/mini", width=MINI_SIRINA,
                                         height=MINI_VISINA, x=x, y=y, resizable=False, frameless=True,
                                         easy_drag=True, on_top=True, focus=False, shadow=True,
                                         background_color="#111418", min_size=(MINI_SIRINA, MINI_VISINA))
            if okno is None:
                stanje["okno"] = None
                return
            stanje["okno"] = okno
            okno.events.moved += ob_premiku
            okno.events.closed += ob_zaprtju
            okno.events.shown += lambda: _mini_nastavi_macos(okno)
        except Exception:  # noqa: BLE001
            logging.exception("mini okno")
            stanje["okno"] = None

    def odpri():
        with kljucavnica:
            if stanje["okno"] is not None:
                return
            stanje["okno"] = True        # rezervacija, da dvojni klik ne odpre dveh oken
        threading.Thread(target=ustvari, name="mini-okno", daemon=True).start()

    def zapri():
        okno = stanje["okno"]
        stanje["okno"] = None
        if okno not in (None, True):
            try:
                okno.destroy()
            except Exception:  # noqa: BLE001
                logging.exception("mini okno: zapiranje")

    streznik.MINI["odpri"] = odpri
    streznik.MINI["zapri"] = zapri
    streznik.MINI["odprto"] = lambda: stanje["okno"] is not None
    try:
        glavno.events.closing += zapri       # ob zaprtju glavnega okna se zapre tudi mini okno
    except Exception:  # noqa: BLE001
        pass


def _prepreci_spanje():
    """macOS: zaslon se med delovanjem aplikacije ne zatemni (caffeinate -di, vezan na naš PID).

    `-w <pid>` poskrbi, da caffeinate sam konča, ko se aplikacija konča (tudi ob sesutju),
    ob običajnem izhodu pa ga ustavimo še sami."""
    if sys.platform != "darwin":
        return None
    import atexit
    import shutil
    import subprocess
    pot = shutil.which("caffeinate") or "/usr/bin/caffeinate"
    if not os.path.exists(pot):
        return None
    try:
        p = subprocess.Popen([pot, "-di", "-w", str(os.getpid())], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        logging.warning("caffeinate ni na voljo: %s", e)
        return None

    def pocisti():
        if p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=2)
            except Exception:  # noqa: BLE001
                p.kill()
    atexit.register(pocisti)
    logging.info("zaslon ostane prižgan (caffeinate pid %s)", p.pid)
    return p


def _ugasni(zanka):
    from .streznik import ugasni
    try:
        asyncio.run_coroutine_threadsafe(ugasni(), zanka).result(timeout=40)
    except Exception:  # noqa: BLE001
        logging.exception("ugašanje")


def _en_primerek():
    """Prepreči dva hkratna zagona (dve povezavi s trenažerjem)."""
    import fcntl
    mapa = Path.home() / ".elite-trainer"
    mapa.mkdir(parents=True, exist_ok=True)
    f = open(mapa / "aplikacija.lock", "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return None
    return f


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUNBUFFERED", "1")
    sys.exit(main())
