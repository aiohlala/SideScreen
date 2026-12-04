package com.ohlala.sidescreen.widgets

import android.app.ActivityManager
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Typeface
import android.net.TrafficStats
import android.os.BatteryManager
import android.os.Environment
import android.os.StatFs
import android.os.SystemClock
import com.ohlala.sidescreen.service.AlarmItem
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale
import kotlin.math.cos
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin

interface DisplayWidget {
    val name: String
    val refreshIntervalMs: Long
    fun render(width: Int, height: Int): Bitmap
    fun setActive(active: Boolean) {}
    fun cleanup() {}
}

fun makeTextPaint(sizePx: Float, color: Int, bold: Boolean = false, align: Paint.Align = Paint.Align.LEFT): Paint {
    return Paint(Paint.ANTI_ALIAS_FLAG).apply {
        this.color = color
        textSize = sizePx
        typeface = if (bold) Typeface.DEFAULT_BOLD else Typeface.DEFAULT
        textAlign = align
    }
}

fun wrapTextLines(text: String, paint: Paint, maxWidth: Float): List<String> {
    val lines = mutableListOf<String>()
    val rawLines = if (text.isEmpty()) listOf("") else text.split("\n")
    for (raw in rawLines) {
        var cur = ""
        for (ch in raw) {
            val cand = cur + ch
            if (paint.measureText(cand) > maxWidth && cur.isNotEmpty()) {
                lines.add(cur)
                cur = ch.toString()
            } else {
                cur = cand
            }
        }
        lines.add(cur)
    }
    return lines
}

/**
 * 1. System Monitor Widget (Phone Battery/Temp, RAM, Storage, Network Speed).
 */
class SystemWidget(private val context: Context) : DisplayWidget {
    override val name = "system"
    override val refreshIntervalMs = 1000L

    private var lastRx = TrafficStats.getTotalRxBytes().coerceAtLeast(0L)
    private var lastTx = TrafficStats.getTotalTxBytes().coerceAtLeast(0L)
    private var lastNetTs = SystemClock.uptimeMillis()
    private var rxKbps = 0f
    private var txKbps = 0f
    private var storagePct = 0f
    private var lastStorageTs = 0L

    private fun metricColor(pct: Float, invert: Boolean = false): Int {
        if (invert) {
            return when {
                pct <= 20f -> Color.rgb(255, 85, 105)
                pct <= 45f -> Color.rgb(255, 196, 61)
                else -> Color.rgb(72, 230, 170)
            }
        }
        return when {
            pct >= 85f -> Color.rgb(255, 85, 105)
            pct >= 65f -> Color.rgb(255, 196, 61)
            else -> Color.rgb(105, 225, 255)
        }
    }

    private fun fmtSpeed(kbps: Float): String =
        if (kbps >= 1024f) String.format(Locale.US, "%.1fM", kbps / 1024f) else "${kbps.roundToInt()}K"

    override fun render(width: Int, height: Int): Bitmap {
        val am = context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
        val mi = ActivityManager.MemoryInfo()
        am.getMemoryInfo(mi)
        val ramPct = if (mi.totalMem > 0) ((mi.totalMem - mi.availMem).toFloat() / mi.totalMem * 100f) else 0f

        val batIntent = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = batIntent?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = batIntent?.getIntExtra(BatteryManager.EXTRA_SCALE, 100) ?: 100
        val batPct = if (level >= 0 && scale > 0) (level * 100f / scale) else 0f
        val status = batIntent?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
        val plugged = status == BatteryManager.BATTERY_STATUS_CHARGING || status == BatteryManager.BATTERY_STATUS_FULL
        val tempC = (batIntent?.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, 0) ?: 0) / 10f

        val now = SystemClock.uptimeMillis()
        val dt = (now - lastNetTs) / 1000f
        if (dt >= 0.8f) {
            val rx = TrafficStats.getTotalRxBytes().coerceAtLeast(0L)
            val tx = TrafficStats.getTotalTxBytes().coerceAtLeast(0L)
            rxKbps = ((rx - lastRx).coerceAtLeast(0L) / dt / 1024f)
            txKbps = ((tx - lastTx).coerceAtLeast(0L) / dt / 1024f)
            lastRx = rx
            lastTx = tx
            lastNetTs = now
        }
        if (now - lastStorageTs >= 30_000L) {
            try {
                val stat = StatFs(Environment.getDataDirectory().path)
                val total = stat.totalBytes.toFloat()
                val avail = stat.availableBytes.toFloat()
                storagePct = if (total > 0f) ((total - avail) / total * 100f) else 0f
            } catch (_: Exception) {}
            lastStorageTs = now
        }

