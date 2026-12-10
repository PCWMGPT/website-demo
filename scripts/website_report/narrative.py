"""The short plain-English part of the email: highlights and what to do.

``build_facts`` reduces the comparison to rounded numbers and short labels; ``rules_narrative`` writes the text from
them. Page names and referrers are internet-supplied text and are cleaned before they get here.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional

from website_report.compare import METRIC_BY_KEY
from website_report.labels import channel_name, page_name

logger = logging.getLogger(__name__)


def fmt(value: Optional[float], kind: str) -> str:
    if value is None:
        return "no data"
    if kind == "count":
        return f"{int(round(value)):,}"
    if kind == "percent":
        return f"{value:.1f}%" if value < 10 else f"{value:.0f}%"
    if kind == "seconds":
        seconds = int(round(value))
        return f"{seconds // 60}m {seconds % 60:02d}s" if seconds >= 60 else f"{seconds}s"
    return f"{value:.1f}"


def fmt_change(pct: Optional[float]) -> str:
    if pct is None:
        return "—"
    if abs(pct) < 0.5:
        return "no change"
    return f"{'+' if pct > 0 else '−'}{abs(pct):.0f}%"


@dataclass
class Narrative:
    headline: str
    what_changed: List[str] = field(default_factory=list)
    what_it_means: List[str] = field(default_factory=list)
    what_to_do: List[str] = field(default_factory=list)
    source: str = "rules"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def build_facts(*, site_name: str, site_url: str = "", current, previous, rows, pages, impacts, latest: Mapping[str, Any],
                names: Optional[Mapping[str, str]] = None, key_fragments=()) -> Dict[str, Any]:
    names = names or {}
    from urllib.parse import urlparse
    def metric(r):
        kind = r["kind"]
        return {"metric": r["label"], "this_week": fmt(r["current"], kind), "last_week": fmt(r["previous"], kind),
                "change": fmt_change(r["pct_change"]), "noticeable": r["noticeable"], "verdict": r["verdict"],
                "basis": "per day average" if r["basis"] == "per_day" else "weekly"}

    return {
        "site": site_name,
        "site_url": site_url,
        "this_week": {"from": current.start, "to": current.end, "days_with_data": current.days},
        "last_week": {"from": previous.start, "to": previous.end, "days_with_data": previous.days},
        "metrics": [metric(r) for r in rows],
        "top_pages_this_week": [{"page": names.get(p["name"], p["name"]), "views": p["count"], "change": fmt_change(p["pct_change"]),
                                 "new_in_top_list": p["new"]} for p in pages[:8] if p["count"]],
        "landing_pages": [{"page": names.get(p["name"], p["name"]), "visits_started_here": p["sessions"],
                           "pages_per_visit": fmt(p.get("pages_per_session"), "ratio"), "time_on_site": fmt(p.get("total_time"), "seconds"),
                           "quick_backs": fmt(p.get("quickback_rate"), "percent"),
                           "verdict": {"traction": "getting traction", "leaving": "people leave quickly", "ok": "steady",
                                       "few": "too few visits to judge"}[p.get("verdict") or "ok"]}
                          for p in (current.landing_pages or [])[:8] if p.get("sessions")],
        "contact_and_form_pages": [{"page": names.get(p["name"], p["name"]), "views": p["count"], "change": fmt_change(p["pct_change"])}
                                   for p in pages if p["count"] and any(f in (urlparse(p["name"]).path or "").lower() for f in key_fragments)],
        "where_visits_came_from": [{"channel": channel_name(c["name"]), "visits": c["sessions"]} for c in current.channels[:6] if c["sessions"]],
        "website_changes": [{"date": i["change_date"], "change": i["description"], "page": names.get(i["page_url"], i["page_url"]), "status": i["status"],
                             "days_before": i["days_before"], "days_after": i["days_after"],
                             "results": [metric(r) for r in i["metrics"] if r["current"] is not None]} for i in impacts],
        "latest_day": {"date": latest.get("date"), "visits": latest.get("sessions"), "bot_visits": latest.get("bot_sessions"),
                       "visitors": latest.get("users")},
    }


# ---------------------------------------------------------------- rules (no AI)

# Problems worth flagging every week, whatever last week looked like: (key, is a problem, what it means, what to do)
LEVEL_CHECKS = [
    ("not_found_visits", lambda v: v >= 1, "{v} visit(s) hit a broken page.",
     "Fix the broken link (Clarity → Recordings → filter page title 'Page Not Found')."),
    ("quickback_rate", lambda v: v >= 10, "{v} of visits left a page right away.",
     "Make the top of the main pages say clearly who you help and what to do next."),
    ("rage_click_rate", lambda v: v >= 3, "{v} of visits had frustrated clicking.",
     "Watch a few Clarity recordings with 'Rage clicks' and fix what people struggle with."),
    ("dead_click_rate", lambda v: v >= 10, "{v} of visits clicked something not clickable.",
     "Check the home page heatmap in Clarity and turn the most-clicked spots into links."),
    ("script_error_rate", lambda v: v >= 2, "{v} of visits hit a page error.",
     "Ask the website maintainer to check Clarity's JavaScript errors."),
    ("scroll_depth", lambda v: v < 40, "People only scroll {v} of the way down pages.",
     "Move the key message and the contact button higher up."),
]

_ADVICE = {
    ("users", "down"): "Fewer people visited: check which source dropped and share a page this week.",
    ("sessions", "down"): "Visits fell: check which channel dropped.",
    ("quickback_rate", "up"): "More people left right away: check the top of the most visited pages.",
    ("rage_click_rate", "up"): "More frustrated clicking: watch a few Clarity recordings to find why.",
    ("dead_click_rate", "up"): "More clicks on things that aren't links: check the Clarity heatmap.",
    ("script_error_rate", "up"): "More page errors: ask the website maintainer to check.",
    ("scroll_depth", "down"): "People scroll less: move key content higher.",
    ("active_time", "down"): "Less reading time: keep new content short and easy to scan.",
    ("pages_per_session", "down"): "Fewer pages per visit: add clear links to services and contact.",
    ("key_page_views", "down"): "Fewer contact/form page views: make the contact button easier to find.",
}


def rules_narrative(facts: Mapping[str, Any], rows: List[Dict[str, Any]], impacts: List[Dict[str, Any]], pages: List[Dict[str, Any]] = ()) -> Narrative:
    by_key = {r["key"]: r for r in rows}
    changed, meaning, todo = [], [], []
    has_history = facts["last_week"]["days_with_data"] > 0
    for r in rows:
        if not r["noticeable"]:
            continue
        kind = r["kind"]
        word = "up" if r["direction"] == "up" else "down"
        if r["key"] == "bot_sessions":
            continue
        changed.append(f"{r['label']}: {fmt(r['current'], kind)}, {word} {fmt_change(r['pct_change']).lstrip('+−')} from {fmt(r['previous'], kind)}.")
        if r["verdict"] == "watch":
            advice = _ADVICE.get((r["key"], r["direction"]))
            if advice and advice not in todo:
                todo.append(advice)
    for impact in impacts:
        if impact["status"] == "too_early":
            changed.append(f"Website change '{impact['description']}': too early to judge.")
        elif impact["status"] == "no_before_data":
            changed.append(f"Website change '{impact['description']}': no earlier data to compare.")
        else:
            wins = [r for r in impact["metrics"] if r["verdict"] == "good"]
            losses = [r for r in impact["metrics"] if r["verdict"] == "watch"]
            parts = [f"{r['label']} {fmt_change(r['pct_change'])}" for r in wins + losses]
            if wins and not losses:
                verdict = "is helping"
            elif losses and not wins:
                verdict = "has not helped yet"
            elif wins:
                verdict = "has mixed results"
            else:
                verdict = "has not moved the numbers noticeably"
            changed.append(f"Website change '{impact['description']}' {verdict}" + (f": {', '.join(parts)}." if parts else "."))
    new_pages = [p["page"] for p in facts.get("top_pages_this_week", []) if p.get("new_in_top_list")][:3]
    if new_pages:
        changed.append("Newly popular: " + ", ".join(new_pages) + ".")
    ai = by_key.get("ai_referred_sessions")
    if ai and ai["current"]:
        meaning.append(f"{fmt(ai['current'], 'count')} visit(s) came from ChatGPT or other AI: AI tools are recommending the firm.")
    landing = facts.get("landing_pages") or []
    traction = [p["page"] for p in landing if p["verdict"] == "getting traction"][:3]
    leaving = [p for p in landing if p["verdict"] == "people leave quickly"][:3]
    if traction:
        meaning.append(f"Getting traction: {', '.join(traction)}.")
    if leaving:
        meaning.append("People leave from: " + ", ".join(p["page"] for p in leaving) + ".")
        todo.append(f"Improve {leaving[0]['page']}: clearer first screen and an obvious next step.")
    forms = facts.get("contact_and_form_pages") or []
    if forms:
        views = sum(p["views"] for p in forms)
        meaning.append(f"Contact / form pages opened {views:,} time(s) ({', '.join(p['page'] for p in forms[:3])}).")
    for key, is_problem, means, action in LEVEL_CHECKS:
        r = by_key.get(key)
        if r and r["current"] is not None and is_problem(r["current"]):
            meaning.append(means.format(v=fmt(r["current"], r["kind"])))
            if action not in todo:
                todo.insert(0, action) if key == "not_found_visits" else todo.append(action)
    users = by_key.get("users")
    if not has_history:
        u = users["current"] if users else None
        headline = (f"First report: {fmt(u, 'count')} people visited this week. Week-over-week changes start next week."
                    if u is not None else "First report. Week-over-week changes start next week.")
    elif not changed:
        headline = "A steady week: nothing moved enough to matter."
    elif users and users["direction"] == "up" and users["noticeable"]:
        headline = f"More people visited this week: {fmt(users['current'], 'count')}, up from {fmt(users['previous'], 'count')}."
    elif users and users["direction"] == "down" and users["noticeable"]:
        headline = f"Fewer people visited this week: {fmt(users['current'], 'count')}, down from {fmt(users['previous'], 'count')}."
    else:
        headline = "Visitors held steady; a few other numbers moved."
    if not todo:
        todo.append("Nothing urgent this week.")
    return Narrative(headline=headline, what_changed=changed[:4], what_it_means=meaning[:4], what_to_do=todo[:3], source="rules")
