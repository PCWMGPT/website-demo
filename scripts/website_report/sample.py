"""Made-up numbers in Clarity's export shape, for a sample email that shows the layout without calling Clarity.

Two full weeks (so every card shows a week-over-week change), at about the site's real traffic level (around a dozen
visits a day) with small week-to-week moves, so the sample is not mistaken for a big week. The pages are the site's real
pages; every number is invented and the email says so in its subject. Deterministic: the same sample every time."""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, Dict, List

from website_report.snapshot import summarize

PAGES = [  # path, title, weight, pages viewed per visit when people start there, % who leave right away
    ("/", "Pointer Creek Wealth Management — See the Unseen", 34, 1.9, 9),
    ("/about.html", "About Us — Pointer Creek Wealth Management", 12, 2.3, 6),
    ("/services.html", "Services — Pointer Creek Wealth Management", 9, 1.8, 10),
    ("/how-we-work.html", "How We Actually Work — Our Process | Pointer Creek Wealth Management", 7, 2.0, 8),
    ("/who-we-serve.html", "Who We Serve Best — Pointer Creek Wealth Management", 6, 1.7, 11),
    ("/fees-transparency.html", "Fees & Transparency — Pointer Creek Wealth Management", 5, 1.2, 30),
    ("/faq.html", "FAQ — Pointer Creek Wealth Management", 4, 1.5, 12),
    ("/contact.html", "Contact — Pointer Creek Wealth Management", 4, 1.1, 10),
    ("/investment-philosophy.html", "Investment Philosophy — Pointer Creek Wealth Management", 3, 1.6, 9),
    ("/resources.html", "Document & Resource Library — Pointer Creek Wealth Management", 2, 1.5, 10),
]
CHANNELS = [("Direct", 0.46), ("OrganicSearch", 0.36), ("Referral", 0.10), ("Social", 0.05), ("AIPlatform", 0.03)]


def _day(site: str, day: date, scale: float, rng: random.Random):
    visits = max(5, int(round(rng.gauss(11.5 * scale, 2.5))))
    bots = int(round(visits * rng.uniform(0.25, 0.4)))
    weights = [p[2] for p in PAGES]
    landing = {p[0]: 0 for p in PAGES}
    for _ in range(visits):
        landing[rng.choices([p[0] for p in PAGES], weights)[0]] += 1
    views = {path: int(round(landing[path] * pps)) + rng.randint(0, 1) for path, _, _, pps, _ in PAGES}
    totals = [
        {"metricName": "Traffic", "information": [{"totalSessionCount": visits, "totalBotSessionCount": bots,
                                                   "distinctUserCount": int(round(visits * 0.9)), "pagesPerSessionPercentage": 1.7 * scale}]},
        {"metricName": "EngagementTime", "information": [{"totalTime": int(170 * scale), "activeTime": int(100 * scale)}]},
        {"metricName": "ScrollDepth", "information": [{"averageScrollDepth": 52 + 6 * scale}]},
        {"metricName": "QuickbackClick", "information": [{"sessionsWithMetricPercentage": 9 / scale}]},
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
                                                      {"name": "chatgpt.com", "sessionsCount": int(round(visits * 0.03))}]},
    ]
    channel = [{"metricName": "Traffic", "information": [
        {"totalSessionCount": int(round(visits * share)),
         "totalBotSessionCount": 0, "distinctUserCount": int(visits * share), "Channel": name} for name, share in CHANNELS]}]
    url = [{"metricName": "Traffic", "information": [
               {"totalSessionCount": landing[p], "totalBotSessionCount": 0, "pagesPerSessionPercentage": pps, "Url": site + p}
               for p, _, _, pps, _ in PAGES if landing[p]]},
           {"metricName": "QuickbackClick", "information": [
               {"sessionsWithMetricPercentage": q, "Url": site + p} for p, _, _, _, q in PAGES if landing[p]]},
           {"metricName": "EngagementTime", "information": [
               {"totalTime": int(80 * pps * scale), "activeTime": int(50 * pps * scale), "Url": site + p}
               for p, _, _, pps, _ in PAGES if landing[p]]}]
    return summarize(totals, {"Channel": channel, "URL": url}, snapshot_date=day.isoformat())


def fill(store, site_url: str, end: date) -> None:
    """14 days ending ``end``: this week slightly busier than last week (about +5%)."""
    rng = random.Random(20261213)
    site = site_url.rstrip("/") or "https://www.example.com"
    for i in range(13, -1, -1):
        day = end - timedelta(days=i)
        store.save_snapshot(_day(site, day, 1.0 if i >= 7 else 1.05, rng), {})


def sample_changes(end: date) -> List[Dict[str, Any]]:
    return [{"change_id": "sample", "change_date": (end - timedelta(days=5)).isoformat(),
             "description": "Sample: new homepage headline", "page_url": "/"}]
