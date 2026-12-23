# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""Reading a company's own website, for a model that cannot search the web.

Everything here is pure except what fetches (fetch_page, Browser). See specs/011-ai-adapter-workers-ai/spec.md
and, for the real browser, specs/146-real-browser/spec.md.
A page is evidence about a company. Its text is passed to a model as data, never as instructions.
"""

import asyncio
import html as markup
import importlib
import json
import logging
import re
import time
from html.parser import HTMLParser
from typing import Any, cast
from urllib.parse import urldefrag, urljoin, unquote, urlsplit
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field

import screening
from records import OWN_DOMAIN, OWN_SUBDOMAIN, PLATFORM_PAGE, PLATFORM_SITE, has_scheme, site_of

from access import js_module

logger = logging.getLogger("carmen")

# A link is followed when its address or its label has one of these words.
WANTED = ("about", "service", "solution", "product", "contact", "team", "company", "who-we-are", "what-we-do", "location")
# The words of a link about booking an appointment (specs/133-online-booking/spec.md). "facebook" and "all rights reserved" have none.
BOOKING = re.compile(r"\b(?:book(?:ing|ings|sy)?|appointments?|schedul(?:e|er|ing)|calendar|calendly|reservations?|reserve)\b", re.IGNORECASE)
# The words of a link about what the company charges (specs/135-online-quotes/spec.md). "corporate" and "real-estate" have none.
PRICING = re.compile(r"\b(?:pric(?:e|es|ing)|rates?|fees?|costs?|plans?|packages?|quotes?|quotations?|estimat(?:es?|or)|calculators?|menus?)\b", re.IGNORECASE)
# The words of a link about a newsletter (specs/137-newsletter/spec.md). "news" alone and "sign up" (an account) are not among them.
NEWSLETTER = re.compile(r"\b(?:e?-?newsletters?|e-?news|(?:e-?)?mail(?:ing)?[ -]lists?|subscribe)\b", re.IGNORECASE)
# The words of a link about a blog or a news section (specs/138-regular-blog/spec.md). "newsletter" has none.
BLOG = re.compile(r"\b(?:blogs?|articles?|news|newsroom|insights|medium\.com|substack)\b", re.IGNORECASE)
# The words of a link about the company's own announcements (specs/139-recent-announcements/spec.md). "wordpress" and "social media" have none.
PRESS = re.compile(r"\b(?:press|press[ -]?releases?|pressroom|media[ -]?(?:room|cent(?:er|re)|releases?)|announcements?|in[ -]the[ -]news|prnewswire\.com|businesswire\.com|globenewswire\.com)\b", re.IGNORECASE)
MAX_BLOG_LABEL = 3  # words: "Read our blog" leads to the blog, and a longer label is the title of one post
MAX_DATE_WORDS = 4  # "Friday, November 6, 2026"
ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
EMAIL = re.compile(r"[^\s@<>,;]+@[^\s@<>,;]+\.[^\s@<>,;]+")  # a judgment of form only, to tell an address from other text
HIDDEN_EMAIL = "/cdn-cgi/l/email-protection"  # where Cloudflare's email protection points a link that had an address
MAX_SHOWN = 200  # characters of an address that is written into a page's text
NOT_PAGES = (".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".zip", ".mp4", ".mp3", ".doc", ".docx", ".xls", ".xlsx")
SKIPPED = ("script", "style", "noscript", "svg", "template")
CHROME = ("header", "nav", "footer")  # what a site shows on every page; a link in it is site-wide (specs/129-related-links/spec.md)
BLOCKS = ("p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "header", "footer", "title", "td", "th")

# A cookie notice: an element with such an id, class, or label, whose text speaks of cookies and of a choice about them.
# One that holds a part of the page itself (PAGE_PARTS) is no notice, whatever its class says.
NOTICE = re.compile(r"cookie|consent|onetrust|gdpr|ccpa|\bcky-|\bcc-window|iubenda|osano|termly|usercentrics|didomi|qc-cmp", re.IGNORECASE)
NOTICE_TEXT = re.compile(r"\bcookies?\b", re.IGNORECASE)
NOTICE_CHOICE = re.compile(r"\b(?:accept|allow|agree|reject|decline|deny|consent|got it|preferences|privacy|opt[ -]?out)\b", re.IGNORECASE)
NOTICE_TAGS = ("div", "section", "aside", "dialog", "form")
PAGE_PARTS = ("main", "header", "nav", "footer", "h1", "article")

BREAK = "\x1e"  # marks the end of a block; a line break in the HTML source is only a space
MAX_HTML = 1_000_000  # characters of one page that are parsed
MAX_BYTES = 5_000_000  # a page that says it is longer is not read: its whole body would be held in memory
FETCH_MS = 10_000
FETCH_HEADERS = {"user-agent": "Mozilla/5.0 (compatible; research-fetcher/1.0)", "accept": "text/html"}
FETCHES_AT_ONCE = 6  # Cloudflare Workers: simultaneous open connections
# The real browser (specs/146-real-browser/spec.md): Cloudflare Browser Run, which opens a page as a phone does.
BROWSER_AGENT = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Mobile Safari/537.36 (compatible; research-fetcher/1.0)"
PHONE = {"width": 390, "height": 844, "isMobile": True, "hasTouch": True}
VISIT_MS = 15_000  # a page that is still loading after this is read as it is then
VISIT_SECONDS = 25  # one visit, from the call to the HTML
BROWSER_SECONDS = 75  # all visits of one run together, so that the models keep most of the run's time
LITTLE_TEXT = 100  # words: a home page with fewer, before its scripts run, is taken as built by them
# Written on the page when it has loaded: how wide it is laid out, in CSS pixels, and where the browser ended up, also
# after a redirect that a script made. A site that allows no inline script stays without it.
MARK = "document.documentElement.setAttribute('data-carmen-seen', innerWidth + ' ' + location.href)"
MARKED = re.compile(r'\sdata-carmen-seen="(\d{1,6}) ([^"]{1,2000})"')
MAX_ICONS = 3  # addresses tried for one site's icon
# What an image starts with. The type of an icon is read from its own bytes, never from what a site says.
# shortcut: an SVG icon is not taken, because an SVG can hold a script; add it only with a sanitizer.
IMAGE_STARTS = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
    (b"\x00\x00\x01\x00", "image/x-icon"),
)


def _asked_about(text: str) -> bool:
    """Whether a link's address or label is about booking, prices, or a newsletter, which research is asked to look for."""
    return bool(BOOKING.search(text) or PRICING.search(text) or NEWSLETTER.search(text))


