"""Mẫu thiết kế thẻ giá: lưu ở data/price_templates.json và vẽ thẻ giá theo mẫu."""
from __future__ import annotations

import json
import re
from pathlib import Path

from PIL import Image

from . import prices
from .render import BLACK, RED, WHITE, font, new_canvas, quantize

STORE = Path(__file__).resolve().parent.parent / "data" / "price_templates.json"

# Tên trường -> (kiểu, giá trị mặc định, các lựa chọn hoặc (min, max))
SCHEMA = {
    "name": (str, "Mặc định", None),
    "header": (str, "black", ("black", "red", "line", "none")),
    "header_left": (str, "brand", ("brand", "group", "custom", "none")),
    "header_text": (str, "", None),
    "header_right": (str, "sku", ("sku", "code", "none")),
    "logo": (str, "right", ("right", "left", "none")),
    "logo_size": (int, 96, (48, 150)),
    "name_size": (int, 34, (16, 60)),
    "name_lines": (int, 3, (1, 4)),
    "sub_field": (str, "", None),          # "" | sku | brand | group | tên cột tự thêm
    "badge_field": (str, "", None),        # cột hiện trong ô nổi bật dưới tên
    "warranty": (bool, True, None),
    "warranty_label": (str, "Bảo hành: ", None),
    "old_price_field": (str, "", None),    # cột giá cũ, hiện gạch ngang
    "price_color": (str, "red", ("red", "black")),
    "price_style": (str, "text", ("text", "box")),
    "price_size": (int, 62, (30, 90)),
    "price_align": (str, "left", ("left", "center", "right")),
    "currency": (str, "₫", ("₫", "đ", "VNĐ", "")),
    "vat_note": (str, "full", ("full", "short", "none")),
    "footer_text": (str, "", None),
    "show_code": (bool, True, None),
    "qr": (str, "none", ("none", "right", "left")),      # mã QR của link sản phẩm, đặt ở đáy thẻ
    "border": (bool, False, None),
    "screen": (str, "42", ("42", "213")),                  # khổ màn mẫu được thiết kế cho (để xem trước và gợi ý)
}
DEFAULT = {k: v[1] for k, v in SCHEMA.items()}

# Mẫu dựng sẵn; sửa được, xoá đi thì lần sau tự có lại (trừ khi đã đổi nội dung).
PRESETS = {
    "default": dict(DEFAULT),
    "khuyen-mai": dict(DEFAULT, name="Khuyến mãi nổi bật", header="red", header_left="brand", header_right="code", logo="left",
                       name_lines=2, sub_field="sku", badge_field="Khuyến mãi", old_price_field="Giá cũ",
                       price_style="box", price_align="center", vat_note="short", border=True),
    "toi-gian": dict(DEFAULT, name="Tối giản", header="line", logo="none", price_color="black", price_align="right",
                     price_size=80, warranty=False, show_code=False, currency="VNĐ"),
    "cua-hang": dict(DEFAULT, name="Cửa hàng – khuyến mãi", header="red", header_left="custom", header_text="CỬA HÀNG ABC",
                     header_right="code", logo="left", name_lines=2, sub_field="Cấu hình", badge_field="Khuyến mãi",
                     old_price_field="Giá cũ", price_style="box", price_align="center", vat_note="short",
                     footer_text="Giá áp dụng từ 15/12", border=True),
    "qr": dict(DEFAULT, name="Có mã QR link sản phẩm", logo="right", name_lines=2, qr="right", vat_note="short",
               price_size=52, show_code=False),
    # Mẫu cho màn 2.13 inch (250×122). Cỡ chữ vẫn tính theo màn 4.2 inch; màn 2.13 inch co lại khoảng 0,4 lần.
    "213-gon": dict(DEFAULT, name="2.13\" – Gọn", screen="213", logo="none", name_size=40, name_lines=2,
                    price_size=72, vat_note="short"),
    "213-gia-lon": dict(DEFAULT, name="2.13\" – Giá lớn", screen="213", header="none", logo="none", name_size=50, name_lines=2,
                        warranty=False, price_size=90, price_align="center", vat_note="short", show_code=False),
    "213-khuyen-mai": dict(DEFAULT, name="2.13\" – Khuyến mãi", screen="213", header="red", header_left="custom",
                           header_text="KHUYẾN MÃI", header_right="sku", logo="none", name_size=42, name_lines=2,
                           old_price_field="Giá cũ", price_style="box", price_size=84, price_align="center",
                           vat_note="none", show_code=False, border=True),
    "213-qr": dict(DEFAULT, name="2.13\" – Có mã QR", screen="213", logo="none", name_size=38, name_lines=2, warranty=False,
                   qr="right", price_size=80, vat_note="short", show_code=False),
}


