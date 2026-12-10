"""Collect a daily Clarity snapshot, build the weekly email, send it, and decide what a scheduled run should do.

This repository and its Actions logs are public, so nothing here logs a website number, a page, or an email address:
only what was done ("snapshot saved", "sent to 2 recipients")."""

from __future__ import annotations

import json
import logging
import pathlib
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from website_report.clarity_client import ClarityClient, ClarityError
from website_report.compare import change_impacts, compare, key_page_views, page_changes, summarize_period, window
from website_report.config import Settings
from website_report.email_render import render
from website_report.labels import page_names
from website_report.narrative import build_facts, rules_narrative
from website_report.snapshot import summarize

logger = logging.getLogger(__name__)

CHANGES_FILE = pathlib.Path(__file__).resolve().parent / "site_changes.json"


def local_now(cfg: Settings, now: Optional[datetime] = None) -> datetime:
    from zoneinfo import ZoneInfo

    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(ZoneInfo(cfg.timezone))


def site_changes(path: pathlib.Path = CHANGES_FILE) -> List[Dict[str, Any]]:
    """The website change log kept in this repository (site_changes.json), so the email can show before/after."""
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return []
    out = []
    for i, item in enumerate(data if isinstance(data, list) else []):
        if isinstance(item, dict) and item.get("date") and item.get("description"):
            out.append({"change_id": str(i), "change_date": str(item["date"])[:10],
                        "description": " ".join(str(item["description"]).split())[:600],
                        "page_url": " ".join(str(item.get("page") or "").split())[:600]})
    return out


def collect(cfg: Settings, *, store, day: date, client: Optional[ClarityClient] = None) -> Dict[str, Any]:
    """One snapshot: the last 24 hours, labelled ``day``. 1 + len(dimensions) Clarity calls."""
    client = client or ClarityClient()
    totals = client.live_insights(1)
    breakdowns: Dict[str, Any] = {}
    errors: Dict[str, str] = {}
    for dim in cfg.dimensions:
        try:
            breakdowns[dim] = client.live_insights(1, [dim])
        except ClarityError as exc:
            errors[dim] = str(exc)
            if exc.status in (401, 403, 429):
                break
    summary = summarize(totals, breakdowns, snapshot_date=day.isoformat(), days=1)
    store.save_snapshot(summary, {"totals": totals, "breakdowns": breakdowns})
    logger.info("snapshot saved for %s (%d Clarity calls%s)", day, client.calls,
                f", {len(errors)} breakdown(s) missing" if errors else "")
    return {"date": day.isoformat(), "clarity_calls": client.calls, "missing": sorted(errors)}


