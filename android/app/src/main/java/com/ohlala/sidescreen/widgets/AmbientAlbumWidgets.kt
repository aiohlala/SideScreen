package com.ohlala.sidescreen.widgets

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Shader
import android.os.SystemClock
import com.ohlala.sidescreen.media.AnimFrame
import com.ohlala.sidescreen.media.AnimatedMediaDecoder
import java.io.File
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin
import kotlin.random.Random

/**
 * 4. Dynamic Ambient Widget (7 built-in effects + custom GIF/APNG + selective rotation).
 */
class AmbientWidget(
    private val ambientDir: File,
    var source: String = "sakura",
    var autoPlay: Boolean = false,
    var intervalMs: Long = 15_000L,
    var fitMode: String = "cover",
    selected: Set<String> = setOf("sakura", "night_warm", "night_breath")
) : DisplayWidget {

    companion object {
        val BUILTIN_THEMES = listOf(
            "sakura" to "櫻花微風",
            "ocean" to "治癒海浪",
            "aurora" to "果凍極光",
            "fireplace" to "暖冬壁爐",
            "night_warm" to "暖光小夜燈",
            "night_breath" to "助眠呼吸燈",
            "night_star" to "靜謐星空燈"
        )
        val BUILTIN_KEYS = BUILTIN_THEMES.map { it.first }.toSet()
    }

    override val name = "ambient"
    override val refreshIntervalMs = 140L

    private val lock = Any()
    private val selectedKeys = selected.toMutableSet()
    private var tick = 0
    private var lastSwitchTs = SystemClock.uptimeMillis()

    private var cacheKey: String? = null
    private var cachedFrames: List<AnimFrame> = emptyList()
    private var frameIdx = 0

    private val petals = List(18) {
        val r = Random(42 + it)
        FloatArray(5).apply {
            this[0] = r.nextFloat() * 160f
            this[1] = r.nextFloat() * 160f
            this[2] = 1.2f + r.nextFloat() * 1.8f
            this[3] = 0.6f + r.nextFloat() * 0.9f
            this[4] = r.nextFloat() * 6.28f
        }
    }

    fun listCustomFiles(): List<File> =
        ambientDir.listFiles()?.filter { it.isFile && AnimatedMediaDecoder.isAnimatedExt(it.name) }
            ?.sortedBy { it.name.lowercase() } ?: emptyList()

    fun listAllSources(): List<Pair<String, String>> {
        val items = BUILTIN_THEMES.map { it.first to "${it.second} (內建)" }.toMutableList()
        for (f in listCustomFiles()) {
            items.add(f.name to "${f.name} (自訂)")
        }
        return items
    }

    fun getSelected(): Set<String> = synchronized(lock) { selectedKeys.toSet() }
    fun isSelected(key: String): Boolean = synchronized(lock) { key in selectedKeys }
    fun toggleSelected(key: String): Boolean = synchronized(lock) {
        if (key in selectedKeys) {
            selectedKeys.remove(key); false
        } else {
            selectedKeys.add(key); true
        }
    }
    fun selectAll(flag: Boolean) = synchronized(lock) {
        selectedKeys.clear()
        if (flag) selectedKeys.addAll(listAllSources().map { it.first })
    }

    fun setCurrentSource(src: String) = synchronized(lock) {
        source = src
        clearCacheLocked()
        lastSwitchTs = SystemClock.uptimeMillis()
    }

    fun updateFitMode(mode: String) = synchronized(lock) {
        fitMode = mode
        clearCacheLocked()
    }

    fun deleteMedia(filename: String): Boolean {
        if (filename in BUILTIN_KEYS) return false
        val f = File(ambientDir, filename)
        val ok = f.exists() && f.delete()
        synchronized(lock) {
            selectedKeys.remove(filename)
            if (source == filename) {
                source = "sakura"
                clearCacheLocked()
            }
        }
        return ok
    }

    override fun setActive(active: Boolean) {
        if (!active) synchronized(lock) { clearCacheLocked() }
    }

    override fun cleanup() {
        synchronized(lock) { clearCacheLocked() }
    }

    private fun clearCacheLocked() {
        for (fr in cachedFrames) fr.bitmap.recycle()
        cachedFrames = emptyList()
        cacheKey = null
        frameIdx = 0
    }

    override fun render(width: Int, height: Int): Bitmap {
        val activeSrc = synchronized(lock) {
            if (autoPlay) {
                val now = SystemClock.uptimeMillis()
                if (now - lastSwitchTs >= intervalMs) {
                    val pool = listAllSources().map { it.first }.filter { it in selectedKeys }
                    if (pool.size > 1) {
                        val idx = pool.indexOf(source)
                        source = pool[(idx + 1) % pool.size]
                        clearCacheLocked()
                    }
                    lastSwitchTs = now
                }
            }
            source
        }

        if (activeSrc !in BUILTIN_KEYS) {
            val bmp = renderCustom(activeSrc, width, height)
            if (bmp != null) return bmp
        }
        return renderBuiltin(activeSrc, width, height)
    }

    private fun renderCustom(filename: String, w: Int, h: Int): Bitmap? = synchronized(lock) {
        val key = "$filename:$w:$h:$fitMode"
        if (cacheKey != key) {
            clearCacheLocked()
            val f = File(ambientDir, filename)
            if (!f.exists()) return null
            cachedFrames = try {
                AnimatedMediaDecoder.decodeToDisplayFrames(f, w, h, fitMode, maxFrames = 50)
            } catch (_: Exception) {
                emptyList()
            }
            cacheKey = key
            frameIdx = 0
        }
        if (cachedFrames.isEmpty()) return null
        val frame = cachedFrames[frameIdx % cachedFrames.size]
        frameIdx++
        frame.bitmap.copy(Bitmap.Config.ARGB_8888, false)
    }

    private fun renderBuiltin(theme: String, w: Int, h: Int): Bitmap {
        tick++
        val t = tick * 0.14f
        val bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        val p = Paint(Paint.ANTI_ALIAS_FLAG)

        when (theme) {
            "ocean" -> {
                p.shader = LinearGradient(0f, 0f, 0f, h.toFloat(), Color.rgb(12, 34, 72), Color.rgb(18, 92, 138), Shader.TileMode.CLAMP)
                c.drawRect(0f, 0f, w.toFloat(), h.toFloat(), p)
                p.shader = null
                for (layer in 0 until 3) {
                    p.color = when (layer) {
                        0 -> Color.argb(140, 64, 185, 240)
                        1 -> Color.argb(170, 88, 212, 248)
                        else -> Color.argb(210, 145, 238, 255)
                    }
                    val baseY = h * (0.48f + layer * 0.16f)
                    for (x in 0 until w step 2) {
                        val wy = baseY + sin(x * 0.08f + t * (1.2f + layer * 0.4f) + layer).toFloat() * (5f + layer * 2f)
                        c.drawRect(x.toFloat(), wy, (x + 2).toFloat(), h.toFloat(), p)
                    }
                }
            }
            "aurora" -> {
                c.drawColor(Color.rgb(8, 12, 26))
                for (band in 0 until 4) {
                    val col = when (band) {
                        0 -> Color.argb(115, 66, 230, 175)
                        1 -> Color.argb(105, 86, 180, 255)
                        2 -> Color.argb(100, 155, 115, 255)
                        else -> Color.argb(90, 255, 126, 178)
                    }
                    p.color = col
                    for (x in 0 until w step 3) {
                        val yCenter = h * 0.42f + sin(x * 0.045f + t * 0.8f + band * 1.4f).toFloat() * (h * 0.22f)
                        c.drawRect(x.toFloat(), yCenter - 10f, (x + 3).toFloat(), yCenter + 14f, p)
                    }
                }
            }
            "fireplace" -> {
                c.drawColor(Color.rgb(24, 10, 8))
                for (i in 0 until 18) {
                    val fx = (w / 18f) * i + 4f
                    val fh = h * (0.35f + 0.4f * (0.5f + 0.5f * sin(t * 2.3f + i * 1.7f).toFloat()))
                    p.color = if (i % 2 == 0) Color.rgb(255, 120, 35) else Color.rgb(255, 200, 70)
                    c.drawOval(RectF(fx - 7f, h - fh, fx + 7f, h + 6f), p)
                }
            }
            "night_warm" -> {
                val glow = (0.85f + 0.15f * sin(t * 0.4f)).toFloat()
                c.drawColor(Color.rgb((255 * glow).toInt(), (188 * glow).toInt(), (108 * glow).toInt()))
                p.color = Color.argb(80, 255, 240, 200)
                c.drawCircle(w / 2f, h / 2f, minOf(w, h) * 0.42f, p)
            }
            "night_breath" -> {
                val b = (0.22f + 0.78f * (0.5f + 0.5f * sin(t * 0.45f))).toFloat()
                c.drawColor(Color.rgb((30 * b).toInt(), (42 * b).toInt(), (88 * b).toInt()))
                p.color = Color.argb((180 * b).toInt(), 110, 195, 255)
                c.drawCircle(w / 2f, h / 2f, minOf(w, h) * (0.18f + 0.28f * b), p)
            }
            "night_star" -> {
                c.drawColor(Color.rgb(8, 12, 28))
                p.color = Color.rgb(255, 238, 175)
                c.drawCircle(w * 0.78f, h * 0.24f, 10f, p)
                for (i in 0 until 22) {
                    val sx = ((i * 37 + 13) % w).toFloat()
                    val sy = ((i * 23 + 7) % h).toFloat()
                    val alpha = (90 + 165 * (0.5f + 0.5f * sin(t * 0.9f + i * 1.3f))).toInt()
                    p.color = Color.argb(alpha, 235, 245, 255)
                    c.drawCircle(sx, sy, if (i % 4 == 0) 1.6f else 1.0f, p)
                }
            }
            else -> {
                // sakura
                p.shader = LinearGradient(0f, 0f, 0f, h.toFloat(), Color.rgb(34, 24, 58), Color.rgb(74, 38, 76), Shader.TileMode.CLAMP)
                c.drawRect(0f, 0f, w.toFloat(), h.toFloat(), p)
                p.shader = null
                p.color = Color.rgb(255, 242, 210)
                c.drawCircle(w * 0.76f, h * 0.26f, 11f, p)
                for ((idx, pt) in petals.withIndex()) {
                    pt[0] = (pt[0] + pt[2]) % (w + 10)
                    pt[1] = (pt[1] + pt[3]) % (h + 10)
                    p.color = if (idx % 2 == 0) Color.rgb(255, 168, 198) else Color.rgb(255, 214, 228)
                    val px = pt[0] - 5f
                    val py = pt[1] - 5f
                    c.drawOval(RectF(px, py, px + 5f, py + 3f), p)
                }
            }
        }
        return bmp
    }
}

