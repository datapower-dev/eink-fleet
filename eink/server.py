"""Ứng dụng quản lý nhiều Eink Clock: danh mục thiết bị, nội dung theo ô, lịch cập nhật, giao diện web cục bộ."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
import time
from pathlib import Path

from aiohttp import web

from . import nrfepd, photos, design, webprice, ble, prices, protocol as P, render, sources

try:                                    # cho phép mở ảnh HEIC của iPhone nếu có thư viện
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
STORE = DATA / "devices.json"
HOST, PORT = "127.0.0.1", 8765
MIN_INTERVAL = 10                       # phút; tránh vẽ lại màn eink quá dày

devices: dict[str, dict] = {}
jobs: dict[str, dict] = {}
log: list[dict] = []
ble_lock = asyncio.Lock()


def note(msg: str, device: str = "") -> None:
    log.append({"t": dt.datetime.now().strftime("%H:%M:%S"), "device": device, "msg": msg})
    del log[:-200]
    print(f"[{log[-1]['t']}] {device} {msg}", flush=True)


def load() -> None:
    if STORE.is_file():
        for d in json.loads(STORE.read_text("utf-8")).get("devices", []):
            d.setdefault("code", "M" + d["id"][-4:])
            devices[d["id"]] = d


def save() -> None:
    DATA.mkdir(exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"devices": list(devices.values())}, ensure_ascii=False, indent=2), "utf-8")
    tmp.replace(STORE)


def dev_or_404(request: web.Request) -> dict:
    d = devices.get(request.match_info["id"])
    if not d:
        raise web.HTTPNotFound(text="Không có thiết bị này")
    return d


def slot_of(request: web.Request) -> str:
    n = request.match_info["slot"]
    if n not in "12345" or len(n) != 1:
        raise web.HTTPBadRequest(text="Slot phải từ 1 đến 5")
    return n


# ---------- Việc chạy nền ----------

dev_locks: dict[str, asyncio.Lock] = {}
waiting: dict[str, list[str]] = {}


async def run_job(dev: dict, title: str, work) -> None:
    """Chạy việc BLE ở nền. Thiết bị đang bận thì việc mới xếp hàng chờ, không báo lỗi."""
    did = dev["id"]
    lock = dev_locks.setdefault(did, asyncio.Lock())
    queue = waiting.setdefault(did, [])
    queue.append(title)

    async def runner() -> None:
        try:
            async with lock:
                queue.remove(title)
                job = jobs[did] = {"title": title, "step": "Đang chờ lượt", "progress": 0.0, "running": True, "error": None}

                def progress(step: str, frac: float) -> None:
                    job["step"], job["progress"] = step, frac

                try:
                    async with ble_lock:
                        status, _ = await ble.run(dev["address"], work, progress, kind=dev["model"].get("kind", ""))
                    if status and status.get("kind") == "nrf_epd":
                        dev["nrf"] = status                    # cấu hình đọc từ màn NRF_EPD
                        if status.get("model_id") is not None:
                            old = dev["model"]
                            dev["model"] = nrfepd.model_for(status["model_id"], status.get("rle", False))
                            if old.get("model_id") != dev["model"]["model_id"] or old.get("width") != dev["model"]["width"]:
                                dev["calib"] = nrfepd.default_calib(dev["model"])
                    elif status:
                        dev["status"] = status
                    dev["last_seen"] = time.time()
                    job["step"] = "Xong"
                    note(f"{title}: xong", dev["label"])
                except Exception as e:      # noqa: BLE001
                    job["error"] = str(e)
                    note(f"{title}: lỗi - {e}", dev["label"])
                finally:
                    job["running"] = False
                    job["progress"] = 1.0
                    save()
        finally:
            if title in queue:
                queue.remove(title)

    asyncio.create_task(runner())

async def send_slot(dev: dict, slot: str, show: bool | None = None) -> None:
    cfg = dev.get("slots", {}).get(slot)
    if not cfg:
        raise web.HTTPBadRequest(text="Ô này chưa gán nội dung")
    q = await asyncio.to_thread(sources.render, cfg, dev)
    if dev["model"].get("kind") == "nrf_epd":
        await send_nrf(dev, slot, cfg, q)
        return
    black, red = render.planes(q)
    blob = P.full_screen_design(dev["model"]["width"], dev["model"]["height"], black, red)
    sig = await asyncio.to_thread(sources.signature, cfg, dev)
    do_show = cfg.get("show_after", False) if show is None else show
    if dev.get("lock") and dev["lock"] != slot and show is None:
        do_show = False                                 # đang khoá ở ô khác: cập nhật nhưng không chuyển màn

    idx = P.slot_screen_index(int(slot))

    async def work(s: ble.Session) -> None:
        await s.upload(int(slot), blob, lambda st, fr: jobs[dev["id"]].update(step=st, progress=fr))
        dev.setdefault("sent", {})[slot] = {"time": time.time(), "sig": sig}
        if do_show:
            await asyncio.sleep(1.5)
            if not await s.show(idx):
                raise _ShowLater()

    async def show_again(s: ble.Session) -> None:
        if not await s.show(idx):
            raise RuntimeError("Thiết bị không nhận lệnh hiện ô")

    async def wrapped(s: ble.Session) -> None:
        try:
            await work(s)
        except _ShowLater:
            # Thiết bị thường rớt kết nối khi đang vẽ lại; chờ vẽ xong rồi kết nối lại để chuyển màn
            jobs[dev["id"]].update(step="Chờ thiết bị vẽ xong để hiện ô", progress=1.0)
            asyncio.get_running_loop().call_later(18, lambda: asyncio.ensure_future(run_job(dev, f"Hiện Slot {slot}", show_again)))

    await run_job(dev, f"Gửi Slot {slot} ({sources.SOURCE_TYPES.get(cfg['type'], cfg['type'])})", wrapped)


async def send_nrf(dev: dict, slot: str, cfg: dict, q) -> None:
    """Màn NRF_EPD chỉ có một màn hình: vẽ thẳng nội dung của ô lên màn."""
    calib = dev.setdefault("calib", nrfepd.default_calib(dev["model"]))
    black, red = nrfepd.encode(q, dev["model"], calib)
    sig = await asyncio.to_thread(sources.signature, cfg, dev)

    async def work(s) -> None:
        await s.display(black, red, calib.get("flags", "auto"), lambda st, fr: jobs[dev["id"]].update(step=st, progress=fr))
        dev.setdefault("sent", {})[slot] = {"time": time.time(), "sig": sig}

    await run_job(dev, f"Vẽ màn hình ({sources.SOURCE_TYPES.get(cfg['type'], cfg['type'])})", work)


class _ShowLater(Exception):
    pass


async def scheduler() -> None:
    await asyncio.sleep(20)
    while True:
        for dev in list(devices.values()):
            if jobs.get(dev["id"], {}).get("running") or waiting.get(dev["id"]):
                continue
            for slot, cfg in list(dev.get("slots", {}).items()):
                every = int(cfg.get("interval_min") or 0)
                if every <= 0:
                    continue
                sent = dev.get("sent", {}).get(slot, {})
                last_try = dev.setdefault("_tried", {}).get(slot, 0)
                due = max(sent.get("time", 0), last_try) + max(every, MIN_INTERVAL) * 60
                if time.time() < due:
                    continue
                dev["_tried"][slot] = time.time()
                try:
                    if cfg.get("type") == "photos":
                        photos.advance(cfg)                # tới giờ đổi ảnh: chọn ảnh tiếp theo
                        save()
                    if sent.get("sig") == await asyncio.to_thread(sources.signature, cfg, dev):
                        continue                       # nội dung không đổi, không vẽ lại
                    await send_slot(dev, slot)
                except Exception as e:      # noqa: BLE001
                    note(f"Lịch Slot {slot}: {getattr(e, 'text', e)}", dev["label"])
                break                                  # mỗi vòng một việc cho mỗi thiết bị
        await asyncio.sleep(30)


# ---------- API ----------

def public(dev: dict) -> dict:
    d = {k: v for k, v in dev.items() if not k.startswith("_")}
    d["job"] = jobs.get(dev["id"])
    d["queued"] = list(waiting.get(dev["id"], []))
    return d


async def api_state(_r: web.Request) -> web.Response:
    images = sorted(p.name for p in sources.IMAGE_DIR.glob("*") if p.is_file())
    photo_list = photos.listing()
    return web.json_response({
        "devices": [public(d) for d in devices.values()],
        "sources": sources.SOURCE_TYPES, "images": images, "log": log[-60:],
        "screens": P.SCREEN_NAMES, "min_interval": MIN_INTERVAL, "prices": prices.load(), "price_columns": prices.columns(), "templates": design.load(), "presets": list(design.PRESETS), "price_web": webprice.settings(), "web_busy": web_lock.locked(), "template_schema": {k: list(v[2]) if isinstance(v[2], tuple) and isinstance(v[2][0], str) else None for k, v in design.SCHEMA.items()}, "groups": prices.groups(), "icons": __import__("eink.icons", fromlist=["x"]).listing(),
        "photos": photo_list, "photo_fonts": {k: v[0] for k, v in photos.FONTS.items()}, "text_presets": {k: {"name": v[0], "style": v[1]} for k, v in photos.TEXT_PRESETS.items()},
        "photo_defaults": {"edit": photos.DEFAULT_EDIT, "text": photos.DEFAULT_TEXT},
    })


async def api_scan(_r: web.Request) -> web.Response:
    if ble_lock.locked():
        raise web.HTTPConflict(text="Bluetooth đang bận gửi dữ liệu, thử lại sau")
    async with ble_lock:
        found = await ble.scan()
    for f in found:
        f["id"] = f["address"].replace(":", "")
        f["known"] = f["id"] in devices
    return web.json_response(found)


async def api_add(r: web.Request) -> web.Response:
    b = await r.json()
    addr = str(b.get("address", "")).upper()
    if not re.fullmatch(r"([0-9A-F]{2}:){5}[0-9A-F]{2}", addr):
        raise web.HTTPBadRequest(text="Địa chỉ không hợp lệ")
    did = addr.replace(":", "")
    name = str(b.get("name") or "EINK")
    model = nrfepd.model_for(0x02) if nrfepd.is_nrf(name) else P.parse_model(name)
    devices.setdefault(did, {
        "id": did, "address": addr, "name": name, "label": str(b.get("label") or name), "note": "", "code": "M" + did[-4:],
        "model": model, "slots": {}, "sent": {}, "status": None, "last_seen": None,
    })
    if model.get("kind") == "nrf_epd":
        devices[did].setdefault("calib", nrfepd.default_calib(model))
    save()
    note("Đã thêm vào danh mục", devices[did]["label"])
    return web.json_response(public(devices[did]))


async def api_patch(r: web.Request) -> web.Response:
    dev, b = dev_or_404(r), await r.json()
    for k in ("label", "note"):
        if k in b:
            dev[k] = str(b[k])[:200]
    if "code" in b:
        code = prices.norm_code(b["code"])[:40]
        if code and any(d is not dev and prices.norm_code(d.get("code")) == code for d in devices.values()):
            raise web.HTTPConflict(text=f"Mã máy {code} đã dùng cho thiết bị khác")
        dev["code"] = code
    save()
    return web.json_response(public(dev))


async def api_delete(r: web.Request) -> web.Response:
    dev = dev_or_404(r)
    devices.pop(dev["id"])
    jobs.pop(dev["id"], None)
    save()
    return web.json_response({"ok": True})


async def api_set_slot(r: web.Request) -> web.Response:
    dev, slot, b = dev_or_404(r), slot_of(r), await r.json()
    if not b or not b.get("type"):
        dev["slots"].pop(slot, None)
    else:
        if b["type"] not in sources.SOURCE_TYPES:
            raise web.HTTPBadRequest(text="Nguồn nội dung không hỗ trợ")
        iv = int(b.get("interval_min") or 0)
        b["interval_min"] = 0 if iv <= 0 else max(iv, MIN_INTERVAL)
        if b["type"] == "photos":                       # đổi ảnh mỗi 1–24 giờ
            b["hours"] = min(24, max(1, int(b.get("hours") or 24)))
            b["interval_min"] = b["hours"] * 60
            b["album"] = [Path(str(n)).name for n in (b.get("album") or [])][:500]
            b["order"] = "random" if b.get("order") == "random" else "seq"
            old = dev["slots"].get(slot) or {}
            if "current" not in b and old.get("type") == "photos":
                b["current"] = old.get("current")
        dev["slots"][slot] = b
    save()
    return web.json_response(public(dev))


async def api_preview(r: web.Request) -> web.Response:
    dev, slot = dev_or_404(r), slot_of(r)
    cfg = dev.get("slots", {}).get(slot)
    if not cfg:
        raise web.HTTPNotFound(text="Ô trống")
    try:
        q = await asyncio.to_thread(sources.render, cfg, dev)
    except Exception as e:      # noqa: BLE001
        raise web.HTTPBadRequest(text=str(e))
    return web.Response(body=render.preview_png(q), content_type="image/png", headers={"Cache-Control": "no-store"})


async def api_send(r: web.Request) -> web.Response:
    dev, slot = dev_or_404(r), slot_of(r)
    try:
        await send_slot(dev, slot, show=True)
    except FileNotFoundError as e:
        raise web.HTTPBadRequest(text=str(e))
    return web.json_response({"ok": True})


def nrf_test_image(dev: dict):
    """Ảnh thử để xác định hướng và màu: chữ TRÊN-TRÁI ở góc trên trái, khối đỏ bên phải, mũi tên chỉ lên."""
    m = dev["model"]
    w, h = m["width"], m["height"]
    img, d = render.new_canvas(w, h)
    d.rectangle([0, 0, w - 1, h - 1], outline=render.BLACK, width=2)
    d.text((6, 4), "TRÊN-TRÁI", font=render.font(18, "bold"), fill=render.BLACK)
    rw = w // 4
    d.rectangle([w - rw - 4, 4, w - 5, h - 5], fill=render.RED if m["colors"] >= 3 else render.BLACK)
    d.text((w - rw + 4, h // 2 - 10), "ĐỎ", font=render.font(18, "bold"), fill=render.WHITE)
    cx = (w - rw) // 2
    d.polygon([(cx, 30), (cx - 14, 50), (cx + 14, 50)], fill=render.BLACK)
    d.rectangle([cx - 4, 50, cx + 4, 74], fill=render.BLACK)
    c = dev.get("calib") or {}
    d.text((6, h - 24), f"xoay {c.get('rotate')} · đỏ đảo {'có' if c.get('red_invert') else 'không'}", font=render.font(13), fill=render.BLACK)
    return render.quantize(img, use_red=m["colors"] >= 3, dither=False)


async def nrf_action(dev: dict, kind: str, b: dict) -> web.Response:
    if kind == "status":
        async def work(s): return None
        await run_job(dev, "Kiểm tra màn NRF_EPD", work)
    elif kind == "calib":                                 # hiệu chỉnh hướng và lớp đỏ, không cần kết nối
        c = dev.setdefault("calib", nrfepd.default_calib(dev["model"]))
        if "rotate" in b:
            c["rotate"] = int(b["rotate"]) % 360 // 90 * 90
        if "red_invert" in b:
            c["red_invert"] = bool(b["red_invert"])
        if "x_offset" in b:
            c["x_offset"] = max(0, min(16, int(b["x_offset"] or 0)))
        if b.get("flags") in ("auto", "nibble", "bits"):
            c["flags"] = b["flags"]
        dev.get("sent", {}).clear()                       # đổi hiệu chỉnh thì lần sau gửi lại
        save()
    elif kind == "test":
        q = await asyncio.to_thread(nrf_test_image, dev)
        calib = dev.setdefault("calib", nrfepd.default_calib(dev["model"]))
        black, red = nrfepd.encode(q, dev["model"], calib)

        async def work(s):
            await s.display(black, red, calib.get("flags", "auto"), lambda st, fr: jobs[dev["id"]].update(step=st, progress=fr))
        await run_job(dev, "Vẽ ảnh thử", work)
    else:
        raise web.HTTPBadRequest(text="Màn NRF_EPD chỉ có một màn hình: không có đặt giờ, chuyển ô hay thời lượng xoay vòng")
    return web.json_response(public(dev))


async def api_action(r: web.Request) -> web.Response:
    dev, b = dev_or_404(r), await r.json()
    kind = b.get("kind")
    if dev["model"].get("kind") == "nrf_epd":
        return await nrf_action(dev, kind, b)
    if kind == "status":
        async def work(s): return None
        title = "Đọc trạng thái"
    elif kind == "time":
        async def work(s): await s.write(P.time_frame())
        title = "Đặt giờ"
    elif kind == "show":
        idx = int(b.get("index", -1))
        if not 0 <= idx <= 9:
            raise web.HTTPBadRequest(text="Chỉ số màn hình 0..9")
        async def work(s): await s.show(idx)
        title = f"Hiện {P.SCREEN_NAMES[idx]}"
    elif kind == "lock":
        n = str(b.get("slot") or "")
        if n not in ("1", "2", "3", "4", "5"):
            raise web.HTTPBadRequest(text="Chọn ô từ 1 đến 5")
        if not dev.get("status"):
            raise web.HTTPBadRequest(text="Chưa có trạng thái thiết bị; bấm \"Đọc trạng thái\" trước")
        idx = P.slot_screen_index(int(n))
        async def work(s):
            # Lấy thời lượng mới nhất đọc được lúc kết nối để mở khoá trả lại đúng như cũ
            cur = list((s.status or dev["status"])["durations"])
            minutes = [0] * 10
            minutes[idx] = max(cur[idx], 5) if cur[idx] else 60
            fr = P.durations_frame(minutes)
            await s.write(fr)
            if not dev.get("lock"):
                dev["lock_restore"] = cur
            dev["lock"] = n                             # chỉ ghi nhận khoá khi thiết bị đã nhận lệnh
            await asyncio.sleep(0.4)
            await s.show(idx)
            if s.status:
                s.status["durations"] = list(fr[3:13])
        title = f"Khoá hiển thị Slot {n}"
    elif kind == "unlock":
        restore = dev.get("lock_restore") or [0, 0, 0, 0, 0, 5, 5, 5, 5, 5]
        fr = P.durations_frame(restore)

        async def work(s):
            await s.write(fr)
            dev.pop("lock", None)
            dev.pop("lock_restore", None)
            if s.status:
                s.status["durations"] = list(fr[3:13])
        title = "Bỏ khoá hiển thị"
    elif kind == "durations":
        if dev.get("lock"):
            dev.pop("lock", None)                       # sửa tay thời lượng thì coi như bỏ khoá
            dev.pop("lock_restore", None)
        fr = P.durations_frame(list(b.get("minutes") or []))
        async def work(s):
            await s.write(fr)
            if s.status:
                s.status["durations"] = list(fr[3:13])
        title = "Lưu thời lượng màn hình"
    else:
        raise web.HTTPBadRequest(text="Thao tác không hỗ trợ")
    await run_job(dev, title, work)
    return web.json_response({"ok": True})


async def api_upload_image(r: web.Request) -> web.Response:
    reader = await r.multipart()
    part = await reader.next()
    if part is None or not part.filename:
        raise web.HTTPBadRequest(text="Thiếu file")
    name = re.sub(r"[^\w.\-]+", "_", Path(part.filename).name)[-80:]
    if Path(name).suffix.lower() not in {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".heic", ".heif"}:
        raise web.HTTPBadRequest(text="Chỉ nhận file ảnh")
    sources.IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    stem, ext, n = Path(name).stem, Path(name).suffix, 1
    while (sources.IMAGE_DIR / name).exists():          # trùng tên thì thêm số, không ghi đè ảnh cũ
        n += 1
        name = f"{stem}-{n}{ext}"
    dest, size = sources.IMAGE_DIR / name, 0
    with dest.open("wb") as f:
        while chunk := await part.read_chunk():
            size += len(chunk)
            if size > 30 * 1024 * 1024:
                f.close(); dest.unlink(missing_ok=True)
                raise web.HTTPRequestEntityTooLarge(max_size=30 * 1024 * 1024, actual_size=size)
            f.write(chunk)
    return web.json_response({"file": name})


def _photo_name(r: web.Request) -> str:
    name = Path(r.match_info["name"]).name
    if not (sources.IMAGE_DIR / name).is_file():
        raise web.HTTPNotFound(text="Không có ảnh này")
    return name


def _size_of(b) -> tuple[int, int, int]:
    dev = devices.get(str(b.get("device") or ""))
    if dev:
        m = dev["model"]
        return m["width"], m["height"], m["colors"]
    return min(800, max(64, int(b.get("width") or 400))), min(600, max(64, int(b.get("height") or 300))), 3 if str(b.get("colors", 3)) != "2" else 2


async def api_photo_preview(r: web.Request) -> web.Response:
    """Xem trước ảnh đã chỉnh. POST {name, edit?, device? | width, height, colors}; GET ?device=&w=&h= dùng chỉnh sửa đã lưu."""
    if r.method == "POST":
        b = await r.json()
        name, edit = Path(str(b.get("name") or "")).name, b.get("edit")
    else:
        b = {"device": r.query.get("device"), "width": r.query.get("w"), "height": r.query.get("h")}
        name, edit = _photo_name(r), None
    w, h, colors = _size_of(b)
    try:
        q = await asyncio.to_thread(photos.render, name, w, h, colors, edit)
    except Exception as e:      # noqa: BLE001
        raise web.HTTPBadRequest(text=str(e))
    return web.Response(body=render.preview_png(q), content_type="image/png", headers={"Cache-Control": "no-store"})


async def api_photo_get(r: web.Request) -> web.Response:
    name = _photo_name(r)
    return web.json_response({"name": name, "edit": photos.get(name) or photos.clean({})})


async def api_photo_put(r: web.Request) -> web.Response:
    name = _photo_name(r)
    return web.json_response({"name": name, "edit": photos.put(name, (await r.json()).get("edit") or {})})


async def api_photo_delete(r: web.Request) -> web.Response:
    name = _photo_name(r)
    for dev in devices.values():
        for slot, cfg in list(dev.get("slots", {}).items()):
            if cfg.get("type") == "image" and cfg.get("file") == name:
                raise web.HTTPConflict(text=f"Ảnh đang dùng ở {dev['label']} Slot {slot}; đổi nội dung ô đó trước")
            if cfg.get("type") == "photos" and name in (cfg.get("album") or []):
                cfg["album"].remove(name)
    photos.remove(name)
    save()
    return web.json_response({"ok": True})


async def api_photo_blank(r: web.Request) -> web.Response:
    b = await r.json() if r.can_read_body else {}
    return web.json_response({"file": photos.blank_page(str(b.get("color") or "white"))})


async def api_photo_original(r: web.Request) -> web.Response:
    """Ảnh gốc thu nhỏ (cho khung chọn vùng cắt)."""
    name = _photo_name(r)

    def make() -> bytes:
        import io
        img = photos._source(sources.IMAGE_DIR / name).copy()
        img.thumbnail((900, 900))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=82)
        return buf.getvalue()
    return web.Response(body=await asyncio.to_thread(make), content_type="image/jpeg")


async def api_slot_next(r: web.Request) -> web.Response:
    """Bộ ảnh: chuyển sang ảnh tiếp theo và gửi ngay."""
    dev, slot = dev_or_404(r), slot_of(r)
    cfg = dev.get("slots", {}).get(slot)
    if not cfg or cfg.get("type") != "photos":
        raise web.HTTPBadRequest(text="Ô này không phải bộ ảnh")
    try:
        name = photos.advance(cfg)
    except FileNotFoundError as e:
        raise web.HTTPBadRequest(text=str(e))
    save()
    asyncio.create_task(_safe(send_slot(dev, slot, show=True)))
    return web.json_response({"current": name})


async def api_import_prices(r: web.Request) -> web.Response:
    """Nhập bảng giá (CSV/XLSX). Tuỳ chọn ?slot=N: gán nguồn bảng giá vào Slot N của các máy khớp mã."""
    reader = await r.multipart()
    part = await reader.next()
    if part is None or not part.filename:
        raise web.HTTPBadRequest(text="Thiếu file")
    data = await part.read(decode=False)
    try:
        items, warn, extras = await asyncio.to_thread(prices.parse, part.filename, bytes(data))
    except Exception as e:      # noqa: BLE001
        raise web.HTTPBadRequest(text=f"Không đọc được file: {e}")
    merged = prices.load() if r.query.get("merge") == "1" else {}
    merged.update(items)
    prices.save(merged)
    if extras:
        prices.add_columns(extras)
    by_code = {prices.norm_code(d.get("code")): d for d in devices.values() if d.get("code")}
    matched = [c for c in items if c in by_code]
    slot = r.query.get("slot", "")
    if slot in ("1", "2", "3", "4", "5"):
        for c in matched:
            cur = by_code[c].setdefault("slots", {}).get(slot, {})
            if cur.get("type") != "price_tag":
                by_code[c]["slots"][slot] = {"type": "price_tag", "interval_min": MIN_INTERVAL, "show_after": True}
        save()
    note(f"Nhập bảng giá: {len(items)} dòng, khớp {len(matched)} thiết bị")
    return web.json_response({
        "rows": len(items), "matched": matched,
        "unmatched": [c for c in items if c not in by_code],
        "devices_without_price": [c for c in by_code if c not in merged],
        "warnings": warn,
    })


async def api_upload_logo(r: web.Request) -> web.Response:
    """Tải logo/icon cho một nhóm sản phẩm hoặc nhãn hàng (?name=...). Lưu thành PNG."""
    from PIL import Image
    slug = prices.logo_slug(r.query.get("name", ""))
    if not slug:
        raise web.HTTPBadRequest(text="Thiếu tên nhóm")
    reader = await r.multipart()
    part = await reader.next()
    if part is None or not part.filename:
        raise web.HTTPBadRequest(text="Thiếu file")
    data = bytes(await part.read(decode=False))
    if len(data) > 10 * 1024 * 1024:
        raise web.HTTPBadRequest(text="File quá lớn")
    try:
        import io
        im = Image.open(io.BytesIO(data)).convert("RGBA")
        im.thumbnail((400, 300))
    except Exception:      # noqa: BLE001
        raise web.HTTPBadRequest(text="Không đọc được ảnh (dùng PNG hoặc JPG)")
    prices.LOGO_DIR.mkdir(parents=True, exist_ok=True)
    im.save(prices.LOGO_DIR / f"{slug}.png")
    prices.set_logo(r.query["name"], "file")
    return web.json_response({"slug": slug})


async def api_price_put(r: web.Request) -> web.Response:
    """Thêm hoặc sửa một dòng bảng giá. URL mang mã máy cũ ("_" khi thêm mới), body mang dữ liệu mới."""
    old = r.match_info["code"]
    try:
        body = await r.json()
        before = prices.get(old) if old != "_" else None
        code = prices.upsert("" if old == "_" else old, body)
    except ValueError as e:
        raise web.HTTPBadRequest(text=str(e))
    item = prices.get(code)
    url = (item.get("web") or {}).get("url")
    if url and url != ((before or {}).get("web") or {}).get("url"):             # link mới: tự lấy thông tin và giá
        asyncio.create_task(_safe(run_web_check([code], info=True)))
    return web.json_response({"code": code, "item": item, "fetching": bool(url and url != ((before or {}).get("web") or {}).get("url"))})


async def _safe(coro) -> None:
    try:
        await coro
    except Exception as e:      # noqa: BLE001
        note(f"Lấy thông tin web lỗi: {getattr(e, 'text', e)}")


async def api_price_delete(r: web.Request) -> web.Response:
    prices.delete(r.match_info["code"])
    return web.json_response({"ok": True})


async def api_price_columns(r: web.Request) -> web.Response:
    """Body: {add: [tên cột]} hoặc {remove: tên cột}."""
    b = await r.json()
    cols = prices.remove_column(str(b["remove"])) if b.get("remove") else prices.add_columns(b.get("add") or [])
    return web.json_response(cols)


async def api_prices_push(_r: web.Request) -> web.Response:
    """Gửi lại thẻ giá cho các máy có nội dung thay đổi so với lần gửi trước."""
    return web.json_response(await push_changed())


async def push_changed(codes: set[str] | None = None) -> dict:
    """codes: chỉ gửi cho các máy mang mã này (None = mọi máy có thẻ giá thay đổi)."""
    queued, skipped = [], []
    for dev in devices.values():
        if codes is not None and prices.norm_code(dev.get("code")) not in codes:
            continue
        for slot, cfg in sorted(dev.get("slots", {}).items()):
            if cfg.get("type") != "price_tag":
                continue
            sig = await asyncio.to_thread(sources.signature, cfg, dev)
            if dev.get("sent", {}).get(slot, {}).get("sig") == sig:
                continue
            try:
                await send_slot(dev, slot, show=True)
                queued.append(f"{dev.get('code') or dev['label']} / Slot {slot}")
            except web.HTTPException as e:
                skipped.append(f"{dev.get('code') or dev['label']}: {e.text}")
            break                                  # mỗi máy một việc; ô còn lại gửi ở lượt sau
    return {"queued": queued, "skipped": skipped}


web_lock = asyncio.Lock()


async def run_web_check(codes: list[str] | None = None, info: bool = False, overwrite: bool = False) -> dict:
    if web_lock.locked() and not codes:
        raise web.HTTPConflict(text="Đang kiểm tra giá web, chờ một chút")
    async with web_lock:
        res = await webprice.check(codes, info=info, overwrite=overwrite)
    note(f"Lấy giá web: {res['summary']}")
    for line in res["changed"]:
        note("Web: " + line)
    if res["changed"] and webprice.settings()["auto_push"]:
        pushed = await push_changed({line.split(":")[0] for line in res["changed"]})
        if pushed["queued"]:
            note("Tự gửi thẻ giá: " + ", ".join(pushed["queued"]))
    return res


async def web_scheduler() -> None:
    await asyncio.sleep(40)
    while True:
        s = webprice.settings()
        if s["interval_min"] and time.time() - s["last_run"] >= s["interval_min"] * 60 and not web_lock.locked():
            try:
                await run_web_check()
            except Exception as e:      # noqa: BLE001
                note(f"Lấy giá web lỗi: {getattr(e, 'text', e)}")
                webprice.save_settings({"last_run": time.time(), "last_summary": f"lỗi: {e}"})
        await asyncio.sleep(60)


async def api_web_settings(r: web.Request) -> web.Response:
    return web.json_response(webprice.save_settings(await r.json()))


async def api_web_check(r: web.Request) -> web.Response:
    """Body: {code?}. Có mã thì kiểm tra ngay một dòng và trả kết quả; không có thì kiểm tra tất cả ở nền."""
    b = await r.json() if r.can_read_body else {}
    if b.get("code"):
        return web.json_response(await run_web_check([prices.norm_code(b["code"])], info=bool(b.get("info")), overwrite=bool(b.get("overwrite"))))
    if web_lock.locked():
        raise web.HTTPConflict(text="Đang kiểm tra giá web")
    asyncio.create_task(run_web_check())
    return web.json_response({"started": True})


async def api_template_put(r: web.Request) -> web.Response:
    try:
        tid = design.save_one(r.match_info["tid"], await r.json())
    except ValueError as e:
        raise web.HTTPBadRequest(text=str(e))
    return web.json_response({"id": tid})


async def api_template_delete(r: web.Request) -> web.Response:
    try:
        design.delete(r.match_info["tid"])
    except ValueError as e:
        raise web.HTTPBadRequest(text=str(e))
    for dev in devices.values():                   # ô đang dùng mẫu bị xoá quay về mẫu mặc định
        for cfg in dev.get("slots", {}).values():
            if cfg.get("template") == r.match_info["tid"]:
                cfg.pop("template")
    save()
    items = prices.load()
    for it in items.values():
        if it.get("template") == r.match_info["tid"]:
            it.pop("template")
    prices.save(items)
    return web.json_response({"ok": True})


async def api_template_preview(r: web.Request) -> web.Response:
    """Body: {template: {...}, code?: mã máy, width?, height?}. Trả ảnh xem trước của thẻ giá."""
    b = await r.json()
    code = prices.norm_code(b.get("code"))
    item = prices.get(code) if code else None
    if item is None:
        items = prices.load()
        code, item = next(iter(items.items()), ("M0001", design.SAMPLE))
    w, h = int(b.get("width") or 400), int(b.get("height") or 300)
    q = await asyncio.to_thread(design.draw, item, design.clean(b.get("template") or {}), w, h, 3, code)
    return web.Response(body=render.preview_png(q), content_type="image/png", headers={"Cache-Control": "no-store"})


async def api_set_logo(r: web.Request) -> web.Response:
    """Chọn biểu tượng vẽ sẵn cho nhóm, hoặc tạo/xoá nhóm. Body: {name, mode?, remove?}.

    mode: "auto" (tự chọn theo tên), "none" (không hiện), hoặc id biểu tượng trong /api/icons.
    """
    from . import nrfepd, photos, design, icons
    body = await r.json()
    mode = body.get("mode")
    if mode and mode not in ("auto", "none") and mode not in icons.ICONS:
        raise web.HTTPBadRequest(text="Biểu tượng không hợp lệ")
    try:
        slug = prices.set_logo(str(body.get("name", "")), mode, bool(body.get("remove")))
    except ValueError as e:
        raise web.HTTPBadRequest(text=str(e))
    return web.json_response({"slug": slug})


def _png(im) -> web.Response:
    import io
    from PIL import Image
    bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
    bg.alpha_composite(im.convert("RGBA"))
    buf = io.BytesIO()
    bg.save(buf, "PNG")
    return web.Response(body=buf.getvalue(), content_type="image/png", headers={"Cache-Control": "no-store"})


async def api_logo(r: web.Request) -> web.Response:
    im = prices.logo_by_slug(prices.logo_slug(r.match_info["slug"]))
    if im is None:
        raise web.HTTPNotFound()
    return _png(im)


async def api_icon(r: web.Request) -> web.Response:
    from . import nrfepd, photos, design, icons
    if r.match_info["id"] not in icons.ICONS:
        raise web.HTTPNotFound()
    return _png(icons.render(r.match_info["id"]))

async def index(_r: web.Request) -> web.FileResponse:
    return web.FileResponse(ROOT / "web" / "manager.html", headers={"Cache-Control": "no-store"})


@web.middleware
async def local_only(request: web.Request, handler):
    """Chỉ nhận yêu cầu từ chính máy này và từ chính trang quản lý (chặn trang web lạ gọi vào)."""
    origin = request.headers.get("Origin")
    if origin and origin not in (f"http://{HOST}:{PORT}", f"http://localhost:{PORT}"):
        raise web.HTTPForbidden(text="Nguồn gọi không được phép")
    if request.host.split(":")[0] not in (HOST, "localhost"):
        raise web.HTTPForbidden(text="Host không được phép")
    return await handler(request)


async def on_start(app: web.Application) -> None:
    app["scheduler"] = asyncio.create_task(scheduler())
    app["web_scheduler"] = asyncio.create_task(web_scheduler())


def main() -> None:
    load()
    app = web.Application(middlewares=[local_only], client_max_size=32 * 1024 * 1024)
    app.on_startup.append(on_start)
    app.add_routes([
        web.get("/", index),
        web.get("/api/state", api_state),
        web.post("/api/scan", api_scan),
        web.post("/api/devices", api_add),
        web.patch("/api/devices/{id}", api_patch),
        web.delete("/api/devices/{id}", api_delete),
        web.put("/api/devices/{id}/slots/{slot}", api_set_slot),
        web.get("/api/devices/{id}/slots/{slot}/preview.png", api_preview),
        web.post("/api/devices/{id}/slots/{slot}/send", api_send),
        web.post("/api/devices/{id}/action", api_action),
        web.post("/api/images", api_upload_image),
        web.post("/api/photos/preview", api_photo_preview),
        web.post("/api/photos/blank", api_photo_blank),
        web.get("/api/photos/{name}/preview.png", api_photo_preview),
        web.get("/api/photos/{name}/original.jpg", api_photo_original),
        web.get("/api/photos/{name}", api_photo_get),
        web.put("/api/photos/{name}", api_photo_put),
        web.delete("/api/photos/{name}", api_photo_delete),
        web.post("/api/devices/{id}/slots/{slot}/next", api_slot_next),
        web.post("/api/prices/import", api_import_prices),
        web.post("/api/logos", api_upload_logo),
        web.get("/api/logos/{slug}.png", api_logo),
        web.put("/api/logos", api_set_logo),
        web.put("/api/prices/{code}", api_price_put),
        web.delete("/api/prices/{code}", api_price_delete),
        web.post("/api/price-columns", api_price_columns),
        web.post("/api/prices/push", api_prices_push),
        web.put("/api/price-web", api_web_settings),
        web.post("/api/price-web/check", api_web_check),
        web.put("/api/templates/{tid}", api_template_put),
        web.delete("/api/templates/{tid}", api_template_delete),
        web.post("/api/templates/preview", api_template_preview),
        web.get("/api/icons/{id}.png", api_icon),
    ])
    note(f"Mở http://{HOST}:{PORT} để quản lý")
    web.run_app(app, host=HOST, port=PORT, print=None)


if __name__ == "__main__":
    main()
