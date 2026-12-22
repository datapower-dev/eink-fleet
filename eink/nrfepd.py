"""Màn e-paper chạy firmware mã nguồn mở EPD-nRF5 (tên phát sóng NRF_EPD_xxxx), ví dụ nhãn giá 2.13 inch.

Giao thức (tsl0922/EPD-nRF5 và bản fork 2.13" "hema213"):
  dịch vụ 62750001-…, đặc tính dữ liệu 62750002-… (ghi lệnh, nhận thông báo), 62750003-… phiên bản.
  Bật thông báo -> thiết bị gửi cấu hình (chân nối, byte 7 = mã màn hình).
  01 INIT -> thiết bị báo "mtu=N" (và "rle=1" ở bản mới) cùng "t=<giờ unix>".
  30 <cờ> <dữ liệu> ghi ảnh theo từng gói, 05 vẽ lại màn hình.
Không bao giờ gửi các lệnh đổi chân nối (00), ghi cấu hình (90), khởi động lại (91), ngủ hẳn (92), xoá cấu hình (99)
và không đụng dịch vụ cập nhật firmware fe59.
"""
from __future__ import annotations

import asyncio
import re

from PIL import Image

SERVICE_UUID = "62750001-d828-918d-fb46-b6c11c675aec"
DATA_UUID = "62750002-d828-918d-fb46-b6c11c675aec"
VERSION_UUID = "62750003-d828-918d-fb46-b6c11c675aec"
NAME_PREFIXES = ("NRF_EPD", "NRF-EPD")

CMD_INIT, CMD_REFRESH, CMD_WRITE_IMG = 0x01, 0x05, 0x30
REFRESH_WAIT = 22          # giây chờ màn 3 màu vẽ xong trước khi ngắt (ngắt sớm thiết bị cho màn ngủ)

# Mã màn hình (byte 7 của cấu hình) theo bản firmware 2.13" (fork hema213, không có "rle=1"):
# tên, chiều rộng × cao khi đặt ngang, số màu, bộ nhớ màn (rộng × cao, theo chiều dọc), xoay mặc định
MODELS_213 = {
    0x02: ("SSD1619 2.13 inch đen/trắng/đỏ", 250, 122, 3, (128, 250), 90),
    0x04: ("SSD1619 2.13 inch đen/trắng", 250, 122, 2, (128, 250), 90),
    0x01: ("UC8176 4.2 inch đen/trắng", 400, 300, 2, (400, 300), 0),
    0x03: ("UC8176 4.2 inch đen/trắng/đỏ", 400, 300, 3, (400, 300), 0),
}
# Bản gốc mới (có "rle=1"): 0x02/0x04 là màn 4.2 inch SSD1619
MODELS_MAIN = {
    0x01: ("UC8176 4.2 inch đen/trắng", 400, 300, 2, (400, 300), 0),
    0x02: ("SSD1619 4.2 inch đen/trắng/đỏ", 400, 300, 3, (400, 300), 0),
    0x03: ("UC8176 4.2 inch đen/trắng/đỏ", 400, 300, 3, (400, 300), 0),
    0x04: ("SSD1619 4.2 inch đen/trắng", 400, 300, 2, (400, 300), 0),
}


def is_nrf(name: str, uuids: list[str] | None = None) -> bool:
    return name.upper().startswith(NAME_PREFIXES) or SERVICE_UUID in (uuids or [])


def model_for(model_id: int | None = 0x02, rle: bool = False) -> dict:
    table = MODELS_MAIN if rle else MODELS_213
    name, w, h, colors, ram, rot = table.get(model_id, MODELS_213[0x02])
    return {"kind": "nrf_epd", "firmware": 0, "panel": name, "model_id": model_id, "width": w, "height": h,
            "colors": colors, "ram": list(ram), "rotate": rot}


def default_calib(model: dict) -> dict:
    # Màn 2.13" (SSD1619, bộ nhớ 128×250): lớp đỏ dùng bit 0 = đỏ (đã thử trên NRF_EPD_C284)
    return {"rotate": model.get("rotate", 90), "red_invert": list(model.get("ram") or []) == [128, 250], "x_offset": 0, "flags": "auto"}


