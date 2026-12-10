"""Sign in to Microsoft Entra as the report app without any stored password.

In GitHub Actions (``permissions: id-token: write``) GitHub issues a short-lived OIDC token for this workflow run. The
report app registration trusts exactly one subject, ``repo:PCWMGPT/website-demo:ref:refs/heads/main`` (a federated
credential), so only workflow runs on this repository's main branch can sign in. Tokens are never logged."""

from __future__ import annotations

import os
import time
from typing import Callable, Dict, Optional, Tuple

GITHUB_AUDIENCE = "api://AzureADTokenExchange"
GRAPH_SCOPE = "https://graph.microsoft.com/.default"
STORAGE_SCOPE = "https://storage.azure.com/.default"


class AuthError(RuntimeError):
    pass


def github_oidc_token(session=None) -> str:
    url = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL")
    bearer = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not url or not bearer:
        raise AuthError("No GitHub OIDC token: run inside GitHub Actions with 'permissions: id-token: write'.")
    if session is None:
        import requests as session
    response = session.get(url, params={"audience": GITHUB_AUDIENCE}, headers={"Authorization": f"Bearer {bearer}"}, timeout=30)
    if int(getattr(response, "status_code", 0) or 0) != 200:
        raise AuthError(f"GitHub did not issue an OIDC token ({response.status_code}).")
    value = (response.json() or {}).get("value")
    if not value:
        raise AuthError("GitHub returned an empty OIDC token.")
    return value


class EntraTokens:
    """Client-credentials tokens for the report app, using the GitHub OIDC token as the client assertion."""

    def __init__(self, tenant_id: str, client_id: str, *, session=None, assertion: Optional[Callable[[], str]] = None):
        if not tenant_id or not client_id:
            raise AuthError("REPORT_TENANT_ID and REPORT_CLIENT_ID are not set (GitHub repository secrets).")
        self.tenant_id = tenant_id
        self.client_id = client_id
        self._session = session
        self._assertion = assertion or (lambda: github_oidc_token(session))
        self._cache: Dict[str, Tuple[str, float]] = {}

    def token(self, scope: str) -> str:
        cached = self._cache.get(scope)
        if cached and cached[1] - 120 > time.time():
            return cached[0]
        session = self._session
        if session is None:
            import requests as session
        response = session.post(
            f"https://login.microsoftonline.com/{self.tenant_id}/oauth2/v2.0/token",
            data={"client_id": self.client_id, "scope": scope, "grant_type": "client_credentials",
                  "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
                  "client_assertion": self._assertion()},
            timeout=30)
        try:
            body = response.json() or {}
        except ValueError:
            body = {}
        if int(getattr(response, "status_code", 0) or 0) != 200 or "access_token" not in body:
            codes = body.get("error_codes") or []
            hint = ""
            if 70021 in codes or 700213 in codes or 700212 in codes:
                hint = " The app's federated credential does not match this repository/branch (see scripts/website_report/README.md)."
            raise AuthError(f"Microsoft sign-in failed for the report app: {body.get('error') or response.status_code}.{hint}")
        self._cache[scope] = (body["access_token"], time.time() + float(body.get("expires_in") or 600))
        return body["access_token"]
