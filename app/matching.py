"""Conservative candidate matching; preserve distinct URL queries and path case."""
from hashlib import sha256
from urllib.parse import urlsplit


def matching_key(url: str, title: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().removeprefix("www.")
    # Only omit scheme-default ports. No query reordering or case folding paths.
    port = parts.port
    if port and port != (443 if parts.scheme == "https" else 80):
        host += f":{port}"
    path = parts.path or "/"
    if path.endswith("/") and not path.endswith("//"):
        path = path[:-1] or "/"
    # Additional exact normalized-title guard against distinct slash resources.
    normalized = " ".join(title.casefold().split())
    return sha256(repr((host, path, parts.query, normalized)).encode()).hexdigest()
