"""Microsoft Clarity Data Export API client.

One endpoint (``project-live-insights``) returns the dashboard metrics for the last 1, 2 or 3 days, optionally broken
down by up to three dimensions. Clarity allows 10 calls per project per day, so this client never retries a 4xx
(including 429) and retries a 5xx or a dropped connection at most twice. The token is never logged or put in an error.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, List, Optional, Sequence

from website_report.config import ALLOWED_DIMENSIONS, clarity_token

logger = logging.getLogger(__name__)

DEFAULT_URL = "https://www.clarity.ms/export-data/api/v1/project-live-insights"


class ClarityError(RuntimeError):
    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


class ClarityClient:
    def __init__(self, token: Optional[str] = None, *, session=None, timeout: float = 30, retries: int = 2, sleep=time.sleep):
        self._token = token if token is not None else clarity_token()
        self._session = session
        self.timeout = timeout
        self.retries = max(0, int(retries))
        self._sleep = sleep
        self.url = (os.environ.get("CLARITY_EXPORT_URL") or DEFAULT_URL).strip()
        self.calls = 0

    @property
    def configured(self) -> bool:
        return bool(self._token)

    def live_insights(self, num_days: int = 1, dimensions: Sequence[str] = ()) -> List[dict]:
        if not self.configured:
            raise ClarityError("Clarity is not configured: set the CLARITY_API_TOKEN app setting.")
        if num_days not in (1, 2, 3):
            raise ValueError("Clarity returns 1, 2 or 3 days of data")
        dims = list(dimensions)
        if len(dims) > 3 or any(d not in ALLOWED_DIMENSIONS for d in dims):
            raise ValueError(f"at most three of {ALLOWED_DIMENSIONS}")
        params = {"numOfDays": str(num_days)}
        for i, dim in enumerate(dims, start=1):
            params[f"dimension{i}"] = dim
        session = self._session
        if session is None:
            import requests

            session = requests
        attempt = 0
        while True:
            attempt += 1
            self.calls += 1
            try:
                response = session.get(self.url, params=params, timeout=self.timeout,
                                       headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"})
            except Exception as exc:   # connection reset, timeout
                if attempt > self.retries:
                    raise ClarityError(f"Clarity could not be reached: {type(exc).__name__}") from None
                self._sleep(2 * attempt)
                continue
            status = int(getattr(response, "status_code", 0) or 0)
            if status >= 500 and attempt <= self.retries:
                self._sleep(2 * attempt)
                continue
            if status == 401 or status == 403:
                raise ClarityError("Clarity refused the API token (expired, revoked or for another project).", status)
            if status == 429:
                raise ClarityError("Clarity's daily limit of 10 export calls for this project is used up; try tomorrow.", status)
            if status >= 400:
                raise ClarityError(f"Clarity answered {status}.", status)
            try:
                data = response.json()
            except ValueError:
                raise ClarityError("Clarity sent a response that is not JSON.", status) from None
            if isinstance(data, dict):   # tolerate a wrapped list
                data = data.get("value") or data.get("data") or data.get("metrics") or []
            if not isinstance(data, list):
                raise ClarityError("Clarity sent an unexpected response shape.", status)
            logger.info("clarity: live insights days=%s dimensions=%s metrics=%d", num_days, dims, len(data))
            return data
