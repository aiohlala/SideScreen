package com.ohlala.sidescreen.usb

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.hardware.usb.UsbInterface
import android.hardware.usb.UsbManager
import android.os.SystemClock
import java.util.Arrays

/**
 * Pure native Android UsbManager driver for MSN01 (VID 0x1A86 / PID 0xFE0C) 0.96" USB CDC display.
 *
 * Hardware Safety Rules:
 * - Strictly writes to volatile display GRAM only (NEVER touches onboard SPI Flash).
 * - Uses 60-byte (10 x 6-byte command) USB FS bulk transfers so no 6-byte command straddles
 *   the CH32x035 64-byte USB endpoint boundary.
 */
class Msn01UsbDriver(context: Context) {

    companion object {
        const val VID = 0x1A86
        const val PID = 0xFE0C
        const val PHYS_WIDTH = 160
        const val PHYS_HEIGHT = 80

        private val HANDSHAKE_MSNCN = byteArrayOf(0x00, 0x4D, 0x53, 0x4E, 0x43, 0x4E)
        private val CMD_READ_ADC9 = byteArrayOf(0x08, 0x09, 0x00, 0x00, 0x00, 0x00)
        private val CMD_POS = byteArrayOf(0x02, 0x00, 0x00, 0x00, 0x00, 0x00)
        private val CMD_SIZE = byteArrayOf(
            0x02, 0x01,
            ((PHYS_WIDTH shr 8) and 0xFF).toByte(), (PHYS_WIDTH and 0xFF).toByte(),
            ((PHYS_HEIGHT shr 8) and 0xFF).toByte(), (PHYS_HEIGHT and 0xFF).toByte()
        )
        private val CMD_INIT_WRITE = byteArrayOf(0x02, 0x03, 0x07, 0x00, 0x00, 0x00)
    }

    private val usbManager = context.getSystemService(Context.USB_SERVICE) as UsbManager
    private val lock = Any()

    private var connection: UsbDeviceConnection? = null
    private var claimedInterfaces = mutableListOf<UsbInterface>()
    private var epOut: UsbEndpoint? = null
    private var epIn: UsbEndpoint? = null

    @Volatile var isConnected: Boolean = false
        private set
    @Volatile var lastError: String = ""
        private set
    @Volatile var activeDeviceName: String = ""
        private set
    @Volatile var lastFrameMs: Long = 0L
        private set
    @Volatile var adcLast: Int = 0
        private set
    @Volatile var rotateDeg: Int = 180
        private set

    private var adcThreshold: Int = 0
    private var adcFailCount: Int = 0
    private var keyDown: Boolean = false
    private var firstPressTs: Long = 0L
    private var lastIdleCheck: Long = 0L
    private var longFired: Boolean = false

    private var lastFrameHash: Int = 0
    private var hasLastFrameHash: Boolean = false
    private var lastPushTs: Long = 0L

    // Reusable buffers to avoid GC churn on mobile
    private val pixelBuf = IntArray(PHYS_WIDTH * PHYS_HEIGHT)
    private val rgb565Buf = ByteArray(PHYS_WIDTH * PHYS_HEIGHT * 2)
    private val streamBuf = ByteArray(100 * 390)
    private val rxScratch = ByteArray(64)
    private val txChunk60 = ByteArray(60)

    val isPortrait: Boolean
        get() = rotateDeg == 90 || rotateDeg == 270

    val logicalWidth: Int
        get() = if (isPortrait) PHYS_HEIGHT else PHYS_WIDTH

    val logicalHeight: Int
        get() = if (isPortrait) PHYS_WIDTH else PHYS_HEIGHT

    fun setRotation(deg: Int) {
        synchronized(lock) {
            rotateDeg = ((deg % 360) + 360) % 360
            hasLastFrameHash = false
        }
    }

    fun invalidateCache() {
        synchronized(lock) {
            hasLastFrameHash = false
        }
    }

    fun findDevice(): UsbDevice? {
        for (dev in usbManager.deviceList.values) {
            if (dev.vendorId == VID && dev.productId == PID) {
                return dev
            }
        }
        return null
    }

    fun hasPermission(device: UsbDevice): Boolean = usbManager.hasPermission(device)

    fun connect(): Boolean = synchronized(lock) { connectLocked() }

