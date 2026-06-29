# Agent 调用契约

本文件面向**其他 Agent / 程序**，说明如何调用本项目。人类用户请看 [README.md](README.md)。

## 调用约定

- 入口统一为 `python main.py <command> [options]`。
- **stdout 只输出一段 JSON**（机器可读结果），可直接 `json.loads` 解析。
- **所有日志、进度、警告走 stderr**，不会污染 stdout。
- 通过**退出码**判断结果类别，再读 stdout JSON 获取细节。

## 退出码

| 退出码 | 含义 | 建议处理 |
|--------|------|---------|
| 0 | 成功 | 读取 stdout JSON 使用结果 |
| 2 | 参数/用法错误 | 修正命令行参数后重试 |
| 10 | 命令尚未实现（当前开发阶段未完成） | 不要重试，等待该阶段完成 |
| 20 | 数据源不可用 / 无可用数据 | 可稍后重试或更换数据源 |
| 30 | 输入参数非法（如日期格式错误） | 修正输入后重试 |
| 40 | 部分成功（部分股票/步骤失败） | 读取 JSON 中失败明细，决定是否接受 |
| 50 | 内部错误 | 不要无脑重试，需排查日志（stderr） |

## 命令

### update —— 更新数据并做质量检查

```bash
python main.py update
```

- 选项：`--source`（可选，本次临时覆盖配置；默认使用 `config/settings.yaml` 的 `data.source`）。
- 行为：首次运行按 `update.full_history_start` 全量建仓，之后只补缺失交易日并重拉最近 `update.refetch_window_days` 个交易日覆盖（吸收前复权漂移）；幂等、可重复调用、中断可续传。
- 整段重拉重锚（自动触发，整文件替换以避免新旧锚拼接）：1) 换数据源（库内 `source` 与当前源不同）；2) 改复权口径（库内 `adjust` 与配置不同）；3) 前复权锚漂移（重拉窗口与本地重叠日收盘价整体同比偏移，判定为除权重锚）。无重叠无法校验锚的股票只记入 `unverified_codes`、保守合并不整段替换。
- 产出：日线落盘到 `data/raw/daily/<code>.parquet`，概念当日榜落盘到 `data/raw/concepts/rankings/<YYYYMMDD>.parquet`，质检报告 `data/quality/quality_report.{json,html}`，数据快照 `data/data_snapshot.json`。
- 退出码：全部成功返回 0；存在单股取数失败返回 40（partial，明细见 stdout JSON 的 `failures`）；数据源不可用/未配置/缺 token 返回 20。
- stdout JSON 关键字段：`status`、`summary`（`total/stored/failed/empty/blocked/skipped/warned/full_refetch/unverified/suggest_change_source`）、`concept`（概念榜落盘结果）、`failures`、`empty_codes`、`refetch`（整段重拉的股票及原因）、`unverified_codes`、`quality_report`、`snapshot`。

### screen —— 运行策略选股

```bash
python main.py screen --strategy box_breakout --date 2026-06-26 --format json
```

- 选项：`--strategy`（默认 `box_breakout`）、`--date`（YYYY-MM-DD，默认最近交易日）、`--format`（目前仅 `json`）。
- 行为：读取本地 Parquet 日线与最近概念榜快照，运行策略插件并保留分步过滤统计。
- 产出：选股结果 JSON，并生成 `run_id`；完整结果落盘到 `data/processed/runs/<run_id>.json`，供后续 `report` 使用。
- stdout JSON 关键字段：`status`、`run_id`、`strategy`、`signal_date`、`summary`（`input/selected/rejected`）、`steps`（每步 `input_count/passed_count/failed_count/failed_reasons`）、`signals`、`rejected`。
- 退出码：成功返回 0；无本地日线数据或概念数据源不可用返回 20；未知策略/日期非法返回 30。

### report —— 生成 HTML 报告

```bash
python main.py report --run-id <RUN_ID>
```

- 选项：`--run-id`（可选，来自 `screen` 的输出；缺省或传 `latest` 取最近一次运行）。
- 产出：汇总页 `reports/latest/index.html`（过滤漏斗 + 候选股列表 + 被淘汰原因，HTML 面向人工展示中文），每只有本地日线的候选股生成 `reports/latest/details/<code>.html`（K 线 + 均线 + 上/下颈线 + 箱体区间 + 突破日标记）。
- 注意：stdout JSON 与 `data/processed/runs/<run_id>.json` 保持机器可读英文 code（如 `box_breakout`、`not_hot_theme`），只在 HTML 展示层翻译为中文。
- stdout JSON 关键字段：`status`、`run_id`、`strategy`、`signal_date`、`index`（汇总页路径）、`detail_count`、`details`（code → 详情页路径）。
- 退出码：成功 0；`run_id` 不存在或无可用运行 30。
- 状态：已落地（R1）。本地无日线的候选股只列在汇总页，不生成详情图。

## 输出 JSON 结构

通用字段：

```json
{
  "status": "ok | not_implemented | error",
  "generated_at": "UTC ISO8601 时间戳"
}
```

错误时：

```json
{
  "status": "error",
  "error": { "code": "字符串错误码", "message": "可读说明" },
  "generated_at": "..."
}
```

`screen` 成功后（S1 落地后）每个候选股字段（规划）：

| 字段 | 说明 |
|------|------|
| `code` | 股票代码（6 位标准化） |
| `name` | 股票名称；当前本地日线未保存名称时可为空字符串 |
| `strategy` | 策略名 |
| `signal_date` | 信号日期 |
| `score` | 综合打分 |
| `passed_steps` | 已通过的过滤步骤 |
| `failed_reason` | 被淘汰原因（未入选时） |
| `evidence` | 入选依据（箱体、颈线、突破价、热点概念等） |
| `chart_path` | 个股详情图路径 |

## 当前可用性

- `update` 已落地：日线增量、概念榜快照、质检与数据快照。
- `screen` 已落地：`box_breakout` 策略分步过滤与运行结果落盘。
- `report` 已落地（R1）：汇总页过滤漏斗 + 候选股列表 + 个股详情图（K 线、均线、上下颈线、箱体区间、突破日）。
