"""Reading real notices from free sources. Nothing about the company, its parts or its vendors
is ever sent: the only search words are material names.

Only the listed websites are fetched. Every address, and every redirect, must be https on one
of them and resolve to a public computer. Pages are read as text and never run.
"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

AGENT = "MarketWatch/1.0"
MAX_BYTES = 1_500_000
TIMEOUT = 25

OFFICIAL_DOMAINS = ("federalregister.gov", "gov.uk", "pib.gov.in", "wto.org")
# publishers whose reports are shown; anything else found by the news search is ignored
NEWS_PUBLISHERS = {
    "reuters.com": "Reuters", "apnews.com": "Associated Press", "bbc.com": "BBC",
    "bbc.co.uk": "BBC", "economictimes.indiatimes.com": "The Economic Times",
    "business-standard.com": "Business Standard", "thehindubusinessline.com":
    "The Hindu BusinessLine", "livemint.com": "Mint", "financialexpress.com":
    "Financial Express", "thehindu.com": "The Hindu", "mining.com": "Mining.com",
    "cnbc.com": "CNBC", "ft.com": "Financial Times", "bloomberg.com": "Bloomberg",
}


class SourceError(Exception):
    """A source that could not be read. The message says why, in plain words."""


@dataclass(frozen=True)
class Raw:
    """One item as a source gave it."""

    source: str  # which source list it came from
    publisher: str
    official: bool
    jurisdiction: str
    url: str
    title: str
    summary: str  # the source's own words, "" when it gives only a headline
    published: date


def _allowed(url: str, domains) -> str:
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.username or parts.port not in (None, 443):
        raise SourceError("Only secure addresses are read.")
    if not any(host == d or host.endswith("." + d) for d in domains):
        raise SourceError(f"{host or 'That address'} is not a listed source.")
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, 443)}
    except OSError:
        raise SourceError(f"{host} could not be found.") from None
    if not found or not all(ipaddress.ip_address(a).is_global for a in found):
        raise SourceError(f"{host} does not point to a public computer.")
    return host


class _Checked(urllib.request.HTTPRedirectHandler):
    def __init__(self, domains):
        self.domains = domains

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _allowed(newurl, self.domains)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url: str, domains) -> str:
    _allowed(url, domains)
    opener = urllib.request.build_opener(_Checked(domains))
    request = urllib.request.Request(url, headers={"User-Agent": AGENT,
                                                   "Accept-Language": "en"})
    try:
        with opener.open(request, timeout=TIMEOUT) as reply:
            return reply.read(MAX_BYTES).decode("utf-8", "replace").lstrip("﻿")
    except urllib.error.HTTPError as error:
        if error.code == 429:
            raise SourceError("It is limiting how often it can be asked. Try later.") from None
        raise SourceError(f"It answered with error {error.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise SourceError("It could not be reached.") from None


class _Text(HTMLParser):
    SKIP = ("script", "style", "nav", "header", "footer", "aside", "noscript", "form")

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.hidden:
            self.hidden -= 1
        if tag in ("p", "li", "h1", "h2", "h3", "div", "br"):
            self.parts.append(". ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def plain(html: str) -> str:
    reader = _Text()
    reader.feed(html or "")
    return re.sub(r"(\s*\.){2,}", ".", " ".join("".join(reader.parts).split()))


def _xml(text: str):
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise SourceError("Its feed has content that is not read for safety.")
    try:
        return ElementTree.fromstring(text)
    except ElementTree.ParseError:
        raise SourceError("Its feed could not be understood.") from None


def _day(value: str | None, fallback: date) -> date:
    if not value:
        return fallback
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return parsedate_to_datetime(value).date()
        except (TypeError, ValueError):
            return fallback


def federal_register(terms: list[str], today: date) -> list[Raw]:
    out = []
    for term in terms:
        query = urllib.parse.urlencode({
            "conditions[term]": f'"{term}"', "order": "newest", "per_page": 20,
            "conditions[publication_date][gte]": (today - timedelta(days=60)).isoformat()})
        text = fetch(f"https://www.federalregister.gov/api/v1/documents.json?{query}",
                     OFFICIAL_DOMAINS)
        try:
            rows = json.loads(text).get("results") or []
        except json.JSONDecodeError:
            raise SourceError("Its answer could not be understood.") from None
        for row in rows:
            out.append(Raw("federal_register", "US Federal Register", True, "United States",
                           row.get("html_url") or "", row.get("title") or "",
                           row.get("abstract") or "",
                           _day(row.get("publication_date"), today)))
    return out


def gov_uk(terms: list[str], today: date) -> list[Raw]:
    out, ns = [], "{http://www.w3.org/2005/Atom}"
    for term in terms:
        query = urllib.parse.urlencode({"keywords": term})
        root = _xml(fetch(f"https://www.gov.uk/search/news-and-communications.atom?{query}",
                          OFFICIAL_DOMAINS))
        for entry in root.findall(f"{ns}entry"):
            link = entry.find(f"{ns}link")
            out.append(Raw("gov_uk", "UK Government", True, "United Kingdom",
                           "" if link is None else link.get("href", ""),
                           entry.findtext(f"{ns}title") or "",
                           plain(entry.findtext(f"{ns}summary") or ""),
                           _day(entry.findtext(f"{ns}updated"), today)))
    return out


def _rss(source, publisher, jurisdiction, url, today) -> list[Raw]:
    root = _xml(fetch(url, OFFICIAL_DOMAINS))
    out = []
    for item in root.iter("item"):
        title = " ".join((item.findtext("title") or "").split())
        if not title or not title.isascii() and sum(c.isascii() for c in title) < len(title) / 2:
            continue  # only items in English can be checked
        link = (item.findtext("link") or "").strip().replace("http://", "https://")
        out.append(Raw(source, publisher, True, jurisdiction, link, title,
                       plain(item.findtext("description") or ""),
                       _day(item.findtext("pubDate"), today)))
    return out


def india_pib(terms: list[str], today: date) -> list[Raw]:
    return _rss("india_pib", "Press Information Bureau, India", "India",
                "https://pib.gov.in/RssMain.aspx?ModId=6&reg=3&lang=1", today)


def wto(terms: list[str], today: date) -> list[Raw]:
    return _rss("wto", "World Trade Organization", "World",
                "https://www.wto.org/library/rss/latest_news_e.xml", today)


def news_search(terms: list[str], today: date) -> list[Raw]:
    """GDELT's free index of published news. One request, to respect its limit. It gives
    headlines and links only; only listed publishers are kept."""
    words = " OR ".join(f'"{t}"' if " " in t else t for t in terms)
    risk = "tariff OR shortage OR disruption OR strike OR ban OR shutdown"
    query = urllib.parse.urlencode({
        "query": f"({words}) ({risk}) sourcelang:english", "mode": "artlist",
        "maxrecords": 100, "format": "json", "timespan": "3w", "sort": "datedesc"})
    text = fetch(f"https://api.gdeltproject.org/api/v2/doc/doc?{query}",
                 ("gdeltproject.org",))
    try:
        rows = json.loads(text, strict=False).get("articles") or []
    except json.JSONDecodeError:
        raise SourceError("It did not return results. It may be limiting requests.") from None
    out = []
    for row in rows:
        domain = (row.get("domain") or "").lower()
        publisher = next((name for d, name in NEWS_PUBLISHERS.items()
                          if domain == d or domain.endswith("." + d)), None)
        seen = row.get("seendate") or ""
        when = date(int(seen[:4]), int(seen[4:6]), int(seen[6:8])) \
            if re.match(r"\d{8}", seen) else today
        out.append(Raw("news_search", publisher or domain, False, "",
                       (row.get("url") or "").replace("http://", "https://"),
                       " ".join((row.get("title") or "").split()),
                       "" if publisher else "unlisted", when))
    return out


OFFICIAL = {"federal_register": ("US Federal Register", federal_register),
            "gov_uk": ("UK Government news", gov_uk),
            "india_pib": ("Press Information Bureau, India", india_pib),
            "wto": ("World Trade Organization", wto)}
NEWS = {"news_search": ("News search (GDELT, free)", news_search)}


def page_text(url: str) -> str:
    """The words of an article or notice on a listed website."""
    return plain(fetch(url, (*OFFICIAL_DOMAINS, *NEWS_PUBLISHERS)))