    private fun connectLocked(): Boolean {
        closeLocked()
        val dev = findDevice()
        if (dev == null) {
            lastError = "未偵測到 0.96\" 副屏 (1A86:FE0C)"
            return false
        }
        if (!usbManager.hasPermission(dev)) {
            lastError = "請點擊「連線 USB」授權存取裝置"
            return false
        }

        val conn = usbManager.openDevice(dev)
        if (conn == null) {
            lastError = "無法開啟 USB 裝置連線"
            return false
        }

        var controlIface: UsbInterface? = null
        var dataIface: UsbInterface? = null
        var foundOut: UsbEndpoint? = null
        var foundIn: UsbEndpoint? = null

        for (i in 0 until dev.interfaceCount) {
            val iface = dev.getInterface(i)
            if (iface.interfaceClass == UsbConstants.USB_CLASS_COMM) {
                controlIface = iface
            }
            var tmpOut: UsbEndpoint? = null
            var tmpIn: UsbEndpoint? = null
            for (e in 0 until iface.endpointCount) {
                val ep = iface.getEndpoint(e)
                if (ep.type == UsbConstants.USB_ENDPOINT_XFER_BULK) {
                    if (ep.direction == UsbConstants.USB_DIR_OUT) tmpOut = ep
                    if (ep.direction == UsbConstants.USB_DIR_IN) tmpIn = ep
                }
            }
            if (tmpOut != null && tmpIn != null) {
                dataIface = iface
                foundOut = tmpOut
                foundIn = tmpIn
            }
        }

        if (dataIface == null || foundOut == null || foundIn == null) {
            conn.close()
            lastError = "找不到 USB CDC 傳輸端點"
            return false
        }

        try {
            if (controlIface != null && controlIface != dataIface) {
                if (conn.claimInterface(controlIface, true)) {
                    claimedInterfaces.add(controlIface)
                }
            }
            if (!conn.claimInterface(dataIface, true)) {
                conn.close()
                lastError = "無法佔用 USB 傳輸介面"
                return false
            }
            claimedInterfaces.add(dataIface)

            // CDC-ACM SET_LINE_CODING: 19200 bps, 1 stop bit, no parity, 8 data bits
            val lineCoding = byteArrayOf(
                0x00, 0x4B, 0x00, 0x00, // 19200 LE
                0x00, // 1 stop bit
                0x00, // None parity
                0x08  // 8 data bits
            )
            val ctrlIdx = controlIface?.id ?: 0
            conn.controlTransfer(0x21, 0x20, 0, ctrlIdx, lineCoding, lineCoding.size, 300)
            // CDC-ACM SET_CONTROL_LINE_STATE: DTR=0, RTS=0
            conn.controlTransfer(0x21, 0x22, 0x0000, ctrlIdx, null, 0, 300)

            connection = conn
            epOut = foundOut
            epIn = foundIn
            isConnected = true
            activeDeviceName = dev.productName ?: "CH32x035 USB"

            handshakeLocked()
            calibrateTouchLocked()
            hasLastFrameHash = false
            adcFailCount = 0
            lastError = ""
            return true
        } catch (ex: Exception) {
            lastError = ex.message ?: "USB 連線異常"
            closeLocked()
            return false
        }
    }

    fun disconnect() {
        synchronized(lock) { closeLocked() }
    }

    private fun closeLocked() {
        val conn = connection
        if (conn != null) {
            for (iface in claimedInterfaces) {
                try { conn.releaseInterface(iface) } catch (_: Exception) {}
            }
            try { conn.close() } catch (_: Exception) {}
        }
        claimedInterfaces.clear()
        connection = null
        epOut = null
        epIn = null
        isConnected = false
        activeDeviceName = ""
        hasLastFrameHash = false
    }

    private fun drainRxLocked() {
        val conn = connection ?: return
        val inEp = epIn ?: return
        for (i in 0 until 8) {
            val n = conn.bulkTransfer(inEp, rxScratch, rxScratch.size, 8)
            if (n <= 0) break
        }
    }

    private fun writeBytesLocked(data: ByteArray, length: Int = data.size, timeoutMs: Int = 500): Boolean {
        val conn = connection ?: return false
        val outEp = epOut ?: return false
        val n = conn.bulkTransfer(outEp, data, length, timeoutMs)
        return n == length
    }

    private fun handshakeLocked() {
        drainRxLocked()
        writeBytesLocked(HANDSHAKE_MSNCN)
        SystemClock.sleep(250)
        drainRxLocked()
    }

