"""Explicit host/origin allowlists for the mounted Streamable HTTP service."""

import os
import re

from mcp.server.transport_security import TransportSecuritySettings

_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def build_transport_security() -> TransportSecuritySettings:
    """Allow the internal MCP client and one configured public HTTPS hostname."""
    hostname = (
        os.getenv("TWIGGY_PUBLIC_HOST")
        or os.getenv("RENDER_EXTERNAL_HOSTNAME")
        or ""
    ).strip().lower()

    hosts = ["127.0.0.1", "127.0.0.1:*", "localhost", "localhost:*",
             "[::1]", "[::1]:*"]
    origins = [
        f"http://{host}" for host in hosts
    ]

    if hostname:
        if len(hostname) > 253 or any(
            not _DNS_LABEL.fullmatch(label) for label in hostname.split(".")
        ):
            raise ValueError(
                "TWIGGY_PUBLIC_HOST must be a DNS hostname without scheme, port or path."
            )
        hosts.extend([hostname, f"{hostname}:443"])
        origins.extend([f"https://{hostname}", f"https://{hostname}:443"])

    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=hosts,
        allowed_origins=origins,
    )
