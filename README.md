# SideScreen — 0.96" USB 彩色副屏控制台 (Windows & macOS)

> 極簡日系果凍風介面 · 零原廠執行檔 · 純本機 Python 控制 · 僅寫入顯示記憶體 (GRAM)

官方網站與下載頁面：**https://aiohlala.github.io/SideScreen/**

## 硬體規格與安全設計

- **相容裝置**：0.96 吋 USB 彩色副屏（實體解析度 `160×80`、`RGB565` Big-Endian，USB VID/PID `1A86:FE0C` / WCH CH32x035 USB CDC）。
- **零原廠執行檔**：完全由本機 Python 透過標準序列埠通訊控制，無需安裝任何來源不明的原廠驅動或軟體。
- **不寫入 SPI Flash**：所有畫面皆於電腦端即時繪製後寫入螢幕揮發性顯示記憶體（GRAM），拔除即恢復出廠狀態，安全無負擔。
- **支援硬體右側觸控感應（ADC CH9）**：
  - 輕觸：切換下一頁（鬧鐘響鈴時為關閉提醒）
  - 雙擊：切換上一頁
  - 長按 (>0.65s)：循環旋轉畫面方向（`180° / 90° / 0° / 270°`，直立自動切換 `80×160` 版面）

## 六大顯示模式

1. **性能監控屏**：即時顯示 CPU、記憶體、硬碟使用率、電池電量或即時網速。
2. **動態氛圍屏**：內建 7 種療癒特效（櫻花微風、治癒海浪、果凍極光、暖冬壁爐、暖光小夜燈、助眠呼吸燈、靜謐星空燈），支援自訂匯入 GIF / MP4 / MOV / WebM 影片與勾選輪播。
3. **電子相簿**：支援靜態相片、GIF 動圖與影片混搭，保留原始長寬比，可即時切換「滿版裁切」或「原比例置中」。
4. **桌面時鐘**：4 種主題風格（賽博龐克、傳統指針、日系果凍、極簡白字）。
5. **股票 / 加密貨幣**：支援台股 (`.TW`)、日股 (`.T`)、美股與加密貨幣 (`BTC-USD` / `*USDT`)，支援大字價格與即時 K 線圖、8 種時間週期及紅漲綠跌切換。
6. **自訂通知看板 & 定時鬧鐘**：支援中英文備忘公告與高對比閃爍提醒鬧鐘。

## 快速啟動

### Windows
- 直接下載免安裝版 `SideScreen_Portable.zip` 解壓執行 `SideScreen.exe`，或使用 Python 執行：
```bash
pip install -r requirements.txt
python app_gui.py
```

### macOS (Apple Silicon / Intel)
- **安裝至「應用程式」（推薦）**：對 `install_mac.command` 按右鍵 →「打開」（或在終端機執行 `./install_mac.command`），會自動建立環境並安裝 **`/Applications/SideScreen.app`**，之後即可從 Launchpad、Spotlight 或「應用程式」直接開啟。
- **直接免安裝執行**：雙擊或執行 `./start_mac.command`。
### Android (Type-C OTG 輕量省電版)
- 直接從官網下載 **`SideScreen_Android.apk`**（僅約 **173 KB**，無第三方肥大套件，免 ffmpeg）。
- 透過 Type-C OTG 轉接頭接上 0.96 吋 USB 副屏後，開啟 App 授權 USB 存取即自動連線。
- 內建純 Kotlin `UsbManager` 驅動、前景省電服務與原生 **GIF / APNG / 相片** 解碼，完整支援六大模式與硬體觸控。
- 原始碼位於 `android/` 目錄，可使用 `./gradlew assembleRelease` 自行編譯。
