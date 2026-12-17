"""HKMovie (hkmovie6.com) Japanese anime cinema crawler.

Strictly respects hkmovie6.com/robots.txt:
- Fetches only public SSR pages: `/showing` and `/movie/<uuid>` (single path segment).
- Never requests disallowed paths (`/m6-api/`, `/vimeo-api/`, `/hkm-blog/`, `/movie/*/*/`).
- Uses a metadata cache keyed by `(uuid, updateAt)` to avoid re-fetching unchanged
  non-anime detail pages on every 6-hour run while refreshing all tracked anime
  and possible-anime films every run.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from crawlers.common import HKT, epoch_to_iso_hkt, fetch_text, load_json, now_hkt, today_hkt_str, write_json_atomic
from crawlers.nuxt_parser import extract_nuxt_payload

HKMOVIE_BASE = "https://hkmovie6.com"
HKMOVIE_SHOWING_URL = f"{HKMOVIE_BASE}/showing"

CATEGORY_MAP = {
    1: "I",
    2: "IIA",
    3: "IIB",
    4: "III",
}

ANIME_DISTRIBUTORS = (
    "medialink",
    "羚邦",
    "neofilms",
    "新映",
    "muse",
    "木棉花",
    "mighty media",
    "曼迪",
    "ani-one",
    "proware",
    "普威爾",
    "garageplay",
    "車庫",
    "cai chang",
    "采昌",
)

NON_JP_DEFINITE_LANGUAGES = (
    "英語",
    "english",
    "法語",
    "french",
    "韓語",
    "korean",
    "泰語",
    "thai",
    "德語",
    "german",
    "西班牙語",
    "spanish",
    "意大利語",
    "italian",
    "俄語",
    "russian",
    "普通話",
    "國語",
    "mandarin",
    "印地語",
    "hindi",
)

SPECIAL_SCREENING_KEYWORDS = (
    ("特典場", "特典場"),
    ("特典", "特典"),
    ("特別放映", "特別放映"),
    ("特別場", "特別場"),
    ("先行放映", "先行放映"),
    ("先行場", "先行場"),
    ("先行", "先行"),
    ("優先場", "優先場"),
    ("馬拉松", "馬拉松"),
    ("marathon", "馬拉松"),
    ("應援場", "應援場"),
    ("映後談", "映後談"),
    ("映後分享", "映後分享"),
)

_JSONLD_RE = re.compile(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', re.S)


def _extract_jsonld_movie(html: str) -> dict[str, Any]:
    for raw in _JSONLD_RE.findall(html):
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("@type") == "Movie":
            return obj
    return {}


def _find_fetch_dict(nuxt: dict[str, Any], required_key: str) -> dict[str, Any]:
    fetch_map = nuxt.get("fetch") or {}
    if isinstance(fetch_map, dict):
        for val in fetch_map.values():
            if isinstance(val, dict) and required_key in val:
                return val
    return {}


def parse_showing_index(html: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse `/showing` SSR HTML into `(showing_list, coming_list)` metadata summaries."""
    nuxt = extract_nuxt_payload(html)
    nav = _find_fetch_dict(nuxt, "showing")
    showing = [m for m in (nav.get("showing") or []) if isinstance(m, dict) and m.get("uuid")]
    coming = [m for m in (nav.get("coming") or []) if isinstance(m, dict) and m.get("uuid")]
    return showing, coming


def _format_release_date(movie: dict[str, Any], jsonld: dict[str, Any]) -> str | None:
    open_ts = movie.get("openDate")
    if isinstance(open_ts, (int, float)) and open_ts > 0:
        return datetime.fromtimestamp(open_ts, tz=HKT).strftime("%Y-%m-%d")
    rel = str(movie.get("releaseDate") or "").strip()
    m = re.match(r"(\d{4})年(\d{1,2})月(\d{1,2})日", rel)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    dp = str(jsonld.get("datePublished") or "").strip()
    if dp:
        try:
            dt = datetime.fromisoformat(dp.replace("Z", "+00:00")).astimezone(HKT)
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            pass
    return None


def _detect_special_flags(title: str, eng_title: str, showtimes: list[dict[str, Any]]) -> list[str]:
    texts = [title, eng_title]
    for st in showtimes:
        texts.extend(st.get("versions") or [])
        if st.get("house"):
            texts.append(str(st["house"]))
    blob = " ".join(texts)
    blob_lower = blob.lower()
    flags: list[str] = []
    for kw, label in SPECIAL_SCREENING_KEYWORDS:
        if (kw in blob or kw in blob_lower) and label not in flags:
            # Avoid duplicating 特典 when 特典場 is already captured
            if label == "特典" and "特典場" in flags:
                continue
            if label == "先行" and ("先行場" in flags or "先行放映" in flags):
                continue
            flags.append(label)
    return flags


