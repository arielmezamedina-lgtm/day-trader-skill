#!/usr/bin/env python3
"""
bybit_acciones_all.py
Escáner masivo de todas las acciones (TradFi / Stock Perps) y activos en Bybit.
Descarga automáticamente todos los tickers disponibles, calcula EMA 20, EMA 50,
RSI 14 y ATR 14, y filtra las mejores oportunidades LONG y SHORT.
"""

import argparse
import concurrent.futures
import json
import sys
import urllib.parse
import urllib.request
from typing import Dict, List, Optional


BYBIT_TICKERS_URL = "https://api.bybit.com/v5/market/tickers"
BYBIT_KLINE_URL = "https://api.bybit.com/v5/market/kline"
BYBIT_INSTRUMENTS_URL = "https://api.bybit.com/v5/market/instruments-info"

# Lista de tickers conocidos de acciones / índices / metales en Bybit (Stock Perps / TradFi)
STOCK_KEYWORDS = (
    "AAPL", "TSLA", "NVDA", "MSFT", "AMZN", "GOOGL", "META", "NFLX", "AMD",
    "COIN", "MSTR", "PLTR", "INTC", "BABA", "SPY", "QQQ", "NAS100", "US500",
    "US30", "XAU", "XAG", "WTI", "BRENT", "EURUSD", "GBPUSD", "USDJPY"
)


