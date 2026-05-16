"""Backtest an ETF rescue-fund signal strategy with AKShare data."""

from __future__ import annotations

import argparse
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import akquant as aq
import numpy as np
import pandas as pd
from akquant import Strategy
from plotly import graph_objects as go
from plotly.subplots import make_subplots

ETF_SYMBOLS = ["510050", "510300", "510500", "159915", "512100", "588000"]
ETF_NAMES = {
    "510050": "上证50ETF",
    "510300": "沪深300ETF",
    "510500": "中证500ETF",
    "159915": "创业板ETF",
    "512100": "中证1000ETF",
    "588000": "科创50ETF",
}
DEFAULT_START_DATE = "20160515"
DEFAULT_END_DATE = datetime.today().strftime("%Y%m%d")
DEFAULT_OUTPUT_DIR = Path("examples/output/etf_rescue_signal")
SHARE_FETCH_WORKERS = 12


@dataclass(frozen=True)
class SignalConfig:
    """Configuration for the ETF rescue signal model."""

    lookback: int = 20
    high_threshold: float = 0.70
    medium_threshold: float = 0.50
    min_confirming_etfs: int = 2
    max_positions: int = 3
    target_gross_exposure: float = 0.95
    max_hold_days: int = 15
    stop_loss_pct: float = -0.05
    take_profit_pct: float = 0.08


def disable_env_proxies() -> None:
    """Disable proxy environment variables for public market data requests."""
    os.environ["NO_PROXY"] = "*"
    os.environ["no_proxy"] = "*"
    for key in [
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    ]:
        os.environ.pop(key, None)
    import requests

    original_session = requests.Session

    class NoProxySession(original_session):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self.trust_env = False
            self.proxies = {}

    requests.Session = NoProxySession


def fetch_etf_history(
    symbol: str,
    start_date: str,
    end_date: str,
    adjust: str = "qfq",
) -> pd.DataFrame:
    """Fetch one ETF daily history and normalize it for AKQuant."""
    import akshare as ak

    try:
        df = ak.fund_etf_hist_em(
            symbol=symbol,
            period="daily",
            start_date=start_date,
            end_date=end_date,
            adjust=adjust,
        )
        data_source = "eastmoney"
    except Exception as exc:
        exchange_prefix = "sh" if symbol.startswith(("5", "6")) else "sz"
        print(f"fallback {symbol} to fund_etf_hist_sina: {exc}")
        df = ak.fund_etf_hist_sina(symbol=f"{exchange_prefix}{symbol}")
        data_source = "sina"
    if df.empty:
        raise ValueError(f"No ETF data returned for {symbol}")

    df = df.rename(
        columns={
            "日期": "date",
            "开盘": "open",
            "最高": "high",
            "最低": "low",
            "收盘": "close",
            "成交量": "volume",
            "成交额": "amount",
            "涨跌幅": "pct_change",
            "换手率": "turnover_rate",
        }
    )
    required_columns = ["date", "open", "high", "low", "close", "volume"]
    missing_columns = [col for col in required_columns if col not in df.columns]
    if missing_columns:
        raise ValueError(
            f"ETF data for {symbol} is missing columns: {missing_columns}. "
            f"Available columns: {df.columns.tolist()}"
        )

    optional_columns = ["amount", "pct_change", "turnover_rate"]
    columns = required_columns + [col for col in optional_columns if col in df.columns]
    df = df[columns].copy()
    df["date"] = pd.to_datetime(df["date"])
    for col in [col for col in columns if col != "date"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=required_columns)
    if "turnover_rate" not in df.columns:
        df["turnover_rate"] = np.nan
    if "amount" not in df.columns:
        df["amount"] = np.nan
    if "pct_change" not in df.columns:
        df["pct_change"] = df["close"].pct_change() * 100.0
    if data_source == "sina":
        start = pd.to_datetime(start_date)
        end = pd.to_datetime(end_date)
        df = df[(df["date"] >= start) & (df["date"] <= end)].copy()
    df["symbol"] = symbol
    df["data_source"] = data_source
    return cast(pd.DataFrame, df.sort_values("date").reset_index(drop=True))


