"""Week-over-week comparison and before/after-a-website-change comparison, from stored daily snapshots.

Every number in the email is computed here, in code."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Any, Dict, List, Mapping, Optional, Sequence

# key, label, kind, which direction is good, what it is, and why an owner cares (the email's owner's guide)
METRICS: List[Dict[str, Any]] = [
    {"key": "users", "label": "People who visited", "kind": "count", "better": "up",
     "meaning": "Different people who came to the site (one person visiting three times in a day counts once).",
     "why": "Your reach: how many potential clients and referral sources saw the firm this week."},
    {"key": "sessions", "label": "Total visits", "kind": "count", "better": "up",
     "meaning": "Each time someone came to the site. One person can make several visits.",
     "why": "More visits than visitors means people are coming back, a sign of real interest (prospects often return before calling)."},
    {"key": "page_views", "label": "Pages viewed", "kind": "count", "better": "up",
     "meaning": "Total pages opened across all visits.",
     "why": "How much of your content people are reading."},
    {"key": "total_time", "label": "Avg. time per visit", "kind": "seconds", "better": "up",
     "meaning": "Average length of a visit.",
     "why": "A visit of a minute or more usually means someone is genuinely reading about the firm, not just passing through."},
    {"key": "pages_per_session", "label": "Pages viewed per visit", "kind": "ratio", "better": "up",
     "meaning": "How many pages a visitor looks at on average.",
     "why": "Above 2 means people go past the first page to learn about your services and team."},
    {"key": "key_page_views", "label": "Contact / form pages opened", "kind": "count", "better": "up",
     "meaning": "Times someone opened the contact page or a questionnaire/form page. Clarity cannot see whether the form was sent.",
     "why": "The closest sign of a new lead: these people are considering reaching out."},
    {"key": "ai_referred_sessions", "label": "Visits from ChatGPT & other AI", "kind": "count", "better": "up",
     "meaning": "People who clicked through from ChatGPT, Copilot, Perplexity and similar assistants.",
     "why": "A growing way people find advisors: it means AI tools are recommending the firm."},
    {"key": "bot_sessions", "label": "Bots (not people)", "kind": "count", "better": None,
     "meaning": "Automated programs (Google's crawler, AI crawlers, scrapers). They are not people and are kept out of every other number.",
     "why": "Mostly harmless and partly useful (search engines and AI tools reading the site). A sudden jump is worth a glance, nothing more."},
    {"key": "active_time", "label": "Active reading time", "kind": "seconds", "better": "up",
     "meaning": "Average time per visit spent actually scrolling, reading or clicking (idle tabs left out).",
     "why": "A stricter version of time on site."},
    {"key": "scroll_depth", "label": "How far people scroll", "kind": "percent", "better": "up",
     "meaning": "On average, how much of a page visitors scroll through.",
     "why": "Low means most people never reach the bottom of the page, where the contact button often is."},
    {"key": "quickback_rate", "label": "Left a page right away", "kind": "percent", "better": "down",
     "meaning": "Share of visits where someone opened a page and went straight back.",
     "why": "The page was not what they expected, so that is a lost prospect."},
    {"key": "not_found_visits", "label": "Hit a broken page", "kind": "count", "better": "down",
     "meaning": "Visits that landed on the site's error page: a broken link, an old address or a mistyped page.",
     "why": "Every one is a person who wanted something from the firm and hit a dead end."},
    {"key": "rage_click_rate", "label": "Frustrated clicking", "kind": "percent", "better": "down",
     "meaning": "Share of visits with repeated, frustrated clicking on one spot.",
     "why": "Something looks clickable but is slow or broken, which looks unprofessional."},
    {"key": "dead_click_rate", "label": "Clicked something not clickable", "kind": "percent", "better": "down",
     "meaning": "Share of visits where someone clicked something that did nothing.",
     "why": "People expected a link there, so the page could guide them better."},
    {"key": "script_error_rate", "label": "Pages with errors", "kind": "percent", "better": "down",
     "meaning": "Share of visits where the page hit a technical error.",
     "why": "Can break buttons or forms without anyone noticing."},
]
KPI_KEYS = ("users", "sessions", "page_views", "total_time", "pages_per_session", "key_page_views", "ai_referred_sessions", "bot_sessions")
HEALTH_KEYS = ("not_found_visits", "quickback_rate", "rage_click_rate", "dead_click_rate", "script_error_rate", "scroll_depth")
METRIC_BY_KEY = {m["key"]: m for m in METRICS}
COUNT_KEYS = [m["key"] for m in METRICS if m["kind"] == "count"]


@dataclass
class Period:
    start: str
    end: str
    days: int                         # days with data
    totals: Dict[str, Optional[float]]  # counts: sum over the period; others: mean of the daily values
    per_day: Dict[str, Optional[float]]
    top_pages: List[Dict[str, Any]]
    channels: List[Dict[str, Any]]
    landing_pages: List[Dict[str, Any]] = None
    devices: List[Dict[str, Any]] = None
    countries: List[Dict[str, Any]] = None
    page_titles: List[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _d(value: str) -> date:
    return date.fromisoformat(str(value)[:10])


def window(snapshots: Sequence[Mapping[str, Any]], end: date, days: int) -> List[Mapping[str, Any]]:
    start = end - timedelta(days=days - 1)
    return [s for s in snapshots if start <= _d(s["date"]) <= end]


def summarize_period(snaps: Sequence[Mapping[str, Any]], start: date, end: date) -> Period:
    totals: Dict[str, Optional[float]] = {}
    per_day: Dict[str, Optional[float]] = {}
    for m in METRICS:
        values = [s.get(m["key"]) for s in snaps if s.get(m["key"]) is not None]
        if not values:
            totals[m["key"]] = per_day[m["key"]] = None
        elif m["kind"] == "count":
            totals[m["key"]] = float(sum(values))
            per_day[m["key"]] = float(sum(values)) / len(values)
        else:
            totals[m["key"]] = per_day[m["key"]] = float(sum(values)) / len(values)
    pages: Dict[str, int] = {}
    channels: Dict[str, Dict[str, int]] = {}
    for s in snaps:
        for p in s.get("top_pages") or []:
            pages[p["name"]] = pages.get(p["name"], 0) + int(p.get("count") or 0)
        for c in (s.get("breakdowns") or {}).get("Channel") or []:
            row = channels.setdefault(c["name"], {"sessions": 0, "bots": 0})
            row["sessions"] += int(c.get("sessions") or 0)
            row["bots"] += int(c.get("bots") or 0)
    return Period(
        start=start.isoformat(), end=end.isoformat(), days=len(snaps), totals=totals, per_day=per_day,
        top_pages=[{"name": k, "count": v} for k, v in sorted(pages.items(), key=lambda kv: -kv[1])[:10]],
        channels=[{"name": k, **v} for k, v in sorted(channels.items(), key=lambda kv: -kv[1]["sessions"])[:8]],
        landing_pages=_landing(snaps), devices=_ranked_sum(snaps, "devices", 4), countries=_ranked_sum(snaps, "countries", 5),
        page_titles=_ranked_sum(snaps, "page_titles", 60),
    )


def _ranked_sum(snaps, key: str, limit: int) -> List[Dict[str, Any]]:
    totals: Dict[str, int] = {}
    for s in snaps:
        for r in s.get(key) or []:
            totals[r["name"]] = totals.get(r["name"], 0) + int(r.get("count") or 0)
    return [{"name": k, "count": v} for k, v in sorted(totals.items(), key=lambda kv: -kv[1])[:limit]]


_LANDING_RATES = ("pages_per_session", "scroll_depth", "active_time", "total_time", "quickback_rate", "rage_click_rate", "dead_click_rate")


def _landing(snaps) -> List[Dict[str, Any]]:
    """Landing pages over the period: visits summed, the rest averaged weighted by visits, then a plain verdict."""
    acc: Dict[str, Dict[str, Any]] = {}
    for s in snaps:
        for p in s.get("landing_pages") or []:
            a = acc.setdefault(p["name"], {"name": p["name"], "sessions": 0, "bots": 0, "_w": {}})
            n = int(p.get("sessions") or 0)
            a["sessions"] += n
            a["bots"] += int(p.get("bots") or 0)
            for k in _LANDING_RATES:
                if p.get(k) is not None:
                    w = a["_w"].setdefault(k, [0.0, 0])
                    w[0] += float(p[k]) * n
                    w[1] += n
    out = []
    for a in acc.values():
        weights = a.pop("_w")
        for k in _LANDING_RATES:
            a[k] = (weights[k][0] / weights[k][1]) if k in weights and weights[k][1] else None
        a["verdict"] = landing_verdict(a)
        out.append(a)
    return sorted(out, key=lambda p: -p["sessions"])[:12]


def landing_verdict(p: Mapping[str, Any], min_visits: int = 3) -> str:
    """'traction' (people go on to read more), 'leaving' (people leave quickly), 'ok', or 'few' (too few visits to judge)."""
    if (p.get("sessions") or 0) < min_visits:
        return "few"
    pps, quick, active = p.get("pages_per_session"), p.get("quickback_rate"), p.get("active_time")
    if (quick is not None and quick >= 20) or (pps is not None and pps <= 1.2 and (active or 0) < 15):
        return "leaving"
    if (pps is not None and pps >= 2) or (active is not None and active >= 60 and (quick or 0) < 10):
        return "traction"
    return "ok"


def key_page_views(snapshot: Mapping[str, Any], fragments: Sequence[str]) -> Optional[int]:
    """Views of pages whose address contains one of ``fragments`` (contact, questionnaire...). None without page data."""
    pages = snapshot.get("top_pages")
    if not pages or not fragments:
        return None
    from urllib.parse import urlparse

    total = 0
    for p in pages:
        path = (urlparse(p["name"]).path or p["name"]).lower()
        if any(f in path for f in fragments):
            total += int(p.get("count") or 0)
    return total


def pct_change(current: Optional[float], previous: Optional[float]) -> Optional[float]:
    if current is None or previous in (None, 0):
        return None
    return (current - previous) / abs(previous) * 100.0


def noticeable(m: Mapping[str, Any], current: Optional[float], previous: Optional[float]) -> bool:
    """Big enough to mention: 10% or more, and not a tiny absolute move (3 visits, half a percentage point)."""
    if current is None or previous is None:
        return False
    diff = abs(current - previous)
    if m["kind"] == "count":
        return diff >= 5 and (previous == 0 or diff / abs(previous) >= 0.10)
    if m["kind"] == "percent":
        return diff >= 1.0
    if m["kind"] == "seconds":
        return diff >= 5 and (previous == 0 or diff / abs(previous) >= 0.10)
    return previous != 0 and diff / abs(previous) >= 0.10


def compare(current: Period, previous: Period) -> List[Dict[str, Any]]:
    """One row per metric. Counts compare totals when both periods have the same number of days with data,
    otherwise daily averages (``basis`` says which)."""
    # totals when the weeks are comparable (or there is no earlier week); daily averages when the day counts differ
    same_days = (current.days == previous.days and current.days > 0) or previous.days == 0
    rows = []
    for m in METRICS:
        source_cur = current.totals if same_days else current.per_day
        source_prev = previous.totals if same_days else previous.per_day
        cur, prev = source_cur.get(m["key"]), source_prev.get(m["key"])
        change = pct_change(cur, prev)
        direction = None if cur is None or prev is None else ("up" if cur > prev else "down" if cur < prev else "flat")
        verdict = None
        if direction in ("up", "down") and m["better"] and noticeable(m, cur, prev):
            verdict = "good" if direction == m["better"] else "watch"
        rows.append({"key": m["key"], "label": m["label"], "kind": m["kind"], "current": cur, "previous": prev,
                     "pct_change": change, "direction": direction, "noticeable": noticeable(m, cur, prev), "verdict": verdict,
                     "basis": "total" if (same_days or m["kind"] != "count") else "per_day"})
    return rows


def page_changes(current: Period, previous: Period) -> List[Dict[str, Any]]:
    before = {p["name"]: p["count"] for p in previous.top_pages}
    out = []
    for p in current.top_pages:
        prev = before.get(p["name"])
        out.append({"name": p["name"], "count": p["count"], "previous": prev, "pct_change": pct_change(p["count"], prev),
                    "new": prev is None and bool(previous.top_pages)})
    return out


def change_impacts(snapshots: Sequence[Mapping[str, Any]], changes: Sequence[Mapping[str, Any]], today: date,
                   *, lookback_days: int = 45, span: int = 7, min_after: int = 3) -> List[Dict[str, Any]]:
    """For each website change in the last ``lookback_days``: up to ``span`` days before against up to ``span`` days
    from the change on. Under ``min_after`` days of data after it, the verdict is 'too early'."""
    out = []
    for ch in changes:
        try:
            day = _d(ch["change_date"])
        except (KeyError, ValueError):
            continue
        if day > today or (today - day).days > lookback_days:
            continue
        before_snaps = window(snapshots, day - timedelta(days=1), span)
        after_end = min(day + timedelta(days=span - 1), today)
        after_snaps = [s for s in snapshots if day <= _d(s["date"]) <= after_end]
        before = summarize_period(before_snaps, day - timedelta(days=span), day - timedelta(days=1))
        after = summarize_period(after_snaps, day, after_end)
        status = "ok"
        if not before_snaps:
            status = "no_before_data"
        elif len(after_snaps) < min_after:
            status = "too_early"
        rows = compare(after, before) if status == "ok" else []
        if status == "ok":   # always on daily averages: the two sides rarely have the same number of days
            for r in rows:
                m = METRIC_BY_KEY[r["key"]]
                if m["kind"] == "count":
                    r["current"], r["previous"] = after.per_day.get(r["key"]), before.per_day.get(r["key"])
                    r["pct_change"] = pct_change(r["current"], r["previous"])
                    r["noticeable"] = noticeable(m, r["current"], r["previous"])
                    r["basis"] = "per_day"
                    r["direction"] = None if r["current"] is None or r["previous"] is None else (
                        "up" if r["current"] > r["previous"] else "down" if r["current"] < r["previous"] else "flat")
                    r["verdict"] = None
                    if r["direction"] in ("up", "down") and m["better"] and r["noticeable"]:
                        r["verdict"] = "good" if r["direction"] == m["better"] else "watch"
        out.append({"change_id": ch.get("change_id"), "change_date": day.isoformat(), "description": ch.get("description") or "",
                    "page_url": ch.get("page_url") or "", "status": status, "days_before": len(before_snaps),
                    "days_after": len(after_snaps), "metrics": rows})
    return out