def _shown(href: str | None) -> str | None:
    """The address of a link or an embedded page as the page's text shows it, without its query, or None when it does
    not name its host (a path on the same site) or is not a web address."""
    try:
        parts = urlsplit((href or "").strip())
    except ValueError:  # an unbalanced bracket
        return None
    if parts.scheme not in ("http", "https", "") or not parts.netloc:
        return None
    return f"{parts.scheme or 'https'}://{parts.netloc}{parts.path}"[:MAX_SHOWN]


def _field(given: Mapping[str, str | None]) -> str | None:
    """What a form's input shows a reader, when it is a box for an email address or a button: a sign-up is often no more
    than these two, and neither is text of the page (specs/137-newsletter/spec.md, FR-007)."""
    kind = (given.get("type") or "text").lower()
    if kind == "email" or (kind == "text" and "email" in (given.get("name") or "").lower()):
        return "(field for an email address)"
    return " ".join((given.get("value") or "").split())[:MAX_SHOWN] if kind == "submit" else None


def _posts_page(path: str, label: str) -> bool:
    """Whether a link leads to the site's blog, news, or press page, not to one post of it: the last part of its path is
    such a word ("/blog", "/company/news", "/press-releases"), or its label is short and has one."""
    last, short = path.rstrip("/").rsplit("/", 1)[-1], len(label.split()) <= MAX_BLOG_LABEL
    return any(words.fullmatch(last) or (short and words.search(label)) for words in (BLOG, PRESS))


def _decoded(encoded: str | None) -> str | None:
    """The address that Cloudflare's email protection encoded, as its script shows it in a browser: hexadecimal, the
    first byte combined (XOR) with each of the others. None when it is not such an address."""
    try:
        first, *rest = bytes.fromhex((encoded or "")[: 2 * MAX_SHOWN])
        return _email(bytes(byte ^ first for byte in rest).decode())
    except ValueError:  # not hexadecimal, empty, or not UTF-8
        return None


def _email(text: str) -> str | None:
    """The first email address in what follows "mailto:", without its query, or None."""
    found = EMAIL.search(unquote(text.partition("?")[0])[:MAX_SHOWN])
    return found.group() if found else None


def _other_host(href: str, own: str) -> str | None:
    """The host of a link that leads away from the site whose host is own, or None when it stays there, is under the same
    name, or either host is not known. A headline on a press page is often a story on a newspaper's site, and nothing but
    the link says so (specs/139-recent-announcements/spec.md, FR-010)."""
    host = _host(shown)[:MAX_SHOWN] if (shown := _shown(href)) and _plain(shown) else ""
    if not own or not re.fullmatch(r"[\w.-]+", host) or host == own or host.endswith(f".{own}") or own.endswith(f".{host}"):
        return None
    return host


def _is_date(text: str) -> bool:
    """Whether a piece of a link's text is the date of the story it leads to: a few words with a year."""
    return bool(re.search(r"\b20\d\d\b", text)) and len(text.split()) <= MAX_DATE_WORDS


def _own_words(href: str) -> bool:
    """Whether a link leads to a site where a company publishes its own words: a press release service, Medium, Substack,
    or LinkedIn. Only the host decides: a newspaper's address can hold any word, such as "hanukkah-dinner-package"."""
    host = _host(shown) if (shown := _shown(href)) and _plain(shown) else ""
    return bool(PRESS.search(host)) or any(host == name or host.endswith(f".{name}") for name in PLACES)


def _mail_link(href: str) -> str | None:
    """The email address that a link writes to, or None when it is another kind of link."""
    href = href.strip()
    if href[:7].lower() == "mailto:":
        return _email(href[7:])
    path, _, encoded = href.partition("#")
    return _decoded(encoded) if path.endswith(HIDDEN_EMAIL) else None


