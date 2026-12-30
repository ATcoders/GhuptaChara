"""Strict serialized HTTP origin comparison; never trust arbitrary proxy headers."""
import ipaddress
import re
from urllib.parse import urlsplit


def canonical_origin(value: str, *, configuration: bool = False) -> str:
    """Normalize scheme/host/default port, reject paths, credentials and ambiguity."""
    if (not value or len(value) > 512 or any(not 33 <= ord(c) <= 126 for c in value)
            or "\\" in value or "?" in value or "#" in value):
        raise ValueError("Expected one HTTP(S) origin (scheme, host, optional port)")
    parts = urlsplit(value)
    if (parts.scheme not in {"http", "https"} or not parts.hostname
            or parts.username is not None or parts.password is not None
            or parts.path not in ({"", "/"} if configuration else {""})):
        raise ValueError("Expected one HTTP(S) origin without credentials or path")
    host = parts.hostname.lower()
    if ":" in host:
        if "%" in host:
            raise ValueError("Scoped IPv6 origin not permitted")
        host = f"[{ipaddress.IPv6Address(host).compressed}]"
    elif not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9.]?)?", host) or ".." in host:
        raise ValueError("Invalid origin hostname; use ASCII or IDNA hostname")
    port = parts.port
    raw_host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    raw_netloc = raw_host + (f":{port}" if port is not None else "")
    if parts.netloc.lower() != raw_netloc.lower():
        raise ValueError("Ambiguous origin authority")
    if port == 0 or parts.netloc.endswith(":"):
        raise ValueError("Invalid origin port")
    default_port = 443 if parts.scheme == "https" else 80
    return f"{parts.scheme}://{host}" + (f":{port}" if port is not None and port != default_port else "")


def write_origin_allowed(origins: list[str], expected: str) -> bool:
    """Missing Origin remains allowed for explicit-header non-browser clients."""
    if not origins:
        return True
    if len(origins) != 1:
        return False
    try:
        return canonical_origin(origins[0]) == canonical_origin(expected)
    except ValueError:
        return False
