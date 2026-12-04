package com.ohlala.sidescreen

import android.app.Activity
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.ServiceConnection
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.os.Build
import android.os.Bundle
import android.os.IBinder
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast
import com.ohlala.sidescreen.media.AnimatedMediaDecoder
import com.ohlala.sidescreen.service.AlarmItem
import com.ohlala.sidescreen.service.ServiceSnapshot
import com.ohlala.sidescreen.service.SideScreenService
import com.ohlala.sidescreen.widgets.MarketWidget
import java.util.UUID

/**
 * SideScreen Android — Japanese Minimalist Jelly UI Controller (Zero heavy dependencies, sub-1MB APK).
 */
class MainActivity : Activity() {

    companion object {
        private const val ACTION_USB_PERMISSION = "com.ohlala.sidescreen.USB_PERMISSION"
        private const val REQ_IMPORT_AMBIENT = 201
        private const val REQ_IMPORT_ALBUM = 202

        private val COL_BG = Color.parseColor("#F3F6FD")
        private val COL_CARD = Color.WHITE
        private val COL_BORDER = Color.parseColor("#E1E8F5")
        private val COL_SOFT = Color.parseColor("#F7F9FE")
        private val COL_TEXT = Color.parseColor("#2D3748")
        private val COL_MUTED = Color.parseColor("#718096")
        private val COL_MINT = Color.parseColor("#42C6A0")
        private val COL_SAKURA = Color.parseColor("#FF7E9D")
        private val COL_SKY = Color.parseColor("#56B4FF")
        private val COL_LAVENDER = Color.parseColor("#8B7CFF")
        private val COL_PEACH = Color.parseColor("#FF9B66")
        private val COL_AMBER = Color.parseColor("#F5A623")
        private val COL_NEUTRAL = Color.parseColor("#EDF2FA")
        private val COL_DANGER = Color.parseColor("#FF6B7D")
    }

    private var service: SideScreenService? = null
    private var bound = false

    private lateinit var bezelView: BezelPreviewView
    private lateinit var statusLabel: TextView
    private lateinit var alarmBanner: LinearLayout
    private lateinit var alarmBannerText: TextView
    private lateinit var tabHost: FrameLayout

    private val tabButtons = mutableMapOf<String, Button>()
    private val modeButtons = mutableMapOf<String, Button>()
    private val rotButtons = mutableMapOf<Int, Button>()
    private val clockButtons = mutableMapOf<String, Button>()
    private val tfButtons = mutableMapOf<String, Button>()

    private var activeTab = "overview"
    private var ambientListContainer: LinearLayout? = null
    private var albumListContainer: LinearLayout? = null
    private var watchListContainer: LinearLayout? = null
    private var alarmListContainer: LinearLayout? = null

