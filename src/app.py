"""Website-to-RSS feed generator."""

from datetime import datetime, timezone
from email.message import Message
from html.parser import HTMLParser
import http.client
import ipaddress
import re
import socket
import ssl
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit, urlunsplit
import xml.etree.ElementTree as ET

from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


MAX_PAGE_BYTES = 2 * 1024 * 1024
MAX_ARTICLES = 20
REQUEST_TIMEOUT = 8
REDIRECT_STATUSES = {301, 302, 303, 307, 308}
NON_ARTICLE_PATHS = {
    "about", "contact", "privacy", "terms", "login", "search", "tags",
    "category", "author", "page", "subscribe", "feed", "rss",
}
NON_ARTICLE_EXTENSIONS = {
    ".css", ".gif", ".ico", ".jpeg", ".jpg", ".js", ".json", ".png",
    ".pdf", ".svg", ".webp", ".xml", ".zip",
}

app = FastAPI(title="RSS Generator", description="Generate an RSS feed from a website.")
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")


class GenerateRequest(BaseModel):
    website_url: str = Field(min_length=1, max_length=2048)
    publisher_name: str = Field(min_length=1, max_length=200)
    publisher_email: str = Field(min_length=3, max_length=254)


class ArticleLinkParser(HTMLParser):
    """Collect a document title and readable anchor text from an HTML page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.links: list[tuple[str, str]] = []
        self._in_title = False
        self._current_href: str | None = None
        self._current_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag == "a" and self._current_href is None:
            self._current_href = attributes.get("href")
            self._current_text = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag == "a" and self._current_href is not None:
            text = " ".join("".join(self._current_text).split())
            self.links.append((self._current_href, text))
            self._current_href = None
            self._current_text = []

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
        if self._current_href is not None:
            self._current_text.append(data)


def _validated_target(url: str) -> tuple[str, str, int, str, str]:
    """Validate a public HTTP(S) target and return its pinned address and request path."""
    try:
        parsed = urlsplit(url.strip())
        port = parsed.port
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Enter a valid website URL.") from exc

    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise HTTPException(status_code=400, detail="Use a complete http:// or https:// website URL.")
    if parsed.username is not None or parsed.password is not None:
        raise HTTPException(status_code=400, detail="Website URLs cannot include login credentials.")

    try:
        hostname = parsed.hostname.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise HTTPException(status_code=400, detail="Enter a valid website hostname.") from exc
    port = port or (443 if parsed.scheme == "https" else 80)
    if port != (443 if parsed.scheme == "https" else 80):
        raise HTTPException(status_code=400, detail="Only standard HTTP and HTTPS ports are supported.")

    try:
        addresses = {
            ipaddress.ip_address(result[4][0])
            for result in socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
        }
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="The website hostname could not be resolved.") from exc

    if not addresses or any(not address.is_global for address in addresses):
        raise HTTPException(status_code=400, detail="The website must resolve only to public IP addresses.")

    address = str(sorted(addresses, key=lambda item: (item.version, int(item)))[0])
    path = quote(parsed.path or "/", safe="/%:@!$&'()*+,;=-._~")
    query = quote(parsed.query, safe="/?%:@!$&'()*+,;=-._~")
    request_target = urlunsplit(("", "", path, query, ""))
    host_header = f"[{hostname}]" if ":" in hostname else hostname
    if port != (443 if parsed.scheme == "https" else 80):
        host_header = f"{host_header}:{port}"
    return parsed.scheme, hostname, port, address, f"{request_target}\n{host_header}"


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, address: str) -> None:
        super().__init__(host, port, timeout=REQUEST_TIMEOUT)
        self._address = address

    def connect(self) -> None:
        self.sock = socket.create_connection((self._address, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, port: int, address: str) -> None:
        super().__init__(host, port, timeout=REQUEST_TIMEOUT, context=ssl.create_default_context())
        self._address = address

    def connect(self) -> None:
        raw_socket = socket.create_connection((self._address, self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw_socket, server_hostname=self.host)


def fetch_website(url: str) -> tuple[str, str]:
    """Fetch a public HTML page without following unvalidated redirects or DNS changes."""
    current_url = url
    for redirect_count in range(4):
        scheme, hostname, port, address, target_and_host = _validated_target(current_url)
        request_target, host_header = target_and_host.split("\n", 1)
        connection_class = _PinnedHTTPSConnection if scheme == "https" else _PinnedHTTPConnection
        connection = connection_class(hostname, port, address)
        try:
            connection.request(
                "GET",
                request_target,
                headers={
                    "Host": host_header,
                    "User-Agent": "RSSGenerator/1.0",
                    "Accept": "text/html,application/xhtml+xml",
                    "Connection": "close",
                },
            )
            response = connection.getresponse()
            if response.status in REDIRECT_STATUSES:
                location = response.getheader("Location")
                if not location or redirect_count == 3:
                    raise HTTPException(status_code=502, detail="The website redirected too many times.")
                current_url = urljoin(current_url, location)
                continue
            if response.status < 200 or response.status >= 300:
                raise HTTPException(status_code=502, detail=f"The website returned HTTP {response.status}.")
            content_type = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
            if content_type not in {"text/html", "application/xhtml+xml"}:
                raise HTTPException(status_code=422, detail="The website did not return an HTML page.")
            if response.getheader("Content-Encoding", "identity").lower() not in {"", "identity"}:
                raise HTTPException(status_code=422, detail="Compressed website pages are not supported.")
            content = response.read(MAX_PAGE_BYTES + 1)
            if len(content) > MAX_PAGE_BYTES:
                raise HTTPException(status_code=413, detail="The website page is too large to process.")
            charset = Message()
            charset["content-type"] = response.getheader("Content-Type", "")
            encoding = charset.get_content_charset() or "utf-8"
            try:
                return current_url, content.decode(encoding, errors="replace")
            except LookupError:
                return current_url, content.decode("utf-8", errors="replace")
        except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
            raise HTTPException(status_code=502, detail="Could not retrieve the website page.") from exc
        finally:
            connection.close()

    raise HTTPException(status_code=502, detail="The website redirected too many times.")


def discover_articles(page_url: str, html: str) -> tuple[str, list[dict[str, str]]]:
    parser = ArticleLinkParser()
    parser.feed(html)
    page_title = " ".join("".join(parser.title_parts).split())
    base = urlsplit(page_url)
    base_origin = (base.scheme, base.hostname, base.port or (443 if base.scheme == "https" else 80))
    articles: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    for href, title in parser.links:
        title = " ".join(title.split())
        if not href or not title or len(title) < 4:
            continue
        try:
            article_url = urlsplit(urljoin(page_url, href))
        except ValueError:
            continue
        article_origin = (
            article_url.scheme,
            article_url.hostname,
            article_url.port or (443 if article_url.scheme == "https" else 80),
        )
        if article_origin != base_origin:
            continue
        path = article_url.path.rstrip("/") or "/"
        path_parts = {part.lower() for part in path.split("/") if part}
        if path == base.path.rstrip("/") or path_parts & NON_ARTICLE_PATHS:
            continue
        if Path(path).suffix.lower() in NON_ARTICLE_EXTENSIONS:
            continue
        canonical_url = urlunsplit(
            (article_url.scheme, article_url.netloc, article_url.path or "/", article_url.query, "")
        )
        if canonical_url in seen_urls:
            continue
        seen_urls.add(canonical_url)
        articles.append({"title": title, "link": canonical_url})
        if len(articles) == MAX_ARTICLES:
            break
    return page_title, articles


def build_rss(
    website_url: str,
    site_title: str,
    publisher_name: str,
    publisher_email: str,
    articles: list[dict[str, str]],
) -> str:
    channel_title = site_title or urlsplit(website_url).hostname or website_url
    description = f"Latest articles from {channel_title}, published by {publisher_name}."
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = channel_title
    ET.SubElement(channel, "link").text = website_url
    ET.SubElement(channel, "description").text = description
    ET.SubElement(channel, "lastBuildDate").text = datetime.now(timezone.utc).strftime(
        "%a, %d %b %Y %H:%M:%S GMT"
    )
    ET.SubElement(channel, "managingEditor").text = f"{publisher_email} ({publisher_name})"

    for article in articles:
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = article["title"]
        ET.SubElement(item, "link").text = article["link"]
        ET.SubElement(item, "guid", {"isPermaLink": "true"}).text = article["link"]
        ET.SubElement(item, "description").text = article["title"]
    return ET.tostring(rss, encoding="unicode", xml_declaration=True)


@app.get("/")
def root() -> RedirectResponse:
    return RedirectResponse(url="/static/index.html")


@app.post("/api/generate")
def generate_feed(request: GenerateRequest) -> dict[str, object]:
    publisher_name = request.publisher_name.strip()
    publisher_email = request.publisher_email.strip()
    if not publisher_name:
        raise HTTPException(status_code=422, detail="Enter the publisher name.")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", publisher_email):
        raise HTTPException(status_code=422, detail="Enter a valid publisher email address.")

    page_url, html = fetch_website(request.website_url)
    site_title, articles = discover_articles(page_url, html)
    feed_xml = build_rss(
        page_url,
        site_title,
        publisher_name,
        publisher_email,
        articles,
    )
    return {"site_title": site_title, "articles": articles, "feed_xml": feed_xml}
