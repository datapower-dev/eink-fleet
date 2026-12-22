"""Ảnh cá nhân: chỉnh ảnh (cắt, thu phóng, xoay, sáng, tương phản…) và chèn chữ định dạng.

Cài đặt chỉnh sửa lưu theo tên file trong data/photos.json; ảnh gốc giữ nguyên trong data/images.
"""
from __future__ import annotations

import json
import random
import threading
from collections import OrderedDict
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

from .render import BLACK, RED, WHITE, quantize

try:                                    # ảnh HEIC từ iPhone
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

ROOT = Path(__file__).resolve().parent.parent
IMAGE_DIR = ROOT / "data" / "images"
STORE = ROOT / "data" / "photos.json"
_FONT_DIR = "C:/Windows/Fonts/"
EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".heic", ".heif"}

# Phông có đủ dấu tiếng Việt sẵn trên Windows (đã kiểm từng chữ ạ ợ ở ữ ậ ẵ ư ơ ỹ):
# tên hiển thị, file theo kiểu (r thường, b đậm, i nghiêng, bi đậm nghiêng)
FONTS = {
    "segoe": ("Segoe UI", {"r": "segoeui", "b": "segoeuib", "i": "segoeuii", "bi": "segoeuiz"}),
    "segoe_light": ("Segoe UI mảnh", {"r": "segoeuil", "b": "seguisb", "i": "seguili", "bi": "seguisbi"}),
    "segoe_black": ("Segoe UI rất đậm (áp phích)", {"r": "seguibl", "b": "seguibl"}),
    "arial": ("Arial", {"r": "arial", "b": "arialbd", "i": "ariali", "bi": "arialbi"}),
    "verdana": ("Verdana", {"r": "verdana", "b": "verdanab", "i": "verdanai"}),
    "tahoma": ("Tahoma", {"r": "tahoma", "b": "tahomabd"}),
    "calibri": ("Calibri", {"r": "calibri", "b": "calibrib", "i": "calibrii"}),
    "candara": ("Candara (mềm mại)", {"r": "Candara", "b": "Candarab", "i": "Candarai"}),
    "corbel": ("Corbel", {"r": "corbel", "b": "corbelb", "i": "corbeli"}),
    "bahnschrift": ("Bahnschrift (gọn, hiện đại)", {"r": "bahnschrift"}),
    "times": ("Times New Roman", {"r": "times", "b": "timesbd", "i": "timesi", "bi": "timesbi"}),
    "palatino": ("Palatino (cổ điển)", {"r": "pala", "b": "palab", "i": "palai"}),
    "constantia": ("Constantia (trang nhã)", {"r": "constan", "b": "constanb", "i": "constani"}),
    "consolas": ("Consolas (đơn cách)", {"r": "consola", "b": "consolab"}),
}
COLORS = ("black", "red", "white")

DEFAULT_EDIT = {
    "bg": "image",          # image | white | black | red  (nền màu: trang chữ không cần ảnh)
    "fit": "cover",         # cover (lấp đầy, cắt bớt) | contain (vừa khung)
    "zoom": 1.0, "cx": 0.5, "cy": 0.5,
    "rotate": 0, "flip": False,
    "brightness": 1.0, "contrast": 1.0, "sharpness": 1.0,
    "mode": "bwr",          # bwr | bw
    "dither": True,
    "border": "none", "border_w": 4,
    "texts": [],
}
DEFAULT_TEXT = {
    "text": "", "font": "segoe", "size": 32, "bold": False, "italic": False, "underline": False, "upper": False,
    "color": "black", "outline": "none", "outline_w": 2, "bg": "none",
    "align": "center", "x": 0.5, "y": 0.85, "width": 0.92, "spacing": 1.15,
}
# Kiểu chữ dựng sẵn cho nhanh
TEXT_PRESETS = {
    "caption": ("Chú thích dưới ảnh", {"font": "segoe", "size": 24, "bold": True, "color": "black", "bg": "white", "outline": "none", "align": "center", "x": 0.5, "y": 0.9}),
    "title": ("Tiêu đề lớn màu đỏ", {"font": "segoe", "size": 46, "bold": True, "color": "red", "bg": "none", "outline": "white", "outline_w": 3, "align": "center", "x": 0.5, "y": 0.14, "upper": True}),
    "quote": ("Trích dẫn nghiêng", {"font": "constantia", "size": 26, "bold": False, "italic": True, "color": "black", "bg": "white", "align": "center", "x": 0.5, "y": 0.5, "width": 0.8, "spacing": 1.3}),
    "badge": ("Nhãn góc", {"font": "arial", "size": 20, "bold": True, "color": "white", "bg": "red", "outline": "none", "align": "left", "x": 0.04, "y": 0.08, "width": 0.6, "upper": True}),
    "hand": ("Chữ ký mềm", {"font": "candara", "size": 28, "bold": False, "italic": True, "color": "black", "bg": "none", "outline": "white", "outline_w": 2, "align": "right", "x": 0.95, "y": 0.86}),
    "poster": ("Chữ áp phích", {"font": "segoe_black", "size": 56, "color": "white", "outline": "black", "outline_w": 3, "bg": "none", "align": "center", "x": 0.5, "y": 0.5, "upper": True}),
}

