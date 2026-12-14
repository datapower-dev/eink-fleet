"""Lấy giá (và tên) sản phẩm từ trang web theo link trong bảng giá, theo lịch tự chỉnh."""
from __future__ import annotations

import asyncio
import html
import json
import re
import time
from pathlib import Path

import aiohttp

from . import prices

SETTINGS = Path(__file__).resolve().parent.parent / "data" / "price_web.json"
DEFAULTS = {"interval_min": 0, "vat_included": True, "auto_push": True, "fill_name": True, "last_run": 0, "last_summary": ""}
MIN_INTERVAL = 15
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def settings() -> dict:
    try:
        s = json.loads(SETTINGS.read_text("utf-8"))
    except (OSError, ValueError):
        s = {}
    return {**DEFAULTS, **{k: v for k, v in s.items() if k in DEFAULTS}}


def save_settings(b: dict) -> dict:
    s = settings()
    if "interval_min" in b:
        iv = int(float(b.get("interval_min") or 0))
        s["interval_min"] = 0 if iv <= 0 else max(MIN_INTERVAL, min(iv, 7 * 24 * 60))
    for k in ("vat_included", "auto_push", "fill_name"):
        if k in b:
            s[k] = bool(b[k])
    for k in ("last_run", "last_summary"):
        if k in b:
            s[k] = b[k]
    SETTINGS.parent.mkdir(exist_ok=True)
    SETTINGS.write_text(json.dumps(s, ensure_ascii=False), "utf-8")
    return s


# ---------- Tách giá từ HTML ----------

_PRICE_RE = re.compile(r"(\d{1,3}(?:[.,\s]\d{3})+|\d{4,})\s*(?:₫|đ|đ|vnđ|vnd|đồng)", re.I)


def _num(v) -> int | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return round(v) if v > 0 else None
    s = str(v).strip()
    if re.fullmatch(r"\d+\.\d{1,2}", s):                  # 18500000.00
        return round(float(s))
    d = re.sub(r"[^\d]", "", s)
    return int(d) if d and int(d) > 0 else None


def _txt(v) -> str:
    if isinstance(v, dict):
        v = v.get("name") or v.get("@id") or ""
    if isinstance(v, list):
        v = v[0] if v else ""
        return _txt(v)
    return html.unescape(str(v or "")).strip()


def _walk_jsonld(node, out: dict) -> None:
    if isinstance(node, list):
        for n in node:
            _walk_jsonld(n, out)
        return
    if not isinstance(node, dict):
        return
    t = node.get("@type")
    types = t if isinstance(t, list) else [t]
    if "Product" in types or "ProductGroup" in types:
        for key, src in (("name", "name"), ("sku", "sku"), ("sku", "mpn"), ("sku", "productID"), ("sku", "model"),
                         ("brand", "brand"), ("brand", "manufacturer"), ("group", "category")):
            if key not in out and node.get(src):
                val = _txt(node[src])
                if key == "group":
                    val = re.split(r"\s*[>/|]\s*", val)[-1]            # "Máy tính > Laptop" -> "Laptop"
                if val:
                    out[key] = val[:200]
        w = node.get("warranty")
        if w and "warranty" not in out:
            if isinstance(w, dict):
                dur = w.get("durationOfWarranty") or {}
                w = f"{dur.get('value', '')} {dur.get('unitText', '')}".strip() if isinstance(dur, dict) else _txt(w)
            out["warranty"] = _txt(w)[:60]
    if "BreadcrumbList" in types and "crumbs" not in out:
        items = sorted(node.get("itemListElement") or [], key=lambda x: x.get("position", 0) if isinstance(x, dict) else 0)
        out["crumbs"] = [_txt(x.get("item") if isinstance(x.get("item"), dict) else x) or _txt(x) for x in items if isinstance(x, dict)]
    if "Offer" in types or "AggregateOffer" in types:
        p = _num(node.get("price") or node.get("lowPrice"))
        if p and "price" not in out:
            out["price"] = p
    for k in ("@graph", "offers", "mainEntity", "itemOffered", "hasVariant"):
        if k in node:
            _walk_jsonld(node[k], out)


