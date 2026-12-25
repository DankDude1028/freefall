"""Looks up live facts for a question, without opening a browser.

Runs only when the model asks for it, so ordinary commands never wait on the network. Only the
search words leave the PC. Everything that comes back is untrusted text and is labelled that way.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import dataclass, field
import html
import ipaddress
import re
import socket
from urllib.parse import parse_qs, urlparse
import xml.etree.ElementTree as ET

import httpx

_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Freefall/1.0", "Accept-Language": "en-US,en;q=0.8"}
_WEATHER_RE = re.compile(r"\b(weather|forecast|temperature|rain(?:ing)?|snow(?:ing)?|umbrella|humid|windy?)\b", re.I)
_NEWS_RE = re.compile(
    r"\b(news|headlines?|latest|today|tonight|yesterday|last night|this (?:morning|week|weekend)|score|won|win|game|match|election|"
    r"breaking|announced|released?)\b", re.I,
)
_NEWS_NOISE = re.compile(
    r"\b(?:what|whats|is|are|in|the|any|news|headlines?|latest|top|stories|story|today|tonight|yesterday|this|morning|week|right|now|happening|"
    r"going|on|world|breaking|me|tell|about|give|recent|current|s|for|big)\b"
)
# Never send something that looks like an account, a card, a key or an address to a search engine.
_PRIVATE_RE = re.compile(r"[\w.+-]+@[\w-]+\.\w+|(?:\d[ -]?){9,}|\b(?:sk|pk|ghp|xox[bp])[-_]\w{8,}|\b(?=\w*\d)(?=\w*[a-z])(?=\w*[A-Z])\w{20,}\b")
_PLACE_NOISE = re.compile(
    r"\b(?:what|what's|whats|is|the|weather|forecast|temperature|like|in|for|at|near|today|tomorrow|tonight|now|right|current|currently|"
    r"this|week|weekend|will|it|rain|raining|snow|snowing|be|going|to|do|i|need|an|umbrella|outside|here|me|my|area|local|how|hot|cold|"
    r"humid|wind|windy|and|a|please|get|check|city|location|me)\b", re.I,
)
_WEATHER_CODES = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "foggy", 48: "icy fog", 51: "light drizzle", 53: "drizzle",
    55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
    66: "freezing rain", 67: "freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light showers",
    81: "showers", 82: "heavy showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorms", 96: "thunderstorms with hail",
    99: "thunderstorms with hail",
}


@dataclass(slots=True)
class Lookup:
    ok: bool
    text: str  # for the model
    source: str = ""  # site to credit
    place: str = ""  # town a forecast was found for
    ask: str = ""  # what the user has to say before this can be looked up
    urls: list[str] = field(default_factory=list)


def is_private(query: str) -> bool:
    return bool(_PRIVATE_RE.search(query))


def is_weather(text: str) -> bool:
    return bool(_WEATHER_RE.search(text))


def _strip(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def parse_results(page: str, limit: int = 5) -> list[tuple[str, str, str]]:
    """(title, url, snippet) for each ordinary result, without the ads."""
    out = []
    for block in page.split('class="result__a"')[1:]:
        link = re.match(r'\s+href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not link:
            continue
        url = html.unescape(link[1])
        if "uddg=" in url:
            url = parse_qs(urlparse(url).query).get("uddg", [""])[0]
        if not url.startswith(("http://", "https://")) or "duckduckgo.com/y.js" in url:
            continue
        snip = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', block, re.S)
        out.append((_strip(link[2])[:120], url, _strip(snip[1])[:300] if snip else ""))
        if len(out) == limit:
            break
    return out


def best_passages(page: str, query: str, limit: int = 700) -> str:
    """The sentences of a page that share the most words with the question, in page order."""
    body = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header|form)\b.*?</\1>", " ", page)
    body = re.sub(r"(?i)</?(?:p|div|li|tr|h[1-6]|br|td|section)[^>]*>", "\n", body)
    words = {w for w in re.findall(r"[a-z0-9]{3,}", query.lower())}
    scored = []
    for n, line in enumerate(body.split("\n")):
        text = _strip(line)
        if not 30 <= len(text) <= 1200:
            continue
        for part in re.split(r"(?<=[.!?])\s+", text):
            if 25 <= len(part) <= 400:
                hits = len(words & set(re.findall(r"[a-z0-9]{3,}", part.lower())))
                if hits:
                    scored.append((hits + (0.5 if re.search(r"\d", part) else 0), n, part))
    picked, room = [], limit
    for hits, n, part in sorted(scored, key=lambda s: (-s[0], s[1])):
        if len(part) <= room and part not in (p for _, p in picked):
            picked.append((n, part))
            room -= len(part)
    return " ".join(p for _, p in sorted(picked))


async def _public_host(url: str) -> bool:
    """Refuse addresses inside the home or office network, so a search result cannot reach a router page."""
    host = urlparse(url).hostname or ""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
        return bool(infos) and all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)
    except (OSError, ValueError):
        return False


async def _read_page(client: httpx.AsyncClient, url: str, query: str) -> str:
    try:
        for _ in range(4):  # follow redirects by hand, checking each address
            if not url.startswith(("http://", "https://")) or not await _public_host(url):
                return ""
            async with client.stream("GET", url, follow_redirects=False) as r:
                if r.is_redirect:
                    url = str(r.url.join(r.headers["location"]))
                    continue
                if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
                    return ""
                data = b""
                async for chunk in r.aiter_bytes():
                    data += chunk
                    if len(data) > 700_000:
                        break
                return best_passages(data.decode(r.encoding or "utf-8", errors="replace"), query)
    except (httpx.HTTPError, KeyError, LookupError):
        pass
    return ""


def news_topic(query: str) -> str:
    """What the news should be about, or "" for the day's top stories."""
    return " ".join(_NEWS_NOISE.sub(" ", re.sub(r"[^\w\s]", " ", query.lower().replace("'s", ""))).split())


