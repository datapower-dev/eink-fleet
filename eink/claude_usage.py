"""Tính mức dùng Claude Code từ nhật ký cục bộ (~/.claude/projects/**/*.jsonl).

Đây là số token và số lượt trả lời ghi trong nhật ký, không phải % quota chính thức.
Chỉ đọc trường thời gian, model và usage; không đọc nội dung hội thoại.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

LOG_ROOT = Path.home() / ".claude" / "projects"
_cache: dict[str, tuple[float, int, dict]] = {}


def _read_file(path: Path) -> dict:
    """msg_id -> (timestamp, input, cache_read, output). Một tin nhắn có nhiều dòng; lấy dòng cuối."""
    out: dict[str, tuple] = {}
    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if '"usage"' not in line or '"assistant"' not in line:
                continue
            try:
                o = json.loads(line)
            except ValueError:
                continue
            msg = o.get("message") or {}
            u = msg.get("usage")
            if o.get("type") != "assistant" or not u or not o.get("timestamp"):
                continue
            try:
                ts = dt.datetime.fromisoformat(o["timestamp"].replace("Z", "+00:00"))
            except ValueError:
                continue
            key = msg.get("id") or o.get("uuid")
            out[key] = (
                ts,
                (u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0),
                u.get("cache_read_input_tokens") or 0,
                u.get("output_tokens") or 0,
                msg.get("model") or "",
            )
    return out


def _records() -> list[tuple]:
    recs: dict[str, tuple] = {}
    if not LOG_ROOT.exists():
        return []
    for p in LOG_ROOT.rglob("*.jsonl"):
        try:
            st = p.stat()
        except OSError:
            continue
        c = _cache.get(str(p))
        if not c or c[0] != st.st_mtime or c[1] != st.st_size:
            c = (st.st_mtime, st.st_size, _read_file(p))
            _cache[str(p)] = c
        recs.update(c[2])
    return list(recs.values())


def _bucket() -> dict:
    return {"messages": 0, "input": 0, "cache_read": 0, "output": 0}


def _add(b: dict, r: tuple) -> None:
    b["messages"] += 1
    b["input"] += r[1]
    b["cache_read"] += r[2]
    b["output"] += r[3]


def summary(now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now().astimezone()
    today = now.date()
    h5, d1, d7 = _bucket(), _bucket(), _bucket()
    days = {today - dt.timedelta(days=i): _bucket() for i in range(6, -1, -1)}
    hours = [0] * 24                      # token ra theo từng giờ trong 24 giờ gần nhất
    models: dict[str, int] = {}
    last = None
    for r in _records():
        ts = r[0].astimezone(now.tzinfo)
        age = now - ts
        if age < dt.timedelta(0):
            continue
        if last is None or ts > last:
            last = ts
        if age <= dt.timedelta(hours=5):
            _add(h5, r)
        if ts.date() == today:
            _add(d1, r)
        if ts.date() in days:
            _add(days[ts.date()], r)
            _add(d7, r)
            models[r[4]] = models.get(r[4], 0) + r[3]
        if age < dt.timedelta(hours=24):
            hours[23 - int(age.total_seconds() // 3600)] += r[3]
    return {
        "now": now,
        "last_activity": last,
        "h5": h5, "today": d1, "d7": d7,
        "days": [(d, b) for d, b in days.items()],
        "hours": hours,
        "top_model": max(models, key=models.get) if models else "",
    }
