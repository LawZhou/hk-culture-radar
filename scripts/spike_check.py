#!/usr/bin/env python3
"""Source feasibility spike script to test public endpoints from GitHub Actions."""

import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

UA = "HKCultureRadar/0.1 (+https://github.com/LawZhou/hk-culture-radar)"
HKT = timezone(timedelta(hours=8))


def fetch(url: str, max_bytes: int = 1_500_000):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept-Language": "zh-HK,zh;q=0.9,en;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read(max_bytes).decode("utf-8", errors="replace")
            return resp.status, dict(resp.headers), data
    except urllib.error.HTTPError as e:
        body = e.read(1000).decode("utf-8", errors="replace")
        return e.code, dict(e.headers), body
    except Exception as e:
        return -1, {}, f"{type(e).__name__}: {e}"


def main():
    today_hkt = datetime.now(HKT)
    results = {}

    # 1. Ticketflap
    st, h, b = fetch("https://www.ticketflap.com/events", 4000)
    results["ticketflap"] = {
        "status": st,
        "blocked_reason": "Reblaze anti-bot JS challenge (HTTP 247)" if st == 247 or "rbzns" in b else None,
        "len": len(b),
    }

    # 2. Cityline public static JSON
    st, h, b = fetch("https://www.cityline.com/data/utsvEventList.json", 3_000_000)
    cl_count = None
    if st == 200:
        try:
            cl_count = len(json.loads(b).get("utsvEventList", []))
        except Exception as e:
            cl_count = f"parse_err: {e}"
    results["cityline"] = {"status": st, "event_count": cl_count, "len": len(b)}

    # 3. URBTIX direct vs official data.gov.hk XML
    st_dir, _, b_dir = fetch("https://www.urbtix.hk/", 4000)
    urbtix_xml = None
    for delta in (0, 1):
        d = (today_hkt - timedelta(days=delta)).strftime("%Y%m%d")
        u = f"https://fs-open-1304240968.cos.ap-hongkong.myqcloud.com/prod/gprd/URBTIX_eventBatch_{d}.xml"
        st_x, _, bx = fetch(u, 2_000_000)
        if st_x == 200 and "<BATCH>" in bx:
            root = ET.fromstring(bx)
            urbtix_xml = {"date": d, "status": st_x, "events": len(root.findall(".//EVENT"))}
            break
    results["urbtix"] = {
        "direct_status": st_dir,
        "direct_blocked": "TencentEdgeOne JS challenge" if st_dir == 202 or "_rspj" in b_dir else None,
        "open_data_xml": urbtix_xml,
    }

    # 4. HK Ticketing
    st, h, b = fetch("https://premier.hkticketing.com/", 4000)
    results["hkticketing"] = {
        "status": st,
        "has_baxia_antibot": "baxiaCommon.js" in b or "awsc.js" in b,
        "len": len(b),
    }

    # 5. KKTIX Atom + detail page
    q = urllib.parse.quote("香港")
    st_a, _, ba = fetch(f"https://kktix.com/events.atom?category_id=4&search={q}", 300_000)
    links = re.findall(r'<link[^>]+href="(https://[^"]+\.kktix\.cc/events/[^"]+)"', ba)
    detail_info = None
    if links:
        st_d, _, bd = fetch(links[0], 200_000)
        detail_info = {
            "url": links[0],
            "status": st_d,
            "has_jsonld": "application/ld+json" in bd,
            "has_cf": "Just a moment" in bd,
        }
    results["kktix"] = {
        "atom_status": st_a,
        "atom_event_links": len(links),
        "detail_sample": detail_info,
    }

    # 6. HKMovie SSR pages
    st_sh, _, bsh = fetch("https://hkmovie6.com/showing", 800_000)
    movie_ids = sorted(set(re.findall(r'/movie/([0-9a-f-]{36})', bsh)))
    mv_info = None
    if movie_ids:
        st_m, _, bm = fetch(f"https://hkmovie6.com/movie/{movie_ids[0]}", 800_000)
        mv_info = {
            "url": f"https://hkmovie6.com/movie/{movie_ids[0]}",
            "status": st_m,
            "has_nuxt": "window.__NUXT__=" in bm,
            "has_jsonld": "application/ld+json" in bm,
            "has_screening": "ScreeningEvent" in bm,
        }
    results["hkmovie"] = {
        "showing_status": st_sh,
        "showing_has_nuxt": "window.__NUXT__=" in bsh,
        "unique_movie_uuids": len(movie_ids),
        "movie_detail_sample": mv_info,
    }

    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
