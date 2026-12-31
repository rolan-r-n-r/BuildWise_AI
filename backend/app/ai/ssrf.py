"""
ssrf.py — Server-Side Request Forgery (SSRF) validation guard for custom AI provider endpoints (e.g. Ollama).
Prevents requests to private network ranges, loopback addresses in production, cloud metadata services,
IPv4-mapped IPv6 bypasses, redirects, and DNS rebinding (TOCTOU) by pinning the validated resolved IP
at the transport connection layer while preserving original Host header and TLS SNI verification.
"""
import ipaddress
import socket
from typing import Tuple, Union
from urllib.parse import urlparse
import httpx
from app.config import settings


class SSRFValidationError(Exception):
    """Raised when an outbound URL violates network security boundaries."""
    pass


# Prohibited AWS/GCP/Azure/OpenStack metadata IP addresses
BLOCKED_METADATA_IPS = {
    "169.254.169.254",  # AWS/GCP/Azure link-local metadata
    "metadata.google.internal",
    "169.254.169.250",
    "169.254.169.251",
}

IPAddress = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]


def _check_single_ip(ip: IPAddress, *, is_prod: bool, allow_localhost_in_dev: bool) -> None:
    """Validate one parsed IP address against SSRF policy."""
    candidates = [ip]
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        candidates.append(mapped)

    for addr in candidates:
        if addr.is_link_local:
            raise SSRFValidationError(
                "Outbound requests to link-local addresses (e.g. cloud metadata) are prohibited."
            )
        if addr.is_unspecified or addr.is_multicast or (addr.is_reserved and not addr.is_loopback):
            raise SSRFValidationError(
                "Outbound requests to unspecified, multicast, or reserved addresses are prohibited."
            )
        if is_prod:
            if addr.is_loopback:
                raise SSRFValidationError(
                    "In production, 'localhost' or '127.0.0.1' points to the cloud server, not your local device. "
                    "To use Ollama in production, please supply a publicly reachable or tunnelled HTTPS URL "
                    "(e.g., ngrok, Cloudflare Tunnel)."
                )
            if addr.is_private:
                raise SSRFValidationError(
                    "Requests to private RFC1918/ULA subnets are prohibited in production."
                )
            if not addr.is_global:
                raise SSRFValidationError(
                    "Requests to non-public IP ranges (e.g. CGNAT/internal mesh) are prohibited in production."
                )
        else:
            if addr.is_loopback and not allow_localhost_in_dev:
                raise SSRFValidationError(
                    "Requests to loopback addresses are not permitted in this mode."
                )


def _resolve_and_validate_host(
    hostname: str,
    *,
    is_prod: bool,
    allow_localhost_in_dev: bool,
) -> Tuple[IPAddress, ...]:
    clean_hostname = hostname.strip().lower().strip("[]")
    if clean_hostname in BLOCKED_METADATA_IPS:
        raise SSRFValidationError(
            "Access to cloud provider metadata endpoints is strictly prohibited."
        )

    ips = []
    try:
        ips.append(ipaddress.ip_address(clean_hostname))
    except ValueError:
        try:
            addr_info = socket.getaddrinfo(clean_hostname, None)
            for item in addr_info:
                ip_str = item[4][0]
                try:
                    ips.append(ipaddress.ip_address(ip_str))
                except ValueError:
                    pass
        except Exception as dns_err:
            raise SSRFValidationError(
                f"Failed to resolve hostname '{clean_hostname}': {dns_err}"
            ) from dns_err

    if not ips:
        raise SSRFValidationError(
            f"Could not resolve any valid IP addresses for host '{clean_hostname}'."
        )

    for resolved_ip in ips:
        _check_single_ip(
            resolved_ip,
            is_prod=is_prod,
            allow_localhost_in_dev=allow_localhost_in_dev,
        )
    return tuple(ips)


def validate_outbound_url_and_resolve(
    url: str,
    allow_localhost_in_dev: bool = True,
) -> Tuple[str, str]:
    """Validate an outbound URL and return ``(normalized_url, pinned_ip_str)``."""
    clean_url = (url or "").strip()
    if not clean_url:
        raise SSRFValidationError("Endpoint URL cannot be empty.")

    parsed = urlparse(clean_url)
    if parsed.scheme.lower() not in ("http", "https"):
        raise SSRFValidationError(
            f"Invalid protocol scheme '{parsed.scheme}'. Only 'http' and 'https' are permitted."
        )

    hostname = parsed.hostname
    if not hostname:
        raise SSRFValidationError("Endpoint URL is missing a valid hostname.")

    ips = _resolve_and_validate_host(
        hostname,
        is_prod=settings.is_production,
        allow_localhost_in_dev=allow_localhost_in_dev,
    )
    # Prefer IPv4 when available for widest container compatibility, else first IPv6
    chosen = next((ip for ip in ips if isinstance(ip, ipaddress.IPv4Address)), ips[0])
    return clean_url, str(chosen)


