"""Nguồn nội dung cho từng ô màn hình. Mỗi nguồn trả về ảnh đã lượng tử hoá (0 trắng, 1 đen, 2 đỏ)."""
from __future__ import annotations

from pathlib import Path

from PIL import Image

from . import claude_usage, design, prices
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
    return design.draw(item, design.get(template_for(cfg, item)), w, h, colors, code)


def template_for(cfg: dict, item: dict | None) -> str | None:
    """Mẫu chọn riêng cho sản phẩm trong bảng giá được ưu tiên hơn mẫu của ô."""
    return (item or {}).get("template") or cfg.get("template")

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
        return f"price|{code}|{item}|{prices.logo_signature(item) if item else 0}|{design.get(template_for(cfg, item))}"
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
