"""Real public arXiv Atom API and RSS/Atom feed fetchers with strict error reporting."""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import quote_plus, urlparse

import defusedxml.ElementTree as SafeET
import feedparser
import httpx

from core.os_contracts import ResearchItem

_ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


def _clean_whitespace(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", value).strip()


def validate_public_http_url(url: str) -> str:
    """Validate that a feed URL uses http/https and does not target local/private hosts."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Feed URL must be a valid http:// or https:// URL.")

    host = parsed.hostname.lower()
    if host in {"localhost", "127.0.0.1", "::1", "0.0.0.0"} or host.endswith(".local"):
        raise ValueError("Localhost and .local feed URLs are blocked.")

    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError("Private or loopback IP feed URLs are blocked.")
    except ValueError as exc:
        # Not an IP literal (normal domain name) unless our explicit ValueError was raised
        if "blocked" in str(exc):
            raise
    return url.strip()


def parse_arxiv_atom_xml(xml_text: str) -> list[ResearchItem]:
    """Parse arXiv Atom API XML into validated ResearchItem records."""
    root = SafeET.fromstring(xml_text)
    items: list[ResearchItem] = []
    for entry in root.findall("atom:entry", _ATOM_NS):
        raw_id = _clean_whitespace(entry.findtext("atom:id", default="", namespaces=_ATOM_NS))
        title = _clean_whitespace(entry.findtext("atom:title", default="", namespaces=_ATOM_NS))
        summary = _clean_whitespace(entry.findtext("atom:summary", default="", namespaces=_ATOM_NS))
        published = _clean_whitespace(entry.findtext("atom:published", default="", namespaces=_ATOM_NS)) or None
        authors = [
            _clean_whitespace(a.findtext("atom:name", default="", namespaces=_ATOM_NS))
            for a in entry.findall("atom:author", _ATOM_NS)
        ]
        authors = [a for a in authors if a]
        tags = [
            str(cat.attrib.get("term", "")).strip()
            for cat in entry.findall("atom:category", _ATOM_NS)
            if cat.attrib.get("term")
        ]
        if not raw_id or not title:
            continue
        items.append(
            ResearchItem(
                source="arxiv",
                external_id=raw_id,
                title=title,
                summary=summary,
                url=raw_id,
                authors=authors,
                tags=tags,
                published_at=published,
            )
        )
    return items


def parse_rss_feed_xml(xml_text: str, *, feed_url: str, max_results: int = 8) -> list[ResearchItem]:
    """Parse RSS/Atom XML cleanly via feedparser into ResearchItem records."""
    parsed = feedparser.parse(xml_text)
    items: list[ResearchItem] = []
    for entry in (parsed.entries or [])[:max_results]:
        link = _clean_whitespace(getattr(entry, "link", None) or feed_url)
        ext_id = _clean_whitespace(getattr(entry, "id", None) or link)
        title = _clean_whitespace(getattr(entry, "title", None))
        summary = _clean_whitespace(getattr(entry, "summary", None) or getattr(entry, "description", None))
        published = _clean_whitespace(getattr(entry, "published", None) or getattr(entry, "updated", None)) or None
        tags = [
            _clean_whitespace(t.get("term"))
            for t in (getattr(entry, "tags", None) or [])
            if isinstance(t, dict) and t.get("term")
        ]
        if not title:
            continue
        items.append(
            ResearchItem(
                source="rss",
                external_id=ext_id or f"{feed_url}#{len(items)}",
                title=title,
                summary=summary[:1200],
                url=link,
                authors=[],
                tags=tags,
                published_at=published,
            )
        )
    return items


async def fetch_arxiv_discoveries(
    query: str,
    *,
    max_results: int = 6,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[list[ResearchItem], str | None]:
    """Fetch live arXiv papers from export.arxiv.org; returns (items, error_detail)."""
    url = (
        f"https://export.arxiv.org/api/query?search_query=all:{quote_plus(query.strip())}"
        f"&start=0&max_results={max_results}&sortBy=submittedDate&sortOrder=descending"
    )
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True, transport=transport) as client:
            resp = await client.get(url, headers={"User-Agent": "SAKHR-Creative-OS/1.0"})
            resp.raise_for_status()
        items = parse_arxiv_atom_xml(resp.text)
        return items, None
    except Exception as exc:
        return [], f"arXiv upstream unavailable: {exc}"


async def fetch_rss_discoveries(
    feed_url: str,
    *,
    max_results: int = 8,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[list[ResearchItem], str | None]:
    """Fetch a public RSS/Atom feed; returns (items, error_detail)."""
    safe_url = validate_public_http_url(feed_url)
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True, transport=transport) as client:
            resp = await client.get(safe_url, headers={"User-Agent": "SAKHR-Creative-OS/1.0"})
            resp.raise_for_status()
        items = parse_rss_feed_xml(resp.text, feed_url=safe_url, max_results=max_results)
        return items, None
    except Exception as exc:
        return [], f"RSS upstream unavailable: {exc}"