_lock = threading.Lock()


# ---------- lưu trữ ----------

def _f(v, lo, hi, default):
    try:
        return min(hi, max(lo, float(v)))
    except (TypeError, ValueError):
        return default


def clean_text(t: dict) -> dict:
    o = dict(DEFAULT_TEXT)
    t = t or {}
    o["text"] = str(t.get("text", ""))[:500]
    o["font"] = t.get("font") if t.get("font") in FONTS else "segoe"
    o["size"] = int(_f(t.get("size"), 8, 200, 32))
    for k in ("bold", "italic", "underline", "upper"):
        o[k] = bool(t.get(k))
    o["color"] = t.get("color") if t.get("color") in COLORS else "black"
    o["outline"] = t.get("outline") if t.get("outline") in COLORS + ("none",) else "none"
    o["outline_w"] = int(_f(t.get("outline_w"), 1, 8, 2))
    o["bg"] = t.get("bg") if t.get("bg") in COLORS + ("none",) else "none"
    o["align"] = t.get("align") if t.get("align") in ("left", "center", "right") else "center"
    o["x"], o["y"] = _f(t.get("x"), 0, 1, 0.5), _f(t.get("y"), 0, 1, 0.85)
    o["width"] = _f(t.get("width"), 0.1, 1, 0.92)
    o["spacing"] = _f(t.get("spacing"), 0.8, 2.5, 1.15)
    return o


def clean(e: dict) -> dict:
    e = e or {}
    o = dict(DEFAULT_EDIT)
    o["bg"] = e.get("bg") if e.get("bg") in ("image", "white", "black", "red") else "image"
    o["fit"] = "contain" if e.get("fit") == "contain" else "cover"
    o["zoom"] = _f(e.get("zoom"), 1, 5, 1.0)
    o["cx"], o["cy"] = _f(e.get("cx"), 0, 1, 0.5), _f(e.get("cy"), 0, 1, 0.5)
    o["rotate"] = int(e.get("rotate") or 0) % 360 // 90 * 90
    o["flip"] = bool(e.get("flip"))
    o["brightness"] = _f(e.get("brightness"), 0.3, 2.5, 1.0)
    o["contrast"] = _f(e.get("contrast"), 0.3, 2.5, 1.0)
    o["sharpness"] = _f(e.get("sharpness"), 0, 3, 1.0)
    o["mode"] = "bw" if e.get("mode") == "bw" else "bwr"
    o["dither"] = e.get("dither", True) is not False
    o["border"] = e.get("border") if e.get("border") in ("none", "black", "red") else "none"
    o["border_w"] = int(_f(e.get("border_w"), 1, 20, 4))
    o["texts"] = [clean_text(t) for t in (e.get("texts") or [])[:12]]
    return o


