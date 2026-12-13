"""Chuyển ảnh thành dữ liệu 3 màu (trắng / đen / đỏ) cho màn eink."""
from __future__ import annotations

import io

from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

WHITE, BLACK, RED = (255, 255, 255), (0, 0, 0), (255, 0, 0)
_REV = bytes(int(f"{i:08b}"[::-1], 2) for i in range(256))
_FONT_DIR = "C:/Windows/Fonts/"
_FONTS = {"regular": "segoeui.ttf", "bold": "segoeuib.ttf", "semibold": "seguisb.ttf", "mono": "consola.ttf"}


def font(size: int, style: str = "regular") -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(_FONT_DIR + _FONTS.get(style, _FONTS["regular"]), size)
    except OSError:
        return ImageFont.load_default()


def new_canvas(w: int, h: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    """Khung vẽ cho bảng thông tin: chữ không khử răng cưa để sắc nét trên eink."""
    img = Image.new("RGB", (w, h), WHITE)
    d = ImageDraw.Draw(img)
    d.fontmode = "1"
    return img, d


def _palette_image(use_red: bool) -> Image.Image:
    pal = list(WHITE + BLACK + (RED if use_red else BLACK))
    pal += list(BLACK) * (256 - len(pal) // 3)
    p = Image.new("P", (1, 1))
    p.putpalette(pal)
    return p


def fit(img: Image.Image, w: int, h: int, mode: str = "cover") -> Image.Image:
    img = ImageOps.exif_transpose(img).convert("RGB")
    if mode == "cover":
        return ImageOps.fit(img, (w, h), Image.LANCZOS)
    out = Image.new("RGB", (w, h), WHITE)
    c = ImageOps.contain(img, (w, h), Image.LANCZOS)
    out.paste(c, ((w - c.width) // 2, (h - c.height) // 2))
    return out


def quantize(img: Image.Image, use_red: bool = True, dither: bool = True, brightness: float = 1.0, contrast: float = 1.0) -> Image.Image:
    """Trả về ảnh chế độ P với chỉ số 0 = trắng, 1 = đen, 2 = đỏ."""
    img = img.convert("RGB")
    if brightness != 1.0:
        img = ImageEnhance.Brightness(img).enhance(brightness)
    if contrast != 1.0:
        img = ImageEnhance.Contrast(img).enhance(contrast)
    q = img.quantize(palette=_palette_image(use_red), dither=Image.FLOYDSTEINBERG if dither else Image.NONE)
    lut = [0, 1, 2 if use_red else 1] + [1] * 253
    return q.point(lut)


def _plane(q: Image.Image, index: int) -> bytes:
    if q.width % 8:
        raise ValueError("chiều rộng phải chia hết cho 8")
    idx = Image.frombytes("L", q.size, q.tobytes())      # bỏ bảng màu, giữ nguyên chỉ số
    mask = idx.point([255 if i == index else 0 for i in range(256)]).convert("1", dither=Image.NONE)
    return mask.tobytes().translate(_REV)


def planes(q: Image.Image) -> tuple[bytes, bytes | None]:
    black, red = _plane(q, 1), _plane(q, 2)
    return black, (red if any(red) else None)


def preview_png(q: Image.Image, scale: int = 1) -> bytes:
    p = q.copy()
    p.putpalette(list(WHITE + BLACK + RED) + [0] * (253 * 3))
    rgb = p.convert("RGB")
    if scale > 1:
        rgb = rgb.resize((rgb.width * scale, rgb.height * scale), Image.NEAREST)
    buf = io.BytesIO()
    rgb.save(buf, "PNG")
    return buf.getvalue()
