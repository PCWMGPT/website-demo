"""Where the daily numbers live between runs.

Clarity only keeps the last 1-3 days, so each day's numbers are saved and the weekly email is built from the saved
days. This repository is public, so nothing is saved in it: the numbers go to a private Azure Blob Storage container
(one ``state.json`` with every daily summary and every sent report, plus the raw Clarity responses under ``raw/``).
``LocalStore`` keeps the same thing in a folder, for previews and tests."""

from __future__ import annotations

import json
import logging
import pathlib
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

KEEP_DAYS = 400       # daily summaries kept (a little over a year, for later year-over-year views)
KEEP_REPORTS = 120
API_VERSION = "2023-11-03"


class StoreError(RuntimeError):
    pass


def _empty() -> Dict[str, Any]:
    return {"version": 1, "snapshots": {}, "reports": []}


class _StateMixin:
    state: Dict[str, Any]

    def save_snapshot(self, summary: Dict[str, Any], raw: Dict[str, Any]) -> None:
        day = summary["date"]
        self.state["snapshots"][day] = summary
        for old in sorted(self.state["snapshots"])[:-KEEP_DAYS]:
            del self.state["snapshots"][old]
        self._write_raw(day, raw)

    def snapshots(self) -> List[Dict[str, Any]]:
        return [dict(self.state["snapshots"][d], date=d) for d in sorted(self.state["snapshots"])]

    def has_snapshot(self, day: str) -> bool:
        return day in self.state["snapshots"]

    def record_report(self, report_id: str, **fields: Any) -> None:
        self.state["reports"] = [r for r in self.state["reports"] if r.get("report_id") != report_id]
        self.state["reports"].append({"report_id": report_id, **fields})
        self.state["reports"] = self.state["reports"][-KEEP_REPORTS:]

    def report(self, report_id: str) -> Optional[Dict[str, Any]]:
        return next((r for r in self.state["reports"] if r.get("report_id") == report_id), None)

    def _write_raw(self, day: str, raw: Dict[str, Any]) -> None:
        raise NotImplementedError

    def save(self) -> None:
        raise NotImplementedError


class LocalStore(_StateMixin):
    def __init__(self, folder: str):
        self.folder = pathlib.Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / "state.json"
        self.state = json.loads(path.read_text()) if path.exists() else _empty()

    def _write_raw(self, day: str, raw: Dict[str, Any]) -> None:
        (self.folder / "raw").mkdir(exist_ok=True)
        (self.folder / "raw" / f"{day}.json").write_text(json.dumps(raw))

    def save(self) -> None:
        (self.folder / "state.json").write_text(json.dumps(self.state, indent=1, sort_keys=True))


class BlobStore(_StateMixin):
    """Azure Blob Storage with Entra sign-in (role: Storage Blob Data Contributor on the container). ``save`` refuses to
    overwrite a newer copy (ETag), though the workflow already runs one job at a time."""

    def __init__(self, account: str, container: str, token: Callable[[], str], *, session=None):
        if not account:
            raise StoreError("REPORT_STORAGE_ACCOUNT is not set (GitHub repository secret).")
        self.base = f"https://{account}.blob.core.windows.net/{container}"
        self._token = token
        if session is None:
            import requests as session
        self._session = session
        self._etag: Optional[str] = None
        self._pending_raw: Dict[str, str] = {}
        self.state = self._load()

    def _headers(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {"Authorization": f"Bearer {self._token()}", "x-ms-version": API_VERSION}
        headers.update(extra or {})
        return headers

    def _load(self) -> Dict[str, Any]:
        response = self._session.get(f"{self.base}/state.json", headers=self._headers(), timeout=30)
        if response.status_code == 404:
            return _empty()
        if response.status_code != 200:
            raise StoreError(f"Could not read saved numbers from Azure Storage ({response.status_code}).")
        self._etag = response.headers.get("ETag")
        data = response.json()
        return data if isinstance(data, dict) and "snapshots" in data else _empty()

    def _put(self, name: str, body: str, extra: Optional[Dict[str, str]] = None) -> Any:
        return self._session.put(f"{self.base}/{name}", data=body.encode("utf-8"), timeout=60, headers=self._headers({
            "x-ms-blob-type": "BlockBlob", "Content-Type": "application/json", **(extra or {})}))

    def _write_raw(self, day: str, raw: Dict[str, Any]) -> None:
        self._pending_raw[day] = json.dumps(raw)

    def save(self) -> None:
        for day, body in self._pending_raw.items():
            response = self._put(f"raw/{day}.json", body)
            if response.status_code not in (200, 201):
                logger.warning("raw Clarity response for %s not saved (%s)", day, response.status_code)
        self._pending_raw = {}
        condition = {"If-Match": self._etag} if self._etag else {"If-None-Match": "*"}
        response = self._put("state.json", json.dumps(self.state, sort_keys=True), condition)
        if response.status_code == 412:
            raise StoreError("The saved numbers changed while this run was working; nothing overwritten. Run it again.")
        if response.status_code not in (200, 201):
            raise StoreError(f"Could not save numbers to Azure Storage ({response.status_code}).")
        self._etag = response.headers.get("ETag")
