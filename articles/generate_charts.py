"""
生成 ETF 护盘信号文章配图
输出到 articles/images/ 目录
"""

import os
import sys

import matplotlib
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd

matplotlib.use("Agg")
# 中文字体
plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti TC", "SimHei", "Arial Unicode MS"]
plt.rcParams["axes.unicode_minus"] = False

OUT_DIR = os.path.join(os.path.dirname(__file__), "images")
DATA_DIR = os.path.join(
    os.path.dirname(__file__), "..", "examples", "output", "etf_rescue_signal"
)

COLORS = {
    "strategy": "#d32f2f",
    "benchmark": "#1976d2",
    "old_strategy": "#ff9800",
    "positive": "#27ae60",
    "negative": "#c0392b",
    "neutral": "#95a5a6",
    "accent": "#8e44ad",
    "bg": "#fafafa",
    "grid": "#e0e0e0",
}


def load_data():
    signals = pd.read_csv(os.path.join(DATA_DIR, "etf_rescue_signals.csv"))
    signals["symbol"] = signals["symbol"].astype(str).str.strip()
    signals["date_dt"] = pd.to_datetime(signals["date"])
    trades = pd.read_csv(os.path.join(DATA_DIR, "etf_rescue_trades.csv"))
    trades["entry_dt"] = pd.to_datetime(trades["entry_time"])
    trades["exit_dt"] = pd.to_datetime(trades["exit_time"])

    # Equity CSV: columns are 'timestamp' and 'equity'
    nav = pd.read_csv(os.path.join(DATA_DIR, "etf_rescue_equity.csv"))
    nav["date"] = pd.to_datetime(nav["timestamp"]).dt.tz_localize(None).dt.normalize()

    # Build benchmark from 510300 close prices (date col is tz-naive string)
    bench_src = signals[signals["symbol"] == "510300"][["date", "close"]].drop_duplicates("date")
    bench_src["date"] = pd.to_datetime(bench_src["date"])
    bench_src = bench_src.sort_values("date").set_index("date")
    bench_start = bench_src["close"].iloc[0]
    bench_series = bench_src["close"] / bench_start * 1_000_000
    nav = nav.set_index("date").join(bench_series.rename("benchmark"), how="left").reset_index()
    nav["benchmark"] = nav["benchmark"].ffill().bfill()

    return signals, trades, nav


def fig_equity_curve(nav):
    """图1: 策略净值 vs 基准"""
    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(14, 7), height_ratios=[3, 1], sharex=True
    )
    fig.patch.set_facecolor("white")

    # Normalize to 1.0
    strat = nav["equity"] / nav["equity"].iloc[0]
    bench = nav["benchmark"] / nav["benchmark"].iloc[0]

    ax1.plot(nav["date"], strat, color=COLORS["strategy"], linewidth=1.5, label="护盘信号策略")
    ax1.plot(nav["date"], bench, color=COLORS["benchmark"], linewidth=1.5, label="沪深300买入持有", alpha=0.8)
    ax1.fill_between(nav["date"], strat, bench, where=strat >= bench, color=COLORS["positive"], alpha=0.1)
    ax1.fill_between(nav["date"], strat, bench, where=strat < bench, color=COLORS["negative"], alpha=0.1)
    ax1.set_ylabel("净值（归一化）", fontsize=12)
    ax1.legend(fontsize=11, loc="upper left")
    ax1.set_title("ETF 护盘信号策略 vs 沪深300买入持有（2016-2026）", fontsize=14, fontweight="bold")
    ax1.grid(True, alpha=0.3)
    ax1.yaxis.set_major_formatter(mticker.FormatStrFormatter("%.2f"))

    # Drawdown
    peak = nav["equity"].cummax()
    dd = (nav["equity"] - peak) / peak * 100
    ax2.fill_between(nav["date"], dd, 0, color=COLORS["negative"], alpha=0.4)
    ax2.set_ylabel("回撤 %", fontsize=12)
    ax2.set_xlabel("")
    ax2.grid(True, alpha=0.3)
    ax2.xaxis.set_major_locator(mdates.YearLocator())
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))

    plt.tight_layout()
    fig.savefig(os.path.join(OUT_DIR, "01_equity_curve.png"), dpi=200, bbox_inches="tight")
    plt.close(fig)
    print("  ✓ 01_equity_curve.png")


