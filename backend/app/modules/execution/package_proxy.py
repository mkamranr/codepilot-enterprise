"""Package proxy: the only service sandbox dependency steps can reach.

An HTTP forward proxy (``CONNECT`` for HTTPS, absolute-form requests for plain-HTTP mirrors) that only connects to
hosts on the allow-list. The allow-list is written by the sandbox worker from Admin Settings → Execution → Package
sources (``<EXECUTION_DATA_DIR>/.package-proxy/allowlist.json``) and re-read whenever it changes.

Runs as its own container, attached to the internal dependency network and to an egress network, and nothing else:
no database, no Redis, no secrets. Standard library only, so importing it needs no application settings.

Rules:
- ``pypi.org`` allows that host on ports 443 and 80; ``*.example.com`` allows sub-domains; ``host:8081`` allows
  exactly that port.
- Loopback, link-local (cloud metadata), multicast and unspecified addresses are always refused, whatever the name
  resolves to. Private addresses are allowed only for names on the allow-list (internal mirrors).
- ``PACKAGE_PROXY_UPSTREAM`` (``http://[user:pass@]proxy:port``) chains to a corporate proxy.

    python -m app.modules.execution.package_proxy
"""

import asyncio
import base64
import contextlib
import ipaddress
import json
import logging
import os
import socket
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

log = logging.getLogger("codepilot.package_proxy")
MAX_HEADER = 32 * 1024
CONNECT_TIMEOUT = 20
IDLE_TIMEOUT = 300
DEFAULT_PORTS = {80, 443}


class Allowlist:
    def __init__(self, path: Path | None, static: list[str] | None = None) -> None:
        self.path = path
        self._mtime = -1.0
        self.hosts: list[str] = [h.lower() for h in (static or [])]

    def refresh(self) -> None:
        if self.path is None:
            return
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            return
        if mtime != self._mtime:
            try:
                self.hosts = [str(h).lower() for h in json.loads(self.path.read_text("utf-8")).get("hosts", [])]
                self._mtime = mtime
                log.info("allow-list loaded: %s", ", ".join(self.hosts) or "(empty)")
            except (OSError, ValueError):
                log.warning("allow-list %s is unreadable; keeping the previous one", self.path)

    def allows(self, host: str, port: int) -> bool:
        host = host.lower().rstrip(".")
        for entry in self.hosts:
            name, _, eport = entry.partition(":")
            if eport:
                if not eport.isdigit() or int(eport) != port:
                    continue
            elif port not in DEFAULT_PORTS:
                continue
            if name.startswith("*."):
                if host.endswith(name[1:]) and host != name[2:]:
                    return True
            elif host == name:
                return True
        return False


