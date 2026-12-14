#!/usr/bin/env python3
"""
bybit_analysis.py
Análisis técnico de futuros perpetuos (linear) en Bybit usando la API pública v5.
Calcula EMA 20, EMA 50, RSI 14, ATR 14 y niveles sugeridos de entrada, SL y TP.
"""

import argparse
import json
import sys
import urllib.parse
import urllib.request
from typing import Dict, List


BYBIT_KLINE_URL = "https://api.bybit.com/v5/market/kline"
BYBIT_TICKER_URL = "https://api.bybit.com/v5/market/tickers"


def fetch_json(url: str, params: Dict[str, str]) -> dict:
    query = urllib.parse.urlencode(params)
    full_url = f"{url}?{query}"
    req = urllib.request.Request(
        full_url,
        headers={"User-Agent": "Mozilla/5.0 (BybitAnalysisBot/1.0)"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("retCode") != 0:
        raise RuntimeError(f"Error API Bybit: {data.get('retMsg')}")
    return data["result"]


def get_klines(symbol: str, interval: str, category: str = "linear", limit: int = 100) -> List[dict]:
    interval_map = {
        "1m": "1",
        "3m": "3",
        "5m": "5",
        "15m": "15",
        "30m": "30",
        "1h": "60",
        "2h": "120",
        "4h": "240",
        "1d": "D",
    }
    bybit_interval = interval_map.get(interval.lower(), interval)
    result = fetch_json(
        BYBIT_KLINE_URL,
        {
            "category": category,
            "symbol": symbol.upper(),
            "interval": bybit_interval,
            "limit": str(limit),
        },
    )
    raw_list = result.get("list", [])
    candles = []
    for row in reversed(raw_list):
        candles.append(
            {
                "timestamp": int(row[0]),
                "open": float(row[1]),
                "high": float(row[2]),
                "low": float(row[3]),
                "close": float(row[4]),
                "volume": float(row[5]),
            }
        )
    return candles


def get_ticker(symbol: str, category: str = "linear") -> dict:
    result = fetch_json(
        BYBIT_TICKER_URL,
        {"category": category, "symbol": symbol.upper()},
    )
    items = result.get("list", [])
    if not items:
        raise RuntimeError(f"No se encontró ticker para {symbol}")
    return items[0]


def calculate_ema(prices: List[float], period: int) -> List[float]:
    if len(prices) < period:
        raise ValueError(f"Se necesitan al menos {period} velas para EMA {period}")
    k = 2 / (period + 1)
    ema_values = [sum(prices[:period]) / period]
    for price in prices[period:]:
        ema_values.append(price * k + ema_values[-1] * (1 - k))
    return ema_values


def calculate_rsi(prices: List[float], period: int = 14) -> float:
    if len(prices) <= period:
        raise ValueError(f"Se necesitan más de {period} velas para RSI")
    deltas = [prices[i] - prices[i - 1] for i in range(1, len(prices))]
    gains = [max(d, 0.0) for d in deltas[:period]]
    losses = [abs(min(d, 0.0)) for d in deltas[:period]]

    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period

    for d in deltas[period:]:
        gain = max(d, 0.0)
        loss = abs(min(d, 0.0))
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period

    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def calculate_atr(candles: List[dict], period: int = 14) -> float:
    if len(candles) <= period:
        raise ValueError(f"Se necesitan más de {period} velas para ATR")
    trs = []
    for i in range(1, len(candles)):
        high = candles[i]["high"]
        low = candles[i]["low"]
        prev_close = candles[i - 1]["close"]
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        trs.append(tr)

    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr


def analyze_market(symbol: str, interval: str, category: str, balance: float, leverage: int) -> None:
    candles = get_klines(symbol, interval, category=category, limit=120)
    ticker = get_ticker(symbol, category=category)

    closes = [c["close"] for c in candles]
    last_price = float(ticker["lastPrice"])
    price_24h_pcnt = float(ticker.get("price24hPcnt", 0.0)) * 100
    funding_rate = float(ticker.get("fundingRate", 0.0)) * 100

    ema20 = calculate_ema(closes, 20)[-1]
    ema50 = calculate_ema(closes, 50)[-1]
    rsi14 = calculate_rsi(closes, 14)
    atr14 = calculate_atr(candles, 14)

    if last_price > ema20 > ema50 and 50 <= rsi14 <= 70:
        trend = "ALCISTA (LONG)"
        sl_price = last_price - (1.5 * atr14)
        tp_price = last_price + (3.0 * atr14)
    elif last_price < ema20 < ema50 and 30 <= rsi14 <= 50:
        trend = "BAJISTA (SHORT)"
        sl_price = last_price + (1.5 * atr14)
        tp_price = last_price - (3.0 * atr14)
    else:
        trend = "LATERAL / COMPRESIÓN (ESPERAR RUPTURA)"
        sl_price = last_price - (1.5 * atr14)
        tp_price = last_price + (2.5 * atr14)

    usable_margin = round(balance * 0.75, 4)
    notional_value = usable_margin * leverage
    qty = notional_value / last_price

    decimals = 4 if last_price < 10 else 2

    print("=" * 56)
    print(f" BYBIT FUTURES ({category.upper()}) | {symbol.upper()} | TF: {interval}")
    print("=" * 56)
    print(f" Precio Actual : {last_price:.{decimals}f} USDT ({price_24h_pcnt:+.2f}% 24h)")
    print(f" Funding Rate  : {funding_rate:+.4f}%")
    print("-" * 56)
    print(f" EMA 20        : {ema20:.{decimals}f}")
    print(f" EMA 50        : {ema50:.{decimals}f}")
    print(f" RSI (14)      : {rsi14:.2f}")
    print(f" ATR (14)      : {atr14:.{decimals}f}")
    print("-" * 56)
    print(f" Estructura    : {trend}")
    print(f" SL Sugerido   : {sl_price:.{decimals}f}")
    print(f" TP Sugerido   : {tp_price:.{decimals}f}")
    print("-" * 56)
    print(f" Gestión (Saldo: ${balance:.2f} | Aislado {leverage}x):")
    print(f"   Margen usado: ${usable_margin:.2f} USDT (25% reserva comisión)")
    print(f"   Posición    : {qty:.2f} {symbol.upper().replace('USDT', '')} (~${notional_value:.2f} USDT)")
    print("=" * 56)


def main() -> None:
    parser = argparse.ArgumentParser(description="Analizador técnico de Bybit Futures")
    parser.add_argument("symbol", help="Par a analizar, ej: XRPUSDT, BTCUSDT")
    parser.add_argument("-i", "--interval", default="5m", help="Temporalidad: 1m, 5m, 15m, 1h, 4h")
    parser.add_argument("-c", "--category", default="linear", help="Categoría Bybit: linear, inverse, spot")
    parser.add_argument("-b", "--balance", type=float, default=0.72, help="Saldo disponible en Futuros (USDT)")
    parser.add_argument("-l", "--leverage", type=int, default=20, help="Apalancamiento aislado sugerido")
    args = parser.parse_args()

    try:
        analyze_market(args.symbol, args.interval, args.category, args.balance, args.leverage)
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
