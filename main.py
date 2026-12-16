"""Solana hourly bars bot, sprint variant: faster momentum rotation.

A quicker-tempo sibling of a slow rotation strategy: ranks the
universe every bar by a blend of 8h/24h returns and the EMA(4)/EMA(18)
gap, volatility-damped, and holds the top 4 names. Exposure scales
with market breadth: near-full when the median symbol trends up, a
quarter book when only leaders do, and a small probe in the least-bad
names when everything trends down, so a cold 72h window bleeds far
less than buy-and-hold while still trading. Rebalances every 8 bars
in two steps (sells, then buys next bar, since sell proceeds cannot
fund same-reply buys), with a -5% stop and a tighter trailing exit
off each position's peak value. Deterministic: no clock, no
randomness, sorted iteration everywhere.
"""

import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars  # noqa: E402

SLIPPAGE_BPS = 400
REBALANCE_EVERY = 8
TOP_N = 4

history = {}      # symbol -> [close, ...] in bar order
ema_fast = {}
ema_slow = {}
peak_ratio = {}   # symbol -> best value/cost seen while held
traded_bars = 0   # non-warmup batches answered
orders_sent = 0
buy_phase = False  # next bar executes the buy leg of a rebalance


def update_history(batch):
    for bar in batch["bars"]:
        sym = bar["symbol"]
        close = int(bar["c"])
        history.setdefault(sym, []).append(close)
        if sym in ema_fast:
            ema_fast[sym] += (close - ema_fast[sym]) * 2 / 5
            ema_slow[sym] += (close - ema_slow[sym]) * 2 / 19
        else:
            ema_fast[sym] = float(close)
            ema_slow[sym] = float(close)


def score(sym):
    closes = history.get(sym, [])
    if len(closes) < 9:
        return None
    last = closes[-1]
    ret8 = last / closes[-9] - 1
    ret24 = last / closes[-25] - 1 if len(closes) >= 25 else ret8
    gap = ema_fast[sym] / ema_slow[sym] - 1
    rets = [closes[i] / closes[i - 1] - 1 for i in range(max(1, len(closes) - 18), len(closes))]
    vol = statistics.pstdev(rets) if len(rets) > 2 else 0.01
    raw = 0.55 * ret8 + 0.25 * ret24 + 0.20 * gap * 3
    return raw / (1 + 10 * vol)


def targets(state):
    """(symbol -> target fraction of equity) for this bar."""
    scored = []
    for sym in sorted(history):
        s = score(sym)
        if s is not None and state.close(sym) is not None:
            scored.append((s, sym))
    if not scored:
        return {}
    scored.sort(reverse=True)
    median = statistics.median(s for s, _ in scored)
    positive = [(s, sym) for s, sym in scored if s > 0]
    if median > 0 and len(positive) >= 4:
        picks, exposure = positive[:TOP_N], 0.95
    elif positive:
        # Leaders only: quarter book, the rest stays in cash.
        picks, exposure = positive[:TOP_N], 0.25
    else:
        picks, exposure = scored[:2], 0.08
    max_weight = state.hello["caps"]["max_weight_bps"] / 10_000
    weights = {sym: max(s, 0.002) for s, sym in picks}
    total = sum(weights.values())
    return {sym: min(exposure * w / total, max_weight * 0.98) for sym, w in weights.items()}


def sell_order(state, sym, qty):
    return {"side": "sell", "symbol": sym, "qty": qty, "max_slippage_bps": SLIPPAGE_BPS}


def risk_exits(state):
    """Stop-loss / trailing sells, checked every bar."""
    orders = []
    for sym in sorted(state.positions):
        held = state.positions[sym]
        if held.cost <= 0:
            continue
        ratio = state.value(sym, held.qty) / held.cost
        peak_ratio[sym] = max(peak_ratio.get(sym, ratio), ratio)
        if ratio < 0.95 or (peak_ratio[sym] > 1.06 and ratio < peak_ratio[sym] * 0.97):
            orders.append(sell_order(state, sym, held.qty))
            peak_ratio.pop(sym, None)
    return orders


def sell_leg(state, goal):
    orders = []
    for sym in sorted(state.positions):
        held = state.positions[sym]
        value = state.value(sym, held.qty)
        want = goal.get(sym, 0.0) * state.equity
        if want <= 0:
            orders.append(sell_order(state, sym, held.qty))
            peak_ratio.pop(sym, None)
        elif value > want * 1.6 and value - want > state.equity * 0.04:
            excess = int(held.qty * (value - want) / value)
            if excess > 0:
                orders.append(sell_order(state, sym, excess))
    return orders


def buy_leg(state, goal):
    orders = []
    cash = state.cash
    min_notional = int(state.hello["fees"]["min_notional_quote_units"])
    for sym in sorted(goal, key=lambda s: -goal[s]):
        held = state.positions.get(sym)
        value = state.value(sym, held.qty) if held else 0
        diff = int(goal[sym] * state.equity) - value
        amount = min(diff, int(cash * 0.98), state.weight_room(sym))
        if amount >= max(min_notional * 2, state.equity // 60):
            orders.append({"side": "buy", "symbol": sym,
                           "notional_quote_units": amount,
                           "max_slippage_bps": SLIPPAGE_BPS})
            cash -= amount
    return orders


def on_batch(state, batch):
    global traded_bars, orders_sent, buy_phase
    update_history(batch)
    if state.warming_up:
        return []
    traded_bars += 1
    cap = state.hello["caps"]["max_orders_per_bar"]
    orders = risk_exits(state)
    stopped = {o["symbol"] for o in orders}
    if buy_phase:
        buy_phase = False
        goal = targets(state)
        orders += [o for o in buy_leg(state, goal) if o["symbol"] not in stopped]
    elif traded_bars % REBALANCE_EVERY == 1:
        goal = targets(state)
        orders += [o for o in sell_leg(state, goal) if o["symbol"] not in stopped]
        buy_phase = True
    # Guardrail insurance: at least 8 trades. If rotation has been
    # quiet late in the window, add a small probe buy in the leader.
    if traded_bars >= 48 and orders_sent + len(orders) < 9 and not orders:
        goal = targets(state)
        if goal:
            sym = max(goal, key=lambda s: goal[s])
            amount = min(state.equity // 25, int(state.cash * 0.5), state.weight_room(sym))
            min_notional = int(state.hello["fees"]["min_notional_quote_units"])
            if amount >= min_notional * 2:
                orders.append({"side": "buy", "symbol": sym,
                               "notional_quote_units": amount,
                               "max_slippage_bps": SLIPPAGE_BPS})
    orders = orders[:cap]
    orders_sent += len(orders)
    return orders


if __name__ == "__main__":
    makefun_bars.run(on_batch)
