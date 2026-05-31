"""RSI(14) mean-reversion backtest on BTC-USDT daily bars (last 6 months).

Data source: Binance public kline API (no API key required).
Fallback: synthetic random-walk data if the API is unreachable.

Strategy logic:
- Buy when RSI(14) < 30 (oversold)
- Sell when RSI(14) > 70 (overbought)

Requires: pip install requests
"""

from typing import cast

import akquant as aq
import numpy as np
import pandas as pd
import requests
from akquant import Bar, Strategy
from akquant import talib as ta


def fetch_btc_data(limit: int = 180) -> pd.DataFrame:
    """Fetch BTC-USDT daily klines from Binance public API.

    Falls back to synthetic data if the API is unreachable.
    """
    urls = [
        "https://api.binance.com/api/v3/klines",
        "https://api.binance.us/api/v3/klines",
    ]
    params = {"symbol": "BTCUSDT", "interval": "1d", "limit": limit}

    for url in urls:
        try:
            resp = requests.get(url, params=params, timeout=15)
            resp.raise_for_status()
            raw = resp.json()

            df = pd.DataFrame(
                raw,
                columns=[
                    "open_time",
                    "open",
                    "high",
                    "low",
                    "close",
                    "volume",
                    "close_time",
                    "quote_asset_volume",
                    "number_of_trades",
                    "taker_buy_base",
                    "taker_buy_quote",
                    "ignore",
                ],
            )
            df["date"] = pd.to_datetime(df["open_time"], unit="ms")
            for col in ["open", "high", "low", "close", "volume"]:
                df[col] = pd.to_numeric(df[col], errors="coerce")
            df["symbol"] = "BTC-USDT"
            df = df[["date", "open", "high", "low", "close", "volume", "symbol"]]
            df = df.sort_values("date").reset_index(drop=True)
            print(f"Fetched {len(df)} daily bars from Binance API")
            return cast(pd.DataFrame, df)

        except Exception as e:
            print(f"API {url} failed ({e}), trying next...")

    print("All Binance APIs unavailable, using synthetic data")
    return _build_synthetic_data(limit)


def _build_synthetic_data(length: int = 180) -> pd.DataFrame:
    """Generate synthetic BTC-like daily OHLCV data as fallback."""
    rng = np.random.default_rng(42)
    dates = pd.date_range(end=pd.Timestamp.now().normalize(), periods=length, freq="D")

    # Random walk with mean-reverting cycles to ensure RSI hits both extremes
    noise = rng.normal(0.0, 0.02, length)
    cycle = 0.03 * np.sin(np.linspace(0.0, 6 * np.pi, length))
    returns = noise + cycle
    close = 60000.0 * np.cumprod(1 + returns)
    open_ = close * (1 + rng.normal(0, 0.005, length))
    high = np.maximum(open_, close) * (1 + rng.uniform(0, 0.015, length))
    low = np.minimum(open_, close) * (1 - rng.uniform(0, 0.015, length))
    volume = rng.uniform(10000, 50000, length)

    df = pd.DataFrame(
        {
            "date": dates,
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "symbol": "BTC-USDT",
        }
    )
    return cast(pd.DataFrame, df)


class RSIMeanReversionStrategy(Strategy):
    """RSI(14) mean-reversion strategy for BTC-USDT."""

    def __init__(self) -> None:
        """Initialize strategy with warmup period for RSI calculation."""
        super().__init__()
        self.warmup_period = 30

    def on_bar(self, bar: Bar) -> None:
        """Generate buy/sell signals based on RSI levels."""
        symbol = bar.symbol
        close = np.asarray(
            self.get_history(count=30, symbol=symbol, field="close"), dtype=float
        )

        rsi = np.asarray(ta.RSI(close, timeperiod=14, backend="rust"), dtype=float)
        if np.isnan(rsi[-1]):
            return

        pos = self.get_position(symbol)
        current_rsi = rsi[-1]

        # Buy when oversold (RSI < 30) and not in position
        if current_rsi < 30 and pos == 0:
            self.order_target_percent(target_percent=0.95, symbol=symbol)

        # Sell when overbought (RSI > 70) and holding a position
        elif current_rsi > 70 and pos > 0:
            self.close_position(symbol=symbol)


def main() -> None:
    """Run RSI mean-reversion backtest on BTC-USDT."""
    print("=" * 60)
    print("RSI(14) Mean-Reversion Backtest: BTC-USDT (6 months)")
    print("=" * 60)

    df = fetch_btc_data(limit=180)

    result = aq.run_backtest(
        data=df,
        strategy=RSIMeanReversionStrategy,
        symbols="BTC-USDT",
        initial_cash=100000.0,
        commission_rate=0.001,
        lot_size=1,
        show_progress=False,
    )

    print("\n--- Backtest Result ---")
    print(result)

    print("\n--- Key Metrics ---")
    metrics = result.metrics
    metrics_df = result.metrics_df
    print(f"  Total Return:      {metrics.total_return_pct:.2f}%")
    print(f"  Annualized Return: {metrics.annualized_return:.4f}")
    print(f"  Sharpe Ratio:      {metrics.sharpe_ratio:.4f}")
    print(f"  Max Drawdown:      {metrics.max_drawdown_pct:.2f}%")
    # trade_count is not exposed as a named attribute on metrics;
    # access it via the metrics DataFrame instead.
    trade_count = int(metrics_df.at["trade_count", "value"])
    print(f"  Trade Count:       {trade_count}")
    print(f"  Win Rate:          {metrics.win_rate:.2f}%")


if __name__ == "__main__":
    main()
