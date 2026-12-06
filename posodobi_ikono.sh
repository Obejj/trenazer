#!/bin/bash
# Posodobi ikono že nameščene aplikacije ~/Applications/Trenazer.app:
#   bash posodobi_ikono.sh   (run from the repo folder)
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ "$(uname)" != "Darwin" ]; then echo "To deluje samo na macOS."; exit 1; fi
APP="$HOME/Applications/Trenazer.app"

if pgrep -f "elite_trainer.gui" >/dev/null 2>&1; then
  echo "ℹ Trenažer je odprt – nova ikona bo v Docku vidna po ponovnem zagonu aplikacije."
fi

# 1) aplikacijo zgradi znova (vzame novo macos/ikona.png / Trenazer.icns)
bash "$DIR/naredi_aplikacijo.sh" >/dev/null
# 2) počisti predpomnilnik ikon
touch "$APP" "$APP/Contents/Info.plist"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$APP" >/dev/null 2>&1 || true
killall Dock >/dev/null 2>&1 || true
killall Finder >/dev/null 2>&1 || true
echo "✅ Ikona posodobljena: $APP"
echo "   Če je v Docku še stara, aplikacijo odstrani iz Docka in jo znova povleci vanj."
