"""Shared HTTP, timezone, and state persistence helpers for crawlers."""

from __future__ import annotations

import json
import os
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

HKT = timezone(timedelta(hours=8))
USER_AGENT = "HKCultureRadar/1.0 (+https://github.com/LawZhou/hk-culture-radar)"
HISTORY_RETENTION_DAYS = 180


def now_hkt() -> datetime:
    """Return the current time in Asia/Hong_Kong (UTC+8)."""
    return datetime.now(HKT)


def iso_hkt(dt: datetime | None = None) -> str:
    """Format a datetime as ISO-8601 in Asia/Hong_Kong."""
    target = dt if dt is not None else now_hkt()
    return target.astimezone(HKT).replace(microsecond=0).isoformat()


def epoch_to_iso_hkt(ts: int | float | None, *, milliseconds: bool = False) -> str | None:
    """Convert a Unix timestamp (seconds or milliseconds) to an HKT ISO string."""
    if ts is None:
        return None
    try:
        val = float(ts)
    except (TypeError, ValueError):
        return None
    if milliseconds:
        val /= 1000.0
    if val <= 0:
        return None
    return datetime.fromtimestamp(val, tz=HKT).replace(microsecond=0).isoformat()


def today_hkt_str(dt: datetime | None = None) -> str:
    """Return YYYY-MM-DD in Asia/Hong_Kong."""
    target = dt if dt is not None else now_hkt()
    return target.astimezone(HKT).strftime("%Y-%m-%d")


def fetch_text(
    url: str,
    *,
    timeout: int = 20,
    retries: int = 2,
    backoff_sec: float = 1.5,
    accept: str = "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
) -> str:
    """Fetch a public URL with clear User-Agent and gentle retry on transient errors."""
    last_err: Exception | None = None
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": accept,
        "Accept-Language": "zh-HK,zh;q=0.9,en;q=0.8",
    }
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                charset = resp.headers.get_content_charset() or "utf-8"
                return raw.decode(charset, errors="replace")
        except urllib.error.HTTPError as exc:
            last_err = exc
            # Never retry client/anti-bot blocks (4xx or non-standard 247)
            if 400 <= exc.code < 500 or exc.code == 247:
                raise
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        if attempt < retries:
            time.sleep(backoff_sec * (attempt + 1))
    assert last_err is not None
    raise last_err


def load_json(path: Path, default: Any) -> Any:
    """Load JSON from disk, returning default if file does not exist or is invalid."""
    if not path.exists():
        return default
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def write_json_atomic(path: Path, data: Any) -> None:
    """Write formatted UTF-8 JSON atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def prune_cutoff_date(ref_dt: datetime | None = None, days: int = HISTORY_RETENTION_DAYS) -> str:
    """Return YYYY-MM-DD cutoff string `days` before ref_dt in HKT."""
    base = (ref_dt or now_hkt()).astimezone(HKT)
    return (base - timedelta(days=days)).strftime("%Y-%m-%d")


def merge_seen_timestamps(
    items: list[dict[str, Any]],
    previous_items: list[dict[str, Any]],
    fetched_at: str,
) -> list[dict[str, Any]]:
    """Preserve first_seen across runs and set last_seen / fetched_at."""
    prev_by_id = {it["id"]: it for it in previous_items if isinstance(it, dict) and "id" in it}
    merged: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for item in items:
        item_id = item["id"]
        if item_id in seen_ids:
            continue
        seen_ids.add(item_id)
        prev = prev_by_id.get(item_id)
        item["first_seen"] = prev.get("first_seen") if prev and prev.get("first_seen") else fetched_at
        item["last_seen"] = fetched_at
        item["fetched_at"] = fetched_at
        merged.append(item)
    return merged
