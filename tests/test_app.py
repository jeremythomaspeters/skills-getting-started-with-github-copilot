import xml.etree.ElementTree as ET

from fastapi import HTTPException
from fastapi.testclient import TestClient

from src import app as rss_app


def test_discover_articles_filters_external_navigation_and_duplicates():
    html = """
    <html><head><title>Example Journal</title></head><body>
      <a href="/news/first">A useful first story</a>
      <a href="/news/first#comments">A useful first story</a>
      <a href="https://other.example/story">External story</a>
      <a href="/about">About our team</a>
      <a href="/assets/banner.png">Site banner image</a>
      <a href="/news/second">A useful second story</a>
    </body></html>
    """

    title, articles = rss_app.discover_articles("https://example.com/", html)

    assert title == "Example Journal"
    assert articles == [
        {"title": "A useful first story", "link": "https://example.com/news/first"},
        {"title": "A useful second story", "link": "https://example.com/news/second"},
    ]


def test_build_rss_escapes_content_and_contains_publisher_details():
    xml = rss_app.build_rss(
        "https://example.com/",
        "Example & Journal",
        "Publisher <One>",
        "editor@example.com",
        [{"title": "News & updates", "link": "https://example.com/news?id=1&source=home"}],
    )

    channel = ET.fromstring(xml).find("channel")
    assert channel is not None
    assert channel.findtext("title") == "Example & Journal"
    assert channel.findtext("managingEditor") == "editor@example.com (Publisher <One>)"
    item = channel.find("item")
    assert item is not None
    assert item.findtext("title") == "News & updates"
    assert item.findtext("guid") == "https://example.com/news?id=1&source=home"


def test_generate_endpoint_returns_feed(monkeypatch):
    monkeypatch.setattr(
        rss_app,
        "fetch_website",
        lambda url: ("https://example.com/news", "<title>Example News</title><a href='/story'>Latest story</a>"),
    )
    client = TestClient(rss_app.app)

    response = client.post(
        "/api/generate",
        json={
            "website_url": "https://example.com/news",
            "publisher_name": "Example News",
            "publisher_email": "editor@example.com",
        },
    )

    assert response.status_code == 200
    assert response.json()["site_title"] == "Example News"
    assert response.json()["articles"] == [
        {"title": "Latest story", "link": "https://example.com/story"}
    ]
    assert "<rss version=" in response.json()["feed_xml"]


def test_private_resolved_address_is_rejected(monkeypatch):
    monkeypatch.setattr(
        rss_app.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(None, None, None, None, ("127.0.0.1", 80))],
    )

    try:
        rss_app._validated_target("http://example.test/")
    except HTTPException as error:
        assert error.status_code == 400
        assert "public IP" in error.detail
    else:
        raise AssertionError("Private address should be rejected.")