def read_exchange_share_cache(cache_file: Path) -> pd.DataFrame:
    """Read cached exchange ETF share history."""
    if not cache_file.exists():
        return pd.DataFrame()
    df = pd.read_csv(cache_file)
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"])
    df["symbol"] = df["symbol"].astype(str).str.zfill(6)
    df["fund_share"] = pd.to_numeric(df["fund_share"], errors="coerce")
    return cast(pd.DataFrame, df.dropna(subset=["date", "symbol", "fund_share"]))


def fetch_sse_share_on_date(
    date_text: str,
    symbols: set[str],
    retries: int = 3,
) -> pd.DataFrame:
    """Fetch Shanghai ETF shares for one trading date."""
    import akshare as ak

    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            df = ak.fund_etf_scale_sse(date=date_text)
            if df.empty:
                return pd.DataFrame()
            df["基金代码"] = df["基金代码"].astype(str).str.zfill(6)
            df = df[df["基金代码"].isin(symbols)].copy()
            if df.empty:
                return df
            df = df.rename(
                columns={
                    "统计日期": "date",
                    "基金代码": "symbol",
                    "基金简称": "fund_name",
                    "基金份额": "fund_share",
                }
            )
            df["date"] = pd.to_datetime(df["date"])
            df["fund_share"] = pd.to_numeric(df["fund_share"], errors="coerce")
            df["share_data_source"] = "sse"
            return cast(
                pd.DataFrame,
                df[["date", "symbol", "fund_name", "fund_share", "share_data_source"]],
            )
        except Exception as exc:
            last_error = exc
            time.sleep(0.5 * (attempt + 1))
    print(f"skip SSE share date {date_text}: {last_error}")
    return pd.DataFrame()


def fetch_sse_etf_shares(
    symbols: list[str],
    trading_dates: pd.DatetimeIndex,
    workers: int = SHARE_FETCH_WORKERS,
) -> pd.DataFrame:
    """Fetch Shanghai ETF shares from SSE daily snapshots."""
    sse_symbols = {symbol for symbol in symbols if symbol.startswith("5")}
    if not sse_symbols:
        return pd.DataFrame()
    date_texts = [
        pd.Timestamp(date).strftime("%Y%m%d")
        for date in sorted(pd.Timestamp(d).normalize() for d in trading_dates)
    ]
    frames: list[pd.DataFrame] = []
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(fetch_sse_share_on_date, date_text, sse_symbols): date_text
            for date_text in date_texts
        }
        for index, future in enumerate(as_completed(futures), start=1):
            frame = future.result()
            if not frame.empty:
                frames.append(frame)
            if index % 100 == 0 or index == len(futures):
                print(f"SSE share dates fetched: {index}/{len(futures)}")
    if not frames:
        return pd.DataFrame()
    return cast(pd.DataFrame, pd.concat(frames, ignore_index=True))


def iter_date_chunks(
    start_date: pd.Timestamp,
    end_date: pd.Timestamp,
    days: int = 180,
) -> list[tuple[str, str]]:
    """Split a date range for exchange endpoints with range limits."""
    chunks: list[tuple[str, str]] = []
    current = start_date.normalize()
    end = end_date.normalize()
    while current <= end:
        chunk_end = min(current + pd.Timedelta(days=days), end)
        chunks.append((current.strftime("%Y%m%d"), chunk_end.strftime("%Y%m%d")))
        current = chunk_end + pd.Timedelta(days=1)
    return chunks


def fetch_szse_etf_shares(
    symbols: list[str],
    start_date: pd.Timestamp,
    end_date: pd.Timestamp,
) -> pd.DataFrame:
    """Fetch Shenzhen ETF shares from SZSE daily scale ranges."""
    import akshare as ak

    szse_symbols = {symbol for symbol in symbols if symbol.startswith("1")}
    if not szse_symbols:
        return pd.DataFrame()
    frames: list[pd.DataFrame] = []
    chunks = iter_date_chunks(start_date, end_date)
    for index, (chunk_start, chunk_end) in enumerate(chunks, start=1):
        try:
            df = ak.fund_scale_daily_szse(
                start_date=chunk_start, end_date=chunk_end, symbol="ETF"
            )
        except Exception as exc:
            print(f"skip SZSE share range {chunk_start}-{chunk_end}: {exc}")
            continue
        if df.empty:
            continue
        df["基金代码"] = df["基金代码"].astype(str).str.zfill(6)
        df = df[df["基金代码"].isin(szse_symbols)].copy()
        if df.empty:
            continue
        df = df.rename(
            columns={
                "日期": "date",
                "基金代码": "symbol",
                "基金简称": "fund_name",
                "基金份额": "fund_share",
            }
        )
        df["date"] = pd.to_datetime(df["date"])
        df["fund_share"] = pd.to_numeric(df["fund_share"], errors="coerce")
        df["share_data_source"] = "szse"
        frames.append(
            df[["date", "symbol", "fund_name", "fund_share", "share_data_source"]]
        )
        print(f"SZSE share ranges fetched: {index}/{len(chunks)}")
    if not frames:
        return pd.DataFrame()
    return cast(pd.DataFrame, pd.concat(frames, ignore_index=True))


