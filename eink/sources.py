"""Nguồn nội dung cho từng ô màn hình. Mỗi nguồn trả về ảnh đã lượng tử hoá (0 trắng, 1 đen, 2 đỏ)."""
from __future__ import annotations

from pathlib import Path

from PIL import Image

from . import claude_usage, prices
from .render import BLACK, RED, WHITE, fit, font, new_canvas, quantize

IMAGE_DIR = Path(__file__).resolve().parent.parent / "data" / "images"

SOURCE_TYPES = {
    "image": "Ảnh tĩnh",
    "price_tag": "Bảng giá sản phẩm (theo mã máy)",
    "claude_usage": "Mức dùng Claude Code",
}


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


def _fit_text(d, text: str, style: str, sizes, max_w: int, max_lines: int):
    """Chọn cỡ chữ lớn nhất sao cho chữ vừa max_lines dòng."""
    for size in sizes:
        f = font(size, style)
        lines = _wrap(d, text, f, max_w)
        if len(lines) <= max_lines and all(d.textlength(l, font=f) <= max_w for l in lines):
            return f, lines, size
    f = font(sizes[-1], style)
    return f, _wrap(d, text, f, max_w)[:max_lines], sizes[-1]


def render_price_tag(cfg: dict, w: int, h: int, colors: int, dev: dict) -> Image.Image:
    code = prices.norm_code(dev.get("code"))
    item = prices.get(code) if code else None
    img, d = new_canvas(w, h)
    accent = RED if colors >= 3 else BLACK
    pad = 14
    if not item:
        msg = "Chưa đặt mã máy" if not code else f"Chưa có giá cho mã máy {code}"
        d.rectangle([0, 0, w - 1, h - 1], outline=BLACK, width=3)
        d.text((pad, h // 2 - 30), msg, font=font(22, "bold"), fill=BLACK)
        d.text((pad, h // 2 + 4), "Nhập bảng giá trong trang quản lý.", font=font(15), fill=BLACK)
        return quantize(img, use_red=colors >= 3, dither=False)

    # Dải trên: nhãn hàng và mã sản phẩm
    d.rectangle([0, 0, w, 40], fill=BLACK)
    sku = item["sku"]
    f_sku = font(16, "semibold")
    sku_w = d.textlength(sku, font=f_sku) if sku else 0
    f_brand, brand_lines, _ = _fit_text(d, item["brand"].upper() or " ", "bold", (24, 20, 17, 14), w - 3 * pad - sku_w, 1)
    d.text((pad, 20), brand_lines[0] if brand_lines else "", font=f_brand, fill=WHITE, anchor="lm")
    if sku:
        d.text((w - pad, 20), sku, font=f_sku, fill=WHITE, anchor="rm")

    # Logo nhóm sản phẩm (hoặc nhãn hàng) ở góc phải, tên sản phẩm chừa chỗ cho logo
    name_w = w - 2 * pad
    logo = prices.logo_path(item)
    if logo:
        box_w, box_h = 96, 72
        with Image.open(logo) as lg:
            lg = lg.convert("RGBA")
            lg.thumbnail((box_w, box_h), Image.LANCZOS)
            bg = Image.new("RGBA", lg.size, WHITE + (255,))
            bg.alpha_composite(lg)
            img.paste(bg.convert("RGB"), (w - pad - lg.width, 50 + (box_h - lg.height) // 2))
        name_w -= box_w + 10

    # Tên sản phẩm
    f_name, lines, size = _fit_text(d, item["name"], "bold", (34, 30, 26, 23, 20, 18), name_w, 3)
    y = 50
    for line in lines:
        d.text((pad, y), line, font=f_name, fill=BLACK)
        y += round(size * 1.22)

    # Khối giá ở đáy
    price_y = h - 104
    d.line([pad, price_y - 34, w - pad, price_y - 34], fill=BLACK, width=1)
    if item["warranty"]:
        d.text((pad, price_y - 28), "Bảo hành: " + item["warranty"], font=font(17, "semibold"), fill=BLACK)
    price_text = prices.money(item["price_vat"])
    f_price, pl, _ = _fit_text(d, price_text, "bold", (62, 56, 50, 44, 38), w - 2 * pad, 1)
    d.text((pad, price_y + 34), pl[0], font=f_price, fill=accent, anchor="lm")
    vat = item.get("vat")
    if vat is not None and item.get("price") is not None:
        vat_s = f"{vat:g}".replace(".", ",")
        foot = f"Đã gồm VAT {vat_s}%  ·  Chưa VAT: {prices.money(item['price'])}"
    elif vat is not None:
        foot = f"Đã gồm VAT {vat:g}%".replace(".", ",")
    else:
        foot = "Giá đã gồm VAT"
    d.text((pad, h - 30), foot, font=font(15), fill=BLACK)
    f_code = font(11)
    d.text((w - pad, h - 8), code, font=f_code, fill=BLACK, anchor="rb")
    return quantize(img, use_red=colors >= 3, dither=False)


def _num(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M".replace(".", ",")
    if n >= 10_000:
        return f"{n / 1000:.0f}K"
    if n >= 1000:
        return f"{n / 1000:.1f}K".replace(".", ",")
    return str(n)


def render_image(cfg: dict, w: int, h: int, colors: int) -> Image.Image:
    path = IMAGE_DIR / Path(cfg.get("file", "")).name
    if not path.is_file():
        raise FileNotFoundError("Chưa chọn ảnh cho ô này")
    with Image.open(path) as im:
        img = fit(im, w, h, cfg.get("fit", "cover"))
    return quantize(
        img,
        use_red=colors >= 3 and cfg.get("mode", "bwr") == "bwr",
        dither=cfg.get("dither", True),
        brightness=float(cfg.get("brightness", 1.0)),
        contrast=float(cfg.get("contrast", 1.0)),
    )


def render_claude_usage(cfg: dict, w: int, h: int, colors: int, device_name: str = "") -> Image.Image:
    s = claude_usage.summary()
    img, d = new_canvas(w, h)
    accent = RED if colors >= 3 else BLACK

    # Tiêu đề
    d.rectangle([0, 0, w, 38], fill=BLACK)
    tag = "".join(c for c in str(cfg.get("account", "")) if c.isalnum())[:4].upper()     # 4 chữ cái đầu của tài khoản
    d.text((12, 5), "CLAUDE CODE" + (f" · {tag}" if tag else ""), font=font(22, "bold"), fill=WHITE)
    stamp = s["now"].strftime("%H:%M  %d/%m")
    f_small = font(15, "semibold")
    d.text((w - 12 - d.textlength(stamp, font=f_small), 10), stamp, font=f_small, fill=WHITE)

    # Ba cột số liệu
    cols = [("5 GIỜ QUA", s["h5"]), ("HÔM NAY", s["today"]), ("7 NGÀY", s["d7"])]
    cw = w // 3
    for i, (label, b) in enumerate(cols):
        x = i * cw
        if i:
            d.line([x, 48, x, 150], fill=BLACK, width=1)
        d.text((x + 12, 46), label, font=font(13, "bold"), fill=accent if i == 0 else BLACK)
        total = b["input"] + b["output"] + b["cache_read"]
        d.text((x + 12, 62), _num(b["output"]), font=font(34, "bold"), fill=BLACK)
        d.text((x + 12, 104), "token trả lời", font=font(12), fill=BLACK)
        d.text((x + 12, 120), f"{b['messages']} lượt", font=font(13, "semibold"), fill=BLACK)
        d.text((x + 12, 136), f"tổng {_num(total)}", font=font(12), fill=BLACK)
    d.line([0, 158, w, 158], fill=BLACK, width=2)

    # Biểu đồ 24 giờ (token trả lời theo giờ)
    d.text((12, 164), "24 GIỜ GẦN NHẤT", font=font(12, "bold"), fill=BLACK)
    hours = s["hours"]
    top = max(hours) or 1
    x0, y0, bw, bh = 12, 272, (w - 24) / 24, 82
    for i, v in enumerate(hours):
        bx = x0 + i * bw
        hgt = round(v / top * bh)
        if v and hgt < 2:
            hgt = 2
        fill = accent if i >= 19 else BLACK          # 5 giờ gần nhất tô nổi
        if hgt:
            d.rectangle([bx + 1, y0 - hgt, bx + bw - 2, y0], fill=fill)
        else:
            d.line([bx + 1, y0, bx + bw - 2, y0], fill=BLACK)
    d.line([x0, y0 + 1, w - 12, y0 + 1], fill=BLACK)
    f_axis = font(11)
    for i, lab in ((0, "-24h"), (12, "-12h")):
        d.text((x0 + i * bw, y0 + 5), lab, font=f_axis, fill=BLACK)
    peak = f"đỉnh {_num(top if max(hours) else 0)}/giờ"
    d.text((w - 12 - d.textlength(peak, font=f_axis), 165), peak, font=f_axis, fill=BLACK)

    # Chân trang
    last = s["last_activity"]
    foot = "hoạt động cuối " + last.strftime("%H:%M %d/%m") if last else "chưa có hoạt động"
    d.text((w - 12 - d.textlength(foot, font=f_axis), y0 + 5), foot, font=f_axis, fill=BLACK)
    return quantize(img, use_red=colors >= 3, dither=False)


def signature(cfg: dict, dev: dict | None = None) -> str:
    """Chuỗi đại diện cho nội dung; không đổi thì không cần gửi lại (đỡ hao màn eink)."""
    kind = cfg.get("type")
    if kind == "price_tag":
        code = prices.norm_code((dev or {}).get("code"))
        item = prices.get(code) if code else None
        logo = prices.logo_path(item) if item else None
        return f"price|{code}|{item}|{logo.stat().st_mtime if logo else 0}"
    if kind == "image":
        p = IMAGE_DIR / Path(cfg.get("file", "")).name
        mt = p.stat().st_mtime if p.is_file() else 0
        return f"image|{p.name}|{mt}|{cfg.get('fit')}|{cfg.get('mode')}|{cfg.get('dither')}|{cfg.get('brightness')}|{cfg.get('contrast')}"
    if kind == "claude_usage":
        s = claude_usage.summary()
        return f"claude|{cfg.get('account', '')}|" + "|".join(str(s[k][f]) for k in ("h5", "today", "d7") for f in ("messages", "output")) + "|" + ",".join(map(str, s["hours"]))
    return str(cfg)


def render(cfg: dict, dev: dict) -> Image.Image:
    kind = cfg.get("type")
    model = dev["model"]
    w, h, colors = model["width"], model["height"], model["colors"]
    if kind == "image":
        return render_image(cfg, w, h, colors)
    if kind == "price_tag":
        return render_price_tag(cfg, w, h, colors, dev)
    if kind == "claude_usage":
        return render_claude_usage(cfg, w, h, colors, dev.get("label", ""))
    raise ValueError(f"Nguồn nội dung không hỗ trợ: {kind}")
