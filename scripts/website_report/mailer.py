"""Send the report with Microsoft Graph ``sendMail`` as the report app, from one mailbox.

The app has the Graph application permission Mail.Send, limited by an Exchange Online application access policy to the
sender mailbox (scripts/website_report/setup_azure.ps1). No secret is logged or returned."""

from __future__ import annotations

import base64
import logging
from typing import Callable, Optional, Sequence
from urllib.parse import quote

logger = logging.getLogger(__name__)

GRAPH_ROOT = "https://graph.microsoft.com/v1.0"


class MailError(RuntimeError):
    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


class GraphMailer:
    def __init__(self, sender: str, token: Callable[[], str], *, session=None):
        self.sender = sender
        self._token = token
        self._session = session

    def send(self, *, subject: str, html: str, recipients: Sequence[str], images: Optional[dict] = None) -> None:
        if not self.sender:
            raise MailError("No sender mailbox: set REPORT_SENDER.")
        if not recipients:
            raise MailError("No recipients: set the REPORT_RECIPIENTS secret.")
        session = self._session
        if session is None:
            import requests as session
        payload = {"message": {"subject": subject[:250], "body": {"contentType": "HTML", "content": html},
                               "toRecipients": [{"emailAddress": {"address": r}} for r in recipients]},
                   "saveToSentItems": True}
        if images:
            payload["message"]["attachments"] = [
                {"@odata.type": "#microsoft.graph.fileAttachment", "name": f"{cid}.png", "contentType": "image/png",
                 "contentId": cid, "isInline": True, "contentBytes": base64.b64encode(data).decode("ascii")}
                for cid, data in images.items()]
        response = session.post(f"{GRAPH_ROOT}/users/{quote(self.sender, safe='@.')}/sendMail", json=payload, timeout=60,
                                headers={"Authorization": f"Bearer {self._token()}", "Content-Type": "application/json"})
        status = int(getattr(response, "status_code", 0) or 0)
        if status not in (200, 202):
            code = ""
            try:
                code = ((response.json() or {}).get("error") or {}).get("code") or ""
            except Exception:
                pass
            hint = ""
            if status in (401, 403):
                hint = (" (the report app needs Mail.Send, and the Exchange access policy must include the sender; "
                        "a new policy can take up to an hour to apply)")
            raise MailError(f"Microsoft Graph refused the email: {status} {code}{hint}".strip(), status)
        logger.info("report sent from %s to %d recipient(s)", self.sender, len(recipients))
