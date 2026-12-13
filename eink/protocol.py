"""Giao thức BLE của Eink Clock (xem PROTOCOL.md)."""
from __future__ import annotations

import datetime as dt
import struct

SERVICE_UUID = "afdbecdd-1234-abcd-2007-aabbccddeeff"
CHAR_UUID = "772ae377-b3d2-4f8e-4042-5481d121199c"
NAME_PREFIXES = ("EINK-", "IOT47-")

CHUNK = 128
HEADER_DELAY = 0.6      # app gốc chờ 0,5 s; ngắn hơn thì thiết bị mất dữ liệu đầu
CHUNK_DELAY = 0.008
MAX_BLOB = 65535

CMD_UPLOAD, CMD_SET_TIME, CMD_DURATIONS, CMD_SHOW, CMD_SYNC = 0x01, 0x02, 0x07, 0x08, 0x09

SCREEN_NAMES = [f"Mặt mặc định {i}" for i in range(1, 6)] + [f"Slot {i}" for i in range(1, 6)]


def frame(cmd: int, *payload: int) -> bytes:
    return bytes([0x20, 0x07, cmd, *payload, 0xAF])


def time_frame(cmd: int = CMD_SET_TIME, now: dt.datetime | None = None) -> bytes:
    n = now or dt.datetime.now()
    return frame(cmd, n.hour, n.minute, n.second, n.day, n.month, n.year % 100)


def upload_header(slot: int, length: int) -> bytes:
    if not 1 <= slot <= 5:
        raise ValueError("slot phải từ 1 đến 5")
    if length > MAX_BLOB:
        raise ValueError(f"bố cục {length} byte vượt giới hạn {MAX_BLOB}")
    return bytes([0x20, 0x07, CMD_UPLOAD, slot - 1, length & 0xFF, length >> 8, 0xAF])


def show_frame(screen_index: int) -> bytes:
    return frame(CMD_SHOW, screen_index)


def slot_screen_index(slot: int) -> int:
    return 5 + slot - 1


def durations_frame(minutes: list[int]) -> bytes:
    if len(minutes) != 10:
        raise ValueError("cần đúng 10 giá trị")
    return frame(CMD_DURATIONS, *[max(0, min(250, int(m))) for m in minutes])


def parse_model(name: str) -> dict:
    """'EINK-V113-42000' -> firmware 113, màn 400x300."""
    parts = name.split("-")
    fw = int("".join(c for c in parts[1] if c.isdigit()) or 0) if len(parts) > 1 else 0
    code = parts[2] if len(parts) > 2 else ""
    if code.startswith("42"):
        w, h, colors = 400, 300, 3
    else:
        w, h, colors = 250, 122, 2
    return {"firmware": fw, "panel": code, "width": w, "height": h, "colors": colors}


def parse_status(d: bytes) -> dict | None:
    if len(d) < 27:
        return None
    s = {
        "mac": ":".join(f"{b:02X}" for b in d[0:6]),
        "sleep_start": f"{d[6]:02d}:{d[7]:02d}",
        "sleep_end": f"{d[8]:02d}:{d[9]:02d}",
        "sleep_mode": d[10],
        "time_fix": d[11],
        "time_fix_period": d[12],
        "durations": list(d[13:23]),
        "count_down": (d[23] << 8) | d[24],
        "count_up": (d[25] << 8) | d[26],
    }
    if len(d) >= 28:
        s["refresh_minutes"] = d[27]
    if len(d) >= 30:
        s["alarm"] = f"{d[28]:02d}:{d[29]:02d}"
    return s


# ---------- Bố cục màn hình ----------

def _str(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack("<H", len(b)) + b


def image_object(x: int, y: int, w: int, h: int, color: int, bits: bytes) -> tuple[int, bytes]:
    """color: 1 = đen, 2 = đỏ. bits: 1 bit/điểm, bit thấp trước, 1 = có mực."""
    return 4, struct.pack("<hhhhBH", x, y, w, h, color, len(bits)) + bits


def text_object(x: int, y: int, text: str, font: int = 2, bold: bool = False, swap: bool = False, color: int = 1) -> tuple[int, bytes]:
    return 2, struct.pack("<hhBBBB", x, y, font, int(bold), int(swap), color) + _str(text)


def design(width: int, height: int, objects: list[tuple[int, bytes]], rotate: bool = False) -> bytes:
    out = bytearray(b"EINK")
    out += struct.pack("<BhhBB", 2, width, height, int(rotate), len(objects))
    for kind, body in objects:
        out += struct.pack("<BH", kind, len(body)) + body
    return bytes(out)


def full_screen_design(width: int, height: int, black: bytes, red: bytes | None) -> bytes:
    objs = [image_object(0, 0, width, height, 1, black)]
    if red is not None:
        objs.append(image_object(0, 0, width, height, 2, red))
    return design(width, height, objs)