def classify_anime(
    *,
    uuid: str,
    genres: list[str],
    language: str,
    versions: list[str],
    distributors: list[str],
    synopsis: str,
    overrides: dict[str, list[str]],
) -> tuple[str, str]:
    """Classify a film strictly using structured source fields + overrides.json.

    Never guesses from the title alone.
    Returns `(bucket, reason)` where bucket is one of:
    - `"anime"`
    - `"possible_anime"`
    - `"non_anime"`
    """
    deny_set = set(overrides.get("deny") or [])
    allow_set = set(overrides.get("allow") or [])
    if uuid in deny_set:
        return "non_anime", "Manual deny (overrides.json)"
    if uuid in allow_set:
        return "anime", "Manual allow (overrides.json)"

    genres_norm = [g.strip() for g in genres if g and str(g).strip()]
    genres_lower = {g.lower() for g in genres_norm}
    lang_str = (language or "").strip()
    lang_lower = lang_str.lower()
    versions_blob = " ".join(versions)
    dist_blob = " ".join(distributors).lower()

    is_animation = ("動畫" in genres_norm) or ("animation" in genres_lower)
    is_japanese = ("日語" in lang_str) or ("japanese" in lang_lower) or ("日語" in versions_blob)
    is_anime_dist = any(d in dist_blob for d in ANIME_DISTRIBUTORS)
    has_non_jp_lang = any(l in lang_lower for l in NON_JP_DEFINITE_LANGUAGES)

    if is_animation and (is_japanese or is_anime_dist):
        evidence = ["Genre: 動畫"]
        if is_japanese:
            evidence.append("Language: 日語")
        if is_anime_dist:
            evidence.append(f"Distributor: {', '.join(distributors)}")
        return "anime", " · ".join(evidence)

    if is_animation:
        # Cantonese-dubbed or missing-language animation may be Japanese anime -> Possible anime
        if not lang_str or "粵語" in lang_str or "cantonese" in lang_lower or not has_non_jp_lang:
            lang_note = f"Language: {lang_str}" if lang_str else "Language not stated"
            return "possible_anime", f"Genre: 動畫 · {lang_note}"
        # Explicit Western/non-JP animation (e.g. English/Mandarin with no Japanese audio or anime distributor)
        return "non_anime", f"Genre: 動畫 · Non-JP language ({lang_str})"

    # Some HKMovie anime entries omit genresList entirely (or mistag genre) while listing Japanese language
    if is_japanese and not genres_norm:
        return "possible_anime", "Language: 日語 · Genre not listed on HKMovie"

    if is_japanese and ("動畫" in synopsis or "聲優" in synopsis or "配音" in synopsis):
        return "possible_anime", "Language: 日語 · Animation/voice cast noted in HKMovie info"

    if is_anime_dist and not has_non_jp_lang:
        return "possible_anime", f"Anime distributor: {', '.join(distributors)}"

    return "non_anime", "No Japanese anime source signals"


