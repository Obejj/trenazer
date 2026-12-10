# Trenažer

An indoor cycling app for **FTMS** smart trainers such as the **Elite Suito**. It runs as a local Python application with a web-based graphical interface (and a command-line interface). It was built with [Grok Bot](https://grok.com).

The user interface is in **Slovenian**. This README is in English.

## Features

- **ERG control** over Bluetooth FTMS (target power, start/stop, resistance / slope simulation)
- **Heart-rate strap** support (for example a Garmin HRM-Pro)
- **Workout builder** and a built-in **library** (zone 2, tempo, sweet spot, threshold, VO2max, recovery, plus sample workouts you can edit)
- **FTP tests**: ramp, 20-minute, and 2×8-minute, with FTP calculated from the test blocks
- **Zwift-style live graph** of power, cadence and heart rate (toggle each series), with MAX/AVG cards
- **Training-zone colours** on power (C1–C6)
- Target highlighting: power turns green or red at ±10 W from target, cadence at ±5 rpm
- **Speed and distance from power physics** (rider + bike mass, rolling resistance, air drag, and slope)
- **Calories** (from work, optionally refined with age, sex and heart rate)
- **Local .fit export** — rides are saved on disk only (a `.fit` file plus a small JSON summary)
- **Simulation mode** so you can try workouts without a trainer
- **Finish screen**: when a workout ends (or you press Konec) the app asks **Zaključi** (save) or **Nadaljuj** (keep recording / continue as free ride)
- **Beep** every second for the last 5 s of each interval (played by the app, toggle on the ride screen)
- **Floating mini window** (macOS app only): power, cadence and interval countdown, always on top, draggable, position remembered
- Offset buttons (±5 W) during a workout, auto-start after a few seconds of pedalling, and a keep-awake helper on macOS

## Requirements

- **macOS** 11 or newer (the graphical app and Bluetooth were developed and tested here)
- **Python 3.12 or newer**
- A Bluetooth-capable Mac
- An FTMS smart trainer (tested on **Elite Suito** only)
- Optional: a Bluetooth heart-rate strap

Linux or Windows may work for the CLI and simulation, but they are not the supported setup.

## Install and run on macOS

1. Install Python 3.12+ from [python.org](https://www.python.org/downloads/macos/) or with Homebrew: `brew install python@3.13`.

2. Open Terminal in this folder and run:

   ```bash
   bash install.sh
   ```

   This creates a virtual environment, installs dependencies, copies `nastavitve.primer.yaml` to `nastavitve.yaml` if needed, and on macOS builds `~/Applications/Trenazer.app`.

3. Open **Trenažer** from `~/Applications` or Spotlight. On first connect, macOS will ask for Bluetooth permission — allow it.

4. In **Nastavitve**, set your FTP, rider weight and bike mass. Defaults in the example file are generic (FTP 200 W, rider 70 kg, bike 8 kg).

5. In **Naprave**, scan and connect the trainer (spin the pedals so the Suito wakes) and, if you use one, the heart-rate strap. Close other apps that may already hold the Bluetooth connection (Zwift, MyWhoosh, My E-Training).

6. Pick a workout (or **Prosta vožnja**) and start riding. When you finish, the app writes a `.fit` file under `voznje/`.

You can also use the command line (after install, `trenazer` is linked into `~/.local/bin`):

```bash
trenazer seznam                         # list workouts
trenazer pokazi cona-2-60min            # show a workout profile
trenazer simuliraj cona-2-60min --pospesek 30   # trial run without a trainer
trenazer voznja cona-2-60min            # ride with the trainer
trenazer voznja prosto                  # free ride
trenazer voznje                         # list saved rides
trenazer aplikacija                     # open the graphical app
```

To rebuild the `.app` wrapper later: `bash naredi_aplikacijo.sh`.

## Tests

From the repo folder, with the virtual environment created by `install.sh`:

```bash
.venv/bin/python -m unittest discover -s tests -v
```

Or, in a fresh environment:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
```

## Project structure

```
trenazer-public/
  elite_trainer/          # application package
    ble.py                # Bluetooth FTMS + heart-rate
    voznja.py             # ride engine
    workouts.py           # workout format, zones, metrics
    knjiznica.py          # built-in workout library + FTP tests
    fizika.py             # speed from power
    ftp_test.py           # FTP result calculation
    fitzapis.py           # write and validate .fit files
    shranjevanje.py       # save a ride (.fit + JSON summary)
    kalorije.py           # calorie estimate
    sim.py                # simulated trainer / strap
    config.py             # settings and paths
    cli.py                # command-line interface
    gui/                  # local web GUI (aiohttp + static files)
  treningi/               # sample / user workouts (.yaml)
  voznje/                 # saved rides (.fit), created as you ride
  nastavitve.primer.yaml  # generic default settings
  tests/
  macos/                  # app icon
  install.sh              # macOS install
  naredi_aplikacijo.sh    # build Trenazer.app
  requirements.txt
```

On first launch the installer copies `nastavitve.primer.yaml` to `nastavitve.yaml` (ignored by git). Edit that file, or use the Settings screen, for your own FTP and weight. Device addresses are stored there after you connect.

Workout files can use percent of FTP or watts, ramps, repeats, free-ride slope, and a compact one-line form such as:

```text
ramp 10m 50%-75%; 3x(10m 90% @90; 5m 55%); ramp 5m 65%-45%
```

`@90` at the end of a step is a cadence cue (rpm).

## Limitations

- Tested on an **Elite Suito** only. Other FTMS trainers may work but are unverified.
- The graphical interface is in Slovenian.
- Rides are saved locally as `.fit` files. This public version does not upload to online training services.
- The physical floor of a trainer (the lowest power it can hold at a given gear) is a property of the device, not of this app.

## License

MIT — see [LICENSE](LICENSE). Copyright (c) 2026 the Trenazer contributors.