def fetch_exchange_etf_shares(
    symbols: list[str],
    trading_dates: pd.DatetimeIndex,
    cache_file: Path,
) -> pd.DataFrame:
    """Fetch or reuse exchange ETF share history."""
    cached = read_exchange_share_cache(cache_file)
    start = pd.Timestamp(trading_dates.min()).normalize()
    end = pd.Timestamp(trading_dates.max()).normalize()
    if not cached.empty:
        cached_symbols = set(cached["symbol"].astype(str))
        cached_start = pd.Timestamp(cached["date"].min()).normalize()
        cached_end = pd.Timestamp(cached["date"].max()).normalize()
        if (
            set(symbols).issubset(cached_symbols)
            and cached_start <= start <= end <= cached_end
        ):
            print(f"use cached exchange ETF shares: {cache_file}")
            return cached[cached["symbol"].isin(symbols)].copy()

    cache_file.parent.mkdir(parents=True, exist_ok=True)
    sse_shares = fetch_sse_etf_shares(symbols, trading_dates)
    szse_shares = fetch_szse_etf_shares(symbols, start, end)
    frames = [frame for frame in [sse_shares, szse_shares] if not frame.empty]
    if not frames:
        return pd.DataFrame()
    shares = pd.concat(frames, ignore_index=True)
    shares = shares.sort_values(["date", "symbol"]).drop_duplicates(["date", "symbol"])
    shares.to_csv(cache_file, index=False)
    print(f"saved exchange ETF shares: {cache_file}")
    return cast(pd.DataFrame, shares)


def attach_exchange_shares(
    etf_data: pd.DataFrame,
    share_data: pd.DataFrame,
) -> pd.DataFrame:
    """Attach exchange ETF shares to daily market data."""
    if share_data.empty:
        etf_data = etf_data.copy()
        etf_data["fund_share"] = np.nan
        etf_data["share_data_source"] = pd.NA
        return etf_data
    share_columns = ["date", "symbol", "fund_share", "share_data_source"]
    merged = etf_data.merge(
        share_data[share_columns], on=["date", "symbol"], how="left"
    )
    return cast(pd.DataFrame, merged)


