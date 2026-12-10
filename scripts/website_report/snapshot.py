"""Turn Clarity export responses into one flat, JSON-safe daily summary.

Clarity's metric and field names vary in case and spacing ("Popular Pages" / "PopularPages", "distantUserCount"), and
numbers arrive as strings, so every lookup here is by a normalised name and every number is parsed defensively. A
metric Clarity did not send stays None: the report says "no data" rather than inventing a zero.

Page URLs, titles and referrers come from the internet (anyone can send a referrer), so they are kept as short plain
strings, never as markup or instructions.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

_MAX_TEXT = 200
_TOP = 15
_TOP_PAGES = 50
# Referrer hosts of AI assistants; Clarity's own "AI Platform" channel is preferred when present.
AI_SOURCES = ("chatgpt.com", "chat.openai.com", "openai.com", "perplexity.ai", "copilot.microsoft.com", "gemini.google.com",
              "bard.google.com", "claude.ai", "you.com", "phind.com", "poe.com", "meta.ai", "deepseek.com", "grok.com")

RATE_METRICS = {
    "rage_click_rate": "rageclickcount",
    "dead_click_rate": "deadclickcount",
    "quickback_rate": "quickbackclick",
    "error_click_rate": "errorclickcount",
    "script_error_rate": "scripterrorcount",
    "excessive_scroll_rate": "excessivescroll",
}


def norm(name: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


def number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "").rstrip("%")
    try:
        return float(text)
    except ValueError:
        return None


def clean_text(value: Any) -> str:
    text = re.sub(r"[\x00-\x1f\x7f<>`]", " ", str(value or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:_MAX_TEXT]


def clean_url(value: Any) -> str:
    """A page address without its query string or fragment: those can carry tracking ids or personal details, and they
    would split one page into many rows."""
    text = clean_text(value)
    if "://" in text:
        text = re.split(r"[?#]", text, maxsplit=1)[0]
        scheme, rest = text.split("://", 1)
        if "/" in rest:
            host, path = rest.split("/", 1)
            path = "/" + path.rstrip("/")
            text = f"{scheme}://{host}{path if path != '/' else '/'}"
        else:
            text = f"{scheme}://{rest}/"
    return text


def _field(entry: Mapping[str, Any], *names: str) -> Any:
    wanted = {norm(n) for n in names}
    for key, value in entry.items():
        if norm(key) in wanted:
            return value
    return None


def _num(entry: Mapping[str, Any], *names: str) -> Optional[float]:
    return number(_field(entry, *names))


def metrics_by_name(raw: Iterable[Mapping[str, Any]]) -> Dict[str, List[Mapping[str, Any]]]:
    out: Dict[str, List[Mapping[str, Any]]] = {}
    for metric in raw or []:
        if not isinstance(metric, Mapping):
            continue
        info = metric.get("information") or metric.get("Information") or []
        out.setdefault(norm(metric.get("metricName") or metric.get("MetricName")), []).extend(e for e in info if isinstance(e, Mapping))
    return out


def _label(entry: Mapping[str, Any], prefer: Sequence[str] = ("url", "name", "pagetitle", "title", "referrer")) -> str:
    for key in prefer:
        value = _field(entry, key)
        if value not in (None, ""):
            return clean_url(value) if key == "url" else clean_text(value)
    for value in entry.values():
        if isinstance(value, str) and number(value) is None and value.strip():
            return clean_text(value)
    return ""


def _sum(values: Iterable[Optional[float]]) -> Optional[float]:
    vals = [v for v in values if v is not None]
    return sum(vals) if vals else None


def _weighted(entries: Sequence[Mapping[str, Any]], value_names: Sequence[str]) -> Optional[float]:
    """The value of one entry, or the session-weighted mean across several (a breakdown)."""
    pairs = [(_num(e, *value_names), _num(e, "totalSessionCount", "sessionsCount", "sessionCount")) for e in entries]
    pairs = [(v, w) for v, w in pairs if v is not None]
    if not pairs:
        return None
    weights = [w or 0 for _, w in pairs]
    if sum(weights) > 0:
        return sum(v * (w or 0) for v, w in pairs) / sum(weights)
    return sum(v for v, _ in pairs) / len(pairs)


def _ranked(entries: Sequence[Mapping[str, Any]], count_names: Sequence[str], limit: int = _TOP) -> List[Dict[str, Any]]:
    totals: Dict[str, float] = {}
    for e in entries:
        label = _label(e)
        count = _num(e, *count_names)
        if label and count is not None:
            totals[label] = totals.get(label, 0) + count
    return [{"name": k, "count": int(round(v))} for k, v in sorted(totals.items(), key=lambda kv: -kv[1])[:limit]]


def summarize(totals: Sequence[Mapping[str, Any]], breakdowns: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
              *, snapshot_date: str, days: int = 1) -> Dict[str, Any]:
    """``totals``: the export with no dimension. ``breakdowns``: dimension name -> the export broken down by it."""
    m = metrics_by_name(totals)
    traffic = m.get("traffic", [])
    summary: Dict[str, Any] = {
        "date": snapshot_date,
        "days": days,
        "sessions": _sum(_num(e, "totalSessionCount") for e in traffic),
        "bot_sessions": _sum(_num(e, "totalBotSessionCount") for e in traffic),
        "users": _sum(_num(e, "distantUserCount", "distinctUserCount", "uniqueUserCount") for e in traffic),
        "pages_per_session": _weighted(traffic, ("PagesPerSessionPercentage", "pagesPerSession")),
        "scroll_depth": _weighted(m.get("scrolldepth", []), ("averageScrollDepth", "scrollDepth")),
        "active_time": _weighted(m.get("engagementtime", []), ("activeTime",)),
        "total_time": _weighted(m.get("engagementtime", []), ("totalTime",)),
        "top_pages": _ranked(m.get("popularpages", []), ("visitsCount", "visits", "sessionsCount", "pageViews"), _TOP_PAGES),
        "page_views": _sum(_num(e, "visitsCount", "visits", "pageViews") for e in m.get("popularpages", [])) if m.get("popularpages") else None,
        "top_referrers": _ranked(m.get("referrerurl", []), ("sessionsCount", "visitsCount", "visits", "totalSessionCount")),
        "page_titles": _ranked(m.get("pagetitle", []), ("sessionsCount", "visitsCount", "visits", "totalSessionCount")),
        "devices": _ranked(m.get("device", []), ("sessionsCount", "totalSessionCount")),
        "countries": _ranked(m.get("country", []) or m.get("countryregion", []), ("sessionsCount", "totalSessionCount")),
    }
    summary["not_found_visits"] = not_found(summary["page_titles"]) if m.get("pagetitle") is not None else None
    for key, metric in RATE_METRICS.items():
        summary[key] = _weighted(m.get(metric, []), ("sessionsWithMetricPercentage",))
    for key in ("sessions", "bot_sessions", "users"):
        if summary[key] is not None:
            summary[key] = int(round(summary[key]))
    if summary["page_views"] is not None:
        summary["page_views"] = int(round(summary["page_views"]))
    summary["breakdowns"] = {dim: _breakdown(dim, raw) for dim, raw in (breakdowns or {}).items() if dim != "URL"}
    summary["landing_pages"] = landing_pages((breakdowns or {}).get("URL") or [])
    summary["ai_referred_sessions"] = ai_referred(summary)
    return summary


def _breakdown(dimension: str, raw: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    traffic = metrics_by_name(raw).get("traffic", [])
    rows: Dict[str, Dict[str, int]] = {}
    for e in traffic:
        name = clean_text(_field(e, dimension)) or "(not set)"
        row = rows.setdefault(name, {"sessions": 0, "bots": 0, "users": 0})
        row["sessions"] += int(_num(e, "totalSessionCount") or 0)
        row["bots"] += int(_num(e, "totalBotSessionCount") or 0)
        row["users"] += int(_num(e, "distantUserCount", "distinctUserCount") or 0)
    ordered = sorted(rows.items(), key=lambda kv: -(kv[1]["sessions"] + kv[1]["bots"]))[:_TOP]
    return [{"name": k, **v} for k, v in ordered]


def landing_pages(raw: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Per page where visits start (Clarity's URL breakdown): visits, pages seen, time, scroll, quick backs."""
    m = metrics_by_name(raw)
    pages: Dict[str, Dict[str, Any]] = {}

    def row(entry):
        url = clean_url(_field(entry, "Url", "URL"))
        return pages.setdefault(url, {"name": url, "_n": 0}) if url else None

    weights: Dict[str, Dict[str, float]] = {}
    for e in m.get("traffic", []):
        r = row(e)
        if r is None:
            continue
        n = int(_num(e, "totalSessionCount") or 0)
        r["sessions"] = r.get("sessions", 0) + n
        r["bots"] = r.get("bots", 0) + int(_num(e, "totalBotSessionCount") or 0)
        pps = _num(e, "pagesPerSessionPercentage", "pagesPerSession")
        if pps is not None:
            w = weights.setdefault(r["name"], {}).setdefault("pages_per_session", [0.0, 0])
            w[0] += pps * n
            w[1] += n
    sessions_by_url = {name: p.get("sessions", 0) for name, p in pages.items()}
    for metric, field_names, key in (("scrolldepth", ("averageScrollDepth",), "scroll_depth"), ("engagementtime", ("activeTime",), "active_time"),
                                     ("engagementtime", ("totalTime",), "total_time"), ("quickbackclick", ("sessionsWithMetricPercentage",), "quickback_rate"),
                                     ("rageclickcount", ("sessionsWithMetricPercentage",), "rage_click_rate"),
                                     ("deadclickcount", ("sessionsWithMetricPercentage",), "dead_click_rate")):
        for e in m.get(metric, []):
            r = row(e)
            value = _num(e, *field_names)
            if r is None or value is None:
                continue
            n = _num(e, "sessionsCount") or sessions_by_url.get(r["name"]) or 1
            w = weights.setdefault(r["name"], {}).setdefault(key, [0.0, 0])
            w[0] += value * n
            w[1] += n
    out = []
    for name, p in pages.items():
        p.pop("_n", None)
        for key, (total, n) in weights.get(name, {}).items():
            p[key] = total / n if n else None
        if p.get("sessions"):
            out.append(p)
    return sorted(out, key=lambda p: -p["sessions"])[:_TOP_PAGES]


