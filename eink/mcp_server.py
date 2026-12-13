"""Máy chủ MCP (stdio) để Claude điều khiển Eink Fleet.

Nó chỉ chuyển lệnh tới ứng dụng quản lý đang chạy ở http://127.0.0.1:8765,
nên phải bật ứng dụng (start.ps1) trước.
"""
from __future__ import annotations

import json
import mimetypes
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from mcp.server.mcpserver import MCPServer

BASE = "http://127.0.0.1:8765"
mcp = MCPServer("eink-fleet")


def _call(method: str, path: str, body=None, files: dict | None = None, timeout: float = 60):
    headers, data = {}, None
    if files:
        boundary = uuid.uuid4().hex
        parts = []
        for field, fp in files.items():
            p = Path(fp)
            ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{p.name}"\r\nContent-Type: {ctype}\r\n\r\n'.encode()
                + p.read_bytes() + b"\r\n"
            )
        data = b"".join(parts) + f"--{boundary}--\r\n".encode()
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode() or "null")
    except urllib.error.HTTPError as e:
        raise RuntimeError(e.read().decode(errors="replace") or str(e)) from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"Ứng dụng Eink Fleet chưa chạy ở {BASE} (chạy start.ps1 trước): {e.reason}") from None


def _device(ref: str) -> dict:
    """Tìm thiết bị theo id, mã máy hoặc tên gợi nhớ."""
    devs = _call("GET", "/api/state")["devices"]
    key = ref.strip().lower()
    for d in devs:
        if key in (d["id"].lower(), (d.get("code") or "").lower(), d["label"].lower(), d["address"].lower()):
            return d
    raise RuntimeError(f"Không có thiết bị '{ref}'. Hiện có: " + ", ".join(f"{d['label']} (mã {d.get('code')})" for d in devs))


def _brief(d: dict) -> dict:
    return {
        "id": d["id"], "label": d["label"], "code": d.get("code"), "name": d["name"], "note": d.get("note"),
        "screen": f"{d['model']['width']}x{d['model']['height']}", "status": d.get("status"),
        "slots": d.get("slots"), "job": d.get("job"),
    }


@mcp.tool()
def list_devices() -> list[dict]:
    """Liệt kê các màn eink trong danh mục: tên, mã máy, nội dung từng ô, trạng thái và việc đang chạy."""
    return [_brief(d) for d in _call("GET", "/api/state")["devices"]]


@mcp.tool()
def scan_devices() -> list[dict]:
    """Quét Bluetooth tìm màn eink đang phát sóng ở gần (mất khoảng 6 giây)."""
    return _call("POST", "/api/scan")


@mcp.tool()
def add_device(address: str, name: str, label: str = "") -> dict:
    """Thêm một màn eink vào danh mục. address và name lấy từ scan_devices."""
    return _brief(_call("POST", "/api/devices", {"address": address, "name": name, "label": label or name}))


@mcp.tool()
def update_device(device: str, label: str | None = None, code: str | None = None, note: str | None = None) -> dict:
    """Đổi tên gợi nhớ, mã máy (dùng để khớp bảng giá) hoặc ghi chú của một thiết bị."""
    d = _device(device)
    body = {k: v for k, v in {"label": label, "code": code, "note": note}.items() if v is not None}
    return _brief(_call("PATCH", f"/api/devices/{d['id']}", body))


@mcp.tool()
def set_slot_content(device: str, slot: int, source: str, interval_min: int = 0, show_after: bool = False,
                     image_path: str = "", fit: str = "cover", color_mode: str = "bwr", account: str = "",
                     send_now: bool = True) -> str:
    """Gán nội dung cho một ô (slot 1-5) của thiết bị và tuỳ chọn gửi ngay.

    source: "image" (ảnh tĩnh, cần image_path là đường dẫn file ảnh trên máy này),
            "price_tag" (bảng giá theo mã máy), "claude_usage" (mức dùng Claude Code; account là tên tài khoản,
            4 chữ cái đầu hiện trên tiêu đề), hoặc "" để bỏ trống ô.
    interval_min: tự cập nhật mỗi N phút (0 = không tự gửi). Gửi một ô mất khoảng 20 giây và ghi đè nội dung cũ của ô.
    """
    d = _device(device)
    cfg: dict = {}
    if source:
        cfg = {"type": source, "interval_min": interval_min, "show_after": show_after}
        if source == "claude_usage" and account:
            cfg["account"] = account
        if source == "image":
            if not image_path:
                raise RuntimeError("Nguồn 'image' cần image_path")
            cfg.update(file=_call("POST", "/api/images", files={"file": image_path})["file"], fit=fit, mode=color_mode)
    _call("PUT", f"/api/devices/{d['id']}/slots/{slot}", cfg)
    if source and send_now:
        _call("POST", f"/api/devices/{d['id']}/slots/{slot}/send")
        return f"Đã gán và bắt đầu gửi Slot {slot} tới {d['label']}. Dùng list_devices để xem tiến độ (trường job)."
    return f"Đã lưu cấu hình Slot {slot} của {d['label']}."


