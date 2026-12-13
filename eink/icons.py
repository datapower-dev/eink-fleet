"""Bộ biểu tượng nhóm hàng vẽ sẵn (đen trên nền trong suốt), dùng cho thẻ giá.

Mỗi biểu tượng vẽ trên khung 192×192 bằng nét dày để vẫn rõ khi thu nhỏ trên màn eink.
"""
from __future__ import annotations

import io
import re
import unicodedata

from PIL import Image, ImageDraw

from .render import font

S = 192
K = (0, 0, 0, 255)
W = (255, 255, 255, 255)
LW = 10


def _rr(d, box, r=12, fill=None, width=LW):
    d.rounded_rectangle(box, radius=r, outline=K, fill=fill, width=width)


def mainboard(d):
    _rr(d, (14, 14, 178, 178), 10)
    _rr(d, (36, 40, 100, 104), 4, width=8)                      # đế CPU
    d.rectangle((56, 60, 80, 84), fill=K)
    for x in (118, 136, 154):                                    # khe RAM
        d.rectangle((x, 36, x + 8, 108), fill=K)
    for y in (126, 148):                                         # khe PCIe
        d.rectangle((36, y, 128, y + 8), fill=K)
    _rr(d, (142, 126, 162, 158), 3, width=6)                     # chip cầu nam


def cpu(d):
    _rr(d, (44, 44, 148, 148), 8)
    d.rectangle((74, 74, 118, 118), fill=K)
    for i in range(4):
        p = 58 + i * 25
        d.rectangle((p, 16, p + 8, 44), fill=K)
        d.rectangle((p, 148, p + 8, 176), fill=K)
        d.rectangle((16, p, 44, p + 8), fill=K)
        d.rectangle((148, p, 176, p + 8), fill=K)


def gpu(d):
    d.rectangle((10, 40, 20, 158), fill=K)                       # thanh chặn
    _rr(d, (20, 50, 182, 132), 8)
    for cx in (66, 136):                                         # hai quạt
        d.ellipse((cx - 28, 63, cx + 28, 119), outline=K, width=8)
        d.ellipse((cx - 7, 84, cx + 7, 98), fill=K)
    d.rectangle((40, 132, 120, 150), fill=K)                     # chân PCIe
    d.rectangle((128, 132, 150, 150), fill=K)


def ram(d):
    _rr(d, (10, 56, 182, 128), 6)
    for x in (26, 64, 102, 140):
        d.rectangle((x, 72, x + 26, 100), fill=K)
    for x in range(18, 176, 12):                                 # chân tiếp xúc
        if not 88 <= x <= 96:
            d.rectangle((x, 128, x + 6, 144), fill=K)


def ssd(d):
    _rr(d, (30, 20, 162, 172), 12)
    _rr(d, (50, 42, 142, 104), 4, width=6)
    f = font(34, "bold")
    d.text((96, 73), "SSD", font=f, fill=K, anchor="mm")
    for x in range(54, 140, 14):
        d.rectangle((x, 150, x + 7, 172), fill=K)


def psu(d):
    _rr(d, (14, 34, 178, 158), 10)
    d.ellipse((34, 52, 122, 140), outline=K, width=8)            # quạt
    d.line((78, 52, 78, 140), fill=K, width=6)
    d.line((34, 96, 122, 96), fill=K, width=6)
    _rr(d, (138, 56, 164, 86), 4, width=6)                       # ổ cắm
    d.rectangle((144, 108, 158, 134), fill=K)                    # công tắc


def laptop(d):
    _rr(d, (38, 34, 154, 120), 8)
    d.polygon([(38, 128), (154, 128), (182, 156), (10, 156)], fill=K)
    d.rectangle((78, 136, 114, 142), fill=W)


def desktop(d):
    _rr(d, (52, 12, 140, 170), 10)
    d.ellipse((84, 30, 108, 54), outline=K, width=7)             # nút nguồn
    d.rectangle((70, 72, 122, 80), fill=K)                       # khay ổ đĩa
    d.rectangle((70, 92, 122, 100), fill=K)
    for y in (122, 134, 146):                                    # khe thoáng
        d.rectangle((74, y, 118, y + 5), fill=K)
    d.rectangle((58, 170, 78, 180), fill=K)
    d.rectangle((114, 170, 134, 180), fill=K)


def sff(d):
    _rr(d, (16, 76, 176, 140), 10)
    d.ellipse((30, 96, 54, 120), outline=K, width=7)             # nút nguồn
    for x in (72, 90):                                           # cổng USB
        d.rectangle((x, 100, x + 10, 116), fill=K)
    for x in range(116, 164, 12):                                # khe thoáng
        d.rectangle((x, 92, x + 5, 124), fill=K)
    d.rectangle((28, 140, 48, 150), fill=K)
    d.rectangle((144, 140, 164, 150), fill=K)


def monitor(d):
    _rr(d, (14, 26, 178, 130), 8)
    d.rectangle((88, 130, 104, 156), fill=K)
    d.rectangle((54, 156, 138, 166), fill=K)


def keyboard(d):
    _rr(d, (8, 52, 184, 140), 10)
    for row, y in enumerate((68, 88)):
        for x in range(24 + row * 8, 164, 20):
            d.rectangle((x, y, x + 11, y + 11), fill=K)
    d.rectangle((24, 108, 38, 119), fill=K)
    d.rectangle((50, 108, 142, 119), fill=K)                     # phím cách
    d.rectangle((154, 108, 168, 119), fill=K)


