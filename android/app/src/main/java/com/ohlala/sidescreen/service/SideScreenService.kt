package com.ohlala.sidescreen.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.os.Binder
import android.os.Build
import android.os.IBinder
import android.os.Process
import android.os.SystemClock
import android.os.VibrationEffect
import android.os.Vibrator
import com.ohlala.sidescreen.MainActivity
import com.ohlala.sidescreen.R
import com.ohlala.sidescreen.usb.Msn01UsbDriver
import com.ohlala.sidescreen.widgets.AlarmController
import com.ohlala.sidescreen.widgets.AlbumWidget
import com.ohlala.sidescreen.widgets.AmbientWidget
import com.ohlala.sidescreen.widgets.ClockWidget
import com.ohlala.sidescreen.widgets.DisplayWidget
import com.ohlala.sidescreen.widgets.MarketWidget
import com.ohlala.sidescreen.widgets.NoticeWidget
import com.ohlala.sidescreen.widgets.SystemWidget

data class ServiceSnapshot(
    val connected: Boolean,
    val statusText: String,
    val activeMode: String,
    val rotateDeg: Int,
    val adcLast: Int,
    val lastFrameMs: Long,
    val touchFlashing: Boolean,
    val alarmRinging: Boolean,
    val alarmText: String,
    val preview: Bitmap?
)

class SideScreenService : Service() {

    companion object {
        const val CHANNEL_ID = "sidescreen_usb_channel"
        const val NOTIF_ID = 1096
        val MODE_ORDER = listOf("system", "ambient", "album", "clock", "market", "notice")
        val ROTATION_ORDER = listOf(180, 90, 0, 270)
    }

    inner class LocalBinder : Binder() {
        fun getService(): SideScreenService = this@SideScreenService
    }

    private val binder = LocalBinder()
    lateinit var prefs: SideScreenPrefs
        private set
    lateinit var driver: Msn01UsbDriver
        private set

    lateinit var systemWidget: SystemWidget
        private set
    lateinit var ambientWidget: AmbientWidget
        private set
    lateinit var albumWidget: AlbumWidget
        private set
    lateinit var clockWidget: ClockWidget
        private set
    lateinit var marketWidget: MarketWidget
        private set
    lateinit var noticeWidget: NoticeWidget
        private set
    lateinit var alarmController: AlarmController
        private set

    private lateinit var widgets: Map<String, DisplayWidget>
    private val stateLock = Any()

    @Volatile var activeMode: String = "system"
        private set
    @Volatile private var running = false
    @Volatile private var forcePush = true
    @Volatile private var uiListener: ((ServiceSnapshot) -> Unit)? = null

    private var workerThread: Thread? = null
    private var lastModeSwitchTs = SystemClock.uptimeMillis()
    private var touchFlashUntil = 0L
    private var lastAlarmVibTs = 0L
    private var latestPreview: Bitmap? = null

    override fun onCreate() {
        super.onCreate()
        prefs = SideScreenPrefs(this)
        driver = Msn01UsbDriver(this).apply {
            setRotation(prefs.rotateDeg)
        }

        systemWidget = SystemWidget(this)
        ambientWidget = AmbientWidget(
            ambientDir = prefs.ambientDir,
            source = prefs.ambientSource,
            autoPlay = prefs.ambientAutoPlay,
            intervalMs = prefs.ambientIntervalSec * 1000L,
            fitMode = prefs.ambientFit,
            selected = prefs.ambientSelected
        )
        albumWidget = AlbumWidget(
            albumDir = prefs.albumDir,
            autoPlay = prefs.albumAutoPlay,
            intervalMs = prefs.albumIntervalSec * 1000L,
            fitMode = prefs.albumFit,
            selected = prefs.albumSelected
        )
        clockWidget = ClockWidget(prefs.clockTheme)
        marketWidget = MarketWidget(
            initialWatchlist = prefs.loadWatchlist(),
            twColors = prefs.twColors,
            showChart = prefs.marketShowChart,
            timeframe = prefs.marketTimeframe,
            cycleEnabled = prefs.marketCycle,
            cycleMs = prefs.marketCycleSec * 1000L
        ).apply {
            selectIndex(prefs.activeSymbolIdx)
        }
        noticeWidget = NoticeWidget(prefs.noticeHeader, prefs.noticeMessage)
        alarmController = AlarmController(prefs.loadAlarms())

        widgets = mapOf(
            "system" to systemWidget,
            "ambient" to ambientWidget,
            "album" to albumWidget,
            "clock" to clockWidget,
            "market" to marketWidget,
            "notice" to noticeWidget
        )
        activeMode = prefs.activeMode.takeIf { it in widgets } ?: "system"
        widgets.forEach { (k, w) -> w.setActive(k == activeMode) }

        startAsForeground()
        startWorker()
    }

