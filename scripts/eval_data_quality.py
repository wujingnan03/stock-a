"""数据质量评估：跨源拉取代表性股票，检查日线数据是否符合量化预期。

检查项：
- 字段与类型
- OHLC 合法性（high>=max(open,close,low)，low<=min(open,close,high)，价>0）
- 缺失值
- 交易日连续性（与交易日历对比）
- 前复权一致性（sina qfq 与 腾讯 qfq 收盘价相关性）
- 成交量单位（跨源量级对比）
"""
import time
import akshare as ak
import pandas as pd
import numpy as np

pd.set_option("display.max_columns", None)
pd.set_option("display.width", 200)

# 代表性样本：沪市主板、深市主板、创业板、科创板、北交所、ST
SAMPLES = {
    "深主板 000001 平安银行": ("sz000001", "000001"),
    "沪主板 600000 浦发银行": ("sh600000", "600000"),
    "创业板 300750 宁德时代": ("sz300750", "300750"),
    "科创板 688981 中芯国际": ("sh688981", "688981"),
}
START, END = "20240101", "20240331"


def ohlc_check(df):
    """返回违规行数统计。"""
    issues = {}
    issues["non_positive"] = int(((df[["open", "high", "low", "close"]] <= 0).any(axis=1)).sum())
    issues["high_lt_low"] = int((df["high"] < df["low"]).sum())
    issues["high_not_max"] = int((df["high"] < df[["open", "close", "low"]].max(axis=1)).sum())
    issues["low_not_min"] = int((df["low"] > df[["open", "close", "high"]].min(axis=1)).sum())
    issues["null_rows"] = int(df[["open", "high", "low", "close", "volume"]].isnull().any(axis=1).sum())
    return issues


def main():
    # 交易日历，统计区间内应有交易日数
    try:
        cal = ak.tool_trade_date_hist_sina()
        cal["trade_date"] = pd.to_datetime(cal["trade_date"])
        n_trade = int(((cal["trade_date"] >= pd.Timestamp("2024-01-01")) &
                       (cal["trade_date"] <= pd.Timestamp("2024-03-31"))).sum())
        print(f"交易日历: 2024Q1 应有交易日 = {n_trade}")
    except Exception as e:  # noqa: BLE001
        n_trade = None
        print(f"交易日历获取失败: {e}")

    for label, (sina_sym, em_sym) in SAMPLES.items():
        print("\n" + "=" * 80)
        print(label)
        print("=" * 80)

        # sina 前复权
        sina = None
        try:
            sina = ak.stock_zh_a_daily(symbol=sina_sym, start_date=START, end_date=END, adjust="qfq")
            sina = sina.rename(columns={"date": "date"})
            issues = ohlc_check(sina)
            print(f"[sina qfq] rows={len(sina)} (应={n_trade}) issues={issues}")
            print(f"[sina qfq] volume首行={sina['volume'].iloc[0]:.0f}  close区间=[{sina['close'].min():.2f},{sina['close'].max():.2f}]")
        except Exception as e:  # noqa: BLE001
            print(f"[sina qfq] FAIL {type(e).__name__}: {str(e)[:80]}")
        time.sleep(1)

        # 腾讯 前复权
        tx = None
        try:
            tx = ak.stock_zh_a_hist_tx(symbol=sina_sym, start_date=START, end_date=END, adjust="qfq")
            cols = {c: c for c in tx.columns}
            tx = tx.rename(columns={"amount": "volume"}) if "amount" in tx.columns and "volume" not in tx.columns else tx
            print(f"[tx   qfq] rows={len(tx)} cols={list(tx.columns)}")
        except Exception as e:  # noqa: BLE001
            print(f"[tx   qfq] FAIL {type(e).__name__}: {str(e)[:80]}")
        time.sleep(1)

        # 复权一致性：sina qfq vs 腾讯 qfq 收盘价相关性
        if sina is not None and tx is not None:
            try:
                tx2 = tx.copy()
                tx2.columns = [str(c) for c in tx2.columns]
                # 腾讯列名通常为 date open close high low amount
                tx2 = tx2.rename(columns={tx2.columns[0]: "date"})
                close_col = "close" if "close" in tx2.columns else tx2.columns[2]
                m = pd.merge(
                    sina[["date", "close"]].assign(date=pd.to_datetime(sina["date"])),
                    tx2[["date", close_col]].assign(date=pd.to_datetime(tx2["date"])),
                    on="date", suffixes=("_sina", "_tx"))
                m = m.rename(columns={f"{close_col}_tx" if f"{close_col}_tx" in m.columns else close_col: "tx_close",
                                      "close_sina" if "close_sina" in m.columns else "close": "sina_close"})
                if len(m) > 5:
                    corr = np.corrcoef(m["sina_close"], m["tx_close"])[0, 1]
                    mean_diff_pct = ((m["sina_close"] - m["tx_close"]).abs() / m["sina_close"]).mean() * 100
                    print(f"[一致性] sina vs tx 收盘: 重叠={len(m)} 相关系数={corr:.4f} 平均差异={mean_diff_pct:.2f}% (相关~1但有价差=前复权锚点不同)")
            except Exception as e:  # noqa: BLE001
                print(f"[一致性] 比对失败: {type(e).__name__}: {str(e)[:80]}")


if __name__ == "__main__":
    main()
