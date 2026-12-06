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
            webview.create_window("Trenažer", url, width=1280, height=860, min_size=(1000, 700),
                                  background_color="#111418")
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
