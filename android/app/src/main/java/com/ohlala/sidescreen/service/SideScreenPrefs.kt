package com.ohlala.sidescreen.service

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

data class WatchItem(val symbol: String, val name: String, var selected: Boolean = true)
data class AlarmItem(val id: String, val time: String, val text: String, var enabled: Boolean = true, val repeat: Boolean = true)

class SideScreenPrefs(context: Context) {
    private val prefs = context.getSharedPreferences("sidescreen_prefs", Context.MODE_PRIVATE)
    val ambientDir = File(context.filesDir, "ambient").apply { mkdirs() }
    val albumDir = File(context.filesDir, "album").apply { mkdirs() }

    var activeMode: String
        get() = prefs.getString("active_mode", "system") ?: "system"
        set(v) = prefs.edit().putString("active_mode", v).apply()

    var rotateDeg: Int
        get() = prefs.getInt("rotate_deg", 180)
        set(v) = prefs.edit().putInt("rotate_deg", v).apply()

    var autoRotate: Boolean
        get() = prefs.getBoolean("auto_rotate", false)
        set(v) = prefs.edit().putBoolean("auto_rotate", v).apply()

    var rotateIntervalSec: Int
        get() = prefs.getInt("rotate_interval_s", 10).coerceAtLeast(3)
        set(v) = prefs.edit().putInt("rotate_interval_s", v.coerceAtLeast(3)).apply()

    var touchEnabled: Boolean
        get() = prefs.getBoolean("touch_enabled", true)
        set(v) = prefs.edit().putBoolean("touch_enabled", v).apply()

    var lowPowerMode: Boolean
        get() = prefs.getBoolean("low_power_mode", true)
        set(v) = prefs.edit().putBoolean("low_power_mode", v).apply()

    var clockTheme: String
        get() = prefs.getString("clock_theme", "cyberpunk") ?: "cyberpunk"
        set(v) = prefs.edit().putString("clock_theme", v).apply()

    var ambientSource: String
        get() = prefs.getString("ambient_source", "sakura") ?: "sakura"
        set(v) = prefs.edit().putString("ambient_source", v).apply()

    var ambientAutoPlay: Boolean
        get() = prefs.getBoolean("ambient_auto_play", false)
        set(v) = prefs.edit().putBoolean("ambient_auto_play", v).apply()

    var ambientIntervalSec: Int
        get() = prefs.getInt("ambient_interval_s", 15).coerceAtLeast(3)
        set(v) = prefs.edit().putInt("ambient_interval_s", v.coerceAtLeast(3)).apply()

    var ambientFit: String
        get() = prefs.getString("ambient_fit", "cover") ?: "cover"
        set(v) = prefs.edit().putString("ambient_fit", v).apply()

    var ambientSelected: MutableSet<String>
        get() = (prefs.getStringSet("ambient_selected", setOf("sakura", "night_warm", "night_breath")) ?: emptySet()).toMutableSet()
        set(v) = prefs.edit().putStringSet("ambient_selected", v).apply()

    var albumAutoPlay: Boolean
        get() = prefs.getBoolean("album_auto_play", true)
        set(v) = prefs.edit().putBoolean("album_auto_play", v).apply()

    var albumIntervalSec: Int
        get() = prefs.getInt("album_interval_s", 5).coerceAtLeast(2)
        set(v) = prefs.edit().putInt("album_interval_s", v.coerceAtLeast(2)).apply()

    var albumFit: String
        get() = prefs.getString("album_fit", "cover") ?: "cover"
        set(v) = prefs.edit().putString("album_fit", v).apply()

    var albumSelected: MutableSet<String>
        get() = (prefs.getStringSet("album_selected", emptySet()) ?: emptySet()).toMutableSet()
        set(v) = prefs.edit().putStringSet("album_selected", v).apply()

    var twColors: Boolean
        get() = prefs.getBoolean("tw_colors", true)
        set(v) = prefs.edit().putBoolean("tw_colors", v).apply()

    var marketShowChart: Boolean
        get() = prefs.getBoolean("market_show_chart", true)
        set(v) = prefs.edit().putBoolean("market_show_chart", v).apply()

    var marketTimeframe: String
        get() = prefs.getString("market_timeframe", "15m") ?: "15m"
        set(v) = prefs.edit().putString("market_timeframe", v).apply()

    var marketCycle: Boolean
        get() = prefs.getBoolean("market_cycle", true)
        set(v) = prefs.edit().putBoolean("market_cycle", v).apply()

    var marketCycleSec: Int
        get() = prefs.getInt("market_cycle_s", 12).coerceAtLeast(3)
        set(v) = prefs.edit().putInt("market_cycle_s", v.coerceAtLeast(3)).apply()

    var activeSymbolIdx: Int
        get() = prefs.getInt("active_symbol_idx", 0)
        set(v) = prefs.edit().putInt("active_symbol_idx", v).apply()

    var noticeHeader: String
        get() = prefs.getString("notice_header", "NOTICE") ?: "NOTICE"
        set(v) = prefs.edit().putString("notice_header", v).apply()

    var noticeMessage: String
        get() = prefs.getString("notice_message", "SideScreen Ready!\n輕觸右側感應區可切換畫面") ?: ""
        set(v) = prefs.edit().putString("notice_message", v).apply()

    fun loadWatchlist(): MutableList<WatchItem> {
        val raw = prefs.getString("watchlist_json", null)
        if (raw.isNullOrBlank()) {
            return mutableListOf(
                WatchItem("BTC-USD", "Bitcoin", true),
                WatchItem("0050.TW", "元大台灣50", true),
                WatchItem("8136.T", "三麗鷗", true),
                WatchItem("NVDA", "NVIDIA", true)
            )
        }
        val list = mutableListOf<WatchItem>()
        try {
            val arr = JSONArray(raw)
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                list.add(WatchItem(o.getString("symbol"), o.optString("name", o.getString("symbol")), o.optBoolean("selected", true)))
            }
        } catch (_: Exception) {}
        return list
    }

    fun saveWatchlist(list: List<WatchItem>) {
        val arr = JSONArray()
        for (item in list) {
            arr.put(JSONObject().apply {
                put("symbol", item.symbol)
                put("name", item.name)
                put("selected", item.selected)
            })
        }
        prefs.edit().putString("watchlist_json", arr.toString()).apply()
    }

    fun loadAlarms(): MutableList<AlarmItem> {
        val raw = prefs.getString("alarms_json", null) ?: return mutableListOf()
        val list = mutableListOf<AlarmItem>()
        try {
            val arr = JSONArray(raw)
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                list.add(
                    AlarmItem(
                        id = o.getString("id"),
                        time = o.getString("time"),
                        text = o.optString("text", "時間到！"),
                        enabled = o.optBoolean("enabled", true),
                        repeat = o.optBoolean("repeat", true)
                    )
                )
            }
        } catch (_: Exception) {}
        return list
    }

    fun saveAlarms(list: List<AlarmItem>) {
        val arr = JSONArray()
        for (a in list) {
            arr.put(JSONObject().apply {
                put("id", a.id)
                put("time", a.time)
                put("text", a.text)
                put("enabled", a.enabled)
                put("repeat", a.repeat)
            })
        }
        prefs.edit().putString("alarms_json", arr.toString()).apply()
    }
}
