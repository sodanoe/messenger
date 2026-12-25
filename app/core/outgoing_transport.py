"""Strict, DNS-pinned HTTPS delivery for explicitly allowed public hosts.

No urllib proxy configuration, redirects, arbitrary ports or response body.
The TLS peer is authenticated against the original DNS hostname, not the
resolved address, and each connection uses only an already validated IP.
"""
import asyncio
import hashlib
import hmac
import ipaddress
import re
import socket
import ssl
from dataclasses import dataclass
from urllib.parse import urlsplit


class BlockedTarget(ValueError):
    """Invalid destination or DNS answer; do not retry an unsafe delivery."""


_HOST = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+\Z")


def canonical_host(value: str) -> str:
    host = value.lower()
    if len(host) > 253 or not _HOST.fullmatch(host) or host.rsplit(".",1)[-1].isdigit():
        raise BlockedTarget("Invalid webhook hostname")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return host
    raise BlockedTarget("IP-literal webhook destinations are forbidden")


def parse_allowed_hosts(raw: str) -> frozenset[str]:
    return frozenset(canonical_host(host.strip()) for host in raw.split(",") if host.strip())


@dataclass(frozen=True)
class Target:
    host: str
    path: str


def parse_target(url: str, allowed_hosts: frozenset[str]) -> Target:
    if not url.isascii() or any(ord(char) <= 32 or ord(char) == 127 for char in url) or "\\" in url:
        raise BlockedTarget("Invalid webhook URL")
    try:
        parsed = urlsplit(url)
        host = canonical_host(parsed.hostname or "")
        port = parsed.port
    except ValueError as exc:
        raise BlockedTarget("Invalid webhook URL") from exc
    if (parsed.scheme != "https" or parsed.username is not None or parsed.password is not None
            or parsed.netloc.lower() not in (host,host+":443") or port not in (None,443) or "?" in url or "#" in url or host not in allowed_hosts):
        raise BlockedTarget("Webhook URL must use an allowed HTTPS host without credentials, query or fragment")
    path = parsed.path or "/"
    if not path.startswith("/") or path.startswith("//") or re.search(r"%0[ad]",path,re.I):
        raise BlockedTarget("Invalid webhook path")
    return Target(host,path)


def validated_ips(addresses: list[str]) -> list[str]:
    result = set()
    for raw in addresses:
        try:
            address = ipaddress.ip_address(raw)
        except ValueError as exc:
            raise BlockedTarget("Invalid webhook DNS answer") from exc
        if (not address.is_global or address.is_private or address.is_loopback or address.is_link_local
                or address.is_multicast or address.is_reserved or address.is_unspecified
                or isinstance(address,ipaddress.IPv6Address) and (
                    address.ipv4_mapped is not None or address.is_site_local or address.scope_id is not None
                    or address not in ipaddress.ip_network("2000::/3")
                    or address in ipaddress.ip_network("2002::/16")
                    or address in ipaddress.ip_network("2001::/32"))
                or isinstance(address,ipaddress.IPv4Address) and address in ipaddress.ip_network("168.63.129.16/32")):
            raise BlockedTarget("Webhook DNS resolved to a non-public address")
        result.add(address)
    if not result:
        raise BlockedTarget("Webhook host did not resolve")
    return [str(ip) for ip in sorted(result,key=lambda ip:(ip.version,int(ip)))]


async def resolve_ips(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host,443,type=socket.SOCK_STREAM,proto=socket.IPPROTO_TCP)
    return validated_ips([info[4][0] for info in infos])


def sign_payload(secret: str, timestamp: int, body: bytes) -> str:
    return "sha256="+hmac.new(secret.encode("ascii"),str(timestamp).encode()+b"."+body,hashlib.sha256).hexdigest()


async def _post_pinned(target: Target, ip: str, body: bytes, headers: dict[str,str]) -> int:
    # AI_NUMERICHOST explicitly disables a second DNS lookup, while SNI and
    # hostname verification still use the original allowlisted host.
    reader,writer = await asyncio.open_connection(
        ip,443,ssl=ssl.create_default_context(),server_hostname=target.host,
        flags=socket.AI_NUMERICHOST,ssl_handshake_timeout=4,limit=8192,
    )
    try:
        lines = [f"POST {target.path} HTTP/1.1",f"Host: {target.host}",
                 "Content-Type: application/json",f"Content-Length: {len(body)}","Connection: close",
                 *(f"{name}: {value}" for name,value in headers.items()),"",""]
        writer.write("\r\n".join(lines).encode("ascii")+body)
        await writer.drain()
        # A status line is all we need. Never buffer or parse the untrusted body.
        line = await reader.readline()
        match = re.fullmatch(rb"HTTP/1\.[01] ([1-5][0-9]{2})(?: [^\r\n]*)?\r\n",line)
        if not match:
            raise OSError("Invalid webhook HTTP response")
        return int(match.group(1))
    finally:
        writer.close()
        # Abort promptly if an adversarial peer refuses TLS shutdown.
        try:
            await asyncio.wait_for(writer.wait_closed(),timeout=.5)
        except asyncio.CancelledError:
            writer.transport.abort()
            raise
        except (OSError,TimeoutError):
            writer.transport.abort()


async def send_signed(url: str, allowed_hosts: frozenset[str], secret: str, delivery_id: int,
                      timestamp: int, body: bytes) -> int:
    if len(body)>262144:
        raise BlockedTarget("Webhook payload too large")
    target = parse_target(url,allowed_hosts)
    signature = sign_payload(secret,timestamp,body)
    async with asyncio.timeout(10):
        ips = await resolve_ips(target.host)
        # One bounded connection per attempt. Non-public answers fail closed
        # even if a different address in the same DNS response is public.
        return await _post_pinned(target,ips[0],body,{
            "X-Messenger-Delivery":str(delivery_id),
            "X-Messenger-Timestamp":str(timestamp),
            "X-Messenger-Signature":signature,
        })