    private fun readAdc9Locked(): Int {
        val conn = connection ?: return 0
        val inEp = epIn ?: return 0
        try {
            drainRxLocked()
            if (!writeBytesLocked(CMD_READ_ADC9, 6, 200)) {
                throw IllegalStateException("USB 寫入失敗")
            }
            val deadline = SystemClock.uptimeMillis() + 120L
            val buf = ByteArray(16)
            var count = 0
            while (SystemClock.uptimeMillis() < deadline && count < 6) {
                val n = conn.bulkTransfer(inEp, rxScratch, rxScratch.size, 25)
                if (n > 0) {
                    val copy = minOf(n, buf.size - count)
                    System.arraycopy(rxScratch, 0, buf, count, copy)
                    count += copy
                    if (count >= 6) break
                }
            }
            if (count >= 6 && buf[0] == 0x08.toByte() && buf[1] == 0x09.toByte()) {
                adcFailCount = 0
                val v = ((buf[4].toInt() and 0xFF) shl 8) or (buf[5].toInt() and 0xFF)
                adcLast = v
                return v
            }
            adcFailCount++
            if (adcFailCount >= 12) {
                lastError = "裝置無回應，重新連線中"
                closeLocked()
            }
            return 0
        } catch (ex: Exception) {
            lastError = ex.message ?: "USB 連線中斷"
            closeLocked()
            return 0
        }
    }

    private fun calibrateTouchLocked() {
        var sum = 0
        var cnt = 0
        for (i in 0 until 3) {
            val v = readAdc9Locked()
            if (v > 0) {
                sum += v
                cnt++
            }
            SystemClock.sleep(10)
        }
        adcThreshold = if (cnt > 0) maxOf(100, (sum / cnt) - 250) else 0
        keyDown = false
        firstPressTs = 0L
        longFired = false
        lastIdleCheck = SystemClock.uptimeMillis()
    }

    /**
     * Poll hardware capacitive touch area (ADC CH9).
     * Returns "single", "double", "long", or null.
     */
    fun pollTouch(): String? = synchronized(lock) {
        if (!isConnected) return null
        val v = readAdc9Locked()
        if (v <= 0) return null

        val now = SystemClock.uptimeMillis()
        if (adcThreshold <= 0) {
            adcThreshold = maxOf(100, v - 250)
            return null
        }

        if (v < adcThreshold) {
            val c1 = readAdc9Locked()
            val c2 = readAdc9Locked()
            if ((c1 > 0 && c1 > adcThreshold) || (c2 > 0 && c2 > adcThreshold)) {
                return null
            }
            if (adcThreshold - v > 900) {
                adcThreshold = maxOf(100, v - 250)
                return null
            }
            if (!keyDown) {
                keyDown = true
                adcThreshold += 150
                if (firstPressTs > 0L && (now - firstPressTs) < 480L) {
                    firstPressTs = 0L
                    longFired = true
                    return "double"
                }
                firstPressTs = now
                longFired = false
            } else {
                if (!longFired && firstPressTs > 0L && (now - firstPressTs) > 650L) {
                    longFired = true
                    firstPressTs = 0L
                    return "long"
                }
            }
        } else {
            if (keyDown) {
                val c1 = readAdc9Locked()
                if (c1 > 0 && c1 < adcThreshold) return null
                keyDown = false
                adcThreshold = maxOf(100, adcThreshold - 150)
                lastIdleCheck = now
                if (longFired) {
                    longFired = false
                    firstPressTs = 0L
                }
            } else {
                if (firstPressTs > 0L && (now - firstPressTs) >= 420L) {
                    firstPressTs = 0L
                    return "single"
                }
                if ((now - lastIdleCheck) > 2500L) {
                    lastIdleCheck = now
                    if (v - adcThreshold > 290) {
                        adcThreshold = (adcThreshold + v - 250) / 2
                    }
                }
            }
        }
        return null
    }

