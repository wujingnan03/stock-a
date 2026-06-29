"""Tushare 关键接口实测（仅调研用）。

token 从 config/secrets.yaml 的 data.tushare_token 读取（该文件已 gitignore，不入库）。
运行：
    python scripts/probe_tushare.py
"""
import time
import sys
from pathlib import Path

import tushare as ts
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config_loader import load_settings

pd.set_option("display.max_columns", None)
pd.set_option("display.width", 220)

settings = load_settings()
token = settings.get("data", {}).get("tushare_token")
if not token:
    raise SystemExit("缺少 Tushare token：请在 config/secrets.yaml 配置 data.tushare_token")

pro = ts.pro_api(token)


def t(name, fn):
    try:
        df = fn()
        if isinstance(df, pd.DataFrame):
            print(f"[OK] {name} shape={df.shape} cols={list(df.columns)}")
            print(df.head(3).to_string())
        else:
            print(f"[OK] {name} -> {type(df)}: {df}")
        return df
    except Exception as e:  # noqa: BLE001
        print(f"[FAIL] {name}: {type(e).__name__}: {str(e)[:160]}")
        return None
    finally:
        time.sleep(0.5)


print("=" * 90, "\n1. stock_basic 股票列表")
t("stock_basic", lambda: pro.stock_basic(exchange="", list_status="L",
   fields="ts_code,symbol,name,area,industry,market,list_date"))

print("=" * 90, "\n2. trade_cal 交易日历")
t("trade_cal", lambda: pro.trade_cal(exchange="SSE", start_date="20240101", end_date="20240331"))

print("=" * 90, "\n3. daily 不复权日线")
t("daily", lambda: pro.daily(ts_code="000001.SZ", start_date="20240101", end_date="20240131"))

print("=" * 90, "\n4. adj_factor 复权因子")
t("adj_factor", lambda: pro.adj_factor(ts_code="000001.SZ", start_date="20240101", end_date="20240131"))

print("=" * 90, "\n5. pro_bar 前复权日线(helper)")
t("pro_bar_qfq", lambda: ts.pro_bar(ts_code="000001.SZ", adj="qfq", start_date="20240101", end_date="20240131"))

print("=" * 90, "\n6. daily_basic 每日指标(PE/PB/换手率/市值)")
t("daily_basic", lambda: pro.daily_basic(ts_code="000001.SZ", start_date="20240101", end_date="20240131",
   fields="ts_code,trade_date,turnover_rate,volume_ratio,pe,pb,total_mv,circ_mv"))

print("=" * 90, "\n7. suspend_d 停复牌")
t("suspend_d", lambda: pro.suspend_d(suspend_type="S", trade_date="20240105"))

print("=" * 90, "\n8. ths_index 同花顺概念/行业指数列表")
ths = t("ths_index", lambda: pro.ths_index(exchange="A", type="N"))

print("=" * 90, "\n9. ths_daily 同花顺概念指数日线")
code = None
if isinstance(ths, pd.DataFrame) and len(ths):
    code = ths.iloc[0]["ts_code"]
    print("用概念指数:", code, ths.iloc[0].get("name"))
t("ths_daily", lambda: pro.ths_daily(ts_code=code, start_date="20240101", end_date="20240131"))

print("=" * 90, "\n10. ths_member 同花顺概念成分股 (关键未决项)")
t("ths_member", lambda: pro.ths_member(ts_code=code))

print("=" * 90, "\n11. moneyflow 个股资金流向")
t("moneyflow", lambda: pro.moneyflow(ts_code="000001.SZ", start_date="20240101", end_date="20240110"))