def fig_share_expansion_timeline(signals):
    """图2: ETF份额扩张比时序图（带事件标注）"""
    fig, ax = plt.subplots(figsize=(14, 5))
    fig.patch.set_facecolor("white")

    # Average share_ratio across all ETFs per day
    daily = signals.groupby("date_dt")["share_ratio"].mean().dropna()
    ax.plot(daily.index, daily.values, color=COLORS["accent"], linewidth=0.8, alpha=0.7)

    # Rolling 20-day mean
    rolling = daily.rolling(20).mean()
    ax.plot(rolling.index, rolling.values, color=COLORS["strategy"], linewidth=2, label="20日滚动均值")

    ax.axhline(y=1.0, color=COLORS["neutral"], linestyle="--", alpha=0.5)

    # Event annotations
    events = [
        ("2018-02-06", "2018年2月\n全球闪崩", 1.15),
        ("2018-10-18", "2018年10月\n贸易战恐慌", 1.12),
        ("2020-03-23", "2020年3月\n新冠冲击", 1.05),
        ("2022-04-27", "2022年4月\n上海封城", 1.08),
        ("2024-09-26", "2024年9月\n924行情", 1.18),
    ]
    for date_str, label, y_pos in events:
        date = pd.Timestamp(date_str)
        if date in daily.index or True:
            ax.annotate(
                label,
                xy=(date, daily.get(date, 1.0)),
                xytext=(date, y_pos),
                fontsize=8,
                ha="center",
                arrowprops=dict(arrowstyle="->", color="gray", lw=0.8),
                bbox=dict(boxstyle="round,pad=0.3", facecolor="lightyellow", edgecolor="gray", alpha=0.8),
            )

    ax.set_ylabel("份额扩张比（当日/20日均值）", fontsize=12)
    ax.set_title("6只宽基 ETF 平均份额扩张比 时序图", fontsize=14, fontweight="bold")
    ax.legend(fontsize=10)
    ax.grid(True, alpha=0.3)
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.set_ylim(0.85, 1.25)

    plt.tight_layout()
    fig.savefig(os.path.join(OUT_DIR, "02_share_expansion_timeline.png"), dpi=200, bbox_inches="tight")
    plt.close(fig)
    print("  ✓ 02_share_expansion_timeline.png")


def fig_signal_scatter(signals):
    """图3: 信号日分布散点图"""
    fig, ax = plt.subplots(figsize=(14, 5))
    fig.patch.set_facecolor("white")

    # One point per day (max rescue_score across ETFs)
    daily_score = signals.groupby("date_dt").agg(
        max_score=("rescue_score", "max"),
        has_share=("share_factor_available", "any"),
    )

    # Non-signal days (faint)
    non_sig = daily_score[daily_score["max_score"] < 0.6]
    ax.scatter(non_sig.index, non_sig["max_score"], s=2, color=COLORS["neutral"], alpha=0.2)

    # Signal days without share expansion
    sig_no_share = daily_score[(daily_score["max_score"] >= 0.6) & (~daily_score["has_share"])]
    ax.scatter(sig_no_share.index, sig_no_share["max_score"], s=15, color=COLORS["old_strategy"], alpha=0.6, label="信号日（无份额因子）")

    # Signal days with share expansion
    sig_share = daily_score[(daily_score["max_score"] >= 0.6) & (daily_score["has_share"])]
    ax.scatter(sig_share.index, sig_share["max_score"], s=20, color=COLORS["strategy"], alpha=0.7, label="信号日（有份额因子）", zorder=5)

    ax.axhline(y=0.6, color=COLORS["neutral"], linestyle="--", alpha=0.5, label="信号阈值 0.6")
    ax.axhline(y=0.8, color=COLORS["negative"], linestyle="--", alpha=0.3, label="高信号阈值 0.8")

    ax.set_ylabel("最高信号得分", fontsize=12)
    ax.set_title("每日最高护盘信号得分分布", fontsize=14, fontweight="bold")
    ax.legend(fontsize=9, loc="upper left")
    ax.grid(True, alpha=0.3)
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))

    plt.tight_layout()
    fig.savefig(os.path.join(OUT_DIR, "03_signal_scatter.png"), dpi=200, bbox_inches="tight")
    plt.close(fig)
    print("  ✓ 03_signal_scatter.png")


