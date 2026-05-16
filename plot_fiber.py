"""光纤概念板块指数日K可视化"""
import os
os.environ['NO_PROXY'] = '*'
os.environ['no_proxy'] = '*'
import requests
orig_session = requests.Session
class NoProxySession(orig_session):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.trust_env = False
        self.proxies = {}
requests.Session = NoProxySession

import akshare as ak
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import pandas as pd

plt.rcParams['font.sans-serif'] = ['Arial Unicode MS']
plt.rcParams['axes.unicode_minus'] = False

# 获取数据
df = ak.stock_board_concept_index_ths(symbol='光纤概念', start_date='20200101', end_date='20260510')
df['日期'] = pd.to_datetime(df['日期'])
df = df.sort_values('日期').reset_index(drop=True)

fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 8), height_ratios=[3, 1], sharex=True)
fig.suptitle('光纤概念板块指数 (同花顺)', fontsize=14, fontweight='bold')

# 收盘价走势
ax1.plot(df['日期'], df['收盘价'], color='#e74c3c', linewidth=1.2)
ax1.fill_between(df['日期'], df['最低价'], df['最高价'], alpha=0.15, color='#e74c3c')
ax1.set_ylabel('指数点位')
ax1.grid(True, alpha=0.3)
ax1.legend(['收盘价', '日内振幅'], loc='upper left')

# 成交额
ax2.bar(df['日期'], df['成交额'] / 1e8, color='#3498db', alpha=0.6, width=1)
ax2.set_ylabel('成交额 (亿元)')
ax2.set_xlabel('日期')
ax2.grid(True, alpha=0.3)
ax2.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m'))
ax2.xaxis.set_major_locator(mdates.MonthLocator(interval=2))

plt.tight_layout()
plt.savefig('光纤概念_日K.png', dpi=150, bbox_inches='tight')
print(f"图表已保存: 光纤概念_日K.png")
print(f"数据范围: {df['日期'].iloc[0].date()} ~ {df['日期'].iloc[-1].date()}, {len(df)} 个交易日")
print(f"最高: {df['收盘价'].max():.2f}  最低: {df['收盘价'].min():.2f}  最新: {df['收盘价'].iloc[-1]:.2f}")