async def _headlines(client: httpx.AsyncClient, query: str) -> list[str]:
    where = {"hl": "en-US", "gl": "US", "ceid": "US:en"}
    topic = news_topic(query)
    try:
        if topic:
            r = await client.get("https://news.google.com/rss/search", params={"q": topic, **where})
        else:
            r = await client.get("https://news.google.com/rss", params=where)
        r.raise_for_status()
        items = ET.fromstring(r.content).findall(".//item")[:5]
        return [f'{i.findtext("title", "")[:150]} ({i.findtext("pubDate", "")[5:16]})' for i in items]
    except (httpx.HTTPError, ET.ParseError):
        return []


async def _weather(client: httpx.AsyncClient, query: str, home: str) -> Lookup:
    named = " ".join(_PLACE_NOISE.sub(" ", re.sub(r"[^\w\s,.'-]", " ", query)).split()).strip(" ,.'-")
    place = named or home
    if not place:
        return Lookup(False, "No town is known yet.", ask="Which town should I check?")
    city, _, region = (p.strip() for p in place.partition(","))
    r = await client.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": city, "count": 10})
    found = r.json().get("results") or []
    if not found and " " in city:  # "Mobile Alabama" without the comma
        city, region = city.rsplit(" ", 1)
        r = await client.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": city, "count": 10})
        found = r.json().get("results") or []
    if not found:
        return Lookup(False, f'No town called "{place}" was found.', ask=f"I couldn't find a town called {place}. Which town should I check?")
    best = found[0]
    if region:
        hay = lambda f: f'{f.get("admin1", "")} {f.get("country", "")} {f.get("country_code", "")}'.lower()  # noqa: E731
        initials = lambda f: "".join(w[0] for w in f.get("admin1", "").split()).lower()  # noqa: E731
        low = region.lower().strip(". ")
        best = next((f for f in found if low in hay(f) or low == initials(f) or f.get("admin1", "").lower().startswith(low)), best)
    fahrenheit = best.get("country_code") in ("US", "LR", "BS", "KY", "PW", "FM", "MH")
    r = await client.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": best["latitude"], "longitude": best["longitude"], "timezone": "auto", "forecast_days": 4,
            "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "temperature_unit": "fahrenheit" if fahrenheit else "celsius", "wind_speed_unit": "mph" if fahrenheit else "kmh",
        },
    )
    r.raise_for_status()
    data, unit = r.json(), "F" if fahrenheit else "C"
    now, day = data["current"], data["daily"]
    label = ", ".join(dict.fromkeys(p for p in (best["name"], best.get("admin1", "")) if p))
    lines = [
        f'Now in {label}: {now["temperature_2m"]:.0f}°{unit}, feels like {now["apparent_temperature"]:.0f}°{unit}, '
        f'{_WEATHER_CODES.get(now["weather_code"], "unsettled")}, wind {now["wind_speed_10m"]:.0f} {"mph" if fahrenheit else "km/h"}.'
    ]
    for i, date in enumerate(day["time"]):
        name = ("Today", "Tomorrow")[i] if i < 2 else date
        lines.append(
            f'{name}: {_WEATHER_CODES.get(day["weather_code"][i], "unsettled")}, high {day["temperature_2m_max"][i]:.0f}, '
            f'low {day["temperature_2m_min"][i]:.0f}, {day["precipitation_probability_max"][i] or 0}% chance of rain or snow.'
        )
    return Lookup(True, "\n".join(lines), "open-meteo.com", label)