def clean(b: dict) -> dict:
    out = {}
    for k, (typ, default, opts) in SCHEMA.items():
        v = b.get(k, default)
        try:
            if typ is bool:
                v = bool(v) if not isinstance(v, str) else v.lower() in ("1", "true", "on", "yes")
            elif typ is int:
                v = max(opts[0], min(opts[1], int(float(v))))
            else:
                v = str(v)[:120]
                if isinstance(opts, tuple) and v not in opts:
                    v = default
        except (TypeError, ValueError):
            v = default
        out[k] = v
    return out


def load() -> dict[str, dict]:
    try:
        data = json.loads(STORE.read_text("utf-8"))
    except (OSError, ValueError):
        data = {}
    data = {k: clean(v) for k, v in data.items()}
    for k, v in PRESETS.items():
        data.setdefault(k, clean(v))
    return data


def get(tid: str | None) -> dict:
    t = load()
    return t.get(tid or "default") or t["default"]


def _write(data: dict) -> None:
    """Chỉ lưu mẫu tự tạo và mẫu dựng sẵn đã bị sửa; mẫu dựng sẵn còn nguyên thì lấy từ mã."""
    keep = {k: v for k, v in data.items() if k not in PRESETS or v != clean(PRESETS[k])}
    STORE.parent.mkdir(exist_ok=True)
    STORE.write_text(json.dumps(keep, ensure_ascii=False, indent=1), "utf-8")


def save_one(tid: str, b: dict) -> str:
    tid = re.sub(r"[^a-z0-9_-]", "", (tid or "").lower())[:40]
    if not tid:
        raise ValueError("Mã mẫu không hợp lệ")
    data = load()
    data[tid] = clean(b)
    _write(data)
    return tid


def delete(tid: str) -> None:
    if tid in PRESETS:
        raise ValueError("Mẫu dựng sẵn không xoá được; hãy nhân bản rồi sửa")
    data = load()
    data.pop(tid, None)
    _write(data)


# ---------- Vẽ ----------

def _wrap(d, text: str, fnt, max_w: int) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        t = (cur + " " + word).strip()
        if d.textlength(t, font=fnt) <= max_w or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = word
    return lines + ([cur] if cur else [])


def _fit(d, text: str, style: str, start: int, stop: int, max_w: int, max_lines: int, max_h: float | None = None):
    """Cỡ chữ lớn nhất (từ start giảm dần) để chữ vừa max_lines dòng, rộng max_w, cao max_h."""
    for size in range(start, stop - 1, -2):
        f = font(size, style)
        lines = _wrap(d, text, f, max_w)
        fits = len(lines) <= max_lines and all(d.textlength(l, font=f) <= max_w for l in lines)
        if fits and (max_h is None or len(lines) * size * 1.2 <= max_h):
            return f, lines, size
    f = font(stop, style)
    return f, _wrap(d, text, f, max_w)[:max_lines], stop


def field(item: dict, name: str, code: str = "") -> str:
    if not name:
        return ""
    if name == "code":
        return code
    if name == "url":
        return str((item.get("web") or {}).get("url") or "")
    if name in prices.FIELDS:
        return str(item.get(name) or "")
    return str((item.get("extra") or {}).get(name) or "")


