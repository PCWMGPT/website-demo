"""Made-up numbers in Clarity's export shape, for a sample email that shows the layout without calling Clarity.

Two full weeks (so every card shows a week-over-week change). The pages are the site's real pages; every number is
invented and the email says so in its subject. Deterministic: the same sample every time."""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, Dict, List

from website_report.snapshot import summarize

PAGES = [  # path, title, weight, pages viewed per visit when people start there, % who leave right away
    ("/", "Pointer Creek Wealth Management — See the Unseen", 30, 2.6, 6),
    ("/about.html", "About Us — Pointer Creek Wealth Management", 12, 3.1, 4),
    ("/services.html", "Services — Pointer Creek Wealth Management", 10, 2.4, 8),
    ("/how-we-work.html", "How We Actually Work — Our Process | Pointer Creek Wealth Management", 8, 2.9, 5),
    ("/who-we-serve.html", "Who We Serve Best — Pointer Creek Wealth Management", 7, 2.2, 9),
    ("/fees-transparency.html", "Fees & Transparency — Pointer Creek Wealth Management", 6, 1.3, 31),
    ("/faq.html", "FAQ — Pointer Creek Wealth Management", 5, 1.8, 12),
    ("/contact.html", "Contact — Pointer Creek Wealth Management", 5, 1.4, 10),
    ("/investment-philosophy.html", "Investment Philosophy — Pointer Creek Wealth Management", 4, 2.0, 7),
    ("/resources.html", "Document & Resource Library — Pointer Creek Wealth Management", 3, 1.9, 9),
]
CHANNELS = [("OrganicSearch", 0.45), ("Direct", 0.30), ("Referral", 0.12), ("AIPlatform", 0.08), ("Social", 0.05)]


def _day(site: str, day: date, scale: float, rng: random.Random):
    visits = max(4, int(rng.gauss(26 * scale, 4)))
    bots = int(visits * rng.uniform(0.25, 0.4))
    weights = [p[2] for p in PAGES]
    landing = {p[0]: 0 for p in PAGES}
    for _ in range(visits):
        landing[rng.choices([p[0] for p in PAGES], weights)[0]] += 1
    views = {path: int(landing[path] * pps + rng.randint(0, 2)) for path, _, _, pps, _ in PAGES}
    totals = [
        {"metricName": "Traffic", "information": [{"totalSessionCount": visits, "totalBotSessionCount": bots,
                                                   "distinctUserCount": int(visits * 0.86), "pagesPerSessionPercentage": 2.4 * scale}]},
        {"metricName": "EngagementTime", "information": [{"totalTime": int(150 * scale), "activeTime": int(95 * scale)}]},
        {"metricName": "ScrollDepth", "information": [{"averageScrollDepth": 55 + 8 * scale}]},
        {"metricName": "QuickbackClick", "information": [{"sessionsWithMetricPercentage": 11 / scale}]},
        {"metricName": "RageClickCount", "information": [{"sessionsWithMetricPercentage": 0.8}]},
        {"metricName": "DeadClickCount", "information": [{"sessionsWithMetricPercentage": 6.5}]},
        {"metricName": "ScriptErrorCount", "information": [{"sessionsWithMetricPercentage": 0}]},
        {"metricName": "Device", "information": [{"name": "PC", "sessionsCount": int(visits * 0.62)},
                                                 {"name": "Mobile", "sessionsCount": int(visits * 0.35)},
                                                 {"name": "Tablet", "sessionsCount": int(visits * 0.03)}]},
        {"metricName": "Country", "information": [{"name": "United States", "sessionsCount": int(visits * 0.88)},
                                                  {"name": "Canada", "sessionsCount": int(visits * 0.05)},
                                                  {"name": "United Kingdom", "sessionsCount": int(visits * 0.03)}]},
        {"metricName": "PageTitle", "information": [{"name": t, "sessionsCount": views[p]} for p, t, *_ in PAGES]
            + [{"name": "Page Not Found — Pointer Creek Wealth Management", "sessionsCount": rng.randint(0, 1)}]},
        {"metricName": "PopularPages", "information": [{"url": site + p, "visitsCount": views[p]} for p, *_ in PAGES]},
        {"metricName": "ReferrerUrl", "information": [{"name": "www.google.com", "sessionsCount": int(visits * 0.4)},
                                                      {"name": "chatgpt.com", "sessionsCount": int(visits * 0.06)}]},
    ]
    channel = [{"metricName": "Traffic", "information": [
        {"totalSessionCount": max(0, int(visits * share * (1.6 if name == "AIPlatform" and scale > 1 else 1))),
         "totalBotSessionCount": 0, "distinctUserCount": int(visits * share), "Channel": name} for name, share in CHANNELS]}]
    url = [{"metricName": "Traffic", "information": [
               {"totalSessionCount": landing[p], "totalBotSessionCount": 0, "pagesPerSessionPercentage": pps, "Url": site + p}
               for p, _, _, pps, _ in PAGES if landing[p]]},
           {"metricName": "QuickbackClick", "information": [
               {"sessionsWithMetricPercentage": q, "Url": site + p} for p, _, _, _, q in PAGES if landing[p]]},
           {"metricName": "EngagementTime", "information": [
               {"totalTime": int(70 * pps * scale), "activeTime": int(45 * pps * scale), "Url": site + p}
               for p, _, _, pps, _ in PAGES if landing[p]]}]
    return summarize(totals, {"Channel": channel, "URL": url}, snapshot_date=day.isoformat())


def fill(store, site_url: str, end: date) -> None:
    """14 days ending ``end``: last week a little quieter than this week."""
    rng = random.Random(20261213)
    site = site_url.rstrip("/") or "https://www.example.com"
    for i in range(13, -1, -1):
        day = end - timedelta(days=i)
        store.save_snapshot(_day(site, day, 1.0 if i >= 7 else 1.18, rng), {})


def sample_changes(end: date) -> List[Dict[str, Any]]:
    return [{"change_id": "sample", "change_date": (end - timedelta(days=5)).isoformat(),
             "description": "Sample: new homepage headline", "page_url": "/"}]
