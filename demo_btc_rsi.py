"""RSI(14) mean-reversion on BTC-USDT: buy < 30, sell > 70, 5 years."""

import ccxt
import pandas as pd
import akquant as aq
from akquant import Strategy, talib

# 1. Fetch 5 years of BTC/USDT daily data
exchange = ccxt.binance()
since = exchange.parse8601("2021-05-10T00:00:00Z")
all_ohlcv = []
while since < exchange.milliseconds():
    ohlcv = exchange.fetch_ohlcv("BTC/USDT", "1d", since=since, limit=1000)
    if not ohlcv:
        break
    all_ohlcv.extend(ohlcv)
    since = ohlcv[-1][0] + 86400000

df = pd.DataFrame(all_ohlcv, columns=["date", "open", "high", "low", "close", "volume"])
df["date"] = pd.to_datetime(df["date"], unit="ms")
print(f"Data: {df['date'].iloc[0].date()} ~ {df['date'].iloc[-1].date()}, {len(df)} bars")

# 2. Pre-compute RSI(14)
df["rsi"] = talib.RSI(df["close"].values, timeperiod=14)


class RSIMeanReversion(Strategy):
    def __init__(self):
        self._idx = -1

    def on_bar(self, bar):
        self._idx += 1
        if self._idx < 14:
            return
        rsi = df["rsi"].iloc[self._idx]
        pos = self.get_position(bar.symbol)

        if pos == 0 and rsi < 30:
            self.buy(symbol=bar.symbol, quantity=1)
            print(f"[{bar.timestamp_str}] BUY  @ {bar.close:.0f} | RSI={rsi:.1f}")
        elif pos > 0 and rsi > 70:
            self.close_position(symbol=bar.symbol)
            print(f"[{bar.timestamp_str}] SELL @ {bar.close:.0f} | RSI={rsi:.1f}")


# 3. Run backtest
result = aq.run_backtest(
    data=df,
    strategy=RSIMeanReversion,
    initial_cash=1000000.0,
    symbols="BTC-USDT",
)

print("\n=== BTC RSI(14) Mean-Reversion | 5Y Backtest ===")
print(result)
