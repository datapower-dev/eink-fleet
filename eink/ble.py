"""Kết nối BLE tới Eink Clock bằng bleak. Mỗi thao tác mở một phiên kết nối ngắn rồi ngắt."""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from bleak import BleakClient, BleakScanner

from . import nrfepd, protocol as P

Progress = Callable[[str, float], None]


async def scan(timeout: float = 6.0) -> list[dict]:
    found = await BleakScanner.discover(timeout=timeout, return_adv=True)
    out = []
    for dev, adv in found.values():
        name = adv.local_name or dev.name or ""
        if name.upper().startswith(P.NAME_PREFIXES):
            out.append({"address": dev.address.upper(), "name": name, "rssi": adv.rssi, **P.parse_model(name)})
        elif nrfepd.is_nrf(name, adv.service_uuids):            # màn EPD-nRF5 (ví dụ nhãn giá 2.13 inch)
            out.append({"address": dev.address.upper(), "name": name, "rssi": adv.rssi, **nrfepd.model_for(0x02)})
    return sorted(out, key=lambda d: -d["rssi"])


class Session:
    def __init__(self, client: BleakClient):
        self.client = client
        self.status: dict | None = None
        self._got = asyncio.Event()

    def _on_data(self, _char, data: bytearray) -> None:
        s = P.parse_status(bytes(data))
        if s:
            self.status = s
            self._got.set()

    async def write(self, data: bytes) -> None:
        await self.client.write_gatt_char(P.CHAR_UUID, data, response=True)

    async def handshake(self) -> dict | None:
        """Giống app gốc: đồng bộ giờ ngay khi kết nối, thiết bị trả gói trạng thái."""
        await self.client.start_notify(P.CHAR_UUID, self._on_data)
        await asyncio.sleep(0.3)
        await self.write(P.time_frame(P.CMD_SYNC))
        try:
            await asyncio.wait_for(self._got.wait(), 3.0)
        except asyncio.TimeoutError:
            pass
        return self.status

    async def upload(self, slot: int, blob: bytes, progress: Progress | None = None) -> None:
        await self.write(P.upload_header(slot, len(blob)))
        await asyncio.sleep(P.HEADER_DELAY)
        for i in range(0, len(blob), P.CHUNK):
            await self.write(blob[i:i + P.CHUNK])
            if progress:
                progress("Đang gửi dữ liệu", min(1.0, (i + P.CHUNK) / len(blob)))
            await asyncio.sleep(P.CHUNK_DELAY)

    async def show(self, screen_index: int) -> bool:
        """Thiết bị có thể rớt kết nối khi đang vẽ lại màn hình; coi đó là bình thường."""
        try:
            await self.write(P.show_frame(screen_index))
            return True
        except Exception:
            return False


async def run(address: str, job: Callable[[Session], Awaitable], progress: Progress | None = None, attempts: int = 3, kind: str = ""):
    """Tìm thiết bị, kết nối, bắt tay rồi chạy job(session). Thử lại khi kết nối trượt."""
    last: Exception | None = None
    for n in range(attempts):
        try:
            if progress:
                progress("Đang tìm thiết bị" if n == 0 else f"Thử lại lần {n + 1}", 0.0)
            dev = await BleakScanner.find_device_by_address(address, timeout=12.0)
            if dev is None:
                raise RuntimeError("Không thấy thiết bị phát sóng (đang kết nối chỗ khác hoặc ngoài tầm?)")
            if progress:
                progress("Đang kết nối", 0.0)
            client = BleakClient(dev, timeout=20.0)
            await client.connect()
            try:
                s = nrfepd.Session(client) if kind == "nrf_epd" else Session(client)
                await s.handshake()
                result = await job(s)
            finally:
                try:        # thiết bị hay tự ngắt khi vẽ lại màn hình; lỗi ngắt không làm hỏng việc đã xong
                    await client.disconnect()
                except Exception:
                    pass
            return s.status, result
        except Exception as e:      # noqa: BLE001 - gom mọi lỗi BLE để thử lại
            last = e
            await asyncio.sleep(2.0)
    raise RuntimeError(str(last) or type(last).__name__)