def parse_movie_detail(
    html: str,
    *,
    list_status: str,
    overrides: dict[str, list[str]],
    ref_now: datetime | None = None,
) -> dict[str, Any]:
    """Parse an HKMovie `/movie/<uuid>` SSR page into a structured film record."""
    now = (ref_now or now_hkt()).astimezone(HKT)
    today_date = now.date()
    max_date = today_date + timedelta(days=14)

    nuxt = extract_nuxt_payload(html)
    jsonld = _extract_jsonld_movie(html)
    data_list = nuxt.get("data") or []
    movie = (data_list[0].get("movie") if data_list and isinstance(data_list[0], dict) else None) or {}
    show_block = _find_fetch_dict(nuxt, "showList")

    uuid = str(movie.get("uuid") or "").strip()
    if not uuid:
        raise ValueError("Missing movie uuid in HKMovie detail payload")

    title_zh = str(movie.get("name") or jsonld.get("name") or "").strip()
    title_en = str(movie.get("engName") or "").strip() or None
    if title_en == title_zh:
        title_en = None

    release_date = _format_release_date(movie, jsonld)
    duration = movie.get("duration")
    runtime_min = int(duration) if isinstance(duration, (int, float)) and duration > 0 else None

    rating = str(jsonld.get("contentRating") or movie.get("maturity") or "").strip()
    if not rating:
        cat_num = movie.get("category")
        if isinstance(cat_num, int) and cat_num in CATEGORY_MAP:
            rating = CATEGORY_MAP[cat_num]
    rating = rating or None

    language = str(movie.get("language") or "").strip()
    subtitle = str(movie.get("subtitle") or "").strip()
    genres = [
        str(g.get("name")).strip()
        for g in (movie.get("genresList") or [])
        if isinstance(g, dict) and g.get("name")
    ]
    if not genres and isinstance(jsonld.get("genre"), list):
        genres = [str(g).strip() for g in jsonld["genre"] if g]

    distributors: list[str] = []
    for d in movie.get("distributorsList") or []:
        if isinstance(d, dict) and d.get("name"):
            distributors.append(str(d["name"]).strip())
        elif isinstance(d, str) and d.strip():
            distributors.append(d.strip())

    poster_url = str(movie.get("poster") or jsonld.get("image") or "").strip() or None
    synopsis = str(movie.get("synopsis") or "").strip()

    # Scheduled dates within next 14 days (Hong Kong calendar dates)
    scheduled_dates: list[str] = []
    for ts in show_block.get("showDates") or []:
        if isinstance(ts, (int, float)) and ts > 0:
            d_obj = datetime.fromtimestamp(ts, tz=HKT).date()
            if today_date <= d_obj <= max_date:
                scheduled_dates.append(d_obj.isoformat())
    scheduled_dates = sorted(set(scheduled_dates))

    # Extract HK-only showtimes from showList (exclude Macau region == 3 or 澳門 in name)
    showtimes_by_cinema: list[dict[str, Any]] = []
    all_versions: list[str] = []
    hk_cinema_names: set[str] = set()
    observed_dates: set[str] = set()
    total_observed_shows = 0

    for entry in show_block.get("showList") or []:
        if not isinstance(entry, dict):
            continue
        cinema = entry.get("cinema") or {}
        c_name = str(cinema.get("name") or "").strip()
        c_region = cinema.get("region")
        if not c_name or c_region == 3 or "澳門" in c_name or "Macau" in c_name:
            continue

        versions = [str(v).strip() for v in (entry.get("versionsList") or []) if v and str(v).strip()]
        all_versions.extend(versions)

        shows_out: list[dict[str, Any]] = []
        for s in entry.get("showsList") or []:
            if not isinstance(s, dict):
                continue
            st_iso = epoch_to_iso_hkt(s.get("starttime"), milliseconds=False)
            if not st_iso:
                continue
            st_date_obj = datetime.fromisoformat(st_iso).date()
            if st_date_obj < today_date or st_date_obj > max_date:
                continue
            observed_dates.add(st_date_obj.isoformat())
            ticket_url = str(s.get("url") or "").strip() or None
            price = s.get("price")
            price_val = int(price) if isinstance(price, (int, float)) and price > 0 else None
            shows_out.append(
                {
                    "start_time": st_iso,
                    "date": st_date_obj.isoformat(),
                    "time": st_iso[11:16],
                    "house": str(s.get("house") or "").strip() or None,
                    "price_hkd": price_val,
                    "ticket_url": ticket_url,
                }
            )
            total_observed_shows += 1

        if shows_out:
            hk_cinema_names.add(c_name)
            shows_out.sort(key=lambda x: x["start_time"])
            showtimes_by_cinema.append(
                {
                    "cinema_id": str(cinema.get("uuid") or "").strip() or None,
                    "cinema": c_name,
                    "district": cinema.get("district"),
                    "region": c_region,
                    "versions": versions,
                    "shows": shows_out,
                }
            )

    # Ensure observed_dates are included in scheduled_dates
    scheduled_dates = sorted(set(scheduled_dates) | observed_dates)
    last_scheduled_date = scheduled_dates[-1] if scheduled_dates else None

    bucket, reason = classify_anime(
        uuid=uuid,
        genres=genres,
        language=language,
        versions=all_versions,
        distributors=distributors,
        synopsis=synopsis,
        overrides=overrides,
    )

    special_flags = _detect_special_flags(title_zh, title_en or "", showtimes_by_cinema)

    # Determine opening_soon vs now_showing using HK release_date and list_status
    is_opening_soon = list_status == "coming"
    if release_date:
        if release_date > today_date.isoformat():
            is_opening_soon = True
        elif list_status == "showing":
            is_opening_soon = False

    # Next-3-days metrics for showtime history snapshot
    three_day_cutoff = (today_date + timedelta(days=2)).isoformat()
    shows_next_3d = 0
    observed_dates_3d: set[str] = set()
    for c_item in showtimes_by_cinema:
        for s in c_item["shows"]:
            if today_date.isoformat() <= s["date"] <= three_day_cutoff:
                shows_next_3d += 1
                observed_dates_3d.add(s["date"])

    avg_shows_per_day = round(shows_next_3d / len(observed_dates_3d), 1) if observed_dates_3d else 0.0

    # Short 1-line summary without republishing full synopsis
    short_note = None
    if genres or language:
        parts = []
        if genres:
            parts.append(" / ".join(genres[:3]))
        if language:
            parts.append(language)
        if subtitle:
            parts.append(f"字幕: {subtitle}")
        short_note = " · ".join(parts)

    return {
        "id": f"hkmovie:{uuid}",
        "uuid": uuid,
        "source": "hkmovie",
        "source_label": "HKMovie",
        "title_zh": title_zh,
        "title_en": title_en,
        "release_date": release_date,
        "runtime_min": runtime_min,
        "rating": rating,
        "language": language or None,
        "subtitles": subtitle or None,
        "genres": genres,
        "distributor": ", ".join(distributors) if distributors else None,
        "url": f"{HKMOVIE_BASE}/movie/{uuid}",
        "poster_url": poster_url,
        "short_note": short_note,
        "classification": bucket,
        "classification_reason": reason,
        "status": "opening_soon" if is_opening_soon else "now_showing",
        "special_flags": special_flags,
        "scheduled_dates": scheduled_dates,
        "last_scheduled_date": last_scheduled_date,
        "observed_showtime_dates": sorted(observed_dates),
        "hk_cinema_count": len(hk_cinema_names),
        "showtimes_next_3d": shows_next_3d,
        "avg_showtimes_per_day": avg_shows_per_day,
        "hkmovie_total_showcount": int(movie.get("showCount") or 0),
        "showtimes": showtimes_by_cinema,
    }


