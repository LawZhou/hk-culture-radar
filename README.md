# HK Culture Radar

Personal, zero-cost, mobile-first Hong Kong culture radar PWA combining Japanese anime cinema tracking and concert/ticket tracking.

## Architecture

- **Frontend (`site/`)**: Vanilla HTML, CSS, and JavaScript. No framework, no backend, no analytics, no accounts, and no service worker/offline cache (to avoid stale listings). All timestamps display in `Asia/Hong_Kong`.
- **Personal Preferences**: Watchlist keywords, preferred cinemas, and last-visit timestamps live exclusively in `localStorage` on your phone. Nothing personal is committed to this public repo.
- **Crawlers (`crawlers/`)**: Modular pure-Python crawlers (standard library only, zero third-party packages), run every 6 hours and on manual dispatch via GitHub Actions.
- **State & History (`data/`)**: Small committed JSON state files preserve `first_seen`, last-good fallback data per source, HKMovie classification cache, and daily Hong Kong calendar-day showtime snapshots (pruned after 180 days).

## Sources & Feasibility Findings

All candidate sources were tested live both locally and from a GitHub Actions runner (`ubuntu-latest`):

| Source | Category | Status | Notes |
| --- | --- | --- | --- |
| **Cityline** | Concerts | Active | Public CloudFront JSON (`www.cityline.com/data/utsvEventList.json`). Provides exact presale/public-sale timestamps (`onSaleTime`), performing dates, sold-out flags, and poster URLs. Does not crawl `shows.cityline.com` HTML (`robots.txt` disallows `/`). |
| **URBTIX** | Concerts | Active | Official Hong Kong Government Open Data XML (`data.gov.hk` / LCSD `URBTIX_eventBatch_YYYYMMDD.xml`). Direct `www.urbtix.hk` is behind TencentEdgeOne JS challenges and is not scraped. |
| **HKMovie** | Anime | Active | Public SSR HTML (`hkmovie6.com/showing` and `/movie/<uuid>`), respecting `robots.txt` (never touches disallowed `/m6-api/` or `/movie/*/*/`). Classifies Japanese anime from structured source fields (`genre`, `language`, `distributor`) and places uncertain animation in **Possible anime**. |
| **Ticketflap** | Concerts | Skipped | Blocked by Reblaze anti-bot JS challenge (HTTP 247) on public pages and sitemap. |
| **HK Ticketing** | Concerts | Skipped | Protected by Alibaba AWSC/Baxia anti-bot SPA with no accessible public JSON listing. |
| **KKTIX** | Concerts | Skipped | Cloudflare returns HTTP 403 from GitHub Actions runner IPs on `events.atom` and HTML pages. |

## Manual Anime Classification Overrides

Edit `config/overrides.json` using HKMovie film UUIDs (from `https://hkmovie6.com/movie/<uuid>`):

```json
{
  "allow": ["<uuid-to-force-include>"],
  "deny": ["<uuid-to-exclude>"]
}
```

## Local Development & Tests

```bash
python3 -m unittest discover -s tests -v
python3 -m crawlers.run_all
python3 -m http.server 8000 --directory site
```