def not_found(page_titles: Sequence[Mapping[str, Any]]) -> int:
    """Visits whose page title says the page does not exist (a broken link or a mistyped address)."""
    return sum(int(p.get("count") or 0) for p in page_titles
               if re.search(r"page not found|not found|\b404\b", str(p.get("name") or ""), re.IGNORECASE))


def _is_ai_channel(name: str) -> bool:
    return bool(re.search(r"(^|[^a-z])ai([^a-z]|$)", name.lower())) or norm(name).startswith("aiplatform") or "paidai" in norm(name)


def _is_ai_source(name: str) -> bool:
    lowered = name.lower()
    return any(host in lowered for host in AI_SOURCES)


def ai_referred(summary: Mapping[str, Any]) -> Optional[int]:
    """Visits that arrived from an AI assistant (ChatGPT, Copilot, Perplexity...): Clarity's AI channel when the channel
    breakdown is there, otherwise the AI hosts among sources or referrers. None when none of those were collected."""
    breakdowns = summary.get("breakdowns") or {}
    if breakdowns.get("Channel"):
        return sum(r["sessions"] for r in breakdowns["Channel"] if _is_ai_channel(r["name"]))
    if breakdowns.get("Source"):
        return sum(r["sessions"] for r in breakdowns["Source"] if _is_ai_source(r["name"]))
    if summary.get("top_referrers"):
        return sum(r["count"] for r in summary["top_referrers"] if _is_ai_source(r["name"]))
    return None