    private fun startAsForeground() {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val ch = NotificationChannel(CHANNEL_ID, "SideScreen USB 副屏", NotificationManager.IMPORTANCE_LOW).apply {
            description = "保持 0.96 吋 USB 副屏背景連線與畫面更新"
            setShowBadge(false)
        }
        nm.createNotificationChannel(ch)

        val pi = PendingIntent.getActivity(
            this, 0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val notif = Notification.Builder(this, CHANNEL_ID)
            .setContentTitle("SideScreen 0.96\" 副屏運行中")
            .setContentText("透過 USB-C 即時同步畫面（輕量省電模式）")
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentIntent(pi)
            .setOngoing(true)
            .build()

        if (Build.VERSION.SDK_INT >= 34) {
            try {
                startForeground(NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
            } catch (_: Exception) {
                startForeground(NOTIF_ID, notif)
            }
        } else {
            startForeground(NOTIF_ID, notif)
        }
    }

    private fun startWorker() {
        if (running) return
        running = true
        workerThread = Thread({
            Process.setThreadPriority(Process.THREAD_PRIORITY_BACKGROUND)
            deviceLoop()
        }, "SideScreen-USB-Loop").apply {
            isDaemon = true
            start()
        }
    }

    fun setUiListener(listener: ((ServiceSnapshot) -> Unit)?) {
        uiListener = listener
        if (listener != null) emitUiSnapshot()
    }

    fun requestReconnect() {
        forcePush = true
        Thread({
            driver.connect()
            driver.invalidateCache()
            emitUiSnapshot()
        }, "SideScreen-Reconnect").start()
    }

    fun setMode(mode: String) {
        if (mode !in widgets) return
        synchronized(stateLock) {
            activeMode = mode
            prefs.activeMode = mode
            lastModeSwitchTs = SystemClock.uptimeMillis()
            widgets.forEach { (k, w) -> w.setActive(k == mode) }
            forcePush = true
        }
        driver.invalidateCache()
        emitUiSnapshot()
    }

    fun setRotation(deg: Int) {
        val norm = ((deg % 360) + 360) % 360
        driver.setRotation(norm)
        prefs.rotateDeg = norm
        forcePush = true
        emitUiSnapshot()
    }

    fun cycleMode(delta: Int) {
        val idx = MODE_ORDER.indexOf(activeMode).coerceAtLeast(0)
        val nxt = MODE_ORDER[(idx + delta + MODE_ORDER.size) % MODE_ORDER.size]
        setMode(nxt)
    }

    fun cycleRotation() {
        val idx = ROTATION_ORDER.indexOf(driver.rotateDeg).coerceAtLeast(0)
        setRotation(ROTATION_ORDER[(idx + 1) % ROTATION_ORDER.size])
    }

    fun triggerForceRefresh() {
        driver.invalidateCache()
        forcePush = true
    }

    fun stopAndExit() {
        running = false
        driver.disconnect()
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun deviceLoop() {
        var lastRenderTs = 0L
        var lastConnectTryTs = 0L
        var lastTouchPollTs = 0L

        while (running) {
            val now = SystemClock.uptimeMillis()

            // 1. Auto-connect when USB device is attached & permitted
            if (!driver.isConnected && now - lastConnectTryTs >= 1800L) {
                lastConnectTryTs = now
                if (driver.findDevice()?.let { driver.hasPermission(it) } == true) {
                    driver.connect()
                    forcePush = true
                }
            }

            // 2. Check scheduled alarms
            val ringing = alarmController.checkSchedule()
            if (ringing && now - lastAlarmVibTs >= 2400L) {
                lastAlarmVibTs = now
                vibrateBrief()
            }

            // 3. Hardware capacitive touch polling (also acts as USB keepalive)
            val touchPollMs = if (prefs.lowPowerMode) 180L else 100L
            if (driver.isConnected && prefs.touchEnabled && now - lastTouchPollTs >= touchPollMs) {
                lastTouchPollTs = now
                val gesture = driver.pollTouch()
                if (gesture != null) {
                    touchFlashUntil = now + 700L
                    when {
                        ringing -> alarmController.dismiss()
                        gesture == "single" -> cycleMode(1)
                        gesture == "double" -> cycleMode(-1)
                        gesture == "long" -> cycleRotation()
                    }
                    forcePush = true
                }
            }

            // 4. Auto-rotate modes if enabled
            if (!ringing && prefs.autoRotate && (now - lastModeSwitchTs) >= prefs.rotateIntervalSec * 1000L) {
                cycleMode(1)
            }

            // 5. Render active widget and push to GRAM
            val widget = widgets[activeMode] ?: systemWidget
            val baseInterval = if (ringing) 320L else widget.refreshIntervalMs
            val interval = if (prefs.lowPowerMode && !ringing && baseInterval < 300L) 160L else baseInterval

            if (forcePush || (now - lastRenderTs) >= interval) {
                val w = driver.logicalWidth
                val h = driver.logicalHeight
                val bmp = try {
                    if (ringing) alarmController.renderAlert(w, h) else widget.render(w, h)
                } catch (_: Exception) {
                    null
                }
                if (bmp != null) {
                    if (driver.isConnected) {
                        driver.pushBitmap(bmp, force = forcePush)
                    }
                    synchronized(stateLock) {
                        latestPreview?.recycle()
                        latestPreview = bmp
                    }
                    forcePush = false
                    lastRenderTs = now
                    emitUiSnapshot()
                }
            }

            SystemClock.sleep(if (prefs.lowPowerMode) 45L else 25L)
        }
    }

    private fun vibrateBrief() {
        try {
            @Suppress("DEPRECATION")
            val v = getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator ?: return
            v.vibrate(VibrationEffect.createOneShot(180, VibrationEffect.DEFAULT_AMPLITUDE))
        } catch (_: Exception) {}
    }

    private fun emitUiSnapshot() {
        val listener = uiListener ?: return
        val previewCopy = synchronized(stateLock) {
            latestPreview?.takeIf { !it.isRecycled }?.copy(Bitmap.Config.ARGB_8888, false)
        }
        val status = if (driver.isConnected) {
            val adcStr = if (driver.adcLast > 0) " · ADC:${driver.adcLast}" else ""
            "● ${driver.activeDeviceName} 已連線 · ${driver.lastFrameMs}ms$adcStr"
        } else {
            val err = driver.lastError.ifBlank { "請插入 0.96\" USB 副屏" }
            "○ 未連線 ($err)"
        }
        val activeAl = alarmController.activeInfo()
        listener(
            ServiceSnapshot(
                connected = driver.isConnected,
                statusText = status,
                activeMode = activeMode,
                rotateDeg = driver.rotateDeg,
                adcLast = driver.adcLast,
                lastFrameMs = driver.lastFrameMs,
                touchFlashing = SystemClock.uptimeMillis() < touchFlashUntil,
                alarmRinging = activeAl != null,
                alarmText = activeAl?.let { "⏰ ${it.time} ${it.text}" } ?: "",
                preview = previewCopy
            )
        )
    }

    override fun onBind(intent: Intent?): IBinder = binder

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int = START_STICKY

    override fun onDestroy() {
        running = false
        widgets.values.forEach { it.cleanup() }
        driver.disconnect()
        synchronized(stateLock) {
            latestPreview?.recycle()
            latestPreview = null
        }
        super.onDestroy()
    }
}
