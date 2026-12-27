"""Быстрая проверка: REST (топ-пары) + WebSocket (первые сообщения).

Запуск: python smoke_test.py
"""
import asyncio
import json

import requests
import websockets

import config


def test_rest():
    print("== REST: топ-10 пар по 24h объёму ==")
    r = requests.get(f"{config.REST_BASE_URL}/api/v3/ticker/24hr", timeout=15)
    r.raise_for_status()
    tickers = r.json()
    cand = []
    for t in tickers:
        s = t["symbol"]
        if s.endswith(config.QUOTE_ASSET) and not any(b in s for b in config.EXCLUDED_SUBSTRINGS):
            cand.append((s, float(t["quoteVolume"])))
    cand.sort(key=lambda x: x[1], reverse=True)
    for s, v in cand[: config.TOP_N]:
        print(f"  {s:12s} {v:>18,.0f} USDT")
    return [s for s, _ in cand[: config.TOP_N]]


async def test_ws(symbols):
    print("== WebSocket: первые 3 события ==")
    streams = [f"{s.lower()}@trade" for s in symbols[:3]]
    url = f"{config.WS_BASE_URL}/stream?streams=" + "/".join(streams)
    got = 0
    async with websockets.connect(url, ping_interval=20, close_timeout=5) as ws:
        async for raw in ws:
            msg = json.loads(raw)
            print(" ", msg["stream"], "->", msg["data"]["s"], msg["data"].get("p") or msg["data"].get("k", {}).get("c"))
            got += 1
            if got >= 3:
                break
    print("WS OK")


if __name__ == "__main__":
    syms = test_rest()
    asyncio.run(test_ws(syms))
    print("ВСЁ РАБОТАЕТ")