async def look_up(query: str, home: str = "", client: httpx.AsyncClient | None = None, limit_s: float = 7.0) -> Lookup:
    query = " ".join(query.split())[:160]
    if not query:
        return Lookup(False, "The lookup had no question in it.")
    if is_private(query):
        return Lookup(False, "That contains private details, so it was not sent to a search engine. Answer without looking it up.")
    own = client or httpx.AsyncClient(headers=_HEADERS, timeout=httpx.Timeout(4.0, connect=3.0), follow_redirects=True)
    try:
        return await asyncio.wait_for(_search(own, query, home), limit_s)
    except (httpx.HTTPError, asyncio.TimeoutError, KeyError, ValueError, IndexError):
        return Lookup(False, "The web could not be reached. Tell the user you could not look it up right now.")
    finally:
        if client is None:
            await own.aclose()


async def _search(client: httpx.AsyncClient, query: str, home: str) -> Lookup:
    if _WEATHER_RE.search(query):
        return await _weather(client, query, home)
    news = asyncio.create_task(_headlines(client, query)) if _NEWS_RE.search(query) else None
    if news and not news_topic(query):
        heads = await news
        if heads:
            return Lookup(True, "\n".join(f"Top story: {h}" for h in heads), "news.google.com")
    results: list[tuple[str, str, str]] = []
    try:
        page = await client.post("https://html.duckduckgo.com/html/", data={"q": query})
        results = parse_results(page.text) if page.status_code == 200 else []
    except httpx.HTTPError:
        if news is None:
            raise
    heads = await news if news else []
    if not results and not heads:
        return Lookup(False, "Nothing useful came back. Tell the user, or open a browser search with open_url if they want to look themselves.")
    top = [u for _t, u, _s in results[:2]]
    pages = await asyncio.gather(*(asyncio.wait_for(_read_page(client, u, query), 2.5) for u in top), return_exceptions=True)
    lines = [f"Headline: {h}" for h in heads]
    lines += [f"{urlparse(u).hostname}: {t}. {s}" for t, u, s in results[:4]]
    lines += [f"From {urlparse(u).hostname}: {p}" for u, p in zip(top, pages) if isinstance(p, str) and p]
    hosts = Counter((urlparse(u).hostname or "").removeprefix("www.") for u in top)
    source = next(iter(hosts), "") or "news.google.com"
    return Lookup(True, "\n".join(lines)[:3200], source, urls=top)
