#!/bin/bash
# Namestitev aplikacije za trenažer Elite Suito (macOS).
# Run in Terminal from the repo folder:   bash install.sh
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

echo "=== Namestitev: Elite Suito trenažer ==="

# 1) Poišči Python 3.12 ali novejši
PY=""
for c in python3.14 python3.13 python3.12 /opt/homebrew/bin/python3 /usr/local/bin/python3 \
         /Library/Frameworks/Python.framework/Versions/Current/bin/python3 python3; do
  if command -v "$c" >/dev/null 2>&1; then
    if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null; then
      PY="$(command -v "$c")"; break
    fi
  fi
done
if [ -z "$PY" ]; then
  echo ""
  echo "❌ Potreben je Python 3.12 ali novejši (na Macu je privzeto starejši)."
  echo "   Namesti ga na enega od načinov in nato znova zaženi: bash install.sh"
  echo "   a) s python.org: https://www.python.org/downloads/macos/  (macOS 64-bit universal2 installer)"
  echo "   b) s Homebrew:   brew install python@3.13"
  exit 1
fi
echo "✓ Python: $PY ($("$PY" --version))"

# 2) Virtualno okolje in knjižnice
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)'; then
  rm -rf .venv
  "$PY" -m venv .venv
fi
echo "Nameščam knjižnice (to traja minuto) ..."
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet -r requirements.txt
echo "✓ Knjižnice nameščene"

# 3) Nastavitve
if [ ! -f nastavitve.yaml ]; then
  cp nastavitve.primer.yaml nastavitve.yaml
  echo "✓ Created nastavitve.yaml (default FTP 200 W — edit to match your values)"
fi
mkdir -p voznje treningi

# 4) Ukaz 'trenazer'
cat > "$DIR/trenazer" <<SCRIPT
#!/bin/bash
export PYTHONPATH="$DIR\${PYTHONPATH:+:\$PYTHONPATH}"
exec "$DIR/.venv/bin/python" -m elite_trainer "\$@"
SCRIPT
chmod +x "$DIR/trenazer"
mkdir -p "$HOME/.local/bin"
ln -sf "$DIR/trenazer" "$HOME/.local/bin/trenazer"
if ! echo ":$PATH:" | grep -q ":$HOME/.local/bin:"; then
  for f in "$HOME/.zprofile" "$HOME/.bash_profile"; do
    if [ -f "$f" ] || [ "$f" = "$HOME/.zprofile" ]; then
      grep -q '.local/bin' "$f" 2>/dev/null || echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$f"
    fi
  done
  NOVO_OKNO=1
fi

# 5) Aplikacija Trenazer.app (samo macOS)
if [ "$(uname)" = "Darwin" ]; then
  bash "$DIR/naredi_aplikacijo.sh" || echo "⚠ Aplikacije ni bilo mogoče narediti – poskusi: bash naredi_aplikacijo.sh"
fi

# 6) Hiter preizkus
echo ""
"$DIR/trenazer" seznam
echo ""
echo "✅ Namestitev končana."
if [ -n "$NOVO_OKNO" ]; then
  echo "   Odpri NOVO okno Terminala (da bo ukaz 'trenazer' na voljo),"
  echo "   ali pa uporabi polno pot: $DIR/trenazer"
fi
echo ""
if [ "$(uname)" = "Darwin" ]; then
  echo "▶ Odpri aplikacijo »Trenažer« (v ~/Applications, Spotlight: ⌘+presledek »Trenažer«)."
  open "$HOME/Applications/Trenazer.app" 2>/dev/null || true
  echo ""
fi
echo "Ukazna vrstica (neobvezno):"
echo "  trenazer simuliraj cona-2-60min --pospesek 30   # trial run without a trainer"
echo "  trenazer skeniraj --shrani                       # find the Suito and HRM-Pro"
echo "  trenazer voznja cona-2-60min                     # first real ride"
