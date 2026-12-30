"""Failure-path and malformed-feed regression tests."""
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.collector import collect_source, parse_feed
from app.db import Base, make_engine
from app.models import Article, CollectionRun, Source


def test_malformed_feed_is_rejected():
    with pytest.raises(Exception):
        parse_feed(b"<rss><channel><item></rss>")


def test_failed_run_is_recorded(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'failed.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        source = Source(name="Fixture", url="https://example.org/rss")
        session.add(source)
        session.commit()
        with pytest.raises(Exception):
            collect_source(session, source, payload=b"<invalid")
        assert session.scalar(select(func.count(Article.id))) == 0
        run = session.scalar(select(CollectionRun))
        assert run is not None
        assert run.status == "failed"
        assert run.error_count == 1
    engine.dispose()


def test_fetch_feed_http_contract(monkeypatch):
    """Controlled responses; no live publisher access is claimed."""
    import ipaddress
    from io import BytesIO
    from urllib.parse import urlsplit
    from app import collector

    requests = []
    status = 200
    payload = b"<rss><channel/></rss>"
    encoding = "identity"

    class Response:
        def __init__(self):
            self.status = status
            self.stream = BytesIO(payload)

        def getheader(self, key, default=None):
            return encoding if key == "Content-Encoding" else default

        def read1(self, n):
            return self.stream.read(n)

    class Conn:
        def connect(self):
            pass

        def request(self, method, path, headers):
            requests.append(path)
            assert method == "GET" and "GhuptaChara" in headers["User-Agent"]

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr(collector, "resolve_public_url", lambda url: (urlsplit(url), "example.org", 443, [ipaddress.ip_address("93.184.216.34")]))
    monkeypatch.setattr(collector, "pinned_connection", lambda *args: Conn())
    assert collector.fetch_feed("https://example.org/rss") == payload
    # A redirect lacking Location is still a malformed HTTP response.
    status = 302
    with pytest.raises(collector.FeedHTTPError) as error:
        collector.fetch_feed("https://example.org/rss")
    assert error.value.status == 302
    assert requests == ["/rss"] * 2
    status = 429
    with pytest.raises(collector.FeedHTTPError):
        collector.fetch_feed("https://example.org/rss")
    status = 200
    payload = b"x" * (collector.MAX_FEED_BYTES + 1)
    with pytest.raises(ValueError, match="maximum size"):
        collector.fetch_feed("https://example.org/rss")
    encoding = "gzip"
    with pytest.raises(ValueError, match="Compressed"):
        collector.fetch_feed("https://example.org/rss")


def test_resolver_rejects_mixed_addresses_and_pin_uses_numeric_host(monkeypatch):
    import ipaddress
    import socket
    from app import collector

    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))])
    with pytest.raises(ValueError, match="public network"):
        collector.resolve_public_url("https://example.org/feed")
    called = []

    class Sock:
        def setsockopt(self, *args):
            pass

        def settimeout(self, timeout):
            pass

        def connect(self, address):
            called.append(address)

        def close(self):
            pass

    monkeypatch.setattr(socket, "socket", lambda *args: Sock())
    conn = collector.pinned_connection("example.org", 80, ipaddress.ip_address("93.184.216.34"), False, 5)
    conn.connect()
    conn.close()
    assert called == [("93.184.216.34", 80)]


def test_https_pin_preserves_tls_hostname(monkeypatch):
    import ipaddress
    import ssl
    import socket
    from app import collector

    seen = []
    context = ssl.create_default_context()
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED

    class Sock:
        def setsockopt(self, *args):
            pass
        def settimeout(self, timeout):
            pass
        def connect(self, address):
            seen.append(address)
        def close(self):
            pass

    def wrap_socket(sock, *, server_hostname):
        seen.append(server_hostname)
        return sock

    monkeypatch.setattr(context, "wrap_socket", wrap_socket)
    monkeypatch.setattr(collector.ssl, "create_default_context", lambda: context)
    monkeypatch.setattr(socket, "socket", lambda *args: Sock())
    conn = collector.pinned_connection("news.example", 443, ipaddress.ip_address("93.184.216.34"), True, 5)
    conn.connect()
    conn.close()
    assert seen == [("93.184.216.34", 443), "news.example"]