def fig_profit_concentration(trades):
    """图4: 利润集中度（前N笔交易贡献）"""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5))
    fig.patch.set_facecolor("white")

    # Left: waterfall top-10 vs rest
    sorted_trades = trades.sort_values("pnl", ascending=False).reset_index(drop=True)
    top10 = sorted_trades.head(10)
    rest = sorted_trades.tail(len(sorted_trades) - 10)

    categories = [f"Top {i+1}" for i in range(10)] + ["其余72笔"]
    values = list(top10["pnl"]) + [rest["pnl"].sum()]
    colors = [COLORS["positive"] if v > 0 else COLORS["negative"] for v in values]
    colors[-1] = COLORS["negative"]  # rest is negative

    ax1.barh(range(len(categories)), [v / 10000 for v in values], color=colors, height=0.7)
    ax1.set_yticks(range(len(categories)))
    ax1.set_yticklabels(categories, fontsize=9)
    ax1.set_xlabel("盈亏（万元）", fontsize=11)
    ax1.set_title("利润集中度：前10笔 vs 其余", fontsize=13, fontweight="bold")
    ax1.invert_yaxis()
    ax1.grid(True, axis="x", alpha=0.3)
    ax1.axvline(x=0, color="black", linewidth=0.5)

    # Right: cumulative PnL contribution curve
    sorted_pnl = trades.sort_values("pnl", ascending=False)["pnl"].values
    cum_pnl = np.cumsum(sorted_pnl)
    total = cum_pnl[-1]
    pct = cum_pnl / total * 100

    ax2.plot(range(1, len(pct) + 1), pct, color=COLORS["strategy"], linewidth=2)
    ax2.axhline(y=100, color=COLORS["neutral"], linestyle="--", alpha=0.5)
    ax2.axvline(x=10, color=COLORS["accent"], linestyle="--", alpha=0.5)
    ax2.annotate(
        f"前10笔 = {pct[9]:.1f}%",
        xy=(10, pct[9]),
        xytext=(25, pct[9] - 15),
        fontsize=10,
        arrowprops=dict(arrowstyle="->", color="gray"),
    )
    ax2.set_xlabel("交易排名（按盈亏降序）", fontsize=11)
    ax2.set_ylabel("累计利润贡献 %", fontsize=11)
    ax2.set_title("累计利润贡献曲线", fontsize=13, fontweight="bold")
    ax2.grid(True, alpha=0.3)

    plt.tight_layout()
    fig.savefig(os.path.join(OUT_DIR, "04_profit_concentration.png"), dpi=200, bbox_inches="tight")
    plt.close(fig)
    print("  ✓ 04_profit_concentration.png")


