"""Daily Hong Kong showtime history snapshots & transparent thinning signal."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from crawlers.common import HISTORY_RETENTION_DAYS, HKT, now_hkt, prune_cutoff_date, today_hkt_str

MIN_DAYS_OUT_FOR_THINNING = 14
MIN_HISTORY_DAYS_FOR_PEAK = 3
FEW_CINEMAS_THRESHOLD = 2


def update_showtime_history(
    history: dict[str, dict[str, dict[str, Any]]],
    films: list[dict[str, Any]],
    *,
    ref_now: datetime | None = None,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Snapshot each film once per Hong Kong calendar day and prune entries > 180 days.

    Structure:
    {
      "hkmovie:<uuid>": {
        "2026-12-17": {
          "cinema_count": 20,
          "showtimes_next_3d": 25,
          "avg_showtimes_per_day": 25.0,
          "last_scheduled_date": "2026-12-24"
        }
      }
    }
    """
    now = (ref_now or now_hkt()).astimezone(HKT)
    today_key = today_hkt_str(now)
    cutoff = prune_cutoff_date(now, days=HISTORY_RETENTION_DAYS)

    updated: dict[str, dict[str, dict[str, Any]]] = {}
    for film_id, day_map in (history or {}).items():
        if not isinstance(day_map, dict):
            continue
        kept = {d: snap for d, snap in day_map.items() if isinstance(d, str) and d >= cutoff}
        if kept:
            updated[film_id] = kept

    for film in films:
        film_id = film["id"]
        film_days = updated.setdefault(film_id, {})
        # Snapshot once per HK calendar day (keep first snapshot of the day unless it had 0 cinemas and later run got >0)
        existing = film_days.get(today_key)
        new_snap = {
            "cinema_count": int(film.get("hk_cinema_count") or 0),
            "showtimes_next_3d": int(film.get("showtimes_next_3d") or 0),
            "avg_showtimes_per_day": float(film.get("avg_showtimes_per_day") or 0.0),
            "last_scheduled_date": film.get("last_scheduled_date"),
        }
        if existing is None or (existing.get("cinema_count", 0) == 0 and new_snap["cinema_count"] > 0):
            film_days[today_key] = new_snap

    return updated


def _fmt_num(val: float) -> str:
    return str(int(val)) if float(val).is_integer() else f"{val:.1f}"


def evaluate_thinning(
    film: dict[str, Any],
    film_history: dict[str, dict[str, Any]],
    *,
    ref_now: datetime | None = None,
) -> dict[str, Any]:
    """Compute transparent showtime thinning metadata and evidence text."""
    now = (ref_now or now_hkt()).astimezone(HKT)
    today_d = now.date()

    days_tracked = len(film_history)
    cinema_count = int(film.get("hk_cinema_count") or 0)
    current_avg = float(film.get("avg_showtimes_per_day") or 0.0)
    peaks = [float(s.get("avg_showtimes_per_day") or 0.0) for s in film_history.values()]
    peak_avg = max(peaks) if peaks else current_avg

    days_since_release: int | None = None
    rel_str = film.get("release_date")
    if isinstance(rel_str, str) and len(rel_str) == 10:
        try:
            days_since_release = (today_d - date.fromisoformat(rel_str)).days
        except ValueError:
            days_since_release = None

    if film.get("status") == "opening_soon":
        return {
            "is_thinning": False,
            "days_tracked": days_tracked,
            "days_since_release": days_since_release,
            "peak_avg_showtimes_per_day": peak_avg if days_tracked >= MIN_HISTORY_DAYS_FOR_PEAK else None,
            "evidence": None,
            "history_note": "Not released yet",
        }

    is_out_enough = days_since_release is not None and days_since_release >= MIN_DAYS_OUT_FOR_THINNING
    has_enough_history = days_tracked >= MIN_HISTORY_DAYS_FOR_PEAK

    cinema_word = "cinema" if cinema_count == 1 else "cinemas"
    base_stat = f"{cinema_count} {cinema_word} · {_fmt_num(current_avg)} showtimes/day"

    thinning_by_peak = (
        is_out_enough
        and has_enough_history
        and peak_avg > 0
        and current_avg < (0.5 * peak_avg)
    )
    thinning_by_few_cinemas = (
        is_out_enough
        and 0 < cinema_count <= FEW_CINEMAS_THRESHOLD
    )

    is_thinning = thinning_by_peak or thinning_by_few_cinemas

    if has_enough_history:
        evidence = f"{base_stat}, peak {_fmt_num(peak_avg)}"
        history_note = f"{days_tracked} days tracked"
    else:
        evidence = f"{base_stat} · Not enough history yet ({days_tracked}d tracked)"
        history_note = f"Not enough history yet ({days_tracked}d tracked)"

    return {
        "is_thinning": is_thinning,
        "days_tracked": days_tracked,
        "days_since_release": days_since_release,
        "peak_avg_showtimes_per_day": peak_avg if has_enough_history else None,
        "evidence": evidence,
        "history_note": history_note,
    }