def validate_outbound_url(url: str, allow_localhost_in_dev: bool = True) -> str:
    """
    Validates that a URL is a secure, well-formed HTTP/HTTPS endpoint.
    Blocks cloud metadata endpoints, invalid schemes, IPv4-mapped IPv6 bypasses,
    and in production blocks loopback & private subnets.

    Returns the normalized URL string if safe.
    """
    clean_url, _ = validate_outbound_url_and_resolve(
        url, allow_localhost_in_dev=allow_localhost_in_dev
    )
    return clean_url


def _make_pinned_async_transport(
    expected_host: str,
    pinned_ip: str,
    is_prod: bool,
    allow_localhost_in_dev: bool,
) -> httpx.AsyncHTTPTransport:
    from httpcore._backends.anyio import AnyIOBackend

    class _PinnedAsyncBackend(AnyIOBackend):
        async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
            if host.strip().lower().strip("[]") == expected_host:
                target = pinned_ip
            else:
                ips = _resolve_and_validate_host(
                    host, is_prod=is_prod, allow_localhost_in_dev=allow_localhost_in_dev
                )
                target = str(next((ip for ip in ips if isinstance(ip, ipaddress.IPv4Address)), ips[0]))
            return await super().connect_tcp(
                target, port, timeout=timeout, local_address=local_address, socket_options=socket_options
            )

    transport = httpx.AsyncHTTPTransport()
    transport._pool._network_backend = _PinnedAsyncBackend()
    return transport


def _make_pinned_sync_transport(
    expected_host: str,
    pinned_ip: str,
    is_prod: bool,
    allow_localhost_in_dev: bool,
) -> httpx.HTTPTransport:
    from httpcore._backends.sync import SyncBackend

    class _PinnedSyncBackend(SyncBackend):
        def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
            if host.strip().lower().strip("[]") == expected_host:
                target = pinned_ip
            else:
                ips = _resolve_and_validate_host(
                    host, is_prod=is_prod, allow_localhost_in_dev=allow_localhost_in_dev
                )
                target = str(next((ip for ip in ips if isinstance(ip, ipaddress.IPv4Address)), ips[0]))
            return super().connect_tcp(
                target, port, timeout=timeout, local_address=local_address, socket_options=socket_options
            )

    transport = httpx.HTTPTransport()
    transport._pool._network_backend = _PinnedSyncBackend()
    return transport


def create_ssrf_safe_async_client(
    url: str,
    *,
    timeout: float = 5.0,
    allow_localhost_in_dev: bool = True,
) -> Tuple[str, httpx.AsyncClient]:
    """Validate URL once, pin its resolved IP against DNS rebinding, and disable redirects."""
    clean_url, pinned_ip = validate_outbound_url_and_resolve(
        url, allow_localhost_in_dev=allow_localhost_in_dev
    )
    expected_host = (urlparse(clean_url).hostname or "").strip().lower().strip("[]")
    transport = _make_pinned_async_transport(
        expected_host, pinned_ip, settings.is_production, allow_localhost_in_dev
    )
    return clean_url, httpx.AsyncClient(
        timeout=timeout,
        transport=transport,
        follow_redirects=False,
        trust_env=False,
    )


def create_ssrf_safe_sync_client(
    url: str,
    *,
    timeout: float = 6.0,
    allow_localhost_in_dev: bool = True,
) -> Tuple[str, httpx.Client]:
    """Synchronous variant: validate URL once, pin resolved IP, and disable redirects."""
    clean_url, pinned_ip = validate_outbound_url_and_resolve(
        url, allow_localhost_in_dev=allow_localhost_in_dev
    )
    expected_host = (urlparse(clean_url).hostname or "").strip().lower().strip("[]")
    transport = _make_pinned_sync_transport(
        expected_host, pinned_ip, settings.is_production, allow_localhost_in_dev
    )
    return clean_url, httpx.Client(
        timeout=timeout,
        transport=transport,
        follow_redirects=False,
        trust_env=False,
    )
