"""GitLab OAuth 2.0 Authorization Code flow with PKCE (spec §5.1)."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx

from app.core.encryption import get_cipher
from app.core.exceptions import AuthenticationError, ConfigurationError, GitLabIntegrationError
from app.database.models import GitLabInstance
from app.modules.gitlab.http import build_http_client


@dataclass
class TokenSet:
    access_token: str
    refresh_token: str | None
    expires_at: datetime | None
    scopes: list[str]


class GitLabOAuth:
    def __init__(self, instance: GitLabInstance, redirect_uri: str) -> None:
        if not instance.oauth_client_id or not instance.encrypted_client_secret:
            raise ConfigurationError("GitLab OAuth is not configured for this instance.", code="oauth_not_configured")
        self.instance = instance
        self.redirect_uri = instance.redirect_uri or redirect_uri
        self._client_secret = get_cipher().decrypt(instance.encrypted_client_secret) or ""

    @property
    def scopes(self) -> list[str]:
        return list(self.instance.oauth_scopes or ["api", "read_user"])

    def authorize_url(self, state: str, code_challenge: str) -> str:
        params = {
            "client_id": self.instance.oauth_client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "state": state,
            "scope": " ".join(self.scopes),
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        return f"{self.instance.base_url.rstrip('/')}/oauth/authorize?{urlencode(params)}"

    async def _token_request(self, data: dict) -> TokenSet:
        data = {**data, "client_id": self.instance.oauth_client_id, "client_secret": self._client_secret}
        async with build_http_client(self.instance, base_url=self.instance.base_url.rstrip("/")) as http:
            try:
                resp = await http.post("/oauth/token", data=data)
            except httpx.HTTPError as exc:
                raise GitLabIntegrationError(f"GitLab OAuth endpoint unreachable: {type(exc).__name__}",
                                             retryable=True) from exc
        if resp.status_code in (400, 401):
            raise AuthenticationError("GitLab rejected the authorization.", code="oauth_grant_invalid",
                                      details={"status": resp.status_code})
        if resp.status_code >= 400:
            raise GitLabIntegrationError(f"GitLab OAuth token endpoint returned {resp.status_code}")
        body = resp.json()
        expires_at = None
        if body.get("expires_in"):
            created = body.get("created_at")
            base = datetime.fromtimestamp(created, UTC) if isinstance(created, int | float) else datetime.now(UTC)
            expires_at = base + timedelta(seconds=int(body["expires_in"]))
        return TokenSet(
            access_token=body["access_token"],
            refresh_token=body.get("refresh_token"),
            expires_at=expires_at,
            scopes=(body.get("scope") or " ".join(self.scopes)).split(),
        )

    async def exchange_code(self, code: str, code_verifier: str) -> TokenSet:
        return await self._token_request({
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.redirect_uri,
            "code_verifier": code_verifier,
        })

    async def refresh(self, refresh_token: str) -> TokenSet:
        return await self._token_request({
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "redirect_uri": self.redirect_uri,
        })

    async def revoke(self, token: str) -> None:
        data = {"token": token, "client_id": self.instance.oauth_client_id, "client_secret": self._client_secret}
        async with build_http_client(self.instance, base_url=self.instance.base_url.rstrip("/")) as http:
            try:
                await http.post("/oauth/revoke", data=data)
            except httpx.HTTPError:
                pass
