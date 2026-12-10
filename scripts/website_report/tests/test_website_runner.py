"""The GitHub Actions side: Sunday-night timing with a late-run grace period, retry after a failed send, Azure Blob
storage, passwordless sign-in, the test-email command, and public logs that carry no numbers or addresses."""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone

import pytest

from website_report import __main__ as cli
from website_report.azure_auth import AuthError, EntraTokens
from website_report.report import due_report_end, local_now, tick
from website_report.snapshot import summarize
from website_report.store import BlobStore, StoreError

from .test_report import FakeClarity, FakeMailer, cfg, clarity_totals, seed, store  # noqa: F401  (fixtures)


class Resp:
    def __init__(self, status, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}

    def json(self):
        if isinstance(self._body, (dict, list)):
            return self._body
        raise ValueError("not json")


def test_sunday_night_and_a_late_run_after_midnight_both_count(cfg):
    sunday = local_now(cfg, datetime(2026, 12, 14, 1, 7, tzinfo=timezone.utc))         # Sun 12/13 20:07 ET
    assert due_report_end(cfg, sunday) == date(2026, 12, 13)
    monday_early = local_now(cfg, datetime(2026, 12, 14, 7, 0, tzinfo=timezone.utc))   # Mon 02:00 ET
    assert due_report_end(cfg, monday_early) == date(2026, 12, 13)
    monday_late = local_now(cfg, datetime(2026, 12, 14, 13, 0, tzinfo=timezone.utc))   # Mon 08:00 ET
    assert due_report_end(cfg, monday_late) is None
    summer_sunday = local_now(cfg, datetime(2026, 7, 13, 1, 7, tzinfo=timezone.utc))   # Sun 7/12 21:07 EDT
    assert due_report_end(cfg, summer_sunday) == date(2026, 7, 12)


def test_a_failed_send_is_retried_by_the_backup_run_then_never_again(cfg, store):
    class FlakyMailer(FakeMailer):
        fail = True

        def send(self, **kw):
            if self.fail:
                raise RuntimeError("Microsoft Graph refused the email: 503")
            super().send(**kw)

    mailer, clarity = FlakyMailer(), FakeClarity()
    seed(store, date(2026, 12, 13), 7)
    first = tick(cfg, store=store, now=datetime(2026, 12, 14, 1, 7, tzinfo=timezone.utc), client=clarity, mailer=mailer)
    assert first[0]["report"]["status"] == "failed" and not mailer.sent
    mailer.fail = False
    tick(cfg, store=store, now=datetime(2026, 12, 14, 3, 7, tzinfo=timezone.utc), client=clarity, mailer=mailer)
    assert len(mailer.sent) == 1
    tick(cfg, store=store, now=datetime(2026, 12, 14, 4, 7, tzinfo=timezone.utc), client=clarity, mailer=mailer)
    assert len(mailer.sent) == 1 and clarity.calls == 0   # today's numbers were seeded: no Clarity call needed


def test_logs_carry_no_numbers_pages_or_addresses(cfg, store, caplog):
    caplog.set_level(logging.INFO)
    mailer = FakeMailer()
    seed(store, date(2026, 12, 12), 6, sessions=4321)
    tick(cfg, store=store, now=datetime(2026, 12, 14, 1, 7, tzinfo=timezone.utc), client=FakeClarity(clarity_totals(sessions=4321)),
         mailer=mailer)
    text = caplog.text
    assert mailer.sent and "4321" not in text and "4,321" not in text
    assert "@" not in text and "example-firm" not in text and "/about" not in text


class FakeBlob:
    def __init__(self, state=None):
        self.files = {}
        self.etag = 0
        if state is not None:
            self.files["state.json"] = json.dumps(state)
            self.etag = 1
        self.auth = []

    def get(self, url, headers, timeout):
        self.auth.append(headers["Authorization"])
        name = url.split("/website-report/", 1)[1]
        if name not in self.files:
            return Resp(404)
        return Resp(200, json.loads(self.files[name]), {"ETag": f'"{self.etag}"'})

    def put(self, url, data, timeout, headers):
        name = url.split("/website-report/", 1)[1]
        if name == "state.json":
            if headers.get("If-None-Match") == "*" and name in self.files:
                return Resp(412)
            if "If-Match" in headers and headers["If-Match"] != f'"{self.etag}"':
                return Resp(412)
            self.etag += 1
        self.files[name] = data.decode("utf-8")
        return Resp(201, None, {"ETag": f'"{self.etag}"'})


def test_blob_store_round_trip_and_refuses_to_overwrite_a_newer_copy():
    blob = FakeBlob()
    first = BlobStore("acct", "website-report", lambda: "tok", session=blob)
    first.save_snapshot(summarize(clarity_totals(), {}, snapshot_date="2026-12-10"), {"totals": []})
    first.save()
    assert "raw/2026-12-10.json" in blob.files and blob.auth == ["Bearer tok"]
    again = BlobStore("acct", "website-report", lambda: "tok", session=blob)
    assert again.has_snapshot("2026-12-10") and again.snapshots()[0]["sessions"] == 12
    stale = BlobStore("acct", "website-report", lambda: "tok", session=blob)
    again.record_report("weekly-2026-12-13", status="sent")
    again.save()
    stale.record_report("x", status="sent")
    with pytest.raises(StoreError):
        stale.save()


