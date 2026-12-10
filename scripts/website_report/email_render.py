"""The weekly email, laid out like a TWIPLA-style analytics report: headline cards with week-over-week change, traffic by
channel (donut + coloured bars), pages with friendly names, where visits start (traction vs leaving), form pages, devices,
site health and website changes. Email-safe HTML: tables and inline styles (Outlook), charts as inline
PNG (``cid:``) with a table-bar fallback. Every value is escaped: page names and referrers come from the internet."""

from __future__ import annotations

from datetime import date
from html import escape
from typing import Any, Dict, List, Mapping, Optional, Sequence

from website_report.charts import donut
from website_report.compare import HEALTH_KEYS, KPI_KEYS, METRIC_BY_KEY, pct_change
from website_report.labels import channel
from website_report.narrative import Narrative, fmt

INK, MUTED, LINE, BG, CARD = "#1f2937", "#6b7280", "#e5e7eb", "#f4f5fb", "#ffffff"
NAVY, ACCENT, GREEN, RED, AMBER, GREY = "#1e1b4b", "#5b2dbe", "#15803d", "#dc2626", "#b45309", "#9ca3af"
FONT = "Segoe UI,Helvetica,Arial,sans-serif"
DONUT_CID = "channels-donut"


def _host(url: str) -> str:
    from urllib.parse import urlparse

    return (urlparse(url).netloc or url).lower().removeprefix("www.")


def _date(iso: str) -> str:
    """MM/DD/YYYY."""
    d = date.fromisoformat(str(iso)[:10])
    return f"{d:%m/%d/%Y}"


SMALL_BASE = 10   # under this many last week, a percentage exaggerates (2 -> 9 is "+350%"): show the difference instead


def _change(cur: Optional[float], prev: Optional[float], better: Optional[str], *, first: bool, small: bool = False,
            count: bool = False) -> str:
    size = "12px" if small else "13px"
    if first:
        return "" if small else f'<span style="color:{MUTED};font-size:{size};">first week</span>'
    if count and cur is not None and prev is not None and 0 < prev < SMALL_BASE:
        diff = cur - prev
        if abs(diff) < 0.05:
            return f'<span style="color:{MUTED};font-size:{size};">no change</span>'
        up = diff > 0
        color = MUTED if better is None else (GREEN if up == (better == "up") else RED)
        text = f"{abs(diff):.0f}" if abs(diff - round(diff)) < 0.05 else f"{abs(diff):.1f}"
        return f'<span style="color:{color};font-size:{size};font-weight:600;">{"▲ +" if up else "▼ −"}{text}</span>'
    pct = pct_change(cur, prev)
    if pct is None:
        if cur and not prev:
            return f'<span style="color:{GREEN if better == "up" else MUTED};font-size:{size};">new</span>'
        return f'<span style="color:{MUTED};font-size:{size};">–</span>'
    if abs(pct) < 0.5:
        return f'<span style="color:{MUTED};font-size:{size};">no change</span>'
    up = pct > 0
    color = MUTED if better is None else (GREEN if up == (better == "up") else RED)
    return f'<span style="color:{color};font-size:{size};font-weight:600;">{"▲" if up else "▼"} {abs(pct):.1f}%</span>'


def same_site(url: str, site_url: str) -> bool:
    """Only the firm's own pages become links: Clarity data can contain made-up addresses."""
    from urllib.parse import urlparse

    if not site_url:
        return False
    u, site = urlparse(str(url or "")), urlparse(site_url)
    host = lambda h: (h or "").lower().removeprefix("www.")
    return u.scheme in ("http", "https") and bool(u.netloc) and host(u.netloc) == host(site.netloc)


def _link(text: str, url: str, site_url: str, color: str = INK) -> str:
    if not same_site(url, site_url):
        return escape(text)
    return f'<a href="{escape(url, quote=True)}" style="color:{color};text-decoration:none;border-bottom:1px solid {LINE};">{escape(text)}</a>'


def _button(text: str, url: str, solid: bool) -> str:
    style = (f"background:{ACCENT};color:#ffffff;border:1px solid {ACCENT};" if solid
             else f"background:#ffffff;color:{ACCENT};border:1px solid {ACCENT};")
    return (f'<a href="{escape(url, quote=True)}" style="{style}display:inline-block;padding:8px 14px;border-radius:6px;'
            f'font-size:13px;font-weight:600;text-decoration:none;margin:0 8px 0 0;">{escape(text)}</a>')


