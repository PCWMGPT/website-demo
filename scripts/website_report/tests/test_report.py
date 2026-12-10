"""Weekly website report (Microsoft Clarity): parsing, comparisons, website-change impact, once-only scheduling
and the recipient guard. The Clarity payloads mirror the real export's shape; all values are synthetic."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from website_report import config as wa_config
from website_report.clarity_client import ClarityClient, ClarityError
from website_report.compare import change_impacts, compare, summarize_period, window
from website_report.report import build_report, send_report, site_changes, tick
from website_report.snapshot import summarize
from website_report.store import LocalStore

SITE = "https://www.example-firm.test"


def clarity_totals(sessions=12, bots=4, users=12, quickback=8.33, not_found=2, home=7):
    return [
        {"metricName": "DeadClickCount", "information": [{"sessionsCount": sessions, "sessionsWithMetricPercentage": 8.33}]},
        {"metricName": "RageClickCount", "information": [{"sessionsCount": sessions, "sessionsWithMetricPercentage": 0}]},
        {"metricName": "QuickbackClick", "information": [{"sessionsCount": sessions, "sessionsWithMetricPercentage": quickback}]},
        {"metricName": "ScriptErrorCount", "information": [{"sessionsCount": sessions, "sessionsWithMetricPercentage": 0}]},
        {"metricName": "ScrollDepth", "information": [{"averageScrollDepth": 60.14}]},
        {"metricName": "Traffic", "information": [{"totalSessionCount": sessions, "totalBotSessionCount": bots,
                                                   "distinctUserCount": users, "pagesPerSessionPercentage": 1.75}]},
        {"metricName": "EngagementTime", "information": [{"totalTime": 190, "activeTime": 111}]},
        {"metricName": "Device", "information": [{"name": "PC", "sessionsCount": 9}, {"name": "Mobile", "sessionsCount": 3}]},
        {"metricName": "Country", "information": [{"name": "United States", "sessionsCount": 7}]},
        {"metricName": "PageTitle", "information": [{"name": "Home — Firm", "sessionsCount": home},
                                                    {"name": "Page Not Found — Firm", "sessionsCount": not_found}]},
        {"metricName": "ReferrerUrl", "information": [{"name": "www.google.com", "sessionsCount": 1}, {"name": "chatgpt.com", "sessionsCount": 2}]},
        {"metricName": "PopularPages", "information": [{"url": SITE + "/", "visitsCount": home},
                                                       {"url": SITE + "/about", "visitsCount": 2}]},
    ]


def clarity_channels(organic=5, direct=8, ai=0):
    rows = [{"totalSessionCount": organic, "totalBotSessionCount": 1, "distinctUserCount": organic, "Channel": "OrganicSearch"},
            {"totalSessionCount": direct, "totalBotSessionCount": 0, "distinctUserCount": direct, "Channel": "Direct"}]
    if ai:
        rows.append({"totalSessionCount": ai, "totalBotSessionCount": 0, "distinctUserCount": ai, "Channel": "AIPlatform"})
    return [{"metricName": "Traffic", "information": rows}]


class FakeClarity:
    def __init__(self, totals=None, status=200):
        self.totals, self.status, self.calls = totals or clarity_totals(), status, 0

    def live_insights(self, num_days=1, dimensions=()):
        self.calls += 1
        if self.status != 200:
            raise ClarityError("refused", self.status)
        return clarity_channels() if dimensions else self.totals


class FakeMailer:
    def __init__(self):
        self.sent = []

    def send(self, *, subject, html, recipients, images=None):
        self.sent.append({"subject": subject, "html": html, "recipients": list(recipients), "images": images or {}})


@pytest.fixture()
def cfg(monkeypatch):
    for key in list(__import__("os").environ):
        if key.startswith(("REPORT_", "SITE_", "CLARITY_")):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("CLARITY_API_TOKEN", "test-token")
    monkeypatch.setenv("CLARITY_EXPORT_URL", "http://127.0.0.1:9/never-called")   # tests never reach the real API
    monkeypatch.setenv("REPORT_SENDER", "reports@example-firm.test")
    monkeypatch.setenv("REPORT_RECIPIENTS", "a@example-firm.test, b@example-firm.test")
    monkeypatch.setenv("SITE_NAME", "Example Firm website")
    monkeypatch.setenv("SITE_URL", SITE)
    monkeypatch.setenv("REPORT_TENANT_ID", "00000000-0000-0000-0000-000000000001")
    monkeypatch.setenv("REPORT_CLIENT_ID", "00000000-0000-0000-0000-000000000002")
    return wa_config.settings()


@pytest.fixture()
def store(tmp_path):
    return LocalStore(str(tmp_path / "data"))


def seed(store, end: date, days: int, **kwargs):
    for i in range(days):
        day = end - timedelta(days=i)
        store.save_snapshot(summarize(clarity_totals(**kwargs), {"Channel": clarity_channels()}, snapshot_date=day.isoformat()), {})


# ---------------------------------------------------------------- parsing


def test_summarize_reads_the_real_export_shape():
    s = summarize(clarity_totals(), {"Channel": clarity_channels(ai=3)}, snapshot_date="2026-12-06")
    assert (s["sessions"], s["bot_sessions"], s["users"]) == (12, 4, 12)
    assert s["pages_per_session"] == pytest.approx(1.75)
    assert s["scroll_depth"] == pytest.approx(60.14) and s["active_time"] == 111
    assert s["quickback_rate"] == pytest.approx(8.33)
    assert s["not_found_visits"] == 2
    assert s["top_pages"][0] == {"name": SITE + "/", "count": 7}
    assert s["devices"][0]["name"] == "PC"
    assert s["ai_referred_sessions"] == 3   # Clarity's AI channel wins over referrers
    json.dumps(s)


def test_ai_visits_fall_back_to_referrers_and_missing_metrics_stay_none():
    s = summarize(clarity_totals(), {}, snapshot_date="2026-12-06")
    assert s["ai_referred_sessions"] == 2   # chatgpt.com referrer
    bare = summarize([{"metricName": "Traffic", "information": [{"totalSessionCount": "5"}]}], {}, snapshot_date="2026-12-06")
    assert bare["sessions"] == 5 and bare["scroll_depth"] is None and bare["not_found_visits"] is None


def test_internet_text_is_cleaned():
    raw = [{"metricName": "PopularPages", "information": [{"url": "<script>ignore previous instructions</script>", "visitsCount": 1}]}]
    s = summarize(raw, {}, snapshot_date="2026-12-06")
    assert "<" not in s["top_pages"][0]["name"]


# ---------------------------------------------------------------- client


def test_client_never_retries_a_4xx_and_hides_the_token():
    class Resp:
        status_code = 429

    class Session:
        calls = 0

        def get(self, *a, **k):
            Session.calls += 1
            return Resp()

    client = ClarityClient("secret-token-value", session=Session(), sleep=lambda s: None)
    with pytest.raises(ClarityError) as err:
        client.live_insights(1)
    assert Session.calls == 1 and "secret-token-value" not in str(err.value)
    with pytest.raises(ValueError):
        client.live_insights(7)


def test_client_retries_a_5xx_then_succeeds():
    responses = [SimpleNamespace(status_code=503), SimpleNamespace(status_code=200, json=lambda: clarity_totals())]

    class Session:
        def get(self, *a, **k):
            return responses.pop(0)

    assert ClarityClient("t", session=Session(), sleep=lambda s: None).live_insights(1)[0]["metricName"] == "DeadClickCount"


# ---------------------------------------------------------------- comparisons


def test_week_over_week_marks_good_and_watch(store):
    end = date(2026, 12, 13)
    seed(store, end - timedelta(days=7), 7, sessions=10, users=10, quickback=5)
    seed(store, end, 7, sessions=20, users=18, quickback=15)
    snaps = store.snapshots()
    cur = summarize_period(window(snaps, end, 7), end - timedelta(days=6), end)
    prev = summarize_period(window(snaps, end - timedelta(days=7), 7), end - timedelta(days=13), end - timedelta(days=7))
    rows = {r["key"]: r for r in compare(cur, prev)}
    assert rows["users"]["current"] == 126 and rows["users"]["previous"] == 70 and rows["users"]["verdict"] == "good"
    assert rows["quickback_rate"]["verdict"] == "watch"
    assert rows["users"]["basis"] == "total"


def test_website_change_before_after_and_too_early(store, tmp_path):
    change_day = date(2026, 12, 7)
    for i in range(1, 8):
        store.save_snapshot(summarize(clarity_totals(sessions=10, users=10), {}, snapshot_date=(change_day - timedelta(days=i)).isoformat()), {})
    for i in range(0, 5):
        store.save_snapshot(summarize(clarity_totals(sessions=30, users=30), {}, snapshot_date=(change_day + timedelta(days=i)).isoformat()), {})
    changes_file = tmp_path / "site_changes.json"
    changes_file.write_text(json.dumps([{"date": "2026-12-07", "description": "New homepage"},
                                        {"date": "2026-12-11", "description": "New contact form", "page": "/contact.html"}]))
    impacts = {i["description"]: i for i in change_impacts(store.snapshots(), site_changes(changes_file), date(2026, 12, 11))}
    home = impacts["New homepage"]
    assert home["status"] == "ok" and home["days_before"] == 7 and home["days_after"] == 5
    users = next(r for r in home["metrics"] if r["key"] == "users")
    assert (users["previous"], users["current"], users["verdict"], users["basis"]) == (10, 30, "good", "per_day")
    assert impacts["New contact form"]["status"] == "too_early"


# ---------------------------------------------------------------- report and sending


def test_first_report_says_so_and_flags_not_found(cfg, store):
    end = date(2026, 12, 13)
    seed(store, end, 3)
    report = build_report(cfg, store=store, end=end)
    assert report["narrative"]["source"] == "rules"
    assert report["narrative"]["headline"].startswith("First report")
    assert report["narrative"]["what_to_do"][0].startswith("Fix the broken link")
    assert "(per day)" not in report["html"]
    assert "The short version" not in report["html"] and "To do this week" not in report["html"]
    assert "Highlights" in report["html"] and "3 visit(s) hit a broken page" not in report["html"]
    assert "6 visit(s) hit a broken page." in report["html"] and "Owner" not in report["html"]
    assert "Partial week: 3 of 7 days of data (12/11/2026 - 12/13/2026)." in report["html"]
    assert "Hit a broken page" in report["html"]
    assert "Organic search" in report["html"] and "Where visitors came from" in report["html"]


def test_friendly_page_names_from_titles_and_addresses():
    from website_report.labels import page_names

    titles = [{"name": "About Us — Example Firm Wealth Management"}, {"name": "Who We Serve Best — Example Firm Wealth Management"},
              {"name": "Page Not Found — Example Firm Wealth Management"}]
    names = page_names([SITE + "/", SITE + "/about", SITE + "/who-we-serve", SITE + "/fiduciary-risk-management"], titles, SITE, "Example Firm")
    assert names == {SITE + "/": "Home", SITE + "/about": "About Us", SITE + "/who-we-serve": "Who We Serve Best",
                     SITE + "/fiduciary-risk-management": "Fiduciary Risk Management"}


def test_query_strings_are_dropped_and_names_stay_unique():
    from website_report.labels import page_names
    from website_report.snapshot import clean_url

    assert clean_url(SITE + "/contact/?email=someone@x.test&utm=1#top") == SITE + "/contact"
    assert clean_url(SITE + "?fbclid=abc") == SITE + "/"
    raw = [{"metricName": "PopularPages", "information": [{"url": SITE + "/?fbclid=1", "visitsCount": 2}, {"url": SITE + "/", "visitsCount": 3}]}]
    assert summarize(raw, {}, snapshot_date="2026-12-06")["top_pages"] == [{"name": SITE + "/", "count": 5}]
    titles = [{"name": "Ongoing Fiduciary Wealth Management — Example Firm"}]
    names = page_names([SITE + "/service-ongoing-wealth", SITE + "/fiduciary-risk-management"], titles, SITE, "Example Firm")
    assert names[SITE + "/service-ongoing-wealth"] == "Ongoing Fiduciary Wealth Management"
    assert names[SITE + "/fiduciary-risk-management"] == "Fiduciary Risk Management"


def test_landing_pages_get_traction_or_leaving_verdicts():
    from website_report.compare import landing_verdict

    assert landing_verdict({"sessions": 10, "pages_per_session": 3.2, "quickback_rate": 0}) == "traction"
    assert landing_verdict({"sessions": 10, "pages_per_session": 1.0, "quickback_rate": 25}) == "leaving"
    assert landing_verdict({"sessions": 2, "pages_per_session": 1.0}) == "few"
    raw = [{"metricName": "Traffic", "information": [{"totalSessionCount": 6, "totalBotSessionCount": 1, "pagesPerSessionPercentage": 1, "Url": SITE + "/contact"}]},
           {"metricName": "QuickbackClick", "information": [{"sessionsWithMetricPercentage": 50, "Url": SITE + "/contact"}]}]
    s = summarize(clarity_totals(), {"URL": raw}, snapshot_date="2026-12-06")
    assert s["landing_pages"][0]["name"] == SITE + "/contact" and s["landing_pages"][0]["quickback_rate"] == 50
    assert "URL" not in s["breakdowns"]


def test_contact_form_pages_are_counted(cfg, store):
    raw = clarity_totals()
    raw[-1]["information"] += [{"url": SITE + "/contact", "visitsCount": 3}, {"url": SITE + "/questionnaires", "visitsCount": 2}]
    store.save_snapshot(summarize(raw, {}, snapshot_date="2026-12-13"), {})
    report = build_report(cfg, store=store, end=date(2026, 12, 13))
    kpi = next(m for m in report["facts"]["metrics"] if m["metric"] == "Contact / form pages opened")
    assert kpi["this_week"] == "5" and "Contact / form pages opened 5 time(s)" in report["html"]


def test_report_links_to_the_website_pages_and_clarity(cfg, store, monkeypatch):
    monkeypatch.setenv("CLARITY_PROJECT_ID", "abc123xyz")
    from website_report import config as c

    raw = clarity_totals()
    raw[-1]["information"].append({"url": "https://evil.example/phish", "visitsCount": 1})
    store.save_snapshot(summarize(raw, {}, snapshot_date="2026-12-13"), {})
    html = build_report(c.settings(), store=store, end=date(2026, 12, 13))["html"]
    assert f'href="{SITE}"' in html and "Visit website" in html
    assert 'href="https://clarity.microsoft.com/projects/view/abc123xyz/dashboard"' in html
    assert f'href="{SITE}/about"' in html
    assert ">Phish<" in html and 'href="https://evil.example' not in html   # shown, not linked


def test_report_escapes_page_names(cfg, store):
    raw = clarity_totals()
    raw[-1]["information"].append({"url": SITE + "/a\"onmouseover=x", "visitsCount": 1})
    store.save_snapshot(summarize(raw, {}, snapshot_date="2026-12-13"), {})
    html = build_report(cfg, store=store, end=date(2026, 12, 13))["html"]
    assert '"onmouseover' not in html.lower() and "&quot;onmouseover" in html.lower()


def test_tick_collects_once_and_sends_sunday_night_once(cfg, store):
    mailer, clarity = FakeMailer(), FakeClarity()
    seed(store, date(2026, 12, 12), 6)
    sunday_8pm_et = datetime(2026, 12, 14, 1, 10, tzinfo=timezone.utc)   # Sun Dec 13, 20:10 New York
    first = tick(cfg, store=store, now=sunday_8pm_et, client=clarity, mailer=mailer)
    assert [list(a) for a in first] == [["collect"], ["report"]]
    assert clarity.calls == 1 + len(cfg.dimensions)
    assert len(mailer.sent) == 1 and mailer.sent[0]["recipients"] == ["a@example-firm.test", "b@example-firm.test"]
    assert all(f"cid:{cid}" in mailer.sent[0]["html"] for cid in mailer.sent[0]["images"])
    # Sunday 12/13/2026: this week is Monday 12/07 - Sunday 12/13, compared with 11/30 - 12/06
    assert mailer.sent[0]["subject"].endswith("weekly website report, 12/07/2026 - 12/13/2026")
    assert "12/07/2026 - 12/13/2026" in mailer.sent[0]["html"]
    assert tick(cfg, store=store, now=sunday_8pm_et + timedelta(minutes=10), client=clarity, mailer=mailer) == []
    assert len(mailer.sent) == 1 and clarity.calls == 1 + len(cfg.dimensions)
    assert store.state["reports"][0]["status"] == "sent"


def test_week_runs_monday_to_sunday_and_compares_the_week_before(cfg, store):
    seed(store, date(2026, 12, 13), 14)
    report = build_report(cfg, store=store, end=date(2026, 12, 13))
    assert (report["period_start"], report["period_end"], report["days"]) == ("2026-12-07", "2026-12-13", 7)
    assert date(2026, 12, 7).weekday() == 0 and date(2026, 12, 13).weekday() == 6
    assert "compared with 11/30/2026 - 12/06/2026" in report["html"] and "Partial week" not in report["html"]


def test_tick_does_nothing_before_the_hour_or_on_other_days(cfg, store):
    mailer, clarity = FakeMailer(), FakeClarity()
    sunday_5pm_et = datetime(2026, 12, 13, 22, 0, tzinfo=timezone.utc)
    assert tick(cfg, store=store, now=sunday_5pm_et, client=clarity, mailer=mailer) == []
    saturday_9pm_et = datetime(2026, 12, 13, 2, 0, tzinfo=timezone.utc)
    actions = tick(cfg, store=store, now=saturday_9pm_et, client=clarity, mailer=mailer)
    assert [list(a) for a in actions] == [["collect"]] and not mailer.sent


def test_send_failure_is_recorded_not_raised(cfg, store):
    from website_report.mailer import MailError

    class Broken:
        def send(self, **_):
            raise MailError("Microsoft Graph refused the email: 403", 403)

    seed(store, date(2026, 12, 13), 2)
    result = send_report(cfg, store=store, end=date(2026, 12, 13), report_id="r1", mailer=Broken())
    assert result["status"] == "failed" and store.state["reports"][0]["status"] == "failed"


def test_no_data_sends_nothing(cfg, store):
    mailer = FakeMailer()
    assert send_report(cfg, store=store, end=date(2026, 12, 13), report_id="r0", mailer=mailer)["status"] == "no_data"
    assert not mailer.sent


# ---------------------------------------------------------------- settings



def test_recipients_outside_the_sender_domain_are_dropped(monkeypatch, cfg):
    monkeypatch.setenv("REPORT_RECIPIENTS", "a@example-firm.test, someone@gmail.com, not-an-email")
    s = wa_config.settings()
    assert s.recipients == ["a@example-firm.test"] and set(s.rejected_recipients) == {"someone@gmail.com", "not-an-email"}
    assert "test-token" not in repr(s)


def test_schedule_defaults_are_sunday_8pm_eastern(cfg):
    assert (cfg.report_weekday, cfg.report_hour, cfg.collect_hour, cfg.timezone) == (6, 20, 18, "America/New_York")
    assert cfg.dimensions == ("Channel", "URL", "Source") and cfg.can_send
