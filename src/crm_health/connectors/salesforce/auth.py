from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx

from crm_health.config import require_env
from crm_health.domain import AuthConfig


@dataclass(frozen=True)
class SalesforceSession:
    access_token: str
    instance_url: str
    token_type: str = "Bearer"


class AuthProvider(ABC):
    """Pluggable Salesforce auth. JWT can be added later without changing the REST client."""

    @abstractmethod
    def authenticate(self) -> SalesforceSession:
        raise NotImplementedError


class ClientCredentialsAuth(AuthProvider):
    """OAuth 2.0 Client Credentials flow (Connected App)."""

    def __init__(self, config: AuthConfig) -> None:
        self._config = config

    def authenticate(self) -> SalesforceSession:
        client_id = require_env(self._config.client_id_env)
        client_secret = require_env(self._config.client_secret_env)
        token_url = f"{self._config.login_url.rstrip('/')}/services/oauth2/token"
        data = {
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
        }
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(token_url, data=data)
            resp.raise_for_status()
            payload = resp.json()
        return SalesforceSession(
            access_token=payload["access_token"],
            instance_url=payload["instance_url"],
            token_type=payload.get("token_type", "Bearer"),
        )


class RefreshTokenAuth(AuthProvider):
    """OAuth 2.0 refresh_token grant (Postman / web-server style)."""

    def __init__(self, config: AuthConfig) -> None:
        self._config = config

    def authenticate(self) -> SalesforceSession:
        if not self._config.refresh_token_env:
            raise ValueError("refresh_token auth requires refresh_token_env in the connection profile")
        client_id = require_env(self._config.client_id_env)
        client_secret = require_env(self._config.client_secret_env)
        refresh_token = require_env(self._config.refresh_token_env)
        token_url = f"{self._config.login_url.rstrip('/')}/services/oauth2/token"
        data = {
            "grant_type": "refresh_token",
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
        }
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(token_url, data=data)
            resp.raise_for_status()
            payload = resp.json()
        return SalesforceSession(
            access_token=payload["access_token"],
            instance_url=payload["instance_url"],
            token_type=payload.get("token_type", "Bearer"),
        )


class JwtBearerAuth(AuthProvider):
    """JWT Bearer Flow — Phase B stub. Same SalesforceSession output as other providers."""

    def __init__(self, config: AuthConfig) -> None:
        self._config = config

    def authenticate(self) -> SalesforceSession:
        raise NotImplementedError(
            "JWT Bearer auth is planned for Phase B. "
            "Configure auth.type as client_credentials or refresh_token for now. "
            "When implemented, JwtBearerAuth will return the same SalesforceSession "
            "(access_token + instance_url) so the REST client and DQ pipeline need no changes."
        )


def build_auth_provider(config: AuthConfig) -> AuthProvider:
    auth_type = config.type.strip().lower()
    if auth_type in {"client_credentials", "client-credentials"}:
        return ClientCredentialsAuth(config)
    if auth_type in {"refresh_token", "refresh-token"}:
        return RefreshTokenAuth(config)
    if auth_type in {"jwt", "jwt_bearer", "jwt-bearer"}:
        return JwtBearerAuth(config)
    raise ValueError(
        f"Unsupported auth type '{config.type}'. "
        "Supported: client_credentials, refresh_token (jwt coming later)."
    )
