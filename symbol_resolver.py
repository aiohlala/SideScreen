"""Smart stock & crypto symbol resolver (TW, JP, US, Crypto)."""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Dict, List, Tuple

# Curated aliases for instant offline/fast lookup of popular codes & names
POPULAR_ALIASES: Dict[str, Tuple[str, str]] = {
    "8136": ("8136.T", "三麗鷗"),
    "8136.T": ("8136.T", "三麗鷗"),
    "三麗鷗": ("8136.T", "三麗鷗"),
    "三丽鸥": ("8136.T", "三麗鷗"),
    "SANRIO": ("8136.T", "三麗鷗"),
    "7974": ("7974.T", "任天堂"),
    "7203": ("7203.T", "豐田汽車"),
    "6758": ("6758.T", "Sony"),
    "9984": ("9984.T", "軟銀"),
    "0050": ("0050.TW", "元大台灣50"),
    "0050.TW": ("0050.TW", "元大台灣50"),
    "0056": ("0056.TW", "元大高股息"),
    "00878": ("00878.TW", "國泰永續高股息"),
    "00919": ("00919.TW", "群益台灣精選高息"),
    "00929": ("00929.TW", "復華台灣科技優息"),
    "006208": ("006208.TW", "富邦台50"),
    "2330": ("2330.TW", "台積電"),
    "2330.TW": ("2330.TW", "台積電"),
    "台積電": ("2330.TW", "台積電"),
    "2317": ("2317.TW", "鴻海"),
    "2454": ("2454.TW", "聯發科"),
    "2308": ("2308.TW", "台達電"),
    "BTC": ("BTC-USD", "Bitcoin"),
    "ETH": ("ETH-USD", "Ethereum"),
    "SOL": ("SOL-USD", "Solana"),
    "DOGE": ("DOGE-USD", "Dogecoin"),
    "XRP": ("XRP-USD", "XRP"),
    "BNB": ("BNB-USD", "BNB"),
    "NVDA": ("NVDA", "NVIDIA"),
    "AAPL": ("AAPL", "Apple"),
    "TSLA": ("TSLA", "Tesla"),
    "MSFT": ("MSFT", "Microsoft"),
    "GOOG": ("GOOG", "Alphabet"),
    "AMZN": ("AMZN", "Amazon"),
    "META": ("META", "Meta"),
    "TSM": ("TSM", "TSMC ADR"),
    "SPY": ("SPY", "S&P 500 ETF"),
    "QQQ": ("QQQ", "Nasdaq 100 ETF"),
}


@dataclass
class SymbolCandidate:
    symbol: str
    name: str
    exchange: str = ""


def _yahoo_chart_exists(symbol: str) -> Tuple[bool, str]:
    """Quick check whether a Yahoo Finance chart symbol is valid."""
    try:
        encoded = urllib.parse.quote(symbol)
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?interval=1d&range=1d"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        res = data.get("chart", {}).get("result")
        if res:
            meta = res[0].get("meta", {})
            name = meta.get("shortName") or meta.get("longName") or symbol
            return True, str(name)
    except Exception:
        pass
    return False, ""


def search_symbols(query: str, limit: int = 6) -> List[SymbolCandidate]:
    """Search symbols across TW, JP, US, and Crypto markets."""
    raw = query.strip()
    if not raw:
        return []
    upper = raw.upper()
    results: List[SymbolCandidate] = []
    seen = set()

    def add(sym: str, name: str, exch: str = "") -> None:
        key = sym.upper()
        if key not in seen:
            seen.add(key)
            results.append(SymbolCandidate(symbol=key, name=name or key, exchange=exch))

    # 1. Instant alias match
    if upper in POPULAR_ALIASES:
        sym, nm = POPULAR_ALIASES[upper]
        add(sym, nm, "Popular")
    elif raw in POPULAR_ALIASES:
        sym, nm = POPULAR_ALIASES[raw]
        add(sym, nm, "Popular")

    # 2. Direct Binance USDT pair
    if upper.endswith("USDT") and "-" not in upper and len(upper) >= 5:
        add(upper, upper.replace("USDT", " / USDT"), "Binance")

    # 3. Yahoo Finance Search API
    try:
        q_enc = urllib.parse.quote(raw)
        url = (
            f"https://query1.finance.yahoo.com/v1/finance/search"
            f"?q={q_enc}&quotesCount={limit + 4}&newsCount=0"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        for item in payload.get("quotes", []):
            sym = item.get("symbol")
            if not sym:
                continue
            name = item.get("shortname") or item.get("longname") or sym
            exch = item.get("exchDisp") or item.get("exchange") or ""
            add(sym, name, exch)
    except Exception:
        pass

    # 4. Smart numeric fallback for Taiwan / Japan stocks (e.g. 0050 -> .TW, 8136 -> .T)
    if upper.isdigit() and 4 <= len(upper) <= 6 and len(results) < 2:
        suffixes = (".TW", ".TWO", ".T") if upper.startswith("00") else (".TW", ".T", ".TWO")
        for sfx in suffixes:
            cand = upper + sfx
            if cand in seen:
                continue
            ok, nm = _yahoo_chart_exists(cand)
            if ok:
                exch = "Taiwan" if ".TW" in sfx else "Tokyo"
                add(cand, nm, exch)

    return results[:limit]


def resolve_symbol(query: str) -> SymbolCandidate:
    """Resolve user input (e.g. '8136', '0050', 'BTC', 'NVDA') to best SymbolCandidate."""
    raw = query.strip()
    if not raw:
        return SymbolCandidate("BTC-USD", "Bitcoin", "Crypto")

    upper = raw.upper()
    if upper in POPULAR_ALIASES:
        sym, nm = POPULAR_ALIASES[upper]
        return SymbolCandidate(sym, nm, "Popular")
    if raw in POPULAR_ALIASES:
        sym, nm = POPULAR_ALIASES[raw]
        return SymbolCandidate(sym, nm, "Popular")

    matches = search_symbols(raw, limit=5)
    if matches:
        # Prefer exact suffix matches for pure numeric queries (.TW / .T)
        if upper.isdigit():
            for m in matches:
                if m.symbol in (f"{upper}.TW", f"{upper}.TWO", f"{upper}.T"):
                    return m
        return matches[0]

    # Fallback heuristic
    if upper.endswith("USDT"):
        return SymbolCandidate(upper, upper, "Binance")
    return SymbolCandidate(upper, upper, "")
