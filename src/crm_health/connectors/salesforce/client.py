from __future__ import annotations

import logging
import threading
import time
from typing import Any

import httpx

from crm_health.connectors.salesforce.auth import AuthProvider, SalesforceSession

logger = logging.getLogger(__name__)


class SalesforceApiError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None, body: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class SalesforceClient:
    """Thin Salesforce REST client with retry/backoff on rate limits."""

    def __init__(
        self,
        auth_provider: AuthProvider,
        api_version: str = "61.0",
        max_retries: int = 5,
    ) -> None:
        self._auth_provider = auth_provider
        self.api_version = api_version.lstrip("v")
        self.max_retries = max_retries
        self._session: SalesforceSession | None = None
        self._http = httpx.Client(timeout=120.0)
        self._request_lock = threading.Lock()

    def authenticate(self) -> SalesforceSession:
        self._session = self._auth_provider.authenticate()
        return self._session

    @property
    def session(self) -> SalesforceSession:
        if self._session is None:
            raise RuntimeError("Not authenticated. Call authenticate() first.")
        return self._session

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> SalesforceClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"{self.session.token_type} {self.session.access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _url(self, path: str) -> str:
        base = self.session.instance_url.rstrip("/")
        if path.startswith("http"):
            return path
        return f"{base}{path}"

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        delay = 1.0
        last_error: Exception | None = None
        extra_headers = kwargs.pop("headers", None) or {}
        for attempt in range(1, self.max_retries + 1):
            try:
                with self._request_lock:
                    resp = self._http.request(
                        method,
                        self._url(path),
                        headers={**self._headers(), **extra_headers},
                        **kwargs,
                    )
                limit_info = resp.headers.get("Sforce-Limit-Info")
                if limit_info:
                    logger.debug("Sforce-Limit-Info: %s", limit_info)

                if resp.status_code == 401 and attempt == 1:
                    logger.info("Salesforce token expired; re-authenticating")
                    self.authenticate()
                    continue

                if resp.status_code == 429 or (
                    resp.status_code == 403 and "REQUEST_LIMIT_EXCEEDED" in resp.text
                ):
                    retry_after = float(resp.headers.get("Retry-After", delay))
                    logger.warning(
                        "Salesforce rate limited (attempt %s/%s); sleeping %.1fs",
                        attempt,
                        self.max_retries,
                        retry_after,
                    )
                    time.sleep(retry_after)
                    delay = min(delay * 2, 60)
                    continue

                if resp.status_code >= 400:
                    raise SalesforceApiError(
                        f"Salesforce API error {resp.status_code}: {resp.text[:500]}",
                        status_code=resp.status_code,
                        body=resp.text,
                    )

                if resp.status_code == 204 or not resp.content:
                    return None
                return resp.json()
            except httpx.HTTPError as exc:
                last_error = exc
                logger.warning("HTTP error on attempt %s/%s: %s", attempt, self.max_retries, exc)
                time.sleep(delay)
                delay = min(delay * 2, 60)
        raise SalesforceApiError(f"Salesforce request failed after retries: {last_error}")

    def get(self, path: str, **kwargs: Any) -> Any:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> Any:
        return self.request("POST", path, **kwargs)

    def query(self, soql: str) -> list[dict[str, Any]]:
        """Run SOQL and follow nextRecordsUrl until complete. Caller must discard rows after use."""
        records: list[dict[str, Any]] = []
        path = f"/services/data/v{self.api_version}/query"
        payload = self.get(path, params={"q": soql})
        while True:
            records.extend(payload.get("records") or [])
            if payload.get("done", True):
                break
            next_url = payload.get("nextRecordsUrl")
            if not next_url:
                break
            payload = self.get(next_url)
        # Strip Salesforce attributes blob for cleaner profiling
        cleaned: list[dict[str, Any]] = []
        for row in records:
            cleaned.append({k: v for k, v in row.items() if k != "attributes"})
        return cleaned

    def tooling_query(self, soql: str) -> list[dict[str, Any]]:
        """Run SOQL against the Tooling API (metadata/automation objects)."""
        records: list[dict[str, Any]] = []
        path = f"/services/data/v{self.api_version}/tooling/query"
        payload = self.get(path, params={"q": soql})
        while True:
            records.extend(payload.get("records") or [])
            if payload.get("done", True):
                break
            next_url = payload.get("nextRecordsUrl")
            if not next_url:
                break
            payload = self.get(next_url)
        return [{k: v for k, v in row.items() if k != "attributes"} for row in records]
