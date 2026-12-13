"""Bảng giá sản phẩm theo mã máy: nhập từ CSV/XLSX, lưu ở data/prices.json."""
from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
from pathlib import Path

STORE = Path(__file__).resolve().parent.parent / "data" / "prices.json"

# tên cột (đã bỏ dấu, bỏ ký tự lạ) -> trường
COLUMNS = {
    "code": ("mamay", "may", "mathietbi", "thietbi", "device", "devicecode"),
    "name": ("ten", "tensanpham", "tenhang", "sanpham", "name", "product"),
    "sku": ("ma", "masp", "masanpham", "mahang", "sku", "model"),
    "brand": ("nhanhang", "nhanhieu", "thuonghieu", "hang", "brand"),
    "warranty": ("baohanh", "warranty"),
    "group": ("nhom", "nhomsanpham", "nhomhang", "loai", "danhmuc", "group", "category"),
    "price": ("gia", "giaban", "dongia", "giachuavat", "giatruocvat", "price"),
    "vat": ("vat", "thue", "thuevat", "thuesuat", "vatpercent"),
    "price_vat": ("giagomvat", "giacovat", "giasauvat", "giadagomvat", "pricevat"),
}
_LOOKUP = {alias: field for field, aliases in COLUMNS.items() for alias in aliases}


def _norm(s) -> str:
    s = unicodedata.normalize("NFD", str(s or "").replace("đ", "d").replace("Đ", "D"))
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in s if unicodedata.category(c) != "Mn").lower())


LOGO_DIR = STORE.parent / "logos"


def logo_slug(name: str) -> str:
    return _norm(name)[:60]


LOGO_META = LOGO_DIR / "groups.json"


