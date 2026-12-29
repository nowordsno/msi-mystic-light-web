#!/usr/bin/env python3
"""
MSI Mystic Light HID Controller (290-byte 0x50 protocol for 0x0DB0:0x0076 / MSI 800-series).
"""

import concurrent.futures
import threading
import time
from typing import Dict, List, Optional, Tuple

import hid

# MSI Mystic Light USB IDs (800-series, e.g. MPG B850 EDGE TI WIFI MS-7E62)
MSI_VID = 0x0DB0
MSI_PID = 0x0076
REPORT_ID = 0x50
PACKET_SIZE = 290
COMMIT_INDEX = PACKET_SIZE - 1  # 289 (0x121)
NUM_ROWS = 18

# Hardware mode IDs for 761/290-byte controller (from OpenRGB MSIMotherboard761Controller)
MODES: Dict[str, int] = {
    "Static": 0x02,
    "Breathing": 0x04,
    "Color wave": 0x01,
    "Fire": 0x03,
    "Color ring": 0x05,
    "Lightning": 0x06,
    "Meteor": 0x08,
    "Off": 0x00,
}

MODE_NAMES_CN: Dict[str, str] = {
    "Static": "Static",
    "Breathing": "Breathing",
    "Color wave": "Color wave (Rainbow)",
    "Fire": "Fire",
    "Color ring": "Color ring",
    "Lightning": "Lightning",
    "Meteor": "Meteor",
    "Off": "Off",
}

RAINBOW_MODES = {"Color wave", "Color ring", "Fire"}

# 18 zone rows in the 290-byte 0x50 report (each 16 bytes, starting at byte 1)
ROW_NAMES = [
    "JARGB1", "JARGB2", "JARGB3", "JAF",
    "JPIPE1", "JPIPE2", "JPIPE3", "JPIPE4", "JPIPE5",
    "JRGB1", "JRGB2",
    "ONBOARD1", "ONBOARD2", "ONBOARD3", "ONBOARD4", "ONBOARD5", "ONBOARD6",
    "SELECT_ALL",
]

# Map UI zone names (and native row names) to row indices
ZONE_ROWS: Dict[str, List[int]] = {
    "JRGB1": [9, 10],
    "JRAINBOW1": [0, 3],
    "JRAINBOW2": [1, 2],
    "ONBOARD": [4, 5, 6, 7, 8, 11, 12, 13, 14, 15, 16],
    **{name: [idx] for idx, name in enumerate(ROW_NAMES)},
}


def _blank_packet() -> bytearray:
    buf = bytearray(PACKET_SIZE)
    buf[0] = REPORT_ID
    for idx in range(NUM_ROWS):
        buf[1 + idx * 16 + 15] = 0x78 if idx < 4 else 0x1E
    return buf


