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


def _walk_jsonld(node, out: dict) -> None:
    if isinstance(node, list):
        for n in node:
            _walk_jsonld(n, out)
        return
    if not isinstance(node, dict):
        return
    t = node.get("@type")
    types = t if isinstance(t, list) else [t]
    if "Product" in types and node.get("name") and "name" not in out:
        out["name"] = str(node["name"])
    if "Offer" in types or "AggregateOffer" in types:
        p = _num(node.get("price") or node.get("lowPrice"))
        if p and "price" not in out:
            out["price"] = p
    for k in ("@graph", "offers", "mainEntity", "itemOffered"):
        if k in node:
            _walk_jsonld(node[k], out)


def extract(page: str, hint: str = "") -> dict:
    """-> {"price": int|None, "name": str|None, "how": cách tìm được}."""
    out: dict = {}
    if hint:                                              # giá đầu tiên ngay sau đoạn chữ gợi ý
        text = html.unescape(re.sub(r"<[^>]+>", " ", page))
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
        for pat in (r'<meta[^>]+(?:property|name|itemprop)=["\'](?:product:price:amount|og:price:amount|price)["\'][^>]*content=["\']([^"\']+)',
                    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]*(?:property|name|itemprop)=["\'](?:product:price:amount|og:price:amount|price)["\']',
                    r'itemprop=["\']price["\'][^>]*content=["\']([^"\']+)'):
            m = re.search(pat, page, re.I)
            if m and _num(m.group(1)):
                out.update(price=_num(m.group(1)), how="thẻ meta giá")
                break
    if not out.get("price"):
        text = html.unescape(re.sub(r"<(script|style)[^>]*>.*?</\1>|<[^>]+>", " ", page, flags=re.S | re.I))
        m = _PRICE_RE.search(text)
        if m:
            out.update(price=_num(m.group(1)), how="đoán theo ký hiệu ₫ (nên đặt chữ gợi ý)")
    if not out.get("name"):
        m = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]*content=["\']([^"\']+)', page, re.I) \
            or re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
        if m:
            out["name"] = html.unescape(m.group(1)).strip()
    return {"price": out.get("price"), "name": out.get("name"), "how": out.get("how", "")}


async def fetch(session: aiohttp.ClientSession, url: str, hint: str = "") -> dict:
    if not re.match(r"https?://", url, re.I):
        raise ValueError("Link phải bắt đầu bằng http:// hoặc https://")
    async with session.get(url, headers={"User-Agent": UA, "Accept-Language": "vi,en;q=0.8"},
                           timeout=aiohttp.ClientTimeout(total=25), max_redirects=5) as resp:
        if resp.status >= 400:
            raise ValueError(f"Trang trả lỗi HTTP {resp.status}")
        raw = await resp.content.read(3 * 1024 * 1024)
        page = raw.decode(resp.charset or "utf-8", errors="replace")
    res = extract(page, hint)
    if not res["price"]:
        raise ValueError("Không tìm thấy giá trên trang; thử đặt chữ gợi ý (ví dụ \"Giá bán\")")
    return res


async def check(codes: list[str] | None = None) -> dict:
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
                web.update(checked=time.time(), price=res["price"], how=res["how"], error="")
                new_vat_price = res["price"] if s["vat_included"] else round(res["price"] * (1 + (it.get("vat") or 0) / 100))
                if new_vat_price != it.get("price_vat"):
                    old = it.get("price_vat")
                    it["price_vat"] = new_vat_price
                    vat = it.get("vat")
                    it["price"] = round(new_vat_price / (1 + vat / 100)) if vat else (None if s["vat_included"] else res["price"])
                    changed.append(f"{code}: {prices.money(old)} → {prices.money(new_vat_price)}")
                if s["fill_name"] and not it.get("name") and res["name"]:
                    it["name"] = res["name"][:200]
            except Exception as e:      # noqa: BLE001
                web.update(checked=time.time(), error=str(e)[:200])
                errors.append(f"{code}: {str(e)[:120]}")
            await asyncio.sleep(1)                        # không dồn dập một trang
    cur = prices.load()                                   # gộp vào bản mới nhất, tránh ghi đè sửa tay trong lúc chờ
    for code in targets:
        if code in cur:
            cur[code].update({k: items[code][k] for k in ("price", "price_vat", "name", "web") if k in items[code]})
    prices.save(cur)
    summary = f"{len(targets)} link, {len(changed)} giá đổi, {len(errors)} lỗi"
    if not codes:
        save_settings({"last_run": time.time(), "last_summary": summary})
    return {"checked": len(targets), "changed": changed, "errors": errors, "summary": summary}
