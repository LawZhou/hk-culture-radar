"""Cityline Hong Kong concert & live-music crawler.

Uses Cityline's public CloudFront JSON feed (`www.cityline.com/data/utsvEventList.json`).
Does NOT crawl `shows.cityline.com` HTML pages (which disallow crawling in robots.txt).
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from crawlers.common import HKT, epoch_to_iso_hkt, fetch_text, iso_hkt, now_hkt

CITYLINE_EVENTS_URL = "https://www.cityline.com/data/utsvEventList.json"

# Recognized Hong Kong venues to extract from Cityline hashtags when venue.code == "$$ONLIVE"
KNOWN_HK_VENUES = [
    ("啟德主場館", "Kai Tak Stadium"),
    ("啟德體藝館", "Kai Tak Arena"),
    ("亞洲國際博覽館", "AsiaWorld-Expo"),
    ("香港體育館", "Hong Kong Coliseum"),
    ("伊利沙伯體育館", "Queen Elizabeth Stadium"),
    ("麥花臣場館", "MacPherson Stadium"),
    ("香港會議展覽中心", "HKCEC"),
    ("香港演藝學院", "HKAPA"),
    ("香港文化中心", "Hong Kong Cultural Centre"),
    ("香港大會堂", "Hong Kong City Hall"),
    ("西九文化區", "West Kowloon Cultural District"),
    ("自由空間", "Freespace"),
    ("戲曲中心", "Xiqu Centre"),
    ("東蒲胡李名靜體育館", "Kitty Woo Stadium, TungPo"),
    ("東蒲", "TungPo"),
    ("青年廣場", "Youth Square"),
    ("Y綜藝館", "Y-Theatre, Youth Square"),
    ("安盛創夢館", "AXA Dreamland"),
    ("安盛 x 竹翠公園", "AXA x Wonderland"),
    ("竹翠公園", "Wonderland, West Kowloon"),
    ("中環海濱活動空間", "Central Harbourfront Event Space"),
    ("海洋公園", "Ocean Park"),
    ("荃灣大會堂", "Tsuen Wan Town Hall"),
    ("沙田大會堂", "Sha Tin Town Hall"),
    ("屯門大會堂", "Tuen Mun Town Hall"),
    ("元朗劇院", "Yuen Long Theatre"),
    ("高山劇場", "Ko Shan Theatre"),
    ("Portal", "PORTAL, San Po Kong"),
    ("MOM Livehouse", "MOM Livehouse"),
    ("The Vine", "The Vine Centre"),
]

NON_HK_MARKERS = {
    "澳門",
    "macau",
    "macao",
    "中國內地",
    "mainland china",
    "深圳",
    "shenzhen",
    "廣州",
    "guangzhou",
    "珠海",
    "zhuhai",
    "佛山",
    "上海",
    "北京",
    "成都",
    "重慶",
    "武漢",
    "南京",
    "杭州",
    "台灣",
    "taiwan",
    "台北",
    "taipei",
    "新加坡",
    "singapore",
    "吉隆坡",
    "malaysia",
}

HK_MARKERS = {"香港", "hongkong", "hong kong", "hk"}

EXCLUDE_NON_MUSIC_KEYWORDS = (
    "巴士",
    "旅客日票",
    "交通",
    "專綫",
    "專線",
    "專車",
    "導賞團",
    "guided tour",
    "工作坊",
    "workshop",
    "展覽",
    "exhibition",
    "電影節",
    "film festival",
    "話劇",
    "舞台劇",
    "戲劇",
    "兒童劇",
    "親子",
    "講座",
    "talk",
    "一日遊",
    "tour pass",
    "馬戲",
    "circus",
    "魔術",
    "棟篤笑",
    "stand-up",
    "體育",
    "football",
    "soccer",
    "rugby",
    "tennis",
    "basketball",
    "badminton",
    "boxing",
    "marathon",
    "馬拉松",
)

MUSIC_KEYWORDS = (
    "演唱會",
    "音樂會",
    "演奏會",
    "音樂節",
    "歌友會",
    "拉闊",
    "concert",
    "live tour",
    "world tour",
    "asia tour",
    "live in hong kong",
    "live concert",
    "music festival",
    "music live",
    "recital",
    "symphony",
    "orchestra",
    "philharmonic",
    "jazz",
    "unplugged",
    "fan concert",
    "fancon",
    "fan-con",
    "live house",
    "livehouse",
    "acoustic",
    "gig",
)


def _normalize_url(url: str | None) -> str | None:
    if not url:
        return None
    return url.replace("{pbLang}", "tc").strip()


def _parse_hkt_local_str(val: str | None) -> str | None:
    if not val:
        return None
    s = val.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(s, fmt).replace(tzinfo=HKT)
            return dt.isoformat()
        except ValueError:
            continue
    return None


def _is_hk_event(raw: dict[str, Any]) -> bool:
    tags_tc = [str(t).strip() for t in (raw.get("tcHashTags") or []) if t]
    tags_en = [str(t).strip() for t in (raw.get("enHashTags") or []) if t]
    title_tc = str(raw.get("nameTc") or "")
    title_en = str(raw.get("nameEng") or "")
    venue = raw.get("venue") or {}
    venue_region = str(venue.get("region") or "").upper()

    tags_lower = {t.lower() for t in tags_tc + tags_en}
    title_lower = f"{title_tc} {title_en}".lower()

    has_non_hk_tag = any(m in tags_lower for m in NON_HK_MARKERS)
    has_non_hk_title = any(
        m in title_lower for m in ("澳門", "macau", "macao", "深圳", "shenzhen", "廣州", "guangzhou", "珠海")
    )
    has_hk_tag = any(m in tags_lower for m in HK_MARKERS)
    has_hk_title = ("香港" in title_tc) or ("hong kong" in title_lower)
    has_hk_region = venue_region in {"HK", "HKI", "KLN", "NT"}

    if (has_non_hk_tag or has_non_hk_title) and not (has_hk_tag or has_hk_title or has_hk_region):
        return False
    return has_hk_tag or has_hk_title or has_hk_region


def _is_concert_or_live_music(raw: dict[str, Any]) -> bool:
    cfg = raw.get("config") or {}
    cats = [str(c).lower() for c in (cfg.get("categoryList") or [])]
    tags_tc = [str(t) for t in (raw.get("tcHashTags") or []) if t]
    tags_en = [str(t) for t in (raw.get("enHashTags") or []) if t]
    title_tc = str(raw.get("nameTc") or "")
    title_en = str(raw.get("nameEng") or "")
    blob = " ".join([title_tc, title_en, *tags_tc, *tags_en]).lower()

    # Explicit music keyword match takes precedence over generic exclusions unless clearly transport/tour
    has_music = any(kw in blob for kw in MUSIC_KEYWORDS)
    if any(ex in blob for ex in ("巴士", "旅客日票", "專綫", "專線", "專車", "導賞團", "guided tour", "一日遊")):
        return False
    if has_music:
        return True

    # For shows/presales/priority categories, exclude clearly non-music events (sports, comedy, workshops, films, etc.)
    if any(c in cats for c in ("shows", "presales", "priority")):
        if any(ex in blob for ex in EXCLUDE_NON_MUSIC_KEYWORDS):
            return False
        # Exclude pure non-music fanmeetings unless concert/live/music is mentioned
        if ("粉絲見面會" in blob or "fan meeting" in blob or "fanmeeting" in blob) and not has_music:
            return False
        return True

    return False


def _extract_venue(raw: dict[str, Any]) -> str | None:
    venue = raw.get("venue") or {}
    code = str(venue.get("code") or "")
    if code and code != "$$ONLIVE":
        name = (venue.get("nameTc") or venue.get("nameEng") or "").strip()
        if name and name not in {"-", "On-Live", "線上直播"}:
            return name

    tags = [str(t).strip() for t in (raw.get("tcHashTags") or []) + (raw.get("enHashTags") or []) if t]
    tags_joined = " | ".join(tags)
    tags_lower = tags_joined.lower()
    for tc_name, en_name in KNOWN_HK_VENUES:
        if tc_name in tags_joined or en_name.lower() in tags_lower:
            return tc_name
    return None


def _extract_event_dates(raw: dict[str, Any]) -> tuple[list[str], str | None]:
    dates: list[str] = []
    for perf in raw.get("performingDates") or []:
        iso = None
        if perf.get("date"):
            iso = epoch_to_iso_hkt(perf.get("date"), milliseconds=True)
        if not iso and perf.get("dateDisplay"):
            iso = _parse_hkt_local_str(perf.get("dateDisplay"))
        if iso:
            dates.append(iso)
    dates = sorted(set(dates))

    if not dates:
        for d_str in raw.get("availiablePerfDates") or []:
            if isinstance(d_str, str) and len(d_str) == 8 and d_str.isdigit():
                dates.append(f"{d_str[:4]}-{d_str[4:6]}-{d_str[6:8]}T00:00:00+08:00")
        dates = sorted(set(dates))

    display: str | None = None
    if dates:
        d_first = dates[0][:10]
        d_last = dates[-1][:10]
        display = d_first if d_first == d_last else f"{d_first} – {d_last}"
    elif raw.get("displayDate"):
        display = str(raw["displayDate"]).strip()
    return dates, display


def _classify_sale_window(raw: dict[str, Any], ref_now: datetime) -> tuple[dict[str, str | None], str | None, str, str | None]:
    cfg = raw.get("config") or {}
    cats = [str(c).lower() for c in (cfg.get("categoryList") or [])]
    nature_tc = (cfg.get("natureTc") or "").strip()
    nature_en = (cfg.get("natureEn") or "").strip()
    nature_label = nature_tc or nature_en or None
    nature_blob = f"{nature_tc} {nature_en}".lower()

    on_sale_iso = epoch_to_iso_hkt(raw.get("onSaleTime"), milliseconds=True)
    sale_end_iso = _parse_hkt_local_str(cfg.get("onSaleEnd"))

    windows: dict[str, str | None] = {
        "public_sale_at": None,
        "public_sale_raw": None,
        "presale_at": None,
        "presale_raw": None,
        "ballot_at": None,
        "ballot_raw": None,
        "sale_end_at": sale_end_iso,
    }

    is_ballot = any(k in nature_blob for k in ("抽籤", "登記", "ballot", "registration"))
    is_presale = (
        any(k in nature_blob for k in ("優先", "預售", "會員", "尊屬", "presale", "priority", "membership"))
        or any(c in cats for c in ("presales", "priority"))
    )

    if is_ballot:
        windows["ballot_at"] = on_sale_iso
        windows["ballot_raw"] = nature_label
    elif is_presale:
        windows["presale_at"] = on_sale_iso
        windows["presale_raw"] = nature_label
    else:
        windows["public_sale_at"] = on_sale_iso
        windows["public_sale_raw"] = nature_label or ("公開發售" if on_sale_iso else None)

    next_sale_at = windows["public_sale_at"] or windows["presale_at"] or windows["ballot_at"]

    # Determine sale_status strictly from stated source fields
    sold_out = bool(cfg.get("soldOut"))
    if sold_out:
        status = "Sold out"
    elif on_sale_iso:
        on_sale_dt = datetime.fromisoformat(on_sale_iso)
        sale_end_dt = datetime.fromisoformat(sale_end_iso) if sale_end_iso else None
        if on_sale_dt > ref_now:
            status = "Upcoming presale" if is_presale else ("Upcoming ballot" if is_ballot else "Upcoming public sale")
        elif sale_end_dt and sale_end_dt < ref_now:
            status = "Sale ended"
        else:
            status = "Presale live" if is_presale else ("Ballot open" if is_ballot else "On sale")
    else:
        status = "Listed"

    status_raw = "Sold out" if sold_out else nature_label
    return windows, next_sale_at, status, status_raw


def parse_cityline_events(payload: dict[str, Any], *, ref_now: datetime | None = None) -> list[dict[str, Any]]:
    """Parse raw Cityline utsvEventList.json payload into normalized HK concert items."""
    now = (ref_now or now_hkt()).astimezone(HKT)
    raw_list = payload.get("utsvEventList") or []
    results: list[dict[str, Any]] = []

    for raw in raw_list:
        if not isinstance(raw, dict):
            continue
        cfg = raw.get("config") or {}
        if cfg.get("hideInCityline"):
            continue
        if not _is_hk_event(raw):
            continue
        if not _is_concert_or_live_music(raw):
            continue

        event_dates, date_display = _extract_event_dates(raw)
        # Skip events whose last performing date is clearly in the past
        if event_dates:
            last_dt = datetime.fromisoformat(event_dates[-1])
            if last_dt.date() < now.date():
                continue

        access_end = epoch_to_iso_hkt(raw.get("accessEndTime"), milliseconds=True)
        if not event_dates and access_end and datetime.fromisoformat(access_end) < now:
            continue

        title_tc = str(raw.get("nameTc") or "").strip()
        title_en = str(raw.get("nameEng") or "").strip()
        title = title_tc or title_en
        if not title:
            continue
        if title_en == title:
            title_en = ""

        windows, next_sale_at, sale_status, sale_status_raw = _classify_sale_window(raw, now)
        if sale_status == "Sale ended":
            continue

        url = _normalize_url(cfg.get("targetUrlTc") or raw.get("redirectUrl") or cfg.get("targetUrlEn"))
        if not url:
            continue
        image_url = (cfg.get("imageUrlTc") or cfg.get("imageUrlEn") or "").strip() or None
        venue = _extract_venue(raw)

        cats = cfg.get("categoryList") or []
        cat_label = "Presale" if any(c in ("presales", "priority") for c in cats) else "Concert"

        # Clean up any leading decorative punctuation in artist detection — only set if clearly tagged
        artist: str | None = None
        en_tags = [str(t).strip() for t in (raw.get("enHashTags") or []) if t]
        if en_tags:
            first_tag = en_tags[0]
            if (
                2 <= len(first_tag) <= 40
                and first_tag.lower() not in HK_MARKERS
                and first_tag.lower() not in {"show", "concert", "cultural", "presales", "priority"}
                and not re.search(r"(tour|concert|live|festival|show|演唱會|音樂會|慈善)", first_tag, re.I)
                and first_tag != title
            ):
                artist = first_tag

        results.append(
            {
                "id": f"cityline:{raw['id']}",
                "source": "cityline",
                "source_label": "Cityline",
                "title": title,
                "title_en": title_en or None,
                "artist": artist,
                "venue": venue,
                "event_dates": event_dates,
                "event_date_display": date_display,
                "prices_raw": None,
                "sale_windows": windows,
                "next_sale_at": next_sale_at,
                "sale_status": sale_status,
                "sale_status_raw": sale_status_raw,
                "category": cat_label,
                "url": url,
                "image_url": image_url,
            }
        )

    return results


def fetch_cityline_concerts(*, ref_now: datetime | None = None) -> list[dict[str, Any]]:
    """Fetch and parse live Cityline Hong Kong concerts."""
    raw_text = fetch_text(CITYLINE_EVENTS_URL, accept="application/json,*/*;q=0.8")
    payload = json.loads(raw_text)
    if not isinstance(payload, dict) or "utsvEventList" not in payload:
        raise ValueError("Unexpected Cityline JSON structure: missing utsvEventList")
    return parse_cityline_events(payload, ref_now=ref_now)
