package com.ohlala.sidescreen.media

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Movie
import android.graphics.Paint
import android.graphics.PorterDuff
import android.graphics.PorterDuffXfermode
import android.graphics.Rect
import android.graphics.RectF
import android.net.Uri
import android.provider.OpenableColumns
import java.io.ByteArrayOutputStream
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.CRC32

data class AnimFrame(val bitmap: Bitmap, val delayMs: Int)

/**
 * Ultra-lightweight pure-Kotlin decoder for GIF, APNG, and static images (PNG/JPG/WebP).
 * Zero ffmpeg, zero heavy third-party libraries — designed for tiny APK & low battery usage.
 */
object AnimatedMediaDecoder {

    private val PNG_SIG = byteArrayOf(
        0x89.toByte(), 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A
    )

    fun isAnimatedExt(name: String): Boolean {
        val low = name.lowercase()
        return low.endsWith(".gif") || low.endsWith(".apng") || low.endsWith(".png")
    }

    fun queryDisplayName(context: Context, uri: Uri): String {
        context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
            if (c.moveToFirst()) {
                val name = c.getString(0)
                if (!name.isNullOrBlank()) return name
            }
        }
        return "media_${System.currentTimeMillis()}"
    }

    /**
     * Copy user-selected photo / GIF / APNG into app-private folder preserving original aspect ratio.
     */
    fun importFile(
        context: Context,
        uri: Uri,
        destDir: File,
        allowStaticPhotos: Boolean
    ): File {
        destDir.mkdirs()
        val rawName = queryDisplayName(context, uri)
        val dot = rawName.lastIndexOf('.')
        var ext = if (dot > 0) rawName.substring(dot).lowercase() else ""
        val mime = context.contentResolver.getType(uri)?.lowercase() ?: ""
        if (ext.isEmpty()) {
            ext = when {
                mime.contains("gif") -> ".gif"
                mime.contains("apng") -> ".apng"
                mime.contains("png") -> ".png"
                mime.contains("webp") -> ".webp"
                else -> ".jpg"
            }
        }
        val bytes = context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
            ?: throw IllegalStateException("無法讀取所選檔案")

        val isGif = bytes.size >= 6 && bytes[0] == 'G'.code.toByte() && bytes[1] == 'I'.code.toByte() && bytes[2] == 'F'.code.toByte()
        val isApng = isApngBytes(bytes)

        if (!allowStaticPhotos && !isGif && !isApng) {
            throw IllegalArgumentException("動態氛圍僅支援匯入 GIF 或 APNG 動圖檔（輕量省電版已移除影片轉檔）")
        }

        val finalExt = when {
            isGif -> ".gif"
            isApng -> ".apng"
            ext in setOf(".png", ".jpg", ".jpeg", ".webp", ".bmp") -> ext
            else -> ".png"
        }
        val stem = (if (dot > 0) rawName.substring(0, dot) else rawName)
            .replace(Regex("[^a-zA-Z0-9\\u4e00-\\u9fff_-]"), "_")
            .take(32)
            .ifEmpty { "media" }

        var dst = File(destDir, "$stem$finalExt")
        var idx = 1
        while (dst.exists()) {
            dst = File(destDir, "${stem}_$idx$finalExt")
            idx++
        }
        dst.writeBytes(bytes)
        return dst
    }

    fun isApngBytes(bytes: ByteArray): Boolean {
        if (bytes.size < 33) return false
        for (i in 0 until 8) if (bytes[i] != PNG_SIG[i]) return false
        var pos = 8
        while (pos + 12 <= bytes.size) {
            val len = readIntBE(bytes, pos)
            val type = String(bytes, pos + 4, 4, Charsets.US_ASCII)
            if (type == "acTL") return true
            if (type == "IDAT" || type == "IEND") return false
            pos += 12 + len
        }
        return false
    }

    /**
     * Decode a stored file into display-sized RGB frames (already scaled to cover/contain).
     */
    fun decodeToDisplayFrames(
        file: File,
        targetW: Int,
        targetH: Int,
        fitMode: String,
        maxFrames: Int = 55
    ): List<AnimFrame> {
        val bytes = file.readBytes()
        if (bytes.size >= 6 && bytes[0] == 'G'.code.toByte() && bytes[1] == 'I'.code.toByte() && bytes[2] == 'F'.code.toByte()) {
            return decodeGif(bytes, targetW, targetH, fitMode, maxFrames)
        }
        if (isApngBytes(bytes)) {
            val frames = decodeApng(bytes, targetW, targetH, fitMode, maxFrames)
            if (frames.isNotEmpty()) return frames
        }
        // Static image fallback (JPG / PNG / WebP / BMP)
        val opts = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, opts)
        var sample = 1
        while (opts.outWidth / (sample * 2) >= targetW * 2 && opts.outHeight / (sample * 2) >= targetH * 2) {
            sample *= 2
        }
        val decOpts = BitmapFactory.Options().apply { inSampleSize = sample }
        val bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.size, decOpts) ?: return emptyList()
        val fitted = fitBitmap(bmp, targetW, targetH, fitMode)
        if (fitted !== bmp) bmp.recycle()
        return listOf(AnimFrame(fitted, 1000))
    }

    @Suppress("DEPRECATION")
    private fun decodeGif(
        bytes: ByteArray,
        targetW: Int,
        targetH: Int,
        fitMode: String,
        maxFrames: Int
    ): List<AnimFrame> {
        val movie = Movie.decodeByteArray(bytes, 0, bytes.size) ?: return emptyList()
        val mw = movie.width()
        val mh = movie.height()
        if (mw <= 0 || mh <= 0) return emptyList()
        val duration = movie.duration().let { if (it <= 0) 1000 else it }
        val stepMs = maxOf(100, duration / maxFrames)
        val frameCount = minOf(maxFrames, maxOf(1, duration / stepMs))
        val raw = Bitmap.createBitmap(mw, mh, Bitmap.Config.ARGB_8888)
        val rawCanvas = Canvas(raw)
        val out = ArrayList<AnimFrame>(frameCount)
        for (i in 0 until frameCount) {
            val t = (i * stepMs) % duration
            rawCanvas.drawColor(Color.BLACK, PorterDuff.Mode.SRC)
            movie.setTime(t)
            movie.draw(rawCanvas, 0f, 0f)
            out.add(AnimFrame(fitBitmap(raw, targetW, targetH, fitMode), stepMs))
        }
        raw.recycle()
        return out
    }

    /**
     * Pure-Kotlin APNG parser & frame compositor (acTL / fcTL / IDAT / fdAT).
     */
    private fun decodeApng(
        bytes: ByteArray,
        targetW: Int,
        targetH: Int,
        fitMode: String,
        maxFrames: Int
    ): List<AnimFrame> {
        var pos = 8
        var ihdrData: ByteArray? = null
        val sharedChunks = mutableListOf<Pair<String, ByteArray>>() // PLTE, tRNS, etc.
        var canvasW = 0
        var canvasH = 0

        data class FcTL(
            val w: Int, val h: Int, val x: Int, val y: Int,
            val delayNum: Int, val delayDen: Int,
            val disposeOp: Int, val blendOp: Int
        )

        var currentFctl: FcTL? = null
        val frameDataList = mutableListOf<Pair<FcTL, ByteArrayOutputStream>>()

        while (pos + 12 <= bytes.size) {
            val len = readIntBE(bytes, pos)
            if (len < 0 || pos + 12 + len > bytes.size) break
            val type = String(bytes, pos + 4, 4, Charsets.US_ASCII)
            val dataStart = pos + 8
            when (type) {
                "IHDR" -> {
                    ihdrData = bytes.copyOfRange(dataStart, dataStart + len)
                    canvasW = readIntBE(ihdrData, 0)
                    canvasH = readIntBE(ihdrData, 4)
                }
                "PLTE", "tRNS", "gAMA", "sRGB" -> {
                    sharedChunks.add(type to bytes.copyOfRange(dataStart, dataStart + len))
                }
                "fcTL" -> {
                    val f = FcTL(
                        w = readIntBE(bytes, dataStart + 4),
                        h = readIntBE(bytes, dataStart + 8),
                        x = readIntBE(bytes, dataStart + 12),
                        y = readIntBE(bytes, dataStart + 16),
                        delayNum = readShortBE(bytes, dataStart + 20),
                        delayDen = readShortBE(bytes, dataStart + 22),
                        disposeOp = bytes[dataStart + 24].toInt() and 0xFF,
                        blendOp = bytes[dataStart + 25].toInt() and 0xFF
                    )
                    currentFctl = f
                    frameDataList.add(f to ByteArrayOutputStream())
                }
                "IDAT" -> {
                    if (currentFctl != null && frameDataList.isNotEmpty()) {
                        writeChunk(frameDataList.last().second, "IDAT", bytes, dataStart, len)
                    }
                }
                "fdAT" -> {
                    if (currentFctl != null && frameDataList.isNotEmpty() && len > 4) {
                        // Strip 4-byte sequence_number and re-emit as IDAT
                        writeChunk(frameDataList.last().second, "IDAT", bytes, dataStart + 4, len - 4)
                    }
                }
                "IEND" -> break
            }
            pos += 12 + len
        }

        val baseIhdr = ihdrData ?: return emptyList()
        if (canvasW <= 0 || canvasH <= 0 || frameDataList.isEmpty()) return emptyList()

        val compBmp = Bitmap.createBitmap(canvasW, canvasH, Bitmap.Config.ARGB_8888)
        val compCanvas = Canvas(compBmp)
        val clearPaint = Paint().apply { xfermode = PorterDuffXfermode(PorterDuff.Mode.CLEAR) }
        val srcPaint = Paint().apply { xfermode = PorterDuffXfermode(PorterDuff.Mode.SRC) }
        val overPaint = Paint(Paint.ANTI_ALIAS_FLAG)

        val step = maxOf(1, frameDataList.size / maxFrames)
        val result = ArrayList<AnimFrame>()

        for ((idx, pair) in frameDataList.withIndex()) {
            val (fctl, idatStream) = pair
            val prevSnapshot = if (fctl.disposeOp == 2) compBmp.copy(Bitmap.Config.ARGB_8888, false) else null

            // Assemble standalone PNG for this frame
            val pngOut = ByteArrayOutputStream()
            pngOut.write(PNG_SIG)
            val frameIhdr = baseIhdr.copyOf()
            writeIntBE(frameIhdr, 0, fctl.w)
            writeIntBE(frameIhdr, 4, fctl.h)
            writeChunk(pngOut, "IHDR", frameIhdr, 0, frameIhdr.size)
            for ((t, d) in sharedChunks) {
                writeChunk(pngOut, t, d, 0, d.size)
            }
            pngOut.write(idatStream.toByteArray())
            writeChunk(pngOut, "IEND", ByteArray(0), 0, 0)

            val pngBytes = pngOut.toByteArray()
            val frameBmp = BitmapFactory.decodeByteArray(pngBytes, 0, pngBytes.size)
            if (frameBmp != null) {
                val paint = if (fctl.blendOp == 0) srcPaint else overPaint
                compCanvas.drawBitmap(frameBmp, fctl.x.toFloat(), fctl.y.toFloat(), paint)
                frameBmp.recycle()
            }

            if (idx % step == 0 && result.size < maxFrames) {
                val den = if (fctl.delayDen == 0) 100 else fctl.delayDen
                val delayMs = ((fctl.delayNum * 1000) / den).coerceIn(70, 500) * step
                result.add(AnimFrame(fitBitmap(compBmp, targetW, targetH, fitMode), delayMs))
            }

            when (fctl.disposeOp) {
                1 -> compCanvas.drawRect(
                    fctl.x.toFloat(), fctl.y.toFloat(),
                    (fctl.x + fctl.w).toFloat(), (fctl.y + fctl.h).toFloat(),
                    clearPaint
                )
                2 -> if (prevSnapshot != null) {
                    compCanvas.drawBitmap(prevSnapshot, 0f, 0f, srcPaint)
                    prevSnapshot.recycle()
                }
            }
            prevSnapshot?.recycle()
        }
        compBmp.recycle()
        return result
    }

    fun fitBitmap(src: Bitmap, targetW: Int, targetH: Int, fitMode: String): Bitmap {
        val out = Bitmap.createBitmap(targetW, targetH, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(out)
        canvas.drawColor(Color.BLACK)
        val sw = src.width.toFloat()
        val sh = src.height.toFloat()
        val tw = targetW.toFloat()
        val th = targetH.toFloat()
        val paint = Paint(Paint.FILTER_BITMAP_FLAG or Paint.ANTI_ALIAS_FLAG)

        if (fitMode == "contain") {
            val scale = minOf(tw / sw, th / sh)
            val dw = sw * scale
            val dh = sh * scale
            val left = (tw - dw) / 2f
            val top = (th - dh) / 2f
            canvas.drawBitmap(src, null, RectF(left, top, left + dw, top + dh), paint)
        } else {
            val scale = maxOf(tw / sw, th / sh)
            val cropW = (tw / scale).toInt().coerceAtLeast(1)
            val cropH = (th / scale).toInt().coerceAtLeast(1)
            val left = ((src.width - cropW) / 2).coerceAtLeast(0)
            val top = ((src.height - cropH) / 2).coerceAtLeast(0)
            canvas.drawBitmap(src, Rect(left, top, left + cropW, top + cropH), Rect(0, 0, targetW, targetH), paint)
        }
        return out
    }

    private fun readIntBE(b: ByteArray, off: Int): Int =
        ByteBuffer.wrap(b, off, 4).order(ByteOrder.BIG_ENDIAN).int

    private fun readShortBE(b: ByteArray, off: Int): Int =
        ((b[off].toInt() and 0xFF) shl 8) or (b[off + 1].toInt() and 0xFF)

    private fun writeIntBE(b: ByteArray, off: Int, v: Int) {
        b[off] = ((v ushr 24) and 0xFF).toByte()
        b[off + 1] = ((v ushr 16) and 0xFF).toByte()
        b[off + 2] = ((v ushr 8) and 0xFF).toByte()
        b[off + 3] = (v and 0xFF).toByte()
    }

    private fun writeChunk(out: ByteArrayOutputStream, type: String, data: ByteArray, off: Int, len: Int) {
        val hdr = ByteArray(8)
        writeIntBE(hdr, 0, len)
        val tBytes = type.toByteArray(Charsets.US_ASCII)
        System.arraycopy(tBytes, 0, hdr, 4, 4)
        out.write(hdr)
        if (len > 0) out.write(data, off, len)
        val crc = CRC32()
        crc.update(tBytes)
        if (len > 0) crc.update(data, off, len)
        val crcBytes = ByteArray(4)
        writeIntBE(crcBytes, 0, crc.value.toInt())
        out.write(crcBytes)
    }
}