/**
 * 5. Electronic Photo Album Widget (Photos + GIF + APNG + selective slideshow).
 */
class AlbumWidget(
    private val albumDir: File,
    var autoPlay: Boolean = true,
    var intervalMs: Long = 5000L,
    var fitMode: String = "cover",
    selected: Set<String> = emptySet()
) : DisplayWidget {

    override val name = "album"
    private val lock = Any()
    private var files: List<File> = emptyList()
    private val selectedNames = selected.toMutableSet()
    private var currentIndex = 0
    private var lastSwitchTs = SystemClock.uptimeMillis()

    private var cacheKey: String? = null
    private var cachedFrames: List<AnimFrame> = emptyList()
    private var animIdx = 0
    @Volatile private var isCurrentAnimated = false

    override val refreshIntervalMs: Long
        get() = if (isCurrentAnimated) 140L else 1000L

    init {
        reloadPhotos(initSelectAll = selected.isEmpty())
    }

    fun reloadPhotos(initSelectAll: Boolean = false): List<File> = synchronized(lock) {
        files = albumDir.listFiles()?.filter { it.isFile }?.sortedBy { it.name.lowercase() } ?: emptyList()
        val existing = files.map { it.name }.toSet()
        selectedNames.retainAll(existing)
        if (initSelectAll && selectedNames.isEmpty()) {
            selectedNames.addAll(existing)
        }
        if (currentIndex >= files.size) currentIndex = 0
        clearCacheLocked()
        files.toList()
    }

    fun listPhotos(): List<File> = synchronized(lock) { files.toList() }
    fun getSelected(): Set<String> = synchronized(lock) { selectedNames.toSet() }
    fun isSelected(name: String): Boolean = synchronized(lock) { name in selectedNames }
    fun toggleSelected(name: String): Boolean = synchronized(lock) {
        if (name in selectedNames) {
            selectedNames.remove(name); false
        } else {
            selectedNames.add(name); true
        }
    }
    fun selectAll(flag: Boolean) = synchronized(lock) {
        selectedNames.clear()
        if (flag) selectedNames.addAll(files.map { it.name })
    }
    fun selectFile(name: String) = synchronized(lock) {
        val idx = files.indexOfFirst { it.name == name }
        if (idx >= 0) {
            currentIndex = idx
            lastSwitchTs = SystemClock.uptimeMillis()
            clearCacheLocked()
        }
    }
    fun updateFitMode(mode: String) = synchronized(lock) {
        fitMode = mode
        clearCacheLocked()
    }
    fun deletePhoto(name: String): Boolean {
        val f = File(albumDir, name)
        val ok = f.exists() && f.delete()
        reloadPhotos(initSelectAll = false)
        return ok
    }

    override fun setActive(active: Boolean) {
        if (!active) synchronized(lock) { clearCacheLocked() }
    }
    override fun cleanup() {
        synchronized(lock) { clearCacheLocked() }
    }

    private fun clearCacheLocked() {
        for (fr in cachedFrames) fr.bitmap.recycle()
        cachedFrames = emptyList()
        cacheKey = null
        animIdx = 0
        isCurrentAnimated = false
    }

    override fun render(width: Int, height: Int): Bitmap = synchronized(lock) {
        if (files.isEmpty()) {
            val bmp = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
            val c = Canvas(bmp)
            c.drawColor(Color.rgb(18, 22, 36))
            c.drawText("電子相簿尚無照片", width / 2f, height / 2f - 4f, makeTextPaint(12f, Color.rgb(255, 175, 130), true, Paint.Align.CENTER))
            c.drawText("請匯入相片 / GIF / APNG", width / 2f, height / 2f + 14f, makeTextPaint(9.5f, Color.rgb(160, 175, 200), false, Paint.Align.CENTER))
            return bmp
        }

        val activePool = files.filter { it.name in selectedNames }.ifEmpty { files }
        if (autoPlay && activePool.size > 1) {
            val now = SystemClock.uptimeMillis()
            if (now - lastSwitchTs >= intervalMs) {
                currentIndex = (currentIndex + 1) % activePool.size
                lastSwitchTs = now
                clearCacheLocked()
            }
        }
        val targetFile = activePool[currentIndex % activePool.size]
        val key = "${targetFile.name}:$width:$height:$fitMode"
        if (cacheKey != key) {
            clearCacheLocked()
            cachedFrames = try {
                AnimatedMediaDecoder.decodeToDisplayFrames(targetFile, width, height, fitMode, maxFrames = 50)
            } catch (_: Exception) {
                emptyList()
            }
            cacheKey = key
            animIdx = 0
            isCurrentAnimated = cachedFrames.size > 1
        }
        if (cachedFrames.isEmpty()) {
            val bmp = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
            Canvas(bmp).drawColor(Color.BLACK)
            return bmp
        }
        val fr = cachedFrames[animIdx % cachedFrames.size]
        animIdx++
        fr.bitmap.copy(Bitmap.Config.ARGB_8888, false)
    }
}
