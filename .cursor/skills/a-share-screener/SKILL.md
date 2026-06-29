---
name: a-share-screener
description: Operate the A-share box-breakout stock screener in this repository. Use this skill whenever the user wants to update market data, run the box_breakout (箱体突破) screen, generate the HTML report, add a new factor or strategy, or onboard a new data source for this stock_analysis project. Triggers on requests like "更新数据/跑选股/出报告/加一个策略/换数据源" or any work touching data/, factors/, strategies/, screener/, report/ here.
---

# A股箱体突破选股系统操作手册

本项目是一个 A 股选股研究系统：默认用 Tushare 取数，sina/腾讯作为可配置可选源，Parquet 落盘，按“下跌后箱体横盘 + 收盘突破 + 5/10/20 均线金叉 + 热点题材连续三天前五”分步过滤，产出汇总 HTML 与个股详情图供人工复核。一期只做选股研究与可视化，不做自动交易。

## 必读

操作前先读这两份文件，它们是事实来源：

- [agent_contract.md](../../../agent_contract.md)：CLI 命令、JSON 输出、退出码。
- 计划文件 `.cursor/plans/a-share-screener_*.plan.md`：完整架构、分阶段路线图（P0→D1-D6→F1-F4→S1→R1→T1→V1）与各步验收标准。

## 环境

```bash
python -m venv .venv && . .venv/bin/activate
python -m pip install -r requirements.txt
```

数据源注意：本机 Cursor 沙箱代理对 eastmoney 的 push2/push2his 不稳定，优先用 sina/腾讯/同花顺接口；运行真实取数命令需要网络权限。

## 常用操作

```bash
python main.py update                                            # 更新数据 + 质检（数据源取 config 的 data.source）
python main.py screen --strategy box_breakout --date YYYY-MM-DD --format json  # 选股
python main.py report --run-id <RUN_ID>                          # 出 HTML 报告
```

解析输出时：只读 stdout 的 JSON，日志在 stderr；先看退出码再读 JSON（退出码 10 = 该命令所在阶段尚未实现）。

## 数据更新与触发

- 数据源由 [config/settings.yaml](../../../config/settings.yaml) 的 `data.source` 决定（默认 `tushare`，可选 `sina`/`tencent`），系统不自动换源；`update --source <name>` 仅作本次临时覆盖，不改配置。Tushare token 在 `config/secrets.yaml`（gitignore）。
- `update` 幂等可重复调用：首次全量拉到 `update.full_history_start`，之后只补缺失交易日并重拉最近 `update.refetch_window_days` 个交易日覆盖（吸收前复权漂移）；不破坏已有 Parquet，中断可续传。
- 命令本身不后台自启动、不判断是否交易日。要“每日自动”用外部定时器：macOS 推荐 launchd，或 cron（如工作日 16:30 收盘后 `30 16 * * 1-5 ... main.py update`）。
- 落盘：日线按 code 存到 `data/raw/daily/`，概念当日榜按交易日存到 `data/raw/concepts/rankings/`；同时产出质检报告与 `data_snapshot.json`。
- D6 只拉日线 + 概念当日榜（另取股票列表/交易日历作算增量输入）；概念成分股、基本面、停牌、资金流留到 F4/二期。

## 核心约束（改动时必须遵守）

- 策略只依赖 [data/schema.py](../../../data/schema.py) 的标准字段，不直接使用任何具体数据源原始字段。
- 成交量统一为“股”，成交额统一为“元”，代码统一为 6 位并能与 `sh/sz/bj` 前缀互转。
- 前复权数据不可跨源混用；同一只股票历史序列必须同源同次计算；策略阈值用相对比例，不硬编码绝对价。
- 箱体识别基于“多触点颈线”，不可用 30/60 日最高最低价直接当箱体。
- 所有阈值放在 [config/settings.yaml](../../../config/settings.yaml)，不写死在代码里。

## 扩展指引

- 新增策略：在 `strategies/` 加一个文件实现策略接口，复用 `factors/`，不改 `box_breakout.py`，对外命令不变。
- 新增数据源：在 `data/providers/` 加一个 provider，按计划文件“新数据源接入验收清单”逐项验收，不改 `factors/` 和 `strategies/`。

## 每步完成后的自查

参考用户固定要求，每个阶段结束都要：

1. 确认所有引用已更新；
2. 确认无旧接口残留；
3. 评估向后兼容风险；
4. 检查未覆盖的边界 case；
5. 给出实际运行命令与关键输出作为验证证据。

并按“代码生成者 + 代码审查者”两个视角输出：生成者说明改了什么，审查者指出风险与下一步进入条件。