def fig_etf_share_bar(signals):
    """图5: 6只ETF平均份额扩张比条形图"""
    fig, ax = plt.subplots(figsize=(10, 5))
    fig.patch.set_facecolor("white")

    avg_sr = (
        signals[signals["share_ratio"].notna()]
        .groupby("symbol")["share_ratio"]
        .mean()
        .sort_values(ascending=True)
    )

    etf_names = {
        "510050": "上证50\n510050",
        "510300": "沪深300\n510300",
        "510500": "中证500\n510500",
        "159915": "创业板\n159915",
        "512100": "中证1000\n512100",
        "588000": "科创50\n588000",
    }

    labels = [etf_names.get(s, s) for s in avg_sr.index]
    values = (avg_sr.values - 1) * 100  # Convert to percentage excess

    colors = [COLORS["strategy"] if v > 1.0 else COLORS["benchmark"] for v in values]
    bars = ax.barh(labels, values, color=colors, height=0.6)

    for bar, v in zip(bars, values):
        ax.text(
            bar.get_width() + 0.02, bar.get_y() + bar.get_height() / 2,
            f"+{v:.2f}%", va="center", fontsize=10
        )

    ax.set_xlabel("平均日份额扩张比 - 1（%）", fontsize=11)
    ax.set_title("各 ETF 平均日份额扩张幅度（2016-2026）", fontsize=14, fontweight="bold")
    ax.grid(True, axis="x", alpha=0.3)
    ax.axvline(x=0, color="black", linewidth=0.5)

    plt.tight_layout()
    fig.savefig(os.path.join(OUT_DIR, "05_etf_share_bar.png"), dpi=200, bbox_inches="tight")
    plt.close(fig)
    print("  ✓ 05_etf_share_bar.png")


def fig_yearly_returns(trades):
    """图6: 年度收益柱状图"""
    fig, ax = plt.subplots(figsize=(12, 5))
    fig.patch.set_facecolor("white")

    trades["year"] = trades["entry_dt"].dt.year
    yearly = trades.groupby("year")["pnl"].sum() / 10000  # 万元

    colors = [COLORS["positive"] if v > 0 else COLORS["negative"] for v in yearly.values]
    bars = ax.bar(yearly.index.astype(str), yearly.values, color=colors, width=0.6)

    for bar, v in zip(bars, yearly.values):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + (0.3 if v > 0 else -1.5),
            f"{v:.1f}万",
            ha="center",
            fontsize=9,
        )

    ax.set_ylabel("总盈亏（万元）", fontsize=11)
    ax.set_title("策略各年度盈亏", fontsize=14, fontweight="bold")
    ax.grid(True, axis="y", alpha=0.3)
    ax.axhline(y=0, color="black", linewidth=0.5)

    plt.tight_layout()
    fig.savefig(os.path.join(OUT_DIR, "06_yearly_returns.png"), dpi=200, bbox_inches="tight")
    plt.close(fig)
    print("  ✓ 06_yearly_returns.png")


def fig_2024_rescue_detail(signals, trades):
    """图7: 2024年9-10月护盘行情详细图"""
    fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(14, 10), sharex=True)
    fig.patch.set_facecolor("white")

    # Filter to 2024-08 to 2024-11
    mask = (signals["date_dt"] >= "2024-08-01") & (signals["date_dt"] <= "2024-11-01")
    period = signals[mask]

    # 510300 price
    etf300 = period[period["symbol"] == "510300"].set_index("date_dt")
    ax1.plot(etf300.index, etf300["close"], color=COLORS["benchmark"], linewidth=1.5)
    ax1.set_ylabel("510300 收盘价", fontsize=11)
    ax1.set_title("2024年 924 行情复盘", fontsize=14, fontweight="bold")
    ax1.grid(True, alpha=0.3)

    # Mark trade entries
    t24 = trades[
        (trades["entry_dt"] >= "2024-08-01") & (trades["entry_dt"] <= "2024-11-01")
    ]
    for _, t in t24[t24["symbol"] == "510300"].iterrows():
        ax1.axvline(x=t["entry_dt"], color=COLORS["positive"], alpha=0.3, linestyle="--")

    # Share ratio (all ETFs averaged)
    daily_share = period.groupby("date_dt")["share_ratio"].mean()
    ax2.bar(daily_share.index, (daily_share.values - 1) * 100, color=COLORS["accent"], alpha=0.7, width=1)
    ax2.axhline(y=0, color="black", linewidth=0.5)
    ax2.set_ylabel("份额扩张 %", fontsize=11)
    ax2.grid(True, alpha=0.3)

    # Rescue score (max across ETFs)
    daily_score = period.groupby("date_dt")["rescue_score"].max()
    colors_score = [COLORS["strategy"] if s >= 0.6 else COLORS["neutral"] for s in daily_score.values]
    ax3.bar(daily_score.index, daily_score.values, color=colors_score, alpha=0.7, width=1)
    ax3.axhline(y=0.6, color=COLORS["negative"], linestyle="--", alpha=0.5, label="信号阈值")
    ax3.set_ylabel("信号得分", fontsize=11)
    ax3.legend(fontsize=9)
    ax3.grid(True, alpha=0.3)
    ax3.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))

    plt.tight_layout()
    fig.savefig(os.path.join(OUT_DIR, "07_2024_rescue_detail.png"), dpi=200, bbox_inches="tight")
    plt.close(fig)
    print("  ✓ 07_2024_rescue_detail.png")


