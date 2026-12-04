package com.ohlala.sidescreen.widgets

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.os.SystemClock
import com.ohlala.sidescreen.service.WatchItem
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.util.Locale
import kotlin.math.abs

data class Candle(val open: Double, val high: Double, val low: Double, val close: Double)
data class QuoteSnapshot(
    val symbol: String,
    val name: String,
    val price: Double,
    val changePct: Double,
    val candles: List<Candle>,
    val updatedAt: Long = SystemClock.uptimeMillis()
)

/**
 * 6. Stock & Crypto Market Widget (Yahoo Finance TW/JP/US + Binance Crypto, 8 timeframes).
 * Only polls network while active to save battery!
 */
class MarketWidget(
    initialWatchlist: List<WatchItem>,
    var twColors: Boolean = true,
    var showChart: Boolean = true,
    var timeframe: String = "15m",
    var cycleEnabled: Boolean = true,
    var cycleMs: Long = 12_000L
) : DisplayWidget {

    companion object {
        val TIMEFRAMES = listOf("1s", "1m", "15m", "2h", "4h", "1d", "1w", "1M")

        fun resolveQuickSymbol(raw: String): WatchItem {
            val q = raw.trim().uppercase(Locale.US)
            if (q.matches(Regex("^\\d{4,6}$"))) {
                // Common JP stock check (e.g. 8136 Sanrio) vs TW stock
                return if (q == "8136" || q == "7203" || q == "6758" || q == "9984" || q == "7974") {
                    WatchItem("$q.T", q, true)
                } else {
                    WatchItem("$q.TW", q, true)
                }
            }
            if (q in setOf("BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "ADA", "AVAX")) {
                return WatchItem("$q-USD", q, true)
            }
            return WatchItem(q, q, true)
        }
    }

    override val name = "market"
    override val refreshIntervalMs: Long
        get() = if (timeframe == "1s") 1000L else 1500L

    private val lock = Any()
    private val watchlist = initialWatchlist.toMutableList()
    private val cache = mutableMapOf<String, QuoteSnapshot>()
    private var activeIndex = 0
    private var lastCycleTs = SystemClock.uptimeMillis()
    @Volatile private var active = false
    @Volatile private var stopFetcher = false
    private var fetchThread: Thread? = null

    fun getWatchlist(): List<WatchItem> = synchronized(lock) { watchlist.map { it.copy() } }

    fun setWatchlist(items: List<WatchItem>) = synchronized(lock) {
        watchlist.clear()
        watchlist.addAll(items)
        if (activeIndex >= watchlist.size) activeIndex = 0
    }

    fun selectIndex(idx: Int) = synchronized(lock) {
        if (watchlist.isNotEmpty()) {
            activeIndex = idx.coerceIn(0, watchlist.size - 1)
            lastCycleTs = SystemClock.uptimeMillis()
        }
    }

    fun clearCache() = synchronized(lock) { cache.clear() }

    override fun setActive(active: Boolean) {
        this.active = active
        if (active && (fetchThread == null || !fetchThread!!.isAlive)) {
            stopFetcher = false
            fetchThread = Thread({ fetchLoop() }, "SideScreen-Market").apply {
                isDaemon = true
                start()
            }
        }
    }

    override fun cleanup() {
        active = false
        stopFetcher = true
    }

    private fun fetchLoop() {
        while (!stopFetcher) {
            if (!active) {
                SystemClock.sleep(1000)
                continue
            }
            val item = synchronized(lock) {
                if (watchlist.isEmpty()) null else watchlist[activeIndex % watchlist.size]
            }
            if (item != null) {
                val tf = timeframe
                val key = "${item.symbol}:$tf"
                val existing = synchronized(lock) { cache[key] }
                val ttl = if (tf == "1s") 1200L else 15_000L
                if (existing == null || SystemClock.uptimeMillis() - existing.updatedAt >= ttl) {
                    val snap = fetchQuote(item, tf)
                    if (snap != null) {
                        synchronized(lock) { cache[key] = snap }
                    }
                }
            }
            SystemClock.sleep(if (timeframe == "1s") 1000L else 3000L)
        }
    }

    private fun fetchQuote(item: WatchItem, tf: String): QuoteSnapshot? {
        return try {
            val sym = item.symbol.uppercase(Locale.US)
            if (sym.endsWith("USDT")) {
                fetchBinance(sym, item.name, tf)
            } else {
                fetchYahoo(sym, item.name, tf)
            }
        } catch (_: Exception) {
            null
        }
    }

    private fun httpGet(urlStr: String): String {
        val conn = URL(urlStr).openConnection() as HttpURLConnection
        conn.connectTimeout = 5000
        conn.readTimeout = 5000
        conn.setRequestProperty("User-Agent", "Mozilla/5.0")
        return conn.inputStream.bufferedReader().use { it.readText() }
    }

    private fun fetchBinance(symbol: String, displayName: String, tf: String): QuoteSnapshot? {
        val interval = when (tf) {
            "1s", "1m", "15m", "2h", "4h", "1d", "1w", "1M" -> tf
            else -> "15m"
        }
        val raw = httpGet("https://api.binance.com/api/v3/klines?symbol=${URLEncoder.encode(symbol, "UTF-8")}&interval=$interval&limit=28")
        val arr = JSONArray(raw)
        if (arr.length() == 0) return null
        val candles = mutableListOf<Candle>()
        for (i in 0 until arr.length()) {
            val row = arr.getJSONArray(i)
            candles.add(Candle(row.getDouble(1), row.getDouble(2), row.getDouble(3), row.getDouble(4)))
        }
        val last = candles.last().close
        val first = candles.first().open
        val pct = if (first != 0.0) (last - first) / first * 100.0 else 0.0
        return QuoteSnapshot(symbol, displayName, last, pct, candles)
    }

    private fun fetchYahoo(symbol: String, displayName: String, tf: String): QuoteSnapshot? {
        val (interval, range) = when (tf) {
            "1s", "1m" -> "1m" to "1d"
            "15m" -> "15m" to "5d"
            "2h", "4h" -> "60m" to "1mo"
            "1d" -> "1d" to "3mo"
            "1w" -> "1wk" to "1y"
            "1M" -> "1mo" to "5y"
            else -> "15m" to "5d"
        }
        val raw = httpGet("https://query1.finance.yahoo.com/v8/finance/chart/${URLEncoder.encode(symbol, "UTF-8")}?interval=$interval&range=$range")
        val root = JSONObject(raw)
        val result = root.getJSONObject("chart").getJSONArray("result").getJSONObject(0)
        val meta = result.getJSONObject("meta")
        val price = meta.optDouble("regularMarketPrice", 0.0)
        val prevClose = meta.optDouble("chartPreviousClose", meta.optDouble("previousClose", price))
        val pct = if (prevClose > 0.0) (price - prevClose) / prevClose * 100.0 else 0.0

        val quote = result.getJSONObject("indicators").getJSONArray("quote").getJSONObject(0)
        val opens = quote.optJSONArray("open")
        val highs = quote.optJSONArray("high")
        val lows = quote.optJSONArray("low")
        val closes = quote.optJSONArray("close")
        val rawCandles = mutableListOf<Candle>()
        if (opens != null && highs != null && lows != null && closes != null) {
            for (i in 0 until closes.length()) {
                if (opens.isNull(i) || highs.isNull(i) || lows.isNull(i) || closes.isNull(i)) continue
                rawCandles.add(Candle(opens.getDouble(i), highs.getDouble(i), lows.getDouble(i), closes.getDouble(i)))
            }
        }
        val finalCandles = when (tf) {
            "2h" -> mergeCandles(rawCandles, 2)
            "4h" -> mergeCandles(rawCandles, 4)
            else -> rawCandles
        }.takeLast(26)

        val resolvedPrice = if (price > 0.0) price else (finalCandles.lastOrNull()?.close ?: 0.0)
        return QuoteSnapshot(symbol, displayName, resolvedPrice, pct, finalCandles)
    }

    private fun mergeCandles(src: List<Candle>, groupSize: Int): List<Candle> {
        val out = mutableListOf<Candle>()
        var i = 0
        while (i < src.size) {
            val end = minOf(src.size, i + groupSize)
            val sub = src.subList(i, end)
            out.add(Candle(sub.first().open, sub.maxOf { it.high }, sub.minOf { it.low }, sub.last().close))
            i = end
        }
        return out
    }

    private fun fmtPrice(p: Double): String = when {
        p >= 10000 -> String.format(Locale.US, "%,.0f", p)
        p >= 100 -> String.format(Locale.US, "%.2f", p)
        p >= 1 -> String.format(Locale.US, "%.2f", p)
        else -> String.format(Locale.US, "%.4f", p)
    }

    override fun render(width: Int, height: Int): Bitmap {
        val (item, snap) = synchronized(lock) {
            val selectedPool = watchlist.withIndex().filter { it.value.selected }
            if (cycleEnabled && selectedPool.size > 1) {
                val now = SystemClock.uptimeMillis()
                if (now - lastCycleTs >= cycleMs) {
                    val pos = selectedPool.indexOfFirst { it.index == activeIndex }
                    activeIndex = selectedPool[(pos + 1) % selectedPool.size].index
                    lastCycleTs = now
                }
            }
            val cur = if (watchlist.isEmpty()) null else watchlist[activeIndex % watchlist.size]
            val q = if (cur != null) cache["${cur.symbol}:$timeframe"] else null
            cur to q
        }

        val bmp = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        c.drawColor(Color.rgb(10, 12, 20))
        if (item == null) {
            c.drawText("請新增追蹤標的", width / 2f, height / 2f, makeTextPaint(12f, Color.WHITE, true, Paint.Align.CENTER))
            return bmp
        }

        val up = (snap?.changePct ?: 0.0) >= 0.0
        val upCol = if (twColors) Color.rgb(255, 86, 114) else Color.rgb(66, 224, 158)
        val dnCol = if (twColors) Color.rgb(66, 224, 158) else Color.rgb(255, 86, 114)
        val trendCol = if (up) upCol else dnCol
        val pctStr = if (snap != null) String.format(Locale.US, "%+.2f%%", snap.changePct) else "--"
        val priceStr = if (snap != null && snap.price > 0) fmtPrice(snap.price) else "載入中..."

        if (height > width) {
            // Portrait 80x160
            c.drawText(item.name.take(7), 5f, 15f, makeTextPaint(11f, Color.WHITE, true))
            c.drawText("[$timeframe]", width - 5f, 15f, makeTextPaint(8.5f, Color.rgb(148, 163, 184), false, Paint.Align.RIGHT))
            c.drawText(priceStr, 5f, 40f, makeTextPaint(if (priceStr.length > 7) 14f else 18f, Color.WHITE, true))
            c.drawText(pctStr, 5f, 56f, makeTextPaint(12f, trendCol, true))
            if (showChart && snap != null && snap.candles.isNotEmpty()) {
                drawCandles(c, snap.candles, 4f, 66f, width - 4f, height - 6f, upCol, dnCol)
            }
            return bmp
        }

        // Landscape 160x80
        c.drawText(item.name.take(9), 6f, 14f, makeTextPaint(11f, Color.rgb(235, 240, 250), true))
        c.drawText(pctStr, width - 6f, 14f, makeTextPaint(11f, trendCol, true, Paint.Align.RIGHT))

        if (!showChart) {
            val sz = if (priceStr.length > 8) 22f else 28f
            c.drawText(priceStr, width / 2f, 52f, makeTextPaint(sz, trendCol, true, Paint.Align.CENTER))
            c.drawText("${item.symbol}  [$timeframe]", width / 2f, 72f, makeTextPaint(9.5f, Color.rgb(148, 163, 184), false, Paint.Align.CENTER))
        } else {
            val sz = if (priceStr.length > 8) 15f else 18f
            c.drawText(priceStr, 6f, 33f, makeTextPaint(sz, Color.WHITE, true))
            c.drawText("[$timeframe]", width - 6f, 31f, makeTextPaint(9f, Color.rgb(148, 163, 184), false, Paint.Align.RIGHT))
            if (snap != null && snap.candles.isNotEmpty()) {
                drawCandles(c, snap.candles, 6f, 38f, width - 6f, height - 5f, upCol, dnCol)
            }
        }
        return bmp
    }

    private fun drawCandles(c: Canvas, candles: List<Candle>, x0: Float, y0: Float, x1: Float, y1: Float, upCol: Int, dnCol: Int) {
        val hi = candles.maxOf { it.high }
        val lo = candles.minOf { it.low }
        val span = (hi - lo).let { if (abs(it) < 1e-9) 1.0 else it }
        val stepX = (x1 - x0) / candles.size.coerceAtLeast(1)
        val bodyW = (stepX * 0.65f).coerceIn(2f, 6f)
        val p = Paint(Paint.ANTI_ALIAS_FLAG)
        for ((i, k) in candles.withIndex()) {
            val cx = x0 + stepX * i + stepX / 2f
            val col = if (k.close >= k.open) upCol else dnCol
            p.color = col
            p.strokeWidth = 1f
            val yHi = y1 - ((k.high - lo) / span * (y1 - y0)).toFloat()
            val yLo = y1 - ((k.low - lo) / span * (y1 - y0)).toFloat()
            val yOp = y1 - ((k.open - lo) / span * (y1 - y0)).toFloat()
            val yCl = y1 - ((k.close - lo) / span * (y1 - y0)).toFloat()
            c.drawLine(cx, yHi, cx, yLo, p)
            val top = minOf(yOp, yCl)
            val bot = maxOf(yOp, yCl).coerceAtLeast(top + 1.5f)
            c.drawRect(cx - bodyW / 2f, top, cx + bodyW / 2f, bot, p)
        }
    }
}