class MysticLightController:
    """Thread-safe controller for MSI Mystic Light 0x0DB0:0x0076 (290-byte 0x50 report)."""

    def __init__(self):
        self._lock = threading.RLock()
        self._dev: Optional[hid.device] = None
        self._last_state: Optional[bytearray] = None
        self._master_on: bool = True
        self._connect()

    def _connect(self) -> bool:
        try:
            self._dev = hid.device()
            self._dev.open(MSI_VID, MSI_PID)
            print("[Controller] HID device opened (0DB0:0076)")
            return True
        except Exception as e:
            print(f"[Controller] Failed to open device: {e}")
            self._dev = None
            return False

    def _disconnect(self) -> None:
        if self._dev:
            try:
                self._dev.close()
            except Exception:
                pass
            self._dev = None

    def _reconnect(self) -> bool:
        self._disconnect()
        time.sleep(0.1)
        return self._connect()

    def _ensure_connected(self) -> bool:
        if self._dev is None:
            return self._connect()
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                ex.submit(self._dev.get_feature_report, REPORT_ID, PACKET_SIZE).result(timeout=2.0)
            return True
        except Exception:
            print("[Controller] Device handle stale, reconnecting...")
            return self._reconnect()

    def _read_state(self) -> bytearray:
        if not self._ensure_connected():
            raise RuntimeError("Device not available")
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
            future = ex.submit(self._dev.get_feature_report, REPORT_ID, PACKET_SIZE)
            try:
                raw = future.result(timeout=3.0)
            except concurrent.futures.TimeoutError:
                print("[Controller] HID read timeout, reconnecting...")
                self._reconnect()
                if not self._ensure_connected():
                    raise RuntimeError("Device not available after reconnect")
                raw = ex.submit(self._dev.get_feature_report, REPORT_ID, PACKET_SIZE).result(timeout=3.0)

        buf = bytearray(raw)
        if len(buf) == PACKET_SIZE - 1:
            buf = bytearray([REPORT_ID]) + buf
        elif len(buf) != PACKET_SIZE:
            print(f"[Controller] WARNING: Unexpected report size {len(buf)}, expected {PACKET_SIZE}")
            buf = (buf + bytearray(PACKET_SIZE))[:PACKET_SIZE]
        buf[0] = REPORT_ID
        return buf

    def _write_state(self, buf: bytearray) -> None:
        if not self._ensure_connected():
            raise RuntimeError("Device not available")

        buf[0] = REPORT_ID
        buf[COMMIT_INDEX] = 0x01  # commit/latch changes on 761/290-byte controller

        def _send(data: bytes) -> None:
            res = self._dev.send_feature_report(data)
            if res < 0:
                raise RuntimeError(f"hid send_feature_report failed: {res}")

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
            try:
                ex.submit(_send, bytes(buf)).result(timeout=3.0)
            except concurrent.futures.TimeoutError:
                print("[Controller] HID write timeout, reconnecting...")
                self._reconnect()
                if not self._ensure_connected():
                    raise RuntimeError("Device not available after reconnect")
                ex.submit(_send, bytes(buf)).result(timeout=3.0)

        time.sleep(0.05)
        buf[COMMIT_INDEX] = 0x00

    @staticmethod
    def _hex_to_rgb(hexcolor: str) -> Tuple[int, int, int]:
        hexcolor = hexcolor.lstrip("#")
        if len(hexcolor) != 6:
            raise ValueError("Color must be 6-digit hex")
        return int(hexcolor[0:2], 16), int(hexcolor[2:4], 16), int(hexcolor[4:6], 16)

    @staticmethod
    def _apply_row(
        buf: bytearray,
        row_idx: int,
        hw_mode: int,
        r: int,
        g: int,
        b: int,
        r2: int,
        g2: int,
        b2: int,
        brightness: int,
        speed: str,
        is_rainbow: bool,
    ) -> None:
        base = 1 + row_idx * 16
        bri = max(0, min(5, round(brightness / 20)))
        spd = {"low": 0, "medium": 1, "high": 2}.get(speed, 1)
        user_flag = 0x00 if is_rainbow else 0x20
        opt1 = 0x01 if (r2, g2, b2) != (r, g, b) else 0x00
        opt2 = user_flag | ((bri & 0x07) << 2) | (spd & 0x03)

        buf[base + 0] = hw_mode
        buf[base + 1] = r
        buf[base + 2] = g
        buf[base + 3] = b
        buf[base + 4] = r2
        buf[base + 5] = g2
        buf[base + 6] = b2
        buf[base + 7:base + 13] = b"\x00" * 6
        buf[base + 13] = opt1
        buf[base + 14] = opt2
        buf[base + 15] = 0x78 if row_idx < 4 else 0x1E

    def set_all(
        self,
        mode: str = "Static",
        color: str = "FFFFFF",
        brightness: int = 100,
        speed: str = "medium",
        color2: str = None,
    ) -> None:
        with self._lock:
            hw_mode = MODES.get(mode, 0x02)
            r, g, b = self._hex_to_rgb(color)
            r2, g2, b2 = self._hex_to_rgb(color2) if color2 else (r, g, b)
            is_rainbow = mode in RAINBOW_MODES

            buf = _blank_packet()
            for idx in range(NUM_ROWS):
                self._apply_row(buf, idx, hw_mode, r, g, b, r2, g2, b2, brightness, speed, is_rainbow)

            self._write_state(buf)
            self._last_state = bytearray(buf)
            self._master_on = hw_mode != 0x00
            print(f"[Controller] set_all: mode={mode} (0x{hw_mode:02x}) color={color} bri={brightness} spd={speed}")

    def set_zone(
        self,
        zone: str,
        mode: str = "Static",
        color: str = "FFFFFF",
        brightness: int = 100,
        speed: str = "medium",
        color2: str = None,
    ) -> None:
        with self._lock:
            if zone not in ZONE_ROWS:
                raise ValueError(f"Unknown zone: {zone}. Available: {list(ZONE_ROWS.keys())}")

            hw_mode = MODES.get(mode, 0x02)
            r, g, b = self._hex_to_rgb(color)
            r2, g2, b2 = self._hex_to_rgb(color2) if color2 else (r, g, b)
            is_rainbow = mode in RAINBOW_MODES

            buf = bytearray(self._last_state) if self._last_state is not None else _blank_packet()
            for idx in ZONE_ROWS[zone]:
                self._apply_row(buf, idx, hw_mode, r, g, b, r2, g2, b2, brightness, speed, is_rainbow)

            self._write_state(buf)
            self._last_state = bytearray(buf)
            self._master_on = True
            print(f"[Controller] set_zone({zone}): mode={mode} color={color} bri={brightness} spd={speed}")

    def master_switch(self, state: bool) -> None:
        with self._lock:
            self._master_on = state
            if state:
                if self._last_state is not None:
                    print("[Controller] master_switch(ON): restoring _last_state")
                    self._write_state(bytearray(self._last_state))
                else:
                    print("[Controller] master_switch(ON): setting default white")
                    self.set_all("Static", "FFFFFF", 100, "medium")
            else:
                buf = _blank_packet()
                for idx in range(NUM_ROWS):
                    self._apply_row(buf, idx, 0x00, 0, 0, 0, 0, 0, 0, 0, "medium", False)
                self._write_state(buf)
                print("[Controller] master_switch(OFF): all 18 zones disabled (mode=0x00)")

    def get_status(self) -> Dict:
        with self._lock:
            try:
                buf = self._read_state()
                zones_status = {}
                for idx, name in enumerate(ROW_NAMES):
                    base = 1 + idx * 16
                    zones_status[name] = {
                        "effect": buf[base],
                        "color": f"{buf[base+1]:02X}{buf[base+2]:02X}{buf[base+3]:02X}",
                        "opt1": f"0x{buf[base+13]:02X}",
                        "opt2": f"0x{buf[base+14]:02X}",
                    }
                return {
                    "connected": True,
                    "master_on": self._master_on,
                    "zones": zones_status,
                }
            except Exception as e:
                return {
                    "connected": False,
                    "error": str(e),
                    "master_on": self._master_on,
                }

    def get_modes(self) -> List[str]:
        return list(MODE_NAMES_CN.keys())

    def close(self) -> None:
        with self._lock:
            self._disconnect()


_controller: Optional[MysticLightController] = None


def get_controller() -> MysticLightController:
    global _controller
    if _controller is None:
        _controller = MysticLightController()
    return _controller