def draw(item: dict | None, tpl: dict, w: int, h: int, colors: int, code: str) -> Image.Image:
    img, d = new_canvas(w, h)
    k = min(w / 400, h / 300)                                  # co giãn cho màn nhỏ
    S = lambda v: max(1, round(v * k))                        # noqa: E731
    T = lambda v: max(round(v * k), 11)                       # noqa: E731  chữ nhỏ: tối thiểu 11 điểm để đọc được trên màn nhỏ
    accent = RED if colors >= 3 else BLACK
    pad = S(14)
    if not item:
        msg = "Chưa đặt mã máy" if not code else f"Chưa có giá cho mã máy {code}"
        d.rectangle([0, 0, w - 1, h - 1], outline=BLACK, width=3)
        d.text((pad, h // 2 - S(30)), msg, font=font(S(22), "bold"), fill=BLACK)
        d.text((pad, h // 2 + S(4)), "Nhập bảng giá trong trang quản lý.", font=font(S(15)), fill=BLACK)
        return quantize(img, use_red=colors >= 3, dither=False)

    # ---- Dải tiêu đề
    top = 0
    if tpl["header"] != "none":
        top = max(S(40), 18)
        band = {"black": BLACK, "red": accent}.get(tpl["header"])
        fg = WHITE if band else BLACK
        if band:
            d.rectangle([0, 0, w, top], fill=band)
        else:
            d.line([pad, top - 2, w - pad, top - 2], fill=BLACK, width=2)
        right = {"sku": item.get("sku", ""), "code": code}.get(tpl["header_right"], "")
        f_r = font(T(16), "semibold")
        right_w = d.textlength(right, font=f_r) if right else 0
        left = {"brand": item.get("brand", "").upper(), "group": item.get("group", "").upper(),
                "custom": tpl["header_text"]}.get(tpl["header_left"], "")
        if left:
            f_l, ll, _ = _fit(d, left, "bold", max(S(24), 13), T(12), int(w - 3 * pad - right_w), 1)
            d.text((pad, top // 2), ll[0] if ll else "", font=f_l, fill=fg, anchor="lm")
        if right:
            d.text((w - pad, top // 2), right, font=f_r, fill=fg, anchor="rm")
    y0 = top + S(10)

    # ---- Mã QR link sản phẩm (góc dưới); các phần khác chừa chỗ
    qr_w = 0
    url = field(item, "url")
    if tpl["qr"] != "none" and url:
        import qrcode
        qr = qrcode.QRCode(border=1, box_size=1, error_correction=qrcode.constants.ERROR_CORRECT_L)
        qr.add_data(url)
        qr.make(fit=True)
        side = S(92) if k >= 0.7 else min(h - top - S(12), w // 3)     # màn nhỏ: QR gần hết chiều cao để quét được
        qi = qr.make_image(fill_color="black", back_color="white").convert("RGB")
        qi = qi.resize((side // qi.size[0] * qi.size[0] or side, side // qi.size[0] * qi.size[0] or side), Image.NEAREST)
        qx = w - pad - qi.size[0] if tpl["qr"] == "right" else pad
        img.paste(qi, (qx, h - S(6) - qi.size[1]))
        qr_w = qi.size[0] + S(10)
    tall_qr = qr_w and k < 0.7
    qr_left = qr_w if tpl["qr"] == "left" else 0
    qr_right = qr_w if tpl["qr"] == "right" else 0

    # ---- Khối dưới, vẽ từ đáy lên
    y = h - S(6)
    code_w = 0
    if tpl["show_code"] and code:
        f_c = font(T(11))
        d.text((w - pad - qr_right, y), code, font=f_c, fill=BLACK, anchor="rb")
        code_w = d.textlength(code, font=f_c) + max(S(10), 10)
    foot = []
    vat = item.get("vat")
    if tpl["vat_note"] == "full":
        if vat is not None and item.get("price") is not None:
            foot.append(f"Đã gồm VAT {vat:g}%  ·  Chưa VAT: {prices.money(item['price'], tpl['currency'])}".replace(f"{vat:g}%", f"{vat:g}%".replace(".", ",")))
        else:
            foot.append(f"Đã gồm VAT {vat:g}%".replace(".", ",") if vat is not None else "Giá đã gồm VAT")
    elif tpl["vat_note"] == "short":
        foot.append("Giá đã gồm VAT")
    if tpl["footer_text"]:
        foot.append(tpl["footer_text"])
    f_foot = font(T(15))
    room = w - 2 * pad - qr_left - qr_right - code_w
    for line in reversed(foot):
        if d.textlength(line, font=f_foot) > room and "  ·  " in line:
            line = line.split("  ·  ")[0]                     # màn nhỏ: bỏ phần "Chưa VAT" nếu không đủ chỗ
        y -= max(S(19), T(15) + 2)
        d.text((pad + qr_left, y), line, font=f_foot, fill=BLACK)
    y -= S(4)

    # Giá
    price_text = prices.money(item.get("price_vat"), tpl["currency"])
    box = tpl["price_style"] == "box"
    pl_x, pr_x = pad + qr_left, w - pad - qr_right
    f_p, pl, ps = _fit(d, price_text, "bold", S(tpl["price_size"]), S(26), pr_x - pl_x - (S(20) if box else 0), 1)
    ph = round(ps * 1.18)
    py = y - ph
    if box:
        d.rectangle([pl_x, py, pr_x, y], fill=accent if tpl["price_color"] == "red" else BLACK)
    anchor_x = {"left": pl_x + (S(10) if box else 0), "center": (pl_x + pr_x) // 2, "right": pr_x - (S(10) if box else 0)}[tpl["price_align"]]
    anchor = {"left": "lm", "center": "mm", "right": "rm"}[tpl["price_align"]]
    color = WHITE if box else (accent if tpl["price_color"] == "red" else BLACK)
    d.text((anchor_x, py + ph // 2), pl[0] if pl else "", font=f_p, fill=color, anchor=anchor)
    y = py - S(4)

    # Hàng bảo hành và giá cũ
    warranty = tpl["warranty"] and item.get("warranty")
    old = field(item, tpl["old_price_field"])
    if warranty or old:
        f_w = font(T(17), "semibold")
        y -= max(S(24), T(17) + 3)
        if warranty:
            d.text((pad, y), tpl["warranty_label"] + item["warranty"], font=f_w, fill=BLACK)
        if old:
            digits = re.sub(r"[^\d]", "", old)
            old_s = prices.money(int(digits), tpl["currency"]) if digits else old
            ow = d.textlength(old_s, font=f_w)
            ox = w - pad - (qr_right if tall_qr else 0) - ow
            d.text((ox, y), old_s, font=f_w, fill=BLACK)
            d.line([ox, y + max(S(12), 7), ox + ow, y + max(S(12), 7)], fill=BLACK, width=2)
        y -= S(4)
    d.line([pad + (qr_left if tall_qr else 0), y, w - pad - (qr_right if tall_qr else 0), y], fill=BLACK, width=1)
    bottom = y - S(6)

    # ---- Phần giữa: logo, tên, dòng phụ, ô nổi bật
    name_x, name_w = pad, w - 2 * pad
    if tall_qr:                                                # QR cao chiếm cả cột: tên không lấn sang
        name_w -= qr_w
        name_x += qr_left
    lg = prices.logo_image(item) if tpl["logo"] != "none" else None
    if lg:
        bw = S(tpl["logo_size"])
        bh = min(round(bw * 0.75), max(S(24), bottom - y0))
        lg.thumbnail((bw, bh), Image.LANCZOS)
        bg = Image.new("RGBA", lg.size, WHITE + (255,))
        bg.alpha_composite(lg)
        lx = w - pad - lg.width if tpl["logo"] == "right" else pad
        img.paste(bg.convert("RGB"), (lx, y0 + (bh - lg.height) // 2))
        name_w -= bw + S(10)
        if tpl["logo"] == "left":
            name_x += bw + S(10)

    sub = field(item, tpl["sub_field"], code)
    badge = field(item, tpl["badge_field"], code)
    f_sub = font(T(16))
    f_badge = font(T(16), "bold")
    reserve = (max(S(22), T(16) + 3) if sub else 0) + (max(S(30), T(16) + 8) if badge else 0)
    f_n, lines, ns = _fit(d, item.get("name", ""), "bold", max(S(tpl["name_size"]), 13), T(14), name_w, tpl["name_lines"], bottom - y0 - reserve)
    cap = max(1, (bottom - y0 - reserve) // max(1, round(ns * 1.2)))
    if len(lines) > cap:                                       # không đủ chỗ: cắt tên, thêm dấu "…"
        lines = lines[:cap]
        last = lines[-1]
        while last and d.textlength(last + "…", font=f_n) > name_w:
            last = last[:-1]
        lines[-1] = last.rstrip() + "…"
    yy = y0
    for line in lines:
        d.text((name_x, yy), line, font=f_n, fill=BLACK)
        yy += round(ns * 1.2)
    if sub:
        d.text((name_x, yy + S(2)), _wrap(d, sub, f_sub, name_w)[0], font=f_sub, fill=BLACK)
        yy += S(22)
    if badge:
        t = _wrap(d, badge, f_badge, name_w - S(16))[0]
        bw_ = d.textlength(t, font=f_badge) + S(16)
        d.rounded_rectangle([name_x, yy + S(4), name_x + bw_, yy + S(28)], radius=S(5), fill=accent)
        d.text((name_x + S(8), yy + S(16)), t, font=f_badge, fill=WHITE, anchor="lm")

    if tpl["border"]:
        d.rectangle([0, 0, w - 1, h - 1], outline=BLACK, width=S(3))
    return quantize(img, use_red=colors >= 3, dither=False)


SAMPLE = {"name": "Laptop Văn Phòng 14 inch Core i5 16GB 512GB", "sku": "LT-14-I5", "brand": "Nhãn hàng A",
          "group": "Laptop", "warranty": "24 tháng", "price": 18500000, "vat": 10, "price_vat": 20350000, "extra": {}}