def test_sign_in_uses_the_github_token_and_explains_a_subject_mismatch():
    calls = []

    class Login:
        def __init__(self, resp):
            self.resp = resp

        def post(self, url, data, timeout):
            calls.append((url, data))
            return self.resp

    ok = EntraTokens("tid", "cid", session=Login(Resp(200, {"access_token": "AT", "expires_in": 3600})), assertion=lambda: "gh-jwt")
    assert ok.token("https://graph.microsoft.com/.default") == "AT"
    assert ok.token("https://graph.microsoft.com/.default") == "AT" and len(calls) == 1   # cached
    url, data = calls[0]
    assert url.endswith("/tid/oauth2/v2.0/token") and data["client_assertion"] == "gh-jwt" and "client_secret" not in data
    bad = EntraTokens("tid", "cid", session=Login(Resp(400, {"error": "invalid_client", "error_codes": [70021]})),
                      assertion=lambda: "gh-jwt")
    with pytest.raises(AuthError, match="federated credential"):
        bad.token("https://graph.microsoft.com/.default")


def test_test_email_only_goes_to_the_firms_domain(cfg, monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "EntraTokens", lambda *a, **k: None)
    assert cli.main(["test-email", "--to", "someone@gmail.com", "--data", str(tmp_path)]) == 1


def test_test_email_sends_one_tagged_copy(cfg, monkeypatch, tmp_path):
    sent = FakeMailer()
    monkeypatch.setattr(cli, "GraphMailer", lambda *a, **k: sent)
    monkeypatch.setattr(cli, "EntraTokens", lambda *a, **k: object())
    monkeypatch.setattr(cli, "local_now", lambda c, now=None: datetime(2026, 12, 10, 15, 0))
    monkeypatch.setattr("website_report.report.ClarityClient", lambda: FakeClarity())
    assert cli.main(["test-email", "--to", "a@example-firm.test", "--data", str(tmp_path)]) == 0
    assert len(sent.sent) == 1 and sent.sent[0]["recipients"] == ["a@example-firm.test"]
    assert sent.sent[0]["subject"].startswith("[Test] Example Firm website: weekly website report, 12/04/2026 - 12/10/2026")
    assert (tmp_path / "state.json").exists()


def test_one_page_written_two_ways_keeps_one_name():
    from website_report.labels import page_names

    names = page_names(["https://site.test/", "/", "/index.html", "https://site.test/about", "/about"], site_url="https://site.test")
    assert names["https://site.test/"] == names["/"] == names["/index.html"] == "Home"
    assert names["/about"] == names["https://site.test/about"] == "About"


def test_sample_email_shows_every_section_with_changes(cfg, tmp_path):
    from website_report import sample
    from website_report.report import build_report
    from website_report.store import LocalStore

    end = date(2026, 12, 10)
    st = LocalStore(str(tmp_path))
    sample.fill(st, "https://www.example-firm.test", end)
    report = build_report(cfg, store=st, end=end, changes=sample.sample_changes(end))
    html = report["html"]
    assert report["days"] == 7 and "compared with 11/27/2026 - 12/03/2026" in html
    for section in ("Where visitors came from", "Most viewed pages", "First page people landed on", "Did our website changes work?",
                    "Site health"):
        assert section in html
    assert "Home (/)" not in html and "no data" not in html


def test_sample_email_never_calls_clarity_or_storage(cfg, monkeypatch):
    sent = FakeMailer()
    monkeypatch.setattr(cli, "GraphMailer", lambda *a, **k: sent)
    monkeypatch.setattr(cli, "EntraTokens", lambda *a, **k: object())
    monkeypatch.setattr(cli, "BlobStore", lambda *a, **k: pytest.fail("sample must not touch real storage"))
    monkeypatch.setattr("website_report.report.ClarityClient", lambda: pytest.fail("sample must not call Clarity"))
    assert cli.main(["sample-email", "--to", "a@example-firm.test"]) == 0
    assert sent.sent[0]["subject"].startswith("[Sample - made-up numbers] ") and sent.sent[0]["recipients"] == ["a@example-firm.test"]
    assert cli.main(["sample-email", "--to", "x@gmail.com"]) == 1
    assert cli.main(["sample-email"]) == 0 and sent.sent[-1]["recipients"] == ["a@example-firm.test"]   # blank: first recipient


def test_small_counts_show_the_difference_not_a_huge_percentage():
    from website_report.email_render import _change

    assert "+7" in _change(9, 2, "up", first=False, count=True) and "%" not in _change(9, 2, "up", first=False, count=True)
    assert "−2" in _change(7, 9, "up", first=False, count=True)
    assert "%" in _change(30, 20, "up", first=False, count=True)        # big enough base: percentage
    assert "%" in _change(1.8, 1.7, "up", first=False)                  # rates keep percentages
