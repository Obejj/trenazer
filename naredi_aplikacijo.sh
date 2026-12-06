#!/bin/bash
# Naredi aplikacijo Trenazer.app (dvoklik v Finderju / Launchpadu), ki zažene grafični vmesnik.
# Zaženi enkrat po install.sh:   bash naredi_aplikacijo.sh
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ "$(uname)" != "Darwin" ]; then echo "To deluje samo na macOS."; exit 1; fi
if [ ! -x "$DIR/.venv/bin/python" ]; then echo "Najprej zaženi: bash install.sh"; exit 1; fi

CILJ="$HOME/Applications"
APP="$CILJ/Trenazer.app"
mkdir -p "$CILJ"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Trenažer</string>
  <key>CFBundleDisplayName</key><string>Trenažer</string>
  <key>CFBundleIdentifier</key><string>app.trenazer.Trenazer</string>
  <key>CFBundleVersion</key><string>2.0</string>
  <key>CFBundleShortVersionString</key><string>2.0</string>
  <key>CFBundleExecutable</key><string>Trenazer</string>
  <key>CFBundleIconFile</key><string>Trenazer</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.healthcare-fitness</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSBluetoothAlwaysUsageDescription</key>
  <string>Trenažer uporablja Bluetooth za povezavo s trenažerjem Elite Suito in merilcem srčnega utripa Garmin HRM-Pro.</string>
  <key>NSBluetoothPeripheralUsageDescription</key>
  <string>Trenažer uporablja Bluetooth za povezavo s trenažerjem Elite Suito in merilcem srčnega utripa Garmin HRM-Pro.</string>
</dict>
</plist>
PLIST

cat > "$APP/Contents/MacOS/Trenazer" <<SCRIPT
#!/bin/bash
# Zaganjalnik: uporabi Python iz $DIR/.venv
DIR="$DIR"
if [ ! -x "\$DIR/.venv/bin/python" ]; then
  osascript -e 'display alert "Trenažer" message "Ne najdem mape '"\$DIR"'. Če si jo premaknil, znova zaženi install.sh v novi mapi."'
  exit 1
fi
mkdir -p "\$HOME/Library/Logs"
export PYTHONPATH="\$DIR"
export ELITE_TRAINER_APP=1
cd "\$DIR"
exec "\$DIR/.venv/bin/python" -m elite_trainer.gui "\$@" >> "\$HOME/Library/Logs/Trenazer-zagon.log" 2>&1
SCRIPT
chmod +x "$APP/Contents/MacOS/Trenazer"

# Ikona (pripravljena .icns; če je na voljo iconutil, jo naredi iz PNG v vseh velikostih)
if command -v iconutil >/dev/null 2>&1 && command -v sips >/dev/null 2>&1 && [ -f "$DIR/macos/ikona.png" ]; then
  TMP="$(mktemp -d)/Trenazer.iconset"; mkdir -p "$TMP"
  for s in 16 32 128 256 512; do
    sips -z $s $s "$DIR/macos/ikona.png" --out "$TMP/icon_${s}x${s}.png" >/dev/null
    sips -z $((s*2)) $((s*2)) "$DIR/macos/ikona.png" --out "$TMP/icon_${s}x${s}@2x.png" >/dev/null
  done
  iconutil -c icns "$TMP" -o "$APP/Contents/Resources/Trenazer.icns" 2>/dev/null || cp "$DIR/macos/Trenazer.icns" "$APP/Contents/Resources/"
else
  cp "$DIR/macos/Trenazer.icns" "$APP/Contents/Resources/"
fi

# lokalni (ad-hoc) podpis, da macOS pravilno pokaže vprašanje za Bluetooth
codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || true
touch "$APP"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$APP" >/dev/null 2>&1 || true

echo "✅ Aplikacija je pripravljena: $APP"
echo "   Odpri jo z dvoklikom (Finder → Domov → Programi/Applications → Trenažer),"
echo "   ali prek Spotlighta (⌘ + presledek, vpiši »Trenažer«). Lahko jo povlečeš v Dock."
echo "   Ob prvi povezavi macOS vpraša za Bluetooth → Dovoli."
