"""httpx client construction for a configured GitLab instance (custom CA, SSL verify, proxy, timeouts)."""

import ssl

import httpx

from app.database.models import GitLabInstance


def ssl_context(verify: bool, ca_pem: str | None) -> ssl.SSLContext | bool:
    if not verify:
        return False
    ctx = ssl.create_default_context()
    if ca_pem:
        ctx.load_verify_locations(cadata=ca_pem)
    return ctx


def build_http_client(instance: GitLabInstance, *, base_url: str | None = None) -> httpx.AsyncClient:
    timeout = httpx.Timeout(instance.api_timeout_seconds or 30, connect=instance.connect_timeout_seconds or 10)
    return httpx.AsyncClient(
        base_url=base_url or instance.api_url.rstrip("/"),
        timeout=timeout,
        verify=ssl_context(instance.ssl_verify, instance.ca_cert_pem),
        proxy=instance.proxy_url or None,
        headers={"User-Agent": "CodePilot-Enterprise"},
        follow_redirects=False,
    )