def address_refused(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_unspecified or addr.is_reserved


def split_host_port(target: str, default_port: int) -> tuple[str, int]:
    if target.startswith("["):
        host, _, rest = target[1:].partition("]")
        port = rest.lstrip(":")
    else:
        host, _, port = target.rpartition(":") if target.count(":") == 1 else (target, "", "")
    if not port:
        return host, default_port
    if not port.isdigit() or not 0 < int(port) < 65536:
        raise ValueError("bad port")
    return host, int(port)


class PackageProxy:
    def __init__(self, allowlist: Allowlist, upstream: str | None = None, refuse=None) -> None:
        self.allowlist = allowlist
        self.refuse = refuse or address_refused
        self.upstream = urlsplit(upstream) if upstream else None
        self.stats = {"allowed": 0, "denied": 0}

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=30)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError, ConnectionError):
            writer.close()
            return
        try:
            request_line, *header_lines = head.decode("latin-1").split("\r\n")
            method, target, version = request_line.split(" ", 2)
            if method.upper() == "CONNECT":
                host, port = split_host_port(target, 443)
                await self._tunnel(reader, writer, host, port, peer)
            else:
                parts = urlsplit(target)
                if parts.scheme != "http" or not parts.hostname:
                    await self._reply(writer, 400, "Only CONNECT and absolute http:// requests are supported")
                    return
                await self._forward(reader, writer, method, parts, version, header_lines, peer)
        except ValueError:
            await self._reply(writer, 400, "Bad request")
        except Exception:  # never let one connection kill the proxy
            log.exception("proxy error")
            with contextlib.suppress(Exception):
                await self._reply(writer, 502, "Proxy error")

    async def _reply(self, writer: asyncio.StreamWriter, code: int, text: str) -> None:
        reason = {200: "Connection established", 400: "Bad Request", 403: "Forbidden", 502: "Bad Gateway",
                  504: "Gateway Timeout"}.get(code, "Error")
        body = (text + "\n").encode()
        writer.write(f"HTTP/1.1 {code} {reason}\r\nContent-Type: text/plain\r\nContent-Length: {len(body)}\r\n"
                     "Connection: close\r\n\r\n".encode() + body)
        with contextlib.suppress(Exception):
            await writer.drain()
        writer.close()

    def _permitted(self, host: str, port: int, peer) -> bool:
        self.allowlist.refresh()
        ok = self.allowlist.allows(host, port)
        self.stats["allowed" if ok else "denied"] += 1
        log.info(json.dumps({"event": "package_proxy.connect", "host": host, "port": port, "allowed": ok,
                             "client": peer[0] if peer else None}))
        return ok

    async def _open(self, host: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        loop = asyncio.get_running_loop()
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        ips = [i[4][0] for i in infos]
        if not ips or any(self.refuse(ip) for ip in ips):
            raise PermissionError(f"{host} resolves to a refused address")
        return await asyncio.wait_for(asyncio.open_connection(ips[0], port), timeout=CONNECT_TIMEOUT)

    def _upstream_auth(self) -> str:
        u = self.upstream
        if u and u.username:
            token = base64.b64encode(f"{u.username}:{u.password or ''}".encode()).decode()
            return f"Proxy-Authorization: Basic {token}\r\n"
        return ""

    async def _tunnel(self, reader, writer, host: str, port: int, peer) -> None:
        if not self._permitted(host, port, peer):
            await self._reply(writer, 403, f"{host}:{port} is not an allowed package source")
            return
        try:
            if self.upstream:
                ur, uw = await asyncio.wait_for(asyncio.open_connection(
                    self.upstream.hostname, self.upstream.port or 3128), timeout=CONNECT_TIMEOUT)
                uw.write(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n{self._upstream_auth()}\r\n"
                         .encode())
                await uw.drain()
                resp = await asyncio.wait_for(ur.readuntil(b"\r\n\r\n"), timeout=CONNECT_TIMEOUT)
                if b" 200" not in resp.split(b"\r\n", 1)[0]:
                    uw.close()
                    await self._reply(writer, 502, "Upstream proxy refused the connection")
                    return
            else:
                ur, uw = await self._open(host, port)
        except PermissionError as exc:
            await self._reply(writer, 403, str(exc))
            return
        except (OSError, TimeoutError, asyncio.IncompleteReadError):
            await self._reply(writer, 504, f"Could not connect to {host}:{port}")
            return
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await writer.drain()
        await self._pipe(reader, writer, ur, uw)

    async def _forward(self, reader, writer, method, parts, version, header_lines, peer) -> None:
        host, port = parts.hostname or "", parts.port or 80
        if not self._permitted(host, port, peer):
            await self._reply(writer, 403, f"{host}:{port} is not an allowed package source")
            return
        headers = [h for h in header_lines if h and not h.lower().startswith(("proxy-", "connection:"))]
        try:
            if self.upstream:
                ur, uw = await asyncio.wait_for(asyncio.open_connection(
                    self.upstream.hostname, self.upstream.port or 3128), timeout=CONNECT_TIMEOUT)
                line = f"{method} {parts.geturl()} {version}\r\n{self._upstream_auth()}"
            else:
                ur, uw = await self._open(host, port)
                path = parts.path or "/"
                line = f"{method} {path}{'?' + parts.query if parts.query else ''} {version}\r\n"
        except PermissionError as exc:
            await self._reply(writer, 403, str(exc))
            return
        except (OSError, TimeoutError):
            await self._reply(writer, 504, f"Could not connect to {host}:{port}")
            return
        uw.write((line + "\r\n".join(headers) + "\r\nConnection: close\r\n\r\n").encode("latin-1"))
        await uw.drain()
        await self._pipe(reader, writer, ur, uw)

    async def _pipe(self, cr, cw, ur, uw) -> None:
        async def copy(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
            try:
                while True:
                    data = await asyncio.wait_for(src.read(65536), timeout=IDLE_TIMEOUT)
                    if not data:
                        break
                    dst.write(data)
                    await dst.drain()
            except (ConnectionError, TimeoutError, asyncio.IncompleteReadError):
                pass
            finally:
                with contextlib.suppress(Exception):
                    if dst.can_write_eof():
                        dst.write_eof()

        await asyncio.gather(copy(cr, uw), copy(ur, cw))
        for w in (uw, cw):
            with contextlib.suppress(Exception):
                w.close()


async def serve(host: str = "0.0.0.0", port: int = 3128) -> None:  # noqa: S104 - container-internal listener
    path = os.environ.get("PACKAGE_PROXY_ALLOWLIST_FILE")
    static = [h for h in os.environ.get("PACKAGE_PROXY_ALLOWED_HOSTS", "").split(",") if h.strip()]
    proxy = PackageProxy(Allowlist(Path(path) if path else None, static),
                         os.environ.get("PACKAGE_PROXY_UPSTREAM") or None)
    server = await asyncio.start_server(proxy.handle, host, port, limit=MAX_HEADER)
    log.info("package proxy listening on %s:%s (allow-list %s)", host, port, path or "static")
    async with server:
        await server.serve_forever()


def main() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), stream=sys.stdout,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.Formatter.converter = time.gmtime
    asyncio.run(serve(port=int(os.environ.get("PACKAGE_PROXY_PORT", "3128"))))


if __name__ == "__main__":
    main()