def _meta(page: str, *names: str) -> str:
    for n in names:
        for pat in (rf'<meta[^>]+(?:property|name|itemprop)=["\']{re.escape(n)}["\'][^>]*content=["\']([^"\']+)',
                    rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]*(?:property|name|itemprop)=["\']{re.escape(n)}["\']'):
            m = re.search(pat, page, re.I)
            if m:
                return html.unescape(m.group(1)).strip()
    return ""


def _after(text: str, labels: tuple[str, ...], pattern: str = r"[^\n|•;]{1,60}") -> str:
    """Giá trị ngay sau nhãn, ví dụ "Bảo hành: 24 tháng"."""
    for lab in labels:
        m = re.search(rf"{lab}\s*[:：]?\s*({pattern})", text, re.I)
        if m:
            return m.group(1).strip(" :-–")
    return ""


def extract(page: str, hint: str = "") -> dict:
    """Tách giá và thông tin sản phẩm: price, name, sku, brand, group, warranty, how."""
    out: dict = {}
    text = html.unescape(re.sub(r"<(script|style)[^>]*>.*?</\1>|<[^>]+>", "\n", page, flags=re.S | re.I))
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*", "\n", text)
    if hint:                                              # giá đầu tiên ngay sau đoạn chữ gợi ý
        i = text.lower().find(hint.lower())
        if i >= 0:
            m = re.search(r"\d{1,3}(?:[.,\s]\d{3})+|\d{4,}", text[i + len(hint): i + len(hint) + 300])
            if m and _num(m.group()):
                out.update(price=_num(m.group()), how=f'sau "{hint}"')
    for m in re.finditer(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            _walk_jsonld(json.loads(m.group(1).strip()), out)
        except ValueError:
            continue
    if out.get("price") and "how" not in out:
        out["how"] = "dữ liệu sản phẩm (JSON-LD)"
    if not out.get("price"):
        v = _meta(page, "product:price:amount", "og:price:amount", "price")
        if not v:
            m = re.search(r'itemprop=["\']price["\'][^>]*content=["\']([^"\']+)', page, re.I)
            v = m.group(1) if m else ""
        if _num(v):
            out.update(price=_num(v), how="thẻ meta giá")
    if not out.get("price"):
        m = _PRICE_RE.search(text)
        if m:
            out.update(price=_num(m.group(1)), how="đoán theo ký hiệu ₫ (nên đặt chữ gợi ý)")
    # Thông tin sản phẩm: dữ liệu có cấu trúc trước, chữ trên trang sau
    if not out.get("name"):
        out["name"] = _meta(page, "og:title", "twitter:title")
        if not out["name"]:
            m = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.I | re.S) or re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
            out["name"] = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""
    if not out.get("sku"):
        out["sku"] = _meta(page, "product:retailer_item_id", "sku", "mpn") or \
            _after(text, ("Mã sản phẩm", "Mã SP", "Mã hàng", "SKU", "Part number", "P/N", "Model"), r"[A-Za-z0-9][A-Za-z0-9._/\-]{1,40}")
    if not out.get("brand"):
        out["brand"] = _meta(page, "product:brand", "og:brand", "brand") or \
            _after(text, ("Thương hiệu", "Nhãn hiệu", "Hãng sản xuất", "Hãng", "Brand"), r"[^\n|•;,]{1,40}")
    if not out.get("warranty"):
        out["warranty"] = _after(text, ("Bảo hành", "Thời gian bảo hành", "Warranty"), r"\d{1,3}\s*(?:tháng|năm|months?|years?)")
    if not out.get("group"):
        crumbs = [c for c in out.get("crumbs") or [] if c and c.lower() not in ("trang chủ", "home")]
        if len(crumbs) >= 2:
            out["group"] = crumbs[-2]                     # mục ngay trên trang sản phẩm
        elif crumbs and crumbs[-1] != out.get("name"):
            out["group"] = crumbs[-1]
        else:
            out["group"] = _meta(page, "product:category", "category")
    res = {k: (str(out.get(k) or "").strip()[:200] or None) for k in ("name", "sku", "brand", "group", "warranty")}
    res.update(price=out.get("price"), how=out.get("how", ""))
    return res