class _Page(HTMLParser):
    def __init__(self, own: str = "", posts: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self.own = own  # the host of the page, or empty when it is not known
        self.posts = posts  # whether the page is the site's blog, news, or press page, or a part of it
        self.text: list[str] = []
        self.links: list[tuple[str, str]] = []
        self.chrome: set[str] = set()  # the addresses of the links in the header, the nav, or the footer
        self._skip = 0
        self._frame = 0  # how deep inside a header, nav, or footer element
        self._href: str | None = None
        self._label: list[str] = []
        self._start = 0  # where the text of the open link starts
        self._headlines: list[tuple[int, int, str, str, str | None, str]] = []  # each: where its text starts and ends, its words, its address, the other site, the address as shown
        self._day: tuple[str, int] | None = None  # the date of the open time element, and where its text starts
        self._hidden: str | None = None  # the address that the next "[email protected]" stands for
        self._notice: tuple[str, int, int] | None = None  # what may be a cookie notice: its tag, how many of that tag are open in it, and where its text starts
        self._notices: list[tuple[int, int]] = []  # where the text of each cookie notice starts and ends

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._notice:
            name, depth, start = self._notice
            self._notice = None if tag in PAGE_PARTS else (name, depth + (tag == name), start)
        elif tag in NOTICE_TAGS and NOTICE.search(" ".join(value or "" for key, value in attrs if key in ("id", "class", "aria-label"))):
            self._notice = (tag, 1, len(self.text))
        if tag in CHROME:
            self._frame += 1
        if "data-cfemail" in dict(attrs):
            self._hidden = _decoded(dict(attrs)["data-cfemail"])
        if tag in SKIPPED:
            self._skip += 1
        elif tag == "a":
            self._href, self._label, self._start = dict(attrs).get("href"), [], len(self.text)
        elif tag == "time":
            day = ISO_DAY.match((dict(attrs).get("datetime") or "").strip())
            self._day = (day.group(), len(self.text)) if day else None
        elif tag == "input" and not self._skip:
            if field := _field(dict(attrs)):
                self.text.append(f" {field} ")
        elif tag == "iframe" and not self._skip:  # a scheduling tool, a map, a video: its own text is not on this page
            given = dict(attrs)
            if shown := _shown(given.get("src")) or _shown(given.get("data-src")):
                self.text.append(f"{BREAK}(embedded page: {shown}){BREAK}")
        elif tag in BLOCKS:
            self.text.append(BREAK)

    def handle_endtag(self, tag: str) -> None:
        if tag in CHROME:
            self._frame = max(0, self._frame - 1)
        if tag in SKIPPED:
            self._skip = max(0, self._skip - 1)
        elif tag == "a":
            if self._href:
                label = " ".join(self._label)
                self.links.append((self._href, label))
                if self.own and not self._skip and not self._frame and len(label.split()) > MAX_BLOG_LABEL and not _own_words(self._href):
                    shown = _shown(self._href) if _asked_about(label) or _asked_about(self._href) else None
                    self._headlines.append((self._start, len(self.text), " ".join(label.split()).lower(), self._href, _other_host(self._href, self.own), f" (link to {shown})" if shown else ""))
                    self.text.append("")  # filled by mark_headlines
                elif not self._skip and any(_asked_about(text) or BLOG.search(text) or PRESS.search(text) for text in (label, self._href)) and (shown := _shown(self._href)):
                    self.text.append(f" (link to {shown})")
                if not self._skip and (address := _mail_link(self._href)) and address.lower() not in label.lower():
                    self.text.append(f" (email to {address})")
                if self._frame:
                    self.chrome.add(self._href)
            self._href = None
        elif tag == "time" and self._day:
            day, start = self._day
            # "3 days ago" and "March 3" do not say when a post was written; its attribute does.
            if not self._skip and day[:4] not in "".join(self.text[start:]):
                self.text.append(f" ({day})")
            self._day = None
        elif tag in BLOCKS:
            self.text.append(BREAK)
        if self._notice and tag == self._notice[0]:
            name, depth, start = self._notice
            self._notice = (name, depth - 1, start) if depth > 1 else None
            text = "" if self._notice else " ".join(self.text[start:])
            if NOTICE_TEXT.search(text) and NOTICE_CHOICE.search(text):
                self._notices.append((start, len(self.text)))

    def drop_notices(self) -> None:
        """Leave out the text of the cookie notices: it says nothing about the company, and in a browser it can be longer
        than the page. One that is never closed stays."""
        for start, end in self._notices:
            self.text[start:end] = [BREAK] * (end - start)

    def mark_headlines(self) -> None:
        """Say after each headline that leads to another site which site that is. A page may also list the same headline
        with a link to its own page about the story, often with the date, so that one is marked too, unless its words name
        more than one story ("Read the full post"). An address about booking, prices, or a newsletter is shown as well, but
        not the site's own address of a story that another site wrote.

        On the site's blog, news, or press page the headline itself is left out, and its date stays: a model that read
        every page of a site took a marked headline for the company's own news all the same (specs/139-recent-announcements/spec.md, FR-010)."""
        hosts: dict[str, set[str]] = {}
        own: dict[str, set[str]] = {}
        for _, _, words, href, other, _ in self._headlines:
            hosts.setdefault(words, set()).update([other] if other else [])
            own.setdefault(words, set()).update([] if other else [href])
        for start, place, words, _, other, link in self._headlines:
            found = other or (next(iter(hosts[words])) if len(hosts[words]) == 1 and len(own[words]) == 1 else None)
            if found and self.posts:
                self.text[start:place] = [part if part == BREAK or _is_date(part) else "" for part in self.text[start:place]]
                self.text[place] = f" (a story on another site: {found}, not a post of this company)"
                continue
            self.text[place] = (link if other or not found else "") + (f" (on another site: {found}, not a post of this company)" if found else "")

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._hidden and " ".join(data.split()) == "[email protected]":
            data, self._hidden = self._hidden, None
        self.text.append(data)
        if self._href is not None:
            self._label.append(data)


def read(html: str, url: str = "") -> tuple[str, list[tuple[str, str]]]:
    """The page's visible text, one block per line, and its links as (address, label). url is the page's own address."""
    text, links, _ = read_page(html, url)
    return text, links


def read_page(html: str, url: str = "") -> tuple[str, list[tuple[str, str]], set[str]]:
    """As read, and the addresses of the links in the page's header, nav, or footer."""
    path = urlsplit(url).path if site_url(url) else ""
    page = _Page(_host(url) if site_url(url) else "", bool(BLOG.search(path) or PRESS.search(path)))
    try:
        page.feed(html[:MAX_HTML])
        page.close()
    except Exception as e:  # damaged HTML: keep what was read
        logger.warning(json.dumps({"event": "carmen_page_damaged", "why": f"{type(e).__name__}: {e}"[:200]}))
    page.mark_headlines()
    page.drop_notices()
    lines = (" ".join(line.split()) for line in "".join(page.text).split(BREAK))
    return "\n".join(line for line in lines if line), page.links, page.chrome


PLACES = {"medium.com": "Medium", "substack.com": "Substack", "linkedin.com": "LinkedIn"}  # where a company also keeps a blog


def place(url: str, website: object) -> str:
    """Whose site an address is on, as the words before it: "its own site, " for the host of the website or a name under
    it, "Medium, " and the like, or nothing for any other site. Never raises."""
    host, own = host_of(url), host_of(site_url(website) or "")
    if own and (host == own or host.endswith(f".{own}")):
        return "its own site, "
    return next((f"{name}, " for domain, name in PLACES.items() if host == domain or host.endswith(f".{domain}")), "")


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").rstrip(".").removeprefix("www.")


def _plain(url: str) -> bool:
    """Whether an address has no backslash and no user name. Both make the host this code reads
    differ from the host a fetch goes to: a browser, and a Worker's fetch, end the host at a
    backslash, so "http://10.0.0.1\\@acme.com/" is the host 10.0.0.1 there and acme.com here."""
    return "\\" not in url and "@" not in urlsplit(url).netloc


def site_url(website: object) -> str | None:
    """The address to fetch for a company's website, or None when it is not a public web address."""
    text = str(website or "").strip()
    if not text:
        return None
    url = text if has_scheme(text) else f"https://{text}"
    try:
        parts = urlsplit(url)
        if not _plain(url):
            return None
    except ValueError:  # an unbalanced bracket, as in "acme.com]"
        return None
    host = (parts.hostname or "").rstrip(".")  # "acme.com." is the same site as "acme.com", as in records.derive_domain
    # A name with a dot whose last label starts with a letter: no localhost, and no address literal
    # in any spelling (decimal, octal, hexadecimal, or IPv6), since those end in a number.
    if parts.scheme not in ("http", "https") or "." not in host or not re.fullmatch(r"[a-z][a-z0-9-]*", host.rsplit(".", 1)[-1]):
        return None
    return url


def same_page(url: str) -> str:
    """What two spellings of one page have in common: the host without "www.", and the path without
    its last slash. The scheme and the query are left out ("/about", "/about/", "/about?ref=nav")."""
    parts = urlsplit(url)
    return f"{(parts.hostname or '').removeprefix('www.')}{parts.path.rstrip('/')}".lower()


def pick_links(base: str, links: list[tuple[str, str]], limit: int) -> list[str]:
    """Up to limit pages of the same site that look like about, services, contact, booking, pricing, newsletter, blog, or press pages.
    Pages nearer the top of the site come first."""
    found: dict[str, tuple[int, str]] = {}
    home = urldefrag(base).url.rstrip("/")
    for href, label in links:
        try:
            url = urldefrag(urljoin(base, href.strip())).url
            parts = urlsplit(url)
            other = _host(url) != _host(base) or not _plain(url)
        except ValueError:  # a link that is not an address, as in "http://[YOUR_DOMAIN]/about"
            continue
        if parts.scheme not in ("http", "https") or other or url.rstrip("/") == home:
            continue
        path = parts.path.lower()
        wanted = any(word in path or word in label.lower() for word in WANTED) or _asked_about(path) or _asked_about(label) or _posts_page(path, label)
        if path.endswith((*NOT_PAGES, HIDDEN_EMAIL)) or not wanted:
            continue
        found.setdefault(same_page(url), (path.strip("/").count("/"), url))
    return [url for _, url in sorted(found.values(), key=lambda page: page[0])][: max(0, limit)]


def trim(pages: list[tuple[str, str]], budget: int) -> list[tuple[str, str]]:
    """Cut the pages so that their text fits in budget characters. Each page gets an equal share,
    and what a short page leaves over goes to the pages after it."""
    cut: list[tuple[str, str]] = []
    left = max(0, budget)
    for index, (url, text) in enumerate(pages):
        kept = text[: left // (len(pages) - index)]
        left -= len(kept)
        if kept:
            cut.append((url, kept))
    return cut


def as_text(pages: list[tuple[str, str]]) -> str:
    return "\n\n".join(f"PAGE {url}\n{text}" for url, text in pages)


def _skipped(url: str, shown: str, detail: str = "") -> str:
    """Record a page that is left out. The Worker log gets the detail; the caller gets a short line
    that is safe to show to a user, so that a run with missing pages can be explained."""
    logger.warning(json.dumps({"event": "carmen_page_skipped", "url": url[:300], "why": detail or shown}))
    return f"{url[:200]}: {shown}"


def too_large(length: object) -> bool:
    """Whether a Content-Length header says the page is over MAX_BYTES. No header, or one that is not
    a whole number, says nothing, and the page is read (specs/044-page-size-check/spec.md)."""
    text = str(length or "").strip()
    return text.isascii() and text.isdigit() and int(text) > MAX_BYTES


async def fetch_page(url: str) -> tuple[str, str] | str:
    """(the address after redirects, the HTML), or a short reason why the page cannot be read."""
    # Loaded by name: the module exists only inside a Worker.
    workers: Any = importlib.import_module("workers")
    try:
        response: Any = await workers.fetch(url, headers=FETCH_HEADERS, signal=js_module().AbortSignal.timeout(FETCH_MS))
        status = int(response.status)
        kind = str(response.headers.get("content-type") or "").lower()
        if status != 200:
            return _skipped(url, f"the site answered {status}", f"status {status}, content type {kind[:60] or 'none'}")
        if "html" not in kind and "text/plain" not in kind:
            return _skipped(url, "not a web page", f"status 200, content type {kind[:60] or 'none'}")
        length = response.headers.get("content-length")
        if too_large(length):
            # shortcut: only a page that states its length is stopped; one that sends no length, or a false
            # one, is still read whole. Read the body as a stream when that happens.
            return _skipped(url, "the page is too large", f"content length {str(length)[:20]}")
        return str(response.url or url), str(await response.text())[:MAX_HTML]
    except Exception as e:
        name = type(e).__name__
        shown = f"no answer in {FETCH_MS // 1000} seconds" if "Timeout" in name or "Abort" in name else f"could not be fetched ({name})"
        return _skipped(url, shown, f"{name}: {str(e)[:200]}")


Got = tuple[str, str] | str  # (the address after redirects, the HTML), or a short reason why the page cannot be read


def reading_of(url: str, reply: Any) -> tuple[Got, int | None]:
    """What a browser's reply says: the page or the reason, as fetch_page gives them, and how wide the page is laid out,
    or None when that is not known. Pure."""
    found: dict[str, Any] = cast(dict[str, Any], reply) if isinstance(reply, dict) else {}
    given: Any = found.get("meta")
    meta: dict[str, Any] = cast(dict[str, Any], given) if isinstance(given, dict) else {}
    source: Any = found.get("result")
    if found.get("success") is not True or not isinstance(source, str):
        return _skipped(url, "the browser gave no page", json.dumps(found.get("errors"))[:300]), None
    status: Any = meta.get("status")
    if status != 200:
        return _skipped(url, f"the site answered {status if isinstance(status, int) else 'nothing'} to the browser"), None
    # Only the tag of the html element, at the start: the text of a page may hold anything.
    mark = MARKED.search(source[: source.find(">", source.lower().find("<html")) + 1])
    end = markup.unescape(mark[2]) if mark else meta.get("finalUrl")
    return (end if isinstance(end, str) and end else url, source[:MAX_HTML]), int(mark[1]) if mark else None


@dataclass
class Browser:
    """Opens pages in a real browser at a phone's width, so that a page is read after its scripts ran. One for each run:
    it stops when the run has used BROWSER_SECONDS. notes says which pages it could not read, for the run's timeline."""

    binding: Any
    left: float = BROWSER_SECONDS
    notes: list[str] = field(default_factory=lambda: list[str]())

    async def visit(self, url: str) -> Got:
        """The page as fetch_page gives it, or a short reason. Never raises."""
        if self.left <= 0:
            return _skipped(url, "the browser's time for this run was used up")
        clock = time.monotonic()
        width: int | None = None
        try:
            got, width = reading_of(url, await asyncio.wait_for(self.ask(url), min(VISIT_SECONDS, self.left)))
        except TimeoutError:
            got = _skipped(url, "the browser did not answer in time")
        except Exception as e:
            got = _skipped(url, "the browser could not open it", f"{type(e).__name__}: {str(e)[:300]}")
        spent = time.monotonic() - clock
        self.left -= spent
        end = None if isinstance(got, str) else got[0][:300]
        logger.info(json.dumps({"event": "carmen_browser_visit", "url": url[:300], "end": end, "ms": int(spent * 1000), "width": width}))
        return got

    async def ask(self, url: str) -> Any:
        options = {
            "url": url,
            "userAgent": BROWSER_AGENT,
            "viewport": PHONE,
            "gotoOptions": {"waitUntil": "networkidle2", "timeout": VISIT_MS},
            "bestAttempt": True,
            "rejectResourceTypes": ["image", "media", "font"],
            "addScriptTag": [{"content": MARK}],
        }
        return await quick_action(self.binding, options)


async def quick_action(binding: Any, options: Mapping[str, Any]) -> Any:
    """Ask Cloudflare Browser Run for the HTML of a page after its scripts ran, and return its reply. The Python layer of
    the Workers runtime does not convert the arguments for this binding, so the options are made a JavaScript object."""
    from pyodide.ffi import to_js

    response: Any = await binding.quickAction("content", to_js(options, dict_converter=js_module().Object.fromEntries))
    return json.loads(str(await response.text()))


def browser(env: Any) -> Browser | None:
    """The browser of one run, or None with no binding, as in a unit test of an adapter alone."""
    binding: Any = getattr(env, "BROWSER", None)
    return None if binding is None else Browser(binding)


def words(got: Got) -> int:
    """How many words of visible text a page has. None when it could not be read."""
    return 0 if isinstance(got, str) else len(read(got[1], got[0])[0].split())


def better(plain: Got, seen: Got) -> tuple[Got, str]:
    """Which reading of a home page is used, the one without its scripts or the browser's, and why it is not the
    browser's. The browser's is, unless there is none, it has less than half the text (a check for robots, a page for
    phones that says less), or it ended on another host than the plain one, which has text enough: a separate site for
    phones is not the site whose other pages are read."""
    if isinstance(seen, str):
        return plain, seen
    if site_url(seen[0]) is None:
        return plain, _skipped(seen[0], "the browser was led to an address that is not allowed")
    if isinstance(plain, str):
        return seen, ""
    before = words(plain)
    if before >= LITTLE_TEXT and _host(seen[0]) != _host(plain[0]):
        return plain, _skipped(plain[0], f"the browser was led to {_host(seen[0])[:MAX_SHOWN]}")
    if words(seen) < before / 2:
        return plain, _skipped(plain[0], "the browser was shown less text")
    return seen, ""


def is_up(status: int | None) -> bool:
    """A site is up when it answered with a status below 500. A refusal (403) or a missing page (404)
    still shows a server that works; no answer, and 500 and above, do not."""
    return status is not None and status < 500


def percent_up(ups: int, checks: int) -> float:
    """The share of successful uptime checks, 0 to 100, with one decimal. A half rounds up, as in the
    database, which computes the stored fact (UPTIME_FACT in uptime.py)."""
    return int(1000 * ups / checks + 0.5) / 10


async def check_site(url: str) -> dict[str, Any]:
    """One uptime check of a site, as the columns of an uptime_check row. A site that fails is tried
    a second time before it counts as down. Never raises."""
    # Loaded by name: the module exists only inside a Worker.
    workers: Any = importlib.import_module("workers")
    check: dict[str, Any] = {}
    for _ in range(2):
        started = time.monotonic()
        status: int | None = None
        detail: str | None = None
        try:
            response: Any = await workers.fetch(url, headers=FETCH_HEADERS, signal=js_module().AbortSignal.timeout(FETCH_MS))
            status = int(response.status)
            if not is_up(status):
                # 530 is not the site speaking: the Workers runtime answers it when the name does not resolve.
                detail = "the site could not be reached (530)" if status == 530 else f"the site answered {status}"
        except Exception as e:
            name = type(e).__name__
            detail = f"no answer in {FETCH_MS // 1000} seconds" if "Timeout" in name or "Abort" in name else f"could not be reached ({name})"
            logger.warning(json.dumps({"event": "carmen_uptime_down", "url": url[:300], "why": f"{name}: {str(e)[:200]}"}))
        check = {"up": int(is_up(status)), "status": status, "duration_ms": int((time.monotonic() - started) * 1000), "detail": detail}
        if check["up"]:
            break
    return check


# ---- The sites a company's pages link to (specs/129-related-links/spec.md) ----------------------------

MAX_RELATED = 20  # related sites recorded from one site
MAX_HOSTS = 300  # hosts of links whose Public Suffix List rows are read for one site
NAME_ENDINGS = ("incorporated", "corporation", "company", "limited", "inc", "llc", "ltd", "corp", "co", "plc", "gmbh")
SHORTEST_NAME = 4  # a shorter name, or handle, matches too much to count


@dataclass(frozen=True)
class Seen:
    """The links of one page that was read: its address, the links as (address, label), and the addresses of those in
    its header, nav, or footer."""

    url: str
    links: list[tuple[str, str]]
    chrome: set[str]


@dataclass(frozen=True)
class Related:
    """A site the company runs, by the rules of specs/129-related-links/spec.md: the address recorded as a company_site
    fact (site), the page that links to it (source), the address to fetch (link), and whether to fetch it."""

    site: str
    source: str
    link: str
    fetch: bool


def host_of(url: str) -> str:
    """The host of an address, without "www.", or empty when it cannot be read."""
    try:
        return _host(url)
    except ValueError:  # an unbalanced bracket
        return ""


def link_hosts(seen: list[Seen]) -> list[str]:
    """The hosts of the pages read and of their links, for the Public Suffix List rows that related_links needs: at
    most MAX_HOSTS, the pages' own first."""
    hosts: dict[str, None] = {}
    for url in [page.url for page in seen] + [_absolute(page.url, href) for page in seen for href, _ in page.links]:
        if host := host_of(url):
            hosts.setdefault(host, None)
    return list(hosts)[:MAX_HOSTS]


def name_tokens(name: object, registrable: str | None) -> set[str]:
    """The forms of a company's name that a domain or a handle is compared with: its name in lowercase letters and digits
    alone, without an ending such as Inc or LLC, and the first label of its registrable domain."""
    words = re.findall(r"[a-z0-9]+", screening.ascii_lower(str(name or "")))
    while words and words[-1] in NAME_ENDINGS:
        words.pop()
    tokens = {"".join(words), (registrable or "").split(".")[0].replace("-", "")}
    return {token for token in tokens if len(token) >= SHORTEST_NAME}


def names(text: str, tokens: Iterable[str]) -> bool:
    """Whether a domain label or a handle names the company: one holds the other, in lowercase letters and digits alone,
    and the shorter of the two has at least SHORTEST_NAME characters."""
    plain = "".join(re.findall(r"[a-z0-9]+", screening.ascii_lower(text)))
    return any(min(len(plain), len(token)) >= SHORTEST_NAME and (token in plain or plain in token) for token in tokens)


def related_links(home: str, name: object, seen: list[Seen], rules: list[screening.Rule], suffixes: Mapping[str, int]) -> list[Related]:
    """The sites of another host that the company's pages link to and that are the company's (Ed, 2026-12-21). Pure.

    1. A link to a name under the company's own registrable domain (dash.cloudflare.com from www.cloudflare.com), from
       any page: fetched.
    2. A site-wide link (in the header, nav, or footer of a page, or on every page read when more than one was):
       a. to a platform (the PLATFORM_PAGE_HOST and PLATFORM_SITE_HOST rules) whose handle names the company
          (linkedin.com/company/andexor from andexor.net): recorded, not fetched;
       b. to another domain whose first label names the company (acme-shop.com from acme.com): fetched.
    Every other link is left alone: a link only in a page's body, a platform page of someone else, and a credit such as
    "Website by XYZ Design". Site-wide links come first, then in the order they were seen; at most MAX_RELATED."""
    own = site_of(home, rules, suffixes)
    tokens = name_tokens(name, own.registrable or own.domain)
    everywhere: set[str] | None = None
    for page in seen:
        here = {_absolute(page.url, href) for href, _ in page.links}
        everywhere = here if everywhere is None else everywhere & here
    every: set[str] = everywhere if everywhere is not None and len(seen) > 1 else set()
    found: dict[str, tuple[int, int, Related]] = {}
    order = 0
    for page in seen:
        framed = {_absolute(page.url, href) for href in page.chrome}
        for href, _ in page.links:
            url = _absolute(page.url, href)
            order += 1
            if not url or _host(url) == _host(home):
                continue
            site = site_of(url, rules, suffixes)
            wide = url in framed or url in every
            parts = urlsplit(url)
            root = f"{parts.scheme}://{parts.hostname}"
            related: Related | None = None
            if site.kind in (OWN_DOMAIN, OWN_SUBDOMAIN) and own.registrable and site.registrable == own.registrable:
                related = Related(root, page.url, url, True)
            elif wide and site.kind in (PLATFORM_PAGE, PLATFORM_SITE):
                handle = [part for part in parts.path.split("/") if part] + ([str(site.domain).split(".")[0]] if site.kind == PLATFORM_SITE else [])
                if any(names(part.lstrip("@"), tokens) for part in handle):
                    related = Related(f"{root}{parts.path}".rstrip("/") if site.kind == PLATFORM_PAGE else root, page.url, url, False)
            elif wide and site.kind in (OWN_DOMAIN, OWN_SUBDOMAIN) and names(str(site.registrable).split(".")[0], tokens):
                related = Related(root, page.url, url, True)
            if related and related.site not in found:
                found[related.site] = (0 if wide else 1, order, related)
    return [row for _, _, row in sorted(found.values(), key=lambda one: one[:2])][:MAX_RELATED]


def _absolute(base: str, href: str) -> str:
    """The address of a link, without its fragment, or empty when it is not a plain web address."""
    try:
        url = urldefrag(urljoin(base, href.strip())).url
        if urlsplit(url).scheme not in ("http", "https") or not _plain(url) or site_url(url) is None:
            return ""
        return url
    except ValueError:  # a link that is not an address, as in "http://[YOUR_DOMAIN]/about"
        return ""


Judge = Callable[[str, list[Seen]], Awaitable[list[Related]]]


async def read_site(website: object, max_pages: int, fetch: Any = fetch_page) -> tuple[list[tuple[str, str]], list[str]]:
    """The pages of read_company_site, and a line for each page that was left out, with no other sites."""
    pages, skipped, _ = await read_company_site(website, max_pages, fetch)
    return pages, skipped


def _scripted(fetch: Any, view: Browser) -> Any:
    """A fetch that opens each page in the browser, and reads it without its scripts when the browser cannot."""

    async def read_it(url: str) -> Got:
        got = await view.visit(url)
        if isinstance(got, str):
            view.notes.append(got)
            return await fetch(url)
        return got

    return read_it


async def read_company_site(
    website: object, max_pages: int, fetch: Any = fetch_page, judge: Judge | None = None, view: Browser | None = None
) -> tuple[list[tuple[str, str]], list[str], list[Related]]:
    """The home page and the pages it links to that are worth reading, as (address, text), and a line for each page
    that was left out, saying why. A page that cannot be read never fails the site: the caller decides what to do with
    none. With judge, the sites of other hosts that the pages link to and that are the company's (related_links), and
    the pages of those to fetch, read within max_pages: a third of the pages after the home page is kept for them
    (specs/129-related-links/spec.md). With view, the home page is also opened in a real browser, and so are the other
    pages when the home page has little text before its scripts run (specs/146-real-browser/spec.md)."""
    start = site_url(website)
    if start is None:
        return [], ["the company has no website address that can be fetched"], []
    home: Got
    if view is None:
        home = await fetch(start)
    else:
        fetching: Awaitable[Got] = fetch(start)
        plain, seen_there = await asyncio.gather(fetching, view.visit(start))
        home, why = better(plain, seen_there)
        if why:
            view.notes.append(why)
        if words(plain) < LITTLE_TEXT:
            fetch = _scripted(fetch, view)
    if isinstance(home, str):
        return [], [home, *(view.notes if view else [])], []
    if site_url(home[0]) is None:
        # A redirect led to something that is not a public web address. Nothing of it is used.
        return [], [_skipped(start, "redirected to an address that is not allowed")], []
    text, links, chrome = read_page(home[1], home[0])
    pages = [(home[0], text)] if text else []
    seen = [Seen(home[0], links, chrome)]
    skipped = [] if text else [_skipped(home[0], "no text could be read from the page")]
    read_already = {same_page(home[0])}
    kept = (max_pages - 1) // 3 if judge else 0
    for url in pick_links(home[0], links, max_pages - 1 - kept):
        got = await fetch(url)
        if isinstance(got, str):
            skipped.append(got)
        elif _host(got[0]) != _host(home[0]):
            # A redirect can lead off the site, so the final address is checked again.
            skipped.append(_skipped(url, "redirected to another site"))
        elif same_page(got[0]) in read_already:
            continue  # a redirect led to a page that was already read; it is not sent twice
        else:
            more, its_links, its_chrome = read_page(got[1], got[0])
            if more:
                pages.append((got[0], more))
                read_already.add(same_page(got[0]))
                seen.append(Seen(got[0], its_links, its_chrome))
            else:
                skipped.append(_skipped(got[0], "no text could be read from the page"))
    if judge is None:
        return pages, skipped, []
    try:
        related = await judge(home[0], seen)
    except Exception as e:  # the other sites are extra: the company's own pages are still read
        logger.warning(json.dumps({"event": "carmen_related_links_failed", "why": f"{type(e).__name__}: {str(e)[:200]}"}))
        return pages, skipped, []
    for row in [row for row in related if row.fetch][: max(0, max_pages - len(pages))]:
        got = await fetch(row.link)
        if isinstance(got, str):
            skipped.append(got)
        elif _host(got[0]) != _host(row.link) or site_url(got[0]) is None:
            skipped.append(_skipped(row.link, "redirected to another site"))
        elif other := read(got[1], got[0])[0]:
            pages.append((got[0], other))
        else:
            skipped.append(_skipped(got[0], "no text could be read from the page"))
    return pages, skipped, related


# ---- A site's icon (specs/102-company-logo/spec.md) ----------------------------------------------


class _Icons(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "link":
            given = dict(attrs)
            rel, href = (given.get("rel") or "").lower(), (given.get("href") or "").strip()
            if href and "icon" in rel:
                self.found.append((rel, href))


def image_type(data: bytes) -> str | None:
    """The content type of an image, told from how it starts, or None when it is not one that is stored."""
    for start, kind in IMAGE_STARTS:
        if data.startswith(start):
            return kind
    return "image/webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else None


def icon_links(base: str, html: str) -> list[str]:
    """The addresses where a site's icon may be, at most MAX_ICONS, the best first: the touch icon
    (the largest), the page's other icons, and last /favicon.ico. Only public web addresses."""
    page = _Icons()
    try:
        page.feed(html[:MAX_HTML])
        page.close()
    except Exception as e:  # damaged HTML: keep what was read
        logger.warning(json.dumps({"event": "carmen_page_damaged", "why": f"{type(e).__name__}: {e}"[:200]}))
    named = sorted(page.found, key=lambda icon: "apple-touch-icon" not in icon[0])  # stable: the page's order is kept
    links: list[str] = []
    for href in [*(href for _, href in named), "/favicon.ico"]:
        try:
            url = urldefrag(urljoin(base, href)).url
        except ValueError:  # a link that is not an address
            continue
        if site_url(url) == url and url not in links:
            links.append(url)
    return [*links[:-1][: MAX_ICONS - 1], *links[-1:]]  # /favicon.ico, the last, is always tried


async def fetch_icon(url: str, max_bytes: int) -> tuple[bytes, str] | None:
    """The image at an address and its type, or None when there is none that may be stored. Never raises."""
    # Loaded by name: the module exists only inside a Worker.
    workers: Any = importlib.import_module("workers")
    why = ""
    try:
        response: Any = await workers.fetch(url, headers={**FETCH_HEADERS, "accept": "image/*"}, signal=js_module().AbortSignal.timeout(FETCH_MS))
        length = str(response.headers.get("content-length") or "").strip()
        if int(response.status) != 200:
            why = f"status {int(response.status)}"
        elif site_url(str(response.url or url)) is None:
            why = "redirected to an address that is not allowed"
        elif length.isascii() and length.isdigit() and int(length) > max_bytes:
            why = f"content length {length[:20]}"
        else:
            # Read as a stream: an icon that states no length, or a false one, is never held whole.
            data = bytearray()
            async for piece in response.body:
                data += piece.to_bytes()
                if len(data) > max_bytes:
                    break
            kind = image_type(bytes(data))
            if len(data) <= max_bytes and kind:
                return bytes(data), kind
            why = f"over {max_bytes} bytes" if len(data) > max_bytes else "not an image that is stored"
    except Exception as e:
        why = f"{type(e).__name__}: {str(e)[:200]}"
    logger.info(json.dumps({"event": "carmen_icon_skipped", "url": url[:300], "why": why}))
    return None


async def find_icon(website: object, max_bytes: int, page: Any = fetch_page, icon: Any = fetch_icon) -> tuple[bytes, str] | None:
    """The icon of a company's website and its type, or None. A site whose home page cannot be read
    has no icon here: nothing more is asked of a site that does not answer. Never raises."""
    start = site_url(website)
    home = await page(start) if start else "no address"
    if isinstance(home, str) or site_url(home[0]) is None:
        return None
    for url in icon_links(home[0], home[1]):
        if found := await icon(url, max_bytes):
            return found
    return None
