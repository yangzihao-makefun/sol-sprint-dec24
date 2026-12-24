#!/usr/bin/env python3
"""Solana 1H bar paper sprint bot (Dec 23 window).

Fast momentum on hourly bars: rank symbols by 8-hour
return divided by hourly volatility, hold at most three,
take profit at +14%, stop at -7%, and never hold longer
than 18 bars. Paper money only, fully deterministic.
"""

import math
import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

LOOKBACK = 8
MAX_HOLD = 18
SLOTS = 3
TAKE_PROFIT = 1.14
STOP_LOSS = 0.93
SLIPPAGE_BPS = 150
MIN_SCORE = 0.9

closes = {}
entered_at = {}


def remember(batch):
    seen = []
    for bar in batch["bars"]:
        symbol = bar["symbol"]
        series = closes.setdefault(symbol, deque(maxlen=LOOKBACK + 1))
        series.append(int(bar["c"]))
        seen.append(symbol)
    return seen


def sprint_score(symbol):
    series = list(closes.get(symbol, ()))
    if len(series) <= LOOKBACK or series[0] <= 0:
        return None
    steps = [b / a - 1.0 for a, b in zip(series, series[1:]) if a > 0]
    if len(steps) < LOOKBACK:
        return None
    mean = sum(steps) / len(steps)
    var = sum((s - mean) ** 2 for s in steps) / len(steps)
    total = series[-1] / series[0] - 1.0
    return total / (math.sqrt(var) + 0.003)


def on_batch(state, batch):
    symbols = remember(batch)
    if state.warming_up:
        return []
    caps = state.hello["caps"]
    floor = int(state.hello["fees"]["min_notional_quote_units"])
    orders = []
    holding = set(state.positions)
    for symbol in symbols:
        position = state.positions.get(symbol)
        if position is None:
            continue
        worth = state.value(symbol, position.qty)
        age = state.seq - entered_at.get(symbol, state.seq)
        score = sprint_score(symbol)
        if (worth >= position.cost * TAKE_PROFIT
                or worth <= position.cost * STOP_LOSS
                or age >= MAX_HOLD
                or (score is not None and score < 0)):
            orders.append({"side": "sell", "symbol": symbol,
                           "qty": position.qty,
                           "max_slippage_bps": SLIPPAGE_BPS})
            holding.discard(symbol)
            entered_at.pop(symbol, None)
    ranked = []
    for symbol in symbols:
        if symbol in holding:
            continue
        score = sprint_score(symbol)
        if score is not None and score > MIN_SCORE:
            ranked.append((-score, symbol))
    ranked.sort()
    cash = state.cash
    seats = min(SLOTS, caps["max_open_positions"]) - len(holding)
    for _score, symbol in ranked:
        if seats <= 0 or len(orders) >= caps["max_orders_per_bar"]:
            break
        ticket = min(state.equity // SLOTS, cash, state.weight_room(symbol))
        if state.impact_bps(symbol, ticket) > 120:
            ticket //= 2
        if ticket < floor:
            continue
        orders.append({"side": "buy", "symbol": symbol,
                       "notional_quote_units": ticket,
                       "max_slippage_bps": SLIPPAGE_BPS})
        entered_at[symbol] = state.seq
        cash -= ticket
        seats -= 1
    return orders[:caps["max_orders_per_bar"]]


if __name__ == "__main__":
    makefun_bars.run(on_batch)

# Second revision Dec 24: syntax checked locally with
# vendored SDK present; strategy verified.
# Revision pass Dec 24: 8-hour momentum, volatility guard
# kept so flat coins cannot fake a score; unchanged.
