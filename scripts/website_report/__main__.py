"""Command line, run by .github/workflows/website-report.yml from the scripts/ folder:

    python -m website_report tick                     # scheduled: collect today's numbers / send Sunday's email when due
    python -m website_report collect                  # save today's numbers now
    python -m website_report test-email --to a@b.com  # one copy of this week's report, subject starts with [Test]
    python -m website_report sample-email --to a@b.com  # the layout with made-up numbers, subject starts with [Sample]
    python -m website_report send                     # send this week's report to the normal recipients now
    python -m website_report preview --data DIR --out report.html [--end YYYY-MM-DD]   # local, from saved numbers

Outputs only what was done, never website numbers or email addresses (the Actions log of this repository is public)."""

from __future__ import annotations

import argparse
import logging
import sys
import tempfile
from datetime import date

from website_report.azure_auth import GRAPH_SCOPE, STORAGE_SCOPE, EntraTokens
from website_report.clarity_client import ClarityError
from website_report.config import allowed_recipients, emails, settings
from website_report.mailer import GraphMailer
from website_report.report import collect, local_now, send_report, tick
from website_report.store import BlobStore, LocalStore


def _store(cfg, tokens, data_dir):
    if data_dir:
        return LocalStore(data_dir)
    return BlobStore(cfg.storage_account, cfg.storage_container, lambda: tokens.token(STORAGE_SCOPE))


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="website_report")
    parser.add_argument("command", choices=["tick", "collect", "test-email", "sample-email", "send", "preview"])
    parser.add_argument("--to", default="", help="test-email / sample-email: who gets the copy")
    parser.add_argument("--sample", action="store_true", help="preview: made-up numbers")
    parser.add_argument("--end", default="", help="last day of the week (YYYY-MM-DD); default today")
    parser.add_argument("--data", default="", help="use a local folder instead of Azure Storage")
    parser.add_argument("--out", default="report.html", help="preview: where to write the HTML")
    args = parser.parse_args(argv)
    cfg = settings()
    log = logging.getLogger("website_report")

    if args.command == "preview":
        from website_report.email_render import inline_images_for_preview
        from website_report.report import build_report

        end = date.fromisoformat(args.end) if args.end else local_now(cfg).date()
        if args.sample:
            from website_report import sample

            store = LocalStore(tempfile.mkdtemp())
            sample.fill(store, cfg.site_url, end)
            report = build_report(cfg, store=store, end=end, changes=sample.sample_changes(end))
        else:
            report = build_report(cfg, store=LocalStore(args.data or "report-data"), end=end)
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(inline_images_for_preview(report["html"], report.get("images") or {}))
        print(f"wrote {args.out}: {report['subject']}")
        return 0

    if args.command in ("sample-email", "test-email") and not args.to.strip() and cfg.recipients:
        args.to = cfg.recipients[0]   # no address typed: the first weekly recipient (kept in a secret, not in this public repo)
    tokens = EntraTokens(cfg.tenant_id, cfg.client_id) if cfg.azure_configured else None
    if args.command == "sample-email":
        from website_report import sample

        recipients, rejected = allowed_recipients(emails(args.to), cfg.allowed_domains)
        if rejected or not recipients:
            log.error("address missing or outside the allowed domain")
            return 1
        if tokens is None:
            log.error("REPORT_TENANT_ID / REPORT_CLIENT_ID secrets are missing: see scripts/website_report/README.md")
            return 1
        end = local_now(cfg).date()
        store = LocalStore(tempfile.mkdtemp())   # throwaway: made-up numbers are never saved with the real ones
        sample.fill(store, cfg.site_url, end)
        result = send_report(cfg, store=store, end=end, report_id="sample", recipients=recipients, record=False,
                             mailer=GraphMailer(cfg.sender, lambda: tokens.token(GRAPH_SCOPE)),
                             subject_prefix="[Sample - made-up numbers] ", changes=sample.sample_changes(end))
        log.info("result: %s", result["status"])
        return 0 if result["status"] == "sent" else 1
    if tokens is None and not args.data:
        log.error("REPORT_TENANT_ID / REPORT_CLIENT_ID secrets are missing: see scripts/website_report/README.md")
        return 1
    store = _store(cfg, tokens, args.data)
    mailer = GraphMailer(cfg.sender, lambda: tokens.token(GRAPH_SCOPE)) if tokens else None
    today = local_now(cfg).date()
    end = date.fromisoformat(args.end) if args.end else today
    failed = False

    if args.command == "tick":
        actions = tick(cfg, store=store, mailer=mailer)
        failed = any("error" in a.get("collect", {}) or a.get("report", {}).get("status") in ("failed", "not_configured")
                     for a in actions)
    elif args.command == "collect":
        if store.has_snapshot(today.isoformat()):
            log.info("today's numbers are already saved")
        else:
            collect(cfg, store=store, day=today)
    else:
        recipients, rejected = allowed_recipients(emails(args.to), cfg.allowed_domains)
        if args.command == "test-email" and (rejected or not recipients):
            log.error("test address missing or outside the allowed domain")
            return 1
        if not store.has_snapshot(today.isoformat()) and cfg.clarity_configured and end == today:
            try:
                collect(cfg, store=store, day=today)
            except ClarityError as exc:   # e.g. today's 10 Clarity calls are used up: send what is saved, if anything
                log.error("could not get today's numbers from Clarity: %s", exc)
        if args.command == "test-email":
            result = send_report(cfg, store=store, end=end, report_id="test", mailer=mailer, recipients=recipients,
                                 subject_prefix="[Test] ", record=False)
        else:
            result = send_report(cfg, store=store, end=end, report_id=f"manual-{end.isoformat()}", mailer=mailer)
        failed = result["status"] != "sent"
        log.info("result: %s", result["status"])
    store.save()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