    private fun preparePhysicalBitmap(logical: Bitmap): Bitmap {
        val deg = rotateDeg
        if (deg == 0 && logical.width == PHYS_WIDTH && logical.height == PHYS_HEIGHT) {
            return logical
        }
        val out = Bitmap.createBitmap(PHYS_WIDTH, PHYS_HEIGHT, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(out)
        canvas.drawColor(Color.BLACK)
        val m = Matrix()
        // Pillow rotate(deg) is counter-clockwise; Android Matrix.postRotate is clockwise (-deg)
        m.postTranslate(-logical.width / 2f, -logical.height / 2f)
        if (deg != 0) {
            m.postRotate(-deg.toFloat())
        }
        m.postTranslate(PHYS_WIDTH / 2f, PHYS_HEIGHT / 2f)
        canvas.drawBitmap(logical, m, null)
        return out
    }

    private fun convertBitmapToRgb565Be(phys: Bitmap) {
        phys.getPixels(pixelBuf, 0, PHYS_WIDTH, 0, 0, PHYS_WIDTH, PHYS_HEIGHT)
        var dst = 0
        for (i in pixelBuf.indices) {
            val c = pixelBuf[i]
            val r = (c shr 16) and 0xFF
            val g = (c shr 8) and 0xFF
            val b = c and 0xFF
            rgb565Buf[dst++] = ((r and 0xF8) or (g shr 5)).toByte()
            rgb565Buf[dst++] = (((g and 0x1C) shl 3) or (b shr 3)).toByte()
        }
    }

    private fun sendCmdWaitAckLocked(cmd: ByteArray, timeoutMs: Long = 1200L): Boolean {
        val conn = connection ?: return false
        val inEp = epIn ?: return false
        drainRxLocked()
        if (!writeBytesLocked(cmd, cmd.size, 300)) return false
        val deadline = SystemClock.uptimeMillis() + timeoutMs
        val buf = ByteArray(16)
        var count = 0
        while (SystemClock.uptimeMillis() < deadline) {
            val n = conn.bulkTransfer(inEp, rxScratch, rxScratch.size, 40)
            if (n > 0) {
                val copy = minOf(n, buf.size - count)
                System.arraycopy(rxScratch, 0, buf, count, copy)
                count += copy
                if (count >= 2) {
                    return buf[0] == cmd[0] && buf[1] == cmd[1]
                }
            }
        }
        return false
    }

    private fun pushRgb565Locked(): Boolean {
        if (!writeBytesLocked(CMD_POS, 6, 300)) return false
        if (!writeBytesLocked(CMD_SIZE, 6, 300)) return false
        if (!sendCmdWaitAckLocked(CMD_INIT_WRITE, 1200L)) return false

        // Build 100 x 390B chunk packets into reusable streamBuf
        var outOff = 0
        for (chunkIdx in 0 until 100) {
            val baseSrc = chunkIdx * 256
            for (i in 0 until 64) {
                streamBuf[outOff] = 0x04
                streamBuf[outOff + 1] = i.toByte()
                val s = baseSrc + i * 4
                streamBuf[outOff + 2] = rgb565Buf[s]
                streamBuf[outOff + 3] = rgb565Buf[s + 1]
                streamBuf[outOff + 4] = rgb565Buf[s + 2]
                streamBuf[outOff + 5] = rgb565Buf[s + 3]
                outOff += 6
            }
            // Commit 256 bytes: 02 03 08 01 00 00
            streamBuf[outOff] = 0x02
            streamBuf[outOff + 1] = 0x03
            streamBuf[outOff + 2] = 0x08
            streamBuf[outOff + 3] = 0x01
            streamBuf[outOff + 4] = 0x00
            streamBuf[outOff + 5] = 0x00
            outOff += 6
        }

        // Write in 60-byte (10 x 6-byte command) USB FS-aligned transfers (<= 64B MPS)
        var off = 0
        while (off < streamBuf.size) {
            val len = minOf(60, streamBuf.size - off)
            System.arraycopy(streamBuf, off, txChunk60, 0, len)
            if (!writeBytesLocked(txChunk60, len, 500)) {
                return false
            }
            off += len
        }
        return true
    }

    fun pushBitmap(logical: Bitmap, force: Boolean = false): Boolean {
        val phys = preparePhysicalBitmap(logical)
        synchronized(lock) {
            convertBitmapToRgb565Be(phys)
            if (phys !== logical) {
                phys.recycle()
            }
            val frameHash = Arrays.hashCode(rgb565Buf)
            val now = SystemClock.uptimeMillis()
            if (!force && isConnected && hasLastFrameHash && lastFrameHash == frameHash && (now - lastPushTs) < 2500L) {
                return true
            }

            for (attempt in 0 until 2) {
                if (!isConnected && !connectLocked()) {
                    return false
                }
                try {
                    val t0 = SystemClock.uptimeMillis()
                    if (pushRgb565Locked()) {
                        lastFrameMs = SystemClock.uptimeMillis() - t0
                        lastPushTs = SystemClock.uptimeMillis()
                        lastFrameHash = frameHash
                        hasLastFrameHash = true
                        lastError = ""
                        return true
                    }
                    if (attempt == 0) {
                        handshakeLocked()
                    }
                } catch (ex: Exception) {
                    lastError = ex.message ?: "GRAM 傳輸錯誤"
                    closeLocked()
                }
            }
            if (lastError.isEmpty()) {
                lastError = "GRAM 寫入無回應 (ACK 逾時)"
            }
            return false
        }
    }
}