def fetch_hkmovie_anime(
    *,
    overrides: dict[str, list[str]],
    meta_cache_path: Path,
    ref_now: datetime | None = None,
    delay_sec: float = 0.25,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch current & upcoming Japanese anime + possible anime from HKMovie."""
    now = (ref_now or now_hkt()).astimezone(HKT)
    showing_html = fetch_text(HKMOVIE_SHOWING_URL)
    showing_list, coming_list = parse_showing_index(showing_html)
    if not showing_list and not coming_list:
        raise ValueError("HKMovie /showing returned 0 showing and 0 coming films")

    # Combine showing and coming, deduplicating by uuid (preferring showing if in both)
    catalog: dict[str, tuple[dict[str, Any], str]] = {}
    for item in showing_list:
        catalog[item["uuid"]] = (item, "showing")
    for item in coming_list:
        if item["uuid"] not in catalog:
            catalog[item["uuid"]] = (item, "coming")

    cache: dict[str, dict[str, Any]] = load_json(meta_cache_path, {})
    allow_set = set(overrides.get("allow") or [])
    deny_set = set(overrides.get("deny") or [])

    films: list[dict[str, Any]] = []
    fetched_detail_count = 0
    cache_hits = 0
    detail_errors = 0

    for uuid, (summary, list_status) in catalog.items():
        if uuid in deny_set:
            continue

        update_at = summary.get("updateAt") or 0
        cached = cache.get(uuid)
        # Skip detail fetch for verified non_anime films classified within the last 7 days
        # (HKMovie bumps `updateAt` globally on batch syncs, even when genre/language don't change).
        recheck_cutoff = (now - timedelta(days=7)).strftime("%Y-%m-%d")
        cached_date = str((cached or {}).get("classified_date") or (cached or {}).get("last_seen_date") or "")
        if (
            cached
            and uuid not in allow_set
            and cached.get("classification") == "non_anime"
            and cached_date >= recheck_cutoff
        ):
            cache_hits += 1
            cached["last_seen_date"] = today_hkt_str(now)
            continue

        detail_url = f"{HKMOVIE_BASE}/movie/{uuid}"
        try:
            detail_html = fetch_text(detail_url)
            fetched_detail_count += 1
            film = parse_movie_detail(detail_html, list_status=list_status, overrides=overrides, ref_now=now)
            cache[uuid] = {
                "update_at": update_at,
                "classification": film["classification"],
                "reason": film["classification_reason"],
                "title_zh": film["title_zh"],
                "classified_date": today_hkt_str(now),
                "last_seen_date": today_hkt_str(now),
            }
            if film["classification"] in ("anime", "possible_anime"):
                films.append(film)
        except Exception:  # noqa: BLE001
            detail_errors += 1
        if delay_sec > 0:
            time.sleep(delay_sec)

    # Prune stale cache entries not seen in 180 days
    cutoff = (now - timedelta(days=180)).strftime("%Y-%m-%d")
    pruned_cache = {
        k: v
        for k, v in cache.items()
        if isinstance(v, dict) and str(v.get("last_seen_date") or "9999-99-99") >= cutoff
    }
    write_json_atomic(meta_cache_path, pruned_cache)

    stats = {
        "catalog_total": len(catalog),
        "details_fetched": fetched_detail_count,
        "cache_hits": cache_hits,
        "detail_errors": detail_errors,
        "anime_count": sum(1 for f in films if f["classification"] == "anime"),
        "possible_anime_count": sum(1 for f in films if f["classification"] == "possible_anime"),
    }
    return films, stats