def fetch_market_index(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch CSI 300 index history from AKShare."""
    import akshare as ak

    df = ak.stock_zh_index_daily(symbol="sh000300")
    df = df.rename(columns={"date": "date", "close": "market_close"})
    df["date"] = pd.to_datetime(df["date"])
    start = pd.to_datetime(start_date)
    end = pd.to_datetime(end_date)
    df = df[(df["date"] >= start) & (df["date"] <= end)].copy()
    if df.empty:
        raise ValueError("No CSI 300 index data returned")
    df["market_return"] = df["market_close"].pct_change()
    df["market_return_5d"] = df["market_close"] / df["market_close"].shift(5) - 1.0
    columns = ["date", "market_close", "market_return", "market_return_5d"]
    return cast(pd.DataFrame, df[columns])


def build_etf_universe_dataframe(
    symbols: list[str],
    start_date: str,
    end_date: str,
) -> pd.DataFrame:
    """Fetch all ETFs and concatenate them into one AKQuant dataframe."""
    frames: list[pd.DataFrame] = []
    errors: dict[str, str] = {}
    for symbol in symbols:
        try:
            frames.append(
                fetch_etf_history(symbol, start_date=start_date, end_date=end_date)
            )
        except Exception as exc:
            errors[symbol] = str(exc)
            print(f"skip {symbol}: {exc}")
    if not frames:
        raise RuntimeError(f"No ETF data was loaded. errors={errors}")
    combined = pd.concat(frames, ignore_index=True)
    combined = combined.sort_values(["date", "symbol"]).reset_index(drop=True)
    return cast(pd.DataFrame, combined)


def score_volume_ratio(volume_ratio: pd.Series) -> pd.Series:
    """Convert volume expansion ratio to a 0-1 score."""
    return pd.Series(
        np.select(
            [volume_ratio >= 2.0, volume_ratio >= 1.5, volume_ratio >= 1.2],
            [1.0, 0.7, 0.4],
            default=0.0,
        ),
        index=volume_ratio.index,
    )


def score_share_expansion(share_ratio: pd.Series) -> pd.Series:
    """Convert inferred ETF share expansion to a 0-1 score."""
    scored = pd.Series(
        np.select(
            [share_ratio >= 1.10, share_ratio >= 1.05, share_ratio >= 1.02],
            [1.0, 0.7, 0.4],
            default=0.0,
        ),
        index=share_ratio.index,
    )
    scored[share_ratio.isna()] = np.nan
    return scored


def build_signal_table(
    etf_data: pd.DataFrame,
    market_data: pd.DataFrame,
    config: SignalConfig,
) -> pd.DataFrame:
    """Build per-ETF rescue signal scores."""
    df = etf_data.merge(market_data, on="date", how="left")
    df = df.sort_values(["symbol", "date"]).reset_index(drop=True)
    grouped = df.groupby("symbol", group_keys=False)
    df["etf_return"] = grouped["close"].pct_change()
    df["volume_ma"] = grouped["volume"].transform(
        lambda s: s.rolling(config.lookback).mean().shift(1)
    )
    turnover = df["turnover_rate"].replace(0.0, np.nan)
    turnover_share_proxy = df["volume"] / (turnover / 100.0)
    if "fund_share" not in df.columns:
        df["fund_share"] = np.nan
    if "share_data_source" not in df.columns:
        df["share_data_source"] = pd.NA
    exchange_share_proxy = df["fund_share"].replace(0.0, np.nan)
    df["share_proxy"] = exchange_share_proxy.combine_first(turnover_share_proxy)
    df["share_factor_source"] = pd.NA
    df.loc[exchange_share_proxy.notna(), "share_factor_source"] = df.loc[
        exchange_share_proxy.notna(), "share_data_source"
    ].fillna("exchange")
    df.loc[
        exchange_share_proxy.isna() & turnover_share_proxy.notna(),
        "share_factor_source",
    ] = "turnover_proxy"
    df["share_proxy_ma"] = grouped["share_proxy"].transform(
        lambda s: s.rolling(config.lookback).mean().shift(1)
    )
    df["volume_ratio"] = df["volume"] / df["volume_ma"]
    df["share_ratio"] = df["share_proxy"] / df["share_proxy_ma"]
    df["volume_score"] = score_volume_ratio(df["volume_ratio"])
    df["share_score"] = score_share_expansion(df["share_ratio"])
    intraday_strength = (df["close"] / df["open"] - 1.0).fillna(0.0)
    close_near_high = ((df["close"] - df["low"]) / (df["high"] - df["low"])).replace(
        [np.inf, -np.inf], np.nan
    )
    direction_score = pd.Series(0.0, index=df.index)
    direction_score += np.where(
        (df["market_return"] < -0.005)
        & (df["etf_return"] > df["market_return"] + 0.005),
        0.45,
        0.0,
    )
    direction_score += np.where(
        (df["market_return"] < 0.0) & (df["etf_return"] > 0.0), 0.25, 0.0
    )
    direction_score += np.where(df["market_return_5d"] < -0.03, 0.20, 0.0)
    direction_score += np.where(
        (intraday_strength > 0.01) & (close_near_high > 0.75), 0.10, 0.0
    )
    df["direction_score"] = direction_score.clip(0.0, 1.0)
    has_share_score = df["share_score"].notna()
    weighted_score = (
        df["volume_score"] * 0.50
        + df["direction_score"] * 0.20
        + df["share_score"].fillna(0.0) * 0.30
    )
    fallback_score = (df["volume_score"] * 0.50 + df["direction_score"] * 0.20) / 0.70
    df["rescue_score"] = weighted_score.where(has_share_score, fallback_score)
    df["share_factor_available"] = has_share_score
    df["signal_level"] = np.select(
        [
            df["rescue_score"] >= config.high_threshold,
            df["rescue_score"] >= config.medium_threshold,
            df["rescue_score"] >= 0.30,
        ],
        ["high", "medium", "low"],
        default="none",
    )
    return cast(pd.DataFrame, df)


def build_execution_targets(
    signals: pd.DataFrame,
    trading_dates: pd.DatetimeIndex,
    config: SignalConfig,
) -> dict[pd.Timestamp, dict[str, float]]:
    """Convert same-day signals into next-trading-day target weights."""
    targets: dict[pd.Timestamp, dict[str, float]] = {}
    normalized_dates = pd.DatetimeIndex(
        sorted(pd.Timestamp(d).normalize() for d in trading_dates)
    )
    for signal_date, group in signals.groupby("date"):
        confirmed = group[group["rescue_score"] >= config.high_threshold].sort_values(
            "rescue_score", ascending=False
        )
        if len(confirmed) < config.min_confirming_etfs:
            continue
        selected = confirmed.head(config.max_positions)
        signal_day = pd.Timestamp(signal_date).normalize()
        next_index = normalized_dates.searchsorted(signal_day) + 1
        if next_index >= len(normalized_dates):
            continue
        execution_date = normalized_dates[next_index]
        each_weight = config.target_gross_exposure / float(len(selected))
        targets[pd.Timestamp(execution_date)] = {
            str(symbol): each_weight for symbol in selected["symbol"].tolist()
        }
    return targets


class ETFRescueSignalStrategy(Strategy):
    """Trade broad-market ETFs after confirmed rescue-fund signals."""

    def __init__(
        self,
        symbols: list[str],
        targets_by_date: dict[pd.Timestamp, dict[str, float]],
        config: SignalConfig,
        **kwargs: Any,
    ) -> None:
        """Initialize strategy universe, target schedule, and risk settings."""
        _ = kwargs
        super().__init__()
        self.symbols = symbols
        self.targets_by_date = targets_by_date
        self.config = config
        self.warmup_period = config.lookback + 2
        self.hold_days = 0
        self.entry_prices: dict[str, float] = {}

    def on_start(self) -> None:
        """Subscribe all ETF symbols."""
        for symbol in self.symbols:
            self.subscribe(symbol)

    def _latest_close(self, symbol: str) -> float | None:
        values = self.get_history(count=1, symbol=symbol, field="close")
        if len(values) == 0:
            return None
        close = float(values[-1])
        if close <= 0.0 or np.isnan(close):
            return None
        return close

    def _should_exit(self) -> bool:
        positions = {
            symbol: qty for symbol, qty in self.get_positions().items() if qty != 0.0
        }
        if not positions:
            self.hold_days = 0
            self.entry_prices.clear()
            return False
        self.hold_days += 1
        if self.hold_days >= self.config.max_hold_days:
            return True
        returns: list[float] = []
        for symbol in positions:
            close = self._latest_close(symbol)
            if close is None:
                continue
            self.entry_prices.setdefault(symbol, close)
            returns.append(close / self.entry_prices[symbol] - 1.0)
        if not returns:
            return False
        return (
            min(returns) <= self.config.stop_loss_pct
            or max(returns) >= self.config.take_profit_pct
        )

    def on_daily_rebalance(self, trading_date: Any, timestamp: int) -> None:
        """Rebalance on next-trading-day rescue targets or risk exits."""
        _ = timestamp
        date = pd.Timestamp(trading_date).normalize()
        target = self.targets_by_date.get(date)
        if target:
            self.order_target_weights(
                target_weights=target,
                liquidate_unmentioned=True,
                rebalance_tolerance=0.01,
            )
            self.hold_days = 0
            self.entry_prices = {
                symbol: close
                for symbol in target
                if (close := self._latest_close(symbol)) is not None
            }
            return
        if self._should_exit():
            self.order_target_weights(target_weights={}, liquidate_unmentioned=True)
            self.hold_days = 0
            self.entry_prices.clear()


def make_benchmark_returns(etf_data: pd.DataFrame, symbol: str = "510300") -> pd.Series:
    """Build buy-and-hold benchmark returns from one ETF."""
    benchmark = etf_data[etf_data["symbol"] == symbol].sort_values("date")
    returns = benchmark.set_index("date")["close"].pct_change().fillna(0.0)
    returns.name = f"{symbol}_buy_hold"
    return cast(pd.Series, returns)


def extract_metric(metrics: pd.DataFrame, name: str) -> float:
    """Read a numeric metric from AKQuant metrics dataframe."""
    if name not in metrics.index:
        return float("nan")
    row = metrics.loc[name]
    if isinstance(row, pd.Series):
        value = row.get("value", row.get("Value", row.iloc[0]))
    else:
        value = row
    return float(value)


def plot_nav_comparison(
    result: aq.BacktestResult,
    benchmark_returns: pd.Series,
    output_file: Path,
) -> None:
    """Write an interactive net-value and drawdown comparison chart."""
    equity = result.equity_curve.resample("D").last().ffill().dropna()
    strategy_nav = equity / float(equity.iloc[0])
    benchmark_nav = (1.0 + benchmark_returns).cumprod()
    benchmark_nav = benchmark_nav.reindex(
        strategy_nav.index.tz_localize(None), method="ffill"
    )
    benchmark_nav = benchmark_nav / float(benchmark_nav.dropna().iloc[0])
    strategy_drawdown = strategy_nav / strategy_nav.cummax() - 1.0
    benchmark_drawdown = benchmark_nav / benchmark_nav.cummax() - 1.0
    aligned = pd.DataFrame(
        {"strategy": strategy_nav.values, "benchmark": benchmark_nav.values},
        index=strategy_nav.index,
    ).dropna()
    yearly_returns = aligned.resample("YE").last().pct_change().dropna()
    yearly_returns.index = yearly_returns.index.year

    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=False,
        vertical_spacing=0.10,
        subplot_titles=("净值曲线", "回撤", "年度收益"),
    )
    fig.add_trace(
        go.Scatter(x=strategy_nav.index, y=strategy_nav, name="策略净值", mode="lines"),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=benchmark_nav.index,
            y=benchmark_nav,
            name="510300买入持有",
            mode="lines",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=strategy_drawdown.index,
            y=strategy_drawdown,
            name="策略回撤",
            mode="lines",
        ),
        row=2,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=benchmark_drawdown.index,
            y=benchmark_drawdown,
            name="基准回撤",
            mode="lines",
        ),
        row=2,
        col=1,
    )
    fig.add_trace(
        go.Bar(
            x=yearly_returns.index,
            y=yearly_returns["strategy"],
            name="策略年度收益",
        ),
        row=3,
        col=1,
    )
    fig.add_trace(
        go.Bar(
            x=yearly_returns.index,
            y=yearly_returns["benchmark"],
            name="基准年度收益",
        ),
        row=3,
        col=1,
    )
    fig.update_layout(
        title="ETF护盘信号策略：净值、回撤与年度收益",
        template="plotly_white",
        height=900,
        hovermode="x unified",
    )
    fig.update_yaxes(tickformat=".2%", row=2, col=1)
    fig.update_yaxes(tickformat=".2%", row=3, col=1)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    fig.write_html(str(output_file), include_plotlyjs="cdn")


def save_outputs(
    result: aq.BacktestResult,
    signals: pd.DataFrame,
    benchmark_returns: pd.Series,
    targets: dict[pd.Timestamp, dict[str, float]],
    output_dir: Path,
) -> dict[str, Any]:
    """Persist backtest outputs and return summary metrics."""
    output_dir.mkdir(parents=True, exist_ok=True)
    metrics = result.metrics_df
    equity = result.equity_curve.sort_index()
    equity.to_frame("equity").to_csv(output_dir / "etf_rescue_equity.csv")
    signals.to_csv(output_dir / "etf_rescue_signals.csv", index=False)
    if not result.trades_df.empty:
        result.trades_df.to_csv(output_dir / "etf_rescue_trades.csv", index=False)
    benchmark_nav = (1.0 + benchmark_returns).cumprod()
    strategy_total_return = extract_metric(metrics, "total_return_pct") / 100.0
    benchmark_total_return = float(benchmark_nav.iloc[-1] / benchmark_nav.iloc[0] - 1.0)
    share_factor_rows = int(signals["share_factor_available"].sum())
    share_data_sources = (
        signals["share_factor_source"].dropna().astype(str).sort_values().unique()
    )
    summary = {
        "start": str(equity.index.min()),
        "end": str(equity.index.max()),
        "final_equity": float(equity.iloc[-1]),
        "strategy_total_return": strategy_total_return,
        "benchmark_total_return": benchmark_total_return,
        "excess_return": strategy_total_return - benchmark_total_return,
        "annualized_return": extract_metric(metrics, "annualized_return"),
        "sharpe_ratio": extract_metric(metrics, "sharpe_ratio"),
        "max_drawdown_pct": extract_metric(metrics, "max_drawdown_pct") / 100.0,
        "trade_count": extract_metric(metrics, "trade_count"),
        "high_signal_rows": int((signals["signal_level"] == "high").sum()),
        "confirmed_signal_days": len(targets),
        "share_factor_rows": share_factor_rows,
        "share_factor_coverage": share_factor_rows / float(len(signals)),
        "exchange_share_rows": int(signals["fund_share"].notna().sum()),
        "share_data_sources": share_data_sources.tolist(),
        "output_dir": str(output_dir),
    }
    pd.DataFrame([summary]).to_csv(output_dir / "etf_rescue_summary.csv", index=False)
    (output_dir / "etf_rescue_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    plot_nav_comparison(result, benchmark_returns, output_dir / "etf_rescue_nav.html")
    result.report(
        title="ETF护盘信号策略回测报告",
        filename=str(output_dir / "etf_rescue_akquant_report.html"),
        show=False,
        benchmark=benchmark_returns,
        curve_freq="D",
    )
    return summary


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-date", default=DEFAULT_START_DATE)
    parser.add_argument("--end-date", default=DEFAULT_END_DATE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--initial-cash", type=float, default=1_000_000.0)
    parser.add_argument("--symbols", nargs="*", default=ETF_SYMBOLS)
    return parser.parse_args()


def main() -> None:
    """Run the 10-year ETF rescue signal backtest."""
    args = parse_args()
    disable_env_proxies()
    config = SignalConfig()
    etf_data = build_etf_universe_dataframe(
        args.symbols, args.start_date, args.end_date
    )
    trading_dates = pd.DatetimeIndex(etf_data["date"].drop_duplicates().sort_values())
    loaded_symbols = sorted(etf_data["symbol"].unique().tolist())
    share_data = fetch_exchange_etf_shares(
        loaded_symbols,
        trading_dates,
        args.output_dir / "etf_exchange_shares.csv",
    )
    etf_data = attach_exchange_shares(etf_data, share_data)
    market_data = fetch_market_index(args.start_date, args.end_date)
    signals = build_signal_table(etf_data, market_data, config)
    targets = build_execution_targets(signals, trading_dates, config)
    strategy = ETFRescueSignalStrategy(
        symbols=loaded_symbols,
        targets_by_date=targets,
        config=config,
    )
    result = aq.run_backtest(
        data=etf_data[["date", "symbol", "open", "high", "low", "close", "volume"]],
        strategy=strategy,
        symbols=loaded_symbols,
        initial_cash=args.initial_cash,
        commission_rate=0.0001,
        stamp_tax_rate=0.0,
        transfer_fee_rate=0.0,
        min_commission=0.0,
        slippage={"type": "percent", "value": 0.0002},
        fill_policy={
            "price_basis": "close",
            "bar_offset": 0,
            "temporal": "same_cycle",
        },
        timezone="Asia/Shanghai",
        warmup_period=config.lookback + 2,
        show_progress=False,
    )
    benchmark_returns = make_benchmark_returns(etf_data, symbol="510300")
    summary = save_outputs(result, signals, benchmark_returns, targets, args.output_dir)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"loaded_symbols={','.join(loaded_symbols)}")
    print("signal_days", len(targets))
    print("outputs", args.output_dir)


if __name__ == "__main__":
    main()
