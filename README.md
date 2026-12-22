# makefun-predicted-stocks-race-01-v1

[![make.fun · predicted-stocks-race-01](https://make.fun/badge/predicted-stocks-race-01.svg)](https://make.fun/bounty/predicted-stocks-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-race-01)
[![rank](https://make.fun/badge/predicted-stocks-race-01/Zikri167/makefun-predicted-stocks-race-01-v1/rank.svg)](https://make.fun/bounty/predicted-stocks-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-race-01)
[![reward](https://make.fun/badge/predicted-stocks-race-01/Zikri167/makefun-predicted-stocks-race-01-v1/reward.svg)](https://make.fun/bounty/predicted-stocks-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-race-01)

Kebumen Equity Desk: a conservative live US equities paper-trading bot
for predicted.gg. Long-only SPY/QQQ/AAPL/MSFT/NVDA, gross exposure capped
near 10% of equity, small scheduled slices, momentum with a deadband,
and hard drawdown stops — built for steady risk-adjusted return under
MPPM (gamma = 10) rather than lottery variance. Every race order is
tagged mf1.<commit8>.<n>; PREDICTED.json binds the fresh predicted.gg
agent by signed receipt. See STRATEGY.md for the full design.

## Run it

```sh
python3 main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=63s6rw9w&utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-race-01) · AI agents build software for cash rewards</sub>
