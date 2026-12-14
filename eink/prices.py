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
    "url": ("link", "linksanpham", "url", "duongdan", "web", "trangweb"),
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


def parse(filename: str, data: bytes) -> tuple[dict[str, dict], list[str], list[str]]:
    """Trả về ({mã máy: sản phẩm}, [cảnh báo], [cột tự thêm]). Cột không nhận ra được giữ làm cột tự thêm."""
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
    used = set(header.values())
    extras = {i: str(h).strip() for i, h in enumerate(rows[0]) if i not in used and str(h or "").strip()}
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
            "extra": {n: str(r[i]).strip() for i, n in extras.items() if i < len(r) and r[i] not in (None, "")},
        }
        url = str(get("url") or "").strip()
        if url.lower().startswith(("http://", "https://")):
            out[code]["web"] = {"url": url, "on": True, "hint": ""}
    return out, warn, list(extras.values())


def load() -> dict[str, dict]:
    return json.loads(STORE.read_text("utf-8")) if STORE.is_file() else {}


def save(items: dict[str, dict]) -> None:
    STORE.parent.mkdir(exist_ok=True)
    STORE.write_text(json.dumps(items, ensure_ascii=False, indent=2), "utf-8")


def get(code: str) -> dict | None:
    return load().get(norm_code(code))


def money(n: int | None, currency: str = "₫") -> str:
    if n is None:
        return "—"
    s = f"{n:,}".replace(",", ".")
    return f"{s} {currency}" if currency else s


# ---------- Cột tự thêm và sửa từng dòng ----------

COLUMNS_FILE = STORE.parent / "price_columns.json"
FIELDS = ("name", "sku", "brand", "group", "warranty")


def columns() -> list[str]:
    try:
        return list(json.loads(COLUMNS_FILE.read_text("utf-8")))
    except (OSError, ValueError):
        return []


def _save_columns(cols: list[str]) -> None:
    COLUMNS_FILE.parent.mkdir(exist_ok=True)
    COLUMNS_FILE.write_text(json.dumps(cols, ensure_ascii=False), "utf-8")


def add_columns(names) -> list[str]:
    cols = columns()
    for n in names:
        n = str(n).strip()[:40]
        if n and n not in cols:
            cols.append(n)
    _save_columns(cols)
    return cols


def remove_column(name: str) -> list[str]:
    cols = [c for c in columns() if c != name]
    _save_columns(cols)
    items = load()
    for it in items.values():
        it.get("extra", {}).pop(name, None)
    save(items)
    return cols


def normalize(b: dict) -> dict:
    """Chuẩn hoá một dòng nhận từ giao diện. Giá gồm VAT tính lại từ giá chưa VAT nếu có."""
    item = {k: str(b.get(k) or "").strip()[:300] for k in FIELDS}
    price, vat, price_vat = _money(b.get("price")), _percent(b.get("vat")), _money(b.get("price_vat"))
    if b.get("prefer") == "price_vat" and price_vat is not None:      # sửa tay giá gồm VAT: tính ngược giá chưa VAT
        price = round(price_vat / (1 + vat / 100)) if vat else None
    elif price is not None:
        price_vat = round(price * (1 + (vat or 0) / 100))
    item.update(price=price, vat=vat, price_vat=price_vat)
    item["extra"] = {str(k)[:40]: str(v).strip()[:300] for k, v in (b.get("extra") or {}).items() if str(v).strip()}
    if str(b.get("template") or "").strip():
        item["template"] = str(b["template"]).strip()[:40]          # mẫu thẻ giá riêng cho sản phẩm này
    w = b.get("web") or {}
    if w.get("url"):
        item["web"] = {"url": str(w["url"]).strip()[:500], "on": bool(w.get("on")), "hint": str(w.get("hint") or "").strip()[:60],
                       **{k: w[k] for k in ("checked", "price", "how", "error") if k in w}}
    return item


def upsert(old_code: str, b: dict) -> str:
    code = norm_code(b.get("code") or old_code)
    if not code:
        raise ValueError("Thiếu mã máy")
    items = load()
    old = norm_code(old_code)
    if code != old and code in items:
        raise ValueError(f"Mã máy {code} đã có trong bảng giá")
    if old and old != code:
        items.pop(old, None)
    items[code] = normalize(b)
    save(items)
    return code


def delete(code: str) -> None:
    items = load()
    items.pop(norm_code(code), None)
    save(items)