        val bmp = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        c.drawColor(Color.rgb(10, 12, 20))

        val cardFill = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(20, 24, 38) }
        val cardStroke = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.rgb(42, 50, 76)
            style = Paint.Style.STROKE
            strokeWidth = 1f
        }
        val barBg = Paint().apply { color = Color.rgb(34, 40, 60) }
        val barFg = Paint()

        if (height > width) {
            // Portrait 80x160
            c.drawRect(0f, 0f, width.toFloat(), 17f, Paint().apply { color = Color.rgb(22, 28, 44) })
            val pHdr = makeTextPaint(10f, Color.rgb(105, 225, 255), true)
            c.drawText("SYS", 5f, 12f, pHdr)
            val clk = SimpleDateFormat("HH:mm", Locale.US).format(Date())
            c.drawText(clk, width - 5f, 12f, makeTextPaint(10f, Color.rgb(230, 236, 250), true, Paint.Align.RIGHT))

            data class Row(val title: String, val value: String, val col: Int, val pct: Float)
            val rows = listOf(
                Row("電量" + if (plugged) "⚡" else "", "${batPct.roundToInt()}%", metricColor(batPct, true), batPct),
                Row("內存 RAM", "${ramPct.roundToInt()}%", Color.rgb(210, 125, 255), ramPct),
                Row("儲存 ROM", "${storagePct.roundToInt()}%", Color.rgb(110, 210, 255), storagePct)
            )
            var y = 21f
            val pLbl = makeTextPaint(9.5f, Color.rgb(195, 205, 228), true)
            for (r in rows) {
                val rect = RectF(3f, y, width - 4f, y + 34f)
                c.drawRoundRect(rect, 6f, 6f, cardFill)
                c.drawRoundRect(rect, 6f, 6f, cardStroke)
                c.drawText(r.title, 7f, y + 11f, pLbl)
                c.drawText(r.value, width - 7f, y + 24f, makeTextPaint(14f, r.col, true, Paint.Align.RIGHT))
                c.drawRect(7f, y + 28f, width - 8f, y + 31f, barBg)
                val fw = ((width - 15f) * r.pct.coerceIn(0f, 100f) / 100f)
                barFg.color = r.col
                if (fw > 0f) c.drawRect(7f, y + 28f, 7f + fw, y + 31f, barFg)
                y += 38f
            }
            val foot = RectF(3f, y, width - 4f, height - 4f)
            c.drawRoundRect(foot, 6f, 6f, cardFill)
            c.drawRoundRect(foot, 6f, 6f, cardStroke)
            c.drawText("D:${fmtSpeed(rxKbps)}/s", 6f, y + 12f, makeTextPaint(8.5f, Color.rgb(72, 230, 170)))
            c.drawText("T:${String.format(Locale.US, "%.1f°C", tempC)}", 6f, y + 23f, makeTextPaint(8.5f, Color.rgb(255, 196, 61)))
            return bmp
        }

        // Landscape 160x80 (2x2 glowing telemetry grid)
        data class Tile(val x0: Float, val y0: Float, val x1: Float, val y1: Float, val lbl: String, val unit: String, val value: String, val col: Int, val pct: Float)
        val tiles = listOf(
            Tile(2f, 2f, 78f, 38f, "電量", if (plugged) "⚡" else "%", String.format(Locale.US, "%02d", batPct.roundToInt()), metricColor(batPct, true), batPct),
            Tile(81f, 2f, 157f, 38f, "內存", "%", String.format(Locale.US, "%02d", ramPct.roundToInt()), Color.rgb(210, 125, 255), ramPct),
            Tile(2f, 41f, 78f, 77f, "儲存", "%", String.format(Locale.US, "%02d", storagePct.roundToInt()), Color.rgb(110, 210, 255), storagePct),
            Tile(81f, 41f, 157f, 77f, "網速", if (tempC > 0f) "${tempC.roundToInt()}°" else "", fmtSpeed(rxKbps), Color.rgb(72, 230, 170), min(100f, rxKbps / 20f))
        )
        val pLbl = makeTextPaint(10.5f, Color.rgb(205, 165, 255), true)
        val pSub = makeTextPaint(8.5f, Color.rgb(130, 145, 175))
        for (t in tiles) {
            val rect = RectF(t.x0, t.y0, t.x1, t.y1)
            c.drawRoundRect(rect, 6f, 6f, cardFill)
            c.drawRoundRect(rect, 6f, 6f, cardStroke)
            c.drawText(t.lbl, t.x0 + 5f, t.y0 + 13f, pLbl)
            c.drawText(t.unit, t.x0 + 5f, t.y0 + 24f, pSub)
            val valSize = if (t.value.length >= 4) 14f else 18f
            c.drawText(t.value, t.x1 - 5f, t.y0 + 23f, makeTextPaint(valSize, t.col, true, Paint.Align.RIGHT))
            val bx0 = t.x0 + 5f
            val bx1 = t.x1 - 5f
            val by = t.y1 - 6f
            c.drawRect(bx0, by, bx1, by + 3f, barBg)
            val fw = (bx1 - bx0) * t.pct.coerceIn(0f, 100f) / 100f
            barFg.color = t.col
            if (fw > 0f) c.drawRect(bx0, by, bx0 + fw, by + 3f, barFg)
        }
        return bmp
    }
}