def build_report(cfg: Settings, *, store, end: date, changes: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    snaps = store.snapshots()
    for snap in snaps:
        snap["key_page_views"] = key_page_views(snap, cfg.key_pages)
    start, prev_end = end - timedelta(days=6), end - timedelta(days=7)
    cur_snaps, prev_snaps = window(snaps, end, 7), window(snaps, prev_end, 7)
    current = summarize_period(cur_snaps, start, end)
    previous = summarize_period(prev_snaps, prev_end - timedelta(days=6), prev_end)
    rows = compare(current, previous)
    pages = page_changes(current, previous)
    impacts = change_impacts(snaps, site_changes() if changes is None else changes, end)
    latest = cur_snaps[-1] if cur_snaps else {}
    urls = {p["name"] for p in current.top_pages + previous.top_pages + (current.landing_pages or [])} | {
        i["page_url"] for i in impacts if i.get("page_url")}
    names = page_names(urls, (current.page_titles or []) + (previous.page_titles or []), cfg.site_url, cfg.site_name)
    facts = build_facts(site_name=cfg.site_name, site_url=cfg.site_url, current=current, previous=previous, rows=rows, pages=pages,
                        impacts=impacts, latest=latest, names=names, key_fragments=cfg.key_pages)
    narrative = rules_narrative(facts, rows, impacts, pages)
    warnings: List[str] = []
    if 0 < current.days < 7:
        first_day, last_day = date.fromisoformat(cur_snaps[0]["date"]), date.fromisoformat(cur_snaps[-1]["date"])
        span = f"{first_day:%m/%d/%Y}" + ("" if first_day == last_day else f" - {last_day:%m/%d/%Y}")
        warnings.append(f"Partial week: {current.days} of 7 days of data ({span}).")
    if previous.days and previous.days != current.days:
        warnings.append("Weeks have different days of data, so counts are compared per day.")
    email = render(site_name=cfg.site_name, site_url=cfg.site_url, current=current, previous=previous, rows=rows, pages=pages,
                   impacts=impacts, narrative=narrative, latest=latest, warnings=warnings, names=names, key_fragments=cfg.key_pages,
                   clarity_project_id=cfg.clarity_project_id)
    return {**email, "narrative": narrative.to_dict(), "facts": facts, "period_start": current.start, "period_end": current.end,
            "days": current.days}


def send_report(cfg: Settings, *, store, end: date, report_id: str, mailer, recipients: Optional[List[str]] = None,
                subject_prefix: str = "", record: bool = True, **build_kwargs: Any) -> Dict[str, Any]:
    recipients = list(recipients if recipients is not None else cfg.recipients)
    report = build_report(cfg, store=store, end=end, **build_kwargs)
    subject = f"{subject_prefix}{report['subject']}"
    info = {"period_start": report["period_start"], "period_end": report["period_end"], "recipients": len(recipients)}
    if not report["days"]:
        if record:
            store.record_report(report_id, status="no_data", **info)
        logger.warning("no data stored for the week ending %s; nothing sent", end)
        return {"report_id": report_id, "status": "no_data"}
    try:
        mailer.send(subject=subject, html=report["html"], recipients=recipients, images=report.get("images") or {})
    except Exception as exc:   # MailError, or a sign-in error
        if record:
            store.record_report(report_id, status="failed", error=str(exc)[:300], **info)
        logger.error("weekly email failed: %s", exc)
        return {"report_id": report_id, "status": "failed", "error": str(exc)}
    if record:
        store.record_report(report_id, status="sent", sent_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **info)
    logger.info("report %s sent to %d recipient(s)", report_id, len(recipients))
    return {"report_id": report_id, "status": "sent", "recipients": len(recipients)}


def due_report_end(cfg: Settings, here: datetime) -> Optional[date]:
    """The last day of the week to send now, or None. Sunday from the report hour; until 6 AM Monday as a grace period,
    because GitHub's scheduled runs can start late."""
    if here.weekday() == cfg.report_weekday and here.hour >= cfg.report_hour:
        return here.date()
    if here.weekday() == (cfg.report_weekday + 1) % 7 and here.hour < 6:
        return here.date() - timedelta(days=1)
    return None


def tick(cfg: Settings, *, store, mailer=None, client: Optional[ClarityClient] = None, now: Optional[datetime] = None,
         **build_kwargs: Any) -> List[Dict[str, Any]]:
    """One scheduled run. Safe to repeat: each day is collected once and each week's email is sent once."""
    here = local_now(cfg, now)
    today = here.date()
    actions: List[Dict[str, Any]] = []
    end = due_report_end(cfg, here)
    needs_today = cfg.clarity_configured and not store.has_snapshot(today.isoformat()) and (
        here.hour >= cfg.collect_hour or end == today)
    if needs_today:
        try:
            actions.append({"collect": collect(cfg, store=store, day=today, client=client)})
        except ClarityError as exc:
            logger.error("daily collection failed: %s", exc)
            actions.append({"collect": {"date": today.isoformat(), "error": str(exc)}})
    if end is not None:
        report_id = f"weekly-{end.isoformat()}"
        done = store.report(report_id)
        if done and done.get("status") in ("sent", "no_data"):
            logger.info("report %s already handled", report_id)
        elif not cfg.can_send:
            logger.error("weekly email not sent: sender, recipients or Azure sign-in settings are missing")
            actions.append({"report": {"report_id": report_id, "status": "not_configured"}})
        else:
            actions.append({"report": send_report(cfg, store=store, end=end, report_id=report_id, mailer=mailer, **build_kwargs)})
    if not actions:
        logger.info("nothing to do at %s %s", here.strftime("%a %H:%M"), cfg.timezone)
    return actions
