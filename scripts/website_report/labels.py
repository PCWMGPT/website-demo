"""Plain-English names: traffic channels (with a colour and initials, like the channel badges in TWIPLA-style reports)
and site pages (the page's own title when it can be matched, otherwise a tidy version of its address)."""

from __future__ import annotations

import json
import os
import re
from typing import Dict, Iterable, Mapping, Optional, Sequence, Tuple
from urllib.parse import urlparse

# key -> (short name, initials, colour, explanation)
CHANNELS: Dict[str, Tuple[str, str, str, str]] = {
    "direct": ("Direct", "D", "#5b2dbe", "Typed the address, used a bookmark, or clicked a link in an email or app"),
    "organicsearch": ("Organic search", "OS", "#e8459b", "Found the firm on Google or Bing (unpaid results)"),
    "paidsearch": ("Paid search", "PS", "#c026d3", "Clicked a paid search ad"),
    "referral": ("Other websites", "OR", "#f59e0b", "Clicked a link on another website"),
    "organicsocial": ("Social media", "SM", "#ef4444", "Came from LinkedIn, Facebook and similar"),
    "social": ("Social media", "SM", "#ef4444", "Came from LinkedIn, Facebook and similar"),
    "paidsocial": ("Paid social", "PO", "#f97316", "Clicked a paid social media ad"),
    "email": ("Email", "E", "#3b82f6", "Clicked a link in an email campaign"),
    "aiplatform": ("AI assistants", "AI", "#0ea5e9", "Came from ChatGPT, Copilot, Perplexity and similar"),
    "paidaiplatform": ("Paid AI placements", "PA", "#06b6d4", "Clicked a paid placement in an AI assistant"),
    "other": ("Other / unknown", "O", "#9ca3af", "The visit's origin could not be told (often privacy settings or apps)"),
}
_FALLBACK_COLOURS = ("#64748b", "#14b8a6", "#a855f7", "#84cc16")


def channel(raw: str) -> Tuple[str, str, str, str]:
    key = "".join(ch for ch in str(raw or "").lower() if ch.isalnum())
    if key in CHANNELS:
        return CHANNELS[key]
    name = str(raw or "(not set)")
    return (name, (name[:2] or "?").upper(), _FALLBACK_COLOURS[sum(map(ord, name)) % len(_FALLBACK_COLOURS)], "")


def channel_name(raw: str) -> str:
    return channel(raw)[0]


_STOP = {"the", "a", "an", "and", "of", "for", "to", "we", "us", "our", "your", "page", "html", "index", "en"}


def _words(text: str) -> set:
    return {w[:6] for w in re.findall(r"[a-z0-9]+", str(text or "").lower()) if w not in _STOP and len(w) > 1}


def _clean_title(title: str, site_words: set) -> str:
    """'About Us — Pointer Creek Wealth Management' -> 'About Us' (drops the site-name half of the title)."""
    parts = [p.strip() for p in re.split(r"\s+[—–|\-·:]\s+", str(title or "")) if p.strip()]
    if len(parts) > 1:
        scored = sorted(parts, key=lambda p: len(_words(p) & site_words) / max(1, len(_words(p))))
        return scored[0]
    return parts[0] if parts else ""


def _configured_names() -> Dict[str, str]:
    """REPORT_PAGE_NAMES: optional JSON {"/path": "Name"} for pages whose title cannot be matched."""
    try:
        data = json.loads(os.environ.get("REPORT_PAGE_NAMES") or "{}")
        return {str(k).rstrip("/") or "/": str(v)[:80] for k, v in data.items()} if isinstance(data, dict) else {}
    except ValueError:
        return {}


def page_names(urls: Iterable[str], titles: Sequence[Mapping[str, object]] = (), site_url: str = "", site_name: str = "") -> Dict[str, str]:
    """Friendly name for each URL: a configured name, else the page title that best matches the address, else the
    address made readable ('/who-we-serve' -> 'Who We Serve'). The home page is 'Home'."""
    configured = _configured_names()
    site_words = _words(site_name) | _words(urlparse(site_url).netloc.replace("www.", "")) | {"wealth", "manage"}
    title_words = {}
    for t in titles:
        clean = _clean_title(str(t.get("name") or ""), site_words)
        if clean and not re.search(r"not found|404", clean, re.IGNORECASE):
            title_words[clean] = _words(clean)
    out: Dict[str, str] = {}
    pending = []
    for url in urls:
        parsed = urlparse(str(url or ""))
        path = (parsed.path or "/").rstrip("/") or "/"
        if path in configured:
            out[url] = configured[path]
        elif path in ("/", "/home", "/index.html", "/index.htm", "/index"):
            out[url] = "Home"
        else:
            pending.append((url, path, _words(path.replace("/", " ").replace("-", " ").replace("_", " "))))
    # each title goes to the address it matches best, and to one address only
    pairs = sorted(((len(slug & words) / max(1, len(slug)), len(slug & words), url, title)
                    for url, _, slug in pending for title, words in title_words.items() if slug & words), reverse=True)
    used = set(out.values())
    for _, _, url, title in pairs:
        if url not in out and title not in used:
            out[url], _ = title, used.add(title)
    for url, path, _ in pending:
        if url not in out:
            last = path.rsplit("/", 1)[-1]
            out[url] = re.sub(r"[-_]+", " ", re.sub(r"\.[a-z]+$", "", last)).strip().title() or path
    # two different pages with one name: show the address too ("https://site/about" and "/about" are one page)
    def _path(u: str) -> str:
        path = (urlparse(str(u)).path or "/").rstrip("/") or "/"
        return "/" if path in ("/home", "/index.html", "/index.htm", "/index") else path

    seen: Dict[str, set] = {}
    for url, name in out.items():
        seen.setdefault(name, set()).add(_path(url))
    for url, name in list(out.items()):
        if len(seen[name]) > 1:
            out[url] = f"{name} ({(urlparse(str(url)).path or '/')})"
    return out


def page_name(url: str, site_url: str = "") -> str:
    return page_names([url], site_url=site_url).get(url, str(url))
