#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/swift/BrewDesk"
OUT="$ROOT/swift/Brew Desk.app"
rm -rf "$OUT"
mkdir -p "$OUT/Contents/MacOS" "$OUT/Contents/Resources"
cp "$SRC/brewdesk" "$OUT/Contents/MacOS/BrewDesk"
cp "$SRC/index.html" "$OUT/Contents/Resources/index.html"
cp "$ROOT/swift/AppIcon.icns" "$OUT/Contents/Resources/AppIcon.icns"
cat > "$OUT/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Brew Desk</string>
  <key>CFBundleDisplayName</key><string>Brew Desk</string>
  <key>CFBundleIdentifier</key><string>local.brewdesk.swift</string>
  <key>CFBundleExecutable</key><string>BrewDesk</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>2.0</string>
  <key>CFBundleVersion</key><string>2</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>CFBundleIconFile</key><string>AppIcon.icns</string>
  <key>LSUIElement</key><false/>
</dict>
</plist>
PLIST
codesign --force --sign - "$OUT" >/dev/null 2>&1 || true
echo "$OUT"
du -sh "$OUT"
