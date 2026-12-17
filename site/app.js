/* HK Culture Radar — Vanilla JS mobile-first PWA (no framework, no service worker) */
(() => {
  "use strict";

  const STORAGE_KEYS = {
    watchlist: "hkcr_watchlist_v1",
    cinemas: "hkcr_preferred_cinemas_v1",
    lastVisit: "hkcr_last_visit_at_v1",
  };

  const HK_TZ = "Asia/Hong_Kong";

  const state = {
    data: null,
    activeTab: "new",
    search: "",
    previousVisitAt: null,
    isFirstVisit: false,
    watchlist: loadArray(STORAGE_KEYS.watchlist),
    preferredCinemas: loadArray(STORAGE_KEYS.cinemas),
    filters: {
      newKind: "all", // all | anime | concerts | watchlist
      animeMode: "all", // all | watchlist | special
      concertSale: "all", // all | soon | now | watchlist
      concertSource: "all", // all | cityline | urbtix
    },
  };

  const els = {
    updatedMeta: document.getElementById("updated-meta"),
    sourceDot: document.getElementById("source-dot"),
    staleBanner: document.getElementById("stale-banner"),
    prefsBadge: document.getElementById("prefs-badge"),
    searchInput: document.getElementById("search-input"),
    searchClear: document.getElementById("search-clear"),
    loadingState: document.getElementById("loading-state"),
    tabNew: document.getElementById("tab-new"),
    tabAnime: document.getElementById("tab-anime"),
    tabConcerts: document.getElementById("tab-concerts"),
    newFilters: document.getElementById("new-filters"),
    newVisitNote: document.getElementById("new-visit-note"),
    newContent: document.getElementById("new-content"),
    animeFilters: document.getElementById("anime-filters"),
    animeContent: document.getElementById("anime-content"),
    concertFilters: document.getElementById("concert-filters"),
    concertsContent: document.getElementById("concerts-content"),
    badgeNew: document.getElementById("badge-new"),
    badgeAnime: document.getElementById("badge-anime"),
    badgeConcerts: document.getElementById("badge-concerts"),
    sheetBackdrop: document.getElementById("sheet-backdrop"),
    prefsSheet: document.getElementById("prefs-sheet"),
    sourcesSheet: document.getElementById("sources-sheet"),
    sourcesList: document.getElementById("sources-list"),
    watchlistForm: document.getElementById("watchlist-form"),
    watchlistInput: document.getElementById("watchlist-input"),
    watchlistChips: document.getElementById("watchlist-chips"),
    cinemaForm: document.getElementById("cinema-form"),
    cinemaInput: document.getElementById("cinema-input"),
    cinemaChips: document.getElementById("cinema-chips"),
    cinemaSuggestions: document.getElementById("cinema-suggestions"),
    lastVisitDebug: document.getElementById("last-visit-debug"),
    btnResetVisit: document.getElementById("btn-reset-visit"),
  };

  function loadArray(key) {
    try {
      const raw = localStorage.getItem(key);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed.filter((x) => typeof x === "string" && x.trim()) : [];
    } catch {
      return [];
    }
  }

  function saveArray(key, arr) {
    try {
      localStorage.setItem(key, JSON.stringify(arr));
    } catch {
      // Ignore storage quota errors
    }
  }

  function escHtml(str) {
    if (str === null || str === undefined) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function safeUrl(url) {
    if (typeof url !== "string") return null;
    const trimmed = url.trim();
    if (trimmed.startsWith("https://") || trimmed.startsWith("http://")) {
      return trimmed;
    }
    return null;
  }

  function formatHktDateTime(iso) {
    if (!iso) return null;
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return new Intl.DateTimeFormat("en-GB", {
      timeZone: HK_TZ,
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).format(d) + " HKT";
  }

  function formatHktDate(ymd) {
    if (!ymd) return "";
    const parts = ymd.split("-");
    if (parts.length !== 3) return ymd;
    const d = new Date(`${ymd}T12:00:00+08:00`);
    if (Number.isNaN(d.getTime())) return ymd;
    return new Intl.DateTimeFormat("en-GB", {
      timeZone: HK_TZ,
      weekday: "short",
      month: "short",
      day: "numeric",
    }).format(d);
  }

  function formatShortMonthDay(ymd) {
    if (!ymd || ymd.length < 10) return ymd || "";
    return `${ymd.slice(8, 10)}/${ymd.slice(5, 7)}`;
  }

  function matchWatchlist(haystack) {
    if (!state.watchlist.length) return [];
    const lower = haystack.toLowerCase();
    return state.watchlist.filter((kw) => lower.includes(kw.toLowerCase()));
  }

  function animeHaystack(film) {
    const cinemas = (film.showtimes || []).map((s) => s.cinema || "").join(" ");
    return [
      film.title_zh,
      film.title_en,
      film.distributor,
      (film.special_flags || []).join(" "),
      cinemas,
    ]
      .filter(Boolean)
      .join(" ");
  }

  function concertHaystack(c) {
    return [c.title, c.title_en, c.artist, c.venue, c.source_label, c.category]
      .filter(Boolean)
      .join(" ");
  }

  function matchesSearch(haystack) {
    const q = state.search.trim().toLowerCase();
    if (!q) return true;
    return haystack.toLowerCase().includes(q);
  }

  function isNewSinceLastVisit(item) {
    if (!item.first_seen) return false;
    const fs = Date.parse(item.first_seen);
    if (Number.isNaN(fs)) return false;
    if (state.previousVisitAt) {
      return fs > Date.parse(state.previousVisitAt);
    }
    // First-ever visit: show items first seen in the last 48 hours
    return fs >= Date.now() - 48 * 3600 * 1000;
  }

  function isPreferredCinema(cinemaName) {
    if (!state.preferredCinemas.length || !cinemaName) return false;
    const lower = cinemaName.toLowerCase();
    return state.preferredCinemas.some((pref) => lower.includes(pref.toLowerCase()));
  }

  function isConcertUpcomingSale(c) {
    const status = (c.sale_status || "").toLowerCase();
    if (status.startsWith("upcoming")) return true;
    if (c.next_sale_at) {
      const ts = Date.parse(c.next_sale_at);
      if (!Number.isNaN(ts) && ts > Date.now()) return true;
    }
    return false;
  }

  function isConcertOnSaleNow(c) {
    const status = (c.sale_status || "").toLowerCase();
    return status === "on sale" || status === "presale live" || status === "ballot open";
  }

  function sortConcerts(list) {
    const nowMs = Date.now();
    return [...list].sort((a, b) => {
      const rank = (c) => {
        const status = (c.sale_status || "").toLowerCase();
        if (status === "sold out") return 3;
        const saleMs = c.next_sale_at ? Date.parse(c.next_sale_at) : NaN;
        if (!Number.isNaN(saleMs) && saleMs > nowMs) return 0; // Upcoming sale first!
        if (!Number.isNaN(saleMs)) return 1;
        return 2;
      };
      const ra = rank(a);
      const rb = rank(b);
      if (ra !== rb) return ra - rb;

      const sa = a.next_sale_at || "9999";
      const sb = b.next_sale_at || "9999";
      if (ra === 0 && sa !== sb) return sa.localeCompare(sb);

      const ea = (a.event_dates && a.event_dates[0]) || "9999";
      const eb = (b.event_dates && b.event_dates[0]) || "9999";
      if (ea !== eb) return ea.localeCompare(eb);
      if (sa !== sb) return sa.localeCompare(sb);
      return (a.title || "").localeCompare(b.title || "");
    });
  }

  function renderConcertCard(c) {
    const hay = concertHaystack(c);
    const hits = matchWatchlist(hay);
    const isNew = isNewSinceLastVisit(c);
    const imgUrl = safeUrl(c.image_url);
    const linkUrl = safeUrl(c.url) || "#";
    const sw = c.sale_windows || {};

    const pills = [];
    if (isNew) pills.push(`<span class="pill pill-new">NEW</span>`);
    pills.push(`<span class="pill pill-source">${escHtml(c.source_label || c.source)}</span>`);
    if (c.category) pills.push(`<span class="pill">${escHtml(c.category)}</span>`);

    const statusLower = (c.sale_status || "").toLowerCase();
    if (statusLower === "sold out") {
      pills.push(`<span class="pill pill-soldout">Sold out</span>`);
    } else if (isConcertUpcomingSale(c)) {
      pills.push(`<span class="pill pill-sale-soon">${escHtml(c.sale_status)}</span>`);
    } else if (isConcertOnSaleNow(c)) {
      pills.push(`<span class="pill pill-sale-live">${escHtml(c.sale_status)}</span>`);
    } else if (c.sale_status) {
      pills.push(`<span class="pill">${escHtml(c.sale_status)}</span>`);
    }

    if (hits.length) {
      pills.push(`<span class="pill pill-watch">★ ${escHtml(hits[0])}</span>`);
    }

    // Sale date facts (more prominent than event date)
    const saleLines = [];
    if (sw.public_sale_at || sw.public_sale_raw) {
      const txt = sw.public_sale_at ? formatHktDateTime(sw.public_sale_at) : sw.public_sale_raw;
      saleLines.push(`<div class="fact-highlight">Public sale: ${escHtml(txt)}</div>`);
    }
    if (sw.presale_at || sw.presale_raw) {
      const label = sw.presale_raw || "Presale";
      const txt = sw.presale_at ? `${formatHktDateTime(sw.presale_at)} (${label})` : label;
      saleLines.push(`<div class="fact-highlight">Presale: ${escHtml(txt)}</div>`);
    }
    if (sw.ballot_at || sw.ballot_raw) {
      const label = sw.ballot_raw || "Ballot";
      const txt = sw.ballot_at ? `${formatHktDateTime(sw.ballot_at)} (${label})` : label;
      saleLines.push(`<div class="fact-highlight">Ballot: ${escHtml(txt)}</div>`);
    }
    if (!saleLines.length && c.sale_status_raw) {
      saleLines.push(`<div class="fact-muted">Sale: ${escHtml(c.sale_status_raw)}</div>`);
    }

    const facts = [...saleLines];
    if (c.event_date_display) {
      facts.push(`<div>Show: ${escHtml(c.event_date_display)}</div>`);
    }
    if (c.venue) {
      facts.push(`<div class="fact-muted">Venue: ${escHtml(c.venue)}</div>`);
    }
    if (c.prices_raw) {
      facts.push(`<div class="fact-muted">Price: ${escHtml(c.prices_raw)}</div>`);
    }

    const ctaClass = isConcertUpcomingSale(c) ? "card-action primary-hot" : "card-action";
    const ctaText = `Open on ${c.source_label || "Source"} ↗`;

    return `
      <article class="card ${hits.length ? "watchlist-hit" : ""}">
        <div class="card-top">
          ${imgUrl ? `<img class="poster-concert" src="${escHtml(imgUrl)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : ""}
          <div class="card-body">
            <div class="badge-row">${pills.join("")}</div>
            <h3 class="card-title">${escHtml(c.title)}</h3>
            ${c.title_en ? `<p class="card-subtitle">${escHtml(c.title_en)}</p>` : ""}
            <div class="meta-facts">${facts.join("")}</div>
          </div>
        </div>
        <a class="${ctaClass}" href="${escHtml(linkUrl)}" target="_blank" rel="noopener noreferrer">${escHtml(ctaText)}</a>
      </article>
    `;
  }

  function renderShowtimesBlock(film) {
    const scheduled = film.scheduled_dates || [];
    const observedSet = new Set(film.observed_showtime_dates || []);
    const entries = film.showtimes || [];

    if (!entries.length && !scheduled.length) {
      return "";
    }

    // Group shows by date -> cinema, with preferred cinemas first
    const byDate = new Map();
    for (const cEntry of entries) {
      for (const s of cEntry.shows || []) {
        const d = s.date;
        if (!byDate.has(d)) byDate.set(d, []);
        let cinGroup = byDate.get(d).find(
          (g) => g.cinema === cEntry.cinema && g.versionsKey === (cEntry.versions || []).join("|")
        );
        if (!cinGroup) {
          cinGroup = {
            cinema: cEntry.cinema,
            versions: cEntry.versions || [],
            versionsKey: (cEntry.versions || []).join("|"),
            preferred: isPreferredCinema(cEntry.cinema),
            shows: [],
          };
          byDate.get(d).push(cinGroup);
        }
        cinGroup.shows.push(s);
      }
    }

    const sortedDates = [...byDate.keys()].sort();
    const datePillsHtml = scheduled.length
      ? `<div class="date-pills">${scheduled
          .map(
            (d) =>
              `<span class="date-pill ${observedSet.has(d) ? "has-times" : ""}">${escHtml(
                formatShortMonthDay(d)
              )}</span>`
          )
          .join("")}</div>`
      : "";

    let groupsHtml = "";
    for (const d of sortedDates) {
      const cinList = byDate.get(d);
      cinList.sort((a, b) => {
        if (a.preferred !== b.preferred) return a.preferred ? -1 : 1;
        return a.cinema.localeCompare(b.cinema, "zh-HK");
      });
      const cinRows = cinList
        .map((cg) => {
          const verHtml = cg.versions.length
            ? `<span class="cinema-version">${escHtml(cg.versions.join(" · "))}</span>`
            : "";
          const timeChips = cg.shows
            .map((s) => {
              const tUrl = safeUrl(s.ticket_url) || safeUrl(film.url) || "#";
              const priceTxt = s.price_hkd ? `<small>$${s.price_hkd}</small>` : "";
              return `<a class="time-chip" href="${escHtml(tUrl)}" target="_blank" rel="noopener noreferrer">${escHtml(
                s.time
              )}${priceTxt}</a>`;
            })
            .join("");
          return `
            <div class="cinema-row">
              <div class="cinema-name">
                ${cg.preferred ? `<span class="cinema-pref-star" title="Preferred cinema">★</span>` : ""}
                <span>${escHtml(cg.cinema)}</span>
                ${verHtml}
              </div>
              <div class="time-chips">${timeChips}</div>
            </div>
          `;
        })
        .join("");

      groupsHtml += `
        <div class="date-group">
          <p class="date-group-title">${escHtml(formatHktDate(d))}</p>
          ${cinRows}
        </div>
      `;
    }

    const summaryCount = film.hk_cinema_count
      ? `Showtimes · ${film.hk_cinema_count} HK cinema${film.hk_cinema_count === 1 ? "" : "s"} (${scheduled.length} scheduled date${scheduled.length === 1 ? "" : "s"})`
      : `Scheduled dates (${scheduled.length})`;

    return `
      <details class="showtimes-box">
        <summary>
          <span>${escHtml(summaryCount)}</span>
          <span>▾</span>
        </summary>
        ${datePillsHtml}
        ${groupsHtml || `<p class="fact-muted">Upcoming dates listed above; check HKMovie for full schedule.</p>`}
      </details>
    `;
  }

  function renderAnimeCard(film) {
    const hay = animeHaystack(film);
    const hits = matchWatchlist(hay);
    const isNew = isNewSinceLastVisit(film);
    const posterUrl = safeUrl(film.poster_url);
    const linkUrl = safeUrl(film.url) || "#";
    const thinning = film.thinning || {};

    const pills = [];
    if (isNew) pills.push(`<span class="pill pill-new">NEW</span>`);
    if (film.status === "opening_soon") {
      pills.push(`<span class="pill pill-source">Opening soon</span>`);
    }
    if (thinning.is_thinning) {
      pills.push(`<span class="pill pill-thinning">Showtimes thinning</span>`);
    }
    if (film.classification === "possible_anime") {
      pills.push(`<span class="pill">Possible anime</span>`);
    }
    for (const fl of film.special_flags || []) {
      pills.push(`<span class="pill pill-special">${escHtml(fl)}</span>`);
    }
    if (hits.length) {
      pills.push(`<span class="pill pill-watch">★ ${escHtml(hits[0])}</span>`);
    }

    const metaBits = [];
    if (film.release_date) metaBits.push(`HK release: ${film.release_date}`);
    if (film.runtime_min) metaBits.push(`${film.runtime_min} min`);
    if (film.rating) metaBits.push(`Cat ${film.rating}`);

    const facts = [];
    if (metaBits.length) facts.push(`<div>${escHtml(metaBits.join(" · "))}</div>`);
    if (film.short_note) facts.push(`<div class="fact-muted">${escHtml(film.short_note)}</div>`);
    if (film.distributor) facts.push(`<div class="fact-muted">Distributor: ${escHtml(film.distributor)}</div>`);
    if (film.classification === "possible_anime" && film.classification_reason) {
      facts.push(`<div class="fact-muted">Basis: ${escHtml(film.classification_reason)}</div>`);
    }

    const evidenceHtml =
      thinning.evidence && film.status !== "opening_soon"
        ? `<div class="evidence-line">${escHtml(thinning.evidence)}${
            film.last_scheduled_date ? ` · Scheduled thru ${escHtml(film.last_scheduled_date)}` : ""
          }</div>`
        : "";

    return `
      <article class="card ${hits.length ? "watchlist-hit" : ""}">
        <div class="card-top">
          ${posterUrl ? `<img class="poster" src="${escHtml(posterUrl)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : ""}
          <div class="card-body">
            <div class="badge-row">${pills.join("")}</div>
            <h3 class="card-title">${escHtml(film.title_zh || film.title_en)}</h3>
            ${film.title_en && film.title_zh ? `<p class="card-subtitle">${escHtml(film.title_en)}</p>` : ""}
            <div class="meta-facts">${facts.join("")}</div>
          </div>
        </div>
        ${evidenceHtml}
        ${renderShowtimesBlock(film)}
        <a class="card-action" href="${escHtml(linkUrl)}" target="_blank" rel="noopener noreferrer">View on HKMovie ↗</a>
      </article>
    `;
  }

  function renderSection(title, cardsHtml, count) {
    if (!cardsHtml.length) return "";
    return `
      <div class="section-header">
        <h2>${escHtml(title)}</h2>
        <span class="section-count">${count}</span>
      </div>
      <div class="card-list">${cardsHtml.join("")}</div>
    `;
  }

  function renderNewTab() {
    const animeAll = (state.data.anime || []).filter((f) => isNewSinceLastVisit(f) && matchesSearch(animeHaystack(f)));
    const concertsAll = sortConcerts(
      (state.data.concerts || []).filter((c) => isNewSinceLastVisit(c) && matchesSearch(concertHaystack(c)))
    );

    const filterBtns = [
      { id: "all", label: `All (${animeAll.length + concertsAll.length})` },
      { id: "anime", label: `Anime (${animeAll.length})` },
      { id: "concerts", label: `Concerts (${concertsAll.length})` },
      { id: "watchlist", label: "Watchlist" },
    ];
    els.newFilters.innerHTML = filterBtns
      .map(
        (b) =>
          `<button class="filter-chip ${state.filters.newKind === b.id ? "active" : ""}" data-new-filter="${b.id}" type="button">${escHtml(
            b.label
          )}</button>`
      )
      .join("");

    els.newVisitNote.textContent = state.previousVisitAt
      ? `Showing listings first seen since your last visit (${formatHktDateTime(state.previousVisitAt)}).`
      : "First visit on this device — showing listings first seen in the last 48 hours. Future visits will track from now.";

    let animeFiltered = animeAll;
    let concertsFiltered = concertsAll;
    if (state.filters.newKind === "anime") concertsFiltered = [];
    if (state.filters.newKind === "concerts") animeFiltered = [];
    if (state.filters.newKind === "watchlist") {
      animeFiltered = animeFiltered.filter((f) => matchWatchlist(animeHaystack(f)).length > 0);
      concertsFiltered = concertsFiltered.filter((c) => matchWatchlist(concertHaystack(c)).length > 0);
    }

    const html =
      renderSection("New Concerts", concertsFiltered.map(renderConcertCard), concertsFiltered.length) +
      renderSection("New Anime", animeFiltered.map(renderAnimeCard), animeFiltered.length);

    els.newContent.innerHTML =
      html ||
      `<div class="empty-state">No new listings match your current filters since your last visit.</div>`;

    const totalNewUnfiltered =
      (state.data.anime || []).filter(isNewSinceLastVisit).length +
      (state.data.concerts || []).filter(isNewSinceLastVisit).length;
    els.badgeNew.textContent = String(totalNewUnfiltered);
    els.badgeNew.classList.toggle("hidden", totalNewUnfiltered === 0);
  }

  function renderAnimeTab() {
    const allFilms = state.data.anime || [];
    const btns = [
      { id: "all", label: "All" },
      { id: "watchlist", label: "Watchlist" },
      { id: "special", label: "Special / Bonus" },
    ];
    els.animeFilters.innerHTML = btns
      .map(
        (b) =>
          `<button class="filter-chip ${state.filters.animeMode === b.id ? "active" : ""}" data-anime-filter="${b.id}" type="button">${escHtml(
            b.label
          )}</button>`
      )
      .join("");

    const filtered = allFilms.filter((f) => {
      const hay = animeHaystack(f);
      if (!matchesSearch(hay)) return false;
      if (state.filters.animeMode === "watchlist" && !matchWatchlist(hay).length) return false;
      if (state.filters.animeMode === "special" && !(f.special_flags && f.special_flags.length)) return false;
      return true;
    });

    const openingSoon = filtered.filter((f) => f.classification === "anime" && f.status === "opening_soon");
    const thinning = filtered.filter(
      (f) => f.classification === "anime" && f.status !== "opening_soon" && f.thinning && f.thinning.is_thinning
    );
    const nowShowing = filtered.filter(
      (f) => f.classification === "anime" && f.status !== "opening_soon" && !(f.thinning && f.thinning.is_thinning)
    );
    const possible = filtered.filter((f) => f.classification === "possible_anime");

    const html =
      renderSection("Opening soon", openingSoon.map(renderAnimeCard), openingSoon.length) +
      renderSection("Now showing", nowShowing.map(renderAnimeCard), nowShowing.length) +
      renderSection("Showtimes thinning", thinning.map(renderAnimeCard), thinning.length) +
      renderSection("Possible anime", possible.map(renderAnimeCard), possible.length);

    els.animeContent.innerHTML = html || `<div class="empty-state">No anime listings match your filters.</div>`;
    els.badgeAnime.textContent = String(allFilms.length);
    els.badgeAnime.classList.toggle("hidden", allFilms.length === 0);
  }

  function renderConcertsTab() {
    const allConcerts = state.data.concerts || [];
    const sources = [...new Set(allConcerts.map((c) => c.source))].sort();

    const saleButtons = [
      { id: "all", label: "All" },
      { id: "soon", label: "On sale soon" },
      { id: "now", label: "On sale now" },
      { id: "watchlist", label: "Watchlist" },
    ];
    const sourceButtons = sources.map((src) => {
      const sample = allConcerts.find((c) => c.source === src);
      return { id: src, label: (sample && sample.source_label) || src };
    });

    els.concertFilters.innerHTML = [
      ...saleButtons.map(
        (b) =>
          `<button class="filter-chip ${state.filters.concertSale === b.id ? "active" : ""}" data-concert-sale="${b.id}" type="button">${escHtml(
            b.label
          )}</button>`
      ),
      ...sourceButtons.map(
        (b) =>
          `<button class="filter-chip ${state.filters.concertSource === b.id ? "active" : ""}" data-concert-source="${b.id}" type="button">${escHtml(
            b.label
          )}</button>`
      ),
    ].join("");

    const filtered = sortConcerts(
      allConcerts.filter((c) => {
        const hay = concertHaystack(c);
        if (!matchesSearch(hay)) return false;
        if (state.filters.concertSource !== "all" && c.source !== state.filters.concertSource) return false;
        if (state.filters.concertSale === "soon" && !isConcertUpcomingSale(c)) return false;
        if (state.filters.concertSale === "now" && !isConcertOnSaleNow(c)) return false;
        if (state.filters.concertSale === "watchlist" && !matchWatchlist(hay).length) return false;
        return true;
      })
    );

    const html = filtered.length
      ? `<div class="card-list">${filtered.map(renderConcertCard).join("")}</div>`
      : `<div class="empty-state">No Hong Kong concerts match your filters.</div>`;

    els.concertsContent.innerHTML = html;
    els.badgeConcerts.textContent = String(allConcerts.length);
    els.badgeConcerts.classList.toggle("hidden", allConcerts.length === 0);
  }

  function renderHeaderAndSources() {
    const meta = state.data.meta || {};
    const sources = state.data.sources || [];
    const skipped = state.data.skipped_sources || [];

    els.updatedMeta.textContent = meta.updated_at
      ? `Updated ${formatHktDateTime(meta.updated_at)}`
      : "Update time unavailable";

    const failed = sources.filter((s) => s.status !== "ok");
    if (failed.length) {
      els.sourceDot.className = "status-dot warn";
      els.staleBanner.textContent = failed
        .map((s) => `${s.label}: ${s.status === "stale" ? "showing last-good data" : "unavailable"}`)
        .join(" · ");
      els.staleBanner.classList.remove("hidden");
    } else {
      els.sourceDot.className = "status-dot ok";
      els.staleBanner.classList.add("hidden");
    }

    const activeHtml = sources
      .map(
        (s) => `
        <div class="source-item">
          <div class="source-item-head">
            <span>${escHtml(s.label)} (${escHtml(s.kind)})</span>
            <span class="pill ${s.status === "ok" ? "pill-sale-live" : "pill-special"}">${escHtml(s.status)} · ${s.count}</span>
          </div>
          <div class="fact-muted">Last good: ${escHtml(s.last_success_at ? formatHktDateTime(s.last_success_at) : "Never")}</div>
          ${s.error ? `<div class="fact-muted">${escHtml(s.error)}</div>` : ""}
        </div>`
      )
      .join("");

    const skippedHtml = skipped
      .map(
        (s) => `
        <div class="source-item">
          <div class="source-item-head">
            <span>${escHtml(s.label)} (${escHtml(s.kind)})</span>
            <span class="pill">skipped</span>
          </div>
          <div class="fact-muted">${escHtml(s.reason)}</div>
        </div>`
      )
      .join("");

    els.sourcesList.innerHTML = activeHtml + skippedHtml;
  }

  function renderPrefsUI() {
    const totalPrefs = state.watchlist.length + state.preferredCinemas.length;
    els.prefsBadge.textContent = String(totalPrefs);
    els.prefsBadge.classList.toggle("hidden", totalPrefs === 0);

    els.watchlistChips.innerHTML = state.watchlist.length
      ? state.watchlist
          .map(
            (kw, idx) =>
              `<button class="removable-chip" data-remove-watch="${idx}" type="button">${escHtml(kw)} <span>×</span></button>`
          )
          .join("")
      : `<span class="fact-muted">No watchlist keywords yet.</span>`;

    els.cinemaChips.innerHTML = state.preferredCinemas.length
      ? state.preferredCinemas
          .map(
            (c, idx) =>
              `<button class="removable-chip" data-remove-cinema="${idx}" type="button">★ ${escHtml(c)} <span>×</span></button>`
          )
          .join("")
      : `<span class="fact-muted">No preferred cinemas set yet.</span>`;

    // Populate unique HK cinemas currently listed in anime showtimes
    if (state.data) {
      const cinemaSet = new Set();
      for (const f of state.data.anime || []) {
        for (const st of f.showtimes || []) {
          if (st.cinema) cinemaSet.add(st.cinema);
        }
      }
      const allCinemas = [...cinemaSet].sort((a, b) => a.localeCompare(b, "zh-HK"));
      els.cinemaSuggestions.innerHTML = allCinemas.length
        ? allCinemas
            .map(
              (name) =>
                `<button class="pick-chip" data-pick-cinema="${escHtml(name)}" type="button">${
                  state.preferredCinemas.includes(name) ? "★ " : "+ "
                }${escHtml(name)}</button>`
            )
            .join("")
        : `<span class="fact-muted">No cinemas listed right now.</span>`;
    }

    els.lastVisitDebug.textContent = state.previousVisitAt
      ? `Previous visit recorded: ${formatHktDateTime(state.previousVisitAt)}`
      : "First visit on this device.";
  }

  function renderAll() {
    if (!state.data) return;
    renderHeaderAndSources();
    renderNewTab();
    renderAnimeTab();
    renderConcertsTab();
    renderPrefsUI();
    updateTabVisibility();
  }

  function updateTabVisibility() {
    els.loadingState.classList.add("hidden");
    els.tabNew.classList.toggle("hidden", state.activeTab !== "new");
    els.tabAnime.classList.toggle("hidden", state.activeTab !== "anime");
    els.tabConcerts.classList.toggle("hidden", state.activeTab !== "concerts");
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === state.activeTab);
    });
  }

  function openSheet(sheetEl) {
    els.sheetBackdrop.classList.remove("hidden");
    sheetEl.classList.remove("hidden");
  }

  function closeSheets() {
    els.sheetBackdrop.classList.add("hidden");
    els.prefsSheet.classList.add("hidden");
    els.sourcesSheet.classList.add("hidden");
  }

  function bindEvents() {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.activeTab = btn.dataset.tab;
        updateTabVisibility();
        window.scrollTo({ top: 0, behavior: "instant" });
      });
    });

    els.searchInput.addEventListener("input", (e) => {
      state.search = e.target.value;
      els.searchClear.classList.toggle("hidden", !state.search);
      renderAll();
    });

    els.searchClear.addEventListener("click", () => {
      state.search = "";
      els.searchInput.value = "";
      els.searchClear.classList.add("hidden");
      renderAll();
    });

    els.newFilters.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-new-filter]");
      if (!btn) return;
      state.filters.newKind = btn.dataset.newFilter;
      renderNewTab();
    });

    els.animeFilters.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-anime-filter]");
      if (!btn) return;
      state.filters.animeMode = btn.dataset.animeFilter;
      renderAnimeTab();
    });

    els.concertFilters.addEventListener("click", (e) => {
      const saleBtn = e.target.closest("[data-concert-sale]");
      if (saleBtn) {
        state.filters.concertSale = saleBtn.dataset.concertSale;
        renderConcertsTab();
        return;
      }
      const srcBtn = e.target.closest("[data-concert-source]");
      if (srcBtn) {
        const val = srcBtn.dataset.concertSource;
        state.filters.concertSource = state.filters.concertSource === val ? "all" : val;
        renderConcertsTab();
      }
    });

    document.getElementById("btn-prefs").addEventListener("click", () => openSheet(els.prefsSheet));
    document.getElementById("btn-sources").addEventListener("click", () => openSheet(els.sourcesSheet));
    els.sheetBackdrop.addEventListener("click", closeSheets);
    document.querySelectorAll("[data-close-sheet]").forEach((b) => b.addEventListener("click", closeSheets));

    els.watchlistForm.addEventListener("submit", (e) => {
      e.preventDefault();
      const val = els.watchlistInput.value.trim();
      if (!val) return;
      if (!state.watchlist.some((w) => w.toLowerCase() === val.toLowerCase())) {
        state.watchlist.push(val);
        saveArray(STORAGE_KEYS.watchlist, state.watchlist);
      }
      els.watchlistInput.value = "";
      renderAll();
    });

    els.watchlistChips.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-remove-watch]");
      if (!btn) return;
      state.watchlist.splice(Number(btn.dataset.removeWatch), 1);
      saveArray(STORAGE_KEYS.watchlist, state.watchlist);
      renderAll();
    });

    els.cinemaForm.addEventListener("submit", (e) => {
      e.preventDefault();
      const val = els.cinemaInput.value.trim();
      if (!val) return;
      if (!state.preferredCinemas.includes(val)) {
        state.preferredCinemas.push(val);
        saveArray(STORAGE_KEYS.cinemas, state.preferredCinemas);
      }
      els.cinemaInput.value = "";
      renderAll();
    });

    els.cinemaChips.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-remove-cinema]");
      if (!btn) return;
      state.preferredCinemas.splice(Number(btn.dataset.removeCinema), 1);
      saveArray(STORAGE_KEYS.cinemas, state.preferredCinemas);
      renderAll();
    });

    els.cinemaSuggestions.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-pick-cinema]");
      if (!btn) return;
      const name = btn.dataset.pickCinema;
      const idx = state.preferredCinemas.indexOf(name);
      if (idx >= 0) {
        state.preferredCinemas.splice(idx, 1);
      } else {
        state.preferredCinemas.push(name);
      }
      saveArray(STORAGE_KEYS.cinemas, state.preferredCinemas);
      renderAll();
    });

    els.btnResetVisit.addEventListener("click", () => {
      const resetIso = new Date(Date.now() - 48 * 3600 * 1000).toISOString();
      state.previousVisitAt = resetIso;
      try {
        localStorage.setItem(STORAGE_KEYS.lastVisit, resetIso);
      } catch {
        // ignore
      }
      renderAll();
    });
  }

  async function init() {
    bindEvents();

    // CRITICAL: Read old last_visit_at BEFORE updating it, and ONLY update AFTER data loads successfully!
    try {
      const storedVisit = localStorage.getItem(STORAGE_KEYS.lastVisit);
      if (storedVisit && !Number.isNaN(Date.parse(storedVisit))) {
        state.previousVisitAt = storedVisit;
      } else {
        state.isFirstVisit = true;
      }
    } catch {
      state.isFirstVisit = true;
    }

    try {
      const resp = await fetch("data/radar.json", { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const json = await resp.json();
      state.data = json;

      // Only update last_visit_at AFTER radar.json loads successfully
      try {
        localStorage.setItem(STORAGE_KEYS.lastVisit, new Date().toISOString());
      } catch {
        // ignore
      }

      // Default to Anime if New is empty on repeat visits, otherwise New
      const newCount =
        (json.anime || []).filter(isNewSinceLastVisit).length +
        (json.concerts || []).filter(isNewSinceLastVisit).length;
      state.activeTab = newCount > 0 ? "new" : "anime";

      renderAll();
    } catch (err) {
      els.loadingState.innerHTML = `<p>Could not load latest data (${escHtml(err.message)}). Please try again shortly.</p>`;
      els.updatedMeta.textContent = "Failed to load data";
      els.sourceDot.className = "status-dot err";
    }
  }

  init();
})();