async def fetch(session: aiohttp.ClientSession, url: str, hint: str = "") -> dict:
    if not re.match(r"https?://", url, re.I):
        raise ValueError("Link phải bắt đầu bằng http:// hoặc https://")
    async with session.get(url, headers={"User-Agent": UA, "Accept-Language": "vi,en;q=0.8"},
                           timeout=aiohttp.ClientTimeout(total=25), max_redirects=5) as resp:
        if resp.status >= 400:
            raise ValueError(f"Trang trả lỗi HTTP {resp.status}")
        raw = await resp.content.read(3 * 1024 * 1024)
        page = raw.decode(resp.charset or "utf-8", errors="replace")
    return extract(page, hint)


INFO_NAMES = {"name": "tên", "sku": "mã", "brand": "nhãn hàng", "group": "nhóm", "warranty": "bảo hành"}


async def check(codes: list[str] | None = None, info: bool = False, overwrite: bool = False) -> dict:
    """Kiểm tra giá web cho các dòng có link và bật tự lấy giá (hoặc đúng các mã truyền vào)."""
    s = settings()
    items = prices.load()
    targets = [c for c, it in items.items() if (it.get("web") or {}).get("url")
               and (c in codes if codes else (it.get("web") or {}).get("on"))]
    changed, errors = [], []
    async with aiohttp.ClientSession() as session:
        for code in targets:
            it = items[code]
            web = it.setdefault("web", {})
            try:
                res = await fetch(session, web["url"], web.get("hint", ""))
                filled = []
                if s["fill_name"] or info:                # điền các ô còn trống (hoặc ghi đè khi yêu cầu)
                    for k in ("name", "sku", "brand", "group", "warranty"):
                        if res.get(k) and (overwrite or not it.get(k)) and it.get(k) != res[k]:
                            it[k] = res[k]
                            filled.append(k)
                if filled:
                    changed.append(f"{code}: lấy " + ", ".join(INFO_NAMES[k] for k in filled))
                if not res["price"]:
                    web.update(checked=time.time(), error="Không tìm thấy giá trên trang; thử đặt chữ gợi ý (ví dụ \"Giá bán\")")
                    if not filled:
                        errors.append(f"{code}: không tìm thấy giá")
                    continue
                web.update(checked=time.time(), price=res["price"], how=res["how"], error="")
                new_vat_price = res["price"] if s["vat_included"] else round(res["price"] * (1 + (it.get("vat") or 0) / 100))
                if new_vat_price != it.get("price_vat"):
                    old = it.get("price_vat")
                    it["price_vat"] = new_vat_price
                    vat = it.get("vat")
                    it["price"] = round(new_vat_price / (1 + vat / 100)) if vat else (None if s["vat_included"] else res["price"])
                    changed.append(f"{code}: giá {prices.money(old)} → {prices.money(new_vat_price)}")
            except Exception as e:      # noqa: BLE001
                web.update(checked=time.time(), error=str(e)[:200])
                errors.append(f"{code}: {str(e)[:120]}")
            await asyncio.sleep(1)                        # không dồn dập một trang
    cur = prices.load()                                   # gộp vào bản mới nhất, tránh ghi đè sửa tay trong lúc chờ
    for code in targets:
        if code in cur:
            cur[code].update({k: items[code][k] for k in ("price", "price_vat", "name", "sku", "brand", "group", "warranty", "web") if k in items[code]})
    prices.save(cur)
    summary = f"{len(targets)} link, {len(changed)} thay đổi, {len(errors)} lỗi"
    if not codes:
        save_settings({"last_run": time.time(), "last_summary": summary})
    return {"checked": len(targets), "changed": changed, "errors": errors, "summary": summary}
