"""akshare 数据源可用性与字段检查工具。

用于数据源接入阶段调研，也可作为日常“数据源探活”脚本复用。
按数据源分组探测关键接口，打印是否可用、字段、样本，便于判断 provider 选型与字段映射。

运行：
    python scripts/probe_akshare.py

注意：本环境（Cursor 沙箱代理）对 eastmoney 的 push2 / push2his 服务器不稳定，
eastmoney 接口可能失败；sina / 腾讯 / 同花顺接口可用。真实生产环境通常 eastmoney 可用。
"""
import time
import akshare as ak
import pandas as pd

pd.set_option("display.max_columns", None)
pd.set_option("display.width", 200)


def check(name, fn, tries=2, sleep=2):
    """探测单个接口，返回 (是否成功, DataFrame)。"""
    for i in range(tries):
        try:
            df = fn()
            if isinstance(df, pd.DataFrame):
                print(f"[OK] {name} shape={df.shape} cols={list(df.columns)}")
                print(df.head(3).to_string())
            else:
                print(f"[OK] {name} 非DataFrame: {type(df)}")
            return True, df
        except Exception as e:  # noqa: BLE001
            print(f"[..] {name} try {i+1}/{tries}: {type(e).__name__}: {str(e)[:90]}")
            time.sleep(sleep)
    print(f"[FAIL] {name}")
    return False, None


CHECKS = [
    # (分组, 名称, 调用)
    ("sina", "股票列表 stock_info_a_code_name", lambda: ak.stock_info_a_code_name()),
    ("sina", "交易日历 tool_trade_date_hist_sina", lambda: ak.tool_trade_date_hist_sina()),
    ("sina", "日线前复权 stock_zh_a_daily(qfq)",
     lambda: ak.stock_zh_a_daily(symbol="sz000001", start_date="20240101", end_date="20240131", adjust="qfq")),
    ("tencent", "日线前复权 stock_zh_a_hist_tx(qfq)",
     lambda: ak.stock_zh_a_hist_tx(symbol="sz000001", start_date="20240101", end_date="20240131", adjust="qfq")),
    ("ths", "概念列表 stock_board_concept_name_ths", lambda: ak.stock_board_concept_name_ths()),
    ("ths", "概念指数历史 stock_board_concept_index_ths",
     lambda: ak.stock_board_concept_index_ths(symbol="人工智能", start_date="20240101", end_date="20240131")),
    ("ths/3rd", "概念资金流(含涨跌幅) stock_fund_flow_concept",
     lambda: ak.stock_fund_flow_concept(symbol="即时")),
    # eastmoney（本环境常失败，生产环境通常可用）
    ("eastmoney", "全A快照 stock_zh_a_spot_em", lambda: ak.stock_zh_a_spot_em()),
    ("eastmoney", "日线前复权 stock_zh_a_hist(qfq)",
     lambda: ak.stock_zh_a_hist(symbol="000001", period="daily", start_date="20240101", end_date="20240131", adjust="qfq")),
    ("eastmoney", "概念涨幅榜 stock_board_concept_name_em", lambda: ak.stock_board_concept_name_em()),
    ("eastmoney", "概念成分股 stock_board_concept_cons_em",
     lambda: ak.stock_board_concept_cons_em(symbol="融资融券")),
]


def main():
    results = []
    for group, name, fn in CHECKS:
        print("\n" + "=" * 80)
        print(f"[{group}] {name}")
        print("=" * 80)
        ok, _ = check(name, fn)
        results.append((group, name, ok))

    print("\n" + "=" * 80)
    print("汇总")
    print("=" * 80)
    for group, name, ok in results:
        print(f"  {'OK  ' if ok else 'FAIL'}  [{group}] {name}")


if __name__ == "__main__":
    main()