def _section(title: str, body: str, subtitle: str = "") -> str:
    sub = f'<div style="color:{MUTED};font-size:12px;margin:2px 0 0 0;">{escape(subtitle)}</div>' if subtitle else ""
    return (f'<tr><td style="padding:0 0 16px 0;"><table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
            f'style="background:{CARD};border:1px solid {LINE};border-radius:10px;"><tr><td style="padding:18px 20px;">'
            f'<div style="font-size:16px;font-weight:700;color:{INK};">{escape(title)}</div>{sub}'
            f'<div style="margin-top:12px;">{body}</div></td></tr></table></td></tr>')


def _bar(share: float, color: str, height: int = 8) -> str:
    pct = max(0.0, min(100.0, share))
    filled = f'<td style="width:{pct:.1f}%;background:{color};height:{height}px;line-height:{height}px;font-size:0;border-radius:4px;">&nbsp;</td>' if pct >= 0.5 else ""
    return (f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#eef0f6;border-radius:4px;">'
            f'<tr>{filled}<td style="height:{height}px;line-height:{height}px;font-size:0;">&nbsp;</td></tr></table>')


def _badge(initials: str, color: str) -> str:
    return (f'<table role="presentation" cellspacing="0" cellpadding="0"><tr><td align="center" valign="middle" '
            f'style="width:30px;height:30px;border-radius:15px;background:{color}1f;color:{color};font-size:11px;font-weight:700;">'
            f'{escape(initials)}</td></tr></table>')


def _pill(text: str, color: str) -> str:
    return (f'<span style="display:inline-block;padding:2px 8px;border-radius:10px;background:{color}1a;color:{color};'
            f'font-size:11px;font-weight:600;white-space:nowrap;">{escape(text)}</span>')


def _kpis(current, previous, first: bool) -> str:
    cells, rows = [], []
    for key in KPI_KEYS:
        m = METRIC_BY_KEY[key]
        cur, prev = current.totals.get(key), previous.totals.get(key)
        if not first and current.days != previous.days and m["kind"] == "count":
            cur, prev = current.per_day.get(key), previous.per_day.get(key)
        cells.append(
            f'<td width="25%" valign="top" style="padding:6px;"><table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
            f'style="background:{CARD};border:1px solid {LINE};border-radius:10px;"><tr><td style="padding:14px 14px 12px 14px;">'
            f'<div style="font-size:11px;letter-spacing:.3px;text-transform:uppercase;color:{MUTED};height:28px;">{escape(m["label"])}</div>'
            f'<div style="font-size:26px;font-weight:700;color:{INK};margin:4px 0 2px 0;">{escape(fmt(cur, m["kind"]))}</div>'
            f'<div>{_change(cur, prev, m["better"], first=first, count=m["kind"] == "count")}</div>'
            f'<div style="font-size:11px;color:{MUTED};margin-top:2px;">{"" if first else "last week " + escape(fmt(prev, m["kind"]))}</div>'
            f'</td></tr></table></td>')
    for i in range(0, len(cells), 4):
        rows.append("<tr>" + "".join(cells[i:i + 4]) + "</tr>")
    return f'<tr><td style="padding:0 0 10px 0;"><table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin:0 -6px;">{"".join(rows)}</table></td></tr>'