def fig_comparison_table():
    """图8: 新旧策略对比表（作为图片）"""
    fig, ax = plt.subplots(figsize=(10, 4))
    fig.patch.set_facecolor("white")
    ax.axis("off")

    table_data = [
        ["指标", "无份额因子", "有份额因子", "变化"],
        ["期末权益", "197.2万", "147.6万", "↓ 25%"],
        ["总收益", "97.22%", "47.56%", "↓ 49.7pp"],
        ["年化收益", "7.03%", "3.97%", "↓ 3.1pp"],
        ["Sharpe", "0.59", "0.46", "↓ 22%"],
        ["最大回撤", "23.94%", "19.16%", "改善 4.8pp"],
        ["交易次数", "203", "82", "↓ 60%"],
        ["确认信号日", "122", "51", "↓ 58%"],
        ["份额因子覆盖率", "0%", "98.88%", "—"],
    ]

    colors_cell = []
    for i, row in enumerate(table_data):
        if i == 0:
            colors_cell.append(["#2c3e50"] * 4)
        else:
            colors_cell.append(["white", "#fff3e0", "#e3f2fd", "white"])

    table = ax.table(
        cellText=table_data,
        cellLoc="center",
        loc="center",
        cellColours=colors_cell,
    )
    table.auto_set_font_size(False)
    table.set_fontsize(11)
    table.scale(1, 1.8)

    # Header style
    for j in range(4):
        table[0, j].set_text_props(color="white", fontweight="bold")
        table[0, j].set_facecolor("#2c3e50")

    ax.set_title("新旧策略核心指标对比", fontsize=14, fontweight="bold", pad=20)

    plt.tight_layout()
    fig.savefig(os.path.join(OUT_DIR, "08_comparison_table.png"), dpi=200, bbox_inches="tight")
    plt.close(fig)
    print("  ✓ 08_comparison_table.png")


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    print("加载数据...")
    signals, trades, nav = load_data()

    print("生成配图:")
    fig_equity_curve(nav)
    fig_share_expansion_timeline(signals)
    fig_signal_scatter(signals)
    fig_profit_concentration(trades)
    fig_etf_share_bar(signals)
    fig_yearly_returns(trades)
    fig_2024_rescue_detail(signals, trades)
    fig_comparison_table()

    print(f"\n✅ 全部配图已保存到 {OUT_DIR}/")
    print("文件列表:")
    for f in sorted(os.listdir(OUT_DIR)):
        if f.endswith(".png"):
            size = os.path.getsize(os.path.join(OUT_DIR, f)) / 1024
            print(f"  {f} ({size:.0f} KB)")


if __name__ == "__main__":
    main()