def load() -> dict:
    try:
        return json.loads(STORE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(STORE)


def get(name: str) -> dict | None:
    e = load().get(Path(name).name)
    return clean(e) if e is not None else None


def put(name: str, edit: dict) -> dict:
    name = Path(name).name
    if not (IMAGE_DIR / name).is_file():
        raise FileNotFoundError("Không có ảnh này")
    with _lock:
        data = load()
        data[name] = clean(edit)
        _save(data)
    return data[name]


def remove(name: str) -> None:
    name = Path(name).name
    with _lock:
        data = load()
        data.pop(name, None)
        _save(data)
    (IMAGE_DIR / name).unlink(missing_ok=True)


def listing() -> list[dict]:
    edits = load()
    out = []
    for p in sorted(IMAGE_DIR.glob("*"), key=lambda p: -p.stat().st_mtime):
        if p.is_file() and p.suffix.lower() in EXTS:
            e = edits.get(p.name)
            out.append({"name": p.name, "mtime": p.stat().st_mtime, "edited": e is not None,
                        "texts": len((e or {}).get("texts") or []), "page": (e or {}).get("bg", "image") != "image"})
    return out


def blank_page(color: str = "white") -> str:
    """Tạo trang chữ trống (nền màu, không cần ảnh)."""
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    n = 1
    while (IMAGE_DIR / f"trang-chu-{n}.png").exists():
        n += 1
    name = f"trang-chu-{n}.png"
    rgb = {"white": WHITE, "black": BLACK, "red": RED}.get(color, WHITE)
    Image.new("RGB", (400, 300), rgb).save(IMAGE_DIR / name)
    put(name, {"bg": color if color in ("white", "black", "red") else "white",
               "texts": [dict(DEFAULT_TEXT, text="Nhập chữ ở đây", size=40, bold=True, y=0.5)]})
    return name


# ---------- vẽ ----------

_cache: OrderedDict = OrderedDict()


def _source(path: Path) -> Image.Image:
    """Ảnh gốc đã xoay theo EXIF và thu nhỏ còn tối đa 1600 px (đủ cho màn eink, xem trước nhanh)."""
    key = (str(path), path.stat().st_mtime)
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    with Image.open(path) as im:
        im.draft("RGB", (1600, 1600))
        img = ImageOps.exif_transpose(im).convert("RGB")
    img.thumbnail((1600, 1600), Image.LANCZOS)
    _cache[key] = img
    while len(_cache) > 12:
        _cache.popitem(last=False)
    return img


def _photo(img: Image.Image, e: dict, w: int, h: int) -> Image.Image:
    if e["rotate"]:
        img = img.rotate(-e["rotate"], expand=True)
    if e["flip"]:
        img = ImageOps.mirror(img)
    if e["fit"] == "contain":
        out = Image.new("RGB", (w, h), WHITE)
        c = ImageOps.contain(img, (w, h), Image.LANCZOS)
        out.paste(c, (round((w - c.width) * e["cx"]), round((h - c.height) * e["cy"])))
        img = out
    else:
        iw, ih = img.size
        r = w / h
        cw, ch = (ih * r, ih) if iw / ih > r else (iw, iw / r)
        cw, ch = cw / e["zoom"], ch / e["zoom"]
        x0 = min(max(e["cx"] * iw - cw / 2, 0), iw - cw)
        y0 = min(max(e["cy"] * ih - ch / 2, 0), ih - ch)
        img = img.resize((w, h), Image.LANCZOS, box=(x0, y0, x0 + cw, y0 + ch))
    if e["sharpness"] != 1.0:
        img = ImageEnhance.Sharpness(img).enhance(e["sharpness"])
    return img


def _font(t: dict, size: int) -> ImageFont.FreeTypeFont:
    files = FONTS[t["font"]][1]
    key = ("b" if t["bold"] else "") + ("i" if t["italic"] else "") or "r"
    name = files.get(key) or files.get("b" if t["bold"] else "r") or files["r"]
    try:
        return ImageFont.truetype(_FONT_DIR + name + ".ttf", size)
    except OSError:
        return ImageFont.load_default()


def _wrap(d: ImageDraw.ImageDraw, text: str, f, max_w: float) -> list[str]:
    out = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split(" "):
            t = (cur + " " + word) if cur else word
            if d.textlength(t, font=f) <= max_w or not cur:
                cur = t
            else:
                out.append(cur)
                cur = word
        out.append(cur)
    return out


def _draw_text(q: Image.Image, t: dict, colors: int) -> None:
    text = t["text"].upper() if t["upper"] else t["text"]
    if not text.strip():
        return
    w, h = q.size
    k = min(w / 400, h / 300)
    idx = {"white": 0, "black": 1, "red": 2 if colors >= 3 else 1}
    size = max(6, round(t["size"] * k))
    f = _font(t, size)
    d = ImageDraw.Draw(q)
    d.fontmode = "1"                                   # chữ không khử răng cưa: sắc nét trên eink
    lines = _wrap(d, text, f, t["width"] * w)
    lh = round(size * t["spacing"])
    block_h = lh * len(lines)
    top = round(t["y"] * h - block_h / 2)
    top = min(max(top, 0), max(h - block_h, 0))
    ax = t["x"] * w
    pos = []
    for i, line in enumerate(lines):
        lw = d.textlength(line, font=f)
        lx = ax if t["align"] == "left" else ax - lw / 2 if t["align"] == "center" else ax - lw
        lx = min(max(lx, 0), max(w - lw, 0))
        pos.append((lx, top + i * lh, lw, line))
    stroke = round(t["outline_w"] * k) if t["outline"] != "none" else 0
    if t["bg"] != "none":
        pad = max(3, round(size * 0.28))
        x0 = min(p[0] for p in pos) - pad
        x1 = max(p[0] + p[2] for p in pos) + pad
        d.rectangle([max(x0, 0), max(top - pad // 2, 0), min(x1, w - 1), min(top + block_h + pad // 2, h - 1)], fill=idx[t["bg"]])
    asc = f.getmetrics()[0] if hasattr(f, "getmetrics") else size
    for lx, ly, lw, line in pos:
        y = ly + (lh - size) / 2
        d.text((lx, y), line, font=f, fill=idx[t["color"]],
               stroke_width=stroke, stroke_fill=idx[t["outline"]] if stroke else None)
        if t["underline"] and line:
            uy = y + asc + max(1, size // 14)
            d.line([lx, uy, lx + lw, uy], fill=idx[t["color"]], width=max(1, size // 14))


def render(name: str, w: int, h: int, colors: int, edit: dict | None = None, fallback: dict | None = None) -> Image.Image:
    """Vẽ ảnh đã chỉnh cho màn w×h; trả ảnh chỉ số màu (0 trắng, 1 đen, 2 đỏ).

    edit=None: dùng chỉnh sửa đã lưu; chưa có thì lấy các thông số cũ của ô (fallback)."""
    name = Path(name or "").name
    e = clean(edit) if edit is not None else get(name)
    if e is None:
        fb = fallback or {}
        e = clean({k: fb[k] for k in ("fit", "mode", "dither", "brightness", "contrast") if k in fb})
    use_red = colors >= 3 and e["mode"] == "bwr"
    if e["bg"] != "image":
        base = Image.new("RGB", (w, h), {"white": WHITE, "black": BLACK, "red": RED if colors >= 3 else BLACK}[e["bg"]])
        q = quantize(base, use_red=colors >= 3, dither=False)
    else:
        path = IMAGE_DIR / name
        if not name or not path.is_file():
            raise FileNotFoundError("Chưa chọn ảnh cho ô này")
        q = quantize(_photo(_source(path), e, w, h), use_red=use_red, dither=e["dither"],
                     brightness=e["brightness"], contrast=e["contrast"])
    if e["border"] != "none":
        d = ImageDraw.Draw(q)
        bw = max(1, round(e["border_w"] * min(w / 400, h / 300)))
        d.rectangle([0, 0, w - 1, h - 1], outline=2 if e["border"] == "red" and colors >= 3 else 1, width=bw)
    for t in e["texts"]:
        _draw_text(q, t, colors)
    return q


def signature(name: str) -> str:
    p = IMAGE_DIR / Path(name or "").name
    return f"{p.name}|{p.stat().st_mtime if p.is_file() else 0}|{json.dumps(get(p.name), sort_keys=True)}"


# ---------- bộ ảnh xoay vòng ----------

def album(cfg: dict) -> list[str]:
    have = {p["name"] for p in listing()}
    names = [n for n in cfg.get("album") or [] if n in have]
    return names or sorted(have)


def current(cfg: dict) -> str:
    names = album(cfg)
    if not names:
        raise FileNotFoundError("Chưa có ảnh nào trong bộ ảnh")
    return cfg.get("current") if cfg.get("current") in names else names[0]


def advance(cfg: dict) -> str:
    """Chọn ảnh tiếp theo (theo thứ tự hoặc ngẫu nhiên) và ghi vào cfg["current"]."""
    names = album(cfg)
    if not names:
        raise FileNotFoundError("Chưa có ảnh nào trong bộ ảnh")
    cur = cfg.get("current") if cfg.get("current") in names else names[0]     # chưa đổi lần nào: đang hiện ảnh đầu
    if cfg.get("order") == "random" and len(names) > 1:
        nxt = random.choice([n for n in names if n != cur])
    else:
        nxt = names[(names.index(cur) + 1) % len(names)]
    cfg["current"] = nxt
    return nxt