def _channels(current, previous, first: bool, images: Dict[str, bytes]) -> str:
    chans = [c for c in current.channels if c.get("sessions")]
    if not chans:
        return ""
    total = sum(c["sessions"] for c in chans)
    before = {c["name"]: c["sessions"] for c in previous.channels}
    headline_total = current.totals.get("sessions")
    shown = int(headline_total) if headline_total is not None else total   # match the Visits card
    prev_total = previous.totals.get("sessions") if headline_total is not None else (sum(before.values()) if before else None)
    gap_note = ""
    if headline_total and abs(total - headline_total) > max(2, 0.1 * headline_total):
        gap_note = (f'<div style="font-size:11px;color:{MUTED};margin-top:8px;">The channel rows add up to {total:,} because Clarity '
                    f'counts its channel breakdown separately from the total; the shares are what matter.</div>')
    png = donut([(channel(c["name"])[2], c["sessions"]) for c in chans])
    left = (f'<div style="font-size:34px;font-weight:700;color:{INK};">{shown:,}</div>'
            f'<div style="font-size:12px;color:{MUTED};">visits</div>'
            f'<div style="margin:2px 0 10px 0;">{_change(total, prev_total, "up", first=first or not prev_total)}</div>')
    if png:
        images[DONUT_CID] = png
        left += f'<img src="cid:{DONUT_CID}" width="170" height="170" alt="Visits by channel" style="display:block;border:0;">'
    rows = ""
    for c in chans:
        name, initials, color, explain = channel(c["name"])
        share = c["sessions"] / total * 100 if total else 0
        rows += (f'<tr><td width="38" valign="middle" style="padding:7px 0;">{_badge(initials, color)}</td>'
                 f'<td valign="middle" style="padding:7px 8px 7px 0;"><div style="font-size:13px;font-weight:600;color:{INK};">{escape(name)}</div>'
                 f'<div>{_change(c["sessions"], before.get(c["name"]), "up", first=first, small=True, count=True)}</div></td>'
                 f'<td width="38%" valign="middle" style="padding:7px 10px 7px 0;">{_bar(share, color)}</td>'
                 f'<td width="70" align="right" valign="middle" style="padding:7px 0;"><div style="font-size:13px;font-weight:600;color:{INK};">{share:.1f}%</div>'
                 f'<div style="font-size:11px;color:{MUTED};">{c["sessions"]:,} visits</div></td></tr>')
    body = (f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr>'
            f'<td width="190" valign="top" align="center" style="padding-right:16px;">{left}</td>'
            f'<td valign="middle"><table role="presentation" width="100%" cellspacing="0" cellpadding="0">{rows}</table>{gap_note}</td></tr></table>')
    return _section("Where visitors came from", body)


def _bullets(items: Sequence[str]) -> str:
    return "".join(f'<div style="padding:5px 0 5px 14px;border-left:3px solid {LINE};margin:0 0 8px 0;font-size:14px;color:{INK};">{escape(t)}</div>'
                   for t in items)


