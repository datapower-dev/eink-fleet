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


def logo_path(item: dict) -> Path | None:
    """Logo của nhóm sản phẩm; nếu nhóm chưa có logo thì dùng logo nhãn hàng."""
    for key in ("group", "brand"):
        slug = logo_slug(item.get(key, ""))
        if slug and (LOGO_DIR / f"{slug}.png").is_file():
            return LOGO_DIR / f"{slug}.png"
    return None


def groups() -> list[dict]:
    """Các nhóm và nhãn hàng có trong bảng giá, kèm trạng thái đã có logo hay chưa."""
    names: dict[str, str] = {}
    for it in load().values():
        for key in ("group", "brand"):
            n = it.get(key, "")
            if logo_slug(n):
                names.setdefault(logo_slug(n), n)
    return [{"slug": s, "name": n, "has_logo": (LOGO_DIR / f"{s}.png").is_file()} for s, n in sorted(names.items(), key=lambda x: x[1].lower())]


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