/**
 * 2. Desktop Clock Widget (cyberpunk / analog / jelly / minimal).
 */
class ClockWidget(var theme: String = "cyberpunk") : DisplayWidget {
    override val name = "clock"
    override val refreshIntervalMs = 500L

    override fun render(width: Int, height: Int): Bitmap {
        val bmp = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        val cal = Calendar.getInstance()
        val hh = String.format(Locale.US, "%02d", cal.get(Calendar.HOUR_OF_DAY))
        val mm = String.format(Locale.US, "%02d", cal.get(Calendar.MINUTE))
        val ss = String.format(Locale.US, "%02d", cal.get(Calendar.SECOND))
        val dateStr = SimpleDateFormat("yyyy-MM-dd EEE", Locale.US).format(cal.time)
        val portrait = height > width

        when (theme) {
            "analog" -> {
                c.drawColor(Color.rgb(16, 20, 34))
                val cx = if (portrait) width / 2f else 42f
                val cy = if (portrait) 50f else height / 2f
                val r = if (portrait) 32f else 33f
                c.drawCircle(cx, cy, r, Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(26, 32, 52) })
                c.drawCircle(cx, cy, r, Paint(Paint.ANTI_ALIAS_FLAG).apply {
                    color = Color.rgb(120, 195, 255); style = Paint.Style.STROKE; strokeWidth = 2f
                })
                val tickP = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(150, 175, 210); strokeWidth = 1.5f }
                for (i in 0 until 12) {
                    val a = Math.toRadians(i * 30.0 - 90.0)
                    c.drawLine(
                        (cx + cos(a) * (r - 5)).toFloat(), (cy + sin(a) * (r - 5)).toFloat(),
                        (cx + cos(a) * (r - 2)).toFloat(), (cy + sin(a) * (r - 2)).toFloat(), tickP
                    )
                }
                val hAng = Math.toRadians(((cal.get(Calendar.HOUR) + cal.get(Calendar.MINUTE) / 60.0) * 30.0) - 90.0)
                val mAng = Math.toRadians((cal.get(Calendar.MINUTE) * 6.0) - 90.0)
                val sAng = Math.toRadians((cal.get(Calendar.SECOND) * 6.0) - 90.0)
                c.drawLine(cx, cy, (cx + cos(hAng) * r * 0.52).toFloat(), (cy + sin(hAng) * r * 0.52).toFloat(),
                    Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE; strokeWidth = 3f; strokeCap = Paint.Cap.ROUND })
                c.drawLine(cx, cy, (cx + cos(mAng) * r * 0.72).toFloat(), (cy + sin(mAng) * r * 0.72).toFloat(),
                    Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(105, 225, 255); strokeWidth = 2f; strokeCap = Paint.Cap.ROUND })
                c.drawLine(cx, cy, (cx + cos(sAng) * r * 0.82).toFloat(), (cy + sin(sAng) * r * 0.82).toFloat(),
                    Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(255, 110, 145); strokeWidth = 1.2f })
                c.drawCircle(cx, cy, 2.5f, Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE })

                if (portrait) {
                    c.drawText("$hh:$mm", width / 2f, 116f, makeTextPaint(20f, Color.WHITE, true, Paint.Align.CENTER))
                    c.drawText(dateStr.take(10), width / 2f, 138f, makeTextPaint(10f, Color.rgb(160, 180, 210), false, Paint.Align.CENTER))
                } else {
                    c.drawText("$hh:$mm", 84f, 38f, makeTextPaint(22f, Color.WHITE, true))
                    c.drawText(":$ss", 86f, 54f, makeTextPaint(12f, Color.rgb(255, 126, 157), true))
                    c.drawText(dateStr.take(10), 84f, 70f, makeTextPaint(9.5f, Color.rgb(155, 175, 205)))
                }
            }
            "jelly" -> {
                c.drawColor(Color.rgb(240, 245, 255))
                val card = RectF(4f, 4f, width - 4f, height - 4f)
                c.drawRoundRect(card, 12f, 12f, Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE })
                c.drawRoundRect(card, 12f, 12f, Paint(Paint.ANTI_ALIAS_FLAG).apply {
                    color = Color.rgb(139, 124, 255); style = Paint.Style.STROKE; strokeWidth = 2f
                })
                if (portrait) {
                    c.drawText(hh, width / 2f, 58f, makeTextPaint(34f, Color.rgb(66, 153, 225), true, Paint.Align.CENTER))
                    c.drawText(mm, width / 2f, 102f, makeTextPaint(34f, Color.rgb(255, 126, 157), true, Paint.Align.CENTER))
                    c.drawText(":$ss", width / 2f, 126f, makeTextPaint(14f, Color.rgb(66, 198, 160), true, Paint.Align.CENTER))
                    c.drawText(dateStr.take(10), width / 2f, 146f, makeTextPaint(9.5f, Color.rgb(110, 125, 150), false, Paint.Align.CENTER))
                } else {
                    c.drawText("$hh:$mm", 14f, 48f, makeTextPaint(34f, Color.rgb(55, 70, 105), true))
                    c.drawText(":$ss", 118f, 48f, makeTextPaint(16f, Color.rgb(255, 126, 157), true))
                    c.drawText(dateStr, 16f, 68f, makeTextPaint(10.5f, Color.rgb(100, 120, 155), true))
                }
            }
            "minimal" -> {
                c.drawColor(Color.BLACK)
                if (portrait) {
                    c.drawText(hh, width / 2f, 62f, makeTextPaint(36f, Color.WHITE, true, Paint.Align.CENTER))
                    c.drawText(mm, width / 2f, 106f, makeTextPaint(36f, Color.rgb(210, 220, 235), true, Paint.Align.CENTER))
                    c.drawText(dateStr.take(10), width / 2f, 142f, makeTextPaint(10f, Color.rgb(140, 150, 165), false, Paint.Align.CENTER))
                } else {
                    c.drawText("$hh:$mm", width / 2f, 48f, makeTextPaint(36f, Color.WHITE, true, Paint.Align.CENTER))
                    c.drawText(dateStr, width / 2f, 68f, makeTextPaint(10.5f, Color.rgb(155, 165, 180), false, Paint.Align.CENTER))
                }
            }
            else -> {
                // cyberpunk
                c.drawColor(Color.rgb(8, 10, 22))
                c.drawRoundRect(RectF(3f, 3f, width - 3f, height - 3f), 8f, 8f, Paint(Paint.ANTI_ALIAS_FLAG).apply {
                    color = Color.rgb(56, 189, 248); style = Paint.Style.STROKE; strokeWidth = 2f
                })
                if (portrait) {
                    c.drawText(hh, width / 2f, 58f, makeTextPaint(36f, Color.rgb(56, 189, 248), true, Paint.Align.CENTER))
                    c.drawText(mm, width / 2f, 100f, makeTextPaint(36f, Color.rgb(244, 114, 182), true, Paint.Align.CENTER))
                    c.drawText("SEC $ss", width / 2f, 126f, makeTextPaint(12f, Color.rgb(72, 230, 170), true, Paint.Align.CENTER))
                    c.drawText(dateStr.take(10), width / 2f, 148f, makeTextPaint(9.5f, Color.rgb(148, 163, 184), false, Paint.Align.CENTER))
                } else {
                    c.drawText("$hh:$mm", 14f, 48f, makeTextPaint(34f, Color.rgb(56, 189, 248), true))
                    c.drawText(":$ss", 114f, 48f, makeTextPaint(17f, Color.rgb(244, 114, 182), true))
                    c.drawText(dateStr, 16f, 68f, makeTextPaint(10.5f, Color.rgb(148, 163, 184), true))
                }
            }
        }
        return bmp
    }
}

