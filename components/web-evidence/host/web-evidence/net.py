"""Reading public web pages fast and safely.

Names are looked up over DNS-over-HTTPS on one open connection: many home routers drop part of the lookups when 20 new names come at once,
and every lost one costs 4-5 seconds. Only public addresses on port 80/443 are contacted, checked on the address really connected to,
also after redirects. A site that refuses automated readers is left alone."""
import ipaddress, socket, time, urllib.parse
import httpcore, httpx

UA = "Mozilla/5.0 (compatible; personal-assistant/1.0)"
MAX_BYTES, MAX_PDF = 4_000_000, 30_000_000                               # half a web page is still useful, half a PDF cannot be opened
DOH = "https://1.1.1.1/dns-query"
_doh = httpx.Client(timeout=1.5, trust_env=False, headers={"Accept": "application/dns-json"}, limits=httpx.Limits(max_connections=16, max_keepalive_connections=16, keepalive_expiry=60))
_names: dict[str, tuple[float, list[str]]] = {}


def lookup(host: str) -> list[str]:
    try: return [str(ipaddress.ip_address(host.strip("[]")))]
    except ValueError: pass
    hit = _names.get(host)
    if hit and time.time() - hit[0] < 600: return hit[1]
    ips = []
    for _ in range(2):
        try:
            ips = [a["data"] for a in _doh.get(DOH, params={"name": host, "type": "A"}).json().get("Answer", []) if a.get("type") == 1]; break
        except Exception: continue                                       # lost: ask once more, then the system
    if not ips:
        try: ips = sorted({a[4][0].split("%")[0] for a in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}, key=lambda i: ":" in i)
        except OSError as x: raise httpcore.ConnectError(f"name not found: {x}")
    if len(_names) > 5000: _names.clear()
    _names[host] = (time.time(), ips); return ips


class Public(httpcore.SyncBackend):
    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        if port not in (80, 443): raise httpcore.ConnectError("port not allowed")
        ips = lookup(host)
        if not ips or not all(ipaddress.ip_address(i).is_global for i in ips): raise httpcore.ConnectError("address is not public")
        return super().connect_tcp(ips[0], port, timeout, local_address, socket_options)


def _client() -> httpx.Client:
    t = httpx.HTTPTransport()
    t._pool = httpcore.ConnectionPool(ssl_context=httpx.create_ssl_context(), network_backend=Public(), max_connections=60, max_keepalive_connections=20, keepalive_expiry=30)
    return httpx.Client(transport=t, timeout=httpx.Timeout(5, connect=2.5, pool=5), trust_env=False, headers={"User-Agent": UA, "Accept": "text/html,application/pdf;q=0.9,*/*;q=0.5", "Accept-Language": "de,en;q=0.7"})


_web = _client()


def fetch(url: str, wait: float = 5.0) -> tuple[str, bytes, str]:
    """(content type, bytes, final address); raises on anything but a page."""
    end = time.time() + wait
    for _ in range(6):
        p = urllib.parse.urlsplit(url)
        if p.scheme not in ("http", "https") or not p.hostname or p.username: raise ValueError("address not allowed")
        left = end - time.time()
        if left <= 0: raise ValueError("too slow")
        with _web.stream("GET", url, timeout=httpx.Timeout(left, connect=min(2.5, left))) as r:
            if r.is_redirect: url = urllib.parse.urljoin(url, r.headers.get("location", "")); continue
            if r.status_code != 200: raise ValueError(f"HTTP {r.status_code} from origin")
            b = bytearray(); most = MAX_PDF if "pdf" in r.headers.get("content-type", "") else MAX_BYTES
            for x in r.iter_bytes():                                     # as it arrives: with a fixed block size a page that drips would never reach the time limit
                b += x
                if len(b) > most or time.time() > end: break
            _web.cookies.clear(); return r.headers.get("content-type", ""), bytes(b), url
    raise ValueError("too many redirects")
