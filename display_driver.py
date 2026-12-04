"""MSN01 0.96-inch USB CDC display driver with 0/90/180/270 rotation & ADC touch sensor."""

from __future__ import annotations

import sys
import threading
import time
from typing import Optional, Tuple

import serial
import serial.tools.list_ports
from PIL import Image

# Precomputed RGB888 -> RGB565 (Big-Endian) lookup tables (~1.9ms/frame, zero NumPy!)
_R_HI = bytes(r & 0xF8 for r in range(256))
_G_HI = bytes(g >> 5 for g in range(256))
_G_LO = bytes((g & 0x1C) << 3 for g in range(256))
_B_LO = bytes(b >> 3 for b in range(256))


class MSN01Display:
    """Thread-safe driver for MSN01 (VID_1A86&PID_FE0C) USB CDC 160x80 LCD.

    - Strictly writes to volatile display GRAM only (never touches onboard SPI Flash).
    - Supports 0 / 90 / 180 / 270 degree rotation (90 & 270 render portrait 80x160).
    - Supports hardware capacitive touch area via ADC CH9 (08 09 00 00 00 00),
      which also acts as a low-overhead keepalive heartbeat.
    """

    PHYS_WIDTH = 160
    PHYS_HEIGHT = 80
    BAUDRATE = 19200
    HWID_MATCH = "1A86:FE0C"
    HANDSHAKE_MSNCN = bytes([0x00, 0x4D, 0x53, 0x4E, 0x43, 0x4E])  # \x00MSNCN
    CMD_READ_ADC9 = bytes([0x08, 0x09, 0x00, 0x00, 0x00, 0x00])

    def __init__(
        self,
        port: str = "COM14",
        rotate_deg: int = 180,
        chunk_delay: float = 0.0,
    ) -> None:
        self.preferred_port = port
        self.active_port: Optional[str] = None
        self.rotate_deg = rotate_deg % 360
        self.chunk_delay = chunk_delay
        self._ser: Optional[serial.Serial] = None
        self._lock = threading.Lock()

        self.last_error: str = ""
        self.frames_sent: int = 0
        self.last_frame_ms: float = 0.0
        self._last_push_ts: float = 0.0
        self._last_frame_hash: Optional[int] = None

        # Capacitive touch ADC CH9 state machine
        self.adc_last: int = 0
        self.adc_threshold: int = 0
        self._adc_fail_count: int = 0
        self._key_down: bool = False
        self._first_press_ts: float = 0.0
        self._last_idle_check: float = 0.0
        self._long_fired: bool = False

    @property
    def is_connected(self) -> bool:
        return self._ser is not None and self._ser.is_open

    @property
    def is_portrait(self) -> bool:
        return self.rotate_deg in (90, 270)

    @property
    def logical_size(self) -> Tuple[int, int]:
        if self.is_portrait:
            return (self.PHYS_HEIGHT, self.PHYS_WIDTH)  # 80x160
        return (self.PHYS_WIDTH, self.PHYS_HEIGHT)  # 160x80

    def set_rotation(self, deg: int) -> None:
        with self._lock:
            self.rotate_deg = deg % 360
            self._last_frame_hash = None

    def invalidate_cache(self) -> None:
        with self._lock:
            self._last_frame_hash = None

    @classmethod
    def detect_port(cls, preferred_port: str = "COM14") -> Optional[str]:
        ports = list(serial.tools.list_ports.comports())
        for p in ports:
            if p.device.upper() == preferred_port.upper():
                return p.device
        for p in ports:
            if cls.HWID_MATCH in (p.hwid or "").upper():
                return p.device
        return None

    def connect(self) -> bool:
        with self._lock:
            return self._connect_locked()

    def _connect_locked(self) -> bool:
        self._close_locked()
        port = self.detect_port(self.preferred_port)
        if not port:
            self.last_error = f"找不到裝置 ({self.preferred_port} / {self.HWID_MATCH})"
            return False

        try:
            ser = serial.Serial()
            ser.port = port
            ser.baudrate = self.BAUDRATE
            ser.timeout = 0.25
            ser.write_timeout = 2.0
            ser.dtr = False
            ser.rts = False
            ser.open()
            self._ser = ser
            self.active_port = port
            self._handshake_locked()
            self._calibrate_touch_locked()
            self._last_frame_hash = None
            self._adc_fail_count = 0
            self.last_error = ""
            return True
        except Exception as exc:
            self.last_error = str(exc)
            self._close_locked()
            return False

    def _handshake_locked(self) -> bytes:
        if not self._ser or not self._ser.is_open:
            return b""
        self._ser.reset_input_buffer()
        self._ser.reset_output_buffer()
        self._ser.write(self.HANDSHAKE_MSNCN)
        self._ser.flush()
        time.sleep(0.25)
        return self._ser.read(self._ser.in_waiting) if self._ser.in_waiting else b""

    def disconnect(self) -> None:
        with self._lock:
            self._close_locked()

    def _close_locked(self) -> None:
        if self._ser is not None:
            try:
                if self._ser.is_open:
                    self._ser.close()
            except Exception:
                pass
            self._ser = None
        self.active_port = None
        self._last_frame_hash = None

    def _read_adc9_locked(self) -> int:
        if not self._ser or not self._ser.is_open:
            return 0
        try:
            self._ser.reset_input_buffer()
            self._ser.write(self.CMD_READ_ADC9)
            self._ser.flush()
            deadline = time.monotonic() + 0.12
            buf = bytearray()
            while time.monotonic() < deadline and len(buf) < 6:
                waiting = self._ser.in_waiting
                if waiting > 0:
                    buf.extend(self._ser.read(waiting))
                    if len(buf) >= 6:
                        break
                time.sleep(0.002)
            if len(buf) >= 6 and buf[0] == 0x08 and buf[1] == 0x09:
                self._adc_fail_count = 0
                val = (buf[4] << 8) | buf[5]
                self.adc_last = val
                return val
            self._adc_fail_count += 1
            if self._adc_fail_count >= 12:
                self.last_error = "裝置無回應，重新連線中"
                self._close_locked()
            return 0
        except Exception as exc:
            self.last_error = str(exc)
            self._close_locked()
            return 0

    def _calibrate_touch_locked(self) -> None:
        samples = []
        for _ in range(3):
            v = self._read_adc9_locked()
            if v > 0:
                samples.append(v)
            time.sleep(0.01)
        if samples:
            baseline = sum(samples) // len(samples)
            self.adc_threshold = max(100, baseline - 250)
        else:
            self.adc_threshold = 0
        self._key_down = False
        self._first_press_ts = 0.0
        self._long_fired = False
        self._last_idle_check = time.monotonic()

    def poll_touch(self) -> Optional[str]:
        """Poll hardware capacitive touch area (ADC CH9).

        Returns 'single', 'double', 'long', or None.
        Also serves as a low-overhead serial keepalive.
        """
        with self._lock:
            if not self.is_connected:
                return None
            val = self._read_adc9_locked()
            if val <= 0:
                return None

            now = time.monotonic()
            if self.adc_threshold <= 0:
                self.adc_threshold = max(100, val - 250)
                return None

            # Touch detected: ADC value drops below threshold
            if val < self.adc_threshold:
                # Debounce with two confirmation reads
                c1 = self._read_adc9_locked()
                c2 = self._read_adc9_locked()
                if (c1 > 0 and c1 > self.adc_threshold) or (c2 > 0 and c2 > self.adc_threshold):
                    return None

                # Sudden huge downward drift recalibration
                if self.adc_threshold - val > 900:
                    self.adc_threshold = max(100, val - 250)
                    return None

                if not self._key_down:
                    self._key_down = True
                    self.adc_threshold += 150  # Hysteresis
                    if self._first_press_ts > 0 and (now - self._first_press_ts) < 0.48:
                        self._first_press_ts = 0.0
                        self._long_fired = True
                        return "double"
                    self._first_press_ts = now
                    self._long_fired = False
                else:
                    if not self._long_fired and self._first_press_ts > 0 and (now - self._first_press_ts) > 0.65:
                        self._long_fired = True
                        self._first_press_ts = 0.0
                        return "long"
            else:
                if self._key_down:
                    c1 = self._read_adc9_locked()
                    if c1 > 0 and c1 < self.adc_threshold:
                        return None
                    self._key_down = False
                    self.adc_threshold = max(100, self.adc_threshold - 150)
                    self._last_idle_check = now
                    if self._long_fired:
                        self._long_fired = False
                        self._first_press_ts = 0.0
                else:
                    # Single tap committed once double-tap window expires
                    if self._first_press_ts > 0 and (now - self._first_press_ts) >= 0.42:
                        self._first_press_ts = 0.0
                        return "single"
                    # Periodic upward baseline drift recalibration
                    if (now - self._last_idle_check) > 2.5:
                        self._last_idle_check = now
                        if val - self.adc_threshold > 290:
                            self.adc_threshold = (self.adc_threshold + val - 250) // 2
            return None

    def prepare_physical_image(self, img: Image.Image) -> Image.Image:
        """Transform logical image (160x80 or 80x160) to physical 160x80 RGB."""
        if img.mode != "RGB":
            img = img.convert("RGB")

        deg = self.rotate_deg
        if deg in (90, 270):
            if img.size != (self.PHYS_HEIGHT, self.PHYS_WIDTH):
                img = img.resize((self.PHYS_HEIGHT, self.PHYS_WIDTH), Image.Resampling.LANCZOS)
            img = img.rotate(deg, expand=True)
        else:
            if img.size != (self.PHYS_WIDTH, self.PHYS_HEIGHT):
                img = img.resize((self.PHYS_WIDTH, self.PHYS_HEIGHT), Image.Resampling.LANCZOS)
            if deg != 0:
                img = img.rotate(deg)
        return img

    @staticmethod
    def image_to_rgb565_be(img: Image.Image) -> bytes:
        """Convert physical 160x80 RGB image to Big-Endian RGB565 bytes (fast pure-Python LUT)."""
        raw = img.tobytes()
        buf = bytearray((len(raw) // 3) * 2)
        buf[0::2] = bytes(a | b for a, b in zip(raw[0::3].translate(_R_HI), raw[1::3].translate(_G_HI)))
        buf[1::2] = bytes(a | b for a, b in zip(raw[1::3].translate(_G_LO), raw[2::3].translate(_B_LO)))
        return bytes(buf)

    @staticmethod
    def _build_chunk_packet(chunk: bytes, valid_size: int) -> bytes:
        padded = chunk.ljust(256, b"\xff")
        packet = bytearray(390)
        offset = 0
        for i in range(64):
            packet[offset] = 0x04
            packet[offset + 1] = i
            base = i * 4
            packet[offset + 2 : offset + 6] = padded[base : base + 4]
            offset += 6
        packet[offset : offset + 6] = bytes(
            [0x02, 0x03, 0x08, (valid_size >> 8) & 0xFF, valid_size & 0xFF, 0x00]
        )
        return bytes(packet)

    def _send_cmd_wait_ack_locked(self, cmd: bytes, timeout_s: float = 1.2) -> bool:
        assert self._ser is not None
        self._ser.reset_input_buffer()
        self._ser.write(cmd)
        self._ser.flush()
        deadline = time.monotonic() + timeout_s
        buf = bytearray()
        while time.monotonic() < deadline:
            waiting = self._ser.in_waiting
            if waiting > 0:
                buf.extend(self._ser.read(waiting))
                if len(buf) >= 2:
                    return buf[0] == cmd[0] and buf[1] == cmd[1]
            time.sleep(0.001)
        return False

    def _push_rgb565_locked(self, frame_data: bytes) -> bool:
        assert self._ser is not None
        cmd_pos = bytes([0x02, 0x00, 0x00, 0x00, 0x00, 0x00])
        cmd_size = bytes(
            [
                0x02,
                0x01,
                (self.PHYS_WIDTH >> 8) & 0xFF,
                self.PHYS_WIDTH & 0xFF,
                (self.PHYS_HEIGHT >> 8) & 0xFF,
                self.PHYS_HEIGHT & 0xFF,
            ]
        )
        self._ser.write(cmd_pos)
        self._ser.write(cmd_size)
        self._ser.flush()

        cmd_init = bytes([0x02, 0x03, 0x07, 0x00, 0x00, 0x00])
        if not self._send_cmd_wait_ack_locked(cmd_init, timeout_s=1.2):
            return False

        # Assemble entire 39,000B stream once to minimize Python loop overhead
        stream = bytearray()
        for i in range(0, len(frame_data), 256):
            chunk = frame_data[i : i + 256]
            pkt = self._build_chunk_packet(chunk, len(chunk))
            if self.chunk_delay > 0:
                self._ser.write(pkt)
                self._ser.flush()
                time.sleep(self.chunk_delay)
            else:
                stream.extend(pkt)

        if stream:
            if sys.platform == "darwin":
                # macOS AppleUSBCDC + CH32x035 (64B USB FS bulk MPS):
                # Write in 60-byte (10 x 6-byte command) chunks so no 6-byte command
                # straddles a 64-byte USB packet boundary (~60ms/frame, 100% reliable).
                mv = memoryview(stream)
                for off in range(0, len(stream), 60):
                    self._ser.write(mv[off : off + 60])
                    self._ser.flush()
            else:
                self._ser.write(stream)
                self._ser.flush()
        return True

    def push_image(self, img: Image.Image, force: bool = False) -> bool:
        """Push logical image to MSN01 GRAM (skipping unchanged frames when safe)."""
        phys_img = self.prepare_physical_image(img)
        frame_data = self.image_to_rgb565_be(phys_img)
        return self.push_rgb565_bytes(frame_data, force=force)

    def push_rgb565_bytes(self, frame_data: bytes, force: bool = False) -> bool:
        """Push pre-converted physical 160x80 RGB565 frame bytes."""
        frame_hash = hash(frame_data)
        with self._lock:
            now = time.monotonic()
            # Skip redundant push on static frames if recently refreshed (saves CPU & USB)
            if (
                not force
                and self.is_connected
                and self._last_frame_hash == frame_hash
                and (now - self._last_push_ts) < 2.5
            ):
                return True

            for attempt in range(2):
                if not self.is_connected:
                    if not self._connect_locked():
                        return False
                try:
                    t0 = time.monotonic()
                    if self._push_rgb565_locked(frame_data):
                        self.last_frame_ms = (time.monotonic() - t0) * 1000.0
                        self.frames_sent += 1
                        self._last_push_ts = time.monotonic()
                        self._last_frame_hash = frame_hash
                        self.last_error = ""
                        return True
                    if attempt == 0:
                        self._handshake_locked()
                except Exception as exc:
                    self.last_error = str(exc)
                    self._close_locked()

            if not self.last_error:
                self.last_error = "GRAM 寫入無回應 (ACK 逾時)"
            return False