def encode(q: Image.Image, model: dict, calib: dict) -> tuple[bytes, bytes | None]:
    """Ảnh chỉ số màu (0 trắng, 1 đen, 2 đỏ) -> lớp đen (1 = trắng) và lớp đỏ, theo bộ nhớ màn: từng hàng, bit cao trước."""
    rot = int(calib.get("rotate", 0)) % 360
    img = q.rotate(rot, expand=True) if rot else q          # PIL xoay ngược chiều kim đồng hồ
    rw, rh = model.get("ram") or [img.width, img.height]
    rw = (rw + 7) // 8 * 8
    idx = Image.frombytes("L", img.size, img.tobytes())
    canvas = Image.new("L", (rw, rh), 0)                    # ngoài vùng ảnh: trắng
    canvas.paste(idx.crop((0, 0, min(img.width, rw), min(img.height, rh))), (int(calib.get("x_offset", 0)), 0))
    px = canvas.load()
    black, red = bytearray(), bytearray()
    has_red = False
    inv = bool(calib.get("red_invert"))
    for y in range(rh):
        for xb in range(0, rw, 8):
            b = r = 0
            for i in range(8):
                v = px[xb + i, y]
                b = (b << 1) | (0 if v == 1 else 1)
                is_red = v == 2
                has_red |= is_red
                r = (r << 1) | (int(is_red) ^ int(inv))
            black.append(b)
            red.append(r)
    return bytes(black), (bytes(red) if model["colors"] >= 3 and (has_red or inv) else None)


def _flags(layout: str, red: bool, first: bool) -> int:
    if layout == "bits":                                    # bản mới: bit0 lớp đỏ, bit1 gói đầu
        return (1 if red else 0) | (2 if first else 0)
    # bản 2.13" (hema213): nửa cao 0 = gói đầu, nửa thấp F = lớp đen
    return (0x00 if first else 0xF0) | (0x00 if red else 0x0F)


class Session:
    """Cùng giao diện với ble.Session để dùng chung hàng đợi việc của máy chủ."""

    def __init__(self, client):
        self.client = client
        self.status: dict | None = None
        self.notes: list[bytes] = []
        self._ev = asyncio.Event()

    def _on(self, _c, data: bytearray) -> None:
        self.notes.append(bytes(data))
        self._ev.set()

    async def write(self, data: bytes, response: bool = True) -> None:
        await self.client.write_gatt_char(DATA_UUID, data, response=response)

    async def _wait(self, pred, timeout: float) -> bytes | None:
        end = asyncio.get_running_loop().time() + timeout
        while True:
            for n in self.notes:
                if pred(n):
                    return n
            left = end - asyncio.get_running_loop().time()
            if left <= 0:
                return None
            self._ev.clear()
            try:
                await asyncio.wait_for(self._ev.wait(), left)
            except asyncio.TimeoutError:
                return None

    async def handshake(self) -> dict | None:
        try:
            ver = (await self.client.read_gatt_char(VERSION_UUID)).hex()
        except Exception:      # noqa: BLE001
            ver = ""
        await self.client.start_notify(DATA_UUID, self._on)
        cfg = await self._wait(lambda n: len(n) >= 8 and not n.startswith((b"mtu", b"t=")), 3.0)
        await self.write(bytes([CMD_INIT]))                    # dùng mã màn đã lưu trên thiết bị
        mtu_note = await self._wait(lambda n: n.startswith(b"mtu="), 4.0)
        txt = mtu_note.decode("ascii", "ignore") if mtu_note else ""
        m = re.search(r"mtu=(\d+)", txt)
        t = await self._wait(lambda n: n.startswith(b"t="), 1.0)
        self.status = {
            "kind": "nrf_epd", "version": ver, "config": cfg.hex() if cfg else "",
            "model_id": cfg[7] if cfg else None, "pins": list(cfg[:7]) if cfg else [],
            "mtu": int(m.group(1)) if m else 20, "rle": "rle=1" in txt,
            "device_time": int(t[2:]) if t and t[2:].isdigit() else None,
        }
        return self.status

    async def display(self, black: bytes, red: bytes | None, layout: str = "auto", progress=None) -> None:
        st = self.status or {}
        if layout == "auto":
            layout = "bits" if st.get("rle") else "nibble"
        chunk = max(16, int(st.get("mtu") or 20) - 2)
        planes = [(False, black)] + ([(True, red)] if red is not None else [])
        total = sum(len(p) for _, p in planes)
        done = n = 0
        for is_red, data in planes:
            for i in range(0, len(data), chunk):
                part = data[i:i + chunk]
                n += 1
                await self.write(bytes([CMD_WRITE_IMG, _flags(layout, is_red, i == 0)]) + part, response=(n % 50 == 0))
                done += len(part)
                if progress:
                    progress("Đang gửi ảnh", done / total * 0.8)
        await self.write(bytes([CMD_REFRESH]))
        for s in range(REFRESH_WAIT):                          # chờ màn vẽ xong rồi mới ngắt kết nối
            if progress:
                progress("Màn hình đang vẽ lại", 0.8 + 0.2 * s / REFRESH_WAIT)
            await asyncio.sleep(1)

    async def upload(self, *_a, **_k):
        raise RuntimeError("Màn NRF_EPD không có ô nhớ; dùng display()")

    async def show(self, _idx: int) -> bool:
        return True