    private val usbReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            when (intent?.action) {
                ACTION_USB_PERMISSION -> {
                    val granted = intent.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false)
                    if (granted) {
                        service?.requestReconnect()
                    } else {
                        toast("未取得 USB 裝置權限")
                    }
                }
                UsbManager.ACTION_USB_DEVICE_ATTACHED -> {
                    requestUsbPermissionAndConnect()
                }
                UsbManager.ACTION_USB_DEVICE_DETACHED -> {
                    service?.driver?.disconnect()
                }
            }
        }
    }

    private val conn = object : ServiceConnection {
        override fun onServiceConnected(name: ComponentName?, binder: IBinder?) {
            val s = (binder as SideScreenService.LocalBinder).getService()
            service = s
            bound = true
            s.setUiListener { snap -> runOnUiThread { applySnapshot(snap) } }
            rebuildActiveTab()
            requestUsbPermissionAndConnect(silentIfMissing = true)
        }
        override fun onServiceDisconnected(name: ComponentName?) {
            service = null
            bound = false
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        if (Build.VERSION.SDK_INT >= 33) {
            requestPermissions(arrayOf(android.Manifest.permission.POST_NOTIFICATIONS), 100)
        }

        val filter = IntentFilter().apply {
            addAction(ACTION_USB_PERMISSION)
            addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED)
            addAction(UsbManager.ACTION_USB_DEVICE_DETACHED)
        }
        if (Build.VERSION.SDK_INT >= 33) {
            registerReceiver(usbReceiver, filter, RECEIVER_EXPORTED)
        } else {
            @Suppress("DEPRECATION")
            registerReceiver(usbReceiver, filter)
        }

        setContentView(buildRootLayout())

        val svcIntent = Intent(this, SideScreenService::class.java)
        try {
            startForegroundService(svcIntent)
        } catch (_: Exception) {
            try { startService(svcIntent) } catch (_: Exception) {}
        }
        bindService(svcIntent, conn, Context.BIND_AUTO_CREATE)
    }

    override fun onResume() {
        super.onResume()
        service?.setUiListener { snap -> runOnUiThread { applySnapshot(snap) } }
    }

    override fun onPause() {
        service?.setUiListener(null) // Pause preview bitmap copies when UI is hidden to save battery!
        super.onPause()
    }

    override fun onDestroy() {
        try { unregisterReceiver(usbReceiver) } catch (_: Exception) {}
        if (bound) {
            service?.setUiListener(null)
            unbindService(conn)
            bound = false
        }
        super.onDestroy()
    }

    override fun onNewIntent(intent: Intent?) {
        super.onNewIntent(intent)
        if (intent?.action == UsbManager.ACTION_USB_DEVICE_ATTACHED) {
            requestUsbPermissionAndConnect()
        }
    }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    private fun roundedBg(fill: Int, radiusDp: Int, strokeColor: Int = Color.TRANSPARENT, strokeDp: Int = 0): GradientDrawable {
        return GradientDrawable().apply {
            setColor(fill)
            cornerRadius = dp(radiusDp).toFloat()
            if (strokeDp > 0) setStroke(dp(strokeDp), strokeColor)
        }
    }

    private fun makeCard(title: String, accent: Int): Pair<LinearLayout, LinearLayout> {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedBg(COL_CARD, 16, COL_BORDER, 1)
            setPadding(dp(14), dp(12), dp(14), dp(12))
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(12) }
        }
        if (title.isNotEmpty()) {
            val hdr = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    bottomMargin = dp(8)
                }
            }
            val dot = View(this).apply {
                background = roundedBg(accent, 99)
                layoutParams = LinearLayout.LayoutParams(dp(9), dp(9)).apply { rightMargin = dp(7) }
            }
            val lbl = TextView(this).apply {
                text = title
                setTextColor(COL_TEXT)
                textSize = 14f
                typeface = Typeface.DEFAULT_BOLD
            }
            hdr.addView(dot)
            hdr.addView(lbl)
            card.addView(hdr)
        }
        return card to card
    }

    private fun makeJellyButton(
        text: String,
        bgCol: Int,
        textCol: Int = Color.WHITE,
        onClick: () -> Unit
    ): Button {
        return Button(this).apply {
            this.text = text
            isAllCaps = false
            setTextColor(textCol)
            textSize = 13f
            typeface = Typeface.DEFAULT_BOLD
            background = roundedBg(bgCol, 14)
            stateListAnimator = null
            setPadding(dp(12), dp(8), dp(12), dp(8))
            minHeight = dp(38)
            minimumHeight = dp(38)
            setOnClickListener { onClick() }
        }
    }

    private fun makeInput(hint: String, initial: String = "", numeric: Boolean = false): EditText {
        return EditText(this).apply {
            this.hint = hint
            setText(initial)
            setTextColor(COL_TEXT)
            setHintTextColor(COL_MUTED)
            textSize = 13f
            background = roundedBg(COL_SOFT, 10, COL_BORDER, 1)
            setPadding(dp(10), dp(8), dp(10), dp(8))
            if (numeric) inputType = InputType.TYPE_CLASS_NUMBER
        }
    }

    private fun buildRootLayout(): View {
        val outer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(COL_BG)
            layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        }

        // Top Header
        val hdr = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), dp(14), dp(16), dp(8))
        }
        val titleCol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        }
        titleCol.addView(TextView(this).apply {
            text = "SideScreen"
            setTextColor(COL_TEXT)
            textSize = 20f
            typeface = Typeface.DEFAULT_BOLD
        })
        titleCol.addView(TextView(this).apply {
            text = "0.96\" USB-C 彩色副屏 · 輕量省電版"
            setTextColor(COL_MUTED)
            textSize = 11.5f
        })
        hdr.addView(titleCol)

        hdr.addView(makeJellyButton("連線 USB", COL_MINT) {
            requestUsbPermissionAndConnect()
        }.apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(36)).apply { rightMargin = dp(6) }
        })
        hdr.addView(makeJellyButton("結束", COL_SAKURA) {
            service?.stopAndExit()
            finish()
        }.apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(36))
        })
        outer.addView(hdr)

        // Alarm ringing banner
        alarmBanner = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = roundedBg(Color.parseColor("#FFEBF0"), 12, COL_DANGER, 1)
            setPadding(dp(12), dp(8), dp(12), dp(8))
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                setMargins(dp(16), 0, dp(16), dp(8))
            }
        }
        alarmBannerText = TextView(this).apply {
            setTextColor(COL_DANGER)
            textSize = 13f
            typeface = Typeface.DEFAULT_BOLD
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        }
        alarmBanner.addView(alarmBannerText)
        alarmBanner.addView(makeJellyButton("關閉提醒", COL_DANGER) {
            service?.alarmController?.dismiss()
            service?.triggerForceRefresh()
        })
        outer.addView(alarmBanner)

        // Scrollable main content
        val scroll = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f)
            isFillViewport = true
        }
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(4), dp(16), dp(24))
        }

        // Live 0.96" Dongle Preview Card
        val (prevCard, _) = makeCard("即時畫面預覽", COL_MINT)
        bezelView = BezelPreviewView(this).apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(136))
            setOnClickListener { service?.cycleMode(1) }
        }
        prevCard.addView(bezelView)
        statusLabel = TextView(this).apply {
            text = "等待 USB-C 裝置連線..."
            setTextColor(COL_SKY)
            textSize = 12f
            typeface = Typeface.DEFAULT_BOLD
            setPadding(0, dp(8), 0, dp(2))
        }
        prevCard.addView(statusLabel)
        prevCard.addView(TextView(this).apply {
            text = "硬體觸控：輕觸切頁 · 雙擊上頁 · 長按旋轉（點擊預覽圖亦可切頁）"
            setTextColor(COL_MUTED)
            textSize = 11f
        })
        content.addView(prevCard)

        // Horizontal Jelly Tab Bar
        val tabScroll = HorizontalScrollView(this).apply {
            isHorizontalScrollBarEnabled = false
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = dp(12)
            }
        }
        val tabRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        val tabs = listOf(
            Triple("overview", "總覽模式", COL_MINT),
            Triple("ambient", "動態氛圍", COL_SAKURA),
            Triple("album", "電子相簿", COL_PEACH),
            Triple("market", "股票/加密", COL_LAVENDER),
            Triple("alarm", "鬧鐘提醒", COL_AMBER)
        )
        for ((key, label, col) in tabs) {
            val btn = makeJellyButton(label, if (key == activeTab) col else COL_CARD, if (key == activeTab) Color.WHITE else COL_TEXT) {
                activeTab = key
                updateTabStyles(tabs)
                rebuildActiveTab()
            }.apply {
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(38)).apply { rightMargin = dp(8) }
            }
            tabButtons[key] = btn
            tabRow.addView(btn)
        }
        tabScroll.addView(tabRow)
        content.addView(tabScroll)

        tabHost = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
        }
        content.addView(tabHost)

        scroll.addView(content)
        outer.addView(scroll)
        return outer
    }

    private fun updateTabStyles(tabs: List<Triple<String, String, Int>>) {
        for ((key, _, col) in tabs) {
            val b = tabButtons[key] ?: continue
            val sel = key == activeTab
            b.background = roundedBg(if (sel) col else COL_CARD, 14, if (sel) Color.TRANSPARENT else COL_BORDER, if (sel) 0 else 1)
            b.setTextColor(if (sel) Color.WHITE else COL_TEXT)
        }
    }

    private fun rebuildActiveTab() {
        tabHost.removeAllViews()
        val s = service ?: return
        val page = when (activeTab) {
            "ambient" -> buildAmbientTab(s)
            "album" -> buildAlbumTab(s)
            "market" -> buildMarketTab(s)
            "alarm" -> buildAlarmTab(s)
            else -> buildOverviewTab(s)
        }
        tabHost.addView(page)
    }

    private fun buildOverviewTab(s: SideScreenService): View {
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }

        // 6-Mode Grid Card
        val (modeCard, _) = makeCard("一鍵切換顯示模式", COL_MINT)
        modeButtons.clear()
        val modes = listOf(
            Triple("system", "性能監控屏\n電量/內存/網速", COL_MINT),
            Triple("ambient", "動態氛圍屏\n特效/GIF/APNG", COL_SAKURA),
            Triple("album", "電子相簿\n相片/動圖輪播", COL_PEACH),
            Triple("clock", "桌面時鐘\n大字時鐘/日期", COL_SKY),
            Triple("market", "股票/加密\n台/日/美/幣K線", COL_LAVENDER),
            Triple("notice", "自訂看板\n文字備忘公告", COL_AMBER)
        )
        for (rowIdx in 0 until 3) {
            val r = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    bottomMargin = dp(8)
                }
            }
            for (cIdx in 0 until 2) {
                val (key, label, accent) = modes[rowIdx * 2 + cIdx]
                val sel = s.activeMode == key
                val btn = makeJellyButton(label, if (sel) accent else COL_NEUTRAL, if (sel) Color.WHITE else COL_TEXT) {
                    s.setMode(key)
                    updateModeAndRotStyles()
                }.apply {
                    textSize = 12f
                    layoutParams = LinearLayout.LayoutParams(0, dp(54), 1f).apply {
                        if (cIdx == 0) rightMargin = dp(8)
                    }
                }
                modeButtons[key] = btn
                r.addView(btn)
            }
            modeCard.addView(r)
        }
        col.addView(modeCard)

        // Rotation Card
        val (rotCard, _) = makeCard("畫面方向旋轉 (橫放 / 直立)", COL_SKY)
        rotButtons.clear()
        val rots = listOf(180 to "180° 左側", 0 to "0° 右側", 90 to "90° 直立", 270 to "270° 直立")
        val rotRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        for ((idx, pair) in rots.withIndex()) {
            val (deg, label) = pair
            val sel = s.driver.rotateDeg == deg
            val btn = makeJellyButton(label, if (sel) COL_SKY else COL_NEUTRAL, if (sel) Color.WHITE else COL_TEXT) {
                s.setRotation(deg)
                updateModeAndRotStyles()
            }.apply {
                textSize = 11.5f
                layoutParams = LinearLayout.LayoutParams(0, dp(38), 1f).apply {
                    if (idx < 3) rightMargin = dp(6)
                }
            }
            rotButtons[deg] = btn
            rotRow.addView(btn)
        }
        rotCard.addView(rotRow)
        col.addView(rotCard)

        // Clock Theme Card
        val (clkCard, _) = makeCard("桌面時鐘風格", COL_LAVENDER)
        clockButtons.clear()
        val clkThemes = listOf("cyberpunk" to "賽博龐克", "analog" to "傳統指針", "jelly" to "日系果凍", "minimal" to "極簡白字")
        val clkRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        for ((idx, pair) in clkThemes.withIndex()) {
            val (key, label) = pair
            val sel = s.clockWidget.theme == key
            val btn = makeJellyButton(label, if (sel) COL_LAVENDER else COL_NEUTRAL, if (sel) Color.WHITE else COL_TEXT) {
                s.clockWidget.theme = key
                s.prefs.clockTheme = key
                s.setMode("clock")
                rebuildActiveTab()
            }.apply {
                textSize = 11.5f
                layoutParams = LinearLayout.LayoutParams(0, dp(38), 1f).apply {
                    if (idx < 3) rightMargin = dp(6)
                }
            }
            clockButtons[key] = btn
            clkRow.addView(btn)
        }
        clkCard.addView(clkRow)
        col.addView(clkCard)

        // Notice Board Card
        val (noticeCard, _) = makeCard("自訂文字 / 備忘看板", COL_AMBER)
        val hdrInput = makeInput("標題（例如 NOTICE）", s.noticeWidget.header)
        val msgInput = makeInput("輸入顯示於副屏的文字...", s.noticeWidget.message).apply {
            minLines = 2
            gravity = Gravity.TOP or Gravity.START
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = dp(8); bottomMargin = dp(8)
            }
        }
        noticeCard.addView(hdrInput)
        noticeCard.addView(msgInput)
        noticeCard.addView(makeJellyButton("推送至副屏看板", COL_AMBER) {
            s.noticeWidget.header = hdrInput.text.toString()
            s.noticeWidget.message = msgInput.text.toString()
            s.prefs.noticeHeader = s.noticeWidget.header
            s.prefs.noticeMessage = s.noticeWidget.message
            s.setMode("notice")
            toast("已更新通知看板")
        })
        col.addView(noticeCard)

        // Options Card (Auto rotate / Touch / Low power)
        val (optCard, _) = makeCard("輪播與省電設定", COL_LAVENDER)
        optCard.addView(makeSwitchRow("模式自動輪播 (${s.prefs.rotateIntervalSec}秒)", s.prefs.autoRotate) {
            s.prefs.autoRotate = it
        })
        optCard.addView(makeSwitchRow("啟用硬體右側觸控切頁", s.prefs.touchEnabled) {
            s.prefs.touchEnabled = it
        })
        optCard.addView(makeSwitchRow("極致低耗能省電模式", s.prefs.lowPowerMode) {
            s.prefs.lowPowerMode = it
        })
        col.addView(optCard)

        return col
    }

    private fun buildAmbientTab(s: SideScreenService): View {
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val (card, _) = makeCard("動態氛圍（7 款內建 + 自訂 GIF / APNG）", COL_SAKURA)

        val btnRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = dp(8)
            }
        }
        btnRow.addView(makeJellyButton("+ 匯入 GIF / APNG", COL_SAKURA) {
            openMediaPicker(REQ_IMPORT_AMBIENT, allowMultiple = false)
        }.apply {
            layoutParams = LinearLayout.LayoutParams(0, dp(40), 1.4f).apply { rightMargin = dp(8) }
        })
        btnRow.addView(makeJellyButton("全選輪播", COL_NEUTRAL, COL_TEXT) {
            s.ambientWidget.selectAll(true)
            s.prefs.ambientSelected = s.ambientWidget.getSelected().toMutableSet()
            refreshAmbientList(s)
        }.apply {
            layoutParams = LinearLayout.LayoutParams(0, dp(40), 1f)
        })
        card.addView(btnRow)

        card.addView(TextView(this).apply {
            text = "輕量省電版免除影片轉檔套件，直接匯入 GIF 或 APNG 動圖即可流暢播放。"
            setTextColor(COL_MUTED)
            textSize = 11.5f
            setPadding(0, 0, 0, dp(8))
        })

        card.addView(makeSwitchRow("自動輪播已勾選項目 (${s.prefs.ambientIntervalSec}秒)", s.ambientWidget.autoPlay) {
            s.ambientWidget.autoPlay = it
            s.prefs.ambientAutoPlay = it
        })
        card.addView(makeSwitchRow("滿版裁切顯示 (關閉則原比例置中)", s.ambientWidget.fitMode == "cover") {
            val mode = if (it) "cover" else "contain"
            s.ambientWidget.updateFitMode(mode)
            s.prefs.ambientFit = mode
            s.triggerForceRefresh()
        })

        ambientListContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, dp(8), 0, 0)
        }
        card.addView(ambientListContainer)
        refreshAmbientList(s)
        col.addView(card)
        return col
    }

    private fun refreshAmbientList(s: SideScreenService) {
        val box = ambientListContainer ?: return
        box.removeAllViews()
        for ((key, label) in s.ambientWidget.listAllSources()) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = roundedBg(if (s.ambientWidget.source == key) Color.parseColor("#FFEBF0") else COL_SOFT, 10)
                setPadding(dp(10), dp(8), dp(10), dp(8))
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    bottomMargin = dp(6)
                }
            }
            val chk = if (s.ambientWidget.isSelected(key)) "[✓] " else "[  ] "
            val tv = TextView(this).apply {
                text = chk + label
                setTextColor(COL_TEXT)
                textSize = 13f
                layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
                setOnClickListener {
                    s.ambientWidget.setCurrentSource(key)
                    s.prefs.ambientSource = key
                    s.setMode("ambient")
                    refreshAmbientList(s)
                }
            }
            row.addView(tv)
            row.addView(makeJellyButton("勾選", COL_SKY) {
                s.ambientWidget.toggleSelected(key)
                s.prefs.ambientSelected = s.ambientWidget.getSelected().toMutableSet()
                refreshAmbientList(s)
            }.apply {
                textSize = 11f
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(32)).apply { rightMargin = dp(4) }
            })
            if (key !in com.ohlala.sidescreen.widgets.AmbientWidget.BUILTIN_KEYS) {
                row.addView(makeJellyButton("刪", COL_DANGER) {
                    s.ambientWidget.deleteMedia(key)
                    s.prefs.ambientSelected = s.ambientWidget.getSelected().toMutableSet()
                    refreshAmbientList(s)
                }.apply {
                    textSize = 11f
                    layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(32))
                })
            }
            box.addView(row)
        }
    }

    private fun buildAlbumTab(s: SideScreenService): View {
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val (card, _) = makeCard("電子相簿（支援相片 / GIF / APNG）", COL_PEACH)

        val btnRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = dp(8)
            }
        }
        btnRow.addView(makeJellyButton("+ 新增相片 / GIF / APNG", COL_PEACH) {
            openMediaPicker(REQ_IMPORT_ALBUM, allowMultiple = true)
        }.apply {
            layoutParams = LinearLayout.LayoutParams(0, dp(40), 1.5f).apply { rightMargin = dp(8) }
        })
        btnRow.addView(makeJellyButton("全選", COL_NEUTRAL, COL_TEXT) {
            s.albumWidget.selectAll(true)
            s.prefs.albumSelected = s.albumWidget.getSelected().toMutableSet()
            refreshAlbumList(s)
        }.apply {
            layoutParams = LinearLayout.LayoutParams(0, dp(40), 0.9f)
        })
        card.addView(btnRow)

        card.addView(makeSwitchRow("自動輪播已勾選 (${s.prefs.albumIntervalSec}秒)", s.albumWidget.autoPlay) {
            s.albumWidget.autoPlay = it
            s.prefs.albumAutoPlay = it
        })
        card.addView(makeSwitchRow("滿版裁切顯示", s.albumWidget.fitMode == "cover") {
            val mode = if (it) "cover" else "contain"
            s.albumWidget.updateFitMode(mode)
            s.prefs.albumFit = mode
            s.triggerForceRefresh()
        })

        albumListContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, dp(8), 0, 0)
        }
        card.addView(albumListContainer)
        refreshAlbumList(s)
        col.addView(card)
        return col
    }

    private fun refreshAlbumList(s: SideScreenService) {
        val box = albumListContainer ?: return
        box.removeAllViews()
        val list = s.albumWidget.listPhotos()
        if (list.isEmpty()) {
            box.addView(TextView(this).apply {
                text = "目前尚無相片，請點擊上方按鈕匯入圖片、GIF 或 APNG。"
                setTextColor(COL_MUTED)
                textSize = 12.5f
                setPadding(dp(4), dp(8), dp(4), dp(8))
            })
            return
        }
        for (f in list) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = roundedBg(COL_SOFT, 10)
                setPadding(dp(10), dp(8), dp(10), dp(8))
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    bottomMargin = dp(6)
                }
            }
            val chk = if (s.albumWidget.isSelected(f.name)) "[✓] " else "[  ] "
            row.addView(TextView(this).apply {
                text = chk + f.name
                setTextColor(COL_TEXT)
                textSize = 13f
                layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
                setOnClickListener {
                    s.albumWidget.selectFile(f.name)
                    s.setMode("album")
                }
            })
            row.addView(makeJellyButton("勾選", COL_SKY) {
                s.albumWidget.toggleSelected(f.name)
                s.prefs.albumSelected = s.albumWidget.getSelected().toMutableSet()
                refreshAlbumList(s)
            }.apply {
                textSize = 11f
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(32)).apply { rightMargin = dp(4) }
            })
            row.addView(makeJellyButton("刪", COL_DANGER) {
                s.albumWidget.deletePhoto(f.name)
                s.prefs.albumSelected = s.albumWidget.getSelected().toMutableSet()
                refreshAlbumList(s)
            }.apply {
                textSize = 11f
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(32))
            })
            box.addView(row)
        }
    }

    private fun buildMarketTab(s: SideScreenService): View {
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val (card, _) = makeCard("股票 / 加密貨幣即時 K 線", COL_LAVENDER)

        val addRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = dp(10)
            }
        }
        val symInput = makeInput("例：0050、8136、NVDA、BTCUSDT").apply {
            layoutParams = LinearLayout.LayoutParams(0, dp(42), 1f).apply { rightMargin = dp(8) }
        }
        addRow.addView(symInput)
        addRow.addView(makeJellyButton("新增", COL_LAVENDER) {
            val raw = symInput.text.toString().trim()
            if (raw.isEmpty()) return@makeJellyButton
            val item = MarketWidget.resolveQuickSymbol(raw)
            val wl = s.marketWidget.getWatchlist().toMutableList()
            if (wl.none { it.symbol.equals(item.symbol, ignoreCase = true) }) {
                wl.add(item)
                s.marketWidget.setWatchlist(wl)
                s.prefs.saveWatchlist(wl)
                s.marketWidget.selectIndex(wl.lastIndex)
                s.setMode("market")
                symInput.setText("")
                refreshWatchlist(s)
                toast("已新增 ${item.symbol}")
            }
        })
        card.addView(addRow)

        card.addView(makeSwitchRow("紅漲綠跌（台日股配色）", s.marketWidget.twColors) {
            s.marketWidget.twColors = it; s.prefs.twColors = it; s.triggerForceRefresh()
        })
        card.addView(makeSwitchRow("顯示 K 線蠟燭圖", s.marketWidget.showChart) {
            s.marketWidget.showChart = it; s.prefs.marketShowChart = it; s.triggerForceRefresh()
        })
        card.addView(makeSwitchRow("自動輪播已勾選清單 (${s.prefs.marketCycleSec}秒)", s.marketWidget.cycleEnabled) {
            s.marketWidget.cycleEnabled = it; s.prefs.marketCycle = it
        })

        // 8 Timeframes horizontal strip
        val tfScroll = HorizontalScrollView(this).apply {
            isHorizontalScrollBarEnabled = false
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = dp(6); bottomMargin = dp(10)
            }
        }
        val tfRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        tfButtons.clear()
        for (tf in MarketWidget.TIMEFRAMES) {
            val sel = s.marketWidget.timeframe == tf
            val b = makeJellyButton(tf, if (sel) COL_SKY else COL_NEUTRAL, if (sel) Color.WHITE else COL_TEXT) {
                s.marketWidget.timeframe = tf
                s.prefs.marketTimeframe = tf
                s.marketWidget.clearCache()
                s.triggerForceRefresh()
                for ((k, btn) in tfButtons) {
                    val on = k == tf
                    btn.background = roundedBg(if (on) COL_SKY else COL_NEUTRAL, 12)
                    btn.setTextColor(if (on) Color.WHITE else COL_TEXT)
                }
            }.apply {
                textSize = 11.5f
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(34)).apply { rightMargin = dp(6) }
            }
            tfButtons[tf] = b
            tfRow.addView(b)
        }
        tfScroll.addView(tfRow)
        card.addView(tfScroll)

        watchListContainer = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        card.addView(watchListContainer)
        refreshWatchlist(s)
        col.addView(card)
        return col
    }

    private fun refreshWatchlist(s: SideScreenService) {
        val box = watchListContainer ?: return
        box.removeAllViews()
        val wl = s.marketWidget.getWatchlist()
        for ((idx, item) in wl.withIndex()) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = roundedBg(COL_SOFT, 10)
                setPadding(dp(10), dp(8), dp(10), dp(8))
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    bottomMargin = dp(6)
                }
            }
            val chk = if (item.selected) "[✓] " else "[  ] "
            row.addView(TextView(this).apply {
                text = "$chk${item.symbol} — ${item.name}"
                setTextColor(COL_TEXT)
                textSize = 13f
                layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
                setOnClickListener {
                    s.marketWidget.selectIndex(idx)
                    s.prefs.activeSymbolIdx = idx
                    s.setMode("market")
                }
            })
            row.addView(makeJellyButton("刪", COL_DANGER) {
                val updated = s.marketWidget.getWatchlist().toMutableList()
                if (idx in updated.indices) {
                    updated.removeAt(idx)
                    s.marketWidget.setWatchlist(updated)
                    s.prefs.saveWatchlist(updated)
                    refreshWatchlist(s)
                }
            }.apply {
                textSize = 11f
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(32))
            })
            box.addView(row)
        }
    }

    private fun buildAlarmTab(s: SideScreenService): View {
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val (card, _) = makeCard("定時閃爍提醒鬧鐘", COL_AMBER)

        val timeIn = makeInput("時間 HH:MM（如 08:30）").apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(42)).apply { bottomMargin = dp(8) }
        }
        val textIn = makeInput("提醒文字（如 喝水休息一下！）").apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(42)).apply { bottomMargin = dp(8) }
        }
        card.addView(timeIn)
        card.addView(textIn)

        val btnRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = dp(10)
            }
        }
        btnRow.addView(makeJellyButton("+ 新增鬧鐘", COL_AMBER) {
            val t = timeIn.text.toString().trim()
            if (!t.matches(Regex("^([01]?\\d|2[0-3]):[0-5]\\d$"))) {
                toast("請輸入正確時間格式 HH:MM")
                return@makeJellyButton
            }
            val parts = t.split(":")
            val norm = String.format("%02d:%02d", parts[0].toInt(), parts[1].toInt())
            val list = s.alarmController.listAlarms().toMutableList()
            list.add(AlarmItem(UUID.randomUUID().toString().take(8), norm, textIn.text.toString().ifBlank { "時間到！" }, true, true))
            list.sortBy { it.time }
            s.alarmController.setAlarms(list)
            s.prefs.saveAlarms(list)
            timeIn.setText(""); textIn.setText("")
            refreshAlarmList(s)
        }.apply {
            layoutParams = LinearLayout.LayoutParams(0, dp(40), 1f).apply { rightMargin = dp(8) }
        })
        btnRow.addView(makeJellyButton("測試閃爍", COL_SAKURA) {
            s.alarmController.triggerTest(textIn.text.toString().ifBlank { "鬧鐘閃爍測試提醒！" })
            s.triggerForceRefresh()
        }.apply {
            layoutParams = LinearLayout.LayoutParams(0, dp(40), 1f)
        })
        card.addView(btnRow)

        alarmListContainer = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        card.addView(alarmListContainer)
        refreshAlarmList(s)
        col.addView(card)
        return col
    }

    private fun refreshAlarmList(s: SideScreenService) {
        val box = alarmListContainer ?: return
        box.removeAllViews()
        val list = s.alarmController.listAlarms()
        if (list.isEmpty()) {
            box.addView(TextView(this).apply {
                text = "尚未設定鬧鐘，時間到時副屏將高對比閃爍提醒。"
                setTextColor(COL_MUTED)
                textSize = 12.5f
            })
            return
        }
        for (a in list) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = roundedBg(COL_SOFT, 10)
                setPadding(dp(10), dp(8), dp(10), dp(8))
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    bottomMargin = dp(6)
                }
            }
            row.addView(TextView(this).apply {
                text = "⏰ ${a.time}  ${a.text}"
                setTextColor(COL_TEXT)
                textSize = 13f
                layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
            })
            row.addView(makeJellyButton("刪", COL_DANGER) {
                val updated = s.alarmController.listAlarms().filter { it.id != a.id }
                s.alarmController.setAlarms(updated)
                s.prefs.saveAlarms(updated)
                refreshAlarmList(s)
            }.apply {
                textSize = 11f
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(32))
            })
            box.addView(row)
        }
    }

    private fun makeSwitchRow(label: String, checked: Boolean, onChange: (Boolean) -> Unit): View {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(4), 0, dp(4))
        }
        row.addView(TextView(this).apply {
            text = label
            setTextColor(COL_TEXT)
            textSize = 13f
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        })
        row.addView(Switch(this).apply {
            isChecked = checked
            setOnCheckedChangeListener { _, isChecked -> onChange(isChecked) }
        })
        return row
    }

    private fun openMediaPicker(reqCode: Int, allowMultiple: Boolean) {
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "image/*"
            putExtra(Intent.EXTRA_MIME_TYPES, arrayOf("image/gif", "image/png", "image/apng", "image/jpeg", "image/webp"))
            if (allowMultiple) putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
        }
        startActivityForResult(intent, reqCode)
    }

    @Deprecated("Uses standard Activity result for zero AndroidX dependency")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (resultCode != RESULT_OK || data == null) return
        val s = service ?: return

        val uris = mutableListOf<android.net.Uri>()
        data.clipData?.let { clip ->
            for (i in 0 until clip.itemCount) uris.add(clip.getItemAt(i).uri)
        } ?: data.data?.let { uris.add(it) }
        if (uris.isEmpty()) return

        Thread({
            var ok = 0
            var lastErr = ""
            var lastName = ""
            for (u in uris) {
                try {
                    val dst = AnimatedMediaDecoder.importFile(
                        this, u,
                        destDir = if (requestCode == REQ_IMPORT_AMBIENT) s.prefs.ambientDir else s.prefs.albumDir,
                        allowStaticPhotos = (requestCode == REQ_IMPORT_ALBUM)
                    )
                    lastName = dst.name
                    ok++
                } catch (ex: Exception) {
                    lastErr = ex.message ?: "匯入失敗"
                }
            }
            runOnUiThread {
                if (requestCode == REQ_IMPORT_AMBIENT) {
                    if (ok > 0) {
                        s.ambientWidget.toggleSelected(lastName)
                        if (!s.ambientWidget.isSelected(lastName)) s.ambientWidget.toggleSelected(lastName)
                        s.ambientWidget.setCurrentSource(lastName)
                        s.prefs.ambientSource = lastName
                        s.prefs.ambientSelected = s.ambientWidget.getSelected().toMutableSet()
                        s.setMode("ambient")
                        refreshAmbientList(s)
                        toast("已匯入動圖：$lastName")
                    } else {
                        toast(lastErr)
                    }
                } else {
                    s.albumWidget.reloadPhotos(initSelectAll = false)
                    if (lastName.isNotEmpty()) {
                        if (!s.albumWidget.isSelected(lastName)) s.albumWidget.toggleSelected(lastName)
                        s.albumWidget.selectFile(lastName)
                    }
                    s.prefs.albumSelected = s.albumWidget.getSelected().toMutableSet()
                    if (ok > 0) s.setMode("album")
                    refreshAlbumList(s)
                    toast(if (ok > 0) "已新增 $ok 個檔案至電子相簿" else lastErr)
                }
            }
        }, "SideScreen-Import").start()
    }

    private fun requestUsbPermissionAndConnect(silentIfMissing: Boolean = false) {
        val s = service ?: return
        val dev = s.driver.findDevice()
        if (dev == null) {
            if (!silentIfMissing) toast("找不到 0.96\" USB 副屏 (請確認 Type-C OTG 已接上)")
            return
        }
        val usbMgr = getSystemService(Context.USB_SERVICE) as UsbManager
        if (usbMgr.hasPermission(dev)) {
            s.requestReconnect()
        } else {
            val flags = if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
            val pi = PendingIntent.getBroadcast(this, 0, Intent(ACTION_USB_PERMISSION).setPackage(packageName), flags)
            usbMgr.requestPermission(dev, pi)
        }
    }

    private fun applySnapshot(snap: ServiceSnapshot) {
        bezelView.updatePreview(snap.preview, snap.touchFlashing)
        statusLabel.text = snap.statusText
        statusLabel.setTextColor(if (snap.connected) COL_MINT else COL_SAKURA)
        alarmBanner.visibility = if (snap.alarmRinging) View.VISIBLE else View.GONE
        if (snap.alarmRinging) alarmBannerText.text = snap.alarmText
        updateModeAndRotStyles()
    }

    private fun updateModeAndRotStyles() {
        val s = service ?: return
        val modeColors = mapOf(
            "system" to COL_MINT, "ambient" to COL_SAKURA, "album" to COL_PEACH,
            "clock" to COL_SKY, "market" to COL_LAVENDER, "notice" to COL_AMBER
        )
        for ((k, b) in modeButtons) {
            val sel = s.activeMode == k
            b.background = roundedBg(if (sel) (modeColors[k] ?: COL_SKY) else COL_NEUTRAL, 14)
            b.setTextColor(if (sel) Color.WHITE else COL_TEXT)
        }
        for ((deg, b) in rotButtons) {
            val sel = s.driver.rotateDeg == deg
            b.background = roundedBg(if (sel) COL_SKY else COL_NEUTRAL, 14)
            b.setTextColor(if (sel) Color.WHITE else COL_TEXT)
        }
    }

    private fun toast(msg: String) {
        Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()
    }

    /**
     * Custom sleek 0.96" USB Dongle Bezel Preview View.
     */
    private class BezelPreviewView(context: Context) : View(context) {
        private var bitmap: Bitmap? = null
        private var touchLit = false
        private val bezelPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#1E2538") }
        private val borderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.parseColor("#384463")
            style = Paint.Style.STROKE
            strokeWidth = 4f
        }
        private val dotPaint = Paint(Paint.ANTI_ALIAS_FLAG)
        private val bmpPaint = Paint().apply { isFilterBitmap = false }

        fun updatePreview(bmp: Bitmap?, flashing: Boolean) {
            bitmap = bmp
            touchLit = flashing
            invalidate()
        }

        override fun onDraw(canvas: Canvas) {
            super.onDraw(canvas)
            canvas.drawColor(Color.parseColor("#F7F9FE"))
            val bmp = bitmap ?: return
            if (bmp.isRecycled) return

            val padX = width * 0.14f
            val padY = height * 0.12f
            val availW = (width - padX * 2f).coerceAtLeast(40f)
            val availH = (height - padY * 2f).coerceAtLeast(40f)
            val scale = minOf(availW / bmp.width, availH / bmp.height)
            val pw = (bmp.width * scale).toInt().coerceAtLeast(32)
            val ph = (bmp.height * scale).toInt().coerceAtLeast(32)
            val x0 = (width - pw) / 2
            val y0 = (height - ph) / 2
            val bPad = 14f
            val rPad = 28f

            val rect = RectF(x0 - bPad, y0 - bPad, x0 + pw + rPad, y0 + ph + bPad)
            canvas.drawRoundRect(rect, 18f, 18f, bezelPaint)
            canvas.drawRoundRect(rect, 18f, 18f, borderPaint)

            dotPaint.color = if (touchLit) Color.parseColor("#42C6A0") else Color.parseColor("#475569")
            canvas.drawCircle(x0 + pw + rPad / 2f, y0 + ph / 2f, 7f, dotPaint)

            canvas.drawBitmap(bmp, null, Rect(x0, y0, x0 + pw, y0 + ph), bmpPaint)
        }
    }
}