@mcp.tool()
def send_slot(device: str, slot: int) -> str:
    """Vẽ lại và gửi ngay nội dung đã gán của một ô (slot 1-5), rồi chuyển màn hình sang ô đó."""
    d = _device(device)
    _call("POST", f"/api/devices/{d['id']}/slots/{slot}/send")
    return f"Đang gửi Slot {slot} tới {d['label']} (khoảng 20 giây)."


@mcp.tool()
def show_screen(device: str, screen: int) -> str:
    """Chuyển thiết bị sang một màn hình ngay: 0-4 là mặt đồng hồ mặc định 1-5, 5-9 là Slot 1-5."""
    d = _device(device)
    _call("POST", f"/api/devices/{d['id']}/action", {"kind": "show", "index": screen})
    return "Đã gửi lệnh chuyển màn hình."


@mcp.tool()
def sync_time(device: str) -> str:
    """Đặt đồng hồ của thiết bị theo giờ máy tính."""
    d = _device(device)
    _call("POST", f"/api/devices/{d['id']}/action", {"kind": "time"})
    return "Đã gửi lệnh đặt giờ."


@mcp.tool()
def set_screen_durations(device: str, minutes: list[int]) -> str:
    """Đặt số phút hiển thị cho 10 màn hình khi xoay vòng (0 = tắt). Thứ tự: 5 mặt mặc định rồi Slot 1-5."""
    d = _device(device)
    _call("POST", f"/api/devices/{d['id']}/action", {"kind": "durations", "minutes": minutes})
    return "Đã gửi thời lượng màn hình."


@mcp.tool()
def import_price_list(file_path: str, assign_slot: int = 0, merge: bool = False) -> dict:
    """Nhập bảng giá từ CSV/XLSX (cột: Mã máy, Tên, Mã, Nhãn hàng, Nhóm, Bảo hành, Giá, VAT).

    assign_slot: 1-5 để gán nguồn bảng giá vào ô đó của các máy khớp mã; 0 = không tự gán.
    merge: giữ các dòng cũ không có trong file.
    """
    q = urllib.parse.urlencode({"slot": assign_slot or "", "merge": 1 if merge else 0})
    return _call("POST", f"/api/prices/import?{q}", files={"file": file_path})


@mcp.tool()
def set_group_logo(group_or_brand: str, image_path: str) -> str:
    """Đặt logo/icon cho một nhóm sản phẩm hoặc nhãn hàng; logo hiện ở góc phải thẻ giá."""
    _call("POST", "/api/logos?" + urllib.parse.urlencode({"name": group_or_brand}), files={"file": image_path})
    return f"Đã lưu logo cho {group_or_brand}."


@mcp.tool()
def set_group_icon(group_or_brand: str, icon: str = "auto") -> str:
    """Chọn biểu tượng vẽ sẵn cho một nhóm hàng (tạo nhóm nếu chưa có).

    icon: "auto" (tự chọn theo tên nhóm), "none" (không hiện), hoặc một trong: mainboard, cpu, gpu, ram, ssd,
    psu, laptop, desktop, sff, monitor, keyboard, mouse, headphone, printer, router, ups, server.
    """
    _call("PUT", "/api/logos", {"name": group_or_brand, "mode": icon})
    return f"Đã đặt biểu tượng {icon} cho {group_or_brand}."


@mcp.tool()
def get_price_list() -> dict:
    """Xem bảng giá hiện tại theo mã máy."""
    return _call("GET", "/api/state")["prices"]


if __name__ == "__main__":
    mcp.run()