def logo_meta() -> dict:
    """{slug: {"name": tên hiển thị, "mode": "auto" | "none" | "file" | <id biểu tượng>}}"""
    try:
        return json.loads(LOGO_META.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def set_logo(name: str, mode: str | None = None, remove: bool = False) -> str:
    slug = logo_slug(name)
    if not slug:
        raise ValueError("Thiếu tên nhóm")
    meta = logo_meta()
    f = LOGO_DIR / f"{slug}.png"
    if remove:
        meta.pop(slug, None)
        f.unlink(missing_ok=True)
    else:
        entry = meta.setdefault(slug, {"name": name.strip()})
        if mode:
            entry["mode"] = mode
            if mode != "file":
                f.unlink(missing_ok=True)
    LOGO_DIR.mkdir(parents=True, exist_ok=True)
    LOGO_META.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return slug


def _resolve(slug: str, name: str, auto: bool, meta: dict) -> tuple[str, str | None]:
    """-> (kind, icon_id): kind là "file" | "icon" | "none"."""
    from . import icons
    mode = meta.get(slug, {}).get("mode", "auto")
    has_file = (LOGO_DIR / f"{slug}.png").is_file()
    if mode == "none":
        return "none", None
    if mode in icons.ICONS:
        return "icon", mode
    if has_file:
        return "file", None
    guess = icons.match(name) if auto else None
    return ("icon", guess) if guess else ("none", None)


def logo_image(item: dict):
    """Ảnh logo/biểu tượng cho thẻ giá: ưu tiên nhóm sản phẩm, sau đó nhãn hàng.

    Nhóm chưa đặt gì thì tự chọn biểu tượng vẽ sẵn theo tên (ví dụ "Laptop", "Chuột").
    """
    from PIL import Image
    from . import icons
    meta = logo_meta()
    for key in ("group", "brand"):
        name = item.get(key, "")
        slug = logo_slug(name)
        if not slug:
            continue
        kind, icon_id = _resolve(slug, name, key == "group", meta)
        if kind == "file":
            return Image.open(LOGO_DIR / f"{slug}.png").convert("RGBA")
        if kind == "icon":
            return icons.render(icon_id)
    return None


def logo_signature(item: dict) -> str:
    meta = logo_meta()
    out = []
    for key in ("group", "brand"):
        name = item.get(key, "")
        slug = logo_slug(name)
        if slug:
            f = LOGO_DIR / f"{slug}.png"
            out.append(f"{_resolve(slug, name, key == 'group', meta)}{f.stat().st_mtime if f.is_file() else 0}")
    return "|".join(out)


def logo_by_slug(slug: str):
    """Ảnh đang dùng cho một nhóm/nhãn hàng (để xem trước trên giao diện)."""
    for g in groups():
        if g["slug"] == slug:
            return logo_image({"group" if g["is_group"] else "brand": g["name"]})
    return None


def groups() -> list[dict]:
    """Nhóm và nhãn hàng trong bảng giá, cộng các nhóm tạo tay, kèm biểu tượng đang dùng."""
    meta = logo_meta()
    names: dict[str, list] = {}       # slug -> [tên, là nhóm?, số sản phẩm]
    for it in load().values():
        for key in ("group", "brand"):
            n = it.get(key, "")
            s = logo_slug(n)
            if s:
                e = names.setdefault(s, [n, False, 0])
                e[1] = e[1] or key == "group"
                e[2] += 1
    for s, m in meta.items():
        names.setdefault(s, [m.get("name", s), True, 0])
    out = []
    for s, (n, is_group, count) in sorted(names.items(), key=lambda x: (not x[1][1], x[1][0].lower())):
        kind, icon_id = _resolve(s, n, is_group, meta)
        out.append({"slug": s, "name": n, "is_group": is_group, "count": count, "custom": s in meta and count == 0,
                    "mode": meta.get(s, {}).get("mode", "auto"), "kind": kind, "icon": icon_id, "has_logo": kind != "none"})
    return out

def norm_code(s) -> str:
    return re.sub(r"\s+", "", str(s or "")).upper()


def _money(v) -> int | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return round(v)
    digits = re.sub(r"[^\d]", "", str(v))
    return int(digits) if digits else None


def _percent(v) -> float | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        f = float(v)
    else:
        m = re.search(r"\d+(?:[.,]\d+)?", str(v))
        if not m:
            return None
        f = float(m.group().replace(",", "."))
    return f * 100 if 0 < f < 1 else f


def _rows(filename: str, data: bytes) -> list[list]:
    if filename.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        ws = load_workbook(io.BytesIO(data), read_only=True, data_only=True).active
        return [list(r) for r in ws.iter_rows(values_only=True)]
    text = data.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return list(csv.reader(io.StringIO(text), dialect))


def parse(filename: str, data: bytes) -> tuple[dict[str, dict], list[str]]:
    """Trả về ({mã máy: sản phẩm}, [cảnh báo])."""
    rows = [r for r in _rows(filename, data) if any(c not in (None, "") for c in r)]
    if not rows:
        raise ValueError("File trống")
    header = {}
    for i, h in enumerate(rows[0]):
        f = _LOOKUP.get(_norm(h))
        if f and f not in header:
            header[f] = i
    if "code" not in header:
        raise ValueError('Thiếu cột "Mã máy"')
    if "name" not in header:
        raise ValueError('Thiếu cột "Tên"')
    out, warn = {}, []
    for n, r in enumerate(rows[1:], start=2):
        get = lambda f: r[header[f]] if f in header and header[f] < len(r) else None   # noqa: E731
        code = norm_code(get("code"))
        if not code:
            warn.append(f"Dòng {n}: thiếu mã máy, bỏ qua")
            continue
        price, vat, price_vat = _money(get("price")), _percent(get("vat")), _money(get("price_vat"))
        if price_vat is None and price is not None:
            price_vat = round(price * (1 + (vat or 0) / 100))
        if price_vat is None:
            warn.append(f"Dòng {n} ({code}): thiếu giá")
        if code in out:
            warn.append(f"Dòng {n}: mã máy {code} bị lặp, lấy dòng sau")
        out[code] = {
            "name": str(get("name") or "").strip(), "sku": str(get("sku") or "").strip(),
            "brand": str(get("brand") or "").strip(), "warranty": str(get("warranty") or "").strip(),
            "group": str(get("group") or "").strip(),
            "price": price, "vat": vat, "price_vat": price_vat,
        }
    return out, warn


def load() -> dict[str, dict]:
    return json.loads(STORE.read_text("utf-8")) if STORE.is_file() else {}


def save(items: dict[str, dict]) -> None:
    STORE.parent.mkdir(exist_ok=True)
    STORE.write_text(json.dumps(items, ensure_ascii=False, indent=2), "utf-8")


def get(code: str) -> dict | None:
    return load().get(norm_code(code))


def money(n: int | None) -> str:
    return "—" if n is None else f"{n:,}".replace(",", ".") + " ₫"
