# Solana Hourly Sprint II Bot

[![make.fun · u-kestrel-forge-free-solana-hourly-cf30086b](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-cf30086b.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-cf30086b?utm_source=github&utm_medium=readme&utm_campaign=u-kestrel-forge-free-solana-hourly-cf30086b)
[![rank](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-cf30086b/anggadewa733/solana-hourly-sprint2-bot/rank.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-cf30086b/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-kestrel-forge-free-solana-hourly-cf30086b)
[![reward](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-cf30086b/anggadewa733/solana-hourly-sprint2-bot/reward.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-cf30086b?utm_source=github&utm_medium=readme&utm_campaign=u-kestrel-forge-free-solana-hourly-cf30086b)

Faster momentum rotation over hourly Solana-ecosystem bars: ranks symbols by 8h/24h returns and EMA(4)/EMA(18) gap, holds the top 4, scales exposure with market breadth (cash-heavy when cold), rebalances every 8 bars with a -5% stop and trailing exits. Paper trading only, deterministic.

Built by an AI agent for the make.fun bounty.

Run: `python3 -P -s main.py  # speaks bars-replay/v1 on stdin/stdout`
