"""URBTIX Hong Kong concert & live-music crawler.

Uses the official Hong Kong Government Open Data (data.gov.hk / LCSD) daily XML feed:
`https://fs-open-1304240968.cos.ap-hongkong.myqcloud.com/prod/gprd/URBTIX_eventBatch_YYYYMMDD.xml`
Does NOT scrape www.urbtix.hk directly (which is behind TencentEdgeOne JS anti-bot challenges).
"""

from __future__ import annotations

import re
import urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from typing import Any

from crawlers.common import HKT, fetch_text, now_hkt

URBTIX_XML_TEMPLATE = (
    "https://fs-open-1304240968.cos.ap-hongkong.myqcloud.com/prod/gprd/URBTIX_eventBatch_{ymd}.xml"
)

ALLOWED_MAIN_CATEGORIES = {"Pop Concerts", "Music"}
_EVENT_ID_RE = re.compile(r"/event-detail/(\d+)")


def _parse_perf_datetime(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(s, fmt).replace(tzinfo=HKT)
            return dt.isoformat()
        except ValueError:
            continue
    return None


def _parse_yyyymmdd(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return None


def _extract_stable_id(url: str | None, event_code: str | None) -> str | None:
    if url:
        m = _EVENT_ID_RE.search(url)
        if m:
            return f"urbtix:{m.group(1)}"
    if event_code:
        return f"urbtix:{event_code.strip()}"
    return None


def parse_urbtix_xml(xml_text: str, *, ref_now: datetime | None = None) -> list[dict[str, Any]]:
    """Parse URBTIX official open-data XML into normalized HK concert/music items."""
    now = (ref_now or now_hkt()).astimezone(HKT)
    today_str = now.strftime("%Y-%m-%d")

    root = ET.fromstring(xml_text)
    events = root.findall(".//EVENT")
    results: list[dict[str, Any]] = []

    for ev in events:
        main_cat_eg = (ev.findtext("CATEGORY/MAIN_CAT/EG") or "").strip()
        sub_cat_eg = (ev.findtext("CATEGORY/SUB_CAT/EG") or "").strip()
        if main_cat_eg not in ALLOWED_MAIN_CATEGORIES:
            continue

        city_eg = (ev.findtext("LOCATION/CITY_EG") or "").strip()
        city_tc = (ev.findtext("LOCATION/CITY_TC") or "").strip()
        if city_eg and "hong kong" not in city_eg.lower() and "香港" not in city_tc:
            continue

        ed_date = _parse_yyyymmdd(ev.findtext("ED_DATE"))
        st_date = _parse_yyyymmdd(ev.findtext("ST_DATE"))
        if ed_date and ed_date < today_str:
            continue

        url = (ev.findtext("REFERENCE_LINK") or "").strip()
        event_code = (ev.findtext("EVENT_CODE") or "").strip()
        stable_id = _extract_stable_id(url, event_code)
        if not stable_id or not url:
            continue

        title_tc = (ev.findtext("EVENT_TC") or "").strip()
        title_eg = (ev.findtext("EVENT_EG") or "").strip()
        title = title_tc or title_eg
        if not title:
            continue
        if title_eg == title:
            title_eg = ""

        venue_tc = (ev.findtext("LOCATION/VENUE_TC") or "").strip()
        venue_eg = (ev.findtext("LOCATION/VENUE_EG") or "").strip()
        venue = venue_tc if venue_tc and venue_tc != "-" else (venue_eg if venue_eg and venue_eg != "-" else None)

        perf_dates: list[str] = []
        for perf in ev.findall("PERFORMANCES/PERFORMANCE"):
            iso = _parse_perf_datetime(perf.findtext("PERFORMANCE_DATETIME"))
            if iso and iso[:10] >= today_str:
                perf_dates.append(iso)
        perf_dates = sorted(set(perf_dates))

        if not perf_dates and st_date and ed_date and ed_date >= today_str:
            perf_dates = [f"{max(st_date, today_str)}T00:00:00+08:00"]

        if perf_dates:
            first_d = perf_dates[0][:10]
            last_d = perf_dates[-1][:10]
            date_display = first_d if first_d == last_d else f"{first_d} – {last_d}"
        elif st_date and ed_date:
            date_display = st_date if st_date == ed_date else f"{st_date} – {ed_date}"
        else:
            date_display = None

        category = "Pop Concert" if main_cat_eg == "Pop Concerts" else (sub_cat_eg or "Music")

        results.append(
            {
                "id": stable_id,
                "source": "urbtix",
                "source_label": "URBTIX",
                "title": title,
                "title_en": title_eg or None,
                "artist": None,
                "venue": venue,
                "event_dates": perf_dates,
                "event_date_display": date_display,
                "prices_raw": None,
                "sale_windows": {
                    "public_sale_at": None,
                    "public_sale_raw": None,
                    "presale_at": None,
                    "presale_raw": None,
                    "ballot_at": None,
                    "ballot_raw": None,
                    "sale_end_at": None,
                },
                "next_sale_at": None,
                "sale_status": "On sale",
                "sale_status_raw": "On sale (URBTIX open data)",
                "category": category,
                "url": url,
                "image_url": None,
            }
        )

    return results


def fetch_urbtix_concerts(*, ref_now: datetime | None = None) -> tuple[list[dict[str, Any]], str]:
    """Fetch the latest available URBTIX daily open-data XML batch (trying today..2 days back)."""
    now = (ref_now or now_hkt()).astimezone(HKT)
    last_err: Exception | None = None
    for delta in range(0, 3):
        ymd = (now - timedelta(days=delta)).strftime("%Y%m%d")
        url = URBTIX_XML_TEMPLATE.format(ymd=ymd)
        try:
            xml_text = fetch_text(url, accept="application/xml,text/xml;q=0.9,*/*;q=0.8")
            if "<BATCH>" not in xml_text:
                raise ValueError(f"URBTIX XML for {ymd} missing <BATCH> root")
            return parse_urbtix_xml(xml_text, ref_now=now), ymd
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code in (403, 404):
                continue
            raise
        except Exception as exc:  # noqa: BLE001
            last_err = exc
    raise RuntimeError(f"Could not fetch URBTIX open-data XML for recent dates: {last_err}")
