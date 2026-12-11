"""Information lookups — all free, no API keys."""
import urllib.parse
import xml.etree.ElementTree as ET

import requests

import config
from . import tool

UA = {"User-Agent": "Apollo/1.0 (personal assistant)"}


@tool("Get current weather and today's forecast. Defaults to the user's home city.",
      {"city": ("string", "City name; omit for home city")}, optional=("city",))
def get_weather(city=None):
    city = city or config.HOME_CITY
    r = requests.get(f"https://wttr.in/{urllib.parse.quote(city)}", params={"format": "j1"},
                     headers=UA, timeout=15)
    r.raise_for_status()
    d = r.json()
    cur, today = d["current_condition"][0], d["weather"][0]
    hourly = today.get("hourly") or []
    rain = max(int(h.get("chanceofrain", 0)) for h in hourly) if hourly else None
    out = (f"{city}: {cur['weatherDesc'][0]['value'].strip()}, {cur['temp_C']} °C "
           f"(feels like {cur['FeelsLikeC']} °C), humidity {cur['humidity']}%. "
           f"Today: high {today['maxtempC']} °C, low {today['mintempC']} °C")
    return out + (f", up to {rain}% chance of rain." if rain is not None else ".")


@tool("Get the latest news headlines, optionally about a topic (e.g. 'markets', 'technology', 'cricket', 'RBI').",
      {"topic": ("string", "Topic; omit for top stories")}, optional=("topic",))
def get_news(topic=None):
    params = {"hl": "en-IN", "gl": "IN", "ceid": "IN:en"}
    url = "https://news.google.com/rss"
    if topic:
        url += "/search"
        params["q"] = topic
    r = requests.get(url, params=params, headers=UA, timeout=15)
    r.raise_for_status()
    items = ET.fromstring(r.content).findall(".//item")[:7]
    lines = [f"- {it.findtext('title', '').strip()}" for it in items]
    return "\n".join(lines) if lines else "No headlines found."


@tool("Get the latest price of a stock, index or crypto. NSE stocks use the .NS suffix "
      "(RELIANCE.NS, HDFCBANK.NS, TCS.NS); Nifty 50 is ^NSEI; Sensex is ^BSESN; "
      "US stocks are plain (AAPL); crypto like BTC-USD; gold futures GC=F.",
      {"symbol": ("string", "Ticker symbol")})
def get_stock_price(symbol):
    import yfinance as yf
    hist = yf.Ticker(symbol).history(period="5d")
    if hist.empty:
        return f"No price data for {symbol}. The symbol may be wrong."
    last = float(hist["Close"].iloc[-1])
    prev = float(hist["Close"].iloc[-2]) if len(hist) > 1 else last
    chg = last - prev
    pct = chg / prev * 100 if prev else 0.0
    when = hist.index[-1].strftime("%d %b")
    return f"{symbol}: {last:,.2f} ({chg:+,.2f}, {pct:+.2f}% vs previous close) as of {when}."


@tool("Get the exchange rate between two currencies, e.g. USD to INR.",
      {"base": ("string", "From currency code, e.g. USD"), "target": ("string", "To currency code, e.g. INR")})
def get_exchange_rate(base, target):
    base, target = base.upper().strip(), target.upper().strip()
    d = requests.get(f"https://open.er-api.com/v6/latest/{base}", headers=UA, timeout=15).json()
    if d.get("result") != "success":
        return f"Couldn't fetch rates for {base}."
    rate = d["rates"].get(target)
    if rate is None:
        return f"Unknown currency code {target}."
    return f"1 {base} = {rate:,.4f} {target} (daily reference rate, updated {d.get('time_last_update_utc', '')[:16]})."


@tool("Look up a factual summary about a topic, person, place, event or concept on Wikipedia.",
      {"topic": ("string", "What to look up")})
def wikipedia_summary(topic):
    s = requests.get("https://en.wikipedia.org/w/api.php", headers=UA, timeout=15, params={
        "action": "query", "list": "search", "srsearch": topic, "format": "json", "srlimit": 1}).json()
    hits = s.get("query", {}).get("search", [])
    if not hits:
        return f"Nothing on Wikipedia about {topic}."
    title = hits[0]["title"]
    d = requests.get("https://en.wikipedia.org/api/rest_v1/page/summary/"
                     + urllib.parse.quote(title.replace(" ", "_")), headers=UA, timeout=15).json()
    return f"{title}: {d.get('extract', 'No summary available.')}"
