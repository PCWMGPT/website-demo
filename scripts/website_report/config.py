"""Settings for the weekly website report. Every value comes from environment variables set by the GitHub Actions
workflow (secrets for anything private); nothing is hard-coded. ``settings()`` never holds the Clarity token itself."""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from typing import List, Tuple

logger = logging.getLogger(__name__)

TOKEN_ENV = "CLARITY_API_TOKEN"
ALLOWED_DIMENSIONS = ("Browser", "Device", "Country/Region", "OS", "Source", "Medium", "Campaign", "Channel", "URL")
DEFAULT_DIMENSIONS = ("Channel", "URL", "Source")   # device, browser and country come with the totals; URL = landing pages
DEFAULT_KEY_PAGES = ("contact", "questionnaire", "schedule", "appointment", "consult", "get-started", "intake")
_WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
_EMAIL = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_GUID = re.compile(r"^[0-9a-fA-F-]{36}$")


@dataclass(frozen=True)
class Settings:
    clarity_configured: bool
    site_name: str
    site_url: str
    clarity_project_id: str          # not a secret: it is in the site's own tracking code (js/analytics.js)
    sender: str
    recipients: List[str]
    rejected_recipients: List[str]
    allowed_domains: List[str]
    tenant_id: str                   # Entra tenant of the report app (sign-in with GitHub's OIDC token, no password)
    client_id: str
    storage_account: str             # Azure Blob Storage account holding the daily numbers (private container)
    storage_container: str
    timezone: str
    collect_hour: int                # local time, daily
    report_weekday: int              # 0 = Monday ... 6 = Sunday
    report_hour: int                 # local time
    dimensions: Tuple[str, ...] = field(default_factory=tuple)
    key_pages: Tuple[str, ...] = field(default_factory=tuple)

    @property
    def azure_configured(self) -> bool:
        return bool(self.tenant_id and self.client_id)

    @property
    def can_send(self) -> bool:
        return bool(self.sender and self.recipients and self.azure_configured)


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        value = int(float(_env(name) or default))
    except ValueError:
        logger.warning("%s is not a number; using %s", name, default)
        return default
    return min(max(value, lo), hi)


def emails(raw: str) -> List[str]:
    out: List[str] = []
    for part in re.split(r"[,;\s]+", raw or ""):
        part = part.strip().lower()
        if part and part not in out:
            out.append(part)
    return out


def domain(address: str) -> str:
    return address.rsplit("@", 1)[-1].lower() if "@" in address else ""


def allowed_recipients(addresses: List[str], allowed: List[str]) -> Tuple[List[str], List[str]]:
    ok, rejected = [], []
    for address in addresses:
        if _EMAIL.match(address) and (not allowed or domain(address) in allowed):
            ok.append(address)
        else:
            rejected.append(address)
    return ok, rejected


def settings() -> Settings:
    sender = _env("REPORT_SENDER").lower()
    sender = sender if _EMAIL.match(sender) else ""
    allowed = [d.lstrip("@") for d in emails(_env("REPORT_ALLOWED_DOMAINS"))] or ([domain(sender)] if sender else [])
    recipients, rejected = allowed_recipients(emails(_env("REPORT_RECIPIENTS")), allowed)
    if rejected:
        logger.warning("%d recipient(s) ignored (bad address or outside %s)", len(rejected), allowed)
    dims: List[str] = []
    for name in (_env("REPORT_DIMENSIONS").split(",") if _env("REPORT_DIMENSIONS") else DEFAULT_DIMENSIONS):
        match = next((d for d in ALLOWED_DIMENSIONS if d.lower() == name.strip().lower()), None)
        if match and match not in dims:
            dims.append(match)
    tz = _env("REPORT_TIMEZONE", "America/New_York")
    try:
        from zoneinfo import ZoneInfo

        ZoneInfo(tz)
    except Exception:
        logger.warning("unknown time zone %r; using America/New_York", tz)
        tz = "America/New_York"
    site_url = _env("SITE_URL")
    project = _env("CLARITY_PROJECT_ID")
    account = _env("REPORT_STORAGE_ACCOUNT").lower()
    return Settings(
        clarity_configured=bool(_env(TOKEN_ENV)),
        site_name=_env("SITE_NAME", "the website"),
        site_url=site_url if re.match(r"^https?://[A-Za-z0-9.-]+(/.*)?$", site_url) else "",
        clarity_project_id=project if re.match(r"^[A-Za-z0-9]{4,40}$", project) else "",
        sender=sender,
        recipients=recipients,
        rejected_recipients=rejected,
        allowed_domains=allowed,
        tenant_id=_env("REPORT_TENANT_ID") if _GUID.match(_env("REPORT_TENANT_ID")) else "",
        client_id=_env("REPORT_CLIENT_ID") if _GUID.match(_env("REPORT_CLIENT_ID")) else "",
        storage_account=account if re.match(r"^[a-z0-9]{3,24}$", account) else "",
        storage_container=_env("REPORT_STORAGE_CONTAINER", "website-report").lower(),
        timezone=tz,
        collect_hour=_int("REPORT_COLLECT_HOUR", 18, 0, 23),
        report_weekday=_WEEKDAYS.get(_env("REPORT_WEEKDAY", "sun").lower()[:3], 6),
        report_hour=_int("REPORT_HOUR", 20, 0, 23),
        dimensions=tuple(dims[:5]),   # Clarity allows 10 export calls a project a day: totals + at most 5 breakdowns
        key_pages=tuple(p.strip().lower() for p in (_env("REPORT_KEY_PAGES") or ",".join(DEFAULT_KEY_PAGES)).split(",") if p.strip()),
    )


def clarity_token() -> str:
    return _env(TOKEN_ENV)
