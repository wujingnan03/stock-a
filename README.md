# A股箱体突破选股系统

一个小型 A 股量化选股研究系统。默认用 Tushare 取数，sina/腾讯作为可配置可选源，Parquet 本地落盘，按多条件分步过滤选股，产出可人工复核的 HTML 报告。

一期只做选股研究与可视化复核，**不做自动交易、不接券商、不做复杂回测**。

## 选股策略（一期 box_breakout）

逐步过滤，每步可单独观察保留数量与淘汰原因：

1. 箱体前存在明确**下跌趋势**；
2. 下跌后进入**横盘箱体**（由多触点上/下颈线构成，周期 30-60 个交易日）；
3. **收盘价突破**箱体上颈线；
4. 5/10/20 日**均线金叉**；
5. 所属概念板块**连续三天位列涨幅榜前 5**（热点题材）。

## 快速开始

```bash
python -m venv .venv && . .venv/bin/activate
python -m pip install -r requirements.txt

python main.py --help
python main.py update                          # 更新数据 + 质检（数据源取 config 的 data.source）
python main.py screen --strategy box_breakout # 选股
python main.py report --run-id <RUN_ID>       # 生成 HTML 报告
```

> 当前处于 P0（骨架）阶段，三条命令为占位实现（返回 `not_implemented`），但调用方式与输出约定已稳定。

## 数据更新与触发

数据源由 [config/settings.yaml](config/settings.yaml) 的 `data.source` 决定（默认 `tushare`，可选 `sina`/`tencent`），**系统只用这一个、不自动换源**；换源请改配置。Tushare token 填在 `config/secrets.yaml`（已 gitignore）。

`update` 是一条**幂等、可重复安全调用**的命令：首次运行全量拉取（到 `update.full_history_start`），之后只补缺失交易日，并重拉最近 `update.refetch_window_days` 个交易日覆盖（吸收前复权锚点漂移）。它本身不会后台自启动、也不判断当天是否交易日。

触发方式：

```bash
# 1) 手动（最常用）
python main.py update

# 2) 临时覆盖数据源（不改配置，仅本次生效）
python main.py update --source sina

# 3) 定时：每个交易日收盘后（约 16:30，Tushare 当日数据已就绪）自动跑
#    macOS 推荐 launchd；也可用 cron，例如工作日 16:30：
#    30 16 * * 1-5 cd /path/to/stock_analysis && .venv/bin/python main.py update >> logs/update.log 2>&1
```

> 定时器只负责“按时调用命令”，是否交易日、是否有新数据由 `update` 自己处理（非交易日即“无缺口”空跑）。其他 Agent 触发见 [agent_contract.md](agent_contract.md)：读退出码（0 成功 / 40 部分失败 / 20 数据源不可用）+ stdout JSON。

## 目录结构

```
config/        配置（settings.yaml，集中管理所有阈值）
data/          数据层：providers 适配 / schema / cleaner / quality / store
factors/       因子层：均线、趋势、箱体、热点题材
strategies/    策略层：box_breakout（可插拔）
screener/      分步过滤流水线
report/        汇总 HTML 与个股详情图
scripts/       调研与探活脚本（probe_akshare.py / eval_data_quality.py）
tests/         单元测试
main.py        CLI 入口
agent_contract.md  其他 Agent 调用契约
```

## 架构要点

- **数据源可切换**：策略只依赖标准数据模型，换数据源只新增 `data/providers/` 下的 provider。
- **策略可插拔**：新增策略只在 `strategies/` 加文件，不改已有策略。
- **可被其他 Agent 调用**：统一 CLI + JSON 输出 + 退出码，详见 [agent_contract.md](agent_contract.md)。

## 开发路线

完整分阶段计划见 `.cursor/plans/a-share-screener_*.plan.md`：
P0 骨架 → D1-D6 数据接入/清洗/质检/存储 → F1-F4 因子 → S1 策略 → R1 报告 → T1 测试 → V1 自查。