/**
 * 3. Custom Notice Board Widget.
 */
class NoticeWidget(var header: String = "NOTICE", var message: String = "SideScreen Ready!") : DisplayWidget {
    override val name = "notice"
    override val refreshIntervalMs = 1500L

    override fun render(width: Int, height: Int): Bitmap {
        val bmp = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        c.drawColor(Color.rgb(14, 18, 30))
        c.drawRoundRect(RectF(2f, 2f, width - 2f, height - 2f), 8f, 8f, Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.rgb(245, 166, 35); style = Paint.Style.STROKE; strokeWidth = 2f
        })
        c.drawRect(3f, 3f, width - 3f, 20f, Paint().apply { color = Color.rgb(245, 166, 35) })
        c.drawText(header.ifBlank { "NOTICE" }, 7f, 15f, makeTextPaint(11f, Color.rgb(18, 22, 34), true))

        val bodyPaint = makeTextPaint(if (height > width) 12.5f else 13f, Color.rgb(245, 248, 255), true)
        val lines = wrapTextLines(message, bodyPaint, width - 14f)
        var y = 36f
        val maxLines = if (height > width) 7 else 3
        for (line in lines.take(maxLines)) {
            c.drawText(line, 7f, y, bodyPaint)
            y += 17f
        }
        return bmp
    }
}