def _top_pages(pages, names, first: bool, site_url: str = "") -> str:
    pages = [p for p in pages if p.get("count")]
    if not pages:
        return ""
    top = max(p["count"] for p in pages)
    rows = ""
    for p in pages[:8]:
        rows += (f'<tr><td style="padding:7px 10px 7px 0;font-size:13px;color:{INK};">{_link(names.get(p["name"], p["name"]), p["name"], site_url)}'
                 + (f' {_pill("new", ACCENT)}' if p.get("new") else "") + '</td>'
                 f'<td width="34%" valign="middle" style="padding:7px 10px 7px 0;">{_bar(p["count"] / top * 100, ACCENT)}</td>'
                 f'<td width="54" align="right" style="padding:7px 8px 7px 0;font-size:13px;font-weight:600;color:{INK};">{p["count"]:,}</td>'
                 f'<td width="70" align="right" style="padding:7px 0;">{_change(p["count"], p.get("previous"), "up", first=first, small=True, count=True)}</td></tr>')
    return _section("Most viewed pages", f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0">{rows}</table>')


_VERDICT = {"traction": ("Getting traction", GREEN), "leaving": ("People leave", RED), "ok": ("OK", MUTED),
            "few": ("Few visits", GREY)}


def _landing(landing, names, site_url: str = "") -> str:
    landing = [p for p in landing or [] if p.get("sessions")]
    if not landing:
        return ""
    head = "".join(f'<td align="{a}" style="padding:0 6px 6px 0;font-size:11px;color:{MUTED};text-transform:uppercase;">{h}</td>'
                   for h, a in (("Page", "left"), ("Visits", "right"), ("Pages viewed", "right"), ("Time", "right"), ("", "right")))
    rows = ""
    for p in landing[:6]:
        label, color = _VERDICT[p.get("verdict") or "ok"]
        rows += (f'<tr><td style="padding:7px 6px 7px 0;border-top:1px solid {LINE};font-size:13px;color:{INK};">{_link(names.get(p["name"], p["name"]), p["name"], site_url)}</td>'
                 f'<td align="right" style="padding:7px 6px;border-top:1px solid {LINE};font-size:13px;font-weight:600;">{p["sessions"]:,}</td>'
                 f'<td align="right" style="padding:7px 6px;border-top:1px solid {LINE};font-size:13px;">{escape(fmt(p.get("pages_per_session"), "ratio"))}</td>'
                 f'<td align="right" style="padding:7px 6px;border-top:1px solid {LINE};font-size:13px;">{escape(fmt(p.get("total_time"), "seconds"))}</td>'
                 f'<td align="right" style="padding:7px 0;border-top:1px solid {LINE};">{_pill(label, color)}</td></tr>')
    return _section("First page people landed on", f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr>{head}</tr>{rows}</table>')


def _split(devices, countries) -> str:
    def block(title, items, color):
        items = [i for i in items or [] if i.get("count")]
        if not items:
            return ""
        total = sum(i["count"] for i in items)
        rows = "".join(f'<tr><td style="padding:5px 8px 5px 0;font-size:13px;color:{INK};">{escape(i["name"])}</td>'
                       f'<td width="45%" style="padding:5px 8px 5px 0;">{_bar(i["count"] / total * 100, color)}</td>'
                       f'<td width="44" align="right" style="padding:5px 0;font-size:12px;color:{MUTED};">{i["count"] / total * 100:.0f}%</td></tr>' for i in items)
        return f'<div style="font-size:12px;font-weight:700;color:{MUTED};text-transform:uppercase;margin-bottom:4px;">{title}</div><table role="presentation" width="100%" cellspacing="0" cellpadding="0">{rows}</table>'

    left, right = block("Devices", devices, "#3b82f6"), block("Countries", countries, "#0ea5e9")
    if not (left or right):
        return ""
    body = f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td width="50%" valign="top" style="padding-right:12px;">{left}</td><td width="50%" valign="top" style="padding-left:12px;">{right}</td></tr></table>'
    return _section("Who is visiting", body)


_HEALTH_LIMITS = {"not_found_visits": 1, "quickback_rate": 10, "rage_click_rate": 3, "dead_click_rate": 10, "script_error_rate": 2}


def _health(current) -> str:
    rows = ""
    for key in HEALTH_KEYS:
        m, value = METRIC_BY_KEY[key], current.totals.get(key)
        if value is None:
            continue
        bad = value < 40 if key == "scroll_depth" else value >= _HEALTH_LIMITS.get(key, 10 ** 9)
        mark = _pill("Fix", AMBER) if bad else _pill("OK", GREEN)
        rows += (f'<tr><td style="padding:7px 8px 7px 0;border-top:1px solid {LINE};font-size:13px;color:{INK};">{escape(m["label"])}</td>'
                 f'<td width="70" align="right" style="padding:7px 8px;border-top:1px solid {LINE};font-size:13px;font-weight:600;">{escape(fmt(value, m["kind"]))}</td>'
                 f'<td width="100" align="right" style="padding:7px 0;border-top:1px solid {LINE};">{mark}</td></tr>')
    return _section("Site health", f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0">{rows}</table>') if rows else ""


def _impacts(impacts, names) -> str:
    if not impacts:
        return ""
    body = ""
    for i in impacts:
        page = f' · {escape(names.get(i["page_url"], i["page_url"]))}' if i.get("page_url") else ""
        body += f'<div style="font-size:14px;font-weight:600;color:{INK};margin:10px 0 4px 0;">{escape(_date(i["change_date"]))}: {escape(i["description"])}{page}</div>'
        if i["status"] == "too_early":
            body += f'<div style="font-size:13px;color:{MUTED};">Too early to judge: {i["days_after"]} day(s) of data since the change. Next week will show it.</div>'
        elif i["status"] == "no_before_data":
            body += f'<div style="font-size:13px;color:{MUTED};">No data from before this change, so it cannot be compared.</div>'
        else:
            for r in i["metrics"]:
                if r["key"] not in KPI_KEYS or r.get("current") is None or r.get("previous") is None:
                    continue
                unit = " a day" if r.get("basis") == "per_day" else ""
                body += (f'<div style="font-size:13px;padding:2px 0;color:{INK};">{escape(r["label"])}: {escape(fmt(r["previous"], r["kind"]))}{unit} → '
                         f'<strong>{escape(fmt(r["current"], r["kind"]))}{unit}</strong> &nbsp;{_change(r["current"], r["previous"], METRIC_BY_KEY[r["key"]]["better"], first=False, small=True, count=r["kind"] == "count")}</div>')
    return _section("Did our website changes work?", body, "Per day, before vs after")


def render(*, site_name: str, site_url: str, current, previous, rows, pages, impacts, narrative: Narrative,
           latest: Mapping[str, Any], warnings: Sequence[str] = (), names: Optional[Dict[str, str]] = None,
           key_fragments: Sequence[str] = (), clarity_project_id: str = "") -> Dict[str, Any]:
    names = names or {}
    first = previous.days == 0
    period = f"{_date(current.start)} - {_date(current.end)}"
    subject = f"{site_name}: weekly website report, {period}"
    images: Dict[str, bytes] = {}
    header = (f'<tr><td style="padding:0 0 16px 0;"><table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
              f'style="background:{NAVY};border-radius:10px;"><tr><td style="padding:20px 22px;">'
              f'<div style="font-size:12px;letter-spacing:.6px;text-transform:uppercase;color:#c7d2fe;">Weekly website report</div>'
              f'<div style="font-size:22px;font-weight:700;color:#ffffff;margin:4px 0;">'
              + (f'<a href="{escape(site_url, quote=True)}" style="color:#ffffff;text-decoration:none;">{escape(site_name)}</a>' if site_url else escape(site_name))
              + (f' <a href="{escape(site_url, quote=True)}" style="font-size:13px;font-weight:400;color:#c7d2fe;text-decoration:none;">{escape(_host(site_url))} ↗</a>' if site_url else "")
              + '</div>'
              f'<div style="font-size:13px;color:#c7d2fe;">{escape(period)}'
              + ("" if first else f' &nbsp;·&nbsp; compared with {escape(_date(previous.start))} - {escape(_date(previous.end))}') + '</div>'
              f'</td></tr></table></td></tr>')
    buttons = ""
    if site_url:
        buttons += _button("Visit website", site_url, solid=True)
    if clarity_project_id:
        buttons += _button("Open Clarity dashboard", f"https://clarity.microsoft.com/projects/view/{clarity_project_id}/dashboard", solid=False)
    buttons_row = f'<tr><td style="padding:0 0 16px 0;">{buttons}</td></tr>' if buttons else ""
    highlights = (narrative.what_changed + narrative.what_it_means)[:4]
    story = _bullets(highlights) if highlights else ""
    footer = (f'<tr><td style="padding:4px 4px 0 4px;font-size:11px;color:{MUTED};line-height:1.5;">'
              + "".join(f"{escape(w)} " for w in warnings)
              + 'Data: Microsoft Clarity. Bots are not counted in any other number.</td></tr>')
    sections = [header, buttons_row, _kpis(current, previous, first), _section("Highlights", story) if story else "",
                _channels(current, previous, first, images), _top_pages(pages, names, first, site_url), _landing(current.landing_pages, names, site_url),
                _impacts(impacts, names), _split(current.devices, current.countries), _health(current), footer]
    html = (f'<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"></head>'
            f'<body style="margin:0;padding:0;background:{BG};">'
            f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:{BG};"><tr><td align="center" style="padding:24px 12px;">'
            f'<table role="presentation" width="680" cellspacing="0" cellpadding="0" style="max-width:680px;width:100%;font-family:{FONT};color:{INK};line-height:1.45;">'
            f'{"".join(sections)}</table></td></tr></table></body></html>')
    return {"subject": subject, "html": html, "images": images}


def inline_images_for_preview(html: str, images: Mapping[str, bytes]) -> str:
    """Browsers cannot resolve cid: links; the preview embeds the charts as data URIs instead."""
    import base64

    for cid, data in images.items():
        html = html.replace(f"cid:{cid}", "data:image/png;base64," + base64.b64encode(data).decode("ascii"))
    return html