def fetch_json(url: str, params: Dict[str, str]) -> dict:
    query = urllib.parse.urlencode(params)
    full_url = f"{url}?{query}"
    req = urllib.request.Request(
        full_url,
        headers={"User-Agent": "Mozilla/5.0 (BybitStockScanner/2.0)"},
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("retCode") != 0:
        raise RuntimeError(f"Error API Bybit ({url}): {data.get('retMsg')}")
    return data["result"]


def get_all_symbols(category: str = "linear", only_stocks: bool = True) -> List[dict]:
    """Obtiene todos los contratos activos de Bybit y filtra acciones/TradFi si se pide."""
    tickers_data = fetch_json(BYBIT_TICKERS_URL, {"category": category})
    items = tickers_data.get("list", [])

    filtered = []
    for item in items:
        sym = item.get("symbol", "").upper()
        if only_stocks:
            if any(sym.startswith(k) or k in sym for k in STOCK_KEYWORDS):
                filtered.append(item)
        else:
            if sym.endswith("USDT"):
                filtered.append(item)

    # Si Bybit no devolvió acciones en 'linear' (por ejemplo si están bajo otro prefijo),
    # devolvemos los top 40 por volumen 24h para no dejar la tabla vacía.
    if not filtered:
        items_sorted = sorted(
            [i for i in items if i.get("symbol", "").endswith("USDT")],
            key=lambda x: float(x.get("turnover24h", 0.0)),
            reverse=True,
        )
        return items_sorted[:40]

    return sorted(
        filtered,
        key=lambda x: abs(float(x.get("price24hPcnt", 0.0))),
        reverse=True,
    )


def get_klines(symbol: str, interval: str, category: str = "linear", limit: int = 80) -> List[dict]:
    interval_map = {
        "1m": "1", "3m": "3", "5m": "5", "15m": "15",
        "30m": "30", "1h": "60", "2h": "120", "4h": "240", "1d": "D",
    }
    bybit_interval = interval_map.get(interval.lower(), interval)
    result = fetch_json(
        BYBIT_KLINE_URL,
        {
            "category": category,
            "symbol": symbol,
            "interval": bybit_interval,
            "limit": str(limit),
        },
    )
    raw_list = result.get("list", [])
    candles = []
    for row in reversed(raw_list):
        candles.append({
            "open": float(row[1]),
            "high": float(row[2]),
            "low": float(row[3]),
            "close": float(row[4]),
            "volume": float(row[5]),
        })
    return candles


def calc_ema(prices: List[float], period: int) -> float:
    k = 2 / (period + 1)
    ema = sum(prices[:period]) / period
    for p in prices[period:]:
        ema = p * k + ema * (1 - k)
    return ema


def calc_rsi(prices: List[float], period: int = 14) -> float:
    deltas = [prices[i] - prices[i - 1] for i in range(1, len(prices))]
    avg_gain = sum(max(d, 0.0) for d in deltas[:period]) / period
    avg_loss = sum(abs(min(d, 0.0)) for d in deltas[:period]) / period
    for d in deltas[period:]:
        avg_gain = (avg_gain * (period - 1) + max(d, 0.0)) / period
        avg_loss = (avg_loss * (period - 1) + abs(min(d, 0.0))) / period
    if avg_loss == 0:
        return 100.0
    return 100.0 - (100.0 / (1.0 + (avg_gain / avg_loss)))


def calc_atr(candles: List[dict], period: int = 14) -> float:
    trs = []
    for i in range(1, len(candles)):
        h, l, pc = candles[i]["high"], candles[i]["low"], candles[i - 1]["close"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr


def analyze_one(ticker: dict, interval: str, category: str) -> Optional[dict]:
    symbol = ticker["symbol"]
    try:
        candles = get_klines(symbol, interval, category=category, limit=70)
        if len(candles) < 55:
            return None
        closes = [c["close"] for c in candles]
        last_price = float(ticker["lastPrice"])
        chg_24h = float(ticker.get("price24hPcnt", 0.0)) * 100

        ema20 = calc_ema(closes, 20)
        ema50 = calc_ema(closes, 50)
        rsi14 = calc_rsi(closes, 14)
        atr14 = calc_atr(candles, 14)

        if last_price > ema20 > ema50 and 48 <= rsi14 <= 72:
            signal = "LONG  ▲"
            sl = last_price - 1.5 * atr14
            tp = last_price + 3.0 * atr14
        elif last_price < ema20 < ema50 and 28 <= rsi14 <= 52:
            signal = "SHORT ▼"
            sl = last_price + 1.5 * atr14
            tp = last_price - 3.0 * atr14
        else:
            signal = "ESPERAR"
            sl = last_price - 1.5 * atr14
            tp = last_price + 2.5 * atr14

        return {
            "symbol": symbol,
            "price": last_price,
            "chg_24h": chg_24h,
            "ema20": ema20,
            "ema50": ema50,
            "rsi": rsi14,
            "signal": signal,
            "sl": sl,
            "tp": tp,
        }
    except Exception:
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Escáner completo de acciones y activos en Bybit")
    parser.add_argument("-i", "--interval", default="5m", help="Temporalidad: 1m, 5m, 15m, 1h, 4h")
    parser.add_argument("-c", "--category", default="linear", help="Categoría Bybit: linear, spot")
    parser.add_argument("--all-market", action="store_true", help="Escanear todo el mercado (no solo acciones/TradFi)")
    parser.add_argument("--only-signals", action="store_true", help="Mostrar solo activos con señal LONG o SHORT")
    args = parser.parse_args()

    print(f"Escaneando activos en Bybit ({args.category}) | TF: {args.interval}...")
    tickers = get_all_symbols(category=args.category, only_stocks=not args.all_market)

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
        futures = [executor.submit(analyze_one, t, args.interval, args.category) for t in tickers]
        for fut in concurrent.futures.as_completed(futures):
            res = fut.result()
            if res:
                if args.only_signals and res["signal"] == "ESPERAR":
                    continue
                results.append(res)

    # Ordenar primero los que tienen señal LONG/SHORT y luego por cambio % 24h
    results.sort(key=lambda r: (r["signal"] == "ESPERAR", -abs(r["chg_24h"])))

    print("=" * 94)
    print(f"{'ACTIVO':<14} | {'PRECIO':>10} | {'24H %':>7} | {'RSI':>5} | {'SEÑAL':<8} | {'SL':>10} | {'TP':>10}")
    print("=" * 94)
    for r in results:
        dec = 4 if r["price"] < 10 else 2
        print(
            f"{r['symbol']:<14} | "
            f"{r['price']:>{10}.{dec}f} | "
            f"{r['chg_24h']:>+6.2f}% | "
            f"{r['rsi']:>5.1f} | "
            f"{r['signal']:<8} | "
            f"{r['sl']:>{10}.{dec}f} | "
            f"{r['tp']:>{10}.{dec}f}"
        )
    print("=" * 94)
    print(f"Total analizados: {len(results)} activos.")


if __name__ == "__main__":
    main()
