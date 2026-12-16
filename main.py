"""Hourly Solana rotation bot, second sprint edition.

Idea in one breath: rank every symbol by how far its close has
travelled over the last day and a half, keep only the names still
climbing, park in cash when the whole board is red, and cut any
holding that sags far enough below what it cost. Rebalance on a
slow cadence so fees and price impact stay small next to the move
being chased. Everything is deterministic: sorted symbols, fixed
windows, no clock, no dice.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars

LOOKBACK_SHORT = 10
LOOKBACK_LONG = 30
REBALANCE_EVERY = 6
MAX_NAMES = 3
STOP_FRACTION = 0.935
SLIPPAGE_BPS = 250

closes = {}
peak_close = {}
bars_seen = 0
pending_buys = []


def note_closes(batch):
    for bar in batch["bars"]:
        symbol = bar["symbol"]
        price = int(bar["c"])
        series = closes.setdefault(symbol, [])
        series.append(price)
        if len(series) > 96:
            del series[: len(series) - 96]
        if price > peak_close.get(symbol, 0):
            peak_close[symbol] = price


def momentum(symbol):
    series = closes.get(symbol, [])
    if len(series) <= LOOKBACK_LONG:
        return None
    now = series[-1]
    short_leg = now / series[-1 - LOOKBACK_SHORT] - 1.0
    long_leg = now / series[-1 - LOOKBACK_LONG] - 1.0
    wiggles = []
    for i in range(len(series) - 12, len(series)):
        if series[i - 1] > 0:
            wiggles.append(abs(series[i] / series[i - 1] - 1.0))
    chop = sum(wiggles) / len(wiggles) if wiggles else 0.0
    return (0.6 * short_leg + 0.4 * long_leg) / (1.0 + 8.0 * chop)


def ranked_symbols(state):
    scored = []
    for symbol in sorted(state.symbols):
        value = momentum(symbol)
        if value is not None and state.close(symbol):
            scored.append((value, symbol))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return scored


def sell_order(state, symbol):
    holding = state.positions.get(symbol)
    if holding is None or holding.qty <= 0:
        return None
    return {
        "side": "sell",
        "symbol": symbol,
        "qty": holding.qty,
        "max_slippage_bps": SLIPPAGE_BPS,
    }


def stopped_out(state, symbol):
    holding = state.positions.get(symbol)
    price = state.close(symbol)
    if holding is None or not price or holding.qty <= 0:
        return False
    worth = state.value(symbol, holding.qty)
    return worth < holding.cost * STOP_FRACTION


def plan_buys(state, winners, exposure):
    if not winners or exposure <= 0:
        return []
    budget = int(state.equity * exposure)
    per_name = budget // len(winners)
    orders = []
    cash_left = state.cash
    for symbol in winners:
        room = state.weight_room(symbol)
        spend = min(per_name, room, cash_left)
        if spend <= 0:
            continue
        impact = state.impact_bps(symbol, spend)
        if impact is not None and impact > 150:
            spend = spend // 2
        if spend <= 0:
            continue
        orders.append(
            {
                "side": "buy",
                "symbol": symbol,
                "notional_quote_units": spend,
                "max_slippage_bps": SLIPPAGE_BPS,
            }
        )
        cash_left -= spend
    return orders


def on_batch(state, batch):
    global bars_seen, pending_buys
    note_closes(batch)
    bars_seen += 1
    if state.warming_up:
        return []
    orders = []
    for symbol in sorted(state.positions):
        if stopped_out(state, symbol):
            order = sell_order(state, symbol)
            if order:
                orders.append(order)
    if orders:
        pending_buys = []
        return orders
    if pending_buys:
        buys = pending_buys
        pending_buys = []
        return buys
    if bars_seen % REBALANCE_EVERY != 0:
        return []
    board = ranked_symbols(state)
    if not board:
        return []
    climbers = [symbol for value, symbol in board if value > 0][:MAX_NAMES]
    median_value = board[len(board) // 2][0]
    if climbers and median_value > 0:
        exposure = 0.92
        winners = climbers
    elif climbers:
        exposure = 0.45
        winners = climbers[:2]
    else:
        exposure = 0.10
        winners = [board[0][1]]
    exits = []
    for symbol in sorted(state.positions):
        if symbol not in winners:
            order = sell_order(state, symbol)
            if order:
                exits.append(order)
    buys = plan_buys(state, winners, exposure)
    if exits:
        pending_buys = buys
        return exits
    return buys


if __name__ == "__main__":
    makefun_bars.run(on_batch)