def mouse(d):
    _rr(d, (56, 14, 136, 178), 40)
    d.line((96, 14, 96, 76), fill=K, width=7)
    d.line((56, 80, 136, 80), fill=K, width=7)
    d.rounded_rectangle((88, 34, 104, 62), radius=8, fill=K)     # con lăn


def headphone(d):
    d.arc((30, 24, 162, 156), 180, 360, fill=K, width=LW)
    _rr(d, (20, 92, 56, 164), 12, fill=K)
    _rr(d, (136, 92, 172, 164), 12, fill=K)


def printer(d):
    _rr(d, (56, 14, 136, 62), 4, width=8)                        # giấy vào
    _rr(d, (14, 62, 178, 132), 10, fill=K)
    d.ellipse((146, 78, 160, 92), fill=W)
    _rr(d, (48, 112, 144, 176), 4, fill=W, width=8)              # giấy ra
    d.rectangle((64, 132, 128, 138), fill=K)
    d.rectangle((64, 150, 112, 156), fill=K)


def router(d):
    d.line((48, 110, 30, 30), fill=K, width=LW)                  # ăng-ten
    d.line((144, 110, 162, 30), fill=K, width=LW)
    _rr(d, (14, 106, 178, 158), 10)
    for x in (40, 66, 92):
        d.ellipse((x, 126, x + 12, 138), fill=K)
    d.rectangle((126, 128, 156, 136), fill=K)


def ups(d):
    _rr(d, (44, 12, 148, 180), 10)
    _rr(d, (62, 30, 130, 62), 4, width=6)                        # màn hiển thị
    d.polygon([(104, 78), (72, 126), (94, 126), (86, 162), (122, 110), (100, 110)], fill=K)   # tia sét


def server(d):
    for y in (22, 76, 130):
        _rr(d, (14, y, 178, y + 42), 8, width=8)
        d.ellipse((30, y + 14, 44, y + 28), fill=K)
        for x in range(92, 160, 14):
            d.rectangle((x, y + 13, x + 6, y + 29), fill=K)


# id -> (tên hiển thị, hàm vẽ, từ khoá nhận diện theo tên nhóm đã bỏ dấu)
ICONS = {
    "mainboard": ("Mainboard", mainboard, ("mainboard", "motherboard", "bomachchu", "main")),
    "cpu": ("CPU", cpu, ("cpu", "vixuly", "bovixuly")),
    "gpu": ("Card đồ hoạ (GPU)", gpu, ("gpu", "vga", "cardmanhinh", "carddohoa", "graphics")),
    "ram": ("RAM", ram, ("ram", "bonhotrong")),
    "ssd": ("Ổ cứng SSD", ssd, ("ssd", "nvme", "ocung", "hdd", "luutru")),
    "psu": ("Nguồn máy tính", psu, ("psu", "nguonmaytinh", "nguon")),
    "laptop": ("Laptop", laptop, ("laptop", "notebook", "maytinhxachtay")),
    "desktop": ("Desktop tower", desktop, ("desktop", "tower", "maytinhdeban", "maybo", "pc", "case")),
    "sff": ("Máy nhỏ gọn (SFF)", sff, ("sff", "minipc", "nuc", "smallformfactor", "mini")),
    "monitor": ("Màn hình", monitor, ("monitor", "manhinh")),
    "keyboard": ("Bàn phím", keyboard, ("keyboard", "banphim", "phim")),
    "mouse": ("Chuột", mouse, ("mouse", "chuot")),
    "headphone": ("Tai nghe", headphone, ("headphone", "headset", "tainghe")),
    "printer": ("Máy in", printer, ("printer", "mayin")),
    "router": ("Thiết bị mạng", router, ("router", "wifi", "switch", "thietbimang", "mang")),
    "ups": ("Bộ lưu điện (UPS)", ups, ("ups", "luudien", "boluudien")),
    "server": ("Máy chủ", server, ("server", "maychu")),
}


def render(icon_id: str) -> Image.Image:
    name, fn, _ = ICONS[icon_id]
    img = Image.new("RGBA", (S, S), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)
    d.fontmode = "1"
    fn(d)
    return img


def png(icon_id: str) -> bytes:
    buf = io.BytesIO()
    bg = Image.new("RGBA", (S, S), W)
    bg.alpha_composite(render(icon_id))
    bg.save(buf, "PNG")
    return buf.getvalue()


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", str(s or "").replace("đ", "d").replace("Đ", "D"))
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in s if unicodedata.category(c) != "Mn").lower())


def match(group_name: str) -> str | None:
    """Đoán biểu tượng theo tên nhóm; từ khoá dài hơn được ưu tiên ('cardmanhinh' thắng 'manhinh')."""
    n = _norm(group_name)
    best, best_len = None, 0
    for icon_id, (_, _, keys) in ICONS.items():
        for k in keys:
            if len(k) > best_len and (k in n if len(k) > 3 else n == k or n.startswith(k) or n.endswith(k)):
                best, best_len = icon_id, len(k)
    return best


def listing() -> list[dict]:
    return [{"id": i, "name": v[0]} for i, v in ICONS.items()]
