"""Orchestrator for HK Culture Radar crawlers.

Runs each source independently:
- If a source fails or returns 0 unexpectedly when previous data existed,
  keeps its last-good data, marks it stale, and still writes/deploys all sources.
- Deduplicates per source by stable ID.
- Persists small state files in `data/` (pruned > 180 days) and outputs `site/data/radar.json`.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from crawlers.cityline import fetch_cityline_concerts
from crawlers.common import (
    HISTORY_RETENTION_DAYS,
    iso_hkt,
    load_json,
    merge_seen_timestamps,
    now_hkt,
    prune_cutoff_date,
    write_json_atomic,
)
from crawlers.history import evaluate_thinning, update_showtime_history
from crawlers.hkmovie import fetch_hkmovie_anime
from crawlers.urbtix import fetch_urbtix_concerts

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
CONFIG_DIR = REPO_ROOT / "config"
SITE_DATA_DIR = REPO_ROOT / "site" / "data"

SKIPPED_SOURCES = [
    {
        "id": "ticketflap",
        "label": "Ticketflap",
        "kind": "concerts",
        "status": "skipped",
        "reason": "Blocked by Reblaze anti-bot JS challenge (HTTP 247) on public pages and sitemap.",
    },
    {
        "id": "hkticketing",
        "label": "HK Ticketing",
        "kind": "concerts",
        "status": "skipped",
        "reason": "Protected by Alibaba AWSC/Baxia anti-bot SPA with no accessible public JSON listing.",
    },
    {
        "id": "kktix",
        "label": "KKTIX",
        "kind": "concerts",
        "status": "skipped",
        "reason": "Cloudflare returns HTTP 403 from GitHub Actions runner IPs on events.atom and HTML pages.",
    },
]


def _prune_seen_registry(registry: dict[str, str], cutoff_ymd: str) -> dict[str, str]:
    """Prune historical first_seen entries older than 180 days."""
    return {
        k: v
        for k, v in registry.items()
        if isinstance(v, str) and v[:10] >= cutoff_ymd
    }


def _run_independent_source(
    *,
    source_id: str,
    label: str,
    kind: str,
    state_path: Path,
    fetcher: Any,
    fetched_at: str,
    cutoff_ymd: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    prev_state = load_json(state_path, {"items": [], "seen_registry": {}, "last_success_at": None})
    prev_items = prev_state.get("items") or []
    seen_registry: dict[str, str] = _prune_seen_registry(prev_state.get("seen_registry") or {}, cutoff_ymd)

    # Seed previous items' first_seen into registry
    for it in prev_items:
        if isinstance(it, dict) and it.get("id") and it.get("first_seen"):
            seen_registry.setdefault(it["id"], it["first_seen"])

    try:
        fresh_items, extra_meta = fetcher()
        if len(fresh_items) == 0 and len(prev_items) > 0:
            raise RuntimeError(
                f"{label} returned 0 items unexpectedly (previously had {len(prev_items)}); keeping last-good data."
            )

        # Build dummy prev_items list from seen_registry so returning IDs keep original first_seen
        reg_prev = [{"id": k, "first_seen": v} for k, v in seen_registry.items()]
        merged = merge_seen_timestamps(fresh_items, reg_prev, fetched_at)
        for it in merged:
            seen_registry[it["id"]] = it["first_seen"]

        new_state = {
            "source": source_id,
            "label": label,
            "last_success_at": fetched_at,
            "last_attempt_at": fetched_at,
            "status": "ok",
            "stale": False,
            "error": None,
            "meta": extra_meta,
            "seen_registry": seen_registry,
            "items": merged,
        }
        write_json_atomic(state_path, new_state)
        status_obj = {
            "id": source_id,
            "label": label,
            "kind": kind,
            "status": "ok",
            "stale": False,
            "count": len(merged),
            "last_success_at": fetched_at,
            "error": None,
            "meta": extra_meta,
        }
        return merged, status_obj
    except Exception as exc:  # noqa: BLE001
        err_msg = f"{type(exc).__name__}: {exc}"
        fallback_state = {
            "source": source_id,
            "label": label,
            "last_success_at": prev_state.get("last_success_at"),
            "last_attempt_at": fetched_at,
            "status": "stale" if prev_items else "error",
            "stale": True,
            "error": err_msg,
            "meta": prev_state.get("meta") or {},
            "seen_registry": seen_registry,
            "items": prev_items,
        }
        write_json_atomic(state_path, fallback_state)
        status_obj = {
            "id": source_id,
            "label": label,
            "kind": kind,
            "status": "stale" if prev_items else "error",
            "stale": True,
            "count": len(prev_items),
            "last_success_at": prev_state.get("last_success_at"),
            "error": err_msg,
            "meta": prev_state.get("meta") or {},
        }
        return prev_items, status_obj


def _concert_sort_key(item: dict[str, Any]) -> tuple[int, str, str, str]:
    """Sort concerts by next sale date first, then event date."""
    sale_at = item.get("next_sale_at")
    ev_dates = item.get("event_dates") or []
    first_ev = ev_dates[0] if ev_dates else "9999-12-31T23:59:59+08:00"
    # Bucket 0: upcoming sale window; Bucket 1: active/other with sale timestamp; Bucket 2: no sale timestamp
    status = item.get("sale_status") or ""
    if status.startswith("Upcoming") and sale_at:
        return (0, sale_at, first_ev, item["id"])
    if sale_at and status != "Sold out":
        return (1, sale_at, first_ev, item["id"])
    if status != "Sold out":
        return (2, first_ev, "9999", item["id"])
    return (3, first_ev, sale_at or "9999", item["id"])


def main() -> int:
    now = now_hkt()
    fetched_at = iso_hkt(now)
    cutoff_ymd = prune_cutoff_date(now, days=HISTORY_RETENTION_DAYS)

    overrides = load_json(CONFIG_DIR / "overrides.json", {"allow": [], "deny": []})
    history_path = DATA_DIR / "showtime_history.json"
    meta_cache_path = DATA_DIR / "hkmovie_meta_cache.json"

    source_statuses: list[dict[str, Any]] = []

    # 1. Cityline concerts
    cityline_items, cityline_status = _run_independent_source(
        source_id="cityline",
        label="Cityline",
        kind="concerts",
        state_path=DATA_DIR / "state_cityline.json",
        fetcher=lambda: (fetch_cityline_concerts(ref_now=now), {"endpoint": "utsvEventList.json"}),
        fetched_at=fetched_at,
        cutoff_ymd=cutoff_ymd,
    )
    source_statuses.append(cityline_status)

    # 2. URBTIX concerts (official data.gov.hk XML)
    def _urbtix_fetch():
        items, batch_ymd = fetch_urbtix_concerts(ref_now=now)
        return items, {"batch_date": batch_ymd}

    urbtix_items, urbtix_status = _run_independent_source(
        source_id="urbtix",
        label="URBTIX",
        kind="concerts",
        state_path=DATA_DIR / "state_urbtix.json",
        fetcher=_urbtix_fetch,
        fetched_at=fetched_at,
        cutoff_ymd=cutoff_ymd,
    )
    source_statuses.append(urbtix_status)

    # 3. HKMovie anime
    hkmovie_items, hkmovie_status = _run_independent_source(
        source_id="hkmovie",
        label="HKMovie",
        kind="anime",
        state_path=DATA_DIR / "state_hkmovie.json",
        fetcher=lambda: fetch_hkmovie_anime(
            overrides=overrides,
            meta_cache_path=meta_cache_path,
            ref_now=now,
        ),
        fetched_at=fetched_at,
        cutoff_ymd=cutoff_ymd,
    )
    source_statuses.append(hkmovie_status)

    # Update daily HK showtime history & attach thinning signals
    history = load_json(history_path, {})
    if hkmovie_status["status"] == "ok":
        history = update_showtime_history(history, hkmovie_items, ref_now=now)
        write_json_atomic(history_path, history)

    enriched_anime: list[dict[str, Any]] = []
    for film in hkmovie_items:
        f_copy = dict(film)
        f_copy["thinning"] = evaluate_thinning(f_copy, history.get(f_copy["id"], {}), ref_now=now)
        enriched_anime.append(f_copy)

    # Sort anime: opening_soon by release_date asc, now_showing by hk_cinema_count desc then release_date desc
    enriched_anime.sort(
        key=lambda f: (
            0 if f.get("classification") == "anime" else 1,
            0 if f.get("status") == "opening_soon" else 1,
            f.get("release_date") or "9999-12-31" if f.get("status") == "opening_soon" else "",
            -(f.get("hk_cinema_count") or 0),
            f.get("title_zh") or "",
        )
    )

    concerts = list(cityline_items) + list(urbtix_items)
    concerts.sort(key=_concert_sort_key)

    radar_payload = {
        "meta": {
            "updated_at": fetched_at,
            "timezone": "Asia/Hong_Kong",
            "retention_days": HISTORY_RETENTION_DAYS,
            "counts": {
                "anime": sum(1 for f in enriched_anime if f.get("classification") == "anime"),
                "possible_anime": sum(1 for f in enriched_anime if f.get("classification") == "possible_anime"),
                "concerts": len(concerts),
            },
        },
        "sources": source_statuses,
        "skipped_sources": SKIPPED_SOURCES,
        "anime": enriched_anime,
        "concerts": concerts,
    }

    write_json_atomic(SITE_DATA_DIR / "radar.json", radar_payload)

    print(
        f"[HK Culture Radar] Updated at {fetched_at} | "
        f"Cityline={cityline_status['count']} ({cityline_status['status']}) | "
        f"URBTIX={urbtix_status['count']} ({urbtix_status['status']}) | "
        f"HKMovie={hkmovie_status['count']} ({hkmovie_status['status']}, "
        f"anime={radar_payload['meta']['counts']['anime']}, "
        f"possible={radar_payload['meta']['counts']['possible_anime']})"
    )
    for s in source_statuses:
        if s["error"]:
            print(f"  WARN {s['label']}: {s['error']}", file=sys.stderr)

    # Fail workflow only if ALL sources failed and have zero items
    if all(s["status"] == "error" and s["count"] == 0 for s in source_statuses):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