/**
 * Scheduled Alarm Manager + High-Contrast Flashing Alert Overlay.
 */
class AlarmController(initialAlarms: List<AlarmItem>) {
    private val lock = Any()
    private val alarms = initialAlarms.toMutableList()
    private var activeAlarm: AlarmItem? = null
    private var triggeredAt = 0L
    private val lastFiredKey = mutableMapOf<String, String>()
    private var blinkPhase = 0

    fun listAlarms(): List<AlarmItem> = synchronized(lock) { alarms.map { it.copy() } }

    fun setAlarms(items: List<AlarmItem>) = synchronized(lock) {
        alarms.clear()
        alarms.addAll(items)
    }

    fun triggerTest(text: String = "鬧鐘閃爍測試提醒！") = synchronized(lock) {
        activeAlarm = AlarmItem("test", SimpleDateFormat("HH:mm", Locale.US).format(Date()), text.ifBlank { "時間到！" })
        triggeredAt = SystemClock.uptimeMillis()
    }

    fun dismiss(): Boolean = synchronized(lock) {
        val was = activeAlarm != null
        activeAlarm = null
        was
    }

    val isRinging: Boolean
        get() = synchronized(lock) { activeAlarm != null }

    fun activeInfo(): AlarmItem? = synchronized(lock) { activeAlarm?.copy() }

    fun checkSchedule(): Boolean {
        val now = Date()
        val hhmm = SimpleDateFormat("HH:mm", Locale.US).format(now)
        val minKey = SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.US).format(now)
        val mono = SystemClock.uptimeMillis()
        synchronized(lock) {
            if (activeAlarm != null) {
                if (mono - triggeredAt >= 60_000L) {
                    activeAlarm = null
                    return false
                }
                return true
            }
            for (a in alarms) {
                if (!a.enabled) continue
                if (a.time == hhmm && lastFiredKey[a.id] != minKey) {
                    lastFiredKey[a.id] = minKey
                    activeAlarm = a.copy()
                    triggeredAt = mono
                    if (!a.repeat) a.enabled = false
                    return true
                }
            }
            return false
        }
    }

    fun renderAlert(width: Int, height: Int): Bitmap {
        val (alarm, flashOn) = synchronized(lock) {
            blinkPhase = (blinkPhase + 1) % 2
            (activeAlarm ?: AlarmItem("0", "00:00", "ALARM")) to (blinkPhase == 0)
        }
        val bg = if (flashOn) Color.rgb(255, 76, 108) else Color.rgb(18, 22, 40)
        val border = if (flashOn) Color.rgb(255, 240, 120) else Color.rgb(255, 92, 122)
        val titleCol = if (flashOn) Color.WHITE else Color.rgb(255, 220, 95)

        val bmp = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        c.drawColor(bg)
        c.drawRoundRect(RectF(2f, 2f, width - 2f, height - 2f), 8f, 8f, Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = border; style = Paint.Style.STROKE; strokeWidth = 3f
        })
        val portrait = height > width
        c.drawText(if (portrait) alarm.time else "⏰ ${alarm.time}", width / 2f, if (portrait) 30f else 22f,
            makeTextPaint(if (portrait) 19f else 17f, titleCol, true, Paint.Align.CENTER))
        val bodyP = makeTextPaint(13f, Color.WHITE, true, Paint.Align.CENTER)
        val lines = wrapTextLines(alarm.text, bodyP, width - 16f)
        var y = if (portrait) 60f else 44f
        for (line in lines.take(if (portrait) 4 else 2)) {
            c.drawText(line, width / 2f, y, bodyP)
            y += 18f
        }
        c.drawText(if (portrait) "觸控關閉" else "輕觸感應區關閉", width / 2f, height - 8f,
            makeTextPaint(9f, border, false, Paint.Align.CENTER))
        return bmp
    }
}
