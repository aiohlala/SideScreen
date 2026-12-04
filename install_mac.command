#!/usr/bin/env bash
set -euo pipefail

SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_BUNDLE="/Applications/SideScreen.app"
CONTENTS_DIR="$APP_BUNDLE/Contents"
MACOS_DIR="$CONTENTS_DIR/MacOS"
RES_DIR="$CONTENTS_DIR/Resources"
APP_RES_DIR="$RES_DIR/app"

SUPPORT_DIR="$HOME/Library/Application Support/SideScreen"
VENV_DIR="$SUPPORT_DIR/.venv"
DATA_DIR="$SUPPORT_DIR/data"

echo "============================================"
echo "  SideScreen macOS 應用程式安裝程式"
echo "============================================"
echo ""

# 1. Remove quarantine if downloaded from browser
xattr -dr com.apple.quarantine "$SRC_DIR" 2>/dev/null || true

# 2. Prepare Python 3.12 + Tk environment via uv (preferred) or python3
mkdir -p "$SUPPORT_DIR" "$DATA_DIR"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

if ! command -v uv >/dev/null 2>&1; then
  if [ ! -x "$VENV_DIR/bin/python" ]; then
    echo "正在安裝輕量 Python 環境管理工具 (uv)..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
  fi
fi

if [ ! -x "$VENV_DIR/bin/python" ]; then
  echo "正在建立 SideScreen 專屬 Python 執行環境..."
  if command -v uv >/dev/null 2>&1; then
    uv venv "$VENV_DIR" --python 3.12
  else
    python3 -m venv "$VENV_DIR"
  fi
fi

echo "正在安裝 / 更新相依套件..."
if command -v uv >/dev/null 2>&1; then
  uv pip install --python "$VENV_DIR/bin/python" -r "$SRC_DIR/requirements.txt"
else
  "$VENV_DIR/bin/pip" install --upgrade pip
  "$VENV_DIR/bin/pip" install -r "$SRC_DIR/requirements.txt"
fi

# 3. Build /Applications/SideScreen.app bundle
echo "正在安裝至 $APP_BUNDLE ..."
rm -rf "$APP_BUNDLE"
mkdir -p "$MACOS_DIR" "$RES_DIR" "$APP_RES_DIR/widgets" "$APP_RES_DIR/assets"

cp "$SRC_DIR"/*.py "$APP_RES_DIR/"
cp "$SRC_DIR/requirements.txt" "$APP_RES_DIR/"
cp "$SRC_DIR"/widgets/*.py "$APP_RES_DIR/widgets/"
cp -R "$SRC_DIR/assets/"* "$APP_RES_DIR/assets/"
cp "$SRC_DIR/assets/SideScreen.icns" "$RES_DIR/SideScreen.icns"

# If user already had local data/ in source folder and Application Support data is empty, migrate it
if [ -d "$SRC_DIR/data" ] && [ -z "$(ls -A "$DATA_DIR" 2>/dev/null)" ]; then
  echo "正在匯入既有設定與媒體資料..."
  cp -R "$SRC_DIR/data/"* "$DATA_DIR/" 2>/dev/null || true
  rm -f "$DATA_DIR/ffmpeg.exe"
fi

cat > "$CONTENTS_DIR/Info.plist" << 'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>SideScreen</string>
  <key>CFBundleDisplayName</key>
  <string>SideScreen</string>
  <key>CFBundleIdentifier</key>
  <string>com.ohlala.sidescreen</string>
  <key>CFBundleVersion</key>
  <string>1.0.0</string>
  <key>CFBundleShortVersionString</key>
  <string>1.0.0</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleExecutable</key>
  <string>SideScreen</string>
  <key>CFBundleIconFile</key>
  <string>SideScreen</string>
  <key>LSMinimumSystemVersion</key>
  <string>12.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
</dict>
</plist>
PLIST

cat > "$MACOS_DIR/SideScreen" << 'LAUNCHER'
#!/usr/bin/env bash
set -euo pipefail
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
APP_RES_DIR="$(cd "$(dirname "$0")/../Resources/app" && pwd)"
SUPPORT_DIR="$HOME/Library/Application Support/SideScreen"
VENV_PY="$SUPPORT_DIR/.venv/bin/python"
export SIDESCREEN_DATA_DIR="$SUPPORT_DIR/data"

cd "$APP_RES_DIR"
exec "$VENV_PY" "$APP_RES_DIR/app_gui.py" "$@"
LAUNCHER

chmod +x "$MACOS_DIR/SideScreen"
xattr -cr "$APP_BUNDLE" 2>/dev/null || true
touch "$APP_BUNDLE"

echo ""
echo "✓ SideScreen 已成功安裝到「應用程式」($APP_BUNDLE)！"
echo "  之後可隨時從 Launchpad、Spotlight (⌘+空白鍵) 或「應用程式」資料夾直接開啟。"
echo ""
open -a "$APP_BUNDLE"
